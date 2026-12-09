from django.contrib import admin

from .models import ChessRoom, GameInvitation


@admin.register(ChessRoom)
class ChessRoomAdmin(admin.ModelAdmin):
    list_display = (
        "room_code",
        "host",
        "guest",
        "status",
        "is_public",
        "is_rated",
        "time_control_seconds",
        "created_at",
    )
    list_filter = ("status", "is_public", "is_rated", "host_color")
    search_fields = ("room_code", "host__username", "guest__username")
    readonly_fields = ("id", "room_code", "game", "created_at", "updated_at")


@admin.register(GameInvitation)
class GameInvitationAdmin(admin.ModelAdmin):
    list_display = ("room", "sender", "recipient", "status", "created_at", "responded_at")
    list_filter = ("status",)
    search_fields = ("room__room_code", "sender__username", "recipient__username")
    readonly_fields = ("id", "invite_token", "created_at", "responded_at")
