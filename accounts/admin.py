from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import PlayerStatistics, RatingHistory, UserProfile

User = get_user_model()


class UserProfileInline(admin.StackedInline):
    model = UserProfile
    can_delete = False
    readonly_fields = ("last_seen", "created_at", "updated_at")


class PlayerStatisticsInline(admin.StackedInline):
    model = PlayerStatistics
    can_delete = False
    readonly_fields = (
        "rating",
        "best_rating",
        "total_games",
        "wins",
        "losses",
        "draws",
        "ai_games",
        "ai_wins",
        "online_games",
        "online_wins",
        "current_streak",
        "best_streak",
        "updated_at",
    )


class CustomUserAdmin(BaseUserAdmin):
    inlines = (UserProfileInline, PlayerStatisticsInline)
    list_display = ("username", "email", "is_staff", "is_active", "date_joined")
    search_fields = ("username", "email")


admin.site.unregister(User)
admin.site.register(User, CustomUserAdmin)


@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "country", "is_online", "last_seen", "created_at")
    list_filter = ("is_online", "country")
    search_fields = ("user__username", "user__email", "country")
    readonly_fields = ("user", "last_seen", "created_at", "updated_at")


@admin.register(PlayerStatistics)
class PlayerStatisticsAdmin(admin.ModelAdmin):
    list_display = (
        "user",
        "rating",
        "best_rating",
        "total_games",
        "wins",
        "losses",
        "draws",
        "win_percentage",
    )
    search_fields = ("user__username",)
    ordering = ("-rating", "-wins")
    readonly_fields = (
        "user",
        "rating",
        "best_rating",
        "total_games",
        "wins",
        "losses",
        "draws",
        "ai_games",
        "ai_wins",
        "online_games",
        "online_wins",
        "current_streak",
        "best_streak",
        "updated_at",
    )


@admin.register(RatingHistory)
class RatingHistoryAdmin(admin.ModelAdmin):
    list_display = ("user", "rating_before", "rating_after", "delta", "game", "recorded_at")
    search_fields = ("user__username",)
    list_filter = ("recorded_at",)
    readonly_fields = ("user", "game", "rating_before", "rating_after", "delta", "recorded_at")
