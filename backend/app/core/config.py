"""Application settings, loaded from environment variables (and an optional .env)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


def normalize_database_url(url: str) -> str:
    """Return a SQLAlchemy-usable URL with an explicit Postgres driver.

    Managed Postgres hosts (Railway, Heroku, ...) hand out a bare ``postgresql://``
    URL — and some still use the legacy ``postgres://`` alias, which SQLAlchemy
    rejects entirely. Rewrite either scheme to ``postgresql+psycopg2://`` so the
    raw env value works unchanged. Any other URL (sqlite, an already-qualified
    ``postgresql+psycopg2://``, ...) is returned untouched.
    """
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg2://" + url[len(prefix) :]
    return url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "Feeding System API"
    app_version: str = "0.1.0"
    environment: str = "development"
    log_level: str = "INFO"

    # --- Database ---------------------------------------------------------
    # THE single switch point for the backend database. SQLite by default so
    # the app runs natively with no DB server. To move to SQL Server /
    # PostgreSQL later, change ONLY this URL (and install the matching driver):
    #   SQL Server : mssql+pyodbc://user:pass@host/feeding?driver=ODBC+Driver+18+for+SQL+Server
    #   PostgreSQL : postgresql+psycopg://user:pass@host:5432/feeding
    # A relative sqlite:/// path is resolved against the current working
    # directory — run alembic and uvicorn from the backend/ folder so the file
    # lands in the same place.
    database_url: str = "sqlite:///./feeding.db"

    # --- Authentication (JWT) --------------------------------------------
    # Override jwt_secret_key in production via the environment. The default is
    # for local dev/tests only.
    jwt_secret_key: str = "dev-secret-change-me-in-production"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7
    # slowapi limit expression applied to POST /auth/login.
    login_rate_limit: str = "5/minute"

    # --- CORS -------------------------------------------------------------
    cors_origins: str | list[str] = "http://localhost:5173"

    # --- Error tracking (wired in a later phase) --------------------------
    sentry_dsn: str | None = None

    @property
    def cors_origins_list(self) -> list[str]:
        """Normalise the configured CORS origins into a list for FastAPI."""
        if isinstance(self.cors_origins, list):
            return self.cors_origins
        return [origin.strip() for origin in str(self.cors_origins).split(",") if origin.strip()]

    def model_post_init(self, __context: object) -> None:
        """Fail fast on unsafe production defaults."""
        env = (self.environment or "").strip().lower()
        if env in {"prod", "production"}:
            if self.jwt_secret_key == "dev-secret-change-me-in-production":
                raise ValueError(
                    "Unsafe JWT configuration: set JWT_SECRET_KEY in production."
                )

            origins = self.cors_origins_list
            if not origins:
                raise ValueError(
                    "Unsafe CORS configuration: set at least one CORS origin in production."
                )
            if "*" in origins:
                raise ValueError(
                    "Unsafe CORS configuration: wildcard '*' is not allowed in production."
                )

    @property
    def sqlalchemy_database_uri(self) -> str:
        """Stable, driver-normalized DB URL (the single point Alembic reads).

        Delegates to :func:`normalize_database_url`, so the same scheme fix is
        applied here and at the engine site in ``database.py``.
        """
        return normalize_database_url(self.database_url)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
