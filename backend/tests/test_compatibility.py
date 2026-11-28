from __future__ import annotations

from app.services.compatibility import IssueView, UpdateContext, build_device_context, evaluate, normalize_fixed_in
from app.services.nlp.extraction import RawReport, extract
from tests.conftest import fedora_laptop_profile, windows_profile

KERNEL = UpdateContext("kernel", "7.3.5-200.fc44", "7.3.3-200.fc44")
NVIDIA = UpdateContext("nvidia-driver", "620.73.04", "620.70.06")


def view_from(title: str, body: str = "", **kw) -> IssueView:
    ex = extract(RawReport(source_key="t", external_id="1", url="https://x.test", title=title, body=body))
    return IssueView(ex.hardware_models, ex.hardware_families, ex.hardware_ids, ex.laptop_mentions, ex.os_mentions, ex.version_mentions, f"{title} {body}", **kw)


def ctx():
    return build_device_context(fedora_laptop_profile())


def test_exact_component_match():
    r = evaluate(ctx(), view_from("mt7921e wifi drops on kernel 7.3.5-200.fc44"), KERNEL)
    assert r.match_level == "exact_component"
    assert r.version_match == "exact_target"
    assert r.weight == 0.9


def test_pci_id_match_is_exact_component():
    r = evaluate(ctx(), view_from("Wireless card 14c3:7961 not detected after update"), KERNEL)
    assert r.match_level == "exact_component"


def test_family_match_is_not_exact():
    r = evaluate(ctx(), view_from("MT7922 wifi firmware crash on kernel 7.3.5"), KERNEL)
    assert r.match_level == "hardware_family"
    assert "not your exact model" in r.explanation


def test_laptop_product_line_alone_is_not_exact_device():
    r = evaluate(ctx(), view_from("ASUS TUF Gaming F15 does not resume from suspend on Fedora 44"), KERNEL)
    assert r.match_level != "exact_device"
    assert r.matched_attributes.get("laptop_product_line")


def test_laptop_model_code_with_component_is_exact_device():
    r = evaluate(ctx(), view_from("FX506HF: mt7921 wifi missing after kernel 7.3.5"), KERNEL)
    assert r.match_level == "exact_device"
    assert r.matched_attributes["laptop_model_code"] == ["FX506HF"]


def test_other_os_is_not_applicable():
    r = evaluate(ctx(), view_from("Windows 11 mt7921 wifi driver crash"), KERNEL)
    assert r.match_level == "not_applicable"
    assert r.weight == 0


def test_hardware_device_does_not_have_is_not_applicable():
    r = evaluate(ctx(), view_from("Intel AX211 wifi crash after kernel update"), KERNEL)
    assert r.match_level in ("not_applicable", "similar_hardware")
    assert r.weight <= 0.4


def test_gpu_same_architecture_is_family():
    r = evaluate(ctx(), view_from("RTX 3060 black screen with nvidia 620.73.04"), NVIDIA)
    assert r.match_level == "hardware_family"
    assert r.version_match == "exact_target"


def test_gpu_exact_model():
    r = evaluate(ctx(), view_from("RTX 2050 laptop freezes with nvidia driver 620.73.04"), NVIDIA)
    assert r.match_level == "exact_component"


def test_report_on_installed_version_is_not_counted_as_update_regression():
    r = evaluate(ctx(), view_from("RTX 2050 flip timeout with nvidia 620.70.06"), NVIDIA)
    assert r.version_match == "installed_or_older"
    assert r.version_factor < 0.5


def test_bare_branch_mention_is_not_installed_or_older():
    r = evaluate(ctx(), view_from("mt7921 wifi broken on kernel 7.3"), KERNEL)
    assert r.version_match == "same_branch"


def test_fixed_before_target():
    v = view_from("mt7921 wifi broken on kernel 7.3.4", fixed_in_version="kernel-7.3.5-200.fc44")
    r = evaluate(ctx(), v, KERNEL)
    assert r.version_match == "fixed_before_target"
    assert r.weight < 0.1


def test_no_hardware_but_same_distro_is_os_specific():
    r = evaluate(ctx(), view_from("Fedora 44 suspend broken after kernel update"), KERNEL)
    assert r.match_level == "os_specific"


def test_nothing_comparable_is_unknown():
    r = evaluate(ctx(), view_from("my computer is slow"), KERNEL)
    assert r.match_level == "unknown"
    assert 0 < r.weight < 0.4


def test_bluetooth_inferred_from_combo_wifi_module():
    d = ctx()
    bt = next(c for c in d.components if c.category == "bluetooth")
    assert bt.family_key == "mt792x"
    r = evaluate(d, view_from("MT7921 bluetooth audio fails after suspend"), KERNEL)
    assert r.match_level == "exact_component"


def test_windows_cumulative_kb_match():
    d = build_device_context(windows_profile())
    upd = UpdateContext("windows-cumulative", "10.0.26100.4770", "10.0.26100.4652", external_id="KB5062553")
    r = evaluate(d, view_from("KB5062553 breaks wifi on Windows 11 24H2 for MT7921"), upd)
    assert r.version_match == "exact_target"
    assert r.match_level == "exact_component"


def test_normalize_fixed_in():
    assert normalize_fixed_in("kernel-6.9.4-200.fc40") == "6.9.4-200.fc40"
    assert normalize_fixed_in("linux-firmware-20240610-1.fc40") == "20240610-1.fc40"
    assert normalize_fixed_in("6.9.4") == "6.9.4"
    assert normalize_fixed_in(None) is None
