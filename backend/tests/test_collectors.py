from __future__ import annotations

from datetime import date

import httpx
import pytest

from app.services.community.base import SearchQuery, SourceInfo
from app.services.community.collectors import (
    DiscourseCollector,
    GitHubIssuesCollector,
    LaunchpadBugsCollector,
    RedditCollector,
    RedHatBugzillaCollector,
    RssNewsCollector,
    default_collectors,
)
from app.services.community.queries import build_queries
from app.services.compatibility import build_device_context
from app.services.http import RateLimited, SourceUnavailable
from tests.conftest import fedora_laptop_profile, fixture_json

Q_KERNEL = SearchQuery("k", "mt7921 7.3", "kernel", "linux", "fedora", ("mt792x",), since=date(2026, 1, 1))

RSS = """<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>
<item><title>NVIDIA 620.73.04 driver causes black screens</title><link>https://news.example.test/a</link><guid>a</guid>
<description>Users report problems</description><pubDate>Mon, 24 Nov 2026 10:00:00 GMT</pubDate></item>
<item><title>Unrelated story</title><link>https://news.example.test/b</link><guid>b</guid><pubDate>Mon, 24 Nov 2026 10:00:00 GMT</pubDate></item>
</channel></rss>"""


def _discourse(settings):
    return next(c for c in default_collectors(settings) if c.info.key == "fedora_discourse")


def test_query_builder_for_fedora_laptop():
    device = build_device_context(fedora_laptop_profile())
    kernel = build_queries("kernel", "7.3.5-200.fc44", "7.3.3-200.fc44", None, device, date(2026, 1, 1))
    terms = [q.terms for q in kernel]
    assert "kernel 7.3.5" in terms
    assert any(t.startswith("mt7921") for t in terms)
    nvidia = build_queries("nvidia-driver", "620.73.04", "620.70.06", None, device, None)
    assert nvidia[0].terms == "620.73.04" and nvidia[0].news_terms == ("620.73.04",)
    assert any("rtx 2050" in q.terms for q in nvidia)
    assert all(q.packages == ("nvidia-graphics-drivers-620",) for q in nvidia)
    assert len({q.key for q in kernel + nvidia}) == len(kernel + nvidia)


def test_discourse_collector(settings, router, http):
    def handler(req):
        assert "after:2026-01-01" in req.url.params["q"]
        return httpx.Response(200, json=fixture_json("discourse_fedora.json"))

    router.get("https://discussion.fedoraproject.org/search.json", handler)
    col = _discourse(settings)
    assert col.applies_to(Q_KERNEL)
    out = col.collect(Q_KERNEL, http, 20)
    assert len(out) == 20
    assert all(r.url.startswith("https://discussion.fedoraproject.org/t/") for r in out)
    assert all(r.external_id.startswith("post:") and r.thread_id.startswith("topic:") for r in out)


def test_discourse_scope():
    nv = DiscourseCollector(SourceInfo("nvidia_devforum", "n", "vendor_forum", "https://forums.developer.nvidia.com", 0.7), None, ("nvidia-driver",), ("linux", "windows"))
    assert not nv.applies_to(Q_KERNEL)
    assert nv.applies_to(SearchQuery("n", "620.73.04", "nvidia-driver", "windows"))


def test_github_collector_maps_state_and_labels(settings, router, http):
    router.get("https://api.github.com/search/issues", fixture_json("github_mt76.json"))
    col = GitHubIssuesCollector(settings)
    assert col.repos_for(Q_KERNEL) == ["openwrt/mt76"]
    out = col.collect(Q_KERNEL, http, 20)
    assert out and all(r.url.startswith("https://github.com/openwrt/mt76/issues/") for r in out)
    assert {r.tracker_status.split(":")[0] for r in out} <= {"open", "closed"}


def test_bugzilla_collector_survives_comment_errors(router, http):
    router.get("https://bugzilla.redhat.com/rest/bug", fixture_json("bugzilla_mt7921.json"))
    out = RedHatBugzillaCollector().collect(Q_KERNEL, http, 20)
    assert out[0].external_id == "2449176"
    assert out[0].tracker_status == "NEW"
    assert out[0].url == "https://bugzilla.redhat.com/show_bug.cgi?id=2449176"


def test_launchpad_collector(router, http):
    router.get("https://api.launchpad.net/1.0/ubuntu/+source/linux", fixture_json("launchpad_mt7921.json"))
    q = SearchQuery("k", "mt7921", "kernel", "linux", "ubuntu")
    out = LaunchpadBugsCollector().collect(q, http, 20)
    assert out[0].tracker_status == "Triaged"
    assert not out[0].title.startswith("Bug #")


def test_reddit_requires_credentials(settings, http):
    col = RedditCollector(settings)
    ok, reason = col.available()
    assert not ok and "UG_REDDIT_CLIENT_ID" in reason
    with pytest.raises(SourceUnavailable):
        col.collect(Q_KERNEL, http, 5)


def test_reddit_with_credentials_uses_oauth(settings, router, http):
    settings.reddit_client_id, settings.reddit_client_secret = "id", "secret"
    router.add("POST", "https://www.reddit.com/api/v1/access_token", {"access_token": "tok", "expires_in": 3600})

    def search(req):
        assert req.headers["Authorization"] == "Bearer tok"
        return httpx.Response(200, json={"data": {"children": [{"data": {"name": "t3_1", "title": "kernel 7.3.5 broke wifi", "selftext": "mt7921", "author": "u1", "permalink": "/r/Fedora/comments/1/x/", "created_utc": 1764000000, "score": 999, "crosspost_parent": None}}]}})

    router.get("https://oauth.reddit.com/r/Fedora/search", search)
    router.get("https://oauth.reddit.com/r/linuxquestions/search", {"data": {"children": []}})
    out = RedditCollector(settings).collect(Q_KERNEL, http, 5)
    assert out[0].url == "https://www.reddit.com/r/Fedora/comments/1/x/"
    assert out[0].engagement["score"] == 999  # stored, never used as proof


def test_rss_matches_terms(settings, router, http):
    router.get("https://news.example.test/feed", RSS)
    q = SearchQuery("n", "620.73.04", "nvidia-driver", "linux", news_terms=("620.73.04",))
    out = RssNewsCollector(settings).collect(q, http, 10)
    assert [r.url for r in out] == ["https://news.example.test/a"]


def test_rss_all_feeds_down_is_unavailable(settings, http):
    q = SearchQuery("n", "x", "nvidia-driver", "linux", news_terms=("x",))
    with pytest.raises(SourceUnavailable):
        RssNewsCollector(settings).collect(q, http, 10)


def test_rate_limited_source(router, http):
    router.get("https://bugzilla.redhat.com/rest/bug", httpx.Response(429, headers={"Retry-After": "30"}))
    with pytest.raises(RateLimited):
        RedHatBugzillaCollector().collect(Q_KERNEL, http, 5)
