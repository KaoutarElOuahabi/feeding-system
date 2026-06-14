"""FastAPI application factory: middleware, structured logging, routers, and
consistent error handling.
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi.middleware import SlowAPIMiddleware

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
    part_numbers,
    procurement,
    requests,
    stock,
    unplanned,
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
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(RequestIDMiddleware)

    # Every error returns {"detail": "...", "code": "..."}.
    register_exception_handlers(app)

    # Routers.
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(users.router)
    app.include_router(lines.router)
    app.include_router(part_numbers.router)
    app.include_router(materials.router)
    app.include_router(daily_plan.router)
    app.include_router(requests.router)
    app.include_router(unplanned.router)
    app.include_router(warehouse.router)
    app.include_router(admin.router)
    app.include_router(procurement.router)
    app.include_router(control.router)
    app.include_router(imports.router)
    app.include_router(stock.router)

    return app


app = create_app()
