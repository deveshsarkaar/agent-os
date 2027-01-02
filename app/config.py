"""Environment driven settings. No secret ever lives in source."""
import os
from dataclasses import dataclass


_ENVIRONMENT = os.getenv("ENVIRONMENT", "development")
# Demo reads are public only behind DEMO_MODE. In production an unset
# DEMO_MODE means OFF, so a deploy that forgets the flag never exposes
# the demo tenant; elsewhere the local demo stays on by default.
_DEMO_DEFAULT = "0" if _ENVIRONMENT.strip().lower() in ("production", "prod") else "1"


@dataclass(frozen=True)
class Settings:
    database_url: str = os.getenv("DATABASE_URL", "sqlite:///./agentos.db")
    jwt_secret: str = os.getenv("JWT_SECRET", "dev-only-change-me")
    token_ttl_seconds: int = int(os.getenv("TOKEN_TTL_SECONDS", "86400"))
    demo_mode: bool = os.getenv("DEMO_MODE", _DEMO_DEFAULT).strip().lower() in ("1", "true", "yes", "on")
    demo_tenant_slug: str = os.getenv("DEMO_TENANT_SLUG", "demo")
    app_version: str = "0.2.0"
    environment: str = _ENVIRONMENT


settings = Settings()
