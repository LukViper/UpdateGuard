"""Version parsing and comparison for kernels, drivers, packages and Windows builds.

Comparison follows rpmvercmp semantics (alternating numeric / alphabetic segments,
numeric > alpha) extended with Debian's epoch (``1:``) and tilde (``~`` sorts before
everything, used for pre-releases).
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from functools import cmp_to_key

_ARCH_SUFFIX = re.compile(r"\.(x86_64|aarch64|i686|noarch|armv7hl|ppc64le|s390x)$")
_SEGMENT = re.compile(r"~|[0-9]+|[A-Za-z]+")


def strip_arch(version: str) -> str:
    return _ARCH_SUFFIX.sub("", version.strip())


def _split_epoch(v: str) -> tuple[int, str]:
    if ":" in v:
        e, rest = v.split(":", 1)
        if e.isdigit():
            return int(e), rest
    return 0, v


def _cmp_segments(a: str, b: str) -> int:
    sa, sb = _SEGMENT.findall(a), _SEGMENT.findall(b)
    for x, y in zip(sa, sb, strict=False):
        if x == y:
            continue
        if x == "~":
            return -1
        if y == "~":
            return 1
        xd, yd = x.isdigit(), y.isdigit()
        if xd and yd:
            xi, yi = int(x), int(y)
            if xi != yi:
                return -1 if xi < yi else 1
        elif xd:
            return 1
        elif yd:
            return -1
        elif x != y:
            return -1 if x < y else 1
    if len(sa) == len(sb):
        return 0
    longer, sign = (sa, 1) if len(sa) > len(sb) else (sb, -1)
    extra = longer[min(len(sa), len(sb))]
    return -sign if extra == "~" else sign


def compare_versions(a: str, b: str) -> int:
    """Returns -1, 0 or 1. Architecture suffixes are ignored."""
    a, b = strip_arch(a), strip_arch(b)
    ea, ra = _split_epoch(a)
    eb, rb = _split_epoch(b)
    if ea != eb:
        return -1 if ea < eb else 1
    return _cmp_segments(ra, rb)


def is_newer(candidate: str, current: str | None) -> bool:
    return current is None or compare_versions(candidate, current) > 0


def max_version(versions: list[str]) -> str | None:
    vs = [v for v in versions if v]
    if not vs:
        return None
    return sorted(vs, key=cmp_to_key(compare_versions))[-1]


def in_range(version: str, min_inclusive: str | None = None, max_exclusive: str | None = None) -> bool:
    if min_inclusive and compare_versions(version, min_inclusive) < 0:
        return False
    if max_exclusive and compare_versions(version, max_exclusive) >= 0:
        return False
    return True


def numeric_parts(version: str) -> list[int]:
    return [int(x) for x in re.findall(r"\d+", strip_arch(version).split("-")[0])]


def branch(version: str, depth: int = 2) -> str:
    """`7.3.5-200.fc44` -> `7.3`; `620.73.04` -> `620` with depth=1."""
    parts = numeric_parts(version)
    return ".".join(str(p) for p in parts[:depth])


def kernel_upstream(version: str) -> str:
    """`7.3.5-200.fc44.x86_64` -> `7.3.5`; `6.8.0-48-generic` -> `6.8.0`."""
    return strip_arch(version).split("-")[0]


def same_branch(a: str, b: str, depth: int = 2) -> bool:
    return bool(a and b) and branch(a, depth) == branch(b, depth)


def windows_build_tuple(build: str) -> tuple[int, ...]:
    """`10.0.26100.2314` -> (10, 0, 26100, 2314)."""
    return tuple(int(x) for x in re.findall(r"\d+", build))


def aware(dt: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes; treat them as UTC."""
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
