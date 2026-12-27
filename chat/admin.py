from django.contrib import admin

from .models import Conversation, Message, Peer


@admin.register(Peer)
class PeerAdmin(admin.ModelAdmin):
    list_display = ("name", "enabled", "may_record", "sees_life", "speaks_for_guy", "last_seen_at", "created_at")
    readonly_fields = ("last_seen_at", "created_at")

    def has_add_permission(self, request):
        return False   # `manage.py add_peer` makes one: it prints the token, once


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
