"""FastAPI application factory.

Phase 1/2 scaffold: middleware + structured logging wired up; no business
routers or auth yet (those arrive in later phases). A single temporary root
endpoint is included so `docker compose up` can be verified — the real
`/health` endpoint is added in Phase 7.
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

from app.core.config import settings
from app.core.logging import RequestIDMiddleware, configure_logging
from app.core.rate_limit import limiter
from app.routers import auth, lines, materials, part_numbers, requests, users, warehouse


def create_app() -> FastAPI:
    configure_logging()

    app = FastAPI(title=settings.app_name)

    # Rate limiting (slowapi): register the limiter + 429 handler + middleware.
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
    app.add_middleware(SlowAPIMiddleware)

    # CORS locked to the configured frontend origin(s).
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(RequestIDMiddleware)

    # Routers. The /health endpoint + error handlers come in Phase 7.
    app.include_router(auth.router)
    app.include_router(users.router)
    app.include_router(lines.router)
    app.include_router(part_numbers.router)
    app.include_router(materials.router)
    app.include_router(requests.router)
    app.include_router(warehouse.router)

    @app.get("/", tags=["meta"])
    def root() -> dict[str, str]:
        # TEMPORARY boot check so the running stack can be verified.
        # Replace with the real /health endpoint in Phase 7.
        return {"service": settings.app_name, "status": "ok"}

    return app


app = create_app()
