import type { Recommendation } from "./types";

/** Backend timestamps are UTC; some are serialized without an offset. */
export function parseTime(iso: string): Date {
  const hasZone = /(Z|[+-]\d{2}:?\d{2})$/.test(iso);
  return new Date(hasZone || !iso.includes("T") ? iso : `${iso}Z`);
}

export function relTime(iso: string | null | undefined): string {
  if (!iso) return "never";
  const t = parseTime(iso).getTime();
  if (Number.isNaN(t)) return iso;
  const s = Math.round((Date.now() - t) / 1000);
  const abs = Math.abs(s);
  const fmt = (n: number, u: string) => `${n} ${u}${n === 1 ? "" : "s"}`;
  let out: string;
  if (abs < 60) out = "just now";
  else if (abs < 3600) out = fmt(Math.round(abs / 60), "minute");
  else if (abs < 86400) out = fmt(Math.round(abs / 3600), "hour");
  else if (abs < 86400 * 45) out = fmt(Math.round(abs / 86400), "day");
  else out = fmt(Math.round(abs / (86400 * 30)), "month");
  if (out === "just now") return out;
  return s >= 0 ? `${out} ago` : `in ${out}`;
}

export function dateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = parseTime(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, { year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

export function date(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = parseTime(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}

export function bytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

export const REC_LABEL: Record<Recommendation, string> = {
  INSTALL: "Install",
  CONDITIONAL: "Conditional",
  POSTPONE: "Postpone",
  AVOID: "Avoid",
  INSUFFICIENT_DATA: "Insufficient data",
};

export const REC_ORDER: Record<Recommendation, number> = {
  AVOID: 0,
  POSTPONE: 1,
  CONDITIONAL: 2,
  INSUFFICIENT_DATA: 2,
  INSTALL: 3,
};

export const LEVEL_LABEL: Record<string, string> = {
  low: "Low",
  moderate: "Moderate",
  high: "High",
  critical: "Critical",
  unknown: "Unknown",
};

export const EVIDENCE_STATE_LABEL: Record<string, string> = {
  confirmed_problem: "Confirmed problem",
  confirmed_compatibility: "Confirmed compatibility",
  no_known_problems: "No known problems",
  no_problems_reported_by_available_sources: "No problems in available sources",
  insufficient_evidence: "Insufficient evidence",
  sources_unavailable: "Sources unavailable",
  stale_evidence_only: "Stale evidence only",
};

export const TECHNICAL_RISK_STATE_LABEL: Record<string, string> = {
  CONFIRMED_LOW_RISK: "Confirmed low risk",
  OBSERVED_LOW_RISK: "Observed low risk",
  ELEVATED_RISK: "Elevated risk",
  HIGH_RISK: "High risk",
  UNKNOWN: "Unknown — insufficient evidence",
};

export const EVIDENCE_PRESENTATION_LABEL: Record<string, string> = {
  no_evidence: "No evidence collected",
  no_matching_evidence: "No matching evidence for this device",
  evidence_unavailable: "Evidence unavailable (sources failed)",
  evidence_not_yet_collected: "Evidence not yet collected",
  evidence_stale: "Evidence stale",
  evidence_irrelevant: "Evidence collected but irrelevant",
  confirmed_compatible: "Confirmed compatible",
  confirmed_incompatible: "Confirmed incompatible",
};

export const SOURCE_RESULT_LABEL: Record<string, string> = {
  SUCCESS_WITH_RESULTS: "Results found",
  SUCCESS_NO_RESULTS: "Searched — zero results",
  PARTIAL_RESULTS: "Partial results",
  AUTHENTICATION_REQUIRED: "Authentication required",
  RATE_LIMITED: "Rate limited",
  ACCESS_DENIED: "Access denied",
  TIMEOUT: "Timeout",
  NETWORK_ERROR: "Network error",
  PARSE_ERROR: "Parse error",
  UNSUPPORTED: "Unsupported",
  STALE_DATA: "Stale cached data",
};

export const MATCH_LABEL: Record<string, string> = {
  exact_device: "Exact laptop/device model",
  exact_component: "Exact component (same hardware IDs)",
  hardware_family: "Same hardware family",
  os_specific: "Same OS / distribution",
  kernel_specific: "Same kernel branch",
  similar_hardware: "Similar hardware",
  unknown: "Match unknown",
  not_applicable: "Does not apply to this device",
};

export const VERSION_LABEL: Record<string, string> = {
  exact_target: "reported on this exact version",
  installed_or_older: "reported on the installed or an older version",
  same_branch: "reported on the same release branch",
  newer_than_target: "reported on a newer version",
  fixed_before_target: "fixed before this version",
  unknown: "version not stated",
};

export const STATUS_LABEL: Record<string, string> = {
  confirmed_fixed: "Confirmed fixed",
  unresolved: "Unresolved",
  partially_fixed: "Partially fixed",
  unknown: "Unknown",
  under_investigation: "Under investigation",
};

export const EVIDENCE_LABEL: Record<string, string> = {
  single_report: "Single report",
  multiple_independent: "Multiple independent reports",
  reproducible: "Reproducible",
  vendor_confirmed: "Vendor confirmed",
  unverified: "Unverified",
};

export const CATEGORY_LABEL: Record<string, string> = {
  gpu: "Graphics",
  wifi: "Wi-Fi",
  bluetooth: "Bluetooth",
  ethernet: "Ethernet",
  chipset: "Chipset",
  audio: "Audio",
  storage: "Storage",
  other: "Other",
};

export const COMPONENT_TYPE_LABEL: Record<string, string> = {
  kernel: "Kernel",
  "linux-firmware": "Linux firmware",
  "nvidia-driver": "NVIDIA driver",
  "windows-cumulative": "Windows cumulative update",
  "windows-feature": "Windows feature update",
  "system-firmware": "System firmware",
};

export function humanize(s: string | null | undefined): string {
  if (!s) return "—";
  const t = s.replace(/_/g, " ");
  return t.charAt(0).toUpperCase() + t.slice(1);
}

export function hostOf(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}
