"""Strip a leading ``/api`` from the request path before routing.

In production the frontend and backend are served from the same domain by this
one FastAPI app: the SPA calls the API at ``/api/...`` (a relative URL, so it
works without knowing the host). The API routers, however, are registered at the
root (``/auth/login``, ``/health``, ...) so that dev (where Vite proxies ``/api``
to the backend with the prefix stripped), the test suite, and the Railway
``/health`` healthcheck all keep hitting them directly.

This tiny ASGI middleware bridges the two: it rewrites ``/api/auth/login`` to
``/auth/login`` before Starlette routes the request, so the same root routes
serve both the proxied dev traffic and the same-origin production traffic. Paths
that don't start with ``/api`` (the SPA's ``/`` and ``/assets/...``, the bare
``/health`` healthcheck) are passed through untouched.
"""

from starlette.types import ASGIApp, Receive, Scope, Send

_API_PREFIX = "/api"


class APIPrefixStripMiddleware:
    """Rewrite ``/api`` and ``/api/*`` request paths to their root equivalents."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            path = scope.get("path", "")
            if path == _API_PREFIX or path.startswith(_API_PREFIX + "/"):
                new_path = path[len(_API_PREFIX) :] or "/"
                scope = dict(scope)
                scope["path"] = new_path
                # Mark this as an explicit /api call so the SPA catch-all can tell a
                # genuine (but unknown) API request — which must get the JSON 404 —
                # apart from a browser deep-link that should fall back to index.html.
                scope["api_call"] = True
                # Keep raw_path consistent (some routers/inspectors read it).
                if scope.get("raw_path") is not None:
                    scope["raw_path"] = new_path.encode("latin-1")
        await self.app(scope, receive, send)
