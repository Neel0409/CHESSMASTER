from rest_framework import serializers

from .models import ChessGame, ChessMove


class ChessMoveSerializer(serializers.ModelSerializer):
    played_by = serializers.CharField(source="played_by.username", read_only=True, default=None)

    class Meta:
        model = ChessMove
        fields = (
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
            "is_capture",
            "is_check",
            "is_checkmate",
            "created_at",
        )


class CreateGameSerializer(serializers.Serializer):
    game_mode = serializers.ChoiceField(
        choices=[ChessGame.GameMode.LOCAL, ChessGame.GameMode.AI],
        default=ChessGame.GameMode.LOCAL,
    )
    ai_difficulty = serializers.ChoiceField(
        choices=ChessGame.Difficulty.choices,
        required=False,
        default=ChessGame.Difficulty.MEDIUM,
    )
    player_color = serializers.ChoiceField(
        choices=[("white", "White"), ("black", "Black"), ("random", "Random")],
        required=False,
        default="white",
    )
    time_control_seconds = serializers.IntegerField(
        min_value=0, max_value=7200, required=False, default=600
    )
    increment_seconds = serializers.IntegerField(
        min_value=0, max_value=120, required=False, default=0
    )


class SubmitMoveSerializer(serializers.Serializer):
    uci = serializers.CharField(max_length=5, required=False, allow_blank=True, default="")
    from_square = serializers.CharField(max_length=2, required=False, allow_blank=True, default="")
    to_square = serializers.CharField(max_length=2, required=False, allow_blank=True, default="")
    promotion = serializers.CharField(max_length=1, required=False, allow_blank=True, default="")

    def validate(self, attrs):
        if not attrs.get("uci") and not (attrs.get("from_square") and attrs.get("to_square")):
            raise serializers.ValidationError(
                "Provide either 'uci' or both 'from_square' and 'to_square'."
            )
        return attrs
