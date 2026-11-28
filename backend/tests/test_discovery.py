from __future__ import annotations

import httpx

from app.services.discovery.linux_distros import FedoraBodhiAdapter, KernelOrgAdapter, UbuntuLaunchpadAdapter
from app.services.discovery.nvidia import NvidiaLinuxAdapter, NvidiaWindowsAdapter, parse_lookup_table
from app.services.discovery.registry import DiscoveryRegistry
from app.services.discovery.windows import candidates_from_summary, summarize_cvrf
from app.services.http import HttpClient
from tests.conftest import fedora_laptop_profile, fixture_json, fixture_text, windows_profile


def bodhi_routes(router):
    def handler(req: httpx.Request):
        pkg = req.url.params["packages"]
        assert req.url.params["releases"] == "F44"
        assert req.url.params["status"] == "stable"
        return httpx.Response(200, json=fixture_json("bodhi_kernel.json" if pkg == "kernel" else "bodhi_firmware.json"))

    router.get("https://bodhi.fedoraproject.org/updates/", handler)


def test_bodhi_finds_newer_kernel_and_firmware_with_feedback(router, http, fedora_profile):
    bodhi_routes(router)
    found = {c.component_type: c for c in FedoraBodhiAdapter().discover(fedora_profile, http)}
    kernel = found["kernel"]
    assert kernel.version == "7.3.5-200.fc44"
    assert kernel.current_version == "7.3.3-200.fc44"
    assert kernel.external_id == "FEDORA-2026-80550d31ed"
    assert kernel.release_date is not None and kernel.release_date.year == 2026
    # Bodhi system comments are excluded; tester comments are kept with their karma.
    assert kernel.feedback and all(f.author != "bodhi" for f in kernel.feedback)
    assert any(f.karma == 1 for f in kernel.feedback)
    assert any("mt7921e" in h for h in kernel.supported_hardware)
    assert found["linux-firmware"].version == "20261019-1.fc44"


def test_bodhi_skips_when_installed_is_current(router, http):
    bodhi_routes(router)
    profile = fedora_laptop_profile()
    profile.packages[0].version = "7.3.5-200.fc44"
    found = FedoraBodhiAdapter().discover(profile, http)
    assert [c.component_type for c in found] == ["linux-firmware"]


def test_nvidia_linux_latest(router, http, fedora_profile):
    router.get("https://download.nvidia.com/XFree86/Linux-x86_64/latest.txt", fixture_text("nvidia_latest.txt"))
    router.add(
        "HEAD",
        "https://download.nvidia.com/XFree86/Linux-x86_64/620.73.04/NVIDIA-Linux-x86_64-620.73.04.run",
        httpx.Response(200, headers={"Last-Modified": "Tue, 18 Nov 2026 16:00:00 GMT"}),
    )
    [c] = NvidiaLinuxAdapter().discover(fedora_profile, http)
    assert (c.version, c.current_version) == ("620.73.04", "620.70.06")
    assert c.release_date.isoformat().startswith("2026-11-18")
    assert c.install_url == "https://rpmfusion.org/Howto/NVIDIA"
    assert c.component_label == "GA107 [GeForce RTX 2050]"


def test_nvidia_linux_rejects_unexpected_format(router, http, fedora_profile):
    router.get("https://download.nvidia.com/XFree86/Linux-x86_64/latest.txt", "<html>maintenance</html>")
    registry = DiscoveryRegistry(http.settings, adapters=[NvidiaLinuxAdapter()])
    result = registry.discover(fedora_profile, http)
    assert result.candidates == []
    assert result.statuses[0].status == "error"


def test_nvidia_windows_lookup(router, http):
    table = parse_lookup_table(fixture_text("nvidia_lookup_type3.xml"))
    assert "geforce rtx 2050" in table
    router.get("https://www.nvidia.com/Download/API/lookupValueSearch.aspx", fixture_text("nvidia_lookup_type3.xml"))

    def lookup(req):
        assert req.url.params["osID"] == "135"  # Windows 11
        return httpx.Response(200, json=fixture_json("nvidia_driver_lookup.json"))

    router.get("https://gfwsl.geforce.com/services_toolkit/services/com/nvidia/services/AjaxDriverService.php", lookup)
    [c] = NvidiaWindowsAdapter().discover(windows_profile(), http)
    assert c.component_type == "nvidia-driver"
    assert c.current_version == "566.36"
    assert c.version and c.version != "566.36"
    assert c.official_url and c.install_url


def test_msrc_cumulative_and_feature_candidates():
    summary = summarize_cvrf(fixture_json("msrc_cvrf_trimmed.json"))
    summary["id"] = "2026-Nov"
    cands = candidates_from_summary(summary, windows_profile(build="10.0.26100.1000"))
    cumulative = [c for c in cands if c.component_type == "windows-cumulative"]
    assert cumulative, "expected a cumulative update for an outdated build"
    assert cumulative[0].external_id.startswith("KB")
    assert cumulative[0].version.startswith("10.0.26100.")


def test_msrc_no_cumulative_when_build_is_current():
    summary = summarize_cvrf(fixture_json("msrc_cvrf_trimmed.json"))
    summary["id"] = "2026-Nov"
    cands = candidates_from_summary(summary, windows_profile(build="10.0.26100.99999"))
    assert not [c for c in cands if c.component_type == "windows-cumulative"]


def test_launchpad_ubuntu_kernel(router, http):
    profile = fedora_laptop_profile(distro_id="ubuntu", version="24.04", version_codename="noble", kernel_version="6.8.0-40-generic")
    profile.packages = [type(profile.packages[0])(name="linux-image-6.8.0-40-generic", version="6.8.0-40.40")]

    def handler(req):
        src = req.url.params["source_name"]
        if src == "linux":
            return httpx.Response(200, json=fixture_json("launchpad_noble_linux.json"))
        return httpx.Response(200, json={"entries": []})

    router.get("https://api.launchpad.net/1.0/ubuntu/+archive/primary", handler)
    found = UbuntuLaunchpadAdapter().discover(profile, http)
    assert found and found[0].component_type == "kernel"
    assert found[0].version.startswith("6.8.0-")
    assert found[0].current_version == "6.8.0-40.40"


def test_kernel_org_for_other_distros(router, http):
    profile = fedora_laptop_profile(distro_id="arch", version=None, kernel_version="6.12.1-arch1-1")
    router.get("https://www.kernel.org/releases.json", fixture_json("kernel_releases.json"))
    adapter = KernelOrgAdapter()
    assert adapter.applies_to(profile)
    for c in adapter.discover(profile, http):
        assert c.verification == "upstream"
        assert c.version.startswith("6.12.")


def test_registry_isolates_failures_and_reports_status(settings, router, http, fedora_profile):
    bodhi_routes(router)
    router.get("https://download.nvidia.com/XFree86/Linux-x86_64/latest.txt", httpx.Response(503))
    result = DiscoveryRegistry(settings).discover(fedora_profile, http)
    statuses = {s.source_key: s.status for s in result.statuses}
    assert statuses["fedora_bodhi"] == "ok"
    assert statuses["nvidia_linux"] == "error"
    assert "msrc_cvrf" not in statuses  # not applicable to Linux
    assert {c.component_type for c in result.candidates} == {"kernel", "linux-firmware"}


def test_network_disabled_is_reported_as_unavailable(settings, router, fedora_profile):
    settings.network_enabled = False
    http = HttpClient(settings, transport=router.transport())
    result = DiscoveryRegistry(settings).discover(fedora_profile, http)
    assert result.candidates == []
    assert {s.status for s in result.statuses} == {"unavailable"}
    assert router.calls == []


def test_rate_limit_blocks_host(router, http, fedora_profile):
    router.get("https://bodhi.fedoraproject.org/updates/", httpx.Response(429, headers={"Retry-After": "120"}))
    result = DiscoveryRegistry(http.settings, adapters=[FedoraBodhiAdapter()]).discover(fedora_profile, http)
    assert result.statuses[0].status == "rate_limited"
    calls = len(router.calls)
    DiscoveryRegistry(http.settings, adapters=[FedoraBodhiAdapter()]).discover(fedora_profile, http)
    assert len(router.calls) == calls, "blocked host must not be contacted again before Retry-After"
