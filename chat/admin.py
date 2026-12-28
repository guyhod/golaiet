from django import forms
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render
from django.urls import path
from django.utils import timezone

from . import mcp_agents, pairing
from .models import Conversation, Message, MCPAgent


class MCPAgentForm(forms.ModelForm):
    def clean(self):
        cleaned = super().clean()
        # The model's own constraint is not checked here, since the form does not carry speaks_for_admin.
        already = MCPAgent.admins()
        if cleaned.get("enabled") and self.instance.speaks_for_admin and already not in (None, self.instance):
            self.add_error("enabled", f"{already} already speaks for the admin: turn that off first.")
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


@admin.register(MCPAgent)
class MCPAgentAdmin(admin.ModelAdmin):
    form = MCPAgentForm
    list_display = ("name", "enabled", "speaks_for_admin", "connection", "last_seen_at", "created_at")
    actions = ["disconnect", "full_access"]
    readonly_fields = ("name", "speaks_for_admin", "connection", "last_seen_at", "created_at")   # speaks_for_admin: given by the action below, never taken

    def has_add_permission(self, request):
        return False   # `manage.py add_mcp_agent` makes one: it prints the token, once. The other way is pair, below

    def save_model(self, request, agent, form, change):
        # Only what the form changed: the agent may have renewed its token since the page's row was read.
        agent.save(update_fields=form.changed_data)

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
        return [path("pair/", self.admin_site.admin_view(self.pair), name="chat_mcpagent_pair"), *super().get_urls()]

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
