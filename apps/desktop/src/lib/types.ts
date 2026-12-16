export type Recommendation = "INSTALL" | "CONDITIONAL" | "POSTPONE" | "AVOID" | "INSUFFICIENT_DATA";
export type RiskLevel = "low" | "moderate" | "high" | "critical" | "unknown";
export type EvidenceState =
  | "confirmed_problem"
  | "confirmed_compatibility"
  | "no_known_problems"
  | "no_problems_reported_by_available_sources"
  | "insufficient_evidence"
  | "sources_unavailable"
  | "stale_evidence_only";

export interface AppStatus {
  cloud_sync: boolean;
  registered: boolean;
  device_id: string | null;
  backend_url: string;
  last_scan_at: string | null;
  last_sync_at: string | null;
  last_sync_error: string | null;
  pending_marks: number;
  syncing: boolean;
  app_version: string;
}

export interface Settings {
  backend_url: string;
  cloud_sync: boolean;
  auto_sync: boolean;
  sync_interval_minutes: number;
  theme: "dark" | "light";
  desktop_notifications: boolean;
}

export interface DriverInfo {
  name: string | null;
  version: string | null;
  normalized_version: string | null;
  provider: string | null;
  date: string | null;
  in_tree: boolean;
}

export interface HardwareComponent {
  key: string;
  category: "gpu" | "wifi" | "bluetooth" | "ethernet" | "chipset" | "audio" | "storage" | "other";
  bus: string;
  vendor_name: string | null;
  product_name: string | null;
  vendor_id: string | null;
  device_id: string | null;
  subsystem_vendor_id: string | null;
  subsystem_device_id: string | null;
  revision: string | null;
  class_code: string | null;
  driver: DriverInfo | null;
}

export interface SystemProfile {
  schema_version: number;
  scanned_at: string;
  scan_duration_ms: number;
  platform: string;
  os: {
    family: string;
    name: string | null;
    distro_id: string | null;
    version: string | null;
    version_codename: string | null;
    display_version: string | null;
    build: string | null;
    edition: string | null;
    kernel_version: string | null;
    architecture: string;
  };
  machine: { manufacturer: string | null; model: string | null; family: string | null; product_version: string | null; board_vendor: string | null; board_name: string | null; sku: string | null };
  firmware: {
    bios_vendor: string | null;
    bios_version: string | null;
    bios_date: string | null;
    devices: { name: string; vendor: string | null; version: string | null; plugin: string | null }[];
    available_updates: { device_name: string; vendor: string | null; current_version: string | null; available_version: string; summary: string | null; release_date: string | null; details_url: string | null; source: string }[];
  };
  cpu: { vendor: string | null; model: string | null; cores: number | null; threads: number | null; microcode: string | null } | null;
  components: HardwareComponent[];
  kernel_modules: { name: string; version: string | null }[];
  dkms: { module: string; version: string; kernel: string | null; arch: string | null; status: string }[];
  packages: { name: string; version: string; arch: string | null; manager: string }[];
  warnings: { probe: string; message: string }[];
}

export interface VersionChange {
  subject: string;
  name: string;
  kind: "added" | "removed" | "updated";
  from: string | null;
  to: string | null;
}

export interface StoredChange extends Omit<VersionChange, "kind"> {
  kind: string;
  scan_id: number;
  detected_at: string;
}

export interface ScanSummary {
  id: number;
  scanned_at: string;
  warnings: number;
}

export interface LatestScan {
  id: number;
  profile: SystemProfile;
  matching: Record<string, unknown>;
}

export interface ScanResult {
  id: number;
  profile: SystemProfile;
  changes: VersionChange[];
}

export interface Fetched<T> {
  value: T;
  fetched_at: string;
  cached: boolean;
  stale_reason: string | null;
}

export interface SyncProgress {
  stage: string;
  message: string;
}

export interface SyncReport {
  device_id: string;
  registered_now: boolean;
  updates_total: number;
  newly_installed: number[];
  new_notifications: NotificationItem[];
  marks_pushed: number;
  finished_at: string;
}

export interface NetworkEntry {
  id: number;
  at: string;
  method: string;
  url: string;
  purpose: string;
  status: number | null;
  bytes_sent: number;
  bytes_received: number;
  duration_ms: number;
  error: string | null;
}

export interface AssessmentSummary {
  id: number;
  risk_score: number;
  confidence_score: number;
  security_urgency_score?: number;
  risk_level: RiskLevel;
  confidence_level?: RiskLevel | null;
  security_urgency_level?: RiskLevel | null;
  evidence_state?: EvidenceState | string | null;
  recommendation: Recommendation;
  summary: string;
  created_at: string;
}

export interface UpdateSummary {
  id: number;
  component_type: string;
  component_label: string;
  product: string;
  vendor: string | null;
  current_version: string | null;
  target_version: string;
  release_date: string | null;
  status: "pending" | "installed" | "superseded";
  user_mark: "installed" | "issue_encountered" | "issue_resolved" | null;
  verification: string;
  official_url: string | null;
  install_url: string | null;
  source_key: string;
  assessment: AssessmentSummary | null;
}

export interface SourceStatus {
  source_key: string;
  name: string;
  status: "ok" | "unavailable" | "error" | "rate_limited";
  message: string | null;
  items: number;
}

export interface ManualCheck {
  component_label: string;
  vendor: string;
  reason: string;
  official_url: string;
}

export interface UpdatesResponse {
  items: UpdateSummary[];
  total: number;
  manual_checks: ManualCheck[];
  discovery: SourceStatus[];
  last_assessed_at: string | null;
}

export interface Factor {
  score: number;
  weight: number;
  contribution: number;
  detail: string;
  status?: string;
  applicable?: boolean;
}

export interface ReportedProblem {
  issue_id: number;
  title: string;
  category: string;
  severity: string;
  reports: number;
  independent_reporters: number;
  evidence_level: string;
  match_level: string;
  match_hierarchy?: string;
  version_match: string;
  resolution_status: string;
  lifecycle?: string;
  relevance: number;
  compatibility: string;
  hardware: string[];
  sources: string[];
  affects_recommendation?: string;
}

export interface RecommendationDetail {
  decision: Recommendation;
  primary_reason: string;
  supporting_evidence: { issue_id?: number; title?: string; why?: string; severity?: string; match?: string }[];
  contradicting_evidence: { issue_id?: number; title?: string; why?: string }[];
  missing_information: string[];
  required_conditions: string[];
  reassessment_trigger: string;
  device_applicability: string;
  evidence_state?: string;
  policy_id?: string;
  technical_risk_state?: string;
}

export interface Explanation {
  scoring_version: string;
  model_kind?: string;
  summary: string;
  recommendation: Recommendation;
  risk_level: RiskLevel;
  confidence_level?: RiskLevel;
  security_urgency_level?: RiskLevel;
  security_urgency_score?: number | null;
  security_urgency_known?: boolean;
  technical_risk_state?: string;
  evidence_state?: EvidenceState | string;
  evidence_presentation?: string;
  policy_id?: string;
  why_score: string[];
  why_urgency?: string[];
  reported_problems: ReportedProblem[];
  independent_reporters_total: number;
  affected_hardware: string[];
  device_match: string;
  official_acknowledgement: string;
  fix_available: string;
  resolved_by_this_update: { issue_id: number; title: string; fixed_in: string | null; sources: string[] }[];
  positive_reports: number;
  coverage: string;
  coverage_detail?: {
    applicable: number;
    succeeded: number;
    with_results: number;
    no_results: number;
    unavailable: number;
    stale: number;
    community_succeeded: number;
  };
  verified_at: string;
  release_age_days: number | null;
  collection_age_days?: number | null;
  caveats: string[];
  recommendation_detail?: RecommendationDetail;
  primary_reason?: string;
  required_conditions?: string[];
  reassessment_trigger?: string;
  missing_information?: string[];
  supporting_evidence?: RecommendationDetail["supporting_evidence"];
  contradicting_evidence?: RecommendationDetail["contradicting_evidence"];
}

export interface Coverage {
  applicable: number;
  succeeded: number;
  with_results?: number;
  no_results?: number;
  unavailable?: number;
  stale?: number;
  unsupported?: number;
  community_succeeded?: number;
  coverage_ratio?: number;
  sources: Record<
    string,
    {
      name: string;
      source_name?: string;
      source_type?: string;
      applicable_status?: string;
      search_status?: string;
      status: string;
      result_status?: string;
      message: string | null;
      error_reason?: string | null;
      items: number;
      result_count?: number;
      cached: boolean;
      stale?: boolean;
      kind?: string | null;
      retry_eligible?: boolean;
      last_successful_search?: string | null;
      last_success_at?: string | null;
    }
  >;
}

export interface IssueBase {
  id: number;
  title: string;
  summary: string | null;
  category: string;
  category_label: string;
  severity: string;
  evidence_level: string;
  resolution_status: string;
  fixed_in_version: string | null;
  official_ack: boolean;
  report_count: number;
  independent_reporters: number;
  reproducible_reports: number;
  positive_reports: number;
  hardware_models: string[];
  hardware_families: string[];
  os_mentions: string[];
  version_mentions: Record<string, string[]>;
  laptop_mentions: string[];
  first_seen: string | null;
  last_seen: string | null;
}

export interface CompatibleIssue extends IssueBase {
  match_level: string;
  version_match: string;
  weight: number;
  compatibility: string;
  matched_attributes?: Record<string, unknown>;
}

export interface Report {
  id: number;
  source: string;
  source_name: string;
  source_kind: string;
  source_reliability: number;
  url: string;
  title: string;
  excerpt: string;
  published_at: string | null;
  sentiment: string | null;
  category: string | null;
  severity: string | null;
  evidence_type: string | null;
  tracker_status: string | null;
  duplicate_of_id: number | null;
  duplicate_reason: string | null;
  extraction_method: string | null;
  engagement: number | null;
  issue_id?: number;
}

export interface HistoryPoint {
  id: number;
  created_at: string;
  risk_score: number;
  confidence_score: number;
  security_urgency_score?: number;
  risk_level: RiskLevel;
  recommendation: Recommendation;
  previous_risk_score: number | null;
  previous_recommendation: Recommendation | null;
  previous_security_urgency_score?: number | null;
  reasons: string[];
}

export interface UpdateDetail {
  update: UpdateSummary & {
    release_notes: string | null;
    known_issues: { id?: string; title?: string; status?: string; description?: string; start?: string; resolved?: string }[];
    fixed_references: string[];
    supported_os: string[];
    supported_hardware: string[];
    external_id: string | null;
    extra: Record<string, unknown>;
    last_verified_at: string | null;
    user_note: string | null;
    user_marked_at: string | null;
  };
  assessment:
    | (AssessmentSummary & {
        risk_factors: Record<string, Factor>;
        confidence_factors: Record<string, Factor | Record<string, number>>;
        security_urgency_factors?: Record<string, Factor> | string[];
        weights: Record<string, unknown>;
        explanation: Explanation;
        coverage: Coverage;
        recommendation_detail?: RecommendationDetail;
      })
    | null;
  compatibility: CompatibleIssue[];
  history: HistoryPoint[];
  reports: Report[];
}

export interface IssueListItem extends CompatibleIssue {
  update_id: number;
  update_label: string;
}

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface IssueDetail extends IssueBase {
  reports: Report[];
  resolutions: { status: string; previous_status: string | null; fixed_in_version: string | null; method: string; source_name: string; source_url: string | null; note: string | null; observed_at: string }[];
  compatibility: { device_update_id: number; match_level: string; version_match: string; weight: number; explanation: string }[];
}

export interface HistoryResponse {
  series: { device_update_id: number; label: string; status: string; points: { t: string; risk: number; confidence: number; recommendation: Recommendation; level: RiskLevel }[] }[];
  changes: (HistoryPoint & { device_update_id: number; label: string })[];
}

export interface NotificationItem {
  id: number;
  kind: string;
  title: string;
  body: string;
  device_update_id: number | null;
  created_at: string;
  delivered_at: string | null;
}

export interface NotificationPrefs {
  critical_warning: boolean;
  new_regression: boolean;
  became_risky: boolean;
  issue_fixed: boolean;
  new_update: boolean;
}

export interface SourcesResponse {
  community: {
    key: string;
    name: string;
    kind: string;
    base_url: string | null;
    reliability: number;
    is_official: boolean;
    requires_credentials: boolean;
    last_status: string | null;
    last_message: string | null;
    last_run_at: string | null;
    last_success_at: string | null;
    reports: number;
  }[];
  discovery: SourceStatus[];
}
