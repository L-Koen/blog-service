"""Tests for the LLM gateway: access levels, admin gating, and proxying."""

from unittest.mock import MagicMock, patch

import pytest
from django.contrib.auth.models import User
from django.urls import reverse
from django.test import Client

from llm.models import UserAccess, user_can_access_llm, user_can_manage_blog

LLM_URL = "/blog/llm/"


def test_post_proxy_not_blocked_by_csrf(user_llm_only):
    """Regression: the llama-swap UI POSTs (chat, API calls) carry no Django
    CSRF token, so the proxy view must be csrf_exempt or every POST 403s."""
    csrf_client = Client(enforce_csrf_checks=True)
    csrf_client.force_login(user_llm_only)
    with patch("llm.views.requests.request") as mock_request:
        upstream = MagicMock()
        upstream.status_code = 200
        upstream.headers = {"Content-Length": "2", "Content-Type": "text/plain"}
        upstream.content = b"ok"
        mock_request.return_value = upstream
        resp = csrf_client.post(
            LLM_URL + "v1/chat", data="{}", content_type="application/json"
        )
    assert resp.status_code == 200
    assert mock_request.called


def login(client, username, password):
    """Log in through the real admin login form (axes needs the request)."""
    resp = client.post(
        reverse("admin:login"), {"username": username, "password": password}
    )
    assert resp.status_code == 302, f"login failed: {resp.status_code}"


POSTS_ADMIN_URL = "/blog/admin/posts/post/"


@pytest.fixture
def user_blog_only(db):
    user = User.objects.create_user("blogmanager", password="pass12345", is_staff=True)
    UserAccess.objects.create(user=user, level=UserAccess.Level.BLOG_ONLY)
    return user


@pytest.fixture
def user_llm_only(db):
    user = User.objects.create_user("llmuser", password="pass12345", is_staff=True)
    UserAccess.objects.create(user=user, level=UserAccess.Level.LLM_ONLY)
    return user


@pytest.fixture
def user_both(db):
    user = User.objects.create_user("bothuser", password="pass12345", is_staff=True)
    UserAccess.objects.create(user=user, level=UserAccess.Level.BOTH)
    return user


@pytest.fixture
def plain_user(db):
    return User.objects.create_user("plain", password="pass12345", is_staff=True)


class TestAccessHelpers:
    def test_superuser_has_all_access(self, db):
        user = User.objects.create_superuser("root", password="x")
        assert user_can_manage_blog(user)
        assert user_can_access_llm(user)

    def test_blog_only(self, user_blog_only):
        assert user_can_manage_blog(user_blog_only)
        assert not user_can_access_llm(user_blog_only)

    def test_llm_only(self, user_llm_only):
        assert user_can_access_llm(user_llm_only)
        assert not user_can_manage_blog(user_llm_only)

    def test_both(self, user_both):
        assert user_can_manage_blog(user_both)
        assert user_can_access_llm(user_both)

    def test_plain_user_has_no_extra_access(self, plain_user):
        assert not user_can_manage_blog(plain_user)
        assert not user_can_access_llm(plain_user)

    def test_anonymous_has_no_access(self, db):
        from django.contrib.auth.models import AnonymousUser

        assert not user_can_manage_blog(AnonymousUser())
        assert not user_can_access_llm(AnonymousUser())


class TestLlmProxyAccess:
    def test_anonymous_redirected_to_login(self, client):
        resp = client.get(LLM_URL)
        assert resp.status_code == 302
        assert resp.url.startswith(reverse("admin:login"))

    def test_next_param_uses_https_behind_proxy(self, client):
        # Regression: without SECURE_PROXY_SSL_HEADER the next param was
        # http://..., sending users to a URL Cloudflare can't serve (522).
        resp = client.get(LLM_URL, HTTP_X_FORWARDED_PROTO="https")
        assert resp.status_code == 302
        assert "next=https://" in resp.url

    def test_plain_user_forbidden(self, client, plain_user):
        login(client, "plain", "pass12345")
        resp = client.get(LLM_URL)
        assert resp.status_code == 403

    def test_blog_only_user_forbidden(self, client, user_blog_only):
        login(client, "blogmanager", "pass12345")
        resp = client.get(LLM_URL)
        assert resp.status_code == 403

    @patch("llm.views.requests.request")
    def test_llm_only_user_can_view(self, mock_request, client, user_llm_only):
        upstream = MagicMock()
        upstream.status_code = 200
        upstream.headers = {"Content-Type": "text/html"}
        upstream.iter_content.return_value = iter([b"<html>llama-swap</html>"])
        mock_request.return_value = upstream

        login(client, "llmuser", "pass12345")
        resp = client.get(LLM_URL)
        assert resp.status_code == 200
        body = b"".join(resp.streaming_content)
        assert b"llama-swap" in body

    @patch("llm.views.requests.request")
    def test_superuser_can_view(self, mock_request, client, db):
        User.objects.create_superuser("root", password="x")
        upstream = MagicMock()
        upstream.status_code = 200
        upstream.headers = {"Content-Type": "text/html"}
        upstream.content = b"ok"
        mock_request.return_value = upstream

        login(client, "root", "x")
        resp = client.get(LLM_URL)
        assert resp.status_code == 200

    @patch("llm.views.requests.request")
    def test_tunnel_down_shows_offline_page(self, mock_request, client, user_llm_only):
        import requests as req

        mock_request.side_effect = req.ConnectionError("no tunnel")
        login(client, "llmuser", "pass12345")
        resp = client.get(LLM_URL)
        # 200 so Cloudflare passes our message through (it replaces 502 bodies)
        assert resp.status_code == 200
        assert b"offline" in resp.content
        assert resp["Cache-Control"] == "no-store"

    @patch("llm.views.requests.request")
    def test_subpath_forwarded_to_upstream(self, mock_request, client, user_llm_only):
        upstream = MagicMock()
        upstream.status_code = 200
        upstream.headers = {"Content-Type": "text/html"}
        upstream.content = b"chat page"
        mock_request.return_value = upstream

        login(client, "llmuser", "pass12345")
        client.get("/blog/llm/chat/")
        called_url = mock_request.call_args.kwargs["url"]
        assert called_url.endswith("/chat/")


class TestBlogAdminGating:
    def test_blog_only_user_sees_posts_admin(self, client, user_blog_only):
        login(client, "blogmanager", "pass12345")
        resp = client.get("/blog/admin/posts/post/")
        assert resp.status_code == 200

    def test_llm_only_user_cannot_see_posts_admin(self, client, user_llm_only):
        login(client, "llmuser", "pass12345")
        resp = client.get("/blog/admin/posts/post/")
        assert resp.status_code == 403

    def test_blog_stays_public_for_anonymous(self, client, db):
        resp = client.get("/blog/")
        assert resp.status_code == 200
