"""Authentication endpoints: register, login, me and logout.

POST /api/auth/register   201  {"user": {id, full_name, email}} + session cookies
POST /api/auth/login      200  same body and cookies
GET  /api/auth/me         200  same body; 401 {"detail": "Not authenticated."} otherwise
POST /api/auth/logout     204  empty body; revokes ONLY the presented session and
                               clears both cookies. Idempotent.

The Origin/Referer check is applied app-wide (app/main.py). CSRF *token* enforcement
is added in Module 2C; the csrf_token cookie is already issued so 2C only has to
start validating it.

"Cache-Control: no-store" for every /api/auth/* response (successes AND errors) is
applied centrally by NoStoreMiddleware (app/core/cache_control.py), not here.
"""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models import User
from app.schemas.auth import AuthResponse, LoginRequest, RegisterRequest, UserOut
from app.services.auth_service import (
    EmailAlreadyRegisteredError,
    InvalidCredentialsError,
    IssuedSession,
    authenticate_user,
    register_user,
    revoke_session,
)

router = APIRouter(prefix="/auth", tags=["auth"])

EMAIL_TAKEN_MESSAGE = "An account with this email already exists."
INVALID_CREDENTIALS_MESSAGE = "Invalid email or password."


def _client_ip(request: Request) -> str | None:
    # X-Forwarded-For is NOT trusted: no reverse proxy is configured yet.
    return request.client.host if request.client else None


def _cookie_attributes(settings: Settings) -> dict:
    """Attributes shared by setting AND clearing the auth cookies.

    Browsers ignore a deletion whose Path, Secure or SameSite differ from the original
    cookie, so both operations take their attributes from this one place. No Domain
    attribute is used, so cookies are host-only.
    """
    return {
        "path": "/",
        "secure": settings.use_secure_cookies,
        "samesite": settings.cookie_samesite,
    }


def set_auth_cookies(response: Response, issued: IssuedSession, settings: Settings) -> None:
    """Attach the session cookie (HttpOnly) and the CSRF cookie (readable by JavaScript)."""
    attributes = _cookie_attributes(settings)
    response.set_cookie(
        key=settings.session_cookie_name,
        value=issued.token,
        max_age=issued.max_age,
        httponly=True,
        **attributes,
    )
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=issued.csrf_token,
        max_age=issued.max_age,
        httponly=False,  # the frontend must be able to read it (double-submit pattern)
        **attributes,
    )


def clear_auth_cookies(response: Response, settings: Settings) -> None:
    """Expire both auth cookies (Max-Age=0) with the same attributes they were set with."""
    attributes = _cookie_attributes(settings)
    response.delete_cookie(key=settings.session_cookie_name, httponly=True, **attributes)
    response.delete_cookie(key=settings.csrf_cookie_name, httponly=False, **attributes)


@router.post("/register", status_code=status.HTTP_201_CREATED, response_model=AuthResponse)
def register(
    body: RegisterRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthResponse:
    try:
        user, issued = register_user(
            db,
            full_name=body.full_name,
            email=body.email,
            password=body.password,
            settings=settings,
            now=datetime.now(timezone.utc),
            old_token=request.cookies.get(settings.session_cookie_name),
            ip_address=_client_ip(request),
            user_agent=request.headers.get("user-agent"),
        )
    except EmailAlreadyRegisteredError:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=EMAIL_TAKEN_MESSAGE) from None

    set_auth_cookies(response, issued, settings)  # only after the commit succeeded
    return AuthResponse(user=UserOut.model_validate(user))


@router.post("/login", response_model=AuthResponse)
def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthResponse:
    try:
        user, issued = authenticate_user(
            db,
            email=body.email,
            password=body.password,
            settings=settings,
            now=datetime.now(timezone.utc),
            old_token=request.cookies.get(settings.session_cookie_name),
            ip_address=_client_ip(request),
            user_agent=request.headers.get("user-agent"),
        )
    except InvalidCredentialsError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail=INVALID_CREDENTIALS_MESSAGE
        ) from None

    set_auth_cookies(response, issued, settings)
    return AuthResponse(user=UserOut.model_validate(user))


@router.get("/me", response_model=AuthResponse)
def me(current_user: User = Depends(get_current_user)) -> AuthResponse:
    """The signed-in user. Strictly read-only: no session is created or extended and no
    cookie is set. Only id, full_name and email are returned (UserOut)."""
    return AuthResponse(user=UserOut.model_validate(current_user))


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    """Revoke the presented session (only that one) and clear both cookies.

    No authentication is required, which makes this idempotent: no cookie, a garbage
    token, an unknown token and a repeated logout all return 204. The database change is
    committed BEFORE the cookies are cleared; if revocation fails the error handler
    returns a generic 500 and the cookies are left alone so the client can retry.
    """
    revoke_session(db, request.cookies.get(settings.session_cookie_name))

    response = Response(status_code=status.HTTP_204_NO_CONTENT)  # empty body
    clear_auth_cookies(response, settings)
    return response