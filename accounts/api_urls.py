from django.urls import path

from . import views

urlpatterns = [
    path("auth/register/", views.RegisterAPIView.as_view(), name="api_register"),
    path("auth/login/", views.LoginAPIView.as_view(), name="api_login"),
    path("auth/logout/", views.LogoutAPIView.as_view(), name="api_logout"),
    path("auth/me/", views.CurrentUserAPIView.as_view(), name="api_me"),
    path("profile/", views.ProfileAPIView.as_view(), name="api_profile_self"),
    path("profile/stats/", views.PlayerStatsAPIView.as_view(), name="api_stats_self"),
    path("profile/<str:username>/", views.ProfileAPIView.as_view(), name="api_profile_user"),
    path("profile/<str:username>/stats/", views.PlayerStatsAPIView.as_view(), name="api_stats_user"),
]
