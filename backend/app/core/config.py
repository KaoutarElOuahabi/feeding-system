"""Application settings, loaded from environment variables (and an optional .env)."""

from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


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
    cors_origins: list[str] = ["http://localhost:5173"]

    # --- Error tracking (wired in a later phase) --------------------------
    sentry_dsn: str | None = None

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_cors_origins(cls, value: object) -> object:
        """Allow a comma-separated string in the env var, not just a JSON array."""
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @property
    def sqlalchemy_database_uri(self) -> str:
        """Stable accessor for the DB URL (keeps call sites dialect-agnostic).

        Managed Postgres hosts (Railway, Heroku, ...) hand out a bare
        ``postgresql://`` URL, but SQLAlchemy needs an explicit driver. Rewrite
        it to ``postgresql+psycopg2://`` here — the single point every consumer
        (the app engine *and* Alembic) reads — so the raw env value works
        unchanged for both.
        """
        url = self.database_url
        if url.startswith("postgresql://"):
            url = url.replace("postgresql://", "postgresql+psycopg2://", 1)
        return url


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
