"""Builds community search queries for a pending update on a specific device."""

from __future__ import annotations

from app.services.community.base import SearchQuery
from app.services.compatibility import DeviceContext
from app.services.discovery.windows import windows_major
from app.services.nlp import taxonomy as tx
from app.services.versioning import branch, kernel_upstream


def _key(context: str, os_family: str, distro: str | None, terms: str) -> str:
    return f"{context}|{os_family}|{distro or '-'}|{terms.lower()}"


def _model_term(model_key: str) -> str:
    return model_key.split(" (")[0]


def build_queries(component_type: str, target: str, current: str | None, external_id: str | None, device: DeviceContext, since) -> list[SearchQuery]:
    os_family, distro = device.os_family, device.distro
    scope = tx.COMPONENT_SCOPES.get(component_type, set())
    qs: list[SearchQuery] = []

    def add(terms: str, families: tuple[str, ...] = (), packages: tuple[str, ...] = (), news: tuple[str, ...] = ()) -> None:
        q = SearchQuery(_key(component_type, os_family, distro, terms), terms, component_type, os_family, distro, families, packages, news, since)
        if q.key not in {x.key for x in qs}:
            qs.append(q)

    hw = [c for c in device.in_scope(scope) if c.model_key and not c.model_key.startswith("intel-")]

    if component_type == "kernel":
        kbranch = branch(target)
        upstream = kernel_upstream(target)
        add(f"kernel {upstream}", news=(f"Linux {upstream}",))
        for c in hw:
            add(f"{_model_term(c.model_key)} {kbranch}", families=(c.family_key,) if c.family_key else ())
    elif component_type == "linux-firmware":
        stamp = target[:8]
        add(f"linux-firmware {stamp}")
        for c in hw:
            if c.category in ("wifi", "bluetooth"):
                add(f"{_model_term(c.model_key)} firmware", families=(c.family_key,) if c.family_key else ())
    elif component_type == "nvidia-driver":
        nbranch = branch(target, 1)
        pkgs = (f"nvidia-graphics-drivers-{nbranch}",)
        add(target, packages=pkgs, news=(target,))
        for c in hw:
            if c.category == "gpu" and c.vendor_id == "10de":
                add(f"{_model_term(c.model_key)} {nbranch}", families=(c.family_key,) if c.family_key else (), packages=pkgs)
    elif component_type == "windows-cumulative" and external_id:
        add(external_id, news=(external_id,))
    elif component_type == "windows-feature":
        major = windows_major(device.os_version or device.kernel)
        add(f"Windows {major} {target}", news=(f"Windows {major} {target}",))
        for c in hw:
            if c.category in ("wifi", "bluetooth", "gpu"):
                add(f"{_model_term(c.model_key)} {target}", families=(c.family_key,) if c.family_key else ())
    elif component_type == "system-firmware":
        add(f"{external_id or ''} firmware {target}".strip())
    return qs
