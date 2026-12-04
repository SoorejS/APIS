from pathlib import Path
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Optional
from uuid import UUID


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[2] / ".env", extra="ignore"
    )

    PROJECT_NAME: str = "APIS MVP"
    POSTGRES_USER: str = "apis"
    POSTGRES_PASSWORD: str = "apis_password"
    POSTGRES_SERVER: str = "localhost"
    POSTGRES_PORT: str = "5435"
    POSTGRES_DB: str = "apis_db"
    GEMINI_API_KEY: str = ""
    DATABASE_URL: Optional[str] = None
    ENVIRONMENT: str = "development"
    APIS_API_KEY: str = ""
    APIS_SCOPED_KEYS: list[dict] = Field(default_factory=list)
    CORS_ORIGINS: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])
    REQUESTS_PER_MINUTE: int = Field(default=120, ge=1, le=10000)
    DAILY_GENERATION_LIMIT: int = Field(default=10000, ge=1)
    PROVIDER_TIMEOUT_SECONDS: float = Field(default=30, gt=0, le=120)
    MAX_OUTPUT_TOKENS: int = Field(default=1024, ge=64, le=8192)
    MAX_CONCURRENT_PROVIDER_CALLS: int = Field(default=8, ge=1, le=64)
    MAX_PROVIDER_INPUT_BYTES: int = Field(default=128000, ge=16000, le=1000000)
    OPENAI_API_KEY: str = ""
    ANTHROPIC_API_KEY: str = ""
    OPENAI_MODEL: str = "gpt-4o-mini"
    GEMINI_MODEL: str = "gemini-3.6-flash"
    CLAUDE_MODEL: str = "claude-sonnet-4-5"
    OLLAMA_MODEL: str = "llama3"
    CANARY_MIN_SAMPLES: int = Field(default=20, ge=5)
    CANARY_MIN_QUALITY_SAMPLES: int = Field(default=5, ge=3)
    CANARY_OBSERVATION_SECONDS: int = Field(default=300, ge=0)
    WORKER_POLL_SECONDS: float = Field(default=2, gt=0)
    JOB_LEASE_SECONDS: int = Field(default=300, ge=30)
    MAX_ACTIVE_JOBS: int = Field(default=10, ge=1)
    INTERACTION_RETENTION_DAYS: int = Field(default=90, ge=1)

    @model_validator(mode="after")
    def validate_security(self):
        if self.ENVIRONMENT == "production" and len(self.APIS_API_KEY) < 32:
            raise ValueError("Production requires an APIS_API_KEY of at least 32 characters")
        if "*" in self.CORS_ORIGINS:
            raise ValueError("CORS_ORIGINS must contain explicit trusted origins")
        for item in self.APIS_SCOPED_KEYS:
            if len(item.get("token", "")) < 32 or item.get("role") not in {
                "reader",
                "runtime",
                "admin",
            }:
                raise ValueError("Scoped keys require a strong token and a registered role")
            if not item.get("namespace_ids"):
                raise ValueError("Scoped keys must identify allowed namespace UUIDs")
            for namespace_id in item["namespace_ids"]:
                UUID(str(namespace_id))
        return self

    @property
    def SQLALCHEMY_DATABASE_URI(self) -> str:
        from sqlalchemy.engine import make_url, URL

        if self.DATABASE_URL:
            url = make_url(self.DATABASE_URL)
            if (
                url.drivername.startswith("sqlite")
                and url.database
                and url.database != ":memory:"
                and not Path(url.database).is_absolute()
            ):
                url = url.set(
                    database=(Path(__file__).resolve().parents[2] / url.database)
                    .resolve()
                    .as_posix()
                )
            return url.render_as_string(hide_password=False)
        return URL.create(
            "postgresql",
            username=self.POSTGRES_USER,
            password=self.POSTGRES_PASSWORD,
            host=self.POSTGRES_SERVER,
            port=int(self.POSTGRES_PORT),
            database=self.POSTGRES_DB,
        ).render_as_string(hide_password=False)


settings = Settings()
