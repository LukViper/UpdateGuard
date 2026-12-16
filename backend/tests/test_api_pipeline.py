"""End-to-end API test: real app, real pipeline, migrations, mocked external services."""

from __future__ import annotations

import time

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.db.models import AssessmentEvidence
from app.db.session import session_scope
from app.main import create_app
from app.services.http import HttpClient
from app.services.pipeline import Pipeline
from tests.conftest import fedora_laptop_profile, fixture_json, fixture_text
from tests.test_collectors import RSS


def mock_world(router):
    def bodhi(req):
        return httpx.Response(200, json=fixture_json("bodhi_kernel.json" if req.url.params["packages"] == "kernel" else "bodhi_firmware.json"))

    router.get("https://bodhi.fedoraproject.org/updates/", bodhi)
    router.get("https://download.nvidia.com/XFree86/Linux-x86_64/latest.txt", fixture_text("nvidia_latest.txt"))
    router.add("HEAD", "https://download.nvidia.com/XFree86/Linux-x86_64/620.73.04/NVIDIA-Linux-x86_64-620.73.04.run", httpx.Response(200, headers={"Last-Modified": "Tue, 18 Nov 2026 16:00:00 GMT"}))
    router.get("https://discussion.fedoraproject.org/search.json", fixture_json("discourse_fedora.json"))
    router.get("https://forums.developer.nvidia.com/search.json", {"posts": [], "topics": []})

    def github(req):
        if "openwrt/mt76" in req.url.params["q"]:
            return httpx.Response(200, json=fixture_json("github_mt76.json"))
        return httpx.Response(200, json={"items": []})

    router.get("https://api.github.com/search/issues", github)
    router.get("https://bugzilla.redhat.com/rest/bug", fixture_json("bugzilla_mt7921.json"))
    router.get("https://news.example.test/feed", RSS)


@pytest.fixture
def client(settings, router, tmp_path):
    settings.database_url = f"sqlite:///{tmp_path}/api.db"
    settings.run_migrations_on_startup = True
    mock_world(router)
    http = HttpClient(settings, transport=router.transport())
    app = create_app(settings, pipeline_factory=lambda: Pipeline(settings, http=http), start_scheduler=False)
    with TestClient(app) as c:
        yield c


def register(client, profile=None):
    body = {"platform": "linux", "app_version": "0.1.0", "profile": (profile or fedora_laptop_profile()).model_dump(mode="json")}
    r = client.post("/api/v1/devices", json=body)
    assert r.status_code == 201, r.text
    data = r.json()
    return data["device_id"], {"Authorization": f"Bearer {data['token']}"}


def wait_job(client, job_id, headers, timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = client.get(f"/api/v1/jobs/{job_id}", headers=headers).json()
        if job["status"] in ("succeeded", "failed"):
            return job
        time.sleep(0.1)
    raise AssertionError("job did not finish")


def test_full_flow(client, router):
    device_id, h = register(client)
    base = f"/api/v1/devices/{device_id}"

    # What the server stores is exactly the minimal matching profile.
    stored = client.get(base, headers=h).json()
    assert stored["matching_profile"]["machine_model"] == "ASUS TUF Gaming F15 FX506HF_FX506HF"
    assert "hostname" not in str(stored).lower() and "username" not in str(stored).lower()

    r = client.post(f"{base}/assess", headers=h)
    assert r.status_code == 202
    job = wait_job(client, r.json()["id"], h)
    assert job["status"] == "succeeded", job["error"]
    assert {s["source_key"] for s in job["result"]["discovery"]} >= {"fedora_bodhi", "nvidia_linux"}

    updates = client.get(f"{base}/updates", headers=h).json()
    by_type = {u["component_type"]: u for u in updates["items"]}
    assert set(by_type) == {"kernel", "linux-firmware", "nvidia-driver"}
    kernel = by_type["kernel"]
    assert kernel["target_version"] == "7.3.5-200.fc44" and kernel["current_version"] == "7.3.3-200.fc44"
    for u in updates["items"]:
        a = u["assessment"]
        assert a and a["recommendation"] in ("INSTALL", "CONDITIONAL", "POSTPONE", "AVOID", "INSUFFICIENT_DATA")
        assert 0 <= a["risk_score"] <= 100 and 0 <= a["confidence_score"] <= 100

    detail = client.get(f"{base}/updates/{kernel['id']}", headers=h).json()
    exp = detail["assessment"]["explanation"]
    for key in ("why_score", "reported_problems", "independent_reporters_total", "affected_hardware", "device_match", "official_acknowledgement", "fix_available", "verified_at", "caveats"):
        assert key in exp
    cov = detail["assessment"]["coverage"]
    assert cov["sources"]["reddit"]["status"] == "unavailable"
    assert cov["sources"]["rhbz"]["status"] == "ok"
    assert cov["succeeded"] < cov["applicable"]
    levels = {c["match_level"] for c in detail["compatibility"]}
    assert "exact_component" in levels, levels  # MT7921 bugs from Bugzilla / GitHub
    assert all(c["match_level"] != "exact_device" or c["matched_attributes"].get("laptop_model_code") for c in detail["compatibility"])
    assert detail["reports"] and all(r["url"].startswith("https://") for r in detail["reports"])
    assert detail["history"][0]["reasons"] == ["Initial assessment."]

    # Traceability: the assessment links to the issues it used.
    with session_scope() as db:
        assert db.scalar(select(func.count(AssessmentEvidence.id)).where(AssessmentEvidence.assessment_id == detail["assessment"]["id"])) > 0

    issues = client.get(f"{base}/issues", headers=h, params={"page_size": 100}).json()
    assert issues["total"] > 0
    first = issues["items"][0]
    assert first["match_level"] != "not_applicable"
    issue = client.get(f"/api/v1/issues/{first['id']}", headers=h).json()
    assert issue["reports"] and issue["compatibility"]

    hist = client.get(f"{base}/history", headers=h).json()
    assert len(hist["series"]) == 3 and hist["changes"]

    notes = client.get(f"{base}/notifications", headers=h).json()
    assert {n["kind"] for n in notes} >= {"new_update"}
    ack = client.post(f"{base}/notifications/ack", headers=h, json={"ids": [n["id"] for n in notes]}).json()
    assert ack["acknowledged"] == len(notes)
    assert client.get(f"{base}/notifications", headers=h, params={"undelivered": True}).json() == []

    prefs = client.put(f"{base}/notification-preferences", headers=h, json={"critical_warning": True, "new_regression": False, "became_risky": True, "issue_fixed": True, "new_update": False}).json()
    assert prefs["new_update"] is False
    assert client.get(f"{base}/notification-preferences", headers=h).json()["new_regression"] is False

    sources = client.get("/api/v1/sources", headers=h).json()
    keys = {s["key"]: s for s in sources["community"]}
    assert keys["reddit"]["requires_credentials"] and keys["reddit"]["last_status"] == "unavailable"
    assert keys["rhbz"]["reports"] > 0

    # Re-assessment reuses cached collector results (no new requests to search APIs).
    searches_before = sum(1 for c in router.calls if c.url.host == "bugzilla.redhat.com")
    job = wait_job(client, client.post(f"{base}/assess", headers=h).json()["id"], h)
    assert job["status"] == "succeeded"
    assert sum(1 for c in router.calls if c.url.host == "bugzilla.redhat.com") == searches_before

    # Marking and version tracking across scans.
    fw = by_type["linux-firmware"]
    marked = client.post(f"{base}/updates/{fw['id']}/mark", headers=h, json={"mark": "issue_encountered", "note": "wifi slower"}).json()
    assert marked["user_mark"] == "issue_encountered"
    newer = fedora_laptop_profile(kernel_version="7.3.5-200.fc44.x86_64")
    newer.packages[0].version = "7.3.5-200.fc44"
    stored = client.put(f"{base}/profile", headers=h, json=newer.model_dump(mode="json")).json()
    assert stored["newly_installed"] == [kernel["id"]]
    assert client.get(f"{base}/updates", headers=h, params={"status": "installed"}).json()["items"][0]["id"] == kernel["id"]


def test_auth_and_isolation(client):
    a_id, a_h = register(client)
    b_id, b_h = register(client)
    assert client.get(f"/api/v1/devices/{a_id}/updates").status_code == 401
    assert client.get(f"/api/v1/devices/{a_id}/updates", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert client.get(f"/api/v1/devices/{a_id}/updates", headers=b_h).status_code == 404
    job = client.post(f"/api/v1/devices/{a_id}/assess", headers=a_h).json()
    assert client.get(f"/api/v1/jobs/{job['id']}", headers=b_h).status_code == 404
    wait_job(client, job["id"], a_h)
    assert client.post("/api/v1/admin/resolutions", json={"issue_id": 1, "status": "confirmed_fixed", "source_name": "x"}).status_code == 403
    assert client.delete(f"/api/v1/devices/{b_id}", headers=b_h).status_code == 204
    assert client.get(f"/api/v1/devices/{b_id}", headers=b_h).status_code == 401


def test_profile_validation(client):
    bad = fedora_laptop_profile().model_dump(mode="json")
    bad["components"][0]["vendor_id"] = "NOT-HEX"
    assert client.post("/api/v1/devices", json={"platform": "linux", "profile": bad}).status_code == 422
    device_id, h = register(client)
    client.put(f"/api/v1/devices/{device_id}/profile", headers=h, json={"schema_version": 1})
    r = client.post("/api/v1/devices", json={"platform": "linux"})
    no_profile = r.json()
    assert client.post(f"/api/v1/devices/{no_profile['device_id']}/assess", headers={"Authorization": f"Bearer {no_profile['token']}"}).status_code == 409


def test_health(client):
    assert client.get("/health").json()["status"] == "ok"
