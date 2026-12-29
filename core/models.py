"""What Guy tracks and what was seen about it.

A Tracker is data, not code: asking Golaiet to track something creates a row
and schedules jobs. Only a new *kind* (payload shape, view, levels) is a code
change (core/kinds). Observations are facts with a source and a date, never
edited. Assessments are judgments about them, append-only. An Alert is an
assessment pushed to Guy. A Page is a tab of the dashboard and a Component one
thing on it, both rows the agent writes. Focus is the one row that says what
the dashboard shows."""
from django.db import models
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Cast, Coalesce

from . import kinds


class Tracker(models.Model):
    """One thing Guy follows: VRAM pricing, the risk of war in Israel, a stock,
    antisemitism in Europe. A tracker is the unit everything else hangs off.

    What it is made of:
    - `subject`: what is tracked, as JSON shaped by the kind
      ({"query": "GDDR7 and HBM pricing"}, {"iso3": "ISR"}, {"ticker": "CEG", "good_below": 170}).
    - `kind`: how it is tracked. A module under core/kinds that owns the subject
      and payload schemas, the ordered levels, the prompts that collect and judge,
      the alert rule and the default jobs (`topic`, `country_risk`, `stock`, and
      the two kinds of Guy's own life, `practice` and `campaign`, and `journal`,
      whose entries have the fields that the subject names).
    - `brief`: the standing instructions in plain text, rendered into every prompt
      for this tracker. The thesis lives here, where Guy can read and edit it.
    - `view` / `view_params`: how the dashboard shows it when it has focus.

    What it produces: its jobs (scheduler.Job rows pointing at it) run on a
    schedule and write Observations (dated, sourced facts) and Assessments
    (judgments with a level); a level change becomes an Alert delivered to
    Telegram; set_focus puts it on screen.

    A tracker is rows, never code: Guy asks for one in Telegram, the agent calls
    create_tracker, and the kind's default jobs are created with it. Only a new
    kind is a code change."""

    class Status(models.TextChoices):
        ACTIVE = "active"
        PAUSED = "paused"
        ARCHIVED = "archived"

    slug = models.SlugField(unique=True, help_text="e.g. vram-supply, israel, ceg")
    title = models.CharField(max_length=200)
    kind = models.CharField(max_length=30, choices=kinds.choices(),
                            help_text="Selects the payload schema, the collect prompt and the default view.")
    subject = models.JSONField(default=dict, blank=True,
                               help_text="What is tracked, shaped by the kind: {query}, {iso3}, {ticker, good_below}…")
    brief = models.TextField(
        help_text="Standing instructions for collecting and judging this tracker. Rendered into every "
                  "prompt; editable here. The thesis lives in text, never in code.")
    view = models.CharField(max_length=30, default="feed")
    view_params = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    created_by_message = models.ForeignKey(
        "chat.Message", null=True, blank=True, on_delete=models.SET_NULL, related_name="created_trackers",
        help_text="The Telegram message that asked for this tracker.")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["slug"]

    def __str__(self):
        return f"{self.kind}/{self.slug}"


class Observations(models.QuerySet):
    def counted(self):
        """Without what a person took back: neither an observation that a later one retracts or replaces, nor
        the retraction itself. One that replaces another stands in its place and counts."""
        older = Coalesce(KeyTextTransform("retracts", "payload"), KeyTextTransform("replaces", "payload"))
        taken_back = (Observation.objects.filter(tracker__kind__in=kinds.TAKEN_BACK, payload__has_any_keys=["retracts", "replaces"])
                      .annotate(_older=Cast(older, models.BigIntegerField())).filter(_older__isnull=False))
        return self.exclude(payload__has_key="retracts").exclude(pk__in=taken_back.values("_older"))


class Observation(models.Model):
    """A dated fact about one tracker. source_url is unique per tracker so a
    re-run cannot file the same page twice; an observation without a URL (a
    price tick, a dictated line) is allowed and not deduplicated here, and
    neither is a topic's reading: one page is read for its number every run."""

    tracker = models.ForeignKey(Tracker, on_delete=models.CASCADE, related_name="observations")
    observed_at = models.DateTimeField(help_text="When the fact happened or was published, not when it was filed.")
    source_url = models.URLField(max_length=1000, blank=True)
    summary = models.TextField(help_text="One or two sentences, in the agent's words, with the figure if there is one.")
    payload = models.JSONField(default=dict, blank=True,
                               help_text="Structured fields, validated against the tracker kind's schema.")
    job_run = models.ForeignKey("scheduler.JobRun", null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="observations")
    created_at = models.DateTimeField(auto_now_add=True)

    objects = Observations.as_manager()

    class Meta:
        ordering = ["-observed_at"]
        # The newest row of each tracker is what a query on trackers asks for, several times for each.
        indexes = [models.Index(fields=["tracker", "-observed_at", "-id"], name="newest_observation")]
        constraints = [
            models.UniqueConstraint(fields=["tracker", "source_url"], condition=~models.Q(source_url="") & ~models.Q(payload__has_key="reading"),
                                    name="one_observation_per_tracker_source"),
        ]

    def __str__(self):
        return f"{self.tracker.slug} @ {self.observed_at:%Y-%m-%d}: {self.summary[:60]}"


class Assessment(models.Model):
    """A dated judgment about one tracker, append-only. The state's shape is
    the kind's (topic: a level and an optional score); the reason is the
    agent's text; the evidence is the observations it relied on. What the
    judgment cost and which model made it live on the job run, not here."""

    tracker = models.ForeignKey(Tracker, on_delete=models.CASCADE, related_name="assessments")
    at = models.DateTimeField(auto_now_add=True)
    state = models.JSONField(default=dict, help_text="Validated against the tracker kind's state schema.")
    reason = models.TextField()
    evidence = models.ManyToManyField(Observation, blank=True, related_name="assessments")
    job_run = models.ForeignKey("scheduler.JobRun", null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="assessments")

    class Meta:
        ordering = ["-at"]
        indexes = [models.Index(fields=["tracker", "-at", "-id"], name="newest_assessment")]

    def __str__(self):
        return f"{self.tracker.slug} @ {self.at:%Y-%m-%d}: {self.level}"

    @property
    def level(self) -> str:
        return str(self.state.get("level", ""))


class Alert(models.Model):
    """Something pushed to Guy about a tracker: the kind's rule raises one when
    an assessment changes the level; the agent raises one itself with
    raise_alert. The flow delivers it to Telegram after the session has
    exited; the tool server never sends. The latest alert of a tracker is the
    open one, so another at the same level is not raised until the level
    changes. One without a tracker is about the dashboard itself
    (core/versions.py)."""

    tracker = models.ForeignKey(Tracker, null=True, blank=True, on_delete=models.CASCADE, related_name="alerts")
    assessment = models.ForeignKey(Assessment, null=True, blank=True, on_delete=models.SET_NULL, related_name="alerts")
    level = models.CharField(max_length=30)
    text = models.TextField()
    job_run = models.ForeignKey("scheduler.JobRun", null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="alerts")
    created_at = models.DateTimeField(auto_now_add=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    delivery_error = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.tracker.slug if self.tracker else 'golaiet'} {self.level}: {self.text[:60]}"


class Page(models.Model):
    """One tab of the dashboard, after the fixed screens: a title and a place in the bar. What it shows is
    its components. The admin asks for one in a conversation, as he asks for a tracker."""

    slug = models.SlugField(unique=True)
    title = models.CharField(max_length=60)
    position = models.PositiveIntegerField(default=0, help_text="Place in the bar, 1 first.")
    created_by_message = models.ForeignKey("chat.Message", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                           help_text="The message that asked for this page.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["position", "pk"]

    def __str__(self):
        return self.slug


class Component(models.Model):
    """One thing on a page: a type, which is code (core/components, one module for each), and how this one
    is configured, which is this row. Every component has a name of its own across the whole dashboard, so
    that a focus can point at any of them, and a place and a size on its page."""

    slug = models.SlugField(unique=True)
    page = models.ForeignKey(Page, on_delete=models.CASCADE, related_name="components")
    type = models.CharField(max_length=30, help_text="A module under core/components: what this component can draw.")
    title = models.CharField(max_length=120)
    config = models.JSONField(default=dict, blank=True, help_text="How it looks, as its type takes it.")
    source = models.JSONField(default=dict, blank=True, help_text="Where its content comes from: a query on what is recorded, or values that were written, with when.")
    width = models.PositiveSmallIntegerField(default=1, help_text="Columns out of four; a narrow screen gives every component the whole width.")
    height = models.CharField(max_length=10, default="auto", help_text="auto (as tall as what it shows), small, medium, large or full.")
    position = models.PositiveIntegerField(default=0, help_text="Place on its page, 1 first.")
    created_by_message = models.ForeignKey("chat.Message", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                           help_text="The message that asked for this component.")
    own_initiative = models.BooleanField(default=False, help_text="Golaiet put it here in a scheduled run and nobody asked for it: it may take it off again by itself.")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["position", "pk"]

    def __str__(self):
        return f"{self.type}/{self.slug}"


class DashboardVersion(models.Model):
    """What the pages and components were before one change to them, a conversation turn's or a scheduled
    run's. Written and read in core/versions.py."""

    at = models.DateTimeField(auto_now_add=True)
    before = models.JSONField(default=list, blank=True, help_text="Every page with its components, as they were until this change.")
    changes = models.JSONField(default=list, blank=True, help_text="What was changed, a sentence for each.")
    reasons = models.JSONField(default=list, blank=True, help_text="Why, when Golaiet changed it on its own.")
    own_initiative = models.BooleanField(default=False, help_text="A scheduled run changed it; nobody asked.")
    message = models.ForeignKey("chat.Message", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                help_text="The message that asked for the change.")
    job_run = models.ForeignKey("scheduler.JobRun", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-pk"]

    def __str__(self):
        return f"before {self.at:%Y-%m-%d %H:%M}: {'; '.join(self.changes)[:80]}"


class Focus(models.Model):
    """What the dashboard shows right now: one row. With a tracker, the tracker's own view. With a
    component, that component on its page, and with a page, the page; view_params then point inside the
    component, and `enlarge` opens it large. With none of them the overview of every tracker, or one of the
    fixed screens. Written by set_focus from a conversation, read by GET /api/focus and its stream."""

    SINGLETON_PK = 1
    OVERVIEW = "overview"
    PAGE = "page"
    # The fixed screens a focus can name: the dashboard's first tabs (App.tsx), change both together.
    SCREENS = ("globe", "stocks", "news", "life", "list")

    tracker = models.ForeignKey(Tracker, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    component = models.ForeignKey(Component, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    page = models.ForeignKey(Page, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    view = models.CharField(max_length=30, default=OVERVIEW)
    view_params = models.JSONField(default=dict, blank=True)
    set_at = models.DateTimeField(auto_now=True)
    set_by_message = models.ForeignKey("chat.Message", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                       help_text="The Telegram message that asked for this focus.")
    note = models.TextField(blank=True, help_text="One line shown on screen with the focus, e.g. what Guy asked.")

    class Meta:
        verbose_name_plural = "focus"

    def __str__(self):
        return f"focus: {self.tracker.slug if self.tracker else self.OVERVIEW}"

    @classmethod
    def current(cls) -> "Focus":
        focus, _ = cls.objects.get_or_create(pk=cls.SINGLETON_PK)
        return focus
