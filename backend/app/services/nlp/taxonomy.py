"""Hardware, OS and issue taxonomies used by extraction and compatibility matching.

Adding hardware support means adding entries here; no other module needs to change.
USB/PCI ID tables are best-effort (taken from upstream driver ID tables) and are only
used to *identify* hardware, never to claim compatibility on their own.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class HardwareModel:
    key: str
    label: str
    patterns: tuple[str, ...]
    pci_ids: tuple[tuple[str, str], ...] = ()
    usb_ids: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class HardwareFamily:
    key: str
    label: str
    vendor: str
    categories: tuple[str, ...]
    models: tuple[HardwareModel, ...]
    family_patterns: tuple[str, ...] = ()
    linux_drivers: tuple[str, ...] = ()
    github_repos: tuple[str, ...] = ()
    compiled: dict = field(default_factory=dict, compare=False, hash=False)


HARDWARE_FAMILIES: tuple[HardwareFamily, ...] = (
    HardwareFamily(
        key="mt792x",
        label="MediaTek MT7921/MT7922 (Filogic 330/335)",
        vendor="mediatek",
        categories=("wifi", "bluetooth"),
        models=(
            HardwareModel(
                "mt7921",
                "MediaTek MT7921",
                (r"\bmt7921[a-z]{0,2}\b", r"filogic\s*330", r"\brz608\b"),
                pci_ids=(("14c3", "7961"), ("14c3", "0608")),
                usb_ids=(("0e8d", "0608"), ("13d3", "3563"), ("13d3", "3564"), ("13d3", "3567"), ("0489", "e0c8"), ("0489", "e0cd"), ("04ca", "3802")),
            ),
            HardwareModel(
                "mt7922",
                "MediaTek MT7922",
                (r"\bmt7922[a-z]{0,2}\b", r"filogic\s*335", r"\brz616\b"),
                pci_ids=(("14c3", "0616"),),
                usb_ids=(("13d3", "3568"), ("0489", "e0d8"), ("0489", "e0d9")),
            ),
        ),
        family_patterns=(r"\bmt792x\b", r"\bmt76\b", r"\bmt7921e\b", r"mediatek\s+(?:wi-?fi|wireless|wlan)"),
        linux_drivers=("mt7921e", "mt7921u", "mt7921s", "btmtk"),
        github_repos=("openwrt/mt76",),
    ),
    HardwareFamily(
        key="mt7925",
        label="MediaTek MT7925 (Filogic 360)",
        vendor="mediatek",
        categories=("wifi", "bluetooth"),
        models=(HardwareModel("mt7925", "MediaTek MT7925", (r"\bmt7925[a-z]{0,2}\b", r"filogic\s*360"), pci_ids=(("14c3", "7925"),)),),
        family_patterns=(r"\bmt7925e\b",),
        linux_drivers=("mt7925e",),
        github_repos=("openwrt/mt76",),
    ),
    HardwareFamily(
        key="intel-ax",
        label="Intel Wi-Fi 6/6E (AX200/AX201/AX210/AX211)",
        vendor="intel",
        categories=("wifi", "bluetooth"),
        models=(
            HardwareModel("ax200", "Intel Wi-Fi 6 AX200", (r"\bax200\b",), pci_ids=(("8086", "2723"),), usb_ids=(("8087", "0029"),)),
            HardwareModel(
                "ax201",
                "Intel Wi-Fi 6 AX201",
                (r"\bax201\b",),
                pci_ids=(("8086", "a0f0"), ("8086", "43f0"), ("8086", "06f0"), ("8086", "02f0"), ("8086", "34f0")),
                usb_ids=(("8087", "0026"),),
            ),
            HardwareModel("ax210", "Intel Wi-Fi 6E AX210", (r"\bax210\b",), pci_ids=(("8086", "2725"),), usb_ids=(("8087", "0032"),)),
            HardwareModel("ax211", "Intel Wi-Fi 6E AX211", (r"\bax211\b",), pci_ids=(("8086", "51f0"), ("8086", "51f1"), ("8086", "54f0"), ("8086", "7a70"), ("8086", "7af0"))),
            HardwareModel("ax411", "Intel Wi-Fi 6E AX411", (r"\bax411\b",)),
        ),
        family_patterns=(r"\biwlwifi\b", r"intel\s+(?:wi-?fi\s*6e?|wireless)", r"\bbtintel\b"),
        linux_drivers=("iwlwifi", "iwlmvm", "btintel"),
    ),
    HardwareFamily(
        key="intel-be",
        label="Intel Wi-Fi 7 (BE200/BE201/BE202)",
        vendor="intel",
        categories=("wifi", "bluetooth"),
        models=(
            HardwareModel("be200", "Intel Wi-Fi 7 BE200", (r"\bbe200\b",), pci_ids=(("8086", "272b"),), usb_ids=(("8087", "0036"),)),
            HardwareModel("be201", "Intel Wi-Fi 7 BE201", (r"\bbe20[12]\b",)),
        ),
        family_patterns=(r"intel\s+wi-?fi\s*7",),
        linux_drivers=("iwlwifi", "iwlmld"),
    ),
    HardwareFamily(
        key="intel-ac",
        label="Intel Wireless-AC (8265/9260/9560)",
        vendor="intel",
        categories=("wifi", "bluetooth"),
        models=(
            HardwareModel("ac9560", "Intel Wireless-AC 9560", (r"\b9560\b",), pci_ids=(("8086", "9df0"), ("8086", "a370"), ("8086", "31dc"), ("8086", "30dc"))),
            HardwareModel("ac9260", "Intel Wireless-AC 9260", (r"\b9260\b",), pci_ids=(("8086", "2526"),)),
            HardwareModel("ac8265", "Intel Wireless 8265", (r"\b8265\b",), pci_ids=(("8086", "24fd"),)),
        ),
        family_patterns=(r"wireless-ac",),
        linux_drivers=("iwlwifi",),
    ),
    HardwareFamily(
        key="rtw89",
        label="Realtek RTL8852/RTL8922 (rtw89)",
        vendor="realtek",
        categories=("wifi", "bluetooth"),
        models=(
            HardwareModel("rtl8852ae", "Realtek RTL8852AE", (r"\brtl?8852ae\b",), pci_ids=(("10ec", "8852"),)),
            HardwareModel("rtl8852be", "Realtek RTL8852BE", (r"\brtl?8852be\b",), pci_ids=(("10ec", "b852"),)),
            HardwareModel("rtl8852ce", "Realtek RTL8852CE", (r"\brtl?8852ce\b",), pci_ids=(("10ec", "c852"),)),
            HardwareModel("rtl8922ae", "Realtek RTL8922AE", (r"\brtl?8922ae\b",), pci_ids=(("10ec", "8922"),)),
        ),
        family_patterns=(r"\brtw89\b", r"\brtl8852\w*"),
        linux_drivers=("rtw89_8852ae", "rtw89_8852be", "rtw89_8852ce", "rtw89_8922ae"),
    ),
    HardwareFamily(
        key="rtw88",
        label="Realtek RTL8821/RTL8822 (rtw88)",
        vendor="realtek",
        categories=("wifi", "bluetooth"),
        models=(
            HardwareModel("rtl8822ce", "Realtek RTL8822CE", (r"\brtl?8822ce\b",), pci_ids=(("10ec", "c822"),)),
            HardwareModel("rtl8821ce", "Realtek RTL8821CE", (r"\brtl?8821ce\b",), pci_ids=(("10ec", "c821"),)),
            HardwareModel("rtl8822be", "Realtek RTL8822BE", (r"\brtl?8822be\b",), pci_ids=(("10ec", "b822"),)),
        ),
        family_patterns=(r"\brtw88\b",),
        linux_drivers=("rtw88_8822ce", "rtw88_8821ce", "rtw88_8822be"),
    ),
    HardwareFamily(
        key="ath11k",
        label="Qualcomm QCA6390/WCN6855 (ath11k)",
        vendor="qualcomm",
        categories=("wifi", "bluetooth"),
        models=(
            HardwareModel("qca6390", "Qualcomm QCA6390", (r"\bqca6390\b",), pci_ids=(("17cb", "1101"),)),
            HardwareModel("wcn6855", "Qualcomm WCN6855", (r"\bwcn6855\b", r"\bqca206x\b"), pci_ids=(("17cb", "1103"),)),
        ),
        family_patterns=(r"\bath11k\b",),
        linux_drivers=("ath11k_pci",),
    ),
    HardwareFamily(
        key="ath12k",
        label="Qualcomm WCN7850 (ath12k)",
        vendor="qualcomm",
        categories=("wifi", "bluetooth"),
        models=(HardwareModel("wcn7850", "Qualcomm WCN7850", (r"\bwcn7850\b", r"\bfastconnect\s*7800\b"), pci_ids=(("17cb", "1107"),)),),
        family_patterns=(r"\bath12k\b",),
        linux_drivers=("ath12k_pci",),
    ),
)

# --------------------------------------------------------------------------- GPUs
# GPU models are extracted generically (e.g. "rtx 2050") and mapped to architecture families.

_GPU_PATTERNS = (
    re.compile(r"\b(rtx|gtx)\s?-?(\d{4}|\d{3,4}m?)\s?(ti|super)?\b", re.I),
    re.compile(r"\b(rx)\s?-?(\d{3,4})\s?(xtx|xt|gre)?\b", re.I),
    re.compile(r"\bradeon\s+(\d{3})(m)\b", re.I),
    re.compile(r"\barc\s+([ab]\d{3})(m)?\b", re.I),
)


def gpu_family(model_key: str) -> str | None:
    m = re.match(r"(rtx|gtx) (\d{4})", model_key)
    if m:
        kind, num = m.group(1), int(m.group(2))
        if kind == "gtx":
            return "nvidia-turing" if 1600 <= num < 1700 else "nvidia-pascal" if 1000 <= num < 1100 else None
        series = num // 1000
        if num == 2050:
            return "nvidia-ampere"  # GA107 despite the 20-series name
        return {2: "nvidia-turing", 3: "nvidia-ampere", 4: "nvidia-ada", 5: "nvidia-blackwell"}.get(series)
    m = re.match(r"rx (\d{3,4})", model_key)
    if m:
        num = int(m.group(1))
        return {5: "amd-rdna1", 6: "amd-rdna2", 7: "amd-rdna3", 9: "amd-rdna4"}.get(num // 1000) if num >= 1000 else "amd-polaris"
    m = re.match(r"radeon (\d{3})m", model_key)
    if m:
        num = int(m.group(1))
        return "amd-rdna2" if num in (660, 680) else "amd-rdna3" if num in (740, 760, 780, 880, 890, 8060, 8050) else None
    m = re.match(r"arc ([ab])\d{3}", model_key)
    if m:
        return "intel-arc-alchemist" if m.group(1) == "a" else "intel-arc-battlemage"
    if model_key.startswith("intel-gen12"):
        return "intel-gen12"
    return None


def gpu_models(text: str) -> set[str]:
    found: set[str] = set()
    for pat in _GPU_PATTERNS:
        for m in pat.finditer(text):
            g = [x.lower() for x in m.groups() if x]
            if g[0] in ("rtx", "gtx"):
                if not g[1].isdigit() or len(g[1]) != 4:
                    continue
                key = f"{g[0]} {g[1]}" + (f" {g[2]}" if len(g) > 2 else "")
            elif g[0] == "rx":
                key = f"rx {g[1]}" + (f" {g[2]}" if len(g) > 2 else "")
            elif pat.pattern.startswith(r"\bradeon"):
                key = f"radeon {g[0]}m"
            else:
                key = f"arc {g[0]}"
            found.add(key)
    return found


def gpu_base_model(model_key: str) -> str:
    """`rtx 4060 ti` -> `rtx 4060` for family-level comparison."""
    return " ".join(model_key.split()[:2])


GPU_VENDOR_BY_PCI = {"10de": "nvidia", "1002": "amd", "8086": "intel"}

_INTEL_IGPU = re.compile(r"(tiger\s?lake|alder\s?lake|raptor\s?lake|rocket\s?lake|iris\s?xe|uhd graphics|meteor\s?lake|lunar\s?lake|arrow\s?lake)", re.I)


def identify_gpu(product_name: str | None, vendor_id: str | None) -> tuple[str | None, str | None]:
    """Returns (model_key, family_key) for a detected GPU component."""
    name = product_name or ""
    models = gpu_models(name)
    if models:
        model = sorted(models, key=len, reverse=True)[0]
        return model, gpu_family(model)
    if vendor_id == "8086" and _INTEL_IGPU.search(name):
        gen = _INTEL_IGPU.search(name).group(1).lower().replace(" ", "")
        if gen in ("meteorlake", "lunarlake", "arrowlake"):
            return f"intel-xe-lpg ({gen})", "intel-xe-lpg"
        return f"intel-gen12 ({gen})", "intel-gen12"
    return None, None


# --------------------------------------------------------------------------- lookups


def _compile(family: HardwareFamily) -> dict:
    if not family.compiled:
        family.compiled["models"] = [(m, [re.compile(p, re.I) for p in m.patterns]) for m in family.models]
        family.compiled["family"] = [re.compile(p, re.I) for p in family.family_patterns]
    return family.compiled


def families_for_category(category: str) -> list[HardwareFamily]:
    return [f for f in HARDWARE_FAMILIES if category in f.categories]


def identify_component(category: str, bus: str, vendor_id: str | None, device_id: str | None, product_name: str | None) -> tuple[str | None, str | None]:
    """Maps a detected component to (model_key, family_key) via IDs first, then names."""
    if category == "gpu":
        return identify_gpu(product_name, vendor_id)
    ids = (vendor_id or "", device_id or "")
    for fam in families_for_category(category):
        for model in fam.models:
            if (bus == "pci" and ids in model.pci_ids) or (bus == "usb" and ids in model.usb_ids):
                return model.key, fam.key
    if product_name:
        for fam in families_for_category(category):
            for model, pats in _compile(fam)["models"]:
                if any(p.search(product_name) for p in pats):
                    return model.key, fam.key
    return None, None


def hardware_mentions(text: str) -> tuple[set[str], set[str]]:
    """Returns (model_keys, family_keys) mentioned in free text."""
    models: set[str] = set()
    families: set[str] = set()
    for fam in HARDWARE_FAMILIES:
        c = _compile(fam)
        for model, pats in c["models"]:
            if any(p.search(text) for p in pats):
                models.add(model.key)
                families.add(fam.key)
        if any(p.search(text) for p in c["family"]):
            families.add(fam.key)
    for g in gpu_models(text):
        models.add(g)
        fam = gpu_family(g)
        if fam:
            families.add(fam)
    return models, families


def family_by_key(key: str) -> HardwareFamily | None:
    return next((f for f in HARDWARE_FAMILIES if f.key == key), None)


def family_vendor(key: str) -> str | None:
    fam = family_by_key(key)
    if fam:
        return fam.vendor
    for prefix in ("nvidia", "amd", "intel"):
        if key.startswith(prefix):
            return prefix
    return None


def model_family(model_key: str) -> str | None:
    for fam in HARDWARE_FAMILIES:
        if any(m.key == model_key for m in fam.models):
            return fam.key
    return gpu_family(model_key)


# --------------------------------------------------------------------------- issue categories

SEVERITY_ORDER = ("low", "medium", "high", "critical")
SEVERITY_SCORE = {"low": 20.0, "medium": 45.0, "high": 75.0, "critical": 100.0}


@dataclass(frozen=True)
class IssueCategory:
    key: str
    label: str
    default_severity: str
    patterns: tuple[str, ...]


ISSUE_CATEGORIES: tuple[IssueCategory, ...] = (
    IssueCategory(
        "boot_failure",
        "Boot failure",
        "critical",
        (r"won'?t boot", r"(?:does|did) ?n[o']t boot", r"fails? to boot", r"boot ?loop", r"unbootable", r"stuck (?:at|on) (?:boot|the logo|splash)", r"kernel panic", r"emergency mode", r"inaccessible_boot_device", r"no bootable", r"black screen (?:on|at|after) boot"),
    ),
    IssueCategory("data_loss", "Data loss or corruption", "critical", (r"data loss", r"lost (?:all )?(?:my )?files", r"(?:file ?system|data|disk) corrupt", r"corrupt(?:ed|ion) (?:files?|data|filesystem|partition)")),
    IssueCategory(
        "system_crash",
        "System crash or freeze",
        "high",
        (r"\bcrash(?:es|ed|ing)?\b", r"\bfreez(?:e|es|ing)\b", r"\bfroze\b", r"\bhangs?\b", r"\bbsod\b", r"blue ?screen", r"\boops\b", r"null pointer", r"\block ?ups?\b", r"hard ?lock", r"\bxid\b", r"fallen off the bus", r"\bsegfault", r"general protection fault"),
    ),
    IssueCategory(
        "display",
        "Display or graphics failure",
        "high",
        (r"black screen", r"no (?:display|signal|video output)", r"\bflicker", r"artifact", r"screen tearing", r"external (?:monitor|display)s? (?:not|isn'?t|aren'?t)", r"wrong resolution", r"brightness (?:control|doesn)", r"\bhdr\b.*broken", r"display (?:not|isn'?t) (?:detected|working)"),
    ),
    IssueCategory(
        "wifi_connectivity",
        "Wi-Fi connectivity",
        "high",
        (r"wi-?fi (?:not|isn'?t|stopped|doesn'?t|won'?t|keeps|drops|disconnect)", r"(?:no|lost|missing) wi-?fi", r"wireless (?:not|isn'?t|stopped|doesn'?t) work", r"(?:can'?t|cannot|unable to) (?:connect|see|find|scan)", r"disconnect", r"\bdrops? (?:connection|out)", r"no (?:wireless )?networks? (?:found|shown|visible|detected)", r"not (?:detecting|showing|finding) (?:any )?(?:wi-?fi )?networks", r"wlan\d? (?:missing|gone|disappear)", r"wi-?fi (?:adapter )?(?:missing|gone|disappeared)", r"firmware (?:failed|fails|error)", r"failed to load firmware", r"slow wi-?fi", r"throughput", r"band-?steering", r"roam"),
    ),
    IssueCategory("bluetooth", "Bluetooth", "medium", (r"bluetooth (?:not|isn'?t|stopped|doesn'?t|won'?t|keeps|disconnect|broken|missing|issue|problem)", r"(?:no|lost|missing) bluetooth", r"(?:headphones?|earbuds|controller|mouse|keyboard) (?:keeps? )?disconnect", r"bluetooth adapter (?:not|missing)", r"\bbtusb\b.*(?:fail|error|timeout)", r"hci\d.*(?:timeout|fail)")),
    IssueCategory("suspend_resume", "Suspend / resume", "high", (r"\bsuspend", r"\bresume\b", r"wake (?:up )?from sleep", r"\bhibernat", r"after sleep", r"s0ix", r"modern standby", r"\bs2idle\b")),
    IssueCategory("install_failure", "Installation failure", "medium", (r"fail(?:ed|s)? to install", r"install(?:ation)? fail", r"0x800f\w{4}", r"0x8007\w{4}", r"akmods? (?:fail|error)", r"dkms (?:build )?fail", r"module (?:failed|fails) to build", r"(?:build|compile) error", r"rolled? back")),
    IssueCategory("performance", "Performance regression", "medium", (r"\bstutter", r"fps (?:drop|loss)", r"performance (?:regression|drop|loss|issue)", r"\blag(?:gy|ging)?\b", r"high cpu", r"slow(?:er)? (?:performance|speeds?)", r"frame ?time")),
    IssueCategory("audio", "Audio", "medium", (r"no (?:sound|audio)", r"audio (?:crackl|not working|stopped|broken|issue)", r"speakers? (?:not|stopped)", r"microphone (?:not|stopped)")),
    IssueCategory("power_thermal", "Power / thermal", "medium", (r"battery (?:drain|life)", r"overheat", r"\bfans? (?:always|constantly|loud|spinning)", r"power (?:consumption|draw)", r"(?:not|won'?t) (?:charge|charging)")),
    IssueCategory("other", "Other / unclassified", "low", ()),
)

CATEGORY_BY_KEY = {c.key: c for c in ISSUE_CATEGORIES}

# Which update component types plausibly affect which issue categories / hardware categories.
COMPONENT_SCOPES = {
    "kernel": {"gpu", "wifi", "bluetooth", "ethernet", "chipset", "audio", "system"},
    "linux-firmware": {"gpu", "wifi", "bluetooth", "audio"},
    "nvidia-driver": {"gpu"},
    "amd-gpu-driver": {"gpu"},
    "intel-gpu-driver": {"gpu"},
    "wifi-driver": {"wifi"},
    "bluetooth-driver": {"bluetooth"},
    "windows-cumulative": {"gpu", "wifi", "bluetooth", "ethernet", "chipset", "audio", "system"},
    "windows-feature": {"gpu", "wifi", "bluetooth", "ethernet", "chipset", "audio", "system"},
    "system-firmware": {"system", "chipset"},
}

# Linux distributions and Windows mentions.
OS_PATTERNS: tuple[tuple[str, str, str], ...] = (
    # (os_key, family, regex) — version captured in group 1 when present
    ("fedora", "linux", r"\bfedora(?:\s+(?:linux|workstation|kde|silverblue))?\s*(?:release\s*)?(\d{2})?\b|\bf(\d{2})\b(?=.*fedora)|\bfc(\d{2})\b"),
    ("ubuntu", "linux", r"\b(?:k|x|l)?ubuntu\s*(\d{2}\.\d{2})?"),
    ("debian", "linux", r"\bdebian\s*(\d{2})?\b"),
    ("linuxmint", "linux", r"\blinux mint\s*(\d{2}(?:\.\d)?)?"),
    ("arch", "linux", r"\barch ?linux\b|\barch\b(?= (?:user|install|wiki|kernel|package))()"),
    ("opensuse", "linux", r"\bopensuse(?:\s+(?:tumbleweed|leap))?\b()"),
    ("pop", "linux", r"\bpop!?_?os\s*(\d{2}\.\d{2})?"),
    ("manjaro", "linux", r"\bmanjaro\b()"),
    ("nixos", "linux", r"\bnixos\b()"),
    ("windows", "windows", r"\bwindows\s*(10|11)\b|\bwin\s?(10|11)\b"),
)
_OS_COMPILED = [(k, fam, re.compile(p, re.I)) for k, fam, p in OS_PATTERNS]


def os_mentions(text: str) -> list[dict]:
    out: dict[tuple[str, str | None], dict] = {}
    for key, fam, pat in _OS_COMPILED:
        for m in pat.finditer(text):
            ver = next((g for g in m.groups() if g), None)
            out[(key, ver)] = {"os": key, "family": fam, "version": ver}
    # Drop version-less duplicates when a versioned mention exists.
    versioned = {k for k, v in out if v}
    return [v for (k, ver), v in out.items() if ver or k not in versioned]


LAPTOP_BRANDS = (
    "asus", "rog", "tuf", "zenbook", "vivobook", "lenovo", "thinkpad", "legion", "ideapad", "yoga",
    "dell", "xps", "inspiron", "latitude", "alienware", "precision", "hp", "omen", "victus", "elitebook",
    "pavilion", "envy", "spectre", "zbook", "acer", "nitro", "predator", "aspire", "swift", "msi",
    "gigabyte", "aorus", "razer", "framework", "galaxy book", "surface", "system76", "tuxedo", "matebook",
)
_LAPTOP = re.compile(r"\b(" + "|".join(re.escape(b) for b in LAPTOP_BRANDS) + r")\b((?:[\s-]+[A-Za-z]*\d[\w-]*|[\s-]+(?:gaming|pro|plus|air|ultra|gen\s?\d+|[A-Z]\d{2,3}[A-Z]{0,3})){1,4})", re.I)


def laptop_mentions(text: str) -> list[str]:
    seen: list[str] = []
    for m in _LAPTOP.finditer(text):
        s = re.sub(r"\s+", " ", (m.group(1) + m.group(2)).strip())
        if s.lower() not in (x.lower() for x in seen):
            seen.append(s)
    return seen[:5]


def model_code_tokens(model: str | None, family: str | None = None) -> list[str]:
    """Distinctive laptop model codes from DMI strings, e.g. 'FX506HF' from
    'ASUS TUF Gaming F15 FX506HF_FX506HF'. Generic words are excluded."""
    tokens: list[str] = []
    for raw in re.split(r"[\s_/(),]+", f"{model or ''} {family or ''}"):
        t = raw.strip("-").upper()
        if len(t) >= 4 and re.search(r"\d", t) and re.search(r"[A-Z]", t) and t not in tokens and not re.fullmatch(r"\d+(\.\d+)?", t):
            tokens.append(t)
    return tokens
