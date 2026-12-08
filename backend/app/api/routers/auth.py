"""Authentication endpoints (checkpoint 2B-2a): register and login.

POST /api/auth/register   201  {"user": {id, full_name, email}} + session cookies
POST /api/auth/login      200  same body and cookies

/me and /logout arrive in checkpoint 2B-2b.

The Origin/Referer check is applied app-wide (app/main.py). CSRF *token* enforcement
is added in Module 2C; the csrf_token cookie is already issued so 2C only has to
start validating it.

"Cache-Control: no-store" for every /api/auth/* response (successes AND errors) is
applied centrally by NoStoreMiddleware (app/core/cache_control.py), not here.
"""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.schemas.auth import AuthResponse, LoginRequest, RegisterRequest, UserOut
from app.services.auth_service import (
    EmailAlreadyRegisteredError,
    InvalidCredentialsError,
    IssuedSession,
    authenticate_user,
    register_user,
)

router = APIRouter(prefix="/auth", tags=["auth"])

EMAIL_TAKEN_MESSAGE = "An account with this email already exists."
INVALID_CREDENTIALS_MESSAGE = "Invalid email or password."


def _client_ip(request: Request) -> str | None:
    # X-Forwarded-For is NOT trusted: no reverse proxy is configured yet.
    return request.client.host if request.client else None


def set_auth_cookies(response: Response, issued: IssuedSession, settings: Settings) -> None:
    """Attach the session cookie (HttpOnly) and the CSRF cookie (readable by JavaScript).

    No Domain attribute is set, so cookies are host-only.
    """
    secure = settings.use_secure_cookies
    response.set_cookie(
        key=settings.session_cookie_name,
        value=issued.token,
        max_age=issued.max_age,
        path="/",
        secure=secure,
        httponly=True,
        samesite=settings.cookie_samesite,
    )
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=issued.csrf_token,
        max_age=issued.max_age,
        path="/",
        secure=secure,
        httponly=False,  # the frontend must be able to read it (double-submit pattern)
        samesite=settings.cookie_samesite,
    )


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