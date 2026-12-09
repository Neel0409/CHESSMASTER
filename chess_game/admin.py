from django.contrib import admin

from .models import ChessGame, ChessMove


class ChessMoveInline(admin.TabularInline):
    model = ChessMove
    extra = 0
    readonly_fields = (
        "ply_number",
        "move_number",
        "player_color",
        "played_by",
        "uci",
        "san",
        "fen_after",
        "is_capture",
        "is_check",
        "is_checkmate",
        "created_at",
    )
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(ChessGame)
class ChessGameAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "game_mode",
        "white_player",
        "black_player",
        "status",
        "result",
        "termination_reason",
        "winner",
        "is_rated",
        "start_time",
    )
    list_filter = ("status", "game_mode", "result", "is_rated", "ai_difficulty")
    search_fields = (
        "id",
        "white_player__username",
        "black_player__username",
        "winner__username",
    )
    readonly_fields = (
        "id",
        "current_fen",
        "pgn_text",
        "result",
        "winner",
        "winner_color",
        "stats_applied",
        "start_time",
        "end_time",
    )
    inlines = [ChessMoveInline]


@admin.register(ChessMove)
class ChessMoveAdmin(admin.ModelAdmin):
    list_display = ("game", "ply_number", "player_color", "san", "uci", "is_check", "is_checkmate", "created_at")
    list_filter = ("player_color", "is_capture", "is_check", "is_checkmate")
    search_fields = ("game__id", "san", "uci", "played_by__username")
    readonly_fields = (
        "game",
        "ply_number",
        "move_number",
        "player_color",
        "played_by",
        "from_square",
        "to_square",
        "promotion",
        "uci",
        "san",
        "fen_after",
        "created_at",
    )
