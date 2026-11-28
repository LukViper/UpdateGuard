import { useMemo, useState } from "react";
import { useApp } from "../App";
import { api } from "../lib/api";
import { dateTime } from "../lib/format";
import { useResource } from "../lib/hooks";
import type { HistoryResponse } from "../lib/types";
import { RiskChart } from "../components/RiskChart";
import { EmptyState, ErrorNote, Loading, PageHeader, RecBadge, Section, StaleNote, cx } from "../components/ui";

export default function History() {
  const { dataVersion, navigate } = useApp();
  const res = useResource(() => api.device<HistoryResponse>("history"), [dataVersion]);
  const [selected, setSelected] = useState<number[] | null>(null);
  const data = res.data?.value;

  const series = useMemo(() => {
    if (!data) return [];
    const withPoints = data.series.filter((s) => s.points.length > 0);
    const chosen = selected ?? withPoints.filter((s) => s.status === "pending").map((s) => s.device_update_id);
    return withPoints.filter((s) => chosen.includes(s.device_update_id));
  }, [data, selected]);

  const toggle = (id: number) => {
    const current = selected ?? series.map((s) => s.device_update_id);
    setSelected(current.includes(id) ? current.filter((x) => x !== id) : [...current, id]);
  };

  return (
    <>
      <PageHeader title="Risk History" subtitle="How assessments changed as new reports, fixes and official statuses arrived" />
      {res.data && <StaleNote fetchedAt={res.data.fetched_at} reason={res.data.stale_reason} />}
      {res.loading && !res.data ? (
        <Loading label="Loading history" />
      ) : res.error ? (
        <ErrorNote error={res.error} onRetry={res.reload} />
      ) : !data || data.series.length === 0 ? (
        <Section>
          <EmptyState icon="history" title="No history yet">
            Each analysis adds a point per update. Changes are explained here as they happen.
          </EmptyState>
        </Section>
      ) : (
        <div className="flex flex-col gap-5">
          <Section title="Risk over time">
            <div className="mb-4 flex flex-wrap gap-2">
              {data.series.map((s) => {
                const on = series.some((x) => x.device_update_id === s.device_update_id);
                return (
                  <button
                    key={s.device_update_id}
                    onClick={() => toggle(s.device_update_id)}
                    aria-pressed={on}
                    className={cx("rounded-md border px-2.5 py-1 text-xs", on ? "border-accent/60 bg-surface-2 text-ink" : "border-line text-ink-3 hover:text-ink")}
                  >
                    {s.label}
                    {s.status !== "pending" && ` (${s.status})`}
                  </button>
                );
              })}
            </div>
            {series.length === 0 ? <p className="text-ink-2 text-sm">Select an update above.</p> : <RiskChart series={series.map((s) => ({ label: s.label, points: s.points }))} />}
          </Section>
          <Section title="What changed and why">
            {data.changes.length === 0 ? (
              <p className="text-ink-2 text-sm">No significant changes recorded yet.</p>
            ) : (
              <ol className="flex flex-col gap-4">
                {data.changes.map((c) => (
                  <li key={c.id} className="grid gap-x-5 text-sm md:grid-cols-[150px_1fr]">
                    <span className="text-ink-3 text-xs md:pt-1">{dateTime(c.created_at)}</span>
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <button onClick={() => navigate(`updates/${c.device_update_id}`)} className="font-medium hover:underline">
                          {c.label}
                        </button>
                        {c.previous_recommendation && c.previous_recommendation !== c.recommendation && (
                          <>
                            <RecBadge rec={c.previous_recommendation} />
                            <span className="text-ink-3">→</span>
                          </>
                        )}
                        <RecBadge rec={c.recommendation} />
                        <span className="tabular text-ink-2 text-xs">
                          risk {c.previous_risk_score !== null ? `${c.previous_risk_score.toFixed(0)} → ` : ""}
                          {c.risk_score.toFixed(0)} · confidence {c.confidence_score.toFixed(0)}
                        </span>
                      </div>
                      {c.reasons.length > 0 && (
                        <ul className="text-ink-2 mt-1 list-disc pl-5 text-xs">
                          {c.reasons.map((r) => (
                            <li key={r}>{r}</li>
                          ))}
                        </ul>
                      )}
                    </div>
                  </li>
                ))}
              </ol>
            )}
          </Section>
        </div>
      )}
    </>
  );
}
