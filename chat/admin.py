from django.contrib import admin

from .models import Conversation, Message, MCPAgent


@admin.register(MCPAgent)
class MCPAgentAdmin(admin.ModelAdmin):
    list_display = ("name", "enabled", "speaks_for_admin", "last_seen_at", "created_at")
    readonly_fields = ("last_seen_at", "created_at")

    def has_add_permission(self, request):
        return False   # `manage.py add_mcp_agent` makes one: it prints the token, once

    def save_model(self, request, agent, form, change):
        super().save_model(request, agent, form, change)
        if "speaks_for_admin" in form.changed_data:
            # The session remembers what it was shown while it had full access: the next message opens a new one.
            Conversation.objects.filter(mcp_agent=agent).update(session_id="")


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
