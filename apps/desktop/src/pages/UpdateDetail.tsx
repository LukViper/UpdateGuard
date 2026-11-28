import { useState, type ReactNode } from "react";
import { useApp } from "../App";
import { api } from "../lib/api";
import { COMPONENT_TYPE_LABEL, EVIDENCE_LABEL, MATCH_LABEL, STATUS_LABEL, VERSION_LABEL, date, dateTime, hostOf, humanize, relTime } from "../lib/format";
import { useResource } from "../lib/hooks";
import type { Factor, UpdateDetail as Detail } from "../lib/types";
import { Icon } from "../components/Icon";
import { RiskChart } from "../components/RiskChart";
import { Button, ErrorNote, ExtLink, Loading, RecBadge, ScoreBar, Section, StaleNote, Tag, cx, severityTone, statusTone } from "../components/ui";

const LEVEL_LABEL: Record<string, string> = { low: "Low risk", moderate: "Moderate risk", high: "High risk", critical: "Critical risk" };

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
          <Section>
            <div className="grid gap-6 md:grid-cols-[1fr_280px]">
              <div>
                <p className="text-[15px] leading-relaxed text-pretty">{e?.summary ?? a.summary}</p>
                {e && e.caveats.length > 0 && (
                  <ul className="text-ink-2 mt-3 flex flex-col gap-1 text-sm">
                    {e.caveats.map((c) => (
                      <li key={c} className="flex gap-2">
                        <Icon name="info" size={14} className="text-ink-3 mt-0.5" />
                        {c}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
              <div className="flex flex-col gap-4">
                <ScoreBar label={`Risk · ${LEVEL_LABEL[a.risk_level] ?? a.risk_level}`} value={a.risk_score} kind="risk" />
                <ScoreBar label="Confidence in this assessment" value={a.confidence_score} kind="confidence" hint="How solid the evidence is, independent of how risky the update looks." />
                <p className="text-ink-3 text-xs">
                  Assessed {dateTime(a.created_at)} · model {e?.scoring_version}
                </p>
              </div>
            </div>
          </Section>

          <Actions d={d} onChanged={onChanged} canRefresh={canRefresh} />

          {e && (
            <Section title="Why this recommendation">
              <dl className="grid gap-x-8 gap-y-5 md:grid-cols-2">
                <QA q="Which problems were reported?">
                  {e.reported_problems.length ? `${e.reported_problems.length} applicable issue${e.reported_problems.length === 1 ? "" : "s"}, listed below.` : "No applicable problems were found in the searched sources."}
                </QA>
                <QA q="How many independent users reported them?">
                  {e.independent_reporters_total} independent reporter{e.independent_reporters_total === 1 ? "" : "s"} (duplicates and cross-posts removed; upvotes are not counted as reports).
                  {e.positive_reports > 0 && ` ${e.positive_reports} positive report${e.positive_reports === 1 ? "" : "s"} considered.`}
                </QA>
                <QA q="Which hardware is affected?">{e.affected_hardware.length ? e.affected_hardware.join(", ") : "No specific hardware named in applicable reports."}</QA>
                <QA q="Does it match this device?">{e.device_match}</QA>
                <QA q="Has the vendor or distribution acknowledged it?">{e.official_acknowledgement}</QA>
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
                <QA q="Why this score?">
                  Risk is a weighted sum of four factors; confidence is scored separately, so a low risk score never means “safe” on its own. Breakdown below.
                </QA>
              </dl>
            </Section>
          )}

          <div className="grid gap-5 lg:grid-cols-2">
            <FactorTable title="Risk factors" factors={a.risk_factors} total={a.risk_score} />
            <FactorTable
              title="Confidence factors"
              factors={Object.fromEntries(Object.entries(a.confidence_factors).filter(([k]) => !k.startsWith("_"))) as Record<string, Factor>}
              total={a.confidence_score}
              note={confidenceNote(a.confidence_factors._adjustments as Record<string, number> | undefined)}
            />
          </div>

          <Problems d={d} />
          <Coverage d={d} />
        </>
      )}

      <Reports d={d} />
      <ReleaseInfo d={d} />
      {d.history.length > 0 && <UpdateHistory d={d} />}
    </div>
  );
}

function confidenceNote(adj: Record<string, number> | undefined): string | undefined {
  if (!adj) return undefined;
  const parts = [`${Math.round(adj.source_coverage * 100)}% of applicable sources searched`];
  if (adj.coverage_multiplier < 1) parts.push(`sum scaled by ${adj.coverage_multiplier.toFixed(2)} for coverage`);
  if (adj.cap < 100) parts.push(`capped at ${adj.cap.toFixed(0)} because absence of reports is weak evidence`);
  return parts.join("; ") + ".";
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
              <span className="font-medium">{FACTOR_LABEL[k] ?? humanize(k)}</span>
              <span className="tabular text-ink-2 text-xs">
                {f.score.toFixed(0)} × {f.weight.toFixed(2)} = <span className="text-ink font-semibold">{f.contribution.toFixed(1)}</span>
              </span>
            </div>
            <div className="bg-surface-2 mt-1 h-1 overflow-hidden rounded-full">
              <div className="bg-ink-3 h-full rounded-full" style={{ width: `${Math.max(1, f.score)}%` }} />
            </div>
            <p className="text-ink-3 mt-1 text-xs">{f.detail}</p>
          </li>
        ))}
      </ul>
      {note && <p className="text-ink-3 border-line mt-4 border-t pt-3 text-xs">{note}</p>}
    </Section>
  );
}

function Problems({ d }: { d: Detail }) {
  const { navigate } = useApp();
  const relevant = d.compatibility.filter((c) => c.weight >= 0.1);
  const other = d.compatibility.length - relevant.length;
  return (
    <Section title="Reported problems" description={other > 0 ? `${other} other report cluster${other === 1 ? "" : "s"} found that do not apply to this device are not shown.` : undefined}>
      {relevant.length === 0 ? (
        <p className="text-ink-2 text-sm">No reported problem matches this device's hardware, OS and version.</p>
      ) : (
        <ul className="flex flex-col gap-3">
          {relevant.map((c) => (
            <li key={c.id} className="border-line rounded-md border p-4">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <button onClick={() => navigate(`community/${c.id}`)} className="min-w-0 text-left font-medium hover:underline">
                  {c.title}
                </button>
                <div className="flex flex-wrap gap-1.5">
                  <Tag tone={severityTone(c.severity)}>{c.severity}</Tag>
                  <Tag tone={statusTone(c.resolution_status)}>{STATUS_LABEL[c.resolution_status] ?? c.resolution_status}</Tag>
                  {c.official_ack && <Tag tone="accent">Officially acknowledged</Tag>}
                </div>
              </div>
              <p className="text-ink-2 mt-1.5 text-sm">
                <span className="text-ink">{MATCH_LABEL[c.match_level] ?? c.match_level}</span>, {VERSION_LABEL[c.version_match] ?? c.version_match}. {c.compatibility}
              </p>
              <p className="text-ink-3 mt-1.5 text-xs">
                {c.independent_reporters} independent reporter{c.independent_reporters === 1 ? "" : "s"} · {c.report_count} report{c.report_count === 1 ? "" : "s"} · {EVIDENCE_LABEL[c.evidence_level] ?? c.evidence_level} · {c.category_label}
                {c.fixed_in_version && ` · fixed in ${c.fixed_in_version}`}
                {c.last_seen && ` · last reported ${relTime(c.last_seen)}`}
              </p>
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}

function Coverage({ d }: { d: Detail }) {
  const cov = d.assessment?.coverage;
  if (!cov) return null;
  const rows = Object.entries(cov.sources);
  return (
    <Section title="Sources searched" description={`${cov.succeeded} of ${cov.applicable} applicable sources answered`}>
      <ul className="grid gap-x-8 gap-y-2 text-sm md:grid-cols-2">
        {rows.map(([k, s]) => (
          <li key={k} className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <p>{s.name}</p>
              {s.message && s.status !== "ok" && <p className="text-ink-3 text-xs">{s.message}</p>}
            </div>
            <Tag tone={s.status === "ok" ? "install" : s.status === "unavailable" ? "unknown" : "avoid"}>
              {s.status === "ok" ? `${s.items} item${s.items === 1 ? "" : "s"}${s.cached ? " · cached" : ""}` : humanize(s.status)}
            </Tag>
          </li>
        ))}
      </ul>
    </Section>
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
