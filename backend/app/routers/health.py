"""Liveness/readiness endpoint for monitoring."""

from fastapi import APIRouter, status
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.core.config import settings
from app.core.database import engine

router = APIRouter(tags=["meta"])


@router.get("/health")
def health() -> JSONResponse:
    """Report service name + version + database status.

    Returns 200 when the database is reachable, 503 otherwise (so uptime
    monitors can treat a DB outage as unhealthy).
    """
    db_ok = True
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001 - any failure means the DB is unhealthy
        db_ok = False

    return JSONResponse(
        status_code=status.HTTP_200_OK if db_ok else status.HTTP_503_SERVICE_UNAVAILABLE,
        content={
            "service": settings.app_name,
            "version": settings.app_version,
            "db": "ok" if db_ok else "error",
        },
    )
