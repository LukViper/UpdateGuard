import { useEffect, useState } from "react";
import { useApp } from "../App";
import { api } from "../lib/api";
import { EVIDENCE_LABEL, MATCH_LABEL, STATUS_LABEL, VERSION_LABEL, date, dateTime, hostOf, humanize, relTime } from "../lib/format";
import { useResource } from "../lib/hooks";
import type { IssueDetail, IssueListItem, Page } from "../lib/types";
import { Icon } from "../components/Icon";
import { Button, EmptyState, ErrorNote, ExtLink, KV, Loading, PageHeader, Section, StaleNote, Tag, severityTone, statusTone } from "../components/ui";

export default function Community({ issueId }: { issueId?: number }) {
  return issueId ? <IssueView id={issueId} /> : <IssueList />;
}

function IssueList() {
  const { dataVersion, navigate } = useApp();
  const [q, setQ] = useState("");
  const [debounced, setDebounced] = useState("");
  const [severity, setSeverity] = useState("");
  const [match, setMatch] = useState("");
  const [resolution, setResolution] = useState("");
  const [page, setPage] = useState(1);

  useEffect(() => {
    const t = window.setTimeout(() => setDebounced(q.trim()), 350);
    return () => window.clearTimeout(t);
  }, [q]);
  useEffect(() => setPage(1), [debounced, severity, match, resolution]);

  const filtered = Boolean(debounced || severity || match || resolution || page > 1);
  const res = useResource(
    () => api.device<Page<IssueListItem>>("issues", filtered ? { q: debounced, severity, match, resolution, page } : undefined, filtered),
    [dataVersion, debounced, severity, match, resolution, page],
  );
  const data = res.data?.value;
  const pages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1;

  return (
    <>
      <PageHeader title="Community Intelligence" subtitle="Problem reports from bug trackers, forums and vendor channels, grouped into issues and scored against this computer" />
      {res.data && <StaleNote fetchedAt={res.data.fetched_at} reason={res.data.stale_reason} />}
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <label className="border-line bg-surface flex h-8 min-w-[220px] flex-1 items-center gap-2 rounded-md border px-2.5 md:max-w-xs">
          <Icon name="search" size={14} className="text-ink-3" />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search issue titles" className="placeholder:text-ink-3 w-full bg-transparent text-sm outline-none" />
        </label>
        <Select value={severity} onChange={setSeverity} label="Severity" options={["low", "medium", "high", "critical"]} />
        <Select value={match} onChange={setMatch} label="Device match" options={Object.keys(MATCH_LABEL).filter((k) => k !== "not_applicable")} labels={MATCH_LABEL} />
        <Select value={resolution} onChange={setResolution} label="Status" options={Object.keys(STATUS_LABEL)} labels={STATUS_LABEL} />
      </div>
      {res.loading && !res.data ? (
        <Loading label="Loading issues" />
      ) : res.error ? (
        <ErrorNote error={res.error} onRetry={res.reload} />
      ) : !data || data.items.length === 0 ? (
        <Section>
          <EmptyState icon="community" title={filtered ? "No issues match these filters" : "No applicable issues found"}>
            {filtered ? "Clear a filter to see more." : "No community report collected so far applies to this computer's hardware or OS. That is not proof the updates are safe; see each update's confidence score."}
          </EmptyState>
        </Section>
      ) : (
        <>
          <ul className="flex flex-col gap-3">
            {data.items.map((i) => (
              <li key={`${i.id}-${i.update_id}`}>
                <button onClick={() => navigate(`community/${i.id}`)} className="bg-surface border-line shadow-card hover:border-line-strong w-full rounded-lg border p-4 text-left transition-colors">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <p className="min-w-0 font-medium">{i.title}</p>
                    <div className="flex flex-wrap gap-1.5">
                      <Tag tone={severityTone(i.severity)}>{i.severity}</Tag>
                      <Tag tone={statusTone(i.resolution_status)}>{STATUS_LABEL[i.resolution_status] ?? i.resolution_status}</Tag>
                    </div>
                  </div>
                  <p className="text-ink-2 mt-1 text-sm">
                    <span className="text-ink">{MATCH_LABEL[i.match_level] ?? i.match_level}</span> · {VERSION_LABEL[i.version_match] ?? i.version_match} · affects assessment of <span className="text-ink">{i.update_label}</span>
                  </p>
                  <p className="text-ink-3 mt-1 text-xs">
                    {i.independent_reporters} independent reporter{i.independent_reporters === 1 ? "" : "s"} · {i.report_count} report{i.report_count === 1 ? "" : "s"} · {EVIDENCE_LABEL[i.evidence_level] ?? i.evidence_level} · {i.category_label}
                    {i.last_seen && ` · last reported ${relTime(i.last_seen)}`}
                  </p>
                </button>
              </li>
            ))}
          </ul>
          {pages > 1 && (
            <div className="mt-4 flex items-center justify-between text-sm">
              <span className="text-ink-3">
                {data.total} issues · page {data.page} of {pages}
              </span>
              <div className="flex gap-2">
                <Button size="sm" icon="chevronLeft" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
                  Previous
                </Button>
                <Button size="sm" disabled={page >= pages} onClick={() => setPage((p) => p + 1)}>
                  Next
                </Button>
              </div>
            </div>
          )}
        </>
      )}
    </>
  );
}

function Select({ value, onChange, label, options, labels }: { value: string; onChange: (v: string) => void; label: string; options: string[]; labels?: Record<string, string> }) {
  return (
    <select value={value} onChange={(e) => onChange(e.target.value)} className="border-line bg-surface h-8 rounded-md border px-2 text-xs" aria-label={label}>
      <option value="">{label}: any</option>
      {options.map((o) => (
        <option key={o} value={o}>
          {labels?.[o] ?? humanize(o)}
        </option>
      ))}
    </select>
  );
}

function IssueView({ id }: { id: number }) {
  const { navigate, dataVersion } = useApp();
  const res = useResource(() => api.global<IssueDetail>(`issues/${id}`, undefined, true), [id, dataVersion]);
  return (
    <>
      <button onClick={() => navigate("community")} className="text-ink-2 hover:text-ink mb-4 inline-flex items-center gap-1 text-sm">
        <Icon name="chevronLeft" size={14} /> Community Intelligence
      </button>
      {res.loading && !res.data ? (
        <Loading label="Loading issue" />
      ) : res.error ? (
        <ErrorNote error={res.error} onRetry={res.reload} />
      ) : (
        <>
          <StaleNote fetchedAt={res.data!.fetched_at} reason={res.data!.stale_reason} />
          <IssueBody issue={res.data!.value} />
        </>
      )}
    </>
  );
}

function IssueBody({ issue }: { issue: IssueDetail }) {
  const { navigate } = useApp();
  const versions = Object.entries(issue.version_mentions).filter(([, v]) => v.length);
  const unique = issue.reports.filter((r) => !r.duplicate_of_id);
  const dupes = issue.reports.length - unique.length;
  return (
    <div className="flex flex-col gap-5">
      <header>
        <div className="flex flex-wrap gap-1.5">
          <Tag tone={severityTone(issue.severity)}>{issue.severity} severity</Tag>
          <Tag tone={statusTone(issue.resolution_status)}>{STATUS_LABEL[issue.resolution_status] ?? issue.resolution_status}</Tag>
          {issue.official_ack && <Tag tone="accent">Officially acknowledged</Tag>}
        </div>
        <h1 className="mt-2 text-[22px] font-semibold tracking-tight text-balance">{issue.title}</h1>
        {issue.summary && <p className="text-ink-2 mt-2 max-w-[75ch] text-sm">{issue.summary}</p>}
      </header>

      <div className="grid gap-5 lg:grid-cols-2">
        <Section title="Evidence">
          <KV
            rows={[
              ["Independent reporters", `${issue.independent_reporters} (of ${issue.report_count} reports${dupes ? `, ${dupes} duplicates merged` : ""})`],
              ["Evidence level", EVIDENCE_LABEL[issue.evidence_level] ?? issue.evidence_level],
              ["Reproducible reports", String(issue.reproducible_reports)],
              ["Positive reports", String(issue.positive_reports)],
              ["Category", issue.category_label],
              ["First / last reported", `${date(issue.first_seen)} / ${date(issue.last_seen)}`],
              ["Fixed in", issue.fixed_in_version ?? (issue.resolution_status === "confirmed_fixed" ? "Not stated" : "No confirmed fix")],
            ]}
          />
        </Section>
        <Section title="Hardware and versions mentioned">
          <KV
            rows={[
              ["Hardware", issue.hardware_models.length ? issue.hardware_models.join(", ") : issue.hardware_families.length ? `${issue.hardware_families.join(", ")} (family only)` : "Not stated"],
              ["Laptop models", issue.laptop_mentions.length ? issue.laptop_mentions.join(", ") : "None named"],
              ["Operating systems", issue.os_mentions.length ? issue.os_mentions.join(", ") : "Not stated"],
              ...versions.map(([k, v]) => [humanize(k), <span className="font-mono text-xs">{v.join(", ")}</span>] as [string, React.ReactNode]),
            ]}
          />
        </Section>
      </div>

      {issue.compatibility.length > 0 && (
        <Section title="How it relates to this computer">
          <ul className="flex flex-col gap-2 text-sm">
            {issue.compatibility.map((c) => (
              <li key={c.device_update_id} className="flex flex-wrap items-start justify-between gap-3">
                <p className="text-ink-2 min-w-0">
                  <span className="text-ink font-medium">{MATCH_LABEL[c.match_level] ?? c.match_level}</span>, {VERSION_LABEL[c.version_match] ?? c.version_match}. {c.explanation}
                </p>
                <Button size="sm" variant="ghost" onClick={() => navigate(`updates/${c.device_update_id}`)}>
                  View update
                </Button>
              </li>
            ))}
          </ul>
        </Section>
      )}

      <Section title="Resolution history" description="Statuses come only from official trackers, release fix lists, vendor known-issue lists or manual verification.">
        {issue.resolutions.length === 0 ? (
          <p className="text-ink-2 text-sm">No official status recorded. The status is unknown, not resolved.</p>
        ) : (
          <ol className="flex flex-col gap-3">
            {issue.resolutions.map((r, i) => (
              <li key={i} className="flex items-start gap-3 text-sm">
                <span className="text-ink-3 w-36 shrink-0 text-xs">{dateTime(r.observed_at)}</span>
                <div className="min-w-0">
                  <p>
                    {r.previous_status && <span className="text-ink-3">{STATUS_LABEL[r.previous_status] ?? r.previous_status} → </span>}
                    <span className="font-medium">{STATUS_LABEL[r.status] ?? r.status}</span>
                    {r.fixed_in_version && <span className="text-ink-2"> in {r.fixed_in_version}</span>}
                  </p>
                  <p className="text-ink-3 text-xs">
                    {humanize(r.method)} · {r.source_url ? <ExtLink href={r.source_url}>{r.source_name}</ExtLink> : r.source_name}
                    {r.note && ` · ${r.note}`}
                  </p>
                </div>
              </li>
            ))}
          </ol>
        )}
      </Section>

      <Section title="Reports" description={`${unique.length} unique report${unique.length === 1 ? "" : "s"}${dupes ? `, ${dupes} duplicate${dupes === 1 ? "" : "s"}` : ""}`}>
        <ul className="divide-line -my-3 divide-y">
          {issue.reports.map((r) => (
            <li key={r.id} className={`py-3 ${r.duplicate_of_id ? "opacity-70" : ""}`}>
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <ExtLink href={r.url} className="min-w-0 font-medium">
                  {r.title}
                </ExtLink>
                <span className="text-ink-3 text-xs">
                  {r.source_name} · {date(r.published_at)}
                </span>
              </div>
              {r.excerpt && <p className="text-ink-2 mt-1 line-clamp-3 text-sm">{r.excerpt}</p>}
              <div className="mt-1.5 flex flex-wrap gap-1.5">
                {r.duplicate_of_id && <Tag tone="unknown">Duplicate{r.duplicate_reason ? `: ${r.duplicate_reason}` : ""}</Tag>}
                {r.tracker_status && <Tag>{r.tracker_status}</Tag>}
                {r.severity && <Tag tone={severityTone(r.severity)}>{r.severity}</Tag>}
                {r.evidence_type && <Tag>{humanize(r.evidence_type)}</Tag>}
                {r.extraction_method && <Tag title="How this report was classified">{r.extraction_method === "rules" ? "Rule-based" : humanize(r.extraction_method)}</Tag>}
                <Tag>{hostOf(r.url)}</Tag>
              </div>
            </li>
          ))}
        </ul>
      </Section>
    </div>
  );
}
