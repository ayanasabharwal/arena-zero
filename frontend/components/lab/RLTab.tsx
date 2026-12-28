"use client";

import { useEffect, useRef, useState } from "react";

import { SERIES, latestOf, pollJob, rlApi, type LabJob, type RLResults } from "@/lib/lab";

import { LineChart, card, h2 } from "./ArmsRaceTab";

const ORDER = ["rl", "rule", "ai", "random"];
const INV = ["short 150+", "short 50-150", "near flat", "long 50-150", "long 150+"];
const BOOK = ["more selling", "balanced", "more buying"];

function movingAverage(v: number[], k: number): number[] {
  return v.map((_, i) => {
    const seg = v.slice(Math.max(0, i - k + 1), i + 1);
    return seg.reduce((a, b) => a + b, 0) / seg.length;
  });
}

/** Grouped horizontal bars: one group per contender, one bar per test regime. */
function PnlBars({ r }: { r: RLResults }) {
  const regimes = r.config.test_regimes;
  const keys = ORDER.filter((k) => r.test.contenders[k]);
  const vals = keys.flatMap((k) =>
    regimes.map((g) => r.test.contenders[k].by_regime[g]?.pnl?.mean ?? 0),
  );
  const lo = Math.min(0, ...vals);
  const hi = Math.max(0, ...vals) || 1;
  const W = 560;
  const rowH = 18;
  const groupH = regimes.length * (rowH + 2) + 14;
  const H = keys.length * groupH + 24;
  const left = 200;
  const ciHi = Math.max(
    0,
    ...keys.flatMap((k) =>
      regimes.map((g) => r.test.contenders[k].by_regime[g]?.pnl?.ci?.[1] ?? 0),
    ),
  );
  const X = (v: number) => left + ((v - lo) / (Math.max(hi, ciHi) - lo)) * (W - left - 90);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label="Test P&L by contender">
      <line x1={X(0)} x2={X(0)} y1={0} y2={H - 20} stroke="#3a4558" />
      {keys.map((k, gi) => {
        const c = r.test.contenders[k];
        const y0 = gi * groupH + 6;
        return (
          <g key={k}>
            <text
              x={0}
              y={y0 + 12}
              fontSize="11"
              fill={k === "rl" ? "#e6ebf2" : "#b4bfcf"}
              fontWeight={k === "rl" ? 700 : 400}
            >
              {c.label}
            </text>
            {regimes.map((g, ri) => {
              const st = c.by_regime[g]?.pnl;
              const v = st?.mean ?? 0;
              const y = y0 + ri * (rowH + 2);
              const x = Math.min(X(0), X(v));
              const w = Math.max(2, Math.abs(X(v) - X(0)));
              return (
                <g key={g}>
                  <rect x={x} y={y} width={w} height={rowH} rx={3} fill={SERIES[ri]} />
                  {st?.ci && (
                    <line
                      x1={X(st.ci[0])}
                      x2={X(st.ci[1])}
                      y1={y + rowH / 2}
                      y2={y + rowH / 2}
                      stroke="#e6ebf2"
                      strokeWidth={1}
                      opacity={0.6}
                    />
                  )}
                  <text
                    x={Math.max(X(0), X(v), st?.ci ? X(st.ci[1]) : 0) + 6}
                    y={y + 13}
                    fontSize="10"
                    fill="#d7dde7"
                  >
                    {v.toFixed(1)} · {g}
                  </text>
                </g>
              );
            })}
          </g>
        );
      })}
      <text x={left} y={H - 4} fontSize="10" fill="#5b677c">
        Mean P&L on unseen markets (line: 95% interval)
      </text>
    </svg>
  );
}

export function RLTab() {
  const [results, setResults] = useState<RLResults | null>(null);
  const [job, setJob] = useState<LabJob | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [episodes, setEpisodes] = useState(160);
  const [regime, setRegime] = useState("normal");
  const [seeds, setSeeds] = useState(6);
  const alive = useRef(true);

  useEffect(() => {
    alive.current = true;
    latestOf<RLResults>("rl")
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
      const { id } = await rlApi.start({ episodes, train_regime: regime, test_seeds: seeds });
      const done = await pollJob(id, setJob, () => !alive.current);
      if (done.status === "done" && done.results) setResults(done.results as RLResults);
      if (done.status === "error") setError(done.error);
    } catch (e) {
      if ((e as Error).message !== "cancelled") setError((e as Error).message);
    }
  };

  const curve = results?.curve ?? [];
  const step = Math.max(1, Math.round(curve.length / 40));
  const ma = movingAverage(
    curve.map((c) => c.reward),
    10,
  );
  const idx = curve.map((_, i) => i).filter((i) => i % step === 0 || i === curve.length - 1);
  // most common best action per (inventory, book) cell
  const cells: Record<string, Record<string, number>> = {};
  for (const p of results?.policy ?? []) {
    const k = `${p.inventory}|${p.book}`;
    cells[k] = cells[k] ?? {};
    cells[k][p.action] = (cells[k][p.action] ?? 0) + 1;
  }
  const top = (k: string) => {
    const c = cells[k];
    if (!c) return "–";
    return Object.entries(c).sort((a, b) => b[1] - a[1])[0][0];
  };
  const numIn =
    "w-20 rounded border border-ink-600 bg-ink-850 px-2 py-1 text-right font-mono text-ink-100";

  return (
    <>
      <section className="mt-6 grid grid-cols-1 lg:grid-cols-[1fr_380px] gap-6">
        <div>
          <h1 className="text-3xl font-bold text-ink-100">RL market maker</h1>
          <p className="mt-2 max-w-3xl text-ink-300">
            A market maker that is never told how to quote. Every second it sees its inventory, the
            spread, which side of the book is heavier and which way the price has moved, picks one
            of six ways to quote, and learns from the profit it makes minus a charge for holding
            inventory. After training it is frozen and tested on markets it has never seen,
            including a regime it never trained in, next to the rule-based and AI market makers.
          </p>
          <p className="mt-2 text-sm text-ink-400">
            Method: tabular Q-learning (135 states × 6 actions), small enough to train in about a
            minute without a deep-learning library. PPO and DQN would need one and are not included.
          </p>
        </div>
        <div className={card}>
          <h2 className={h2}>Train and test</h2>
          <label className="mt-3 flex items-center gap-2 text-sm text-ink-200">
            <span className="flex-1">Training episodes (60 s each)</span>
            <input
              type="number"
              min={10}
              max={2000}
              value={episodes}
              disabled={running}
              className={numIn}
              onChange={(e) =>
                setEpisodes(Math.max(10, Math.min(2000, Number(e.target.value) || 10)))
              }
            />
          </label>
          <label className="mt-2 flex items-center gap-2 text-sm text-ink-200">
            <span className="flex-1">Train in</span>
            <select
              value={regime}
              disabled={running}
              onChange={(e) => setRegime(e.target.value)}
              className="rounded border border-ink-600 bg-ink-850 px-2 py-1 text-ink-100"
            >
              {["calm", "normal", "volatile"].map((r) => (
                <option key={r}>{r}</option>
              ))}
            </select>
          </label>
          <label className="mt-2 flex items-center gap-2 text-sm text-ink-200">
            <span className="flex-1">Test markets per regime</span>
            <input
              type="number"
              min={1}
              max={30}
              value={seeds}
              disabled={running}
              className={numIn}
              onChange={(e) => setSeeds(Math.max(1, Math.min(30, Number(e.target.value) || 1)))}
            />
          </label>
          <p className="mt-2 text-xs text-ink-400">
            About {Math.max(1, Math.round((episodes * 0.33 + seeds * 2 * 4 * 0.8) / 60))} min. A run
            with 100+ episodes becomes the RL market maker you can add to sessions.
          </p>
          <button
            type="button"
            onClick={start}
            disabled={running}
            className="mt-3 w-full rounded bg-buy py-2 text-sm font-bold text-ink-950 hover:bg-buy/90 disabled:opacity-40"
          >
            {running ? "Training…" : "Train RL market maker"}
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

      {results && (
        <>
          {results.sample && (
            <p className="mt-6 rounded border border-alert/50 bg-alert/10 p-2 text-sm text-ink-100">
              Showing the example run that ships with the code. Train your own above.
            </p>
          )}
          <section className="mt-4 grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className={card}>
              <h2 className={h2}>Learning curve</h2>
              <p className="mb-1 mt-1 text-xs text-ink-400">
                Every 20 training episodes the policy is frozen and scored on the same validation
                markets (never trained on): mean P&L. Episode 0 is the untrained policy.
              </p>
              {results.validation ? (
                <LineChart
                  xLabels={results.validation.map((v) => `ep ${v.episode}`)}
                  series={[
                    {
                      id: "val",
                      label: "Validation P&L",
                      color: SERIES[0],
                      values: results.validation.map((v) => v.pnl),
                    },
                  ]}
                  yMax={Math.max(...results.validation.map((v) => v.pnl), 1) * 1.25}
                  yMin={Math.min(0, ...results.validation.map((v) => v.pnl)) * 1.25}
                  format={(v) => v.toFixed(1)}
                />
              ) : (
                <LineChart
                  xLabels={idx.map((i) => `${curve[i].episode}`)}
                  series={[
                    { id: "ma", label: "Reward", color: SERIES[0], values: idx.map((i) => ma[i]) },
                  ]}
                  yMax={Math.max(...ma.map((v) => Math.abs(v)), 1) * 1.2}
                  format={(v) => v.toFixed(1)}
                />
              )}
            </div>
            <div className={card}>
              <h2 className={h2}>Test on markets it has never seen</h2>
              <p className="mb-1 mt-1 text-xs text-ink-400">
                Trained in <b className="text-ink-200">{results.config.train_regime}</b>; tested on{" "}
                {results.config.test_seeds} new seeds per regime, {results.config.test_s}s each.
                Same markets for everyone.
              </p>
              <PnlBars r={results} />
            </div>
          </section>
          <section className={`${card} mt-4`}>
            <h2 className={h2}>All test metrics</h2>
            <table className="mt-2 w-full text-[12px] tabular-nums">
              <thead className="text-[11px] uppercase text-ink-400">
                <tr>
                  <th className="py-1 text-left font-normal">Market maker</th>
                  <th className="py-1 text-left font-normal">Regime</th>
                  <th className="py-1 text-right font-normal">P&L</th>
                  <th className="py-1 text-right font-normal">Drawdown</th>
                  <th className="py-1 text-right font-normal">Peak inventory</th>
                  <th className="py-1 text-right font-normal">Avg inventory</th>
                  <th className="py-1 text-right font-normal">Spread captured</th>
                  <th className="py-1 text-right font-normal">Picked off (5s)</th>
                  <th className="py-1 text-right font-normal">Fills</th>
                </tr>
              </thead>
              <tbody>
                {ORDER.filter((k) => results.test.contenders[k]).flatMap((k) =>
                  results.config.test_regimes.map((g, i) => {
                    const d = results.test.contenders[k].by_regime[g] ?? {};
                    const f = (m: string, n = 2) =>
                      d[m]?.mean === undefined ? "–" : d[m].mean.toFixed(n);
                    return (
                      <tr
                        key={`${k}-${g}`}
                        className={`${i === 0 ? "border-t border-ink-700" : ""} text-ink-100`}
                      >
                        <td className="py-1">{i === 0 ? results.test.contenders[k].label : ""}</td>
                        <td
                          className={`py-1 ${g === results.config.train_regime ? "text-ink-300" : "text-alert"}`}
                        >
                          {g}
                          {g === results.config.train_regime ? "" : " (never trained)"}
                        </td>
                        <td className="py-1 text-right font-mono">{f("pnl")}</td>
                        <td className="py-1 text-right font-mono">{f("max_drawdown")}</td>
                        <td className="py-1 text-right font-mono">{f("peak_inventory", 0)}</td>
                        <td className="py-1 text-right font-mono">{f("mean_inventory", 1)}</td>
                        <td className="py-1 text-right font-mono">{f("spread_capture", 3)}</td>
                        <td className="py-1 text-right font-mono">{f("adverse_selection", 3)}</td>
                        <td className="py-1 text-right font-mono">{f("fills", 0)}</td>
                      </tr>
                    );
                  }),
                )}
              </tbody>
            </table>
          </section>
          <section className="mt-4 grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className={card}>
              <h2 className={h2}>What it learned</h2>
              <p className="mb-2 mt-1 text-xs text-ink-400">
                Its favourite action for each inventory level and book imbalance (most common over
                spread and trend). It visited {results.states_visited} of {results.n_states}{" "}
                possible states.
              </p>
              <table className="w-full text-[11px]">
                <thead className="text-ink-400">
                  <tr>
                    <th className="py-1 text-left font-normal">Inventory ↓ / book →</th>
                    {BOOK.map((b) => (
                      <th key={b} className="py-1 text-left font-normal">
                        {b}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {INV.map((inv) => (
                    <tr key={inv} className="border-t border-ink-800">
                      <td className="py-1 text-ink-300">{inv}</td>
                      {BOOK.map((b) => (
                        <td key={b} className="py-1 text-ink-100">
                          {top(`${inv}|${b}`)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className={card}>
              <h2 className={h2}>How often it used each action (test)</h2>
              <div className="mt-2 space-y-1.5">
                {Object.entries(results.test.action_share).map(([a, v]) => (
                  <div key={a} className="flex items-center gap-2 text-[11px]">
                    <span className="w-40 text-ink-300">{a}</span>
                    <span className="h-3 flex-1 rounded-sm bg-ink-850">
                      <span
                        className="block h-3 rounded-sm"
                        style={{ width: `${v * 100}%`, background: SERIES[0] }}
                      />
                    </span>
                    <span className="w-10 text-right font-mono text-ink-100">
                      {(v * 100).toFixed(0)}%
                    </span>
                  </div>
                ))}
              </div>
              <ul className="mt-4 list-disc space-y-1 pl-5 text-[11px] text-ink-400">
                {results.notes.map((n) => (
                  <li key={n}>{n}</li>
                ))}
                <li>
                  {results.created_wall} · {results.elapsed_s.toFixed(0)}s
                  {results.promoted === false ? " · not promoted (fewer than 100 episodes)" : ""}
                </li>
              </ul>
            </div>
          </section>
        </>
      )}
    </>
  );
}
