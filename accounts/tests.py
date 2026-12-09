from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from accounts.models import PlayerStatistics, UserProfile

User = get_user_model()


class AuthenticationTests(TestCase):
    def setUp(self):
        cache.clear()
        self.api_client = APIClient()

    def tearDown(self):
        cache.clear()

    def test_user_registration_web_creates_profile_and_stats(self):
        resp = self.client.post(
            reverse("accounts:register"),
            {
                "username": "alice_chess",
                "email": "alice@example.com",
                "password1": "StrongPass123!",
                "password2": "StrongPass123!",
            },
        )
        self.assertEqual(resp.status_code, 302)
        user = User.objects.get(username="alice_chess")
        self.assertTrue(UserProfile.objects.filter(user=user).exists())
        self.assertTrue(PlayerStatistics.objects.filter(user=user).exists())
        self.assertEqual(user.stats.rating, 1200)

    def test_duplicate_username_and_email_prevented_api(self):
        User.objects.create_user("bob", "bob@example.com", "StrongPass123!")
        resp1 = self.api_client.post(
            "/api/auth/register/",
            {
                "username": "bob",
                "email": "bob2@example.com",
                "password": "StrongPass123!",
                "confirm_password": "StrongPass123!",
            },
            format="json",
        )
        self.assertEqual(resp1.status_code, status.HTTP_400_BAD_REQUEST)

        resp2 = self.api_client.post(
            "/api/auth/register/",
            {
                "username": "bob_new",
                "email": "bob@example.com",
                "password": "StrongPass123!",
                "confirm_password": "StrongPass123!",
            },
            format="json",
        )
        self.assertEqual(resp2.status_code, status.HTTP_400_BAD_REQUEST)

    def test_login_logout_and_current_user_api(self):
        User.objects.create_user("carol", "carol@example.com", "StrongPass123!")

        login_resp = self.api_client.post(
            "/api/auth/login/",
            {"username": "carol", "password": "StrongPass123!"},
            format="json",
        )
        self.assertEqual(login_resp.status_code, status.HTTP_200_OK)

        me_resp = self.api_client.get("/api/auth/me/")
        self.assertEqual(me_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(me_resp.data["username"], "carol")

        logout_resp = self.api_client.post("/api/auth/logout/")
        self.assertEqual(logout_resp.status_code, status.HTTP_200_OK)

        me_after = self.api_client.get("/api/auth/me/")
        self.assertEqual(me_after.status_code, status.HTTP_403_FORBIDDEN)

    def test_login_required_pages_redirect_anonymous(self):
        for route in ("dashboard:index", "multiplayer:lobby", "accounts:profile_edit"):
            resp = self.client.get(reverse(route))
            self.assertEqual(resp.status_code, 302)
            self.assertIn("/accounts/login/", resp.url)

    def test_healthz_endpoint(self):
        resp = self.client.get(reverse("healthz"))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), {"status": "ok"})

    def test_login_rate_limit_enforced(self):
        User.objects.create_user("ratelimited", "rl@example.com", "StrongPass123!")
        for _ in range(15):
            r = self.client.post(
                reverse("accounts:login"),
                {"username": "ratelimited", "password": "wrong"},
            )
            self.assertNotEqual(r.status_code, 429)
        blocked = self.client.post(
            reverse("accounts:login"),
            {"username": "ratelimited", "password": "wrong"},
        )
        self.assertEqual(blocked.status_code, 429)
