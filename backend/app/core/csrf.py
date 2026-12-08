"""CSRF defence, layer 1: Origin / Referer verification.

Applied app-wide as a dependency (see app/main.py). Requests that can change state
(everything except GET, HEAD and OPTIONS) must come from a trusted origin:

* If an Origin header is present it must match CORS_ORIGINS. "null" and malformed
  values are rejected, and the Referer is NOT consulted as a second chance.
* Only if Origin is absent is the Referer's origin checked.
* If neither header is present the request is rejected (403).

Origins are compared as (scheme, hostname, port) after normalisation, so letter case
and default ports ("https://x" vs "https://x:443") do not matter.

Layer 2 (the signed double-submit token) is added in Module 2C.
"""

import logging
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
MSG_MISSING = "Missing Origin or Referer header."
MSG_NOT_ALLOWED = "Origin not allowed."

NormalizedOrigin = tuple[str, str, int]  # (scheme, hostname, port)

_DEFAULT_PORTS = {"http": 80, "https": 443}
_MAX_HEADER_LENGTH = 2048


def normalize_origin(value: str | None, *, allow_path: bool = False) -> NormalizedOrigin | None:
    """Parse an origin (or, with allow_path=True, a full URL such as a Referer).

    Returns None for anything that is not a clean http(s) origin: "null", a missing
    scheme or host, credentials in the URL, an unparseable port, and (unless
    allow_path) a path, query or fragment.
    """
    if not value:
        return None
    value = value.strip()
    if not value or len(value) > _MAX_HEADER_LENGTH:
        return None
    try:
        parts = urlsplit(value)
        port = parts.port  # raises ValueError for a non-numeric or out-of-range port
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    if scheme not in _DEFAULT_PORTS:
        return None
    host = parts.hostname
    if not host:
        return None
    if parts.username is not None or parts.password is not None:
        return None
    if not allow_path and (parts.path or parts.query or parts.fragment):
        return None
    return scheme, host.lower(), port if port is not None else _DEFAULT_PORTS[scheme]


def allowed_origins(settings: Settings) -> frozenset[NormalizedOrigin]:
    """The trusted origins from CORS_ORIGINS. Unparseable entries are ignored (fail closed)."""
    result: set[NormalizedOrigin] = set()
    for origin in settings.cors_origin_list:
        normalized = normalize_origin(origin)
        if normalized is not None:
            result.add(normalized)
    return frozenset(result)


def check_request_origin(
    origin: str | None,
    referer: str | None,
    allowed: frozenset[NormalizedOrigin],
) -> str | None:
    """Return None if the request is acceptable, otherwise the rejection message."""
    if origin is not None:
        normalized = normalize_origin(origin)
        return None if normalized is not None and normalized in allowed else MSG_NOT_ALLOWED
    if referer is not None:
        normalized = normalize_origin(referer, allow_path=True)
        return None if normalized is not None and normalized in allowed else MSG_NOT_ALLOWED
    return MSG_MISSING


def verify_origin(request: Request, settings: Settings = Depends(get_settings)) -> None:
    """FastAPI dependency: raises 403 for state-changing requests from untrusted origins."""
    if request.method.upper() in SAFE_METHODS:
        return
    origin = request.headers.get("origin")
    referer = request.headers.get("referer")
    reason = check_request_origin(origin, referer, allowed_origins(settings))
    if reason is None:
        return
    logger.warning(
        "Rejected %s %s: %s (Origin=%.100r, referer_present=%s)",
        request.method, request.url.path, reason, origin, referer is not None,
    )
    raise HTTPException(status_code=403, detail=reason)