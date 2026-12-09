from django.urls import path

from . import views

app_name = "chess_game"

urlpatterns = [
    path("play/", views.play_local_view, name="play_local"),
    path("computer/", views.play_ai_view, name="play_ai"),
    path("game/<uuid:game_id>/", views.game_detail_view, name="game_detail"),
]
