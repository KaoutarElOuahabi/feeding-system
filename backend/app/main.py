"""FastAPI application factory.

Phase 1/2 scaffold: middleware + structured logging wired up; no business
routers or auth yet (those arrive in later phases). A single temporary root
endpoint is included so `docker compose up` can be verified — the real
`/health` endpoint is added in Phase 7.
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.core.logging import RequestIDMiddleware, configure_logging


def create_app() -> FastAPI:
    configure_logging()

    app = FastAPI(title=settings.app_name)

    # CORS locked to the configured frontend origin(s).
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(RequestIDMiddleware)

    # Routers are registered in later phases:
    #   auth, lines, part_numbers, materials, requests, warehouse, health.

    @app.get("/", tags=["meta"])
    def root() -> dict[str, str]:
        # TEMPORARY boot check so the running stack can be verified.
        # Replace with the real /health endpoint in Phase 7.
        return {"service": settings.app_name, "status": "ok"}

    return app


app = create_app()
