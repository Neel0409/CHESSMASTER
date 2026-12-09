from rest_framework import serializers

from chess_game.services import get_game_state_payload

from .models import ChessRoom


class CreateRoomSerializer(serializers.Serializer):
    host_color = serializers.ChoiceField(
        choices=[("white", "White"), ("black", "Black"), ("random", "Random")],
        default="white",
    )
    is_public = serializers.BooleanField(default=False)
    is_rated = serializers.BooleanField(default=True)
    allow_spectators = serializers.BooleanField(default=False)
    time_control_seconds = serializers.IntegerField(min_value=60, max_value=7200, default=600)
    increment_seconds = serializers.IntegerField(min_value=0, max_value=60, default=5)


class JoinRoomSerializer(serializers.Serializer):
    room_code = serializers.CharField(max_length=12)


class ChessRoomSerializer(serializers.ModelSerializer):
    host = serializers.CharField(source="host.username", read_only=True)
    guest = serializers.CharField(source="guest.username", read_only=True, default=None)
    game_id = serializers.UUIDField(source="game.id", read_only=True, default=None)
    game = serializers.SerializerMethodField()

    class Meta:
        model = ChessRoom
        fields = (
            "id",
            "room_code",
            "host",
            "guest",
            "host_color",
            "status",
            "is_public",
            "is_rated",
            "allow_spectators",
            "time_control_seconds",
            "increment_seconds",
            "host_connected",
            "guest_connected",
            "game_id",
            "game",
            "created_at",
        )

    def get_game(self, obj):
        if obj.game:
            return get_game_state_payload(obj.game)
        return None
