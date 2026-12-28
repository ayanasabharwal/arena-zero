"use client";

import type { LabJob } from "@/lib/lab";

/** Progress bar and status line for a running (or failed) lab job. */
export function JobProgress({ job, error }: { job: LabJob | null; error: string | null }) {
  return (
    <>
      {job && (
        <div className="mt-3">
          <div className="h-2 overflow-hidden rounded bg-ink-800">
            <div
              className={`h-full ${job.status === "error" ? "bg-sell" : "bg-buy"}`}
              style={{ width: `${Math.round(job.progress * 100)}%` }}
            />
          </div>
          <div className="mt-1 text-xs text-ink-300">
            {job.status === "error" ? job.error : `${job.message} · ${job.elapsed_s.toFixed(0)}s`}
          </div>
        </div>
      )}
      {error && <p className="mt-2 text-xs text-sell">{error}</p>}
    </>
  );
}

export interface BarStat {
  mean: number | null;
  ci: [number, number] | null;
}

/** Horizontal paired bars: one row per item, two bars (A, B) with optional 95% intervals. */
export function PairBars({
  rows,
  labels,
  colors,
  format = (v: number) => v.toFixed(1),
}: {
  rows: { label: string; a: BarStat; b?: BarStat }[];
  labels: [string, string] | [string];
  colors: [string, string] | [string];
  format?: (v: number) => string;
}) {
  const vals = rows.flatMap((r) => [
    r.a.mean ?? 0,
    r.b?.mean ?? 0,
    ...(r.a.ci ?? []),
    ...(r.b?.ci ?? []),
  ]);
  const pairs = labels.length;
  const lo = Math.min(0, ...vals);
  const hi = Math.max(0, ...vals) || 1;
  const W = 560;
  const left = 170;
  const barH = 14;
  const groupH = barH * pairs + 14;
  const H = rows.length * groupH + 34;
  const X = (v: number) => left + ((v - lo) / (hi - lo || 1)) * (W - left - 70);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img">
      <line x1={X(0)} x2={X(0)} y1={0} y2={H - 30} stroke="#3a4558" />
      {rows.map((r, i) => {
        const y0 = i * groupH + 4;
        return (
          <g key={r.label}>
            <text x={0} y={y0 + (pairs === 2 ? barH + 4 : 11)} fontSize="11" fill="#b4bfcf">
              {r.label}
            </text>
            {(pairs === 2 && r.b ? [r.a, r.b] : [r.a]).map((s, j) => {
              const v = s.mean ?? 0;
              const y = y0 + j * (barH + 2);
              const x = Math.min(X(0), X(v));
              const w = Math.max(2, Math.abs(X(v) - X(0)));
              const end = Math.max(X(0), X(v), s.ci ? X(s.ci[1]) : 0);
              return (
                <g key={j}>
                  <rect x={x} y={y} width={w} height={barH} rx={3} fill={colors[j]}>
                    <title>
                      {labels[j]}: {format(v)}
                      {s.ci ? ` [${format(s.ci[0])}, ${format(s.ci[1])}]` : ""}
                    </title>
                  </rect>
                  {s.ci && (
                    <line
                      x1={X(s.ci[0])}
                      x2={X(s.ci[1])}
                      y1={y + barH / 2}
                      y2={y + barH / 2}
                      stroke="#e6ebf2"
                      opacity={0.6}
                    />
                  )}
                  <text x={end + 5} y={y + 11} fontSize="10" fill="#d7dde7">
                    {format(v)}
                  </text>
                </g>
              );
            })}
          </g>
        );
      })}
      {labels.map((l, j) => (
        <g key={l} transform={`translate(${left + j * 160}, ${H - 14})`}>
          <rect width={10} height={10} rx={2} fill={colors[j]} />
          <text x={15} y={9} fontSize="10" fill="#b4bfcf">
            {l}
          </text>
        </g>
      ))}
    </svg>
  );
}
