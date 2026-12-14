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


@lru_cache
def get_settings() -> Settings:
    return Settings()
