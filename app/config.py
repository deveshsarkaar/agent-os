"""Environment driven settings. No secret ever lives in source."""
import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    database_url: str = os.getenv("DATABASE_URL", "sqlite:///./agentos.db")
    jwt_secret: str = os.getenv("JWT_SECRET", "dev-only-change-me")
    token_ttl_seconds: int = int(os.getenv("TOKEN_TTL_SECONDS", "86400"))
    demo_mode: bool = os.getenv("DEMO_MODE", "1").strip().lower() in ("1", "true", "yes", "on")
    demo_tenant_slug: str = os.getenv("DEMO_TENANT_SLUG", "demo")
    app_version: str = "0.2.0"
    environment: str = os.getenv("ENVIRONMENT", "development")


settings = Settings()
