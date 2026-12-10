"""Sign up, sign in, refresh, sign out."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response, status
from researchlens_core import Settings, get_logger
from researchlens_core.db.models import User
from researchlens_core.repositories import RefreshTokenRepository, UserRepository
from sqlalchemy.orm import Session

from researchlens_api.deps import AppSettings, CurrentUser, DbSession
from researchlens_api.schemas import (
    LoginRequest,
    SignupRequest,
    TokenResponse,
    UserOut,
    user_out,
)
from researchlens_api.security import (
    InvalidTokenError,
    burn_verification_time,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    needs_rehash,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])
log = get_logger(__name__)

COOKIE_PATH = "/auth"
INVALID_CREDENTIALS = "Incorrect email or password."
SESSION_EXPIRED = "Session expired. Please sign in again."


def _start_session(
    db: Session, user: User, response: Response, settings: Settings
) -> TokenResponse:
    """Issue an access token and set a fresh refresh cookie."""
    refresh = RefreshTokenRepository(db).issue(
        user.id, ttl_seconds=settings.refresh_token_ttl_seconds
    )
    _set_refresh_cookie(
        response,
        create_refresh_token(user.id, refresh.id, refresh.expires_at, settings),
        settings,
    )
    return TokenResponse(
        access_token=create_access_token(user.id, settings),
        expires_in=settings.access_token_ttl_seconds,
        user=user_out(user),
    )


def _set_refresh_cookie(response: Response, token: str, settings: Settings) -> None:
    response.set_cookie(
        key=settings.refresh_cookie_name,
        value=token,
        max_age=settings.refresh_token_ttl_seconds,
        path=COOKIE_PATH,
        httponly=True,
        secure=settings.secure_cookies,
        samesite="lax",
    )


def _clear_refresh_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        key=settings.refresh_cookie_name,
        path=COOKIE_PATH,
        httponly=True,
        secure=settings.secure_cookies,
        samesite="lax",
    )


def _session_expired(settings: Settings) -> HTTPException:
    # The client is told to forget the cookie along with the 401.
    response = Response()
    _clear_refresh_cookie(response, settings)
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=SESSION_EXPIRED,
        headers={"set-cookie": response.headers["set-cookie"]},
    )


@router.post("/signup", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def signup(
    body: SignupRequest, response: Response, db: DbSession, settings: AppSettings
) -> TokenResponse:
    user = UserRepository(db).create(
        email=body.email,
        password_hash=hash_password(body.password),
        display_name=body.display_name,
    )
    tokens = _start_session(db, user, response, settings)
    db.commit()
    log.info("auth.signup", user_id=str(user.id))
    return tokens


@router.post("/login", response_model=TokenResponse)
def login(
    body: LoginRequest, response: Response, db: DbSession, settings: AppSettings
) -> TokenResponse:
    user = UserRepository(db).get_by_email(body.email)
    if user is None:
        burn_verification_time(body.password)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, INVALID_CREDENTIALS)
    if not verify_password(user.password_hash, body.password) or not user.is_active:
        log.info("auth.login_failed", user_id=str(user.id))
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, INVALID_CREDENTIALS)
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)

    tokens = _start_session(db, user, response, settings)
    db.commit()
    log.info("auth.login", user_id=str(user.id))
    return tokens


@router.post("/refresh", response_model=TokenResponse)
def refresh(
    request: Request, response: Response, db: DbSession, settings: AppSettings
) -> TokenResponse:
    """Trade the refresh cookie for a new access token (and a rotated cookie)."""
    rl_refresh = request.cookies.get(settings.refresh_cookie_name)
    if not rl_refresh:
        raise _session_expired(settings)
    try:
        claims = decode_token(rl_refresh, "refresh", settings)
    except InvalidTokenError as exc:
        raise _session_expired(settings) from exc
    if claims.jti is None:
        raise _session_expired(settings)

    rotation = RefreshTokenRepository(db).rotate(
        claims.jti, claims.subject, ttl_seconds=settings.refresh_token_ttl_seconds
    )
    # Commit before deciding: if this was a replayed token, the revocation of
    # the user's other sessions must stick even though we answer 401.
    db.commit()
    if rotation is None:
        log.warning("auth.refresh_rejected", user_id=str(claims.subject))
        raise _session_expired(settings)

    user = db.get(User, rotation.user_id)
    if user is None or not user.is_active:
        raise _session_expired(settings)

    new_token = rotation.new_token
    _set_refresh_cookie(
        response,
        create_refresh_token(user.id, new_token.id, new_token.expires_at, settings),
        settings,
    )
    return TokenResponse(
        access_token=create_access_token(user.id, settings),
        expires_in=settings.access_token_ttl_seconds,
        user=user_out(user),
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request, response: Response, db: DbSession, settings: AppSettings) -> None:
    rl_refresh = request.cookies.get(settings.refresh_cookie_name)
    if rl_refresh:
        try:
            claims = decode_token(rl_refresh, "refresh", settings)
        except InvalidTokenError:
            claims = None
        if claims is not None and claims.jti is not None:
            RefreshTokenRepository(db).revoke(claims.jti)
            db.commit()
    _clear_refresh_cookie(response, settings)


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser) -> UserOut:
    return user_out(user)
