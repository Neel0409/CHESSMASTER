from django.contrib.auth import get_user_model
from django.core.paginator import Paginator
from django.db.models import Case, F, FloatField, Value, When
from django.shortcuts import get_object_or_404, render
from rest_framework import permissions, status
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import PlayerStatistics

User = get_user_model()


def _get_leaderboard_queryset(search: str = "", sort_by: str = "rating"):
    qs = PlayerStatistics.objects.select_related("user", "user__profile").annotate(
        calc_win_pct=Case(
            When(total_games__gt=0, then=(F("wins") * 100.0) / F("total_games")),
            default=Value(0.0),
            output_field=FloatField(),
        )
    )
    if search:
        qs = qs.filter(user__username__icontains=search)

    sort_map = {
        "rating": ("-rating", "-wins", "user__username"),
        "wins": ("-wins", "-rating", "user__username"),
        "games": ("-total_games", "-rating", "user__username"),
        "win_rate": ("-calc_win_pct", "-wins", "-rating"),
    }
    ordering = sort_map.get(sort_by, sort_map["rating"])
    return qs.order_by(*ordering)


def _global_rank_for_stats(stats: PlayerStatistics) -> int:
    return PlayerStatistics.objects.filter(rating__gt=stats.rating).count() + 1


# -------------------- Web Page View --------------------


def leaderboard_view(request):
    search = request.GET.get("q", "").strip()
    sort_by = request.GET.get("sort", "rating").strip()
    if sort_by not in ("rating", "wins", "games", "win_rate"):
        sort_by = "rating"

    qs = _get_leaderboard_queryset(search=search, sort_by=sort_by)
    paginator = Paginator(qs, 20)
    page_number = request.GET.get("page", 1)
    page_obj = paginator.get_page(page_number)

    start_rank = page_obj.start_index() if paginator.count > 0 else 0
    rows = []
    for idx, stats in enumerate(page_obj.object_list):
        rows.append(
            {
                "rank": start_rank + idx,
                "stats": stats,
                "user": stats.user,
                "profile": getattr(stats.user, "profile", None),
            }
        )

    return render(
        request,
        "leaderboard/index.html",
        {
            "rows": rows,
            "page_obj": page_obj,
            "search": search,
            "sort_by": sort_by,
            "total_players": paginator.count,
        },
    )


# -------------------- REST API Views --------------------


class LeaderboardPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100


class LeaderboardAPIView(APIView):
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        search = request.query_params.get("q", "").strip()
        sort_by = request.query_params.get("sort", "rating").strip()
        qs = _get_leaderboard_queryset(search=search, sort_by=sort_by)

        paginator = LeaderboardPagination()
        page = paginator.paginate_queryset(qs, request)
        start_idx = (paginator.page.number - 1) * paginator.get_page_size(request) + 1

        results = []
        for idx, stats in enumerate(page):
            profile = getattr(stats.user, "profile", None)
            results.append(
                {
                    "rank": start_idx + idx,
                    "username": stats.user.username,
                    "avatar_url": profile.avatar_url if profile else "",
                    "rating": stats.rating,
                    "best_rating": stats.best_rating,
                    "total_games": stats.total_games,
                    "wins": stats.wins,
                    "losses": stats.losses,
                    "draws": stats.draws,
                    "win_percentage": stats.win_percentage,
                }
            )
        return paginator.get_paginated_response(results)


class PlayerRankAPIView(APIView):
    permission_classes = [permissions.AllowAny]

    def get(self, request, username):
        user = get_object_or_404(User, username=username)
        stats, _ = PlayerStatistics.objects.get_or_create(user=user)
        profile = getattr(user, "profile", None)
        return Response(
            {
                "rank": _global_rank_for_stats(stats),
                "username": user.username,
                "avatar_url": profile.avatar_url if profile else "",
                "rating": stats.rating,
                "best_rating": stats.best_rating,
                "total_games": stats.total_games,
                "wins": stats.wins,
                "losses": stats.losses,
                "draws": stats.draws,
                "win_percentage": stats.win_percentage,
            },
            status=status.HTTP_200_OK,
        )
