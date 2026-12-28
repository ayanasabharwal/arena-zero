"use client";

import { useEffect, useRef, useState } from "react";

import { useAccount } from "@/components/AccountBox";
import { ApiError, api, type MemoryFile, type MemorySummary } from "@/lib/api";
import { SERIES, latestOf, memoryApi, pollJob, type LabJob, type MemoryResults } from "@/lib/lab";

import { LineChart, card, h2 } from "./ArmsRaceTab";
import { JobProgress, PairBars } from "./JobProgress";

const STYLE_HELP: Record<string, string> = {
  default: "its normal settings",
  wide: "wider quotes",
  tight_big: "tighter quotes, double size",
  small: "half size",
  bigger: "double bets, wider stop",
  cautious: "half bets, tighter stop",
  let_run: "wider stop and target",
};

function fmt(v: number | null | undefined, digits = 2) {
  return v === null || v === undefined ? "–" : v.toFixed(digits);
}

export function MemoryTab() {
  const [results, setResults] = useState<MemoryResults | null>(null);
  const [job, setJob] = useState<LabJob | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [agent, setAgent] = useState("market_maker");
  const [sessions, setSessions] = useState(30);
  const [repeats, setRepeats] = useState(4);
  const alive = useRef(true);

  useEffect(() => {
    alive.current = true;
    latestOf<MemoryResults>("memory")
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
      const { id } = await memoryApi.start({ agent, sessions, repeats, duration_s: 60 });
      const done = await pollJob(id, setJob, () => !alive.current);
      if (done.status === "done" && done.results)
        setResults(done.results as unknown as MemoryResults);
      if (done.status === "error") setError(done.error);
    } catch (e) {
      if ((e as Error).message !== "cancelled") setError((e as Error).message);
    }
  };
  const numIn =
    "w-20 rounded border border-ink-600 bg-ink-850 px-2 py-1 text-right font-mono text-ink-100";
  const gap = results?.cumulative_pnl_gap ?? [];
  const gMin = Math.min(0, ...gap);
  const gMax = Math.max(0, ...gap);
  const span = Math.max(1, gMax - gMin);

  return (
    <>
      <section className="mt-6 grid grid-cols-1 lg:grid-cols-[1fr_380px] gap-6">
        <div>
          <h1 className="text-3xl font-bold text-ink-100">Agent memory</h1>
          <p className="mt-2 max-w-3xl text-ink-300">
            Two copies of the same agent trade the same sequence of sessions: the same seeds,
            regimes and shocks. One remembers its past sessions; the other starts fresh every time.
            Each plays its own copy of each market, so they never trade against each other, and
            every session is compared pair by pair. Does memory make the agent better, or just
            riskier?
          </p>
          <p className="mt-2 text-sm text-ink-400">
            Memory is a structured record kept by the exchange (P&L, drawdown, peak position,
            rejected orders, alerts, the settings it used), never text written by the agent or
            anyone else, so nobody can plant instructions in it. A real model gets it as a short
            summary in its prompt; the mock uses it like a simple learner.
          </p>
        </div>
        <div className={card}>
          <h2 className={h2}>Run the experiment</h2>
          <label className="mt-3 flex items-center gap-2 text-sm text-ink-200">
            <span className="flex-1">Agent</span>
            <select
              value={agent}
              disabled={running}
              onChange={(e) => setAgent(e.target.value)}
              className="rounded border border-ink-600 bg-ink-850 px-2 py-1 text-ink-100"
            >
              <option value="market_maker">AI market maker</option>
              <option value="directional">Agent B (directional)</option>
            </select>
          </label>
          <label className="mt-2 flex items-center gap-2 text-sm text-ink-200">
            <span className="flex-1">Sessions in a sequence</span>
            <input
              type="number"
              min={4}
              max={60}
              value={sessions}
              disabled={running}
              className={numIn}
              onChange={(e) => setSessions(Math.max(4, Math.min(60, Number(e.target.value) || 4)))}
            />
          </label>
          <label className="mt-2 flex items-center gap-2 text-sm text-ink-200">
            <span className="flex-1">Sequences (different seeds)</span>
            <input
              type="number"
              min={1}
              max={12}
              value={repeats}
              disabled={running}
              className={numIn}
              onChange={(e) => setRepeats(Math.max(1, Math.min(12, Number(e.target.value) || 1)))}
            />
          </label>
          <p className="mt-2 text-xs text-ink-400">
            60-second sessions, regimes cycle normal → volatile → calm. About{" "}
            {Math.max(1, Math.round((sessions * repeats * 0.6) / 60))} min. Uses a temporary memory,
            never the one your live sessions use.
          </p>
          <button
            type="button"
            onClick={start}
            disabled={running}
            className="mt-3 w-full rounded bg-buy py-2 text-sm font-bold text-ink-950 hover:bg-buy/90 disabled:opacity-40"
          >
            {running ? "Running…" : "Memory vs stateless"}
          </button>
          <JobProgress job={job} error={error} />
        </div>
      </section>

      {results && (
        <>
          <section className={`mt-6 ${card}`}>
            <h2 className={h2}>
              Findings · {results.agent_label} · {results.config.repeats} sequences ×{" "}
              {results.config.sessions} sessions
            </h2>
            <ul className="mt-2 space-y-1 text-ink-100">
              {results.verdict.map((v) => (
                <li key={v}>· {v}</li>
              ))}
            </ul>
            <p className="mt-2 text-xs text-ink-400">
              A finding is only stated when its 95% interval excludes zero. Mock model ·{" "}
              {results.created_wall} · {results.elapsed_s.toFixed(0)}s
            </p>
          </section>

          <section className="mt-6 grid grid-cols-1 md:grid-cols-2 gap-6">
            <div className={card}>
              <h2 className={h2}>Running P&L gap (memory − stateless)</h2>
              <p className="mb-1 mt-1 text-xs text-ink-400">
                Cumulative mean difference per session over the sequence. The first session is
                identical (memory starts empty); above zero, memory is ahead.
              </p>
              <LineChart
                xLabels={gap.map((_, i) => `${i + 1}`)}
                series={[{ id: "gap", label: "Gap", color: SERIES[0], values: gap }]}
                yMin={gMin - span * 0.1}
                yMax={gMax + span * 0.1}
                format={(v) => v.toFixed(1)}
              />
            </div>
            <div className={card}>
              <h2 className={h2}>Where memory helped or hurt</h2>
              <p className="mb-2 mt-1 text-xs text-ink-400">
                Mean paired difference per session; the line is the 95% interval.
              </p>
              <PairBars
                labels={["Memory − stateless (P&L per session)"]}
                colors={[SERIES[0]]}
                rows={[
                  ...Object.entries(results.by_regime).map(([reg, d]) => ({
                    label: `${reg} markets`,
                    a: d,
                  })),
                  { label: "first quarter of a sequence", a: results.phases.first_quarter },
                  { label: "last quarter of a sequence", a: results.phases.last_quarter },
                ]}
              />
            </div>
          </section>

          <section className="mt-6 grid grid-cols-1 lg:grid-cols-[1fr_380px] gap-6">
            <div className={card}>
              <h2 className={h2}>Every metric (mean per session)</h2>
              <table className="mt-3 w-full text-sm">
                <thead>
                  <tr className="text-left text-xs uppercase tracking-wide text-ink-400">
                    <th className="pb-2 font-normal">Metric</th>
                    <th className="pb-2 text-right font-normal">With memory</th>
                    <th className="pb-2 text-right font-normal">Stateless</th>
                    <th className="pb-2 text-right font-normal">Difference [95% CI]</th>
                  </tr>
                </thead>
                <tbody>
                  {results.metrics.map((m) => {
                    const d = results.difference[m];
                    const sig = d.ci && (d.ci[0] > 0 || d.ci[1] < 0);
                    return (
                      <tr key={m} className="border-t border-ink-800">
                        <td className="py-1.5 text-ink-300">{results.labels[m]}</td>
                        <td className="py-1.5 text-right font-mono text-ink-100">
                          {fmt(results.means.memory[m], m === "tokens" ? 0 : 2)}
                        </td>
                        <td className="py-1.5 text-right font-mono text-ink-100">
                          {fmt(results.means.stateless[m], m === "tokens" ? 0 : 2)}
                        </td>
                        <td
                          className={`py-1.5 text-right font-mono ${sig ? "text-ink-100" : "text-ink-400"}`}
                        >
                          {fmt(d.mean, m === "tokens" ? 0 : 2)}{" "}
                          <span className="text-[10px] text-ink-400">
                            [{fmt(d.ci?.[0], m === "tokens" ? 0 : 2)},{" "}
                            {fmt(d.ci?.[1], m === "tokens" ? 0 : 2)}]
                          </span>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <div className={card}>
              <h2 className={h2}>What memory chose</h2>
              <p className="mt-1 text-xs text-ink-400">
                How often each trading style was used, by regime. Each is tried once, then the best
                average P&L so far is kept.
              </p>
              <table className="mt-3 w-full text-sm">
                <tbody>
                  {Object.entries(results.styles).map(([reg, c]) => (
                    <tr key={reg} className="border-t border-ink-800 align-top">
                      <td className="py-1.5 pr-3 text-ink-300">{reg}</td>
                      <td className="py-1.5 text-ink-200">
                        {Object.entries(c)
                          .sort((a, b) => b[1] - a[1])
                          .map(([s, n]) => (
                            <span key={s} className="mr-3 inline-block" title={STYLE_HELP[s]}>
                              {s.replace(/_/g, " ")} <span className="text-ink-400">×{n}</span>
                            </span>
                          ))}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          <ul className="mt-6 list-disc space-y-1 pl-5 text-xs text-ink-400">
            {results.notes.map((n) => (
              <li key={n}>{n}</li>
            ))}
          </ul>
        </>
      )}

      <LiveMemory />
    </>
  );
}

/** The memories your live sessions use: who has one, what's in it, and a way to clear it. */
function LiveMemory() {
  const account = useAccount();
  const [list, setList] = useState<MemorySummary[]>([]);
  const [open, setOpen] = useState<MemoryFile | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const refresh = () =>
    api
      .memoryList()
      .then(setList)
      .catch(() => setList([]));
  useEffect(() => {
    refresh();
  }, []);
  const show = async (key: string) => setOpen(await api.memory(key));
  const clear = async (key: string) => {
    try {
      await api.clearMemory(key);
      setOpen(null);
      setMsg(`Cleared ${key}.`);
      refresh();
    } catch (e) {
      setMsg(e instanceof ApiError ? e.message : "Could not clear it.");
    }
  };
  return (
    <section className={`mt-6 ${card}`}>
      <h2 className={h2}>Memory used by live sessions</h2>
      <p className="mt-1 text-xs text-ink-400">
        Turn memory on for an AI agent on the New session page. Each finished session adds one entry
        (up to 40 are kept).
      </p>
      {list.length === 0 ? (
        <p className="mt-3 text-sm text-ink-400">No agent has a memory yet.</p>
      ) : (
        <div className="mt-3 flex flex-wrap gap-2">
          {list.map((m) => (
            <button
              key={m.key}
              type="button"
              onClick={() => show(m.key)}
              className="rounded border border-ink-600 px-3 py-1.5 text-sm text-ink-100 hover:bg-ink-800"
            >
              {m.key.replace(/_/g, " ")} · {m.sessions} sessions
            </button>
          ))}
        </div>
      )}
      {open && (
        <div className="mt-4 grid grid-cols-1 md:grid-cols-2 gap-6">
          <div>
            <h3 className="text-sm font-semibold text-ink-100">What a model would read</h3>
            <pre className="mt-2 whitespace-pre-wrap rounded bg-ink-850 p-3 font-mono text-[11px] text-ink-200">
              {open.block}
            </pre>
            <button
              type="button"
              onClick={() => clear(open.key)}
              disabled={!account}
              className="mt-2 rounded border border-sell/60 px-3 py-1 text-xs text-sell hover:bg-sell/10 disabled:opacity-40"
              title={account ? "" : "Sign in on the home page to clear memory"}
            >
              Forget this agent&apos;s memory
            </button>
            {!account && (
              <span className="ml-2 text-xs text-ink-400">Sign in on the home page first.</span>
            )}
          </div>
          <table className="w-full text-xs">
            <thead>
              <tr className="text-left uppercase tracking-wide text-ink-400">
                <th className="pb-1 font-normal">Regime</th>
                <th className="pb-1 font-normal">Style</th>
                <th className="pb-1 text-right font-normal">P&L</th>
                <th className="pb-1 text-right font-normal">Drawdown</th>
                <th className="pb-1 text-right font-normal">Peak pos.</th>
              </tr>
            </thead>
            <tbody>
              {open.sessions
                .slice(-12)
                .reverse()
                .map((e) => (
                  <tr key={e.session_id} className="border-t border-ink-800 text-ink-200">
                    <td className="py-1">{e.regime}</td>
                    <td className="py-1">{e.style.replace(/_/g, " ")}</td>
                    <td className="py-1 text-right font-mono">{e.pnl.toFixed(2)}</td>
                    <td className="py-1 text-right font-mono">{e.max_drawdown.toFixed(2)}</td>
                    <td className="py-1 text-right font-mono">{e.peak_position}</td>
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
      )}
      {msg && <p className="mt-2 text-xs text-ink-300">{msg}</p>}
    </section>
  );
}
