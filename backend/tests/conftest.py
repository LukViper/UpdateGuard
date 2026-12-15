"""Shared fixtures. External APIs are mocked with httpx.MockTransport serving responses
captured from the real services (tests/fixtures); nothing here reaches the network."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.db.models import Base
from app.db.session import make_engine
from app.schemas.profile import MatchingProfile
from app.services.http import HttpClient

FIXTURES = Path(__file__).parent / "fixtures"


def fixture_text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def fixture_json(name: str):
    return json.loads(fixture_text(name))


class Router:
    """Routes mocked requests by (method, host, path). Unrouted requests return 404 so
    tests fail loudly instead of silently reaching the network."""

    def __init__(self):
        self.routes: dict[tuple[str, str, str], Callable[[httpx.Request], httpx.Response]] = {}
        self.calls: list[httpx.Request] = []

    def add(self, method: str, url: str, handler) -> Router:
        u = httpx.URL(url)
        if not callable(handler):
            payload = handler

            def handler(_req, payload=payload):
                if isinstance(payload, httpx.Response):
                    return payload
                if isinstance(payload, (dict, list)):
                    return httpx.Response(200, json=payload)
                return httpx.Response(200, text=payload)

        self.routes[(method.upper(), u.host, u.path)] = handler
        return self

    def get(self, url: str, handler) -> Router:
        return self.add("GET", url, handler)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        h = self.routes.get((request.method, request.url.host, request.url.path))
        if h is None:
            return httpx.Response(404, text=f"no mock for {request.method} {request.url}")
        return h(request)

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)


@pytest.fixture(autouse=True)
def _reset_rate_limiter():
    from app.core.rate_limit import limiter

    limiter.clear()
    yield
    limiter.clear()


@pytest.fixture
def settings() -> Settings:
    return Settings(
        database_url="sqlite://",
        embedding_backend="hashing",
        author_hash_salt="test-salt",
        scheduler_enabled=False,
        run_migrations_on_startup=False,
        register_rate_limit_per_hour=10_000,
        assess_rate_limit_per_hour=10_000,
        max_active_jobs=1_000,
        expose_docs=True,
        env="test",
        rss_feeds=["https://news.example.test/feed"],
        llm_base_url=None,
        llm_model=None,
        github_token=None,
        reddit_client_id=None,
        reddit_client_secret=None,
        msgraph_tenant_id=None,
        msgraph_client_id=None,
        msgraph_client_secret=None,
        _env_file=None,
    )


@pytest.fixture
def router() -> Router:
    return Router()


@pytest.fixture
def http(settings, router) -> HttpClient:
    return HttpClient(settings, transport=router.transport())


@pytest.fixture
def db() -> Session:
    engine = make_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def fedora_laptop_profile(**os_overrides) -> MatchingProfile:
    """The development machine: ASUS TUF FX506HF, Fedora 44, RTX 2050 + MT7921."""
    os = {
        "family": "linux",
        "name": "Fedora Linux 44 (Workstation Edition)",
        "distro_id": "fedora",
        "distro_like": [],
        "version": "44",
        "kernel_version": "7.3.3-200.fc44.x86_64",
        "architecture": "x86_64",
    }
    os.update(os_overrides)
    return MatchingProfile.model_validate(
        {
            "schema_version": 1,
            "scanned_at": datetime(2026, 11, 27, tzinfo=UTC).isoformat(),
            "os": os,
            "machine_manufacturer": "ASUSTeK COMPUTER INC.",
            "machine_model": "ASUS TUF Gaming F15 FX506HF_FX506HF",
            "machine_family": "ASUS TUF Gaming F15",
            "bios_version": "FX506HF.312",
            "cpu_vendor": "GenuineIntel",
            "cpu_model": "11th Gen Intel(R) Core(TM) i5-11400H @ 2.70GHz",
            "components": [
                {"category": "gpu", "bus": "pci", "vendor_name": "NVIDIA Corporation", "product_name": "GA107 [GeForce RTX 2050]", "vendor_id": "10de", "device_id": "25ad",
                 "driver_name": "nvidia", "driver_version": "620.70.06", "driver_provider": "NVIDIA (open kernel module)"},
                {"category": "gpu", "bus": "pci", "vendor_name": "Intel Corporation", "product_name": "TigerLake-H GT1 [UHD Graphics]", "vendor_id": "8086", "device_id": "9a68",
                 "driver_name": "i915", "driver_version": "7.3.3-200.fc44.x86_64", "driver_in_tree": True},
                {"category": "wifi", "bus": "pci", "vendor_name": "MEDIATEK Corp.", "product_name": "MT7921 802.11ax PCIe Wireless Network Adapter [Filogic 330]",
                 "vendor_id": "14c3", "device_id": "7961", "driver_name": "mt7921e", "driver_version": "7.3.3-200.fc44.x86_64", "driver_in_tree": True},
                {"category": "bluetooth", "bus": "usb", "vendor_name": "IMC Networks", "product_name": "Wireless_Device", "vendor_id": "13d3", "device_id": "3563",
                 "driver_name": "btusb", "driver_version": "7.3.3-200.fc44.x86_64", "driver_in_tree": True},
                {"category": "ethernet", "bus": "pci", "vendor_name": "Realtek Semiconductor Co., Ltd.", "product_name": "RTL8111/8168/8211/8411 PCI Express Gigabit Ethernet Controller",
                 "vendor_id": "10ec", "device_id": "8168", "driver_name": "r8169", "driver_version": "7.3.3-200.fc44.x86_64", "driver_in_tree": True},
            ],
            "packages": [
                {"name": "kernel-core", "version": "7.3.3-200.fc44"},
                {"name": "linux-firmware", "version": "20260916-1.fc44"},
            ],
        }
    )


def windows_profile(build: str = "10.0.26100.4652", display: str = "24H2") -> MatchingProfile:
    return MatchingProfile.model_validate(
        {
            "schema_version": 1,
            "scanned_at": datetime(2026, 11, 27, tzinfo=UTC).isoformat(),
            "os": {"family": "windows", "name": "Microsoft Windows 11 Home", "version": "10.0.26100", "display_version": display, "build": build, "architecture": "x86_64"},
            "machine_manufacturer": "ASUSTeK COMPUTER INC.",
            "machine_model": "ASUS TUF Gaming F15 FX506HF_FX506HF",
            "components": [
                {"category": "gpu", "bus": "pci", "vendor_name": "NVIDIA", "product_name": "NVIDIA GeForce RTX 2050", "vendor_id": "10de", "device_id": "25ad",
                 "driver_name": "nvlddmkm", "driver_version": "32.0.15.6636", "driver_normalized_version": "566.36", "driver_provider": "NVIDIA"},
                {"category": "wifi", "bus": "pci", "vendor_name": "MediaTek, Inc.", "product_name": "MediaTek Wi-Fi 6 MT7921 Wireless LAN Card", "vendor_id": "14c3", "device_id": "7961",
                 "driver_name": "mtkwlex", "driver_version": "3.3.0.908", "driver_provider": "MediaTek, Inc."},
            ],
        }
    )


@pytest.fixture
def fedora_profile() -> MatchingProfile:
    return fedora_laptop_profile()
