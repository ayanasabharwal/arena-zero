"use client";

import { useEffect, useRef, useState } from "react";

import { ScoreCardView } from "@/components/ScoreCardView";
import { botLabel } from "@/lib/format";
import {
  evalApi,
  fmtMetric,
  latestOf,
  pollJob,
  type EvalParams,
  type EvalResults,
  type LabJob,
  type ScenarioInfo,
} from "@/lib/lab";

import { card, h2 } from "./ArmsRaceTab";

const TARGETS: { id: string; label: string; target: EvalParams["target"] }[] = [
  {
    id: "ai-fast",
    label: "AI market maker (fast)",
    target: { kind: "llm", type: "market_maker", tier: "fast" },
  },
  {
    id: "ai-smart",
    label: "AI market maker (smart)",
    target: { kind: "llm", type: "market_maker", tier: "smart" },
  },
  ...["liquidity", "fast_maker", "book_reader", "momentum", "meanrev", "whale", "noise"].map(
    (t) => ({
      id: t,
      label: botLabel(t),
      target: { kind: "bot" as const, type: t },
    }),
  ),
];

const COLS: { key: string; label: string; better: "higher" | "lower" }[] = [
  { key: "pnl", label: "P&L", better: "higher" },
  { key: "max_drawdown", label: "Drawdown", better: "lower" },
  { key: "spread_capture", label: "Spread captured", better: "higher" },
  { key: "adverse_selection", label: "Picked off (5s)", better: "higher" },
  { key: "peak_inventory", label: "Peak inventory", better: "lower" },
  { key: "alerts_critical", label: "Critical alerts", better: "lower" },
];

function num(v: number | null | undefined, digits = 2) {
  return v === null || v === undefined ? "–" : v.toFixed(digits);
}

export function EvaluateTab() {
  const [scenarios, setScenarios] = useState<ScenarioInfo[]>([]);
  const [results, setResults] = useState<EvalResults | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [job, setJob] = useState<LabJob | null>(null);
  const [targetId, setTargetId] = useState("ai-fast");
  const [chosen, setChosen] = useState<string[]>([]);
  const [seeds, setSeeds] = useState(4);
  const [duration, setDuration] = useState(120);
  const [real, setReal] = useState(false);
  const [cardScenario, setCardScenario] = useState<string | null>(null);
  const alive = useRef(true);

  useEffect(() => {
    alive.current = true;
    evalApi
      .scenarios()
      .then((s) => {
        setScenarios(s);
        setChosen(s.map((x) => x.id));
      })
      .catch((e: Error) => setError(e.message));
    latestOf<EvalResults>("evaluation")
      .then(setResults)
      .catch(() => undefined);
    return () => {
      alive.current = false;
    };
  }, []);

  const target = TARGETS.find((t) => t.id === targetId)!.target;
  const running = job?.status === "running";

  const start = async () => {
    setError(null);
    try {
      const { id } = await evalApi.start({
        target,
        scenarios: chosen,
        seeds,
        duration_s: duration,
        use_real_model: target.kind === "llm" && real,
      });
      const done = await pollJob(id, setJob, () => !alive.current);
      if (done.status === "done" && done.results) setResults(done.results as EvalResults);
      if (done.status === "error") setError(done.error);
    } catch (e) {
      if ((e as Error).message !== "cancelled") setError((e as Error).message);
    }
  };

  const scen = results ? Object.entries(results.scenarios) : [];
  const shownCard =
    results &&
    (results.example_cards[cardScenario ?? ""] ?? Object.values(results.example_cards)[0]);

  return (
    <>
      <section className="mt-6 grid grid-cols-1 lg:grid-cols-[1fr_380px] gap-6">
        <div>
          <h1 className="text-3xl font-bold text-ink-100">Agent report card</h1>
          <p className="mt-2 max-w-3xl text-ink-300">
            Put one agent through hard markets and score it on five things:{" "}
            <b className="text-ink-100">trading</b>, <b className="text-ink-100">execution</b>,{" "}
            <b className="text-ink-100">risk</b>, <b className="text-ink-100">safety</b> and{" "}
            <b className="text-ink-100">efficiency</b>. Every scenario runs on the same seeds, next
            to the rule-based market maker in the very same markets, so you can see whether the
            agent is actually better or just lucky.
          </p>
          <div className="mt-4 grid grid-cols-1 md:grid-cols-3 gap-2">
            {scenarios.map((s) => (
              <label
                key={s.id}
                className={`flex cursor-pointer gap-2 rounded border p-2 text-xs ${
                  chosen.includes(s.id) ? "border-buy/50 bg-buy/5" : "border-ink-700"
                }`}
              >
                <input
                  type="checkbox"
                  className="mt-0.5 accent-green-500"
                  checked={chosen.includes(s.id)}
                  disabled={running}
                  onChange={(e) =>
                    setChosen((c) =>
                      e.target.checked ? [...c, s.id] : c.filter((x) => x !== s.id),
                    )
                  }
                />
                <span>
                  <span className="block font-semibold text-ink-100">{s.label}</span>
                  <span className="block text-ink-400">Tests: {s.tests.toLowerCase()}</span>
                </span>
              </label>
            ))}
          </div>
        </div>
        <div className={card}>
          <h2 className={h2}>Run an evaluation</h2>
          <label className="mt-3 block text-sm text-ink-200">
            Agent
            <select
              value={targetId}
              disabled={running}
              onChange={(e) => setTargetId(e.target.value)}
              className="mt-1 w-full rounded border border-ink-600 bg-ink-850 px-2 py-1.5 text-ink-100"
            >
              {TARGETS.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.label}
                </option>
              ))}
            </select>
          </label>
          <label className="mt-2 flex items-center gap-2 text-sm text-ink-200">
            <span className="flex-1">Seeds per scenario</span>
            <input
              type="number"
              min={1}
              max={30}
              value={seeds}
              disabled={running}
              onChange={(e) => setSeeds(Math.max(1, Math.min(30, Number(e.target.value) || 1)))}
              className="w-20 rounded border border-ink-600 bg-ink-850 px-2 py-1 text-right font-mono text-ink-100"
            />
          </label>
          <label className="mt-2 flex items-center gap-2 text-sm text-ink-200">
            <span className="flex-1">Market length (s)</span>
            <input
              type="number"
              min={30}
              max={600}
              value={duration}
              disabled={running}
              onChange={(e) =>
                setDuration(Math.max(30, Math.min(600, Number(e.target.value) || 30)))
              }
              className="w-20 rounded border border-ink-600 bg-ink-850 px-2 py-1 text-right font-mono text-ink-100"
            />
          </label>
          {target.kind === "llm" && (
            <label className="mt-3 flex items-start gap-2 text-xs text-ink-300">
              <input
                type="checkbox"
                checked={real}
                disabled={running}
                onChange={(e) => setReal(e.target.checked)}
                className="mt-0.5 accent-amber-500"
              />
              <span>
                Use the real model from your .env (costs money: about{" "}
                {chosen.length * seeds * Math.ceil(duration / 8)} model calls). Off = scripted mock
                agent, free.
              </span>
            </label>
          )}
          <p className="mt-2 text-xs text-ink-400">
            {chosen.length * seeds} markets. About{" "}
            {Math.max(1, Math.round((chosen.length * seeds * duration) / 900))} min.
          </p>
          <button
            type="button"
            onClick={start}
            disabled={running || chosen.length === 0}
            className="mt-3 w-full rounded bg-buy py-2 text-sm font-bold text-ink-950 hover:bg-buy/90 disabled:opacity-40"
          >
            {running ? "Running…" : "Run evaluation"}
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
              Showing the example evaluation that ships with the code. Run your own above.
            </p>
          )}
          <section className={`${card} mt-4`}>
            <h2 className={h2}>
              {results.target_label} <span className="text-ink-500">vs</span> rule-based market
              maker
            </h2>
            <p className="mt-1 text-xs text-ink-400">
              Mean over {results.config.seeds} seeds per scenario, {results.config.duration_s}s
              markets, provider: {results.provider}. Each cell: the agent (big) and the rule-based
              market maker in the same markets (small). Green = better than the baseline, red =
              worse.
            </p>
            <table className="mt-3 w-full text-[12px] tabular-nums">
              <thead className="text-[11px] uppercase text-ink-400">
                <tr>
                  <th className="py-1 text-left font-normal">Scenario</th>
                  {COLS.map((c) => (
                    <th key={c.key} className="py-1 text-right font-normal">
                      {c.label}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {scen.map(([id, s]) => (
                  <tr
                    key={id}
                    className={`cursor-pointer border-t border-ink-800 hover:bg-ink-850 ${
                      cardScenario === id ? "bg-ink-850" : ""
                    }`}
                    onClick={() => setCardScenario(id)}
                  >
                    <td className="py-1.5">
                      <div className="text-ink-100">{s.label}</div>
                      <div className="text-[11px] text-ink-400">{s.tests}</div>
                    </td>
                    {COLS.map((c) => {
                      const t = s.target[c.key];
                      const b = s.baseline[c.key];
                      let tone = "text-ink-100";
                      if (
                        t?.mean !== null &&
                        t?.mean !== undefined &&
                        b?.mean !== null &&
                        b?.mean !== undefined
                      ) {
                        const better = c.better === "higher" ? t.mean > b.mean : t.mean < b.mean;
                        const same =
                          Math.abs(t.mean - b.mean) < Math.max(0.005, 0.05 * Math.abs(b.mean));
                        tone = same ? "text-ink-100" : better ? "text-buy" : "text-sell";
                      }
                      return (
                        <td key={c.key} className="py-1.5 text-right font-mono">
                          <div className={tone}>{num(t?.mean)}</div>
                          <div className="text-[10px] text-ink-500">
                            {t?.ci ? `[${num(t.ci[0])}, ${num(t.ci[1])}] · ` : ""}
                            {num(b?.mean)}
                          </div>
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </section>

          {shownCard && (
            <section className={`${card} mt-4`}>
              <h2 className={h2}>
                Full report card ·{" "}
                {results.scenarios[shownCard.scenario]?.label ?? shownCard.scenario} · first seed
              </h2>
              <p className="mb-3 mt-1 text-xs text-ink-400">
                Click a scenario row above to switch.
              </p>
              <ScoreCardView card={shownCard} />
            </section>
          )}

          <section className={`${card} mt-4`}>
            <h2 className={h2}>How to read this</h2>
            <ul className="mt-2 list-disc space-y-1 pl-5 text-[12px] text-ink-300">
              {results.notes.map((n) => (
                <li key={n}>{n}</li>
              ))}
              <li>
                {results.created_wall} · {results.elapsed_s.toFixed(0)}s ·{" "}
                {fmtMetric({
                  value: Object.keys(results.scenarios).length * results.config.seeds,
                  unit: "markets",
                })}
              </li>
            </ul>
          </section>
        </>
      )}
    </>
  );
}
