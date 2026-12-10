"""Sign-up, sign-in, tokens and refresh rotation."""

from __future__ import annotations

import datetime as dt
import uuid

import jwt
from researchlens_core.config import get_settings
from researchlens_core.db.models import RefreshToken, User
from researchlens_core.db.session import session_scope
from sqlalchemy import select

PASSWORD = "correct horse battery"


def _signup(api, email="ada@example.com", password=PASSWORD, **extra):
    return api.post("/auth/signup", json={"email": email, "password": password, **extra})


def test_signup_returns_an_access_token_and_a_refresh_cookie(api):
    response = _signup(api, display_name="Ada")
    assert response.status_code == 201
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == get_settings().access_token_ttl_seconds
    assert body["user"]["email"] == "ada@example.com"
    assert body["user"]["display_name"] == "Ada"

    cookie = response.headers["set-cookie"]
    assert "rl_refresh=" in cookie
    assert "HttpOnly" in cookie
    assert "Path=/auth" in cookie
    assert "samesite=lax" in cookie.lower()

    me = api.get("/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.status_code == 200
    assert me.json()["id"] == body["user"]["id"]


def test_passwords_are_stored_as_argon2_hashes(api):
    _signup(api)
    with session_scope() as session:
        user = session.scalar(select(User).where(User.email == "ada@example.com"))
        assert user is not None
        assert user.password_hash.startswith("$argon2id$")
        assert PASSWORD not in user.password_hash


def test_emails_are_normalized_and_unique(api):
    assert _signup(api, email="Ada@Example.com").json()["user"]["email"] == "ada@example.com"
    duplicate = _signup(api, email="ADA@example.COM")
    assert duplicate.status_code == 409
    assert "already exists" in duplicate.json()["detail"]


def test_signup_validates_its_input(api):
    assert _signup(api, password="short").status_code == 422
    assert _signup(api, email="not-an-email").status_code == 422
    assert _signup(api, password="x" * 257).status_code == 422


def test_login_with_correct_credentials(api):
    _signup(api)
    response = api.post("/auth/login", json={"email": "ADA@example.com", "password": PASSWORD})
    assert response.status_code == 200
    assert response.json()["access_token"]
    assert "rl_refresh=" in response.headers["set-cookie"]


def test_wrong_password_and_unknown_email_get_the_same_answer(api):
    _signup(api)
    wrong = api.post("/auth/login", json={"email": "ada@example.com", "password": "nope-nope"})
    unknown = api.post("/auth/login", json={"email": "who@example.com", "password": PASSWORD})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_protected_routes_need_a_valid_access_token(api):
    assert api.get("/auth/me").status_code == 401
    assert api.get("/auth/me").headers["www-authenticate"] == "Bearer"
    bad = api.get("/auth/me", headers={"Authorization": "Bearer not.a.jwt"})
    assert bad.status_code == 401


def test_a_refresh_token_is_not_an_access_token(api):
    _signup(api)
    refresh_jwt = api.cookies.get("rl_refresh")
    response = api.get("/auth/me", headers={"Authorization": f"Bearer {refresh_jwt}"})
    assert response.status_code == 401


def test_expired_and_forged_access_tokens_are_rejected(api):
    user_id = _signup(api).json()["user"]["id"]
    settings = get_settings()
    secret = settings.jwt_secret.get_secret_value()
    past = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=5)

    expired = jwt.encode({"sub": user_id, "type": "access", "exp": past}, secret, "HS256")
    forged = jwt.encode(
        {"sub": user_id, "type": "access", "exp": past + dt.timedelta(hours=1)},
        "an-attacker-secret-that-is-long-enough-for-hs256",
        "HS256",
    )
    for token in (expired, forged):
        assert api.get("/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_a_token_for_a_deleted_user_is_rejected(api):
    body = _signup(api).json()
    with session_scope() as session:
        session.delete(session.get(User, uuid.UUID(body["user"]["id"])))
    response = api.get("/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert response.status_code == 401


def test_refresh_rotates_the_cookie(api):
    _signup(api)
    first = api.cookies.get("rl_refresh")

    response = api.post("/auth/refresh")
    assert response.status_code == 200
    assert response.json()["access_token"]
    second = api.cookies.get("rl_refresh")
    assert second and second != first


def _age_rotations(seconds: int) -> None:
    """Pretend every rotation happened ``seconds`` ago (past the grace window)."""
    with session_scope() as session:
        for token in session.scalars(
            select(RefreshToken).where(RefreshToken.revoked_at.isnot(None))
        ):
            token.revoked_at = token.revoked_at - dt.timedelta(seconds=seconds)


def test_a_concurrent_refresh_race_does_not_end_the_session(api):
    _signup(api)
    original = api.cookies.get("rl_refresh")
    assert api.post("/auth/refresh").status_code == 200  # tab A wins
    current = api.cookies.get("rl_refresh")

    api.cookies.clear()
    api.cookies.set("rl_refresh", original, path="/auth")
    assert api.post("/auth/refresh").status_code == 401  # tab B, a moment later

    # Tab A's new token still works: a race is not treated as theft.
    api.cookies.clear()
    api.cookies.set("rl_refresh", current, path="/auth")
    assert api.post("/auth/refresh").status_code == 200


def test_replaying_a_rotated_refresh_token_revokes_every_session(api):
    _signup(api)
    stolen = api.cookies.get("rl_refresh")
    assert api.post("/auth/refresh").status_code == 200
    current = api.cookies.get("rl_refresh")
    _age_rotations(60)

    # The attacker replays the old token: refused...
    api.cookies.clear()
    api.cookies.set("rl_refresh", stolen, path="/auth")
    replay = api.post("/auth/refresh")
    assert replay.status_code == 401
    assert (
        'rl_refresh=""' in replay.headers["set-cookie"]
        or "Max-Age=0" in replay.headers["set-cookie"]
    )

    # ...and the legitimate user's current token died with it.
    api.cookies.clear()
    api.cookies.set("rl_refresh", current, path="/auth")
    assert api.post("/auth/refresh").status_code == 401

    with session_scope() as session:
        live = session.scalars(select(RefreshToken).where(RefreshToken.revoked_at.is_(None))).all()
        assert live == []


def test_refresh_without_a_cookie_is_refused(api):
    assert api.post("/auth/refresh").status_code == 401


def test_logout_revokes_the_refresh_token(api):
    _signup(api)
    token = api.cookies.get("rl_refresh")
    assert api.post("/auth/logout").status_code == 204

    api.cookies.set("rl_refresh", token, path="/auth")
    assert api.post("/auth/refresh").status_code == 401


def test_secure_cookies_outside_local_and_test(monkeypatch):
    from researchlens_core.config import Settings

    assert Settings(app_env="local").secure_cookies is False
    assert Settings(app_env="prod", jwt_secret="a-real-secret").secure_cookies is True


def test_prod_refuses_the_development_jwt_secret():
    import pytest
    from pydantic import ValidationError
    from researchlens_core.config import Settings

    with pytest.raises(ValidationError, match="RL_JWT_SECRET"):
        Settings(app_env="prod")
