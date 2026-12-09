from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

from dashboard.views import healthz_view, home_view

urlpatterns = [
    path("admin/", admin.site.urls),
    path("healthz/", healthz_view, name="healthz"),
    path("", home_view, name="home"),
    path("dashboard/", include("dashboard.urls")),
    path("accounts/", include("accounts.urls")),
    path("", include("chess_game.urls")),
    path("online/", include("multiplayer.urls")),
    path("leaderboard/", include("leaderboard.urls")),
    # REST APIs
    path("api/", include("accounts.api_urls")),
    path("api/", include("chess_game.api_urls")),
    path("api/", include("multiplayer.api_urls")),
    path("api/", include("leaderboard.api_urls")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
