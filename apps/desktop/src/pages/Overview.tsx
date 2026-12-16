import { useState } from "react";
import { useApp } from "../App";
import { api } from "../lib/api";
import { COMPONENT_TYPE_LABEL, REC_LABEL, REC_ORDER, dateTime, relTime } from "../lib/format";
import { useResource } from "../lib/hooks";
import type { NotificationItem, Recommendation, UpdatesResponse } from "../lib/types";
import { Icon } from "../components/Icon";
import { Button, EmptyState, ErrorNote, ExtLink, Loading, MiniScore, PageHeader, RecBadge, Section, StaleNote, Tag } from "../components/ui";
import { ChangeList } from "./MySystem";

export default function Overview() {
  const { status, settings, syncing, startSync, syncError, dataVersion, navigate } = useApp();
  const scan = useResource(() => api.latestScan(), [dataVersion]);
  const [scanning, setScanning] = useState(false);
  const p = scan.data?.profile;
  const subtitle = p
    ? [p.machine.model?.replace(/_.*$/, ""), p.os.name ?? p.os.distro_id, p.platform === "windows" ? p.os.display_version : null, p.os.kernel_version && p.platform === "linux" ? `kernel ${p.os.kernel_version}` : null]
        .filter(Boolean)
        .join(" · ")
    : "Scanning this computer…";

  const rescan = async () => {
    setScanning(true);
    try {
      await api.scan();
      await scan.reload();
    } finally {
      setScanning(false);
    }
  };

  const synced = status?.cloud_sync && status.registered && status.last_sync_at;
  return (
    <>
      <PageHeader
        title="Overview"
        subtitle={subtitle}
        actions={
          <>
            <Button icon="scan" onClick={rescan} busy={scanning}>
              Scan hardware
            </Button>
            {status?.cloud_sync && (
              <Button variant="primary" icon="refresh" busy={syncing} onClick={() => void startSync()}>
                {syncing ? "Analysing" : "Check for updates"}
              </Button>
            )}
          </>
        }
      />
      <div className="flex flex-col gap-5">
        {syncError && <ErrorNote error={syncError} onRetry={() => void startSync()} />}
        {!syncError && status?.last_sync_error && status.cloud_sync && (
          <div className="border-avoid/40 bg-avoid-bg flex items-start gap-3 rounded-lg border px-4 py-3 text-sm">
            <Icon name="alert" className="text-avoid mt-0.5" />
            <p>
              The last automatic sync failed: <span className="text-ink-2">{status.last_sync_error}</span>
            </p>
          </div>
        )}
        {settings && !settings.cloud_sync && <CloudOptIn />}
        {status?.cloud_sync && !synced && !syncing && (
          <Section>
            <EmptyState
              icon="cloud"
              title="Ready for the first analysis"
              action={
                <Button variant="primary" icon="refresh" onClick={() => void startSync()}>
                  Run first analysis
                </Button>
              }
            >
              UpdateGuard will upload the matching profile, look up official updates for your hardware and analyse community reports. The first run can take a few minutes.
            </EmptyState>
          </Section>
        )}
        {synced && <Verdicts />}
        <div className="grid gap-5 lg:grid-cols-2">
          {synced && <Alerts />}
          <Section title="Detected version changes" description="Compared between local scans; nothing is uploaded for this." actions={<Button size="sm" variant="ghost" onClick={() => navigate("system")}>All changes</Button>}>
            <ChangeList limit={6} />
          </Section>
        </div>
      </div>
    </>
  );
}

function Verdicts() {
  const { dataVersion, navigate } = useApp();
  const res = useResource(() => api.device<UpdatesResponse>("updates"), [dataVersion]);
  if (res.loading && !res.data) return <Loading label="Loading assessments" />;
  if (res.error) return <ErrorNote error={res.error} onRetry={res.reload} />;
  const data = res.data!.value;
  const items = [...data.items].sort((a, b) => {
    const ra = a.assessment ? REC_ORDER[a.assessment.recommendation] : 9;
    const rb = b.assessment ? REC_ORDER[b.assessment.recommendation] : 9;
    return ra - rb || (b.assessment?.risk_score ?? 0) - (a.assessment?.risk_score ?? 0);
  });
  const counts = items.reduce<Partial<Record<Recommendation, number>>>((acc, u) => {
    if (u.assessment) acc[u.assessment.recommendation] = (acc[u.assessment.recommendation] ?? 0) + 1;
    return acc;
  }, {});
  const failed = data.discovery.filter((d) => d.status !== "ok");
  return (
    <>
      <StaleNote fetchedAt={res.data!.fetched_at} reason={res.data!.stale_reason} />
      <Section
        title={items.length ? `${items.length} pending update${items.length === 1 ? "" : "s"} for this computer` : "No pending updates found"}
        description={`Assessed ${relTime(data.last_assessed_at)}`}
        actions={
          <div className="flex flex-wrap gap-1.5">
            {(Object.keys(REC_ORDER) as Recommendation[])
              .filter((r) => counts[r])
              .map((r) => (
                <Tag key={r} tone={r === "INSTALL" ? "install" : r === "POSTPONE" ? "postpone" : r === "AVOID" ? "avoid" : "unknown"}>
                  {counts[r]} {REC_LABEL[r].toLowerCase()}
                </Tag>
              ))}
          </div>
        }
      >
        {items.length === 0 ? (
          <p className="text-ink-2 text-sm">
            The official sources that could be checked list nothing newer than what is installed.
            {failed.length > 0 && " Some sources could not be checked, so this is not a complete picture."}
          </p>
        ) : (
          <ul className="divide-line -my-2 divide-y">
            {items.map((u) => (
              <li key={u.id}>
                <button onClick={() => navigate(`updates/${u.id}`)} className="group hover:bg-surface-2 -mx-3 grid w-[calc(100%+1.5rem)] grid-cols-[150px_1fr_auto] items-center gap-5 rounded-md px-3 py-3 text-left">
                  <RecBadge rec={u.assessment?.recommendation} />
                  <div className="min-w-0">
                    <p className="truncate font-medium">
                      {u.component_label}
                      <span className="text-ink-3 font-normal"> · {COMPONENT_TYPE_LABEL[u.component_type] ?? u.component_type}</span>
                    </p>
                    <p className="text-ink-2 truncate font-mono text-xs">
                      {u.current_version ?? "unknown"} → {u.target_version}
                    </p>
                    {u.assessment && <p className="text-ink-2 mt-1 line-clamp-2 text-sm">{u.assessment.summary}</p>}
                  </div>
                  <div className="flex items-center gap-4">
                    {u.assessment && (
                      <div className="flex flex-col items-end gap-1 text-xs">
                        <span className="text-ink-3 flex items-center gap-2">
                          Risk <MiniScore value={u.assessment.risk_score} kind="risk" level={u.assessment.risk_level} />
                        </span>
                        <span className="text-ink-3 flex items-center gap-2">
                          Confidence <MiniScore value={u.assessment.confidence_score} kind="confidence" level={u.assessment.confidence_level} />
                        </span>
                      </div>
                    )}
                    <Icon name="chevronRight" className="text-ink-3 group-hover:text-ink" />
                  </div>
                </button>
              </li>
            ))}
          </ul>
        )}
        {failed.length > 0 && (
          <p className="text-ink-3 border-line mt-4 border-t pt-3 text-xs">
            Could not check: {failed.map((f) => `${f.name} (${f.message ?? f.status})`).join("; ")}
          </p>
        )}
      </Section>
      {data.manual_checks.length > 0 && (
        <Section title="Check manually" description="These vendors publish no machine-readable release data, so UpdateGuard cannot verify updates for them automatically.">
          <ul className="flex flex-col gap-3">
            {data.manual_checks.map((m) => (
              <li key={m.component_label + m.official_url} className="flex items-start justify-between gap-4 text-sm">
                <div>
                  <p className="font-medium">{m.component_label}</p>
                  <p className="text-ink-2">{m.reason}</p>
                </div>
                <ExtLink href={m.official_url}>{m.vendor}</ExtLink>
              </li>
            ))}
          </ul>
        </Section>
      )}
    </>
  );
}

const KIND_ICON: Record<string, { icon: "alert" | "stop" | "check" | "updates" | "bell"; cls: string }> = {
  critical_warning: { icon: "stop", cls: "text-avoid" },
  new_regression: { icon: "alert", cls: "text-avoid" },
  became_risky: { icon: "alert", cls: "text-postpone" },
  issue_fixed: { icon: "check", cls: "text-install" },
  new_update: { icon: "updates", cls: "text-accent" },
};

function Alerts() {
  const { dataVersion, navigate } = useApp();
  const res = useResource(() => api.device<NotificationItem[]>("notifications"), [dataVersion]);
  return (
    <Section title="Alerts" description="Warnings and changes from recent analyses">
      {res.loading && !res.data ? (
        <Loading />
      ) : res.error ? (
        <ErrorNote error={res.error} />
      ) : res.data!.value.length === 0 ? (
        <p className="text-ink-2 text-sm">No alerts yet.</p>
      ) : (
        <ul className="flex flex-col gap-3">
          {res.data!.value.slice(0, 6).map((n) => {
            const k = KIND_ICON[n.kind] ?? { icon: "bell" as const, cls: "text-ink-2" };
            return (
              <li key={n.id}>
                <button className="hover:bg-surface-2 -mx-2 flex w-[calc(100%+1rem)] items-start gap-3 rounded-md px-2 py-1.5 text-left" onClick={() => n.device_update_id && navigate(`updates/${n.device_update_id}`)}>
                  <Icon name={k.icon} className={`${k.cls} mt-0.5`} />
                  <div className="min-w-0">
                    <p className="text-sm font-medium">{n.title}</p>
                    <p className="text-ink-2 line-clamp-2 text-xs">{n.body}</p>
                    <p className="text-ink-3 mt-0.5 text-xs">{dateTime(n.created_at)}</p>
                  </div>
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </Section>
  );
}

export function CloudOptIn({ compact = false }: { compact?: boolean }) {
  const { settings, updateSettings, startSync } = useApp();
  const preview = useResource(() => api.uploadPreview(), []);
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  const prof = preview.data?.profile as { components?: unknown[]; packages?: { name: string }[]; dkms?: unknown[] } | undefined;

  const enable = async () => {
    if (!settings) return;
    setBusy(true);
    try {
      await updateSettings({ ...settings, cloud_sync: true });
      void startSync();
    } finally {
      setBusy(false);
    }
  };

  return (
    <Section title={compact ? "What a sync sends" : "Turn on cloud analysis to check for updates"} description={compact ? undefined : "Hardware detection already ran locally. Analysis needs the backend, and it stays off until you allow it."}>
      <div className="grid gap-6 md:grid-cols-2">
        <div>
          <p className="text-ink mb-2 text-sm font-medium">Sent to {preview.data ? <span className="font-mono text-xs">{new URL(preview.data.endpoint).host}</span> : "the analysis service"}</p>
          <ul className="text-ink-2 flex list-disc flex-col gap-1 pl-5 text-sm">
            <li>OS name, version, build and kernel version</li>
            <li>Laptop/desktop model and BIOS version</li>
            <li>{prof?.components ? `${prof.components.length} components` : "Components"}: PCI/USB vendor and device IDs with driver versions</li>
            <li>{prof?.packages ? `${prof.packages.length} driver, kernel and firmware packages` : "Driver, kernel and firmware package versions"}</li>
          </ul>
        </div>
        <div>
          <p className="text-ink mb-2 text-sm font-medium">Never sent</p>
          <ul className="text-ink-2 flex list-disc flex-col gap-1 pl-5 text-sm">
            {(preview.data?.never_sent ?? ["host name, user names, serial numbers, MAC and IP addresses", "personal files"]).map((s) => (
              <li key={s}>{s.charAt(0).toUpperCase() + s.slice(1)}</li>
            ))}
          </ul>
        </div>
      </div>
      {preview.error && preview.error.code !== "no_scan" && <div className="mt-4"><ErrorNote error={preview.error} /></div>}
      {show && preview.data && (
        <pre className="bg-surface-2 border-line text-ink-2 mt-4 max-h-80 overflow-auto rounded-md border p-3 font-mono text-xs">{JSON.stringify(preview.data.profile, null, 2)}</pre>
      )}
      <div className="mt-5 flex flex-wrap gap-2">
        {!compact && (
          <Button variant="primary" icon="cloud" busy={busy} onClick={enable}>
            Turn on and analyse
          </Button>
        )}
        <Button variant="ghost" onClick={() => setShow((s) => !s)} disabled={!preview.data}>
          {show ? "Hide exact payload" : "Show exact payload"}
        </Button>
      </div>
    </Section>
  );
}
