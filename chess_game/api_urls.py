from django.urls import path

from . import views

urlpatterns = [
    path("engine/status/", views.EngineStatusAPIView.as_view(), name="api_engine_status"),
    path("games/", views.GameListCreateAPIView.as_view(), name="api_games"),
    path("games/<uuid:game_id>/", views.GameDetailAPIView.as_view(), name="api_game_detail"),
    path("games/<uuid:game_id>/move/", views.GameMoveAPIView.as_view(), name="api_game_move"),
    path("games/<uuid:game_id>/ai-move/", views.GameAIMoveAPIView.as_view(), name="api_game_ai_move"),
    path("games/<uuid:game_id>/moves/", views.GameMovesHistoryAPIView.as_view(), name="api_game_moves"),
    path("games/<uuid:game_id>/undo/", views.GameUndoAPIView.as_view(), name="api_game_undo"),
    path("games/<uuid:game_id>/resign/", views.GameResignAPIView.as_view(), name="api_game_resign"),
    path("games/<uuid:game_id>/offer-draw/", views.GameDrawOfferAPIView.as_view(), name="api_game_offer_draw"),
    path("games/<uuid:game_id>/accept-draw/", views.GameDrawAcceptAPIView.as_view(), name="api_game_accept_draw"),
    path("games/<uuid:game_id>/timeout/", views.GameTimeoutAPIView.as_view(), name="api_game_timeout"),
]
