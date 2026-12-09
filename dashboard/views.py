from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db import connection
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import render

from accounts.models import PlayerStatistics, RatingHistory, UserProfile
from chess_game.models import ChessGame
from chess_game.services import get_engine_status
from multiplayer.models import ChessRoom

User = get_user_model()


def healthz_view(request):
    """Lightweight health check endpoint verifying database connectivity."""
    try:
        connection.ensure_connection()
        return JsonResponse({"status": "ok"}, status=200)
    except Exception:
        return JsonResponse({"status": "error"}, status=503)


def home_view(request):
    total_players = User.objects.filter(is_active=True).count()
    total_completed_matches = ChessGame.objects.filter(
        status=ChessGame.Status.COMPLETED
    ).count()
    online_players = UserProfile.objects.filter(is_online=True).count()
    top_players = (
        PlayerStatistics.objects.select_related("user", "user__profile")
        .order_by("-rating", "-wins")[:6]
    )

    return render(
        request,
        "home.html",
        {
            "total_players": total_players,
            "total_completed_matches": total_completed_matches,
            "online_players": online_players,
            "top_players": top_players,
        },
    )


@login_required
def dashboard_view(request):
    profile, _ = UserProfile.objects.get_or_create(user=request.user)
    stats, _ = PlayerStatistics.objects.get_or_create(user=request.user)
    global_rank = PlayerStatistics.objects.filter(rating__gt=stats.rating).count() + 1

    recent_games = (
        ChessGame.objects.filter(
            Q(white_player=request.user) | Q(black_player=request.user) | Q(created_by=request.user)
        )
        .select_related("white_player", "black_player", "winner")
        .order_by("-start_time")[:8]
    )
    active_rooms = (
        ChessRoom.objects.filter(
            Q(host=request.user) | Q(guest=request.user),
            status__in=[ChessRoom.Status.WAITING, ChessRoom.Status.PLAYING],
        )
        .select_related("host", "guest")
        .order_by("-created_at")[:5]
    )
    rating_history = RatingHistory.objects.filter(user=request.user).order_by("-recorded_at")[:10]
    engine_status = get_engine_status()

    return render(
        request,
        "dashboard/index.html",
        {
            "profile": profile,
            "stats": stats,
            "global_rank": global_rank,
            "recent_games": recent_games,
            "active_rooms": active_rooms,
            "rating_history": rating_history,
            "engine_status": engine_status,
        },
    )
