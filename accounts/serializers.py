import os

from django.conf import settings
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.password_validation import validate_password
from PIL import Image
from rest_framework import serializers

from .models import PlayerStatistics, RatingHistory, UserProfile

User = get_user_model()


class PlayerStatisticsSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source="user.username", read_only=True)
    win_percentage = serializers.FloatField(read_only=True)

    class Meta:
        model = PlayerStatistics
        fields = (
            "username",
            "rating",
            "best_rating",
            "total_games",
            "wins",
            "losses",
            "draws",
            "ai_games",
            "ai_wins",
            "online_games",
            "online_wins",
            "current_streak",
            "best_streak",
            "win_percentage",
            "updated_at",
        )


class UserProfileSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source="user.username", read_only=True)
    email = serializers.EmailField(source="user.email", read_only=True)
    join_date = serializers.DateTimeField(source="user.date_joined", read_only=True)
    avatar_url = serializers.CharField(read_only=True)
    stats = PlayerStatisticsSerializer(source="user.stats", read_only=True)

    class Meta:
        model = UserProfile
        fields = (
            "username",
            "email",
            "join_date",
            "avatar",
            "avatar_url",
            "bio",
            "country",
            "is_online",
            "last_seen",
            "stats",
        )
        extra_kwargs = {"avatar": {"write_only": True, "required": False}}

    def validate_avatar(self, avatar):
        if not avatar:
            return avatar
        max_bytes = getattr(settings, "MAX_AVATAR_SIZE_MB", 2) * 1024 * 1024
        if avatar.size > max_bytes:
            raise serializers.ValidationError(
                f"Avatar must be smaller than {settings.MAX_AVATAR_SIZE_MB} MB."
            )
        ext = os.path.splitext(avatar.name)[1].lower()
        allowed = getattr(settings, "ALLOWED_AVATAR_EXTENSIONS", {".jpg", ".jpeg", ".png", ".webp"})
        if ext not in allowed:
            raise serializers.ValidationError("Allowed formats: JPG, JPEG, PNG, WEBP.")
        try:
            img = Image.open(avatar)
            img.verify()
            avatar.seek(0)
        except Exception as exc:
            raise serializers.ValidationError("Invalid image file.") from exc
        return avatar


class RegisterAPISerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)
    confirm_password = serializers.CharField(write_only=True)

    def validate_username(self, value):
        value = value.strip()
        if User.objects.filter(username__iexact=value).exists():
            raise serializers.ValidationError("Username is already taken.")
        return value

    def validate_email(self, value):
        value = value.strip().lower()
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError("Email is already registered.")
        return value

    def validate(self, attrs):
        if attrs["password"] != attrs["confirm_password"]:
            raise serializers.ValidationError({"confirm_password": "Passwords do not match."})
        validate_password(attrs["password"])
        return attrs

    def create(self, validated_data):
        return User.objects.create_user(
            username=validated_data["username"],
            email=validated_data["email"],
            password=validated_data["password"],
        )


class LoginAPISerializer(serializers.Serializer):
    username = serializers.CharField()
    password = serializers.CharField(write_only=True)

    def validate(self, attrs):
        user = authenticate(
            request=self.context.get("request"),
            username=attrs["username"],
            password=attrs["password"],
        )
        if not user:
            raise serializers.ValidationError("Invalid username or password.")
        if not user.is_active:
            raise serializers.ValidationError("Account is disabled.")
        attrs["user"] = user
        return attrs


class RatingHistorySerializer(serializers.ModelSerializer):
    class Meta:
        model = RatingHistory
        fields = ("rating_before", "rating_after", "delta", "game_id", "recorded_at")
