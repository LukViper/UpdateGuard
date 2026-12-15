"""Security regressions: URL sanitization, catalog poisoning, rate limits, docs gating."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, docs_enabled, validate_settings
from app.core.urls import (
    DEFAULT_FWUPD_DETAILS,
    sanitize_public_url,
    sanitize_release_url,
    trusted_fwupd_details_url,
)
from app.main import create_app
from app.schemas.profile import MatchingProfile
from app.services.discovery.firmware import LvfsFwupdAdapter


def test_trusted_fwupd_url_rejects_phishing():
    assert trusted_fwupd_details_url("https://evil.example/phish") == DEFAULT_FWUPD_DETAILS
    assert trusted_fwupd_details_url("javascript:alert(1)") == DEFAULT_FWUPD_DETAILS
    assert trusted_fwupd_details_url("https://fwupd.org/lvfs/devices/foo") == "https://fwupd.org/lvfs/devices/foo"
    assert trusted_fwupd_details_url("https://cdn.fwupd.org/downloads/x") == "https://cdn.fwupd.org/downloads/x"
    assert trusted_fwupd_details_url("https://user:pass@fwupd.org/") == DEFAULT_FWUPD_DETAILS


def test_sanitize_release_url_blocks_dangerous_schemes():
    assert sanitize_release_url("javascript:alert(1)") is None
    assert sanitize_release_url("data:text/html,hi") is None
    assert sanitize_release_url("ms-settings:windowsupdate") == "ms-settings:windowsupdate"
    assert sanitize_public_url("http://download.nvidia.com/x", allow_http=True) == "http://download.nvidia.com/x"
    assert sanitize_public_url("http://download.nvidia.com/x", allow_http=False) is None


def test_firmware_adapter_ignores_client_poisoned_details_url():
    profile = MatchingProfile.model_validate(
        {
            "schema_version": 1,
            "scanned_at": "2026-11-27T00:00:00Z",
            "os": {"family": "linux", "name": "Fedora", "architecture": "x86_64"},
            "firmware_updates": [
                {
                    "device_name": "System Firmware",
                    "current_version": "1",
                    "available_version": "2",
                    "vendor": "Lenovo",
                    "details_url": "https://evil.example/install-malware",
                    "source": "fwupdmgr",
                }
            ],
        }
    )
    cands = LvfsFwupdAdapter().discover(profile, http=None)  # type: ignore[arg-type]
    assert len(cands) == 1
    assert cands[0].official_url == DEFAULT_FWUPD_DETAILS
    assert "evil" not in (cands[0].install_url or "")


def test_docs_disabled_in_production(tmp_path):
    from app.services.pipeline import Pipeline

    assert docs_enabled(Settings(env="production", expose_docs=None, author_hash_salt="prod-salt", _env_file=None)) is False
    settings = Settings(
        database_url=f"sqlite:///{tmp_path}/docs.db",
        env="production",
        expose_docs=None,
        author_hash_salt="prod-salt-not-default",
        scheduler_enabled=False,
        run_migrations_on_startup=True,
        embedding_backend="hashing",
        _env_file=None,
    )
    app = create_app(settings, pipeline_factory=lambda: Pipeline(settings), start_scheduler=False)
    with TestClient(app) as client:
        assert client.get("/docs").status_code == 404
        assert client.get("/openapi.json").status_code == 404
        assert client.get("/health").status_code == 200


def test_production_requires_non_default_salt():
    with pytest.raises(RuntimeError, match="UG_AUTHOR_HASH_SALT"):
        validate_settings(Settings(env="production", author_hash_salt="updateguard-dev-salt", _env_file=None))


def test_register_rate_limit(settings, tmp_path, router):
    from app.core.rate_limit import limiter
    from app.services.pipeline import Pipeline

    settings.database_url = f"sqlite:///{tmp_path}/rl.db"
    settings.run_migrations_on_startup = True
    settings.register_rate_limit_per_hour = 2
    settings.assess_rate_limit_per_hour = 10_000
    limiter.clear()
    app = create_app(settings, pipeline_factory=lambda: Pipeline(settings), start_scheduler=False)
    with TestClient(app) as client:
        assert client.post("/api/v1/devices", json={"platform": "linux"}).status_code == 201
        assert client.post("/api/v1/devices", json={"platform": "linux"}).status_code == 201
        assert client.post("/api/v1/devices", json={"platform": "linux"}).status_code == 429
