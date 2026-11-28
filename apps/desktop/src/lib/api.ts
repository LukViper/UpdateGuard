import { invoke } from "@tauri-apps/api/core";
import { listen, type UnlistenFn } from "@tauri-apps/api/event";
import type {
  AppStatus,
  Fetched,
  LatestScan,
  NetworkEntry,
  NotificationPrefs,
  ScanResult,
  ScanSummary,
  Settings,
  StoredChange,
  SyncReport,
} from "./types";

const inTauri = typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
/** Development only: `cargo run -p ug-client --example devbridge` serves the same commands over localhost. */
const devBridge: string | undefined = import.meta.env.DEV ? import.meta.env.VITE_UG_DEV_BRIDGE : undefined;

/** True inside the Tauri shell (or the dev bridge). A plain browser has no access to the local scanner or store. */
export const isDesktop = inTauri || Boolean(devBridge);
export const hasEvents = inTauri;

export class CommandError extends Error {
  code: string;
  constructor(code: string, message: string) {
    super(message);
    this.code = code;
  }
}

async function call<T>(cmd: string, args?: Record<string, unknown>): Promise<T> {
  if (!isDesktop) throw new CommandError("no_runtime", "The UpdateGuard desktop runtime is not available in a plain browser.");
  if (!inTauri && devBridge) {
    let r: Response;
    try {
      r = await fetch(`${devBridge}/invoke/${cmd}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(args ?? {}) });
    } catch (e) {
      throw new CommandError("internal", `dev bridge unreachable: ${String(e)}`);
    }
    const j = await r.json();
    if (!r.ok) throw new CommandError(j.code ?? "internal", j.message ?? "error");
    return j as T;
  }
  try {
    return await invoke<T>(cmd, args);
  } catch (e) {
    if (e && typeof e === "object" && "code" in e && "message" in e) {
      const err = e as { code: string; message: string };
      throw new CommandError(err.code, err.message);
    }
    throw new CommandError("internal", String(e));
  }
}

type Query = Record<string, string | number | boolean | undefined | null>;

function stringify(q?: Query): Record<string, string> | undefined {
  if (!q) return undefined;
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(q)) if (v !== undefined && v !== null && v !== "") out[k] = String(v);
  return out;
}

export const api = {
  status: () => call<AppStatus>("get_status"),
  scan: () => call<ScanResult>("run_scan"),
  latestScan: () => call<LatestScan | null>("get_latest_scan"),
  scans: (limit = 50) => call<ScanSummary[]>("list_scans", { limit }),
  changes: (limit = 100) => call<StoredChange[]>("list_changes", { limit }),
  uploadPreview: () => call<{ endpoint: string; platform: string; app_version: string; profile: Record<string, unknown>; never_sent: string[] }>("upload_preview"),
  settings: () => call<Settings>("get_settings"),
  saveSettings: (settings: Settings) => call<Settings>("save_settings", { settings }),
  sync: (force = false) => call<SyncReport>("sync_now", { force }),
  device: <T>(sub: string, query?: Query, refresh = false) => call<Fetched<T>>("device_get", { sub, queryParams: stringify(query), refresh }),
  global: <T>(path: string, query?: Query, refresh = false) => call<Fetched<T>>("api_get", { path, queryParams: stringify(query), refresh }),
  mark: (id: number, mark: string | null, note?: string | null) => call<{ queued: boolean; value: unknown }>("mark_update", { id, mark, note: note ?? null }),
  savePrefs: (prefs: NotificationPrefs) => call<NotificationPrefs>("save_notification_prefs", { prefs }),
  networkLog: (limit = 300) => call<NetworkEntry[]>("network_log", { limit }),
  clearNetworkLog: () => call<void>("clear_network_log"),
  forgetDevice: (localOnly: boolean) => call<void>("forget_device", { localOnly }),
  open: (url: string) => call<void>("open_external", { url }),
};

export function onEvent<T>(name: string, cb: (payload: T) => void): Promise<UnlistenFn> {
  if (!inTauri) return Promise.resolve(() => {});
  return listen<T>(name, (e) => cb(e.payload));
}
