from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All configuration comes from environment variables prefixed with ``UG_`` (or a .env file).

    Third-party credentials are optional: integrations without credentials report an
    ``unavailable`` status instead of failing.
    """

    model_config = SettingsConfigDict(env_prefix="UG_", env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./updateguard.db"
    run_migrations_on_startup: bool = True
    log_level: str = "INFO"
    # "production" disables OpenAPI docs by default and requires a non-default author salt.
    env: str = "development"
    expose_docs: bool | None = None
    # Comma-separated proxies uvicorn may trust for X-Forwarded-* (use "*" only behind a known edge).
    forwarded_allow_ips: str = "127.0.0.1"
    cors_origins: list[str] = [
        "tauri://localhost",
        "http://tauri.localhost",
        "http://localhost:1420",
        "https://updateguard-site.vercel.app",
        "https://updateguard-site.onrender.com",
    ]

    # Salt for hashing community author identifiers (privacy). Set in production.
    author_hash_salt: str = "updateguard-dev-salt"
    # Token required for manual official-resolution updates. Empty disables the endpoint.
    admin_token: str = ""

    # Networking
    http_timeout_seconds: float = 25.0
    http_user_agent: str = "UpdateGuard/0.1 (+https://github.com/updateguard; update risk research)"
    min_request_interval_seconds: float = 1.5
    network_enabled: bool = True

    # Abuse controls (per sliding hour unless noted)
    register_rate_limit_per_hour: int = 20
    assess_rate_limit_per_hour: int = 60
    max_active_jobs: int = 40

    # Collection / background jobs
    scheduler_enabled: bool = True
    collection_interval_minutes: int = 360
    resolution_refresh_interval_minutes: int = 720
    query_cache_ttl_minutes: int = 180
    community_lookback_days: int = 365
    max_results_per_query: int = 20
    job_workers: int = 2

    # Credentials (optional)
    github_token: str | None = None
    reddit_client_id: str | None = None
    reddit_client_secret: str | None = None
    msgraph_tenant_id: str | None = None
    msgraph_client_id: str | None = None
    msgraph_client_secret: str | None = None

    # Optional LLM structured extraction (OpenAI-compatible endpoint, e.g. Ollama).
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    llm_model: str | None = None

    # Embeddings: "auto" uses sentence-transformers when installed, else hashing.
    embedding_backend: str = Field(default="auto", pattern="^(auto|sentence-transformers|hashing)$")
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"

    # JSON object overriding risk weights, e.g. {"issue_severity": 0.35, ...}
    risk_weights: dict[str, float] | None = None

    rss_feeds: list[str] = [
        "https://www.bleepingcomputer.com/feed/",
        "https://www.windowslatest.com/feed/",
        "https://www.phoronix.com/rss.php",
    ]


_DEV_SALT = "updateguard-dev-salt"


@lru_cache
def get_settings() -> Settings:
    return Settings()


def docs_enabled(settings: Settings) -> bool:
    if settings.expose_docs is not None:
        return settings.expose_docs
    return settings.env.lower() != "production"


def validate_settings(settings: Settings) -> None:
    """Fail fast on insecure production configuration."""
    if settings.env.lower() != "production":
        return
    if not settings.author_hash_salt or settings.author_hash_salt == _DEV_SALT:
        raise RuntimeError("UG_AUTHOR_HASH_SALT must be set to a non-default value when UG_ENV=production")
