"""Tests for django-axes login rate limiting on the admin login page."""

import pytest
from django.urls import reverse

BAD_CREDENTIALS = {"username": "nobody", "password": "wrong-password"}


@pytest.mark.django_db
def test_admin_login_fails_with_bad_credentials(client):
    resp = client.post(reverse("admin:login"), BAD_CREDENTIALS)
    assert resp.status_code == 200  # Login form re-rendered with error


@pytest.mark.django_db
def test_admin_login_lockout_after_failure_limit(client):
    # AXES_FAILURE_LIMIT is 5; newer axes versions return 429, older 403
    lockout_status = None
    for _ in range(10):
        resp = client.post(reverse("admin:login"), BAD_CREDENTIALS)
        if resp.status_code in (403, 429):
            lockout_status = resp.status_code
            break

    assert lockout_status is not None, "login was never locked out"

    # Lockout persists on subsequent attempts
    resp = client.post(reverse("admin:login"), BAD_CREDENTIALS)
    assert resp.status_code == lockout_status
