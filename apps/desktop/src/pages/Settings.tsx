import { useEffect, useState } from "react";
import { useApp } from "../App";
import { api, CommandError } from "../lib/api";
import { bytes, dateTime, humanize, relTime } from "../lib/format";
import { useResource } from "../lib/hooks";
import type { NotificationPrefs, Settings, SourcesResponse } from "../lib/types";
import { Button, ErrorNote, Loading, PageHeader, Section, StaleNote, Tag, Toggle, cx } from "../components/ui";
import { CloudOptIn } from "./Overview";

const INTERVALS: [number, string][] = [
  [60, "Every hour"],
  [360, "Every 6 hours"],
  [720, "Every 12 hours"],
  [1440, "Daily"],
  [10080, "Weekly"],
];

export default function SettingsPage() {
  const { settings } = useApp();
  if (!settings) return <Loading />;
  return (
    <>
      <PageHeader title="Settings" subtitle="Everything here is stored locally in the app's database." />
      <div className="flex flex-col gap-5">
        <CloudSettings settings={settings} />
        <div className="grid gap-5 lg:grid-cols-2">
          <AppearanceAndAlerts settings={settings} />
          <NotificationSettings />
        </div>
        <SourcesStatus />
        <CloudOptIn compact />
        <NetworkLog />
      </div>
    </>
  );
}

function CloudSettings({ settings }: { settings: Settings }) {
  const { updateSettings, status, refreshStatus } = useApp();
  const [url, setUrl] = useState(settings.backend_url);
  const [error, setError] = useState<string>();
  const [saved, setSaved] = useState(false);
  const [server, setServer] = useState<unknown>();
  const [busy, setBusy] = useState<string>();

  useEffect(() => setUrl(settings.backend_url), [settings.backend_url]);

  const save = async (patch: Partial<Settings>) => {
    setError(undefined);
    setSaved(false);
    try {
      await updateSettings({ ...settings, ...patch });
      setSaved(true);
    } catch (e) {
      setError(e instanceof CommandError ? e.message : String(e));
    }
  };

  const showServer = async () => {
    setBusy("server");
    try {
      const r = await api.device("", undefined, true);
      setServer(r.value);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(undefined);
    }
  };

  const forget = async (localOnly: boolean) => {
    const msg = localOnly
      ? "Forget this device's registration locally? Server data stays until it expires; a new anonymous registration is created at the next sync."
      : "Delete everything the analysis service stores about this device (profile, assessments, marks, notifications)? Local scans are kept.";
    if (!window.confirm(msg)) return;
    setBusy(localOnly ? "local" : "delete");
    setError(undefined);
    try {
      await api.forgetDevice(localOnly);
      setServer(undefined);
      await refreshStatus();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(undefined);
    }
  };

  return (
    <Section title="Cloud analysis" description="Update discovery and community analysis run on the UpdateGuard service. With this off, the app makes no network requests at all.">
      <Toggle checked={settings.cloud_sync} onChange={(v) => save({ cloud_sync: v })} label="Allow cloud analysis" description="Sends the matching profile (hardware IDs and versions) to the service below and downloads assessments." />
      <Toggle checked={settings.auto_sync} disabled={!settings.cloud_sync} onChange={(v) => save({ auto_sync: v })} label="Check automatically" description="Re-analyses in the background while the app is open." />
      <div className="flex items-center justify-between gap-6 py-2.5">
        <span className="text-sm font-medium">How often</span>
        <select
          value={settings.sync_interval_minutes}
          disabled={!settings.cloud_sync || !settings.auto_sync}
          onChange={(e) => save({ sync_interval_minutes: Number(e.target.value) })}
          className="border-line bg-surface h-8 rounded-md border px-2 text-sm disabled:opacity-50"
        >
          {INTERVALS.map(([v, l]) => (
            <option key={v} value={v}>
              {l}
            </option>
          ))}
          {!INTERVALS.some(([v]) => v === settings.sync_interval_minutes) && <option value={settings.sync_interval_minutes}>Every {settings.sync_interval_minutes} minutes</option>}
        </select>
      </div>
      <form
        className="border-line mt-2 border-t pt-4"
        onSubmit={(e) => {
          e.preventDefault();
          void save({ backend_url: url });
        }}
      >
        <label className="text-sm font-medium" htmlFor="backend-url">
          Analysis service URL
        </label>
        <p className="text-ink-3 mt-0.5 text-xs">
          Use the hosted service <span className="font-mono">https://updateguard-backend.onrender.com</span>, or a local
          <span className="font-mono"> http://127.0.0.1:8000</span> while developing. HTTPS is required except for localhost.
          Changing the URL registers this device anew on the other service.
        </p>
        <div className="mt-2 flex flex-wrap gap-2">
          <input id="backend-url" value={url} onChange={(e) => setUrl(e.target.value)} className="border-line bg-surface focus:border-accent h-9 min-w-[16rem] flex-1 rounded-md border px-3 font-mono text-sm outline-none" spellCheck={false} />
          <Button type="submit" disabled={url.trim() === settings.backend_url}>
            Save
          </Button>
          <Button
            type="button"
            variant="ghost"
            disabled={url.trim() === "https://updateguard-backend.onrender.com"}
            onClick={() => {
              setUrl("https://updateguard-backend.onrender.com");
              void save({ backend_url: "https://updateguard-backend.onrender.com" });
            }}
          >
            Use hosted service
          </Button>
        </div>
      </form>
      {error && <p className="text-avoid mt-3 text-sm">{error}</p>}
      {saved && !error && <p className="text-ink-3 mt-3 text-xs">Saved.</p>}
      <div className="border-line mt-4 flex flex-wrap items-center justify-between gap-3 border-t pt-4 text-sm">
        <div>
          <p className="font-medium">{status?.registered ? "Registered anonymously" : "Not registered"}</p>
          <p className="text-ink-3 text-xs">
            {status?.registered ? (
              <>
                Device ID <span className="font-mono">{status.device_id}</span> · last sync {relTime(status.last_sync_at)}
                {status.pending_marks > 0 && ` · ${status.pending_marks} mark(s) waiting to be sent`}
              </>
            ) : (
              "A random device ID and token are created at the first sync. No account or email is needed."
            )}
          </p>
        </div>
        {status?.registered && (
          <div className="flex flex-wrap gap-2">
            <Button size="sm" onClick={showServer} busy={busy === "server"} disabled={!settings.cloud_sync}>
              What the server stores
            </Button>
            <Button size="sm" variant="danger" icon="trash" onClick={() => forget(false)} busy={busy === "delete"} disabled={!settings.cloud_sync}>
              Delete server data
            </Button>
            <Button size="sm" variant="ghost" onClick={() => forget(true)} busy={busy === "local"}>
              Forget locally
            </Button>
          </div>
        )}
      </div>
      {server !== undefined && <pre className="bg-surface-2 border-line text-ink-2 mt-4 max-h-80 overflow-auto rounded-md border p-3 font-mono text-xs">{JSON.stringify(server, null, 2)}</pre>}
    </Section>
  );
}

function AppearanceAndAlerts({ settings }: { settings: Settings }) {
  const { updateSettings } = useApp();
  return (
    <Section title="Appearance and desktop alerts">
      <div className="flex items-center justify-between gap-6 py-2.5">
        <span className="text-sm font-medium">Theme</span>
        <div className="border-line flex rounded-md border p-0.5" role="radiogroup" aria-label="Theme">
          {(["dark", "light"] as const).map((t) => (
            <button
              key={t}
              role="radio"
              aria-checked={settings.theme === t}
              onClick={() => void updateSettings({ ...settings, theme: t })}
              className={cx("rounded px-3 py-1 text-xs font-medium", settings.theme === t ? "bg-surface-2 text-ink" : "text-ink-2 hover:text-ink")}
            >
              {humanize(t)}
            </button>
          ))}
        </div>
      </div>
      <Toggle
        checked={settings.desktop_notifications}
        onChange={(v) => void updateSettings({ ...settings, desktop_notifications: v })}
        label="Show desktop notifications"
        description="Alerts still appear on the Overview page when this is off."
      />
    </Section>
  );
}

const PREF_LABEL: [keyof NotificationPrefs, string, string][] = [
  ["critical_warning", "Critical warnings", "An update for this computer is rated Avoid or critical risk."],
  ["new_regression", "New regressions", "A new well-supported problem matching this hardware appears."],
  ["became_risky", "Safe to risky", "An update previously rated Install is no longer considered safe."],
  ["issue_fixed", "Fixes", "An issue affecting this computer is officially fixed."],
  ["new_update", "New updates", "A new official update is found for this computer."],
];

function NotificationSettings() {
  const { status, dataVersion } = useApp();
  const res = useResource(() => api.device<NotificationPrefs>("notification-preferences"), [dataVersion, status?.registered]);
  const [prefs, setPrefs] = useState<NotificationPrefs>();
  const [error, setError] = useState<string>();
  useEffect(() => {
    if (res.data) setPrefs(res.data.value);
  }, [res.data]);

  const toggle = async (k: keyof NotificationPrefs, v: boolean) => {
    if (!prefs) return;
    const next = { ...prefs, [k]: v };
    setPrefs(next);
    setError(undefined);
    try {
      setPrefs(await api.savePrefs(next));
    } catch (e) {
      setPrefs(prefs);
      setError((e as Error).message);
    }
  };

  return (
    <Section title="What to be notified about" description="Stored with your device on the service, which decides when an alert is due.">
      {!status?.registered ? (
        <p className="text-ink-2 text-sm">Available after the first sync.</p>
      ) : res.error && !prefs ? (
        <ErrorNote error={res.error} />
      ) : !prefs ? (
        <Loading />
      ) : (
        <>
          {PREF_LABEL.map(([k, l, d]) => (
            <Toggle key={k} checked={prefs[k]} onChange={(v) => void toggle(k, v)} label={l} description={d} disabled={!status.cloud_sync} />
          ))}
          {error && <p className="text-avoid mt-2 text-sm">{error}</p>}
        </>
      )}
    </Section>
  );
}

function SourcesStatus() {
  const { status, dataVersion } = useApp();
  const res = useResource(() => api.global<SourcesResponse>("sources"), [dataVersion, status?.registered]);
  if (!status?.registered) return null;
  return (
    <Section title="Data sources" description="Community and bug-tracker sources used for analysis, with their last collection status. Sources that need credentials stay unavailable until the service operator configures them.">
      {res.data && <StaleNote fetchedAt={res.data.fetched_at} reason={res.data.stale_reason} />}
      {res.loading && !res.data ? (
        <Loading />
      ) : res.error ? (
        <ErrorNote error={res.error} onRetry={res.reload} />
      ) : (
        <div className="-mx-5 -mb-5 overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-ink-3 border-line border-y text-left text-xs">
              <tr>
                <th className="px-5 py-2 font-medium">Source</th>
                <th className="px-3 py-2 font-medium">Reliability</th>
                <th className="px-3 py-2 font-medium">Last run</th>
                <th className="px-3 py-2 font-medium">Status</th>
                <th className="px-5 py-2 text-right font-medium">Reports</th>
              </tr>
            </thead>
            <tbody>
              {res.data!.value.community.map((s) => (
                <tr key={s.key} className="border-line border-b last:border-0">
                  <td className="px-5 py-2.5">
                    <p className="font-medium">{s.name}</p>
                    <p className="text-ink-3 text-xs">
                      {humanize(s.kind)}
                      {s.is_official && " · official"}
                      {s.requires_credentials && " · needs API credentials"}
                    </p>
                  </td>
                  <td className="tabular px-3 py-2.5">{Math.round(s.reliability * 100)}%</td>
                  <td className="text-ink-2 px-3 py-2.5 text-xs">{s.last_run_at ? relTime(s.last_run_at) : "never"}</td>
                  <td className="px-3 py-2.5">
                    {s.last_status ? (
                      <Tag tone={s.last_status === "ok" ? "install" : s.last_status === "unavailable" ? "unknown" : "avoid"} title={s.last_message ?? undefined}>
                        {humanize(s.last_status)}
                      </Tag>
                    ) : (
                      <span className="text-ink-3 text-xs">Not used yet</span>
                    )}
                    {s.last_message && s.last_status !== "ok" && <p className="text-ink-3 mt-0.5 max-w-[40ch] text-xs">{s.last_message}</p>}
                  </td>
                  <td className="tabular px-5 py-2.5 text-right">{s.reports}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Section>
  );
}

function NetworkLog() {
  const { dataVersion } = useApp();
  const [tick, setTick] = useState(0);
  const res = useResource(() => api.networkLog(300), [dataVersion, tick]);
  const list = res.data ?? [];
  return (
    <Section
      title="Network activity"
      description="Every request this app has made, newest first. Hardware scanning itself never uses the network."
      actions={
        <>
          <Button size="sm" variant="ghost" icon="refresh" onClick={() => setTick((t) => t + 1)}>
            Refresh
          </Button>
          <Button
            size="sm"
            variant="ghost"
            icon="trash"
            disabled={!list.length}
            onClick={async () => {
              await api.clearNetworkLog();
              setTick((t) => t + 1);
            }}
          >
            Clear
          </Button>
        </>
      }
    >
      {res.error ? (
        <ErrorNote error={res.error} />
      ) : list.length === 0 ? (
        <p className="text-ink-2 text-sm">No requests recorded.</p>
      ) : (
        <div className="-m-5 max-h-96 overflow-auto">
          <table className="w-full text-xs">
            <thead className="text-ink-3 border-line bg-surface sticky top-0 border-b text-left">
              <tr>
                <th className="px-5 py-2 font-medium">Time</th>
                <th className="px-3 py-2 font-medium">Purpose</th>
                <th className="px-3 py-2 font-medium">Request</th>
                <th className="px-3 py-2 font-medium">Result</th>
                <th className="px-5 py-2 text-right font-medium">Sent / received</th>
              </tr>
            </thead>
            <tbody>
              {list.map((e) => (
                <tr key={e.id} className="border-line border-b last:border-0">
                  <td className="text-ink-2 px-5 py-2 whitespace-nowrap">{dateTime(e.at)}</td>
                  <td className="px-3 py-2">{e.purpose}</td>
                  <td className="text-ink-2 max-w-[360px] truncate px-3 py-2 font-mono" title={e.url}>
                    {e.method} {e.url.replace(/^https?:\/\/[^/]+/, "")}
                  </td>
                  <td className="px-3 py-2">
                    {e.error ? (
                      <span className="text-avoid" title={e.error}>
                        {e.status ?? "failed"}
                      </span>
                    ) : (
                      <span className="text-ink-2">{e.status}</span>
                    )}
                    <span className="text-ink-3"> · {e.duration_ms} ms</span>
                  </td>
                  <td className="tabular text-ink-2 px-5 py-2 text-right whitespace-nowrap">
                    {bytes(e.bytes_sent)} / {bytes(e.bytes_received)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Section>
  );
}
