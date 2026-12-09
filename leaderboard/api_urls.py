from django.urls import path

from . import views

urlpatterns = [
    path("leaderboard/", views.LeaderboardAPIView.as_view(), name="api_leaderboard"),
    path("leaderboard/rank/<str:username>/", views.PlayerRankAPIView.as_view(), name="api_player_rank"),
]
