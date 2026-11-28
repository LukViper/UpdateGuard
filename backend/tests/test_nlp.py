from __future__ import annotations

from datetime import UTC, datetime

from app.services.nlp import taxonomy as tx
from app.services.nlp.dedup import (
    ClusterState,
    DedupItem,
    IndependenceInput,
    assign_cluster,
    canonical_url,
    content_hash,
    count_independent,
    find_duplicate,
)
from app.services.nlp.extraction import RawReport, extract, version_mentions
from app.services.nlp.similarity import HashingEmbedder, cosine
from app.services.processing import _consensus_severity, _embed_text


def rr(title: str, body: str = "", **kw) -> RawReport:
    return RawReport(source_key=kw.pop("source_key", "fedora_discourse"), external_id=kw.pop("external_id", "1"), url=kw.pop("url", "https://x.test/1"), title=title, body=body, **kw)


# --------------------------------------------------------------------------- extraction


def test_wifi_regression_extraction():
    ex = extract(rr("MT7921 Wi-Fi not working after kernel 7.3.5 update", "Since 7.3.5-200.fc44 on Fedora 44 my mt7921e card shows no networks. Reverting to 7.3.4 fixes it. Reproducible every boot."))
    assert ex.category == "wifi_connectivity"
    assert ex.severity == "high"
    assert ex.sentiment == "problem"
    assert ex.reproducible and ex.evidence_type == "reproducible"
    assert "mt7921" in ex.hardware_models and "mt792x" in ex.hardware_families
    assert "7.3.5-200.fc44" in ex.version_mentions["kernel"]
    assert {"os": "fedora", "family": "linux", "version": "44"} in ex.os_mentions


def test_boot_failure_is_critical_and_escalates():
    ex = extract(rr("Black screen on boot", "After installing KB5063878 the laptop won't boot, stuck at the logo."))
    assert ex.severity == "critical"
    assert ex.version_mentions["kb"] == ["KB5063878"]


def test_minor_wording_deescalates():
    ex = extract(rr("Occasional flicker on external monitor", "Minor cosmetic flicker sometimes with 620.73.04 nvidia driver"))
    assert ex.category == "display"
    assert ex.severity == "medium"
    assert ex.version_mentions["nvidia"] == ["620.73.04"]


def test_positive_feedback_and_karma():
    assert extract(rr("Feedback", "Works fine here on my ThinkPad, no regressions")).sentiment == "works"
    assert extract(rr("Feedback on kernel", "", karma=1)).sentiment == "works"
    assert extract(rr("Feedback on kernel", "wifi broken", karma=-1)).sentiment == "problem"


def test_speculation_flagged():
    ex = extract(rr("Is the new driver safe?", "Not sure, maybe the update could be bad, I think I'll wait"))
    assert ex.evidence_type == "speculation"


def test_resolved_flag():
    ex = extract(rr("[SOLVED] bluetooth disconnects", "Fixed in 7.3.5, bluetooth works again"))
    assert ex.resolution_confirmed and ex.evidence_type == "resolved"


def test_tracker_importance_escalates_severity():
    ex = extract(rr("bluetooth audio stutter", "", tracker_importance="Critical"))
    assert ex.severity == "critical"


def test_version_mentions_windows_and_firmware():
    v = version_mentions("Windows 11 24H2 build 26100.4652 with linux-firmware-20261019 and mesa 25.2.3")
    assert v["windows_version"] == ["24H2"]
    assert "26100.4652" in v["windows_build"]
    assert v["firmware"] == ["20261019"]
    assert v["mesa"] == ["25.2.3"]


def test_nvidia_versions_need_context():
    assert "nvidia" not in version_mentions("I have 512.34 MB free")


# --------------------------------------------------------------------------- taxonomy


def test_component_identification_by_ids_and_names():
    assert tx.identify_component("wifi", "pci", "14c3", "7961", None) == ("mt7921", "mt792x")
    assert tx.identify_component("bluetooth", "usb", "13d3", "3563", "Wireless_Device")[1] == "mt792x"
    model, family = tx.identify_component("gpu", "pci", "10de", "25ad", "GA107 [GeForce RTX 2050]")
    assert model.startswith("rtx 2050") and family == "nvidia-ampere"
    assert tx.identify_component("wifi", "pci", "dead", "beef", "Unknown adapter") == (None, None)


def test_laptop_model_codes_exclude_generic_words():
    codes = tx.model_code_tokens("ASUS TUF Gaming F15 FX506HF_FX506HF", "ASUS TUF Gaming F15")
    assert codes == ["FX506HF"]


# --------------------------------------------------------------------------- similarity / dedup


def test_hashing_embedder_similarity():
    e = HashingEmbedder()
    a, b, c = e.encode(
        [
            "MT7921 wifi disappears after suspend on kernel 7.3.5",
            "mt7921 wifi missing after resume from suspend kernel 7.3.5",
            "NVIDIA 620.73.04 black screen on Wayland",
        ]
    )
    assert cosine(a, b) > cosine(a, c)
    assert cosine(a, a) > 0.999


def test_template_boilerplate_does_not_create_similarity():
    tpl = "### NVIDIA Open GPU Kernel Modules Version 620.70.06 ### Please confirm this issue does not happen with the proprietary driver (of the same version). This issue tracker is only for bugs specific to the open kernel driver. ### Operating System and Version Arch ### Kernel Release 7.3.4 ### Describe the bug "
    e = HashingEmbedder()
    a, b = e.encode([_embed_text("Xid 79 while gaming on RTX 3070", tpl + "random Xid 79 GSP timeout"), _embed_text("X11 black screen at startx", tpl + "startx hangs with black screen")])
    raw_a, raw_b = e.encode([tpl + "random Xid 79 GSP timeout", tpl + "startx hangs with black screen"])
    assert cosine(a, b) < cosine(raw_a, raw_b)
    assert cosine(a, b) < e.cluster_threshold


def test_canonical_url_and_content_hash():
    assert canonical_url("https://www.reddit.com/r/Fedora/comments/abc/?utm_source=share") == canonical_url("https://old.reddit.com/r/Fedora/comments/abc")
    assert content_hash("Title", "Body  text") == content_hash("title", "body text")


def _item(i, **kw):
    e = HashingEmbedder()
    base = dict(id=i, source_key="fedora_discourse", url=f"https://x.test/{i}", content_hash=str(i), embedding=e.encode([kw.pop("text", f"text {i}")])[0])
    base.update(kw)
    return DedupItem(**base)


def test_duplicate_detection_reasons():
    original = _item(1, text="mt7921 wifi gone after kernel update fedora 44")
    assert find_duplicate(_item(2, url="https://x.test/1?utm_source=a"), [original], 0.86) == (1, "same_url")
    assert find_duplicate(_item(3, content_hash="1", source_key="reddit"), [original], 0.86) == (1, "cross_post")
    assert find_duplicate(_item(4, crosspost_of="t3_x"), [_item(5, external_id="t3_x")], 0.86) == (5, "cross_post")
    near = _item(6, text="mt7921 wifi gone after kernel update fedora 44!", author_hash="a")
    assert find_duplicate(near, [_item(1, text="mt7921 wifi gone after kernel update fedora 44", author_hash="a")], 0.86) == (1, "same_author_repost")
    assert find_duplicate(_item(7, text="nvidia flicker on wayland"), [original], 0.86) is None


def test_independent_reporters_exclude_duplicates_news_and_non_problems():
    reports = [
        IndependenceInput("a", "distro_forum", False, "problem"),
        IndependenceInput("a", "distro_forum", False, "problem"),  # same author twice
        IndependenceInput("b", "bug_tracker", False, "problem"),
        IndependenceInput("c", "distro_forum", True, "problem"),  # duplicate
        IndependenceInput("d", "release_feedback", False, "works"),
        IndependenceInput(None, "news", False, "problem"),
        IndependenceInput(None, "distro_forum", False, "problem"),  # anonymous counts once
    ]
    assert count_independent(reports) == 3


def test_clustering_respects_category_and_family():
    e = HashingEmbedder()
    v1, v2 = e.encode(["mt7921 wifi drops after resume", "mt7921 wifi drops after resume again"])
    cluster = ClusterState(1, v1, "wifi_connectivity", {"mt792x"})
    assert assign_cluster(v2, "wifi_connectivity", {"mt792x"}, [cluster], e.cluster_threshold) is cluster
    assert assign_cluster(v2, "display", {"mt792x"}, [cluster], e.cluster_threshold) is None
    assert assign_cluster(v2, "wifi_connectivity", {"rtw89"}, [cluster], e.cluster_threshold) is None


def test_consensus_severity_resists_single_outlier():
    assert _consensus_severity(["critical"]) == "critical"
    assert _consensus_severity(["critical"] + ["medium"] * 9) == "medium"
    assert _consensus_severity(["critical"] * 3 + ["medium"] * 7) == "critical"


def test_report_dates_are_aware():
    ex = rr("x", published_at=datetime(2026, 1, 1, tzinfo=UTC))
    assert ex.published_at.tzinfo is not None
