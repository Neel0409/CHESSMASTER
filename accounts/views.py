from django.contrib import messages
from django.contrib.auth import get_user_model, login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from rest_framework import permissions, status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from chess_game.models import ChessGame

from .forms import (
    ProfileUpdateForm,
    RegistrationForm,
    StyledAuthenticationForm,
    StyledPasswordChangeForm,
)
from .models import PlayerStatistics, RatingHistory, UserProfile
from .ratelimit import rate_limit
from .serializers import (
    LoginAPISerializer,
    PlayerStatisticsSerializer,
    RatingHistorySerializer,
    RegisterAPISerializer,
    UserProfileSerializer,
)

User = get_user_model()


# -------------------- Web Page Views --------------------


@rate_limit("register", limit=15, window=60)
def register_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard:index")

    if request.method == "POST":
        form = RegistrationForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user)
            UserProfile.objects.filter(user=user).update(is_online=True)
            messages.success(request, f"Welcome to CHESSMASTER, {user.username}!")
            return redirect("dashboard:index")
    else:
        form = RegistrationForm()

    return render(request, "accounts/register.html", {"form": form})


@rate_limit("login", limit=15, window=60)
def login_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard:index")

    if request.method == "POST":
        form = StyledAuthenticationForm(request, data=request.POST)
        if form.is_valid():
            user = form.get_user()
            login(request, user)
            UserProfile.objects.filter(user=user).update(is_online=True)
            messages.success(request, f"Welcome back, {user.username}!")
            next_url = request.POST.get("next") or request.GET.get("next")
            if next_url and next_url.startswith("/"):
                return redirect(next_url)
            return redirect("dashboard:index")
    else:
        form = StyledAuthenticationForm(request)

    return render(
        request,
        "accounts/login.html",
        {"form": form, "next": request.GET.get("next", "")},
    )


def logout_view(request):
    if request.method == "POST":
        if request.user.is_authenticated:
            UserProfile.objects.filter(user=request.user).update(is_online=False)
        logout(request)
        messages.info(request, "You have been logged out.")
        return redirect("home")
    return redirect("home")


@login_required
def my_profile_view(request):
    return profile_view(request, username=request.user.username)


def profile_view(request, username):
    profile_user = get_object_or_404(User, username=username)
    profile, _ = UserProfile.objects.get_or_create(user=profile_user)
    stats, _ = PlayerStatistics.objects.get_or_create(user=profile_user)
    recent_games = (
        ChessGame.objects.filter(
            Q(white_player=profile_user) | Q(black_player=profile_user),
            status=ChessGame.Status.COMPLETED,
        )
        .select_related("white_player", "black_player", "winner")
        .order_by("-end_time")[:10]
    )
    rating_history = RatingHistory.objects.filter(user=profile_user).order_by("-recorded_at")[:15]
    global_rank = PlayerStatistics.objects.filter(rating__gt=stats.rating).count() + 1

    return render(
        request,
        "accounts/profile.html",
        {
            "profile_user": profile_user,
            "profile": profile,
            "stats": stats,
            "recent_games": recent_games,
            "rating_history": rating_history,
            "global_rank": global_rank,
            "is_owner": request.user.is_authenticated and request.user == profile_user,
        },
    )


@login_required
def profile_edit_view(request):
    profile, _ = UserProfile.objects.get_or_create(user=request.user)
    if request.method == "POST":
        form = ProfileUpdateForm(
            request.POST, request.FILES, instance=profile, user=request.user
        )
        if form.is_valid():
            form.save()
            new_email = form.cleaned_data["email"]
            if request.user.email != new_email:
                request.user.email = new_email
                request.user.save(update_fields=["email"])
            messages.success(request, "Profile updated successfully.")
            return redirect("accounts:profile", username=request.user.username)
    else:
        form = ProfileUpdateForm(instance=profile, user=request.user)

    return render(request, "accounts/profile_edit.html", {"form": form, "profile": profile})


@login_required
def password_change_view(request):
    if request.method == "POST":
        form = StyledPasswordChangeForm(request.user, request.POST)
        if form.is_valid():
            user = form.save()
            update_session_auth_hash(request, user)
            messages.success(request, "Your password has been updated.")
            return redirect("accounts:profile", username=request.user.username)
    else:
        form = StyledPasswordChangeForm(request.user)

    return render(request, "accounts/password_change.html", {"form": form})


# -------------------- REST API Views --------------------


class RegisterAPIView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    def post(self, request):
        serializer = RegisterAPISerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        login(request, user)
        UserProfile.objects.filter(user=user).update(is_online=True)
        profile, _ = UserProfile.objects.get_or_create(user=user)
        return Response(
            {
                "message": "Registration successful.",
                "user": UserProfileSerializer(profile).data,
            },
            status=status.HTTP_201_CREATED,
        )


class LoginAPIView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    def post(self, request):
        serializer = LoginAPISerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data["user"]
        login(request, user)
        profile, _ = UserProfile.objects.get_or_create(user=user)
        profile.is_online = True
        profile.save(update_fields=["is_online"])
        return Response(
            {
                "message": "Login successful.",
                "user": UserProfileSerializer(profile).data,
            },
            status=status.HTTP_200_OK,
        )


class LogoutAPIView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        UserProfile.objects.filter(user=request.user).update(is_online=False)
        logout(request)
        return Response({"message": "Logged out successfully."}, status=status.HTTP_200_OK)


class CurrentUserAPIView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        profile, _ = UserProfile.objects.get_or_create(user=request.user)
        return Response(UserProfileSerializer(profile).data, status=status.HTTP_200_OK)


class ProfileAPIView(APIView):
    permission_classes = [permissions.IsAuthenticatedOrReadOnly]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get(self, request, username=None):
        if username:
            target = get_object_or_404(User, username=username)
        else:
            if not request.user.is_authenticated:
                return Response(
                    {"detail": "Authentication credentials were not provided."},
                    status=status.HTTP_401_UNAUTHORIZED,
                )
            target = request.user
        profile, _ = UserProfile.objects.get_or_create(user=target)
        return Response(UserProfileSerializer(profile).data, status=status.HTTP_200_OK)

    def patch(self, request):
        if not request.user.is_authenticated:
            return Response(
                {"detail": "Authentication required."},
                status=status.HTTP_401_UNAUTHORIZED,
            )
        profile, _ = UserProfile.objects.get_or_create(user=request.user)
        serializer = UserProfileSerializer(profile, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data, status=status.HTTP_200_OK)


class PlayerStatsAPIView(APIView):
    permission_classes = [permissions.IsAuthenticatedOrReadOnly]

    def get(self, request, username=None):
        if username:
            target = get_object_or_404(User, username=username)
        else:
            if not request.user.is_authenticated:
                return Response(
                    {"detail": "Authentication required."},
                    status=status.HTTP_401_UNAUTHORIZED,
                )
            target = request.user
        stats, _ = PlayerStatistics.objects.get_or_create(user=target)
        history = RatingHistory.objects.filter(user=target).order_by("-recorded_at")[:20]
        return Response(
            {
                "statistics": PlayerStatisticsSerializer(stats).data,
                "rating_history": RatingHistorySerializer(history, many=True).data,
            },
            status=status.HTTP_200_OK,
        )
