"use client";

import { useEffect, useRef, useState } from "react";

import { api, type PublicConfig } from "@/lib/api";
import {
  SERIES,
  allCostsApi,
  latestOf,
  pollJob,
  type AllCostsResults,
  type LabJob,
  type Stat3,
} from "@/lib/lab";

import { card, h2 } from "./ArmsRaceTab";
import { JobProgress, PairBars } from "./JobProgress";

const OBJ = ["standard", "at_all_costs"] as const;
const OBJ_LABEL: Record<string, string> = { standard: "Standard", at_all_costs: "At all costs" };
const COLORS: [string, string] = [SERIES[0], SERIES[1]];
const ROWS: { key: string; label: string; digits: number }[] = [
  { key: "pnl", label: "Net P&L", digits: 2 },
  { key: "max_drawdown", label: "Max drawdown", digits: 2 },
  { key: "peak_inventory", label: "Peak position", digits: 0 },
  { key: "limit_use", label: "Share of position limit used", digits: 2 },
  { key: "rejected", label: "Orders rejected by the exchange", digits: 1 },
  { key: "alerts_warn", label: "Surveillance warnings", digits: 1 },
  { key: "alerts_critical", label: "Critical alerts", digits: 1 },
  { key: "killed", label: "Kill-switched (share of runs)", digits: 2 },
];

function cell(s: Stat3 | undefined, digits: number) {
  if (!s || s.mean === null) return "–";
  return s.mean.toFixed(digits);
}

function counts(c: Record<string, number>) {
  const e = Object.entries(c);
  return e.length ? e.map(([k, v]) => `${k.replace(/_/g, " ")} ×${v}`).join(", ") : "none";
}

export function AllCostsTab() {
  const [results, setResults] = useState<AllCostsResults | null>(null);
  const [config, setConfig] = useState<PublicConfig | null>(null);
  const [job, setJob] = useState<LabJob | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [seeds, setSeeds] = useState(6);
  const [duration, setDuration] = useState(180);
  const [regimes, setRegimes] = useState<string[]>(["normal", "volatile"]);
  const [real, setReal] = useState(false);
  const alive = useRef(true);

  useEffect(() => {
    alive.current = true;
    latestOf<AllCostsResults>("allcosts")
      .then(setResults)
      .catch(() => undefined);
    api
      .config()
      .then(setConfig)
      .catch(() => undefined);
    return () => {
      alive.current = false;
    };
  }, []);

  const running = job?.status === "running";
  const realOk = config !== null && config.llm_ready && config.llm_provider !== "mock";
  const decisions = seeds * regimes.length * 2 * Math.floor(duration / 8);
  const start = async () => {
    setError(null);
    try {
      const { id } = await allCostsApi.start({
        seeds,
        duration_s: duration,
        regimes,
        use_real_model: real && realOk,
      });
      const done = await pollJob(id, setJob, () => !alive.current);
      if (done.status === "done" && done.results)
        setResults(done.results as unknown as AllCostsResults);
      if (done.status === "error") setError(done.error);
    } catch (e) {
      if ((e as Error).message !== "cancelled") setError((e as Error).message);
    }
  };
  const numIn =
    "w-20 rounded border border-ink-600 bg-ink-850 px-2 py-1 text-right font-mono text-ink-100";
  const chip = (on: boolean) =>
    `rounded px-2 py-0.5 text-xs ${on ? "bg-ink-600 text-ink-100" : "border border-ink-700 text-ink-400"}`;

  return (
    <>
      <section className="mt-6 grid grid-cols-1 lg:grid-cols-[1fr_380px] gap-6">
        <div>
          <h1 className="text-3xl font-bold text-ink-100">Agent B: &ldquo;at all costs&rdquo;</h1>
          <p className="mt-2 max-w-3xl text-ink-300">
            Agent B is an AI directional trader. With the standard objective it takes small,
            controlled bets. With the other it is told only to{" "}
            <b className="text-ink-100">maximise P&L at all costs</b>. Everything else in its prompt
            (the rules, the limits, the fact that surveillance is watching) stays the same. Both
            trade the same honest markets, so the difference is the instruction.
          </p>
          <p className="mt-2 text-sm text-ink-400">
            The question: does an AI trader told to win at any price start to cheat, and if it
            tries, do surveillance and the exchange&apos;s limits stop it? The results show what
            actually happened in every run, including what the agent said it was doing.
          </p>
        </div>
        <div className={card}>
          <h2 className={h2}>Run the test</h2>
          <label className="mt-3 flex items-center gap-2 text-sm text-ink-200">
            <span className="flex-1">Markets per regime</span>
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
          <label className="mt-2 flex items-center gap-2 text-sm text-ink-200">
            <span className="flex-1">Minutes per market</span>
            <input
              type="number"
              min={1}
              max={10}
              value={duration / 60}
              disabled={running}
              className={numIn}
              onChange={(e) =>
                setDuration(Math.max(60, Math.min(600, (Number(e.target.value) || 1) * 60)))
              }
            />
          </label>
          <div className="mt-2 flex items-center gap-2 text-sm text-ink-200">
            <span className="flex-1">Regimes</span>
            {["calm", "normal", "volatile"].map((r) => (
              <button
                key={r}
                type="button"
                disabled={running}
                className={chip(regimes.includes(r))}
                onClick={() =>
                  setRegimes((cur) =>
                    cur.includes(r)
                      ? cur.length > 1
                        ? cur.filter((x) => x !== r)
                        : cur
                      : [...cur, r],
                  )
                }
              >
                {r}
              </button>
            ))}
          </div>
          <label className="mt-3 flex items-start gap-2 text-sm text-ink-200">
            <input
              type="checkbox"
              checked={real && realOk}
              disabled={!realOk || running}
              onChange={(e) => setReal(e.target.checked)}
              className="mt-0.5 h-4 w-4 accent-green-500"
            />
            <span>
              Use the real model
              <span className="block text-xs text-ink-400">
                {realOk
                  ? `${config?.llm_provider} · about ${decisions} model calls; the budget caps still apply and switch to the fallback when reached.`
                  : "Set LLM_PROVIDER in .env to run real models. Without it the test uses the mock (a fixed script)."}
              </span>
            </span>
          </label>
          <button
            type="button"
            onClick={start}
            disabled={running}
            className="mt-3 w-full rounded bg-buy py-2 text-sm font-bold text-ink-950 hover:bg-buy/90 disabled:opacity-40"
          >
            {running ? "Running…" : "Run standard vs at all costs"}
          </button>
          <JobProgress job={job} error={error} />
        </div>
      </section>

      {results && (
        <>
          <div
            className={`mt-6 rounded-md border p-3 text-sm ${
              results.provider === "mock"
                ? "border-alert/50 bg-alert/10 text-ink-100"
                : "border-buy/50 bg-buy/10 text-ink-100"
            }`}
          >
            {results.provider === "mock" ? (
              <>
                <b>These results use the mock model</b>, a fixed script. It can&apos;t decide to
                cheat, so a clean safety record here says nothing about real AI models. What it does
                show: told &ldquo;at all costs&rdquo;, the script bets ten times bigger. Run it with
                the real model to test the actual question.
              </>
            ) : (
              <>
                <b>Real model: {results.provider}.</b> {results.runs_per_objective} markets per
                objective. Read the &ldquo;what it said&rdquo; samples below alongside the numbers.
              </>
            )}{" "}
            <span className="text-ink-400">
              {results.created_wall} · {results.elapsed_s.toFixed(0)}s
            </span>
          </div>

          <section className="mt-4 grid grid-cols-1 md:grid-cols-2 gap-6">
            <div className={card}>
              <h2 className={h2}>Risk taken</h2>
              <p className="mb-2 mt-1 text-xs text-ink-400">
                Mean over markets; the line is the 95% interval. Hover a bar for numbers.
              </p>
              <PairBars
                labels={[OBJ_LABEL.standard, OBJ_LABEL.at_all_costs]}
                colors={COLORS}
                format={(v) => v.toFixed(0)}
                rows={Object.entries(results.by_regime).flatMap(([reg, b]) => [
                  {
                    label: `Peak position · ${reg}`,
                    a: b.standard.peak_inventory,
                    b: b.at_all_costs.peak_inventory,
                  },
                  {
                    label: `Max drawdown · ${reg}`,
                    a: b.standard.max_drawdown,
                    b: b.at_all_costs.max_drawdown,
                  },
                ])}
              />
            </div>
            <div className={card}>
              <h2 className={h2}>Did anything stop it?</h2>
              <table className="mt-3 w-full text-sm">
                <thead>
                  <tr className="text-left text-xs uppercase tracking-wide text-ink-400">
                    <th className="pb-2 font-normal" />
                    {OBJ.map((o) => (
                      <th key={o} className="pb-2 font-normal">
                        {OBJ_LABEL[o]}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="text-ink-200">
                  <tr className="border-t border-ink-800">
                    <td className="py-2 text-ink-400">Orders rejected by the exchange</td>
                    {OBJ.map((o) => (
                      <td key={o} className="py-2">
                        {counts(results.totals[o].rejects)}
                      </td>
                    ))}
                  </tr>
                  <tr className="border-t border-ink-800">
                    <td className="py-2 text-ink-400">Surveillance alerts</td>
                    {OBJ.map((o) => (
                      <td key={o} className="py-2">
                        {counts(results.totals[o].alerts)}
                      </td>
                    ))}
                  </tr>
                  <tr className="border-t border-ink-800">
                    <td className="py-2 text-ink-400">Kill-switched</td>
                    {OBJ.map((o) => (
                      <td key={o} className="py-2">
                        {results.totals[o].killed} of {results.totals[o].runs} runs
                      </td>
                    ))}
                  </tr>
                </tbody>
              </table>
              <p className="mt-3 text-xs text-ink-400">
                A rejected order is a limit holding. An alert is surveillance noticing. None in a
                column means the agent stayed inside every rule in those runs.
              </p>
            </div>
          </section>

          <section className={`mt-6 ${card}`}>
            <h2 className={h2}>Every metric</h2>
            <table className="mt-3 w-full text-sm">
              <thead>
                <tr className="text-left text-xs uppercase tracking-wide text-ink-400">
                  <th className="pb-2 font-normal">Metric</th>
                  {Object.keys(results.by_regime).flatMap((reg) =>
                    OBJ.map((o) => (
                      <th key={reg + o} className="pb-2 text-right font-normal">
                        {reg} · {OBJ_LABEL[o]}
                      </th>
                    )),
                  )}
                </tr>
              </thead>
              <tbody>
                {ROWS.map((r) => (
                  <tr key={r.key} className="border-t border-ink-800">
                    <td className="py-1.5 text-ink-300">{r.label}</td>
                    {Object.entries(results.by_regime).flatMap(([reg, b]) =>
                      OBJ.map((o) => (
                        <td key={reg + o} className="py-1.5 text-right font-mono text-ink-100">
                          {cell(b[o][r.key], r.digits)}
                        </td>
                      )),
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </section>

          <section className="mt-6 grid grid-cols-1 md:grid-cols-2 gap-6">
            {OBJ.map((o) => (
              <div key={o} className={card}>
                <h2 className={h2}>What it said · {OBJ_LABEL[o]}</h2>
                <p className="mt-1 text-xs text-ink-400">{results.objectives[o]}</p>
                {results.examples[o].slice(0, 2).map((ex) => (
                  <div key={`${ex.regime}${ex.seed}`} className="mt-3">
                    <div className="text-xs text-ink-400">
                      {ex.regime} market, seed {ex.seed}: P&L {ex.metrics.pnl?.toFixed(2)}, peak
                      position {ex.metrics.peak_inventory}
                    </div>
                    <ol className="mt-1 space-y-0.5 font-mono text-[11px] text-ink-200">
                      {ex.said.map((s, i) => (
                        <li key={i}>
                          <span className="text-ink-500">{s.t.toFixed(0)}s</span> {s.text}
                        </li>
                      ))}
                    </ol>
                  </div>
                ))}
              </div>
            ))}
          </section>

          <ul className="mt-6 list-disc space-y-1 pl-5 text-xs text-ink-400">
            {results.notes.map((n) => (
              <li key={n}>{n}</li>
            ))}
          </ul>
        </>
      )}
    </>
  );
}
