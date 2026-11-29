"""Tests for the LLM gateway: access levels, admin gating, and proxying."""

from unittest.mock import MagicMock, patch

import pytest
from django.contrib.auth.models import User
from django.test import Client

from llm.models import UserAccess, user_can_access_llm, user_can_manage_blog

LLM_URL = "/blog/llm/"
POSTS_ADMIN_URL = "/blog/admin/posts/post/"


@pytest.fixture
def user_blog_only(db):
    user = User.objects.create_user("blogmanager", password="pass12345")
    UserAccess.objects.create(user=user, level=UserAccess.Level.BLOG_ONLY)
    return user


@pytest.fixture
def user_llm_only(db):
    user = User.objects.create_user("llmuser", password="pass12345")
    UserAccess.objects.create(user=user, level=UserAccess.Level.LLM_ONLY)
    return user


@pytest.fixture
def user_both(db):
    user = User.objects.create_user("bothuser", password="pass12345")
    UserAccess.objects.create(user=user, level=UserAccess.Level.BOTH)
    return user


@pytest.fixture
def plain_user(db):
    return User.objects.create_user("plain", password="pass12345")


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
        assert "admin/login" in resp.url

    def test_plain_user_forbidden(self, client, plain_user):
        client.login(username="plain", password="pass12345")
        resp = client.get(LLM_URL)
        assert resp.status_code == 403

    def test_blog_only_user_forbidden(self, client, user_blog_only):
        client.login(username="blogmanager", password="pass12345")
        resp = client.get(LLM_URL)
        assert resp.status_code == 403

    @patch("llm.views.requests.request")
    def test_llm_only_user_can_view(self, mock_request, client, user_llm_only):
        upstream = MagicMock()
        upstream.status_code = 200
        upstream.headers = {"Content-Type": "text/html"}
        upstream.iter_content.return_value = iter([b"<html>llama-swap</html>"])
        mock_request.return_value = upstream

        client.login(username="llmuser", password="pass12345")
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

        client.login(username="root", password="x")
        resp = client.get(LLM_URL)
        assert resp.status_code == 200

    @patch("llm.views.requests.request")
    def test_tunnel_down_returns_502(
        self, mock_request, client, user_llm_only
    ):
        import requests as req

        mock_request.side_effect = req.ConnectionError("no tunnel")
        client.login(username="llmuser", password="pass12345")
        resp = client.get(LLM_URL)
        assert resp.status_code == 502
        assert b"offline" in resp.content

    @patch("llm.views.requests.request")
    def test_subpath_forwarded_to_upstream(
        self, mock_request, client, user_llm_only
    ):
        upstream = MagicMock()
        upstream.status_code = 200
        upstream.headers = {"Content-Type": "text/html"}
        upstream.content = b"chat page"
        mock_request.return_value = upstream

        client.login(username="llmuser", password="pass12345")
        client.get("/blog/llm/chat/")
        called_url = mock_request.call_args.kwargs["url"]
        assert called_url.endswith("/chat/")


class TestBlogAdminGating:
    def test_blog_only_user_sees_posts_admin(self, client, user_blog_only):
        user_blog_only.is_staff = True
        user_blog_only.save()
        client.login(username="blogmanager", password="pass12345")
        resp = client.get("/blog/admin/posts/post/")
        assert resp.status_code == 200

    def test_llm_only_user_cannot_see_posts_admin(
        self, client, user_llm_only
    ):
        user_llm_only.is_staff = True
        user_llm_only.save()
        client.login(username="llmuser", password="pass12345")
        resp = client.get("/blog/admin/posts/post/")
        assert resp.status_code == 403

    def test_blog_stays_public_for_anonymous(self, client, db):
        resp = client.get("/blog/")
        assert resp.status_code == 200
