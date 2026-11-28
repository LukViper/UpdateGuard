"""Community report collectors.

All sources are accessed through documented public APIs or published feeds:
* Discourse JSON search (`/search.json`) — Fedora Discussion, Ubuntu Discourse,
  NVIDIA Developer Forums.
* GitHub REST search API — vendor/upstream driver repositories.
* Bugzilla REST API (Red Hat) and Launchpad API — official distribution bug trackers.
* Reddit OAuth API — requires an app registration (client credentials).
* RSS feeds of technical news sites.

Rate limits are respected through the shared HttpClient; no HTML scraping is performed.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta

import feedparser
import httpx

from app.core.config import Settings
from app.services.community.base import SearchQuery, SourceInfo, clean_text, parse_iso
from app.services.http import HttpClient, SourceUnavailable
from app.services.nlp.extraction import RawReport

# --------------------------------------------------------------------------- Discourse


class DiscourseCollector:
    def __init__(self, info: SourceInfo, distros: tuple[str, ...] | None, contexts: tuple[str, ...] | None = None, os_families: tuple[str, ...] = ("linux",)):
        self.info = info
        self.distros = distros
        self.contexts = contexts
        self.os_families = os_families

    def applies_to(self, q: SearchQuery) -> bool:
        if q.os_family not in self.os_families:
            return False
        if self.distros is not None and q.distro not in self.distros:
            return False
        return self.contexts is None or q.context in self.contexts

    def available(self):
        return True, None

    def collect(self, q: SearchQuery, http: HttpClient, limit: int) -> list[RawReport]:
        term = q.terms + (f" after:{q.since.isoformat()}" if q.since else "") + " order:latest"
        data = http.get_json(f"{self.info.base_url}/search.json", params={"q": term})
        topics = {t["id"]: t for t in data.get("topics", [])}
        out: list[RawReport] = []
        for p in data.get("posts", [])[:limit]:
            t = topics.get(p.get("topic_id"), {})
            slug = t.get("slug", "topic")
            out.append(
                RawReport(
                    source_key=self.info.key,
                    external_id=f"post:{p['id']}",
                    thread_id=f"topic:{p.get('topic_id')}",
                    url=f"{self.info.base_url}/t/{slug}/{p.get('topic_id')}/{p.get('post_number', 1)}",
                    title=clean_text(t.get("title") or t.get("fancy_title") or "", 300),
                    body=clean_text(p.get("blurb")),
                    author=p.get("username"),
                    published_at=parse_iso(p.get("created_at")),
                    engagement={"likes": p.get("like_count", 0), "topic_posts": t.get("posts_count")},
                    accepted_answer=bool(t.get("has_accepted_answer")),
                    labels=list(t.get("tags") or []) if isinstance(t.get("tags"), list) and all(isinstance(x, str) for x in t.get("tags") or []) else [],
                )
            )
        return out


# --------------------------------------------------------------------------- GitHub

REPOS_BY_FAMILY = {"mt792x": ("openwrt/mt76",), "mt7925": ("openwrt/mt76",)}
NVIDIA_REPOS = ("NVIDIA/open-gpu-kernel-modules",)
ACK_LABELS = ("nv-triaged", "triaged", "confirmed", "bug-confirmed", "regression")


class GitHubIssuesCollector:
    info = SourceInfo("github_issues", "GitHub Issues (vendor/upstream driver repositories)", "code_host", "https://github.com", 0.75)

    def __init__(self, settings: Settings):
        self.settings = settings

    def repos_for(self, q: SearchQuery) -> list[str]:
        repos: list[str] = []
        if q.context in ("kernel", "linux-firmware"):
            for fam in q.hardware_families:
                repos.extend(REPOS_BY_FAMILY.get(fam, ()))
        if q.context == "nvidia-driver" and q.os_family == "linux":
            repos.extend(NVIDIA_REPOS)
        return sorted(set(repos))

    def applies_to(self, q: SearchQuery) -> bool:
        return bool(self.repos_for(q))

    def available(self):
        return True, None

    def collect(self, q: SearchQuery, http: HttpClient, limit: int) -> list[RawReport]:
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        if self.settings.github_token:
            headers["Authorization"] = f"Bearer {self.settings.github_token}"
        http.set_host_interval("api.github.com", 2.2 if self.settings.github_token else 6.5)
        out: list[RawReport] = []
        for repo in self.repos_for(q):
            query = f"{q.terms} repo:{repo} is:issue" + (f" created:>={q.since.isoformat()}" if q.since else "")
            data = http.get_json("https://api.github.com/search/issues", params={"q": query, "sort": "updated", "order": "desc", "per_page": limit}, headers=headers)
            for it in data.get("items", []):
                labels = [lb.get("name", "") for lb in it.get("labels", [])]
                out.append(
                    RawReport(
                        source_key=self.info.key,
                        external_id=it["html_url"],
                        thread_id=it["html_url"],
                        url=it["html_url"],
                        title=clean_text(it.get("title"), 300),
                        body=clean_text(it.get("body"), 3000),
                        author=(it.get("user") or {}).get("login"),
                        published_at=parse_iso(it.get("created_at")),
                        engagement={"comments": it.get("comments", 0), "reactions": (it.get("reactions") or {}).get("total_count", 0)},
                        tracker_status=f"{it.get('state')}:{it.get('state_reason') or ''}".rstrip(":"),
                        labels=labels,
                    )
                )
        return out


# --------------------------------------------------------------------------- Bugzilla


class RedHatBugzillaCollector:
    info = SourceInfo("rhbz", "Red Hat Bugzilla (Fedora)", "bug_tracker", "https://bugzilla.redhat.com", 0.85, is_official=True)
    COMPONENTS = {"kernel": "kernel", "linux-firmware": "linux-firmware"}

    def applies_to(self, q: SearchQuery) -> bool:
        return q.distro == "fedora" and q.context in self.COMPONENTS

    def available(self):
        return True, None

    def collect(self, q: SearchQuery, http: HttpClient, limit: int) -> list[RawReport]:
        params = {
            "product": "Fedora",
            "component": self.COMPONENTS[q.context],
            "quicksearch": q.terms,
            "limit": limit,
            "order": "changeddate DESC",
            "include_fields": "id,summary,status,resolution,creation_time,last_change_time,version,cf_fixed_in,creator,severity",
        }
        if q.since:
            params["last_change_time"] = q.since.isoformat()
        bugs = http.get_json(f"{self.info.base_url}/rest/bug", params=params).get("bugs", [])
        out: list[RawReport] = []
        for i, b in enumerate(bugs):
            body = b.get("summary", "")
            if i < 5:
                try:
                    comments = http.get_json(f"{self.info.base_url}/rest/bug/{b['id']}/comment")
                    first = comments["bugs"][str(b["id"])]["comments"][0]["text"]
                    body = f"{body}\n{first}"
                except (SourceUnavailable, httpx.HTTPError, KeyError, IndexError, ValueError):
                    pass
            out.append(
                RawReport(
                    source_key=self.info.key,
                    external_id=str(b["id"]),
                    thread_id=str(b["id"]),
                    url=f"{self.info.base_url}/show_bug.cgi?id={b['id']}",
                    title=clean_text(b.get("summary"), 300),
                    body=clean_text(body, 3000),
                    author=b.get("creator"),
                    published_at=parse_iso(b.get("creation_time")),
                    tracker_status=f"{b.get('status', '')} {b.get('resolution', '')}".strip(),
                    tracker_fixed_in=b.get("cf_fixed_in") or None,
                    tracker_importance=b.get("severity"),
                    engagement={"versions": b.get("version")},
                )
            )
        return out


# --------------------------------------------------------------------------- Launchpad


class LaunchpadBugsCollector:
    info = SourceInfo("launchpad_bugs", "Launchpad (Ubuntu bug tracker)", "bug_tracker", "https://bugs.launchpad.net", 0.85, is_official=True)
    PACKAGES = {"kernel": "linux", "linux-firmware": "linux-firmware", "nvidia-driver": "nvidia-graphics-drivers"}

    def applies_to(self, q: SearchQuery) -> bool:
        return q.distro == "ubuntu" and q.context in self.PACKAGES

    def available(self):
        return True, None

    def collect(self, q: SearchQuery, http: HttpClient, limit: int) -> list[RawReport]:
        pkg = self.PACKAGES[q.context]
        if pkg == "nvidia-graphics-drivers":
            pkg = next((p for p in q.packages if p.startswith("nvidia-graphics-drivers")), pkg)
        params = {"ws.op": "searchTasks", "search_text": q.terms, "ws.size": limit}
        if q.since:
            params["created_since"] = q.since.isoformat()
        data = http.get_json(f"https://api.launchpad.net/1.0/ubuntu/+source/{pkg}", params=params)
        out: list[RawReport] = []
        for i, t in enumerate(data.get("entries", [])):
            raw_title = t.get("title", "")
            title = raw_title.split(": ", 1)[1].strip('"') if ": " in raw_title else raw_title
            body = title
            if i < 5 and t.get("bug_link"):
                try:
                    body = f"{title}\n{http.get_json(t['bug_link']).get('description', '')}"
                except (SourceUnavailable, httpx.HTTPError, ValueError):
                    pass
            out.append(
                RawReport(
                    source_key=self.info.key,
                    external_id=t.get("web_link") or t["self_link"],
                    thread_id=t.get("bug_link"),
                    url=t.get("web_link") or t["self_link"],
                    title=clean_text(title, 300),
                    body=clean_text(body, 3000),
                    author=(t.get("owner_link") or "").rsplit("~", 1)[-1] or None,
                    published_at=parse_iso(t.get("date_created")),
                    tracker_status=t.get("status"),
                    tracker_importance=t.get("importance"),
                )
            )
        return out


# --------------------------------------------------------------------------- Reddit

SUBREDDITS = {
    ("linux", "kernel"): ("linuxquestions",),
    ("linux", "linux-firmware"): ("linuxquestions",),
    ("linux", "nvidia-driver"): ("linux_gaming", "nvidia"),
    ("windows", "nvidia-driver"): ("nvidia",),
    ("windows", "windows-cumulative"): ("Windows11", "sysadmin"),
    ("windows", "windows-feature"): ("Windows11",),
}
DISTRO_SUBS = {"fedora": "Fedora", "ubuntu": "Ubuntu", "debian": "debian", "arch": "archlinux"}


class RedditCollector:
    info = SourceInfo("reddit", "Reddit (OAuth API)", "social", "https://www.reddit.com", 0.45, requires_credentials=True)

    def __init__(self, settings: Settings):
        self.settings = settings
        self._token: tuple[float, str] | None = None

    def available(self):
        if self.settings.reddit_client_id and self.settings.reddit_client_secret:
            return True, None
        return False, "requires UG_REDDIT_CLIENT_ID and UG_REDDIT_CLIENT_SECRET (Reddit blocks unauthenticated API access)"

    def subreddits(self, q: SearchQuery) -> list[str]:
        subs = list(SUBREDDITS.get((q.os_family, q.context), ()))
        if q.os_family == "linux" and q.distro in DISTRO_SUBS:
            subs.insert(0, DISTRO_SUBS[q.distro])
        return subs

    def applies_to(self, q: SearchQuery) -> bool:
        return bool(self.subreddits(q))

    def _bearer(self, http: HttpClient) -> str:
        if self._token and self._token[0] > time.time() + 60:
            return self._token[1]
        resp = http.request(
            "POST",
            "https://www.reddit.com/api/v1/access_token",
            data={"grant_type": "client_credentials"},
            auth=(self.settings.reddit_client_id or "", self.settings.reddit_client_secret or ""),
        ).json()
        if "access_token" not in resp:
            raise SourceUnavailable(f"Reddit OAuth failed: {resp.get('error', 'unknown error')}")
        self._token = (time.time() + float(resp.get("expires_in", 3600)), resp["access_token"])
        return self._token[1]

    def collect(self, q: SearchQuery, http: HttpClient, limit: int) -> list[RawReport]:
        ok, reason = self.available()
        if not ok:
            raise SourceUnavailable(reason)
        token = self._bearer(http)
        out: list[RawReport] = []
        for sub in self.subreddits(q):
            data = http.get_json(
                f"https://oauth.reddit.com/r/{sub}/search",
                params={"q": q.terms, "restrict_sr": "1", "sort": "new", "t": "year", "limit": limit},
                headers={"Authorization": f"Bearer {token}"},
            )
            for child in data.get("data", {}).get("children", []):
                d = child.get("data", {})
                out.append(
                    RawReport(
                        source_key=self.info.key,
                        external_id=d.get("name") or d.get("id"),
                        thread_id=d.get("name"),
                        url=f"https://www.reddit.com{d.get('permalink', '')}",
                        title=clean_text(d.get("title"), 300),
                        body=clean_text(d.get("selftext"), 3000),
                        author=d.get("author") if d.get("author") not in ("[deleted]", "AutoModerator") else None,
                        published_at=datetime.fromtimestamp(d["created_utc"], UTC) if d.get("created_utc") else None,
                        engagement={"score": d.get("score"), "comments": d.get("num_comments")},
                        crosspost_of=d.get("crosspost_parent"),
                    )
                )
        return out


# --------------------------------------------------------------------------- RSS news


class RssNewsCollector:
    info = SourceInfo("tech_news", "Technical news RSS feeds", "news", "rss", 0.55)
    _FEED_TTL = 1800

    def __init__(self, settings: Settings):
        self.settings = settings
        self._cache: dict[str, tuple[float, list]] = {}

    def applies_to(self, q: SearchQuery) -> bool:
        return bool(q.news_terms) and bool(self.settings.rss_feeds)

    def available(self):
        return True, None

    def _entries(self, url: str, http: HttpClient) -> list:
        cached = self._cache.get(url)
        if cached and time.time() - cached[0] < self._FEED_TTL:
            return cached[1]
        parsed = feedparser.parse(http.get(url).content)
        self._cache[url] = (time.time(), parsed.entries)
        return parsed.entries

    def collect(self, q: SearchQuery, http: HttpClient, limit: int) -> list[RawReport]:
        out: list[RawReport] = []
        errors = 0
        for url in self.settings.rss_feeds:
            try:
                entries = self._entries(url, http)
            except Exception:
                errors += 1
                continue
            for e in entries:
                text = f"{e.get('title', '')} {clean_text(e.get('summary', ''))}"
                if not any(t.lower() in text.lower() for t in q.news_terms):
                    continue
                published = datetime(*e.published_parsed[:6], tzinfo=UTC) if e.get("published_parsed") else None
                if q.since and published and published.date() < q.since:
                    continue
                out.append(
                    RawReport(
                        source_key=self.info.key,
                        external_id=e.get("id") or e.get("link"),
                        url=e.get("link"),
                        title=clean_text(e.get("title"), 300),
                        body=clean_text(e.get("summary"), 2000),
                        author=None,
                        published_at=published,
                    )
                )
        if errors == len(self.settings.rss_feeds):
            raise SourceUnavailable("no RSS feed could be fetched")
        return out[:limit]


# --------------------------------------------------------------------------- registry

STATIC_SOURCES = (
    SourceInfo("fedora_bodhi_feedback", "Fedora Bodhi tester feedback", "release_feedback", "https://bodhi.fedoraproject.org", 0.8, is_official=True),
    SourceInfo("windows_release_health", "Windows release health known issues", "official", "https://learn.microsoft.com/windows/release-health/", 0.95, is_official=True),
)


def default_collectors(settings: Settings) -> list:
    return [
        DiscourseCollector(
            SourceInfo("fedora_discourse", "Fedora Discussion", "distro_forum", "https://discussion.fedoraproject.org", 0.65),
            distros=("fedora",),
        ),
        DiscourseCollector(
            SourceInfo("ubuntu_discourse", "Ubuntu Discourse", "distro_forum", "https://discourse.ubuntu.com", 0.6),
            distros=("ubuntu",),
        ),
        DiscourseCollector(
            SourceInfo("nvidia_devforum", "NVIDIA Developer Forums", "vendor_forum", "https://forums.developer.nvidia.com", 0.7),
            distros=None,
            contexts=("nvidia-driver",),
            os_families=("linux", "windows"),
        ),
        GitHubIssuesCollector(settings),
        RedHatBugzillaCollector(),
        LaunchpadBugsCollector(),
        RedditCollector(settings),
        RssNewsCollector(settings),
    ]


def lookback_date(settings: Settings):
    return (datetime.now(UTC) - timedelta(days=settings.community_lookback_days)).date()
