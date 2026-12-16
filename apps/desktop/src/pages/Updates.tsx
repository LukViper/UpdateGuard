import { useMemo, useState } from "react";
import { useApp } from "../App";
import { api } from "../lib/api";
import { COMPONENT_TYPE_LABEL, REC_LABEL, REC_ORDER, date, humanize, relTime } from "../lib/format";
import { useResource } from "../lib/hooks";
import type { Recommendation, UpdatesResponse } from "../lib/types";
import { Icon } from "../components/Icon";
import { Button, EmptyState, ErrorNote, Loading, MiniScore, PageHeader, RecBadge, Section, StaleNote, Tag, cx } from "../components/ui";

type StatusFilter = "pending" | "installed" | "superseded" | "all";

const VERIFICATION_LABEL: Record<string, string> = {
  verified: "Official source",
  local_tool: "Local fwupd/LVFS",
  upstream: "Upstream (not yet in distro)",
  manual: "Manually verified",
  unavailable: "Unverified",
};

export default function Updates() {
  const { dataVersion, navigate, status: app } = useApp();
  const [status, setStatus] = useState<StatusFilter>("pending");
  const [rec, setRec] = useState<Recommendation | "">("");
  const [q, setQ] = useState("");
  const [refreshing, setRefreshing] = useState(false);
  const res = useResource(() => api.device<UpdatesResponse>("updates", { status: "all" }), [dataVersion]);

  const refresh = async () => {
    setRefreshing(true);
    try {
      await api.device<UpdatesResponse>("updates", { status: "all" }, true);
      await res.reload();
    } catch {
      await res.reload();
    } finally {
      setRefreshing(false);
    }
  };

  const items = useMemo(() => {
    const all = res.data?.value.items ?? [];
    const needle = q.trim().toLowerCase();
    return all
      .filter((u) => status === "all" || u.status === status)
      .filter((u) => !rec || u.assessment?.recommendation === rec)
      .filter((u) => !needle || `${u.component_label} ${u.product} ${u.target_version} ${u.current_version ?? ""}`.toLowerCase().includes(needle))
      .sort((a, b) => (a.assessment ? REC_ORDER[a.assessment.recommendation] : 9) - (b.assessment ? REC_ORDER[b.assessment.recommendation] : 9));
  }, [res.data, status, rec, q]);

  return (
    <>
      <PageHeader
        title="Updates"
        subtitle={res.data ? `Official releases newer than what is installed · assessed ${relTime(res.data.value.last_assessed_at)}` : "Official releases newer than what is installed"}
        actions={app?.cloud_sync && <Button icon="refresh" onClick={refresh} busy={refreshing}>Refresh list</Button>}
      />
      {res.data && <StaleNote fetchedAt={res.data.fetched_at} reason={res.data.stale_reason} />}
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <div className="border-line bg-surface flex rounded-md border p-0.5" role="tablist" aria-label="Status">
          {(["pending", "installed", "superseded", "all"] as StatusFilter[]).map((s) => (
            <button key={s} role="tab" aria-selected={status === s} onClick={() => setStatus(s)} className={cx("rounded px-3 py-1 text-xs font-medium", status === s ? "bg-surface-2 text-ink" : "text-ink-2 hover:text-ink")}>
              {humanize(s)}
            </button>
          ))}
        </div>
        <select value={rec} onChange={(e) => setRec(e.target.value as Recommendation | "")} className="border-line bg-surface h-8 rounded-md border px-2 text-xs" aria-label="Recommendation">
          <option value="">All recommendations</option>
          {(Object.keys(REC_LABEL) as Recommendation[]).map((r) => (
            <option key={r} value={r}>
              {REC_LABEL[r]}
            </option>
          ))}
        </select>
        <label className="border-line bg-surface flex h-8 min-w-[220px] flex-1 items-center gap-2 rounded-md border px-2.5 md:max-w-xs">
          <Icon name="search" size={14} className="text-ink-3" />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search component or version" className="placeholder:text-ink-3 w-full bg-transparent text-sm outline-none" />
        </label>
      </div>
      {res.loading && !res.data ? (
        <Loading label="Loading updates" />
      ) : res.error ? (
        <ErrorNote error={res.error} onRetry={res.reload} />
      ) : (
        <>
          <Section className="overflow-hidden">
            {items.length === 0 ? (
              <EmptyState icon="updates" title={res.data!.value.items.length ? "No updates match these filters" : "No updates found yet"}>
                {res.data!.value.items.length ? "Try another status or clear the search." : "Run an analysis from the Overview page."}
              </EmptyState>
            ) : (
              <div className="-m-5 overflow-x-auto">
                <table className="w-full text-sm">
                  <thead className="text-ink-3 border-line border-b text-left text-xs">
                    <tr>
                      <th className="px-5 py-2.5 font-medium">Component</th>
                      <th className="px-3 py-2.5 font-medium">Installed → available</th>
                      <th className="px-3 py-2.5 font-medium">Recommendation</th>
                      <th className="px-3 py-2.5 font-medium">Risk</th>
                      <th className="px-3 py-2.5 font-medium">Confidence</th>
                      <th className="px-3 py-2.5 font-medium">Released</th>
                      <th className="px-5 py-2.5 font-medium">Source</th>
                    </tr>
                  </thead>
                  <tbody>
                    {items.map((u) => (
                      <tr key={u.id} onClick={() => navigate(`updates/${u.id}`)} className="border-line hover:bg-surface-2 cursor-pointer border-b last:border-0">
                        <td className="px-5 py-3">
                          <button className="text-left font-medium hover:underline" onClick={() => navigate(`updates/${u.id}`)}>
                            {u.component_label}
                          </button>
                          <p className="text-ink-3 text-xs">
                            {COMPONENT_TYPE_LABEL[u.component_type] ?? u.component_type}
                            {u.status !== "pending" && ` · ${u.status}`}
                            {u.user_mark && ` · marked ${u.user_mark.replace("_", " ")}`}
                          </p>
                        </td>
                        <td className="px-3 py-3 font-mono text-xs">
                          <span className="text-ink-2">{u.current_version ?? "unknown"}</span> → {u.target_version}
                        </td>
                        <td className="px-3 py-3">
                          <RecBadge rec={u.assessment?.recommendation} />
                        </td>
                        <td className="px-3 py-3">{u.assessment ? <MiniScore value={u.assessment.risk_score} kind="risk" level={u.assessment.risk_level} /> : "—"}</td>
                        <td className="px-3 py-3">{u.assessment ? <MiniScore value={u.assessment.confidence_score} kind="confidence" level={u.assessment.confidence_level} /> : "—"}</td>
                        <td className="text-ink-2 px-3 py-3 text-xs whitespace-nowrap">{date(u.release_date)}</td>
                        <td className="px-5 py-3">
                          <Tag tone={u.verification === "unavailable" ? "unknown" : "neutral"}>{VERIFICATION_LABEL[u.verification] ?? u.verification}</Tag>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Section>
          <DiscoveryStatus discovery={res.data!.value.discovery} />
        </>
      )}
    </>
  );
}

function DiscoveryStatus({ discovery }: { discovery: UpdatesResponse["discovery"] }) {
  if (!discovery.length) return null;
  return (
    <Section title="Official update sources" description="Where releases were looked up during the last analysis" className="mt-5">
      <ul className="grid gap-x-8 gap-y-2 text-sm md:grid-cols-2">
        {discovery.map((d) => (
          <li key={d.source_key} className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <p>{d.name}</p>
              {d.message && <p className="text-ink-3 text-xs">{d.message}</p>}
            </div>
            <Tag tone={d.status === "ok" ? "install" : d.status === "unavailable" ? "unknown" : "avoid"}>{d.status === "ok" ? `${d.items} found` : humanize(d.status)}</Tag>
          </li>
        ))}
      </ul>
    </Section>
  );
}
