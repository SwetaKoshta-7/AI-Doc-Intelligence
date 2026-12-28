"""Reusable FastAPI dependencies.

get_current_user is the single way every protected endpoint (documents, chat,
workspaces in later stages) identifies the caller: it resolves the session cookie to
a User or answers 401 "Not authenticated.".
"""

from datetime import datetime, timezone

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models import User
from app.services.auth_service import get_session_user

NOT_AUTHENTICATED_MESSAGE = "Not authenticated."


def get_current_user(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> User:
    """Return the authenticated user, or raise 401.

    A missing, unknown, tampered, expired or revoked session and an inactive or deleted
    user all produce the SAME response, so a caller learns nothing about why.
    The cookie value is never logged. Database errors are not converted into 401s.
    """
    user = get_session_user(
        db,
        request.cookies.get(settings.session_cookie_name),
        datetime.now(timezone.utc),
    )
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail=NOT_AUTHENTICATED_MESSAGE
        )
    return user