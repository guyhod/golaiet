from django import forms
from django.contrib import admin

from .models import Conversation, Message, MCPAgent


class MCPAgentForm(forms.ModelForm):
    def clean(self):
        cleaned = super().clean()
        # The model's own constraint is not checked here, since the form does not carry speaks_for_admin.
        already = MCPAgent.admins()
        if cleaned.get("enabled") and self.instance.speaks_for_admin and already not in (None, self.instance):
            self.add_error("enabled", f"{already} already speaks for the admin: turn that off first.")
        return cleaned


@admin.register(MCPAgent)
class MCPAgentAdmin(admin.ModelAdmin):
    form = MCPAgentForm
    list_display = ("name", "enabled", "speaks_for_admin", "last_seen_at", "created_at")
    readonly_fields = ("name", "speaks_for_admin", "last_seen_at", "created_at")   # the first two: settled by add_mcp_agent

    def has_add_permission(self, request):
        return False   # `manage.py add_mcp_agent` makes one: it prints the token, once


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
