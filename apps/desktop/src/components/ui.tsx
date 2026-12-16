import type { ReactNode } from "react";
import { api, CommandError } from "../lib/api";
import { REC_LABEL, relTime } from "../lib/format";
import type { Recommendation, RiskLevel } from "../lib/types";
import { Icon, type IconName } from "./Icon";

export function cx(...c: (string | false | null | undefined)[]) {
  return c.filter(Boolean).join(" ");
}

const REC_STYLE: Record<Recommendation, { cls: string; icon: IconName }> = {
  INSTALL: { cls: "text-install bg-install-bg border-install/40", icon: "check" },
  CONDITIONAL: { cls: "text-unknown bg-unknown-bg border-unknown/50 border-dashed", icon: "help" },
  POSTPONE: { cls: "text-postpone bg-postpone-bg border-postpone/40", icon: "clock" },
  AVOID: { cls: "text-avoid bg-avoid-bg border-avoid/50", icon: "stop" },
  INSUFFICIENT_DATA: { cls: "text-unknown bg-unknown-bg border-unknown/50 border-dashed", icon: "help" },
};

export function RecBadge({ rec, large = false }: { rec: Recommendation | null | undefined; large?: boolean }) {
  if (!rec) return <span className="text-ink-3 text-xs">Not assessed</span>;
  const s = REC_STYLE[rec];
  return (
    <span className={cx("inline-flex items-center gap-1.5 rounded-md border font-medium whitespace-nowrap", s.cls, large ? "px-3 py-1.5 text-sm" : "px-2 py-0.5 text-xs")}>
      <Icon name={s.icon} size={large ? 16 : 13} />
      {REC_LABEL[rec]}
    </span>
  );
}

export const LEVEL_COLOR: Record<RiskLevel, string> = {
  low: "var(--install)",
  moderate: "var(--postpone)",
  high: "var(--avoid)",
  critical: "var(--avoid)",
  unknown: "var(--unknown)",
};

export function riskColor(score: number, level?: RiskLevel | string | null) {
  if (level === "unknown") return "var(--unknown)";
  if (score >= 50) return "var(--avoid)";
  if (score >= 25) return "var(--postpone)";
  return "var(--install)";
}

/** Horizontal bar for a 0–100 score. Confidence uses accent; urgency uses postpone tones; risk uses its band. */
export function ScoreBar({
  label,
  value,
  kind,
  hint,
  level,
}: {
  label: string;
  value: number;
  kind: "risk" | "confidence" | "urgency";
  hint?: string;
  level?: RiskLevel | string | null;
}) {
  const color = kind === "confidence" ? "var(--accent)" : kind === "urgency" ? LEVEL_COLOR[(level as RiskLevel) || "moderate"] || "var(--postpone)" : riskColor(value, level);
  const unknown = level === "unknown";
  return (
    <div className="min-w-0">
      <div className="flex items-baseline justify-between gap-3">
        <span className="text-ink-2 text-xs">
          {label}
          {level && <span className="text-ink-3"> · {String(level).toUpperCase()}</span>}
        </span>
        <span className="tabular text-sm font-semibold" style={{ color }}>
          {unknown ? "unknown" : value.toFixed(0)}
          {!unknown && <span className="text-ink-3 text-xs font-normal">/100</span>}
        </span>
      </div>
      <div className="bg-surface-2 mt-1 h-1.5 overflow-hidden rounded-full" role="meter" aria-valuenow={unknown ? 0 : value} aria-valuemin={0} aria-valuemax={100} aria-label={label}>
        <div
          className={cx("h-full rounded-full", unknown && "opacity-40")}
          style={{ width: unknown ? "100%" : `${Math.max(2, Math.min(100, value))}%`, background: color, ...(unknown ? { backgroundImage: "repeating-linear-gradient(90deg, transparent, transparent 4px, rgba(0,0,0,.08) 4px, rgba(0,0,0,.08) 8px)" } : {}) }}
        />
      </div>
      {hint && <p className="text-ink-3 mt-1 text-xs">{hint}</p>}
    </div>
  );
}

export function MiniScore({ value, kind, level }: { value: number; kind: "risk" | "confidence" | "urgency"; level?: RiskLevel | string | null }) {
  const color = kind === "confidence" ? "var(--accent)" : kind === "urgency" ? "var(--postpone)" : riskColor(value, level);
  if (level === "unknown") {
    return <span className="tabular text-ink-3 text-xs">unknown</span>;
  }
  return (
    <span className="inline-flex items-center gap-2">
      <span className="bg-surface-2 h-1.5 w-12 overflow-hidden rounded-full">
        <span className="block h-full rounded-full" style={{ width: `${Math.max(3, value)}%`, background: color }} />
      </span>
      <span className="tabular text-ink-2 w-7 text-right text-xs">{value.toFixed(0)}</span>
    </span>
  );
}

type ButtonProps = {
  children: ReactNode;
  onClick?: () => void;
  variant?: "primary" | "secondary" | "ghost" | "danger";
  icon?: IconName;
  disabled?: boolean;
  busy?: boolean;
  size?: "sm" | "md";
  type?: "button" | "submit";
  title?: string;
};

export function Button({ children, onClick, variant = "secondary", icon, disabled, busy, size = "md", type = "button", title }: ButtonProps) {
  const base = "inline-flex items-center justify-center gap-2 rounded-md font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
  const sizes = size === "sm" ? "h-7 px-2.5 text-xs" : "h-9 px-3.5 text-sm";
  const variants = {
    primary: "bg-accent text-accent-ink hover:brightness-110",
    secondary: "border border-line bg-surface text-ink hover:bg-surface-2 hover:border-line-strong",
    ghost: "text-ink-2 hover:text-ink hover:bg-surface-2",
    danger: "border border-avoid/50 text-avoid hover:bg-avoid-bg",
  }[variant];
  return (
    <button type={type} onClick={onClick} disabled={disabled || busy} className={cx(base, sizes, variants)} title={title}>
      {busy ? <Spinner /> : icon ? <Icon name={icon} size={size === "sm" ? 14 : 16} /> : null}
      {children}
    </button>
  );
}

export function Spinner({ size = 14 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" className="animate-spin motion-reduce:animate-none" aria-label="Loading">
      <circle cx="12" cy="12" r="9" fill="none" stroke="currentColor" strokeOpacity="0.25" strokeWidth="3" />
      <path d="M21 12a9 9 0 0 0-9-9" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
    </svg>
  );
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0">
        <h1 className="text-[22px] font-semibold tracking-tight text-balance">{title}</h1>
        {subtitle && <div className="text-ink-2 mt-1 text-sm">{subtitle}</div>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </header>
  );
}

export function Section({ title, description, actions, children, className }: { title?: string; description?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={cx("bg-surface border-line shadow-card rounded-lg border", className)}>
      {(title || actions) && (
        <div className="border-line flex flex-wrap items-start justify-between gap-3 border-b px-5 py-3.5">
          <div className="min-w-0">
            {title && <h2 className="text-[15px] font-semibold">{title}</h2>}
            {description && <p className="text-ink-3 mt-0.5 text-xs">{description}</p>}
          </div>
          {actions && <div className="flex items-center gap-2">{actions}</div>}
        </div>
      )}
      <div className="p-5">{children}</div>
    </section>
  );
}

export function EmptyState({ icon = "info", title, children, action }: { icon?: IconName; title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center px-6 py-10 text-center">
      <span className="bg-surface-2 text-ink-2 mb-3 flex h-10 w-10 items-center justify-center rounded-full">
        <Icon name={icon} size={20} />
      </span>
      <p className="font-medium">{title}</p>
      {children && <div className="text-ink-2 mt-1 max-w-[52ch] text-sm">{children}</div>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

const ERROR_HELP: Record<string, string> = {
  cloud_disabled: "Cloud analysis is off. Turn it on in Settings to fetch assessments.",
  not_registered: "This device has not been analysed yet. Run a sync from the Overview page.",
  not_cached: "Nothing has been downloaded for this view yet.",
  network: "Check that the analysis service is running and reachable, then try again.",
  no_runtime: "Start the app with `npm run tauri dev` or install a desktop build.",
};

export function ErrorNote({ error, onRetry }: { error: CommandError; onRetry?: () => void }) {
  return (
    <div className="border-avoid/40 bg-avoid-bg flex items-start gap-3 rounded-lg border px-4 py-3 text-sm" role="alert">
      <Icon name="alert" className="text-avoid mt-0.5" />
      <div className="min-w-0 flex-1">
        <p className="text-ink font-medium">{error.message}</p>
        {ERROR_HELP[error.code] && <p className="text-ink-2 mt-0.5">{ERROR_HELP[error.code]}</p>}
      </div>
      {onRetry && (
        <Button size="sm" onClick={onRetry} icon="refresh">
          Retry
        </Button>
      )}
    </div>
  );
}

export function StaleNote({ fetchedAt, reason }: { fetchedAt: string; reason: string | null }) {
  if (!reason) return null;
  return (
    <div className="border-postpone/40 bg-postpone-bg text-ink mb-4 flex items-start gap-2 rounded-lg border px-4 py-2.5 text-sm">
      <Icon name="clock" className="text-postpone mt-0.5" />
      <span>
        Showing results downloaded {relTime(fetchedAt)}. <span className="text-ink-2">{reason}</span>
      </span>
    </div>
  );
}

export function Loading({ label = "Loading" }: { label?: string }) {
  return (
    <div className="text-ink-2 flex items-center gap-2 px-1 py-8 text-sm">
      <Spinner /> {label}…
    </div>
  );
}

export function KV({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[minmax(120px,max-content)_1fr] gap-x-6 gap-y-2 text-sm">
      {rows.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-ink-3">{k}</dt>
          <dd className="min-w-0 break-words">{v ?? <span className="text-ink-3">Not detected</span>}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Tag({ children, tone = "neutral", title }: { children: ReactNode; tone?: "neutral" | "install" | "postpone" | "avoid" | "unknown" | "accent"; title?: string }) {
  const t = {
    neutral: "border-line text-ink-2 bg-surface-2",
    install: "border-install/40 text-install bg-install-bg",
    postpone: "border-postpone/40 text-postpone bg-postpone-bg",
    avoid: "border-avoid/40 text-avoid bg-avoid-bg",
    unknown: "border-unknown/40 text-unknown bg-unknown-bg",
    accent: "border-accent/40 text-accent bg-surface-2",
  }[tone];
  return (
    <span title={title} className={cx("inline-flex items-center rounded border px-1.5 py-px text-[11px] font-medium whitespace-nowrap", t)}>
      {children}
    </span>
  );
}

export function severityTone(sev: string | null | undefined): "avoid" | "postpone" | "neutral" {
  if (sev === "critical" || sev === "high") return "avoid";
  if (sev === "medium") return "postpone";
  return "neutral";
}

export function statusTone(status: string): "install" | "postpone" | "avoid" | "unknown" | "neutral" {
  if (status === "confirmed_fixed") return "install";
  if (status === "partially_fixed" || status === "under_investigation") return "postpone";
  if (status === "unresolved") return "avoid";
  return "unknown";
}

function isSafeExternalHref(href: string): boolean {
  if (href === "ms-settings:windowsupdate") return true;
  try {
    const u = new URL(href);
    if (u.username || u.password) return false;
    if (u.protocol === "https:") return true;
    if (u.protocol === "http:" && (u.hostname === "localhost" || u.hostname === "127.0.0.1")) return true;
    return false;
  } catch {
    return false;
  }
}

/** Opens a link in the system browser via the desktop shell. */
export function ExtLink({ href, children, className }: { href: string; children: ReactNode; className?: string }) {
  return (
    <a
      href={isSafeExternalHref(href) ? href : undefined}
      onClick={(e) => {
        e.preventDefault();
        if (!isSafeExternalHref(href)) return;
        void api.open(href);
      }}
      className={cx("text-accent inline-flex items-center gap-1 hover:underline", className)}
    >
      {children}
      <Icon name="external" size={12} />
    </a>
  );
}

export function Toggle({ checked, onChange, label, description, disabled }: { checked: boolean; onChange: (v: boolean) => void; label: string; description?: ReactNode; disabled?: boolean }) {
  return (
    <label className={cx("flex items-start justify-between gap-6 py-2.5", disabled ? "opacity-60" : "cursor-pointer")}>
      <span className="min-w-0">
        <span className="block text-sm font-medium">{label}</span>
        {description && <span className="text-ink-3 mt-0.5 block text-xs">{description}</span>}
      </span>
      <span className="relative mt-0.5 inline-flex shrink-0">
        <input type="checkbox" className="peer sr-only" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} />
        <span className="bg-line-strong peer-checked:bg-accent peer-focus-visible:outline-accent h-5 w-9 rounded-full transition-colors peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2" />
        <span className="bg-surface absolute top-0.5 left-0.5 h-4 w-4 rounded-full shadow transition-transform peer-checked:translate-x-4" />
      </span>
    </label>
  );
}
