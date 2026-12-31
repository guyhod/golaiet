from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import path
from django.utils import timezone
from django.utils.text import slugify

from . import login, mcp_agents, pairing, signin
from .models import ComponentTypeRequest, Conversation, Message, MCPAgent

admin.site.login_form = login.AdminLogin
admin.site.site_header = admin.site.site_title = "Golaiet"   # the login page is the dashboard's too


class MCPAgentForm(forms.ModelForm):
    def clean(self):
        cleaned = super().clean()
        # The model's own constraint is not checked here, since the form does not carry speaks_for_admin.
        already = MCPAgent.admins()
        if cleaned.get("enabled") and self.instance.speaks_for_admin and already not in (None, self.instance):
            self.add_error("enabled", f"{already} already speaks for the admin: turn that off first.")
        if cleaned.get("writes_component_types") and self.instance.speaks_for_admin:
            self.add_error("writes_component_types", "It speaks for you, and the agent that writes component types reaches no data.")
        return cleaned


class KnownAgentField(forms.ModelChoiceField):
    def label_from_instance(self, agent):
        return f"{agent}, with FULL access: it speaks for you" if agent.speaks_for_admin else str(agent)


class PairForm(forms.Form):
    """Who the agent behind a code is let in as."""
    agent = KnownAgentField(MCPAgent.objects.all(), required=False, empty_label="a new agent",
                                   label="Let it in as", help_text="One that is already here goes on with its conversation, and what it held until now stops working.")
    name = forms.SlugField(max_length=40, required=False, help_text="Of a new agent: letters, digits, hyphens.")
    about = forms.CharField(required=False, help_text="Of a new agent: who it is, in a sentence. Golaiet reads it with every message.")

    def clean(self):
        cleaned = super().clean()
        agent, already = cleaned.get("agent"), MCPAgent.admins()
        if agent and agent.speaks_for_admin and already not in (None, agent):
            self.add_error("agent", f"{already} already speaks for the admin: turn that off first.")
        if not agent and "name" not in self.errors:
            if not cleaned.get("name"):
                self.add_error("name", "A new agent needs a name.")
            elif MCPAgent.objects.filter(name=cleaned["name"]).exists():
                self.add_error("name", "There is an agent of that name. To connect it again, choose it above.")
        return cleaned


class SignInForm(PairForm):
    """The same for a sign-in through the browser, which never gives full access."""
    agent = KnownAgentField(MCPAgent.objects.filter(speaks_for_admin=False), required=False, empty_label="a new agent",
                            label="Let it in as", help_text=PairForm.base_fields["agent"].help_text)


@admin.register(MCPAgent)
class MCPAgentAdmin(admin.ModelAdmin):
    form = MCPAgentForm
    list_display = ("name", "enabled", "speaks_for_admin", "writes_component_types", "connection", "last_seen_at", "created_at")
    actions = ["disconnect", "full_access"]
    readonly_fields = ("name", "speaks_for_admin", "connection", "last_seen_at", "created_at")   # speaks_for_admin: given by the action below, never taken

    def has_add_permission(self, request):
        return False   # `manage.py add_mcp_agent` makes one: it prints the token, once. The other way is pair, below

    def save_model(self, request, agent, form, change):
        # Only what the form changed: the agent may have renewed its token since the page's row was read.
        agent.save(update_fields=form.changed_data)
        if "writes_component_types" in form.changed_data:
            mcp_agents.forget_session(agent)

    @admin.display
    def connection(self, agent):
        if agent.token_hash is None:
            return "none"
        if agent.refresh_expires_at is None:
            return "a token without an end"
        if agent.refresh_expires_at < timezone.now():
            return "ran out: pair it again"
        return f"paired; ends if unused until {timezone.localtime(agent.refresh_expires_at):%Y-%m-%d}"

    @admin.action(description="Disconnect: what they hold stops working at once", permissions=["change"])
    def disconnect(self, request, agents):
        for agent in agents:
            mcp_agents.disconnect(agent)
        self.message_user(request, f"Disconnected: {', '.join(agent.name for agent in agents)}.")

    @admin.action(description="Give full access: it speaks for you, and gets your alerts and the Friday brief", permissions=["change"])
    def full_access(self, request, agents):
        if len(agents) != 1:
            self.message_user(request, "Choose one agent: one at most speaks for the admin.", messages.ERROR)
            return
        try:
            mcp_agents.give_full_access(agents[0])
        except ValueError as refusal:
            self.message_user(request, f"Not given: {refusal}.", messages.ERROR)
        else:
            self.message_user(request, f"{agents[0]} speaks for you from now on. To take it back, disconnect it.")

    def get_urls(self):
        return [path("pair/", self.admin_site.admin_view(self.pair), name="chat_mcpagent_pair"),
                path("connect/", self.admin_site.admin_view(self.connect), name="chat_mcpagent_connect"), *super().get_urls()]

    def pair(self, request):
        """Where the admin types the code an agent showed, sees who asks and for what, and answers."""
        if not request.user.has_perm("chat.add_mcpagent"):
            raise PermissionDenied
        code = request.POST.get("code", "")
        asking = pairing.waiting(code) if code else None
        answer, form = request.POST.get("answer"), None
        if code and asking is None:
            messages.error(request, "No request waits under this code. It may have run out: ask the agent for a new one.")
        elif answer == "reject":
            pairing.reject(asking)
            messages.success(request, f"Refused: {asking.client_id}.")
            return redirect("admin:chat_mcpagent_changelist")
        elif asking:
            form = PairForm(request.POST if answer == "approve" else None, initial={"name": asking.client_id})
            if answer == "approve" and form.is_valid():
                agent = pairing.approve(asking, form.cleaned_data["agent"], form.cleaned_data["name"], form.cleaned_data["about"])
                if agent:
                    messages.success(request, f"Approved: {agent.name}. It is connected within a few seconds.")
                else:
                    messages.error(request, "The request ran out before the answer. Ask the agent for a new code.")
                return redirect("admin:chat_mcpagent_changelist")
        return render(request, "admin/chat/mcpagent/pair.html", {
            **self.admin_site.each_context(request), "title": "Connect an agent", "opts": self.model._meta, "asking": asking, "form": form})

    def connect(self, request):
        """Where the browser arrives when an agent signs in through it (chat/signin.py): the admin sees who asks
        and answers, and the browser goes back to the agent. A policy that limits where this site's forms may lead
        (CSP's form-action) has to allow the agents' addresses here, since the answer ends there."""
        if not request.user.has_perm("chat.add_mcpagent"):
            raise PermissionDenied
        if not settings.DOOR_URL:
            raise Http404("DOOR_URL is not set, so no agent signs in through the browser")
        page = {**self.admin_site.each_context(request), "title": "Connect an agent", "opts": self.model._meta}
        try:
            asked = signin.read(request.GET)
        except ValueError as refusal:
            messages.error(request, f"Nobody was connected: {refusal}.")
            return render(request, "admin/chat/mcpagent/connect.html", page, status=400)
        try:
            signin.check(request.GET)
        except pairing.Refused as refusal:
            return redirect(asked.back(error=refusal.error, error_description=refusal.description))
        answer = request.POST.get("answer")
        if answer == "reject":
            return redirect(asked.back(error="access_denied", error_description="the admin refused"))
        form = SignInForm(request.POST if answer == "approve" else None, initial={"name": slugify(asked.client_name)})
        if answer == "approve" and form.is_valid():
            return redirect(signin.approve(asked, form.cleaned_data["agent"], form.cleaned_data["name"], form.cleaned_data["about"]))
        return render(request, "admin/chat/mcpagent/connect.html", {**page, "asked": asked, "form": form})


@admin.register(ComponentTypeRequest)
class ComponentTypeRequestAdmin(admin.ModelAdmin):
    list_display = ("name", "draws", "created_at")

    def has_add_permission(self, request):
        return False   # Golaiet asks, through request_component_type, which checks what is said

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):
    list_display = ("chat_id", "channel", "session_id", "last_message_at")


@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
    list_display = ("created_at", "conversation", "direction", "text_short", "read_at", "job_run")
    list_filter = ("direction", "conversation")
    search_fields = ("text",)

    @admin.display(description="text")
    def text_short(self, message):
        return message.text[:100]
