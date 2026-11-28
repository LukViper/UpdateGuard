"""Matches issues (clusters of reports) against a specific device and update.

Match levels, strongest first:
  exact_device     – report names this laptop model code AND (the same component or no component)
  exact_component  – same chip/GPU model or PCI/USB ID
  hardware_family  – same driver family (e.g. MT7922 report, device has MT7921)
  os_specific      – no hardware named, but same distribution/OS version
  kernel_specific  – no hardware named, but same kernel branch as the target
  similar_hardware – same vendor and category, different family
  unknown          – nothing to anchor the report to this device
  not_applicable   – different OS family, or only different hardware is named

A laptop product line match (e.g. "TUF Gaming F15" without the model code) is recorded
as an attribute but never upgrades the level to exact_device.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.schemas.profile import MatchingProfile
from app.services.nlp import taxonomy as tx
from app.services.versioning import compare_versions, kernel_upstream, numeric_parts, same_branch, windows_build_tuple

MATCH_WEIGHTS = {
    "exact_device": 1.0,
    "exact_component": 0.9,
    "hardware_family": 0.7,
    "os_specific": 0.55,
    "kernel_specific": 0.55,
    "similar_hardware": 0.4,
    "unknown": 0.25,
    "not_applicable": 0.0,
}
VERSION_FACTORS = {
    "exact_target": 1.0,
    "same_branch": 0.8,
    "unknown": 0.6,
    "newer_than_target": 0.4,
    "installed_or_older": 0.35,
    "fixed_before_target": 0.05,
}
STRONG_MATCHES = ("exact_device", "exact_component", "hardware_family")


@dataclass
class DeviceComponent:
    category: str
    label: str
    vendor_id: str | None
    hwid: str | None
    model_key: str | None
    family_key: str | None
    inferred: bool = False


@dataclass
class DeviceContext:
    os_family: str
    distro: str | None
    os_version: str | None
    display_version: str | None
    kernel: str | None
    model_codes: list[str]
    product_line: str | None
    components: list[DeviceComponent] = field(default_factory=list)

    def in_scope(self, categories: set[str]) -> list[DeviceComponent]:
        return [c for c in self.components if c.category in categories]


def build_device_context(profile: MatchingProfile) -> DeviceContext:
    comps: list[DeviceComponent] = []
    for c in profile.components:
        model, family = tx.identify_component(c.category, c.bus, c.vendor_id, c.device_id, c.product_name)
        comps.append(
            DeviceComponent(
                category=c.category,
                label=c.product_name or c.vendor_name or c.category,
                vendor_id=c.vendor_id,
                hwid=f"{c.vendor_id}:{c.device_id}" if c.vendor_id and c.device_id else None,
                model_key=model,
                family_key=family,
            )
        )
    # Combo chips: an unidentified USB Bluetooth radio from a known module maker paired with
    # an identified Wi-Fi chip of a combo family is almost certainly the same module.
    wifi = next((c for c in comps if c.category == "wifi" and c.family_key), None)
    fam = tx.family_by_key(wifi.family_key) if wifi and wifi.family_key else None
    if wifi and fam and "bluetooth" in fam.categories:
        for c in comps:
            if c.category == "bluetooth" and not c.model_key and c.vendor_id in ("13d3", "0489", "0e8d", "04ca", "8087", "0bda"):
                c.model_key, c.family_key, c.inferred = wifi.model_key, wifi.family_key, True
    line = None
    if profile.machine_family:
        line = profile.machine_family.lower().replace("asus ", "").strip()
    return DeviceContext(
        os_family=profile.os.family,
        distro=profile.os.distro_id,
        os_version=profile.os.version,
        display_version=profile.os.display_version,
        kernel=profile.os.kernel_version,
        model_codes=tx.model_code_tokens(profile.machine_model, profile.machine_family),
        product_line=line,
        components=comps,
    )


@dataclass
class IssueView:
    hardware_models: list[str]
    hardware_families: list[str]
    hardware_ids: list[str]
    laptop_mentions: list[str]
    os_mentions: list[dict]
    version_mentions: dict[str, list[str]]
    text: str = ""
    fixed_in_version: str | None = None


@dataclass
class UpdateContext:
    component_type: str
    target_version: str
    current_version: str | None
    external_id: str | None = None


@dataclass
class CompatResult:
    match_level: str
    version_match: str
    weight: float
    matched_attributes: dict
    explanation: str

    @property
    def match_weight(self) -> float:
        return MATCH_WEIGHTS[self.match_level]

    @property
    def version_factor(self) -> float:
        return VERSION_FACTORS[self.version_match]


VERSION_KEYS = {
    "kernel": ("kernel",),
    "linux-firmware": ("firmware",),
    "nvidia-driver": ("nvidia",),
    "windows-cumulative": ("kb", "windows_build"),
    "windows-feature": ("windows_version",),
}


_PKG_PREFIX = re.compile(r"^[A-Za-z][\w+.]*?(?:-[A-Za-z][\w+.]*)*-(?=\d)")


def normalize_fixed_in(value: str | None) -> str | None:
    """'kernel-6.9.4-200.fc40' -> '6.9.4-200.fc40'; leaves plain versions untouched."""
    if not value:
        return None
    v = value.strip().split()[0].rstrip(",")
    return _PKG_PREFIX.sub("", v) or None


def _version_match(issue: IssueView, update: UpdateContext) -> tuple[str, list[str]]:
    fixed = normalize_fixed_in(issue.fixed_in_version)
    if fixed and re.match(r"\d", fixed):
        try:
            if _cmp(update, update.target_version, fixed) >= 0:
                return "fixed_before_target", [fixed]
        except (ValueError, TypeError):
            pass
    mentions = [m for k in VERSION_KEYS.get(update.component_type, ()) for m in issue.version_mentions.get(k, [])]
    if not mentions:
        return "unknown", []
    target, current = update.target_version, update.current_version
    if update.component_type == "windows-cumulative":
        kb = (update.external_id or "").upper()
        build = ".".join(str(x) for x in windows_build_tuple(target)[-2:])
        if any(m.upper() == kb or m == build for m in mentions):
            return "exact_target", mentions
        return "unknown", mentions
    for m in mentions:
        if _equal(update, m, target):
            return "exact_target", mentions
    try:
        # Reported only against the version already installed (or older): updating does not
        # introduce it. Requires fully specified versions; a bare branch like "7.3" is ambiguous.
        precise = [m for m in mentions if len(numeric_parts(m)) >= 3 or update.component_type == "linux-firmware"]
        if current and precise and len(precise) == len(mentions) and all(_cmp(update, m, current) <= 0 for m in precise):
            return "installed_or_older", mentions
    except (ValueError, TypeError):
        pass
    depth = 1 if update.component_type == "nvidia-driver" else 2
    if update.component_type != "linux-firmware" and any(same_branch(m, target, depth) for m in mentions):
        return "same_branch", mentions
    try:
        if all(_cmp(update, m, target) > 0 for m in mentions):
            return "newer_than_target", mentions
    except (ValueError, TypeError):
        pass
    return "unknown", mentions


def _equal(update: UpdateContext, a: str, b: str) -> bool:
    if update.component_type == "kernel":
        return kernel_upstream(a) == kernel_upstream(b) and ("-" not in a or compare_versions(a, b) == 0)
    if update.component_type == "linux-firmware":
        return a[:8] == b[:8]
    return compare_versions(a, b) == 0


def _cmp(update: UpdateContext, a: str, b: str) -> int:
    if update.component_type == "kernel":
        return compare_versions(kernel_upstream(a), kernel_upstream(b))
    if update.component_type == "linux-firmware":
        return compare_versions(a[:8], b[:8])
    if update.component_type == "windows-feature":
        return (a.upper() > b.upper()) - (a.upper() < b.upper())
    return compare_versions(a, b)


def evaluate(device: DeviceContext, issue: IssueView, update: UpdateContext) -> CompatResult:
    attrs: dict = {}
    scope = tx.COMPONENT_SCOPES.get(update.component_type, {"gpu", "wifi", "bluetooth", "ethernet", "chipset"})
    comps = device.in_scope(scope)

    issue_os_families = {o["family"] for o in issue.os_mentions}
    version_match, mentions = _version_match(issue, update)
    if mentions:
        attrs["versions_mentioned"] = mentions[:5]

    def result(level: str, why: str) -> CompatResult:
        weight = round(MATCH_WEIGHTS[level] * VERSION_FACTORS[version_match], 4)
        return CompatResult(level, version_match, weight, attrs, why)

    if issue_os_families and device.os_family not in issue_os_families:
        return result("not_applicable", f"Reports concern {', '.join(sorted(issue_os_families))}; this device runs {device.os_family}.")

    dev_models = {c.model_key: c for c in comps if c.model_key}
    dev_families = {c.family_key: c for c in comps if c.family_key}
    dev_hwids = {c.hwid: c for c in comps if c.hwid}
    issue_models = {tx.gpu_base_model(m) if m.startswith(("rtx", "gtx", "rx ")) else m for m in issue.hardware_models}
    dev_models_base = {tx.gpu_base_model(k) if k.startswith(("rtx", "gtx", "rx ")) else k: c for k, c in dev_models.items()}

    exact = [dev_models_base[m] for m in issue_models if m in dev_models_base] + [dev_hwids[h] for h in issue.hardware_ids if h in dev_hwids]
    family = [dev_families[f] for f in issue.hardware_families if f in dev_families]
    hw_named = bool(issue.hardware_models or issue.hardware_families or issue.hardware_ids)

    text_upper = issue.text.upper() + " " + " ".join(issue.laptop_mentions).upper()
    model_code_hit = [code for code in device.model_codes if code in text_upper]
    if model_code_hit:
        attrs["laptop_model_code"] = model_code_hit
    if device.product_line and device.product_line in issue.text.lower():
        attrs["laptop_product_line"] = device.product_line

    if exact:
        c = exact[0]
        attrs["component"] = c.label + (" (identified via paired Wi-Fi module)" if c.inferred else "")
        if model_code_hit:
            return result("exact_device", f"Reports name your laptop model ({model_code_hit[0]}) and your {c.label}.")
        return result("exact_component", f"Reports name your exact hardware: {c.label}.")
    if model_code_hit and not hw_named:
        return result("exact_device", f"Reports name your laptop model ({model_code_hit[0]}).")
    if family:
        c = family[0]
        named = ", ".join(sorted(issue.hardware_models)) or ", ".join(sorted(issue.hardware_families))
        attrs["component"] = c.label
        attrs["family"] = c.family_key
        return result("hardware_family", f"Reports concern {named}, the same driver family ({c.family_key}) as your {c.label}; not your exact model.")
    if hw_named:
        vendors = {tx.family_vendor(f) for f in issue.hardware_families} - {None}
        dev_vendors = {tx.family_vendor(c.family_key) for c in comps if c.family_key} | {
            tx.GPU_VENDOR_BY_PCI.get(c.vendor_id or "") for c in comps if c.category == "gpu"
        }
        if vendors & dev_vendors:
            return result("similar_hardware", f"Reports concern other {', '.join(sorted(vendors & dev_vendors))} hardware ({', '.join(sorted(issue.hardware_models or issue.hardware_families))}).")
        return result("not_applicable", f"Reports concern hardware this device does not have ({', '.join(sorted(issue.hardware_models or issue.hardware_families))}).")

    same_os = [o for o in issue.os_mentions if o.get("os") == device.distro or (device.os_family == "windows" and o.get("os") == "windows")]
    if same_os:
        ver = next((o["version"] for o in same_os if o.get("version")), None)
        if ver and device.os_version and ver not in (device.os_version, device.display_version) and not (device.os_family == "windows"):
            attrs["os_version_mentioned"] = ver
        attrs["os"] = same_os[0]["os"]
        return result("os_specific", f"No specific hardware named; reports concern {same_os[0]['os']}{' ' + ver if ver else ''}.")
    if update.component_type == "kernel" and version_match in ("exact_target", "same_branch"):
        return result("kernel_specific", "No specific hardware named; reports concern the same kernel series as this update.")
    return result("unknown", "Reports do not identify hardware or OS details that can be compared with this device.")
