"""Cache-Control: no-store for every /api/auth/* response.

Authentication responses can carry session cookies and account details, so no browser
or intermediary cache may store them, whether the outcome was a success or an error.

Two cooperating pieces share one rule (`is_auth_path`) and one value (`NO_STORE`):

* NoStoreMiddleware (this module) covers every response that passes through the
  normal middleware stack: handler results, the Origin check's 403, validation 422s,
  404/405 and HTTPException responses.
* The unhandled-exception handler in app/core/errors.py covers the 500 response.
  Starlette sends that one from ServerErrorMiddleware, which sits OUTSIDE every
  middleware added with add_middleware, so this middleware cannot see it.

Only headers are touched; bodies and status codes are never changed.
"""

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

# Must match API_PREFIX ("/api") + the auth router prefix ("/auth") in app/main.py.
AUTH_PATH_PREFIX = "/api/auth"
NO_STORE = "no-store"


def is_auth_path(path: str) -> bool:
    """True for /api/auth and everything below it (but not e.g. /api/authentic)."""
    return path == AUTH_PATH_PREFIX or path.startswith(AUTH_PATH_PREFIX + "/")


class NoStoreMiddleware:
    """Pure ASGI middleware (no BaseHTTPMiddleware), so streaming and exceptions behave normally."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not is_auth_path(scope.get("path", "")):
            await self.app(scope, receive, send)
            return

        async def send_with_no_store(message: Message) -> None:
            if message["type"] == "http.response.start":
                message.setdefault("headers", [])
                # Assignment REPLACES any existing value, so the header is never duplicated.
                MutableHeaders(scope=message)["Cache-Control"] = NO_STORE
            await send(message)

        await self.app(scope, receive, send_with_no_store)