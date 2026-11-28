import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { api, CommandError, hasEvents, isDesktop, onEvent } from "./lib/api";
import { relTime } from "./lib/format";
import { useHashRoute } from "./lib/hooks";
import type { AppStatus, Settings, SyncProgress, SyncReport } from "./lib/types";
import { Icon, type IconName } from "./components/Icon";
import { Button, cx } from "./components/ui";
import Overview from "./pages/Overview";
import MySystem from "./pages/MySystem";
import Updates from "./pages/Updates";
import UpdateDetail from "./pages/UpdateDetail";
import Community from "./pages/Community";
import History from "./pages/History";
import SettingsPage from "./pages/Settings";

interface AppCtx {
  status: AppStatus | undefined;
  settings: Settings | undefined;
  refreshStatus: () => Promise<void>;
  updateSettings: (s: Settings) => Promise<Settings>;
  syncing: boolean;
  progress: SyncProgress | undefined;
  syncError: CommandError | undefined;
  lastReport: SyncReport | undefined;
  startSync: (force?: boolean) => Promise<void>;
  /** Increments whenever new data has been downloaded; pages reload from cache. */
  dataVersion: number;
  navigate: (path: string) => void;
}

const Ctx = createContext<AppCtx | null>(null);

export function useApp(): AppCtx {
  const c = useContext(Ctx);
  if (!c) throw new Error("useApp outside provider");
  return c;
}

const NAV: { key: string; label: string; icon: IconName }[] = [
  { key: "overview", label: "Overview", icon: "overview" },
  { key: "system", label: "My System", icon: "system" },
  { key: "updates", label: "Updates", icon: "updates" },
  { key: "community", label: "Community Intelligence", icon: "community" },
  { key: "history", label: "Risk History", icon: "history" },
  { key: "settings", label: "Settings", icon: "settings" },
];

export default function App() {
  const [route, navigate] = useHashRoute();
  const [status, setStatus] = useState<AppStatus>();
  const [settings, setSettings] = useState<Settings>();
  const [syncing, setSyncing] = useState(false);
  const [progress, setProgress] = useState<SyncProgress>();
  const [syncError, setSyncError] = useState<CommandError>();
  const [lastReport, setLastReport] = useState<SyncReport>();
  const [dataVersion, setDataVersion] = useState(0);
  const mainRef = useRef<HTMLElement>(null);

  const refreshStatus = useCallback(async () => {
    if (!isDesktop) return;
    try {
      const s = await api.status();
      setStatus(s);
      setSyncing(s.syncing);
    } catch {
      /* status is best-effort */
    }
  }, []);

  useEffect(() => {
    if (!isDesktop) return;
    void refreshStatus();
    void api.settings().then(setSettings);
    const subs = [
      onEvent<SyncProgress>("sync-progress", (p) => {
        setSyncing(true);
        setProgress(p);
      }),
      onEvent<{ ok: boolean; report?: SyncReport; error?: { code: string; message: string } }>("sync-finished", (r) => {
        setSyncing(false);
        setProgress(undefined);
        if (r.ok && r.report) {
          setLastReport(r.report);
          setSyncError(undefined);
        } else if (r.error) {
          setSyncError(new CommandError(r.error.code, r.error.message));
        }
        setDataVersion((v) => v + 1);
        void refreshStatus();
      }),
      onEvent("scan-finished", () => {
        setDataVersion((v) => v + 1);
        void refreshStatus();
      }),
    ];
    const timer = window.setInterval(refreshStatus, 30000);
    return () => {
      window.clearInterval(timer);
      subs.forEach((p) => p.then((un) => un()));
    };
  }, [refreshStatus]);

  useEffect(() => {
    document.documentElement.classList.toggle("dark", (settings?.theme ?? "dark") === "dark");
  }, [settings?.theme]);

  useEffect(() => {
    mainRef.current?.scrollTo({ top: 0 });
  }, [route.join("/")]);

  const updateSettings = useCallback(
    async (s: Settings) => {
      const saved = await api.saveSettings(s);
      setSettings(saved);
      await refreshStatus();
      return saved;
    },
    [refreshStatus],
  );

  const startSync = useCallback(
    async (force = false) => {
      setSyncing(true);
      setSyncError(undefined);
      setProgress({ stage: "start", message: "Starting" });
      try {
        const report = await api.sync(force);
        if (!hasEvents) {
          setLastReport(report);
          setSyncing(false);
          setProgress(undefined);
          setDataVersion((v) => v + 1);
          void refreshStatus();
        }
      } catch (e) {
        setSyncError(e instanceof CommandError ? e : new CommandError("internal", String(e)));
        setSyncing(false);
        setProgress(undefined);
        void refreshStatus();
      }
    },
    [refreshStatus],
  );

  const ctx = useMemo<AppCtx>(
    () => ({ status, settings, refreshStatus, updateSettings, syncing, progress, syncError, lastReport, startSync, dataVersion, navigate }),
    [status, settings, refreshStatus, updateSettings, syncing, progress, syncError, lastReport, startSync, dataVersion, navigate],
  );

  if (!isDesktop) return <BrowserOnly />;

  const [page = "overview", param] = route;
  let content;
  switch (page) {
    case "system":
      content = <MySystem />;
      break;
    case "updates":
      content = param ? <UpdateDetail id={Number(param)} key={param} /> : <Updates />;
      break;
    case "community":
      content = <Community issueId={param ? Number(param) : undefined} />;
      break;
    case "history":
      content = <History />;
      break;
    case "settings":
      content = <SettingsPage />;
      break;
    default:
      content = <Overview />;
  }

  return (
    <Ctx.Provider value={ctx}>
      <div className="flex h-full">
        <Sidebar active={page} />
        <main ref={mainRef} className="relative min-w-0 flex-1 overflow-y-auto">
          {syncing && <SyncBar progress={progress} />}
          <div className="mx-auto max-w-[1200px] px-8 py-7">{content}</div>
        </main>
      </div>
    </Ctx.Provider>
  );
}

function Sidebar({ active }: { active: string }) {
  const { status, syncing, startSync, navigate } = useApp();
  const cloud = status?.cloud_sync;
  return (
    <aside className="border-line bg-surface flex w-60 shrink-0 flex-col border-r">
      <div className="flex items-center gap-2.5 px-5 pt-5 pb-6">
        <span className="bg-accent text-accent-ink flex h-8 w-8 items-center justify-center rounded-lg">
          <Icon name="shield" size={18} />
        </span>
        <div className="leading-tight">
          <p className="font-semibold">UpdateGuard</p>
          <p className="text-ink-3 text-xs">Update risk advisor</p>
        </div>
      </div>
      <nav className="flex flex-col gap-0.5 px-3" aria-label="Main">
        {NAV.map((n) => (
          <button
            key={n.key}
            onClick={() => navigate(n.key)}
            aria-current={active === n.key ? "page" : undefined}
            className={cx(
              "flex items-center gap-3 rounded-md px-3 py-2 text-left text-sm transition-colors",
              active === n.key ? "bg-surface-2 text-ink font-medium" : "text-ink-2 hover:text-ink hover:bg-surface-2",
            )}
          >
            <Icon name={n.icon} className={active === n.key ? "text-accent" : ""} />
            {n.label}
          </button>
        ))}
      </nav>
      <div className="border-line mt-auto border-t p-4">
        <div className="mb-3 flex items-start gap-2 text-xs">
          <Icon name={cloud ? "cloud" : "cloudOff"} className={cloud ? "text-accent mt-px" : "text-ink-3 mt-px"} />
          <div className="min-w-0">
            <p className="text-ink font-medium">{cloud ? "Cloud analysis on" : "Cloud analysis off"}</p>
            <p className="text-ink-3">{cloud ? `Last sync ${relTime(status?.last_sync_at)}` : "Nothing leaves this computer"}</p>
          </div>
        </div>
        {cloud ? (
          <Button size="sm" icon="refresh" busy={syncing} onClick={() => void startSync()}>
            {syncing ? "Syncing" : "Sync now"}
          </Button>
        ) : (
          <Button size="sm" icon="settings" onClick={() => navigate("settings")}>
            Review settings
          </Button>
        )}
      </div>
    </aside>
  );
}

function SyncBar({ progress }: { progress: SyncProgress | undefined }) {
  return (
    <div className="border-line bg-surface/95 sticky top-0 z-10 border-b backdrop-blur" role="status" aria-live="polite">
      <div className="bg-surface-2 h-0.5 overflow-hidden">
        <div className="ug-progress-bar bg-accent h-full w-1/3" />
      </div>
      <p className="text-ink-2 px-8 py-2 text-xs">{progress?.message ?? "Syncing"}…</p>
    </div>
  );
}

function BrowserOnly() {
  return (
    <div className="flex h-full items-center justify-center p-8">
      <div className="bg-surface border-line shadow-card max-w-lg rounded-lg border p-8">
        <span className="bg-accent text-accent-ink mb-4 flex h-10 w-10 items-center justify-center rounded-lg">
          <Icon name="shield" size={22} />
        </span>
        <h1 className="text-xl font-semibold">UpdateGuard runs as a desktop app</h1>
        <p className="text-ink-2 mt-2">
          Hardware scanning, the local database and secure backend communication live in the desktop shell. This browser tab has no access to them, so it shows no data rather than sample data.
        </p>
        <p className="text-ink-2 mt-4 text-sm">
          Start it with <code className="bg-surface-2 rounded px-1.5 py-0.5 font-mono text-xs">npm run tauri dev</code> in <code className="bg-surface-2 rounded px-1.5 py-0.5 font-mono text-xs">apps/desktop</code>, or install a packaged build.
        </p>
      </div>
    </div>
  );
}
