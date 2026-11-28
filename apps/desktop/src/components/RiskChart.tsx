import { useEffect, useMemo, useRef, useState } from "react";
import { dateTime, parseTime } from "../lib/format";

export interface ChartSeries {
  label: string;
  points: { t: string; risk: number; confidence: number }[];
}

const PALETTE = ["var(--accent)", "oklch(0.72 0.14 300)", "oklch(0.78 0.13 80)", "oklch(0.72 0.15 25)", "oklch(0.75 0.12 220)", "oklch(0.78 0.14 140)"];
const BANDS = [
  { from: 75, to: 100, color: "var(--avoid)", label: "Critical" },
  { from: 50, to: 75, color: "var(--avoid)", label: "High" },
  { from: 25, to: 50, color: "var(--postpone)", label: "Moderate" },
  { from: 0, to: 25, color: "var(--install)", label: "Low" },
];

/**
 * Risk over time. With one series, confidence is drawn as a dashed line; with several,
 * each update gets its own colour and only risk is drawn.
 */
export function RiskChart({ series, height = 240 }: { series: ChartSeries[]; height?: number }) {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(640);
  const [hover, setHover] = useState<{ x: number; y: number; s: number; i: number } | null>(null);

  useEffect(() => {
    if (!ref.current) return;
    const ro = new ResizeObserver(([e]) => setWidth(Math.max(280, e.contentRect.width)));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);

  const pad = { l: 36, r: 16, t: 10, b: 26 };
  const single = series.length === 1;
  const { t0, t1 } = useMemo(() => {
    const ts = series.flatMap((s) => s.points.map((p) => parseTime(p.t).getTime()));
    const min = Math.min(...ts);
    const max = Math.max(...ts);
    return { t0: min, t1: max === min ? min + 3600_000 : max };
  }, [series]);

  const iw = width - pad.l - pad.r;
  const ih = height - pad.t - pad.b;
  const x = (t: string) => pad.l + ((parseTime(t).getTime() - t0) / (t1 - t0)) * iw;
  const y = (v: number) => pad.t + (1 - v / 100) * ih;
  const path = (pts: { t: string; v: number }[]) => pts.map((p, i) => `${i ? "L" : "M"}${x(p.t).toFixed(1)},${y(p.v).toFixed(1)}`).join("");

  const ticks = useMemo(() => {
    const n = Math.min(5, Math.max(2, Math.floor(iw / 140)));
    return Array.from({ length: n }, (_, i) => t0 + ((t1 - t0) * i) / (n - 1));
  }, [t0, t1, iw]);

  const onMove = (e: React.MouseEvent<SVGSVGElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const mx = e.clientX - rect.left;
    const my = e.clientY - rect.top;
    let best: { d: number; s: number; i: number } | null = null;
    series.forEach((s, si) =>
      s.points.forEach((p, i) => {
        const d = Math.hypot(x(p.t) - mx, y(p.risk) - my);
        if (!best || d < best.d) best = { d, s: si, i };
      }),
    );
    const b = best as { d: number; s: number; i: number } | null;
    setHover(b && b.d < 40 ? { x: mx, y: my, s: b.s, i: b.i } : null);
  };

  const hp = hover ? series[hover.s].points[hover.i] : null;

  return (
    <div ref={ref} className="relative w-full">
      <svg width={width} height={height} onMouseMove={onMove} onMouseLeave={() => setHover(null)} role="img" aria-label="Risk score over time">
        {BANDS.map((b) => (
          <g key={b.label}>
            <rect x={pad.l} y={y(b.to)} width={iw} height={y(b.from) - y(b.to)} fill={b.color} opacity={0.06} />
            <text x={pad.l - 6} y={y(b.from) - 3} textAnchor="end" fontSize="10" fill="var(--ink-3)">
              {b.from}
            </text>
          </g>
        ))}
        <line x1={pad.l} x2={pad.l + iw} y1={y(0)} y2={y(0)} stroke="var(--line)" />
        {ticks.map((t) => (
          <text key={t} x={pad.l + ((t - t0) / (t1 - t0)) * iw} y={height - 8} textAnchor="middle" fontSize="10" fill="var(--ink-3)">
            {new Date(t).toLocaleDateString(undefined, { month: "short", day: "numeric" })}
          </text>
        ))}
        {series.map((s, si) => {
          const color = single ? "var(--ink)" : PALETTE[si % PALETTE.length];
          return (
            <g key={s.label}>
              {single && <path d={path(s.points.map((p) => ({ t: p.t, v: p.confidence })))} fill="none" stroke="var(--accent)" strokeWidth={1.5} strokeDasharray="4 4" />}
              <path d={path(s.points.map((p) => ({ t: p.t, v: p.risk })))} fill="none" stroke={color} strokeWidth={2} strokeLinejoin="round" />
              {s.points.map((p, i) => (
                <circle key={i} cx={x(p.t)} cy={y(p.risk)} r={hover && hover.s === si && hover.i === i ? 4.5 : 3} fill="var(--surface)" stroke={color} strokeWidth={2} />
              ))}
            </g>
          );
        })}
      </svg>
      {hp && hover && (
        <div
          className="bg-surface border-line shadow-card pointer-events-none absolute z-10 rounded-md border px-3 py-2 text-xs"
          style={{ left: Math.min(hover.x + 12, width - 200), top: Math.max(0, hover.y - 60) }}
        >
          <p className="font-medium">{series[hover.s].label}</p>
          <p className="text-ink-3">{dateTime(hp.t)}</p>
          <p className="tabular mt-1">
            Risk {hp.risk.toFixed(0)} · Confidence {hp.confidence.toFixed(0)}
          </p>
        </div>
      )}
      <div className="text-ink-2 mt-2 flex flex-wrap gap-x-5 gap-y-1 text-xs">
        {single ? (
          <>
            <Legend color="var(--ink)" label="Risk" />
            <Legend color="var(--accent)" label="Confidence" dashed />
          </>
        ) : (
          series.map((s, i) => <Legend key={s.label} color={PALETTE[i % PALETTE.length]} label={s.label} />)
        )}
      </div>
    </div>
  );
}

function Legend({ color, label, dashed }: { color: string; label: string; dashed?: boolean }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <svg width="18" height="6" aria-hidden="true">
        <line x1="0" x2="18" y1="3" y2="3" stroke={color} strokeWidth="2" strokeDasharray={dashed ? "4 3" : undefined} />
      </svg>
      {label}
    </span>
  );
}
