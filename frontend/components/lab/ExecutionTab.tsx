"use client";

import { useEffect, useRef, useState } from "react";

import { SERIES, execApi, latestOf, pollJob, type ExecResults, type LabJob } from "@/lib/lab";

import { LineChart, card, h2, type Series } from "./ArmsRaceTab";

const SHORT: Record<string, string> = {
  immediate: "Immediate",
  twap: "TWAP",
  vwap: "VWAP",
  pov: "POV 30%",
  ac2: "AC κT=2",
  ac6: "AC κT=6",
  passive: "Passive",
};
const short = (id: string, label: string) => SHORT[id] ?? label;

function n1(v: number | null | undefined) {
  return v === null || v === undefined ? "–" : v.toFixed(1);
}

/** Mean cost (x) against its spread across markets (y): Almgren–Chriss's trade-off. */
function CostRisk({ r, colors }: { r: ExecResults; colors: Record<string, string> }) {
  const [hover, setHover] = useState<string | null>(null);
  const pts = r.strategies
    .filter((s) => s.shortfall_bps.mean !== null)
    .map((s) => ({
      id: s.id,
      label: s.label,
      x: s.shortfall_bps.mean as number,
      y: s.shortfall_bps.sd ?? 0,
    }));
  const W = 560;
  const H = 300;
  const pad = { l: 48, r: 16, t: 14, b: 36 };
  const xs = pts.map((p) => p.x);
  const ys = pts.map((p) => p.y);
  const x0 = Math.min(0, ...xs);
  const x1 = Math.max(...xs) * 1.15 || 1;
  const y1 = Math.max(...ys) * 1.25 || 1;
  const X = (v: number) => pad.l + ((v - x0) / (x1 - x0)) * (W - pad.l - pad.r);
  const Y = (v: number) => pad.t + (1 - v / y1) * (H - pad.t - pad.b);
  const ticks = (max: number, from = 0) =>
    Array.from({ length: 5 }, (_, i) => from + ((max - from) * i) / 4);
  const placed: { x0: number; x1: number; y: number }[] = [];
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label="Cost against risk">
      {ticks(y1).map((t) => (
        <g key={`y${t}`}>
          <line x1={pad.l} x2={W - pad.r} y1={Y(t)} y2={Y(t)} stroke="#1e2532" />
          <text x={pad.l - 6} y={Y(t) + 3} textAnchor="end" fontSize="10" fill="#5b677c">
            {t.toFixed(0)}
          </text>
        </g>
      ))}
      {ticks(x1, x0).map((t) => (
        <text key={`x${t}`} x={X(t)} y={H - 20} textAnchor="middle" fontSize="10" fill="#5b677c">
          {t.toFixed(0)}
        </text>
      ))}
      <text x={(pad.l + W - pad.r) / 2} y={H - 4} textAnchor="middle" fontSize="11" fill="#8592a6">
        Average cost (implementation shortfall, bps) → cheaper on the left
      </text>
      <text
        transform={`translate(12 ${(pad.t + H - pad.b) / 2}) rotate(-90)`}
        textAnchor="middle"
        fontSize="11"
        fill="#8592a6"
      >
        Risk: spread of cost across markets (bps)
      </text>
      {pts.map((p) => {
        const cx = X(p.x);
        const cy = Y(p.y);
        const text = short(p.id, p.label);
        const w = text.length * 6.2 + 4;
        const boxes = [
          { a: "start", x: cx + 8, y: cy - 9 },
          { a: "end", x: cx - 8, y: cy - 9 },
          { a: "start", x: cx + 8, y: cy + 16 },
          { a: "end", x: cx - 8, y: cy + 16 },
          { a: "start", x: cx + 8, y: cy - 24 },
          { a: "end", x: cx - 8, y: cy - 24 },
        ];
        const hits = (b: { a: string; x: number; y: number }) => {
          const x0 = b.a === "start" ? b.x : b.x - w;
          const x1 = x0 + w;
          if (x1 > W - 4 || x0 < 50) return true;
          const boxHit = placed.some((q) => x0 < q.x1 && x1 > q.x0 && Math.abs(q.y - b.y) < 12);
          const ptHit = pts.some((o) => {
            const ox = X(o.x);
            const oy = Y(o.y);
            return ox > x0 - 6 && ox < x1 + 6 && oy > b.y - 16 && oy < b.y + 6;
          });
          return boxHit || ptHit;
        };
        const pick = boxes.find((b) => !hits(b)) ?? boxes[0];
        const ly = pick.y;
        const anchor = pick.a;
        const lx0 = anchor === "start" ? pick.x : pick.x - w;
        placed.push({ x0: lx0, x1: lx0 + w, y: ly });
        return (
          <g key={p.id} onMouseEnter={() => setHover(p.id)} onMouseLeave={() => setHover(null)}>
            <circle
              cx={cx}
              cy={cy}
              r={hover === p.id ? 8 : 6}
              fill={colors[p.id]}
              stroke="#0b0e14"
              strokeWidth={2}
            />
            <circle cx={cx} cy={cy} r={14} fill="transparent" />
            <text
              x={pick.x}
              y={ly}
              textAnchor={anchor as "start" | "end"}
              fontSize="11"
              fill="#d7dde7"
            >
              {text}
              {hover === p.id ? ` · ${p.x.toFixed(1)} ± ${p.y.toFixed(1)}` : ""}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

export function ExecutionTab() {
  const [all, setAll] = useState<{ id: string; label: string }[]>([]);
  const [chosen, setChosen] = useState<string[]>([]);
  const [results, setResults] = useState<ExecResults | null>(null);
  const [job, setJob] = useState<LabJob | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [side, setSide] = useState<"BUY" | "SELL">("BUY");
  const [qty, setQty] = useState(1500);
  const [horizon, setHorizon] = useState(60);
  const [seeds, setSeeds] = useState(5);
  const [regimes, setRegimes] = useState<string[]>(["normal", "volatile"]);
  const alive = useRef(true);

  useEffect(() => {
    alive.current = true;
    execApi
      .strategies()
      .then((s) => {
        setAll(s);
        setChosen(s.map((x) => x.id));
      })
      .catch((e: Error) => setError(e.message));
    latestOf<ExecResults>("execution")
      .then(setResults)
      .catch(() => undefined);
    return () => {
      alive.current = false;
    };
  }, []);

  const running = job?.status === "running";
  const start = async () => {
    setError(null);
    try {
      const { id } = await execApi.start({
        side,
        total_qty: qty,
        horizon_s: horizon,
        seeds,
        regimes,
        strategies: chosen,
      });
      const done = await pollJob(id, setJob, () => !alive.current);
      if (done.status === "done" && done.results)
        setResults(done.results as unknown as ExecResults);
      if (done.status === "error") setError(done.error);
    } catch (e) {
      if ((e as Error).message !== "cancelled") setError((e as Error).message);
    }
  };

  const colors: Record<string, string> = {};
  (results?.strategies ?? []).forEach((s, i) => (colors[s.id] = SERIES[i % SERIES.length]));
  const best = results
    ? [...results.strategies].sort(
        (a, b) => (a.shortfall_bps.mean ?? 1e9) - (b.shortfall_bps.mean ?? 1e9),
      )[0]
    : null;
  const worst = results
    ? [...results.strategies].sort(
        (a, b) => (b.shortfall_bps.mean ?? -1e9) - (a.shortfall_bps.mean ?? -1e9),
      )[0]
    : null;
  const schedSeries: Series[] = results
    ? results.strategies.map((s) => ({
        id: s.id,
        label: short(s.id, s.label),
        color: colors[s.id],
        values: s.schedule.filter((_, i) => i % 5 === 0),
      }))
    : [];
  const schedLabels = results
    ? results.schedule_seconds.filter((_, i) => i % 5 === 0).map((s) => `${s}s`)
    : [];
  const numIn =
    "w-20 rounded border border-ink-600 bg-ink-850 px-2 py-1 text-right font-mono text-ink-100";

  return (
    <>
      <section className="mt-6 grid grid-cols-1 lg:grid-cols-[1fr_380px] gap-6">
        <div>
          <h1 className="text-3xl font-bold text-ink-100">Execution lab</h1>
          <p className="mt-2 max-w-3xl text-ink-300">
            You have to buy a large block without moving the price against yourself. Trade fast and
            you pay for pushing the market; trade slowly and the price can drift away while you
            wait. The lab works the same parent order with seven algorithms in the same markets, and
            measures each one against the same market{" "}
            <b className="text-ink-100">without you in it</b>, so the difference is your real market
            impact.
          </p>
          <div className="mt-4 grid grid-cols-1 md:grid-cols-2 gap-2">
            {all.map((s) => (
              <label
                key={s.id}
                className={`flex cursor-pointer items-center gap-2 rounded border p-2 text-xs ${
                  chosen.includes(s.id)
                    ? "border-buy/50 bg-buy/5 text-ink-100"
                    : "border-ink-700 text-ink-400"
                }`}
              >
                <input
                  type="checkbox"
                  className="accent-green-500"
                  checked={chosen.includes(s.id)}
                  disabled={running}
                  onChange={(e) =>
                    setChosen((c) =>
                      e.target.checked ? [...c, s.id] : c.filter((x) => x !== s.id),
                    )
                  }
                />
                {s.label}
              </label>
            ))}
          </div>
        </div>
        <div className={card}>
          <h2 className={h2}>The parent order</h2>
          <div className="mt-3 flex gap-1">
            {(["BUY", "SELL"] as const).map((s) => (
              <button
                key={s}
                type="button"
                disabled={running}
                onClick={() => setSide(s)}
                className={`flex-1 rounded py-1 text-xs font-bold ${
                  side === s
                    ? s === "BUY"
                      ? "bg-buy text-ink-950"
                      : "bg-sell text-ink-950"
                    : "bg-ink-800 text-ink-300"
                }`}
              >
                {s}
              </button>
            ))}
          </div>
          {(
            [
              ["Shares", qty, setQty, 100, 9000],
              ["Deadline (s)", horizon, setHorizon, 10, 300],
              ["Seeds per regime", seeds, setSeeds, 1, 30],
            ] as const
          ).map(([label, v, setter, min, max]) => (
            <label key={label} className="mt-2 flex items-center gap-2 text-sm text-ink-200">
              <span className="flex-1">{label}</span>
              <input
                type="number"
                min={min}
                max={max}
                value={v}
                disabled={running}
                onChange={(e) =>
                  setter(Math.max(min, Math.min(max, Number(e.target.value) || min)))
                }
                className={numIn}
              />
            </label>
          ))}
          <div className="mt-2 flex gap-3 text-xs text-ink-200">
            {["calm", "normal", "volatile"].map((r) => (
              <label key={r} className="flex items-center gap-1">
                <input
                  type="checkbox"
                  className="accent-green-500"
                  checked={regimes.includes(r)}
                  disabled={running}
                  onChange={(e) =>
                    setRegimes((c) => (e.target.checked ? [...c, r] : c.filter((x) => x !== r)))
                  }
                />
                {r}
              </label>
            ))}
          </div>
          <p className="mt-2 text-xs text-ink-400">
            The market trades roughly 60 shares a second, so {qty.toLocaleString()} shares in{" "}
            {horizon}s is about {Math.round((qty / horizon / 60) * 100)}% of its volume.{" "}
            {regimes.length * seeds * (chosen.length + 1)} markets, about{" "}
            {Math.max(1, Math.round((regimes.length * seeds * (chosen.length + 1) * 0.35) / 60))}{" "}
            min.
          </p>
          <button
            type="button"
            onClick={start}
            disabled={running || chosen.length === 0 || regimes.length === 0}
            className="mt-3 w-full rounded bg-buy py-2 text-sm font-bold text-ink-950 hover:bg-buy/90 disabled:opacity-40"
          >
            {running ? "Running…" : "Compare strategies"}
          </button>
          {job && (
            <div className="mt-3">
              <div className="h-2 overflow-hidden rounded bg-ink-800">
                <div
                  className={`h-full ${job.status === "error" ? "bg-sell" : "bg-buy"}`}
                  style={{ width: `${Math.round(job.progress * 100)}%` }}
                />
              </div>
              <div className="mt-1 text-xs text-ink-300">
                {job.status === "error"
                  ? job.error
                  : `${job.message} · ${job.elapsed_s.toFixed(0)}s`}
              </div>
            </div>
          )}
          {error && <p className="mt-2 text-xs text-sell">{error}</p>}
        </div>
      </section>

      {results && best && worst && (
        <>
          {results.sample && (
            <p className="mt-6 rounded border border-alert/50 bg-alert/10 p-2 text-sm text-ink-100">
              Showing the example run that ships with the code. Run your own above.
            </p>
          )}
          <p className="mt-6 text-lg text-ink-100">
            Cheapest: <b style={{ color: colors[best.id] }}>{best.label}</b> at{" "}
            {n1(best.shortfall_bps.mean)} bps. Most expensive:{" "}
            <b style={{ color: colors[worst.id] }}>{worst.label}</b> at{" "}
            {n1(worst.shortfall_bps.mean)} bps.{" "}
            <span className="text-sm text-ink-400">
              ({results.config.side} {results.config.total_qty.toLocaleString()} shares in{" "}
              {results.config.horizon_s}s, {results.config.seeds} seeds ×{" "}
              {results.config.regimes.join(" + ")})
            </span>
          </p>
          <section className="mt-4 grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className={card}>
              <h2 className={h2}>Cost against risk</h2>
              <p className="mb-1 mt-1 text-xs text-ink-400">
                Bottom-left is best: cheap on average and predictable. Front-loading cuts the risk
                of the price running away but pays more impact; that is the Almgren–Chriss
                trade-off. Hover a point for numbers.
              </p>
              <CostRisk r={results} colors={colors} />
            </div>
            <div className={card}>
              <h2 className={h2}>How fast each one trades</h2>
              <p className="mb-1 mt-1 text-xs text-ink-400">
                Share of the order done, averaged over markets, from the start of the order to 30 s
                after the deadline.
              </p>
              <LineChart xLabels={schedLabels} series={schedSeries} height={300} />
            </div>
          </section>
          <section className={`${card} mt-4`}>
            <h2 className={h2}>Every strategy</h2>
            <table className="mt-2 w-full text-[12px] tabular-nums">
              <thead className="text-[11px] uppercase text-ink-400">
                <tr>
                  <th className="py-1 text-left font-normal">Strategy</th>
                  <th className="py-1 text-right font-normal">Cost (bps)</th>
                  <th className="py-1 text-right font-normal">Risk (sd)</th>
                  {results.config.regimes.map((r) => (
                    <th key={r} className="py-1 text-right font-normal">
                      Cost · {r}
                    </th>
                  ))}
                  <th className="py-1 text-right font-normal">Impact at deadline</th>
                  <th className="py-1 text-right font-normal">Impact +30s</th>
                  <th className="py-1 text-right font-normal">Share of volume</th>
                  <th className="py-1 text-right font-normal">Done in</th>
                </tr>
              </thead>
              <tbody>
                {results.strategies.map((s) => (
                  <tr key={s.id} className="border-t border-ink-800 text-ink-100">
                    <td className="py-1.5">
                      <span style={{ color: colors[s.id] }}>■</span> {s.label}
                    </td>
                    <td className="py-1.5 text-right font-mono">
                      {n1(s.shortfall_bps.mean)}
                      {s.shortfall_bps.ci && (
                        <div className="text-[10px] text-ink-500">
                          [{n1(s.shortfall_bps.ci[0])}, {n1(s.shortfall_bps.ci[1])}]
                        </div>
                      )}
                    </td>
                    <td className="py-1.5 text-right font-mono">{n1(s.shortfall_bps.sd)}</td>
                    {results.config.regimes.map((r) => (
                      <td key={r} className="py-1.5 text-right font-mono">
                        {n1(s.shortfall_by_regime[r]?.mean)}
                      </td>
                    ))}
                    <td className="py-1.5 text-right font-mono">{n1(s.impact_end_bps.mean)}</td>
                    <td className="py-1.5 text-right font-mono">{n1(s.impact_after_bps.mean)}</td>
                    <td className="py-1.5 text-right font-mono">
                      {s.participation.mean === null
                        ? "–"
                        : `${(s.participation.mean * 100).toFixed(0)}%`}
                    </td>
                    <td className="py-1.5 text-right font-mono">
                      {s.time_to_finish_s.mean === null
                        ? "–"
                        : `${s.time_to_finish_s.mean.toFixed(0)}s`}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="mt-2 text-[11px] text-ink-400">
              Impact = how much higher (for a buy) the price is than in the identical market without
              you, in basis points of the arrival price. Market volatility in these runs:{" "}
              {(results.market.sigma_per_s * 100).toFixed(2)} cents per √s; volume{" "}
              {results.market.volume_per_s.toFixed(0)} shares/s.
            </p>
          </section>
          <section className={`${card} mt-4`}>
            <h2 className={h2}>How to read this</h2>
            <ul className="mt-2 list-disc space-y-1 pl-5 text-[12px] text-ink-300">
              {results.notes.map((n) => (
                <li key={n}>{n}</li>
              ))}
              <li>
                {results.created_wall} · {results.elapsed_s.toFixed(0)}s
              </li>
            </ul>
          </section>
        </>
      )}
    </>
  );
}
