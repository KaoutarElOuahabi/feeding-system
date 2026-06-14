"""Database engine, session factory, and the declarative Base.

All dialect-specific wiring lives HERE (and in config). The rest of the app is
database-agnostic — switching to SQL Server / PostgreSQL later only requires
changing ``DATABASE_URL`` and installing the matching driver.

A deterministic naming convention is attached to the metadata so that
constraints/indexes get stable names — important for clean, reversible
Alembic migrations.
"""

from collections.abc import Generator

from sqlalchemy import MetaData, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import normalize_database_url, settings

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


# Normalize the scheme at the exact point the URL becomes an engine: a bare
# postgresql:// (or legacy postgres://) from a managed host like Railway is
# rewritten to the explicit postgresql+psycopg2:// driver SQLAlchemy requires.
# This runs at import, BEFORE create_engine below — so the engine is always built
# from a URL with a driver SQLAlchemy can load.
_db_url = normalize_database_url(settings.database_url)

_is_sqlite = _db_url.startswith("sqlite")

# SQLite needs check_same_thread=False to be usable across FastAPI's threadpool.
# Other dialects take no special connect args.
_connect_args = {"check_same_thread": False} if _is_sqlite else {}

engine = create_engine(
    _db_url,
    pool_pre_ping=True,
    future=True,
    connect_args=_connect_args,
)


@event.listens_for(engine, "connect")
def _configure_sqlite(dbapi_connection: object, _record: object) -> None:
    """Per-connection SQLite setup (no-op on every other dialect):

    - foreign_keys=ON: SQLite ignores FKs (incl. ON DELETE CASCADE) otherwise.
    - busy_timeout: make a connection wait for a write lock instead of failing
      immediately with "database is locked" — needed for the warehouse scan
      concurrency guard to serialize cleanly.
    """
    if engine.dialect.name == "sqlite":
        cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()


SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    expire_on_commit=False,
    class_=Session,
)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency that yields a database session and always closes it."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
