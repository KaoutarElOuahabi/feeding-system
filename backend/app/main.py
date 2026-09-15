"""FastAPI application factory: middleware, structured logging, routers, and
consistent error handling.
"""

from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from slowapi.middleware import SlowAPIMiddleware

from app.core.api_prefix import APIPrefixStripMiddleware
from app.core.config import settings
from app.core.errors import register_exception_handlers
from app.core.logging import RequestIDMiddleware, configure_logging
from app.core.rate_limit import limiter
from app.routers import (
    admin,
    auth,
    control,
    daily_plan,
    health,
    imports,
    lines,
    materials,
    materials_manage,
    plan_manage,
    part_numbers,
    procurement,
    requests,
    setup,
    stock,
    stock_manage,
    stock_control,
    users,
    warehouse,
)


def create_app() -> FastAPI:
    configure_logging()

    app = FastAPI(title=settings.app_name, version=settings.app_version)

    # Rate limiting (slowapi): limiter + middleware. The 429 handler is
    # registered with the other consistent error handlers below.
    app.state.limiter = limiter
    app.add_middleware(SlowAPIMiddleware)

    # CORS locked to the configured frontend origin(s).
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(RequestIDMiddleware)

    # Added last == outermost: rewrite same-origin ``/api/*`` production calls to
    # the root API routes before any other middleware or routing runs. No-op for
    # dev (Vite already strips ``/api``), tests, the ``/health`` healthcheck, and
    # the SPA's ``/`` + ``/assets`` paths.
    app.add_middleware(APIPrefixStripMiddleware)

    # Every error returns {"detail": "...", "code": "..."}.
    register_exception_handlers(app)

    # Routers.
    app.include_router(health.router)
    app.include_router(setup.router)
    app.include_router(auth.router)
    app.include_router(users.router)
    app.include_router(lines.router)
    app.include_router(part_numbers.router)
    app.include_router(materials.router)
    app.include_router(daily_plan.router)
    app.include_router(requests.router)
    app.include_router(warehouse.router)
    app.include_router(admin.router)
    app.include_router(procurement.router)
    app.include_router(control.router)
    app.include_router(imports.router)
    app.include_router(stock.router)
    app.include_router(stock_manage.router)
    app.include_router(materials_manage.router)
    app.include_router(plan_manage.router)
    app.include_router(stock_control.router)

    # Serve the built React SPA (frontend/dist) as static files at "/". The Vite
    # build emits index.html plus a hashed /assets bundle, so we mount the assets
    # directory and serve index.html at the root. We deliberately avoid a greedy
    # mount at "/" (it would shadow any route and swallow unknown API paths,
    # breaking the consistent JSON 404 shape). Guarded on existence so the app
    # still boots in test/CI environments where the frontend hasn't been built;
    # the path is resolved relative to this file, so it works regardless of the
    # process working directory.
    frontend_dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    assets_dir = frontend_dist / "assets"
    index_html = frontend_dist / "index.html"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")
    if index_html.is_file():

        @app.get("/", include_in_schema=False)
        def serve_spa() -> FileResponse:
            return FileResponse(
                index_html,
                headers={"Cache-Control": "no-cache, must-revalidate"},
            )

        # Catch-all, registered LAST (after every API router) so it only sees paths
        # nothing else matched. A browser refresh on a client-side route like
        # ``/board`` or ``/stock-control`` hits the server directly; without this it
        # would 404. We return index.html so React Router can render the route.
        # Real API paths (``/api/*``) and the static ``/assets`` bundle, plus the
        # ``/health`` and ``/setup`` endpoints, must NOT be swallowed — an unknown
        # one of those still gets the consistent JSON 404, not the SPA shell.
        @app.get("/{full_path:path}", include_in_schema=False)
        def serve_spa_fallback(full_path: str, request: Request) -> FileResponse:
            # ``api_call`` is set by APIPrefixStripMiddleware for ``/api/*`` requests
            # (the prefix is already stripped by the time routing reaches here), so an
            # unknown API path returns the consistent JSON 404 instead of the SPA shell.
            # Assets/health/setup are likewise never served the SPA.
            path = (full_path or "").strip("/")
            if (
                request.scope.get("api_call")
                or path.startswith("api/")
                or path == "api"
                or path.startswith("assets/")
                or path in {"health", "setup"}
            ):
                raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")
            return FileResponse(
                index_html,
                headers={"Cache-Control": "no-cache, must-revalidate"},
            )

    return app


app = create_app()
