import { useState, type ReactNode } from "react";
import { useApp } from "../App";
import { api } from "../lib/api";
import {
  COMPONENT_TYPE_LABEL,
  EVIDENCE_LABEL,
  EVIDENCE_PRESENTATION_LABEL,
  EVIDENCE_STATE_LABEL,
  LEVEL_LABEL,
  MATCH_LABEL,
  SOURCE_RESULT_LABEL,
  STATUS_LABEL,
  TECHNICAL_RISK_STATE_LABEL,
  VERSION_LABEL,
  date,
  dateTime,
  hostOf,
  humanize,
  relTime,
} from "../lib/format";
import { useResource } from "../lib/hooks";
import type { Factor, UpdateDetail as Detail } from "../lib/types";
import { Icon } from "../components/Icon";
import { RiskChart } from "../components/RiskChart";
import { Button, ErrorNote, ExtLink, Loading, RecBadge, ScoreBar, Section, StaleNote, Tag, cx, severityTone, statusTone } from "../components/ui";

const FACTOR_LABEL: Record<string, string> = {
  community_impact: "Community impact",
  issue_severity: "Issue severity",
  device_compatibility: "Device compatibility",
  freshness_resolution: "Freshness and resolution",
  independent_reports: "Independent reports",
  source_reliability: "Source reliability",
  hardware_match: "Hardware match",
  version_match: "Version match",
  reproducibility: "Reproducibility",
  official_confirmation: "Official confirmation",
  evidence_freshness: "Evidence freshness",
  vulnerability_severity: "Vulnerability severity",
  exploit_status: "Exploit status",
  applicability: "Applicability",
  exposure: "Exposure",
  update_relevance: "Update relevance",
};

export default function UpdateDetail({ id }: { id: number }) {
  const { dataVersion, navigate, status } = useApp();
  const [refreshKey, setRefreshKey] = useState(0);
  const res = useResource(() => api.device<Detail>(`updates/${id}`, undefined, refreshKey > 0 || dataVersion > 0), [id, dataVersion, refreshKey]);

  return (
    <>
      <button onClick={() => navigate("updates")} className="text-ink-2 hover:text-ink mb-4 inline-flex items-center gap-1 text-sm">
        <Icon name="chevronLeft" size={14} /> Updates
      </button>
      {res.loading && !res.data ? (
        <Loading label="Loading assessment" />
      ) : res.error ? (
        <ErrorNote error={res.error} onRetry={res.reload} />
      ) : (
        <>
          <StaleNote fetchedAt={res.data!.fetched_at} reason={res.data!.stale_reason} />
          <DetailView d={res.data!.value} onChanged={() => setRefreshKey((k) => k + 1)} canRefresh={!!status?.cloud_sync} />
        </>
      )}
    </>
  );
}

function DetailView({ d, onChanged, canRefresh }: { d: Detail; onChanged: () => void; canRefresh: boolean }) {
  const u = d.update;
  const a = d.assessment;
  const e = a?.explanation;
  return (
    <div className="flex flex-col gap-5">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <p className="text-ink-3 text-sm">{COMPONENT_TYPE_LABEL[u.component_type] ?? u.component_type}{u.vendor && ` · ${u.vendor}`}</p>
          <h1 className="mt-0.5 text-[22px] font-semibold tracking-tight">{u.component_label}</h1>
          <p className="text-ink-2 mt-1 font-mono text-sm">
            {u.current_version ?? "installed version unknown"} → <span className="text-ink">{u.target_version}</span>
          </p>
          <p className="text-ink-3 mt-1 text-xs">
            Released {date(u.release_date)} · status {u.status}
            {u.last_verified_at && ` · release verified ${relTime(u.last_verified_at)}`}
          </p>
        </div>
        <RecBadge rec={a?.recommendation} large />
      </header>

      {!a ? (
        <Section>
          <p className="text-ink-2 text-sm">This update has not been assessed yet. It will be after the next sync.</p>
        </Section>
      ) : (
        <>
          <Section title="Update overview">
            <dl className="grid gap-x-8 gap-y-3 text-sm md:grid-cols-2">
              <QA q="Product">{u.product}</QA>
              <QA q="Vendor">{u.vendor ?? "—"}</QA>
              <QA q="Update type">{COMPONENT_TYPE_LABEL[u.component_type] ?? u.component_type}</QA>
              <QA q="Versions">
                <span className="font-mono">
                  {u.current_version ?? "unknown"} → {u.target_version}
                </span>
              </QA>
              <QA q="Released">{date(u.release_date)}</QA>
              <QA q="Assessed">
                {dateTime(a.created_at)}
                {e?.scoring_version && ` · model ${e.scoring_version}${e.model_kind ? ` (${e.model_kind})` : ""}`}
              </QA>
              <QA q="Evidence state">
                {EVIDENCE_STATE_LABEL[e?.evidence_state ?? a.evidence_state ?? ""] ??
                  e?.evidence_state ??
                  a.evidence_state ??
                  EVIDENCE_PRESENTATION_LABEL[e?.evidence_presentation ?? ""] ??
                  "Evidence state not recorded"}
              </QA>
              <QA q="Evidence presentation">
                {EVIDENCE_PRESENTATION_LABEL[e?.evidence_presentation ?? ""] ?? e?.evidence_presentation ?? "Not classified"}
              </QA>
              <QA q="Technical risk state">
                {TECHNICAL_RISK_STATE_LABEL[e?.technical_risk_state ?? ""] ?? e?.technical_risk_state ?? "UNKNOWN"}
              </QA>
              <QA q="Recommendation">
                <RecBadge rec={a.recommendation} />
              </QA>
            </dl>
          </Section>

          <Section title="Decision summary" description="Three independent indicators — not a single combined score.">
            <p className="text-[15px] leading-relaxed text-pretty mb-5">{e?.summary ?? a.summary}</p>
            <div className="grid gap-5 sm:grid-cols-3">
              <ScoreBar
                label="Technical risk"
                value={a.risk_score}
                kind="risk"
                level={a.risk_level}
                hint={
                  a.risk_level === "unknown" || e?.technical_risk_state === "UNKNOWN"
                    ? "Observed failure score only; incomplete coverage means risk is UNKNOWN, not proven low."
                    : `${TECHNICAL_RISK_STATE_LABEL[e?.technical_risk_state ?? ""] ?? e?.technical_risk_state ?? ""} · Band: ${LEVEL_LABEL[a.risk_level] ?? a.risk_level}`
                }
              />
              <ScoreBar
                label="Confidence"
                value={a.confidence_score}
                kind="confidence"
                level={e?.confidence_level ?? a.confidence_level}
                hint="How solid and complete the evidence is, independent of risk."
              />
              <ScoreBar
                label="Security urgency"
                value={a.security_urgency_score ?? e?.security_urgency_score ?? 0}
                kind="urgency"
                level={e?.security_urgency_known === false ? "unknown" : e?.security_urgency_level ?? a.security_urgency_level}
                hint={
                  e?.security_urgency_known === false
                    ? "Applicability unknown — urgency not scored."
                    : "Cost of delaying — vulnerability/exploit pressure, independent of install risk."
                }
              />
            </div>
            {e && e.caveats.length > 0 && (
              <ul className="text-ink-2 mt-5 flex flex-col gap-1 text-sm">
                {e.caveats.map((c) => (
                  <li key={c} className="flex gap-2">
                    <Icon name="info" size={14} className="text-ink-3 mt-0.5 shrink-0" />
                    {c}
                  </li>
                ))}
              </ul>
            )}
          </Section>

          <Actions d={d} onChanged={onChanged} canRefresh={canRefresh} />

          {e && <RecommendationExplain e={e} detail={a.recommendation_detail ?? e.recommendation_detail} />}

          <div className="grid gap-5 lg:grid-cols-2">
            <FactorTable title="Technical risk factors" factors={a.risk_factors} total={a.risk_score} />
            <FactorTable
              title="Confidence factors"
              factors={Object.fromEntries(Object.entries(a.confidence_factors).filter(([k]) => !k.startsWith("_"))) as Record<string, Factor>}
              total={a.confidence_score}
              note={confidenceNote(a.confidence_factors._adjustments as Record<string, number | string> | undefined)}
            />
          </div>
          {urgencyFactors(a) && (
            <FactorTable
              title="Security urgency factors"
              factors={urgencyFactors(a)!}
              total={e?.security_urgency_known === false ? 0 : a.security_urgency_score ?? e?.security_urgency_score ?? 0}
              note={e?.security_urgency_known === false ? "Urgency score withheld (UNKNOWN applicability)." : undefined}
            />
          )}

          <Problems d={d} evidence={e?.reported_problems} />
          <CoveragePanel d={d} />
        </>
      )}

      <Reports d={d} />
      <ReleaseInfo d={d} />
      {d.history.length > 0 && <UpdateHistory d={d} />}
    </div>
  );
}

function confidenceNote(adj: Record<string, number | string> | undefined): string | undefined {
  if (!adj) return undefined;
  const cov = Number(adj.source_coverage ?? 0);
  const mult = Number(adj.coverage_multiplier ?? 1);
  const cap = Number(adj.cap ?? 100);
  const parts = [`${Math.round(cov * 100)}% of applicable sources searched`];
  if (mult < 1) parts.push(`sum scaled by ${mult.toFixed(2)} for coverage`);
  if (cap < 100) parts.push(`capped at ${cap.toFixed(0)} because absence of reports is weak evidence`);
  if (adj.evidence_state) parts.push(`evidence state: ${EVIDENCE_STATE_LABEL[String(adj.evidence_state)] ?? adj.evidence_state}`);
  return parts.join("; ") + ".";
}

function urgencyFactors(a: NonNullable<Detail["assessment"]>): Record<string, Factor> | null {
  const raw = a.security_urgency_factors;
  if (!raw || Array.isArray(raw)) return null;
  const entries = Object.entries(raw).filter(([k, v]) => !k.startsWith("_") && v && typeof v === "object" && "score" in v);
  if (!entries.length) return null;
  return Object.fromEntries(entries) as Record<string, Factor>;
}

function RecommendationExplain({ e, detail }: { e: NonNullable<Detail["assessment"]>["explanation"]; detail?: NonNullable<Detail["assessment"]>["recommendation_detail"] }) {
  const d = detail ?? e.recommendation_detail;
  return (
    <Section title="Recommendation explanation">
      <dl className="grid gap-x-8 gap-y-5 md:grid-cols-2">
        <QA q="Why was this recommendation selected?">{d?.primary_reason ?? e.primary_reason ?? e.summary}</QA>
        <QA q="What is the strongest supporting evidence?">
          {(d?.supporting_evidence ?? e.supporting_evidence)?.length
            ? (d?.supporting_evidence ?? e.supporting_evidence)!.map((s, i) => <p key={i}>{s.why ?? s.title ?? JSON.stringify(s)}</p>)
            : e.reported_problems.length
              ? e.reported_problems[0].title
              : "No applicable failure evidence; decision rests on coverage and observation window."}
        </QA>
        <QA q="What contradicts that evidence?">
          {(d?.contradicting_evidence ?? e.contradicting_evidence)?.length
            ? (d?.contradicting_evidence ?? e.contradicting_evidence)!.map((s, i) => <p key={i}>{s.why ?? s.title}</p>)
            : "None recorded."}
        </QA>
        <QA q="What is unknown?">
          {(d?.missing_information ?? e.missing_information)?.length
            ? (d?.missing_information ?? e.missing_information)!.join("; ")
            : e.caveats.some((c) => /unavailable|insufficient|incomplete|unknown/i.test(c))
              ? e.caveats.filter((c) => /unavailable|insufficient|incomplete|unknown|silence|metadata/i.test(c)).join("; ")
              : "No material evidence gaps recorded for this assessment."}
        </QA>
        <QA q="Decision policy">{d?.policy_id ?? e.policy_id ?? "Policy identifier not recorded"}</QA>
        <QA q="What could change the recommendation?">{d?.reassessment_trigger ?? e.reassessment_trigger ?? "New independent reports, vendor fixes, or recovered sources."}</QA>
        <QA q="When should the assessment be repeated?">
          {(d?.required_conditions ?? e.required_conditions)?.length
            ? (d?.required_conditions ?? e.required_conditions)!.join(" ")
            : "After the observation window grows or source coverage improves."}
        </QA>
        <QA q="Does it match this device?">{e.device_match}</QA>
        <QA q="Is a fix available?">
          {e.fix_available}
          {e.resolved_by_this_update.length > 0 && (
            <ul className="mt-2 flex flex-col gap-1">
              {e.resolved_by_this_update.map((r) => (
                <li key={r.issue_id} className="flex items-start gap-2">
                  <Icon name="check" size={14} className="text-install mt-0.5" />
                  <span>{r.title}</span>
                </li>
              ))}
            </ul>
          )}
        </QA>
        <QA q="How recent is this information?">
          Evidence collected {relTime(e.verified_at)} ({dateTime(e.verified_at)}). {e.coverage}.
          {e.release_age_days !== null && ` Released ${Math.round(e.release_age_days)} day${Math.round(e.release_age_days) === 1 ? "" : "s"} ago.`}
        </QA>
        <QA q="Independent reporters">
          {e.independent_reporters_total} (duplicates removed)
          {e.positive_reports > 0 && ` · ${e.positive_reports} positive report${e.positive_reports === 1 ? "" : "s"}`}
        </QA>
      </dl>
    </Section>
  );
}

function QA({ q, children }: { q: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-sm font-medium">{q}</dt>
      <dd className="text-ink-2 mt-1 text-sm text-pretty">{children}</dd>
    </div>
  );
}

function FactorTable({ title, factors, total, note }: { title: string; factors: Record<string, Factor>; total: number; note?: string }) {
  return (
    <Section title={title} description={`Total ${total.toFixed(1)} / 100`}>
      <ul className="flex flex-col gap-3.5">
        {Object.entries(factors).map(([k, f]) => (
          <li key={k}>
            <div className="flex items-baseline justify-between gap-3 text-sm">
              <span className="font-medium">
                {FACTOR_LABEL[k] ?? humanize(k)}
                {f.status && <span className="text-ink-3 font-normal"> · {f.status}</span>}
              </span>
              <span className="tabular text-ink-2 text-xs">
                {f.applicable === false || f.status === "NOT_APPLICABLE"
                  ? f.status === "NOT_APPLICABLE"
                    ? "n/a"
                    : "unknown"
                  : `${f.score.toFixed(0)} × ${f.weight.toFixed(2)} = `}
                {f.applicable !== false && f.status !== "NOT_APPLICABLE" && (
                  <span className="text-ink font-semibold">{f.contribution.toFixed(1)}</span>
                )}
              </span>
            </div>
            <div className="bg-surface-2 mt-1 h-1 overflow-hidden rounded-full">
              <div className="bg-ink-3 h-full rounded-full" style={{ width: `${Math.max(1, f.applicable === false ? 0 : f.score)}%` }} />
            </div>
            <p className="text-ink-3 mt-1 text-xs">{f.detail}</p>
          </li>
        ))}
      </ul>
      {note && <p className="text-ink-3 border-line mt-4 border-t pt-3 text-xs">{note}</p>}
    </Section>
  );
}

function Problems({ d, evidence }: { d: Detail; evidence?: NonNullable<Detail["assessment"]>["explanation"]["reported_problems"] }) {
  const { navigate } = useApp();
  const relevant = d.compatibility.filter((c) => c.weight >= 0.1);
  const other = d.compatibility.length - relevant.length;
  const whyById = new Map((evidence ?? []).map((p) => [p.issue_id, p]));
  return (
    <Section title="Evidence breakdown" description={other > 0 ? `${other} other report cluster${other === 1 ? "" : "s"} found that do not apply to this device are not shown.` : undefined}>
      {relevant.length === 0 ? (
        <p className="text-ink-2 text-sm">
          {EVIDENCE_PRESENTATION_LABEL[d.assessment?.explanation?.evidence_presentation ?? ""] ??
            (d.assessment?.explanation?.evidence_state
              ? EVIDENCE_STATE_LABEL[d.assessment.explanation.evidence_state] ?? d.assessment.explanation.evidence_state
              : "No matching evidence for this device's hardware, OS and version.")}
        </p>
      ) : (
        <ul className="flex flex-col gap-3">
          {relevant.map((c) => {
            const ev = whyById.get(c.id);
            return (
              <li key={c.id} className="border-line rounded-md border p-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <button onClick={() => navigate(`community/${c.id}`)} className="min-w-0 text-left font-medium hover:underline">
                    {c.title}
                  </button>
                  <div className="flex flex-wrap gap-1.5">
                    <Tag tone={severityTone(c.severity)}>{c.severity}</Tag>
                    <Tag tone={statusTone(c.resolution_status)}>{STATUS_LABEL[c.resolution_status] ?? c.resolution_status}</Tag>
                    {ev?.lifecycle && <Tag>{humanize(ev.lifecycle)}</Tag>}
                    {c.official_ack && <Tag tone="accent">Officially acknowledged</Tag>}
                  </div>
                </div>
                <p className="text-ink-2 mt-1.5 text-sm">
                  <span className="text-ink">{MATCH_LABEL[c.match_level] ?? c.match_level}</span>
                  {ev?.match_hierarchy && <span className="text-ink-3"> ({ev.match_hierarchy})</span>}, {VERSION_LABEL[c.version_match] ?? c.version_match}. {c.compatibility}
                </p>
                {ev?.affects_recommendation && <p className="text-ink-2 mt-1.5 text-sm">Why it matters: {ev.affects_recommendation}</p>}
                <p className="text-ink-3 mt-1.5 text-xs">
                  {c.independent_reporters} independent reporter{c.independent_reporters === 1 ? "" : "s"} · {c.report_count} report{c.report_count === 1 ? "" : "s"} · {EVIDENCE_LABEL[c.evidence_level] ?? c.evidence_level} · {c.category_label}
                  {c.fixed_in_version && ` · fixed in ${c.fixed_in_version}`}
                  {c.last_seen && ` · last reported ${relTime(c.last_seen)}`}
                </p>
              </li>
            );
          })}
        </ul>
      )}
    </Section>
  );
}

function CoveragePanel({ d }: { d: Detail }) {
  const cov = d.assessment?.coverage;
  const detail = d.assessment?.explanation?.coverage_detail;
  if (!cov) return null;
  const rows = Object.entries(cov.sources);
  const exact = d.compatibility.filter((c) => c.match_level === "exact_device" || c.match_level === "exact_component").length;
  const related = d.compatibility.filter((c) => c.match_level === "hardware_family" || c.match_level === "similar_hardware").length;
  const generic = d.compatibility.filter((c) => ["os_specific", "kernel_specific", "unknown"].includes(c.match_level)).length;
  return (
    <Section title="Evidence coverage" description={`${cov.succeeded} of ${cov.applicable} applicable sources searched successfully`}>
      <div className="mb-4 grid gap-2 text-sm sm:grid-cols-2 lg:grid-cols-4">
        <CovStat label="With results" value={cov.with_results ?? detail?.with_results} />
        <CovStat label="No results" value={cov.no_results ?? detail?.no_results} />
        <CovStat label="Unavailable" value={cov.unavailable ?? detail?.unavailable} />
        <CovStat label="Stale" value={cov.stale ?? detail?.stale} />
        <CovStat label="Community succeeded" value={cov.community_succeeded ?? detail?.community_succeeded} />
        <CovStat label="Exact-device reports" value={exact} />
        <CovStat label="Related-device reports" value={related} />
        <CovStat label="Generic reports" value={generic} />
      </div>
      <ul className="grid gap-x-8 gap-y-2 text-sm md:grid-cols-2">
        {rows.map(([k, s]) => {
          const searchStatus = s.search_status ?? s.result_status ?? s.status;
          const count = s.result_count ?? s.items ?? 0;
          const ok = s.status === "ok" || searchStatus === "SUCCESS_NO_RESULTS" || searchStatus === "SUCCESS_WITH_RESULTS" || searchStatus === "PARTIAL_RESULTS";
          return (
            <li key={k} className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <p>{s.source_name ?? s.name}</p>
                <p className="text-ink-3 text-xs">
                  {s.source_type ?? s.kind ?? "source"}
                  {s.applicable_status ? ` · ${s.applicable_status}` : ""}
                </p>
                {(s.error_reason || (s.message && !ok)) && (
                  <p className="text-ink-3 text-xs">{s.error_reason ?? s.message}</p>
                )}
                {searchStatus && (
                  <p className="text-ink-3 text-xs font-mono">{SOURCE_RESULT_LABEL[searchStatus] ?? searchStatus}</p>
                )}
                {s.last_successful_search && (
                  <p className="text-ink-3 text-xs">Last success {relTime(s.last_successful_search)}</p>
                )}
              </div>
              <Tag tone={ok ? "install" : s.status === "unavailable" || searchStatus === "AUTHENTICATION_REQUIRED" ? "unknown" : "avoid"}>
                {searchStatus === "SUCCESS_NO_RESULTS"
                  ? "0 items (searched)"
                  : ok
                    ? `${count} item${count === 1 ? "" : "s"}${s.cached ? " · cached" : ""}${s.stale ? " · stale" : ""}`
                    : SOURCE_RESULT_LABEL[searchStatus ?? ""] ?? humanize(searchStatus ?? s.status)}
              </Tag>
            </li>
          );
        })}
      </ul>
    </Section>
  );
}

function CovStat({ label, value }: { label: string; value: number | undefined }) {
  return (
    <div className="border-line rounded-md border px-3 py-2">
      <p className="text-ink-3 text-xs">{label}</p>
      <p className="tabular text-base font-semibold">{value === undefined || value === null ? "not reported" : value}</p>
    </div>
  );
}

function Reports({ d }: { d: Detail }) {
  const [all, setAll] = useState(false);
  if (!d.reports.length) return null;
  const list = all ? d.reports : d.reports.slice(0, 8);
  return (
    <Section title="Source reports" description="Original posts behind the problems above. Open them to judge for yourself.">
      <ul className="divide-line -my-3 divide-y">
        {list.map((r) => (
          <li key={r.id} className="py-3">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <ExtLink href={r.url} className="min-w-0 font-medium">
                {r.title}
              </ExtLink>
              <span className="text-ink-3 text-xs">
                {r.source_name} · {date(r.published_at)}
              </span>
            </div>
            {r.excerpt && <p className="text-ink-2 mt-1 line-clamp-2 text-sm">{r.excerpt}</p>}
            <div className="mt-1.5 flex flex-wrap gap-1.5">
              {r.tracker_status && <Tag>{r.tracker_status}</Tag>}
              {r.evidence_type && r.evidence_type !== "anecdotal" && <Tag>{humanize(r.evidence_type)}</Tag>}
              {r.sentiment === "positive" && <Tag tone="install">Works for them</Tag>}
              <Tag title={`Source reliability ${r.source_reliability}`}>{hostOf(r.url)}</Tag>
            </div>
          </li>
        ))}
      </ul>
      {d.reports.length > 8 && (
        <div className="mt-4">
          <Button size="sm" variant="ghost" onClick={() => setAll((x) => !x)}>
            {all ? "Show fewer" : `Show all ${d.reports.length}`}
          </Button>
        </div>
      )}
    </Section>
  );
}

function ReleaseInfo({ d }: { d: Detail }) {
  const u = d.update;
  const hasNotes = u.release_notes || u.known_issues.length || u.fixed_references.length;
  if (!hasNotes) return null;
  return (
    <Section title="Official release information">
      {u.known_issues.length > 0 && (
        <div className="mb-4">
          <p className="mb-2 text-sm font-medium">Known issues published by the vendor</p>
          <ul className="flex flex-col gap-2">
            {u.known_issues.map((k, i) => (
              <li key={k.id ?? i} className="border-line rounded-md border p-3 text-sm">
                <div className="flex justify-between gap-3">
                  <span className="font-medium">{k.title}</span>
                  {k.status && <Tag tone={/resolved/i.test(k.status) ? "install" : "postpone"}>{k.status}</Tag>}
                </div>
                {k.description && <p className="text-ink-2 mt-1 line-clamp-4">{k.description}</p>}
              </li>
            ))}
          </ul>
        </div>
      )}
      {u.fixed_references.length > 0 && (
        <p className="text-ink-2 mb-4 text-sm">
          Fixes listed in this release: <span className="font-mono text-xs">{u.fixed_references.slice(0, 20).join(", ")}</span>
          {u.fixed_references.length > 20 && ` and ${u.fixed_references.length - 20} more`}
        </p>
      )}
      {u.release_notes && <p className="text-ink-2 max-h-64 overflow-y-auto text-sm whitespace-pre-line">{u.release_notes}</p>}
      <p className="text-ink-3 mt-3 text-xs">Absence of an issue from release notes does not prove it has been fixed.</p>
    </Section>
  );
}

function UpdateHistory({ d }: { d: Detail }) {
  const points = d.history.map((h) => ({ t: h.created_at, risk: h.risk_score, confidence: h.confidence_score }));
  return (
    <Section title="Assessment history">
      {points.length > 1 && <RiskChart series={[{ label: d.update.component_label, points }]} height={180} />}
      <ul className="mt-2 flex flex-col gap-3">
        {[...d.history].reverse().map((h) => (
          <li key={h.id} className="text-sm">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-ink-3 text-xs">{dateTime(h.created_at)}</span>
              <RecBadge rec={h.recommendation} />
              <span className="tabular text-ink-2 text-xs">
                risk {h.risk_score.toFixed(0)}
                {h.previous_risk_score !== null && ` (was ${h.previous_risk_score.toFixed(0)})`} · confidence {h.confidence_score.toFixed(0)}
                {h.security_urgency_score != null && ` · urgency ${h.security_urgency_score.toFixed(0)}`}
              </span>
            </div>
            {h.reasons.length > 0 && (
              <ul className="text-ink-2 mt-1 list-disc pl-5 text-xs">
                {h.reasons.map((r) => (
                  <li key={r}>{r}</li>
                ))}
              </ul>
            )}
          </li>
        ))}
      </ul>
    </Section>
  );
}

function Actions({ d, onChanged, canRefresh }: { d: Detail; onChanged: () => void; canRefresh: boolean }) {
  const u = d.update;
  const [note, setNote] = useState(u.user_note ?? "");
  const [busy, setBusy] = useState<string>();
  const [msg, setMsg] = useState<string>();
  const isWindows = u.component_type.startsWith("windows");

  const mark = async (m: string | null) => {
    setBusy(m ?? "clear");
    setMsg(undefined);
    try {
      const r = await api.mark(u.id, m, m === "issue_encountered" || m === "issue_resolved" ? note : null);
      setMsg(r.queued ? "Saved locally; it will be sent with the next sync." : "Saved.");
      if (!r.queued) onChanged();
    } catch (e) {
      setMsg((e as Error).message);
    } finally {
      setBusy(undefined);
    }
  };

  return (
    <Section title="Your next step" description="UpdateGuard never installs anything. Use the official source, then tell it what happened.">
      <div className="flex flex-wrap items-center gap-2">
        {u.official_url && (
          <Button icon="external" onClick={() => void api.open(u.official_url!)}>
            Official release page
          </Button>
        )}
        {u.install_url && u.install_url !== u.official_url && (
          <Button icon="external" onClick={() => void api.open(u.install_url!)}>
            How to install
          </Button>
        )}
        {isWindows && (
          <Button icon="external" onClick={() => void api.open("ms-settings:windowsupdate")}>
            Open Windows Update
          </Button>
        )}
      </div>
      <div className="border-line mt-5 border-t pt-4">
        <p className="mb-2 text-sm font-medium">
          Your experience{u.user_mark && <span className="text-ink-3 font-normal"> · currently marked “{u.user_mark.replace("_", " ")}” {relTime(u.user_marked_at)}</span>}
        </p>
        <textarea
          value={note}
          onChange={(e) => setNote(e.target.value)}
          maxLength={2000}
          rows={2}
          placeholder="Optional note, e.g. what went wrong. Stays with your device record; it is not published."
          className="border-line bg-surface placeholder:text-ink-3 w-full rounded-md border px-3 py-2 text-sm outline-none focus:border-accent"
        />
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <Button size="sm" icon="check" busy={busy === "installed"} onClick={() => mark("installed")}>
            I installed it
          </Button>
          <Button size="sm" icon="alert" busy={busy === "issue_encountered"} onClick={() => mark("issue_encountered")}>
            I had a problem
          </Button>
          <Button size="sm" icon="check" busy={busy === "issue_resolved"} onClick={() => mark("issue_resolved")}>
            Problem resolved
          </Button>
          {u.user_mark && (
            <Button size="sm" variant="ghost" busy={busy === "clear"} onClick={() => mark(null)}>
              Clear mark
            </Button>
          )}
          {msg && <span className={cx("text-xs", /saved/i.test(msg) ? "text-ink-2" : "text-avoid")}>{msg}</span>}
        </div>
        {!canRefresh && <p className="text-ink-3 mt-2 text-xs">Cloud analysis is off, so marks are kept locally until you turn it on.</p>}
      </div>
    </Section>
  );
}
