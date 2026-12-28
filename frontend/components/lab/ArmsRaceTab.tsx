"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import {
  ATTACK_LABELS,
  DETECTORS,
  FEATURE_LABELS,
  fixedFamilyRecall,
  labApi,
  pct,
  type ArmsRaceParams,
  type ArmsRaceResults,
  type DetectorId,
  type LabJob,
} from "@/lib/lab";

export const card = "rounded-xl border border-ink-700 bg-ink-900 p-4";
export const h2 = "text-xs font-semibold uppercase tracking-wider text-ink-300";

// ---- a small line chart (inline SVG, hover tooltip) --------------------------------------------
export interface Series {
  id: string;
  label: string;
  color: string;
  values: (number | null)[];
  dashed?: boolean;
}

export function LineChart({
  xLabels,
  series,
  yMax = 1,
  yMin = 0,
  height = 220,
  format = (v: number) => pct(v),
}: {
  xLabels: string[];
  series: Series[];
  yMax?: number;
  yMin?: number;
  height?: number;
  format?: (v: number) => string;
}) {
  const [hover, setHover] = useState<number | null>(null);
  const W = 560;
  const H = height;
  const pad = { l: 40, r: 120, t: 12, b: 26 };
  const iw = W - pad.l - pad.r;
  const ih = H - pad.t - pad.b;
  const x = (i: number) =>
    pad.l + (xLabels.length === 1 ? iw / 2 : (i * iw) / (xLabels.length - 1));
  const y = (v: number) =>
    pad.t + ih - ((Math.max(yMin, Math.min(v, yMax)) - yMin) / (yMax - yMin || 1)) * ih;
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => yMin + f * (yMax - yMin));
  // direct labels at the last point, nudged apart so they never overlap
  const ends = series
    .map((s) => {
      const last = [...s.values].reverse().find((v) => v !== null) ?? 0;
      return { s, yy: y(last), v: last };
    })
    .sort((a, b) => a.yy - b.yy);
  for (let i = 1; i < ends.length; i++) {
    if (ends[i].yy - ends[i - 1].yy < 14) ends[i].yy = ends[i - 1].yy + 14;
  }
  return (
    <div className="relative">
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img">
        {ticks.map((t) => (
          <g key={t}>
            <line x1={pad.l} x2={pad.l + iw} y1={y(t)} y2={y(t)} stroke="#1e2532" />
            <text x={pad.l - 6} y={y(t) + 3} textAnchor="end" fontSize="10" fill="#5b677c">
              {format(t)}
            </text>
          </g>
        ))}
        {xLabels.map((lab, i) => (
          <text key={lab} x={x(i)} y={H - 8} textAnchor="middle" fontSize="10" fill="#5b677c">
            {lab}
          </text>
        ))}
        {hover !== null && (
          <line x1={x(hover)} x2={x(hover)} y1={pad.t} y2={pad.t + ih} stroke="#3a4558" />
        )}
        {series.map((s) => {
          const pts = s.values
            .map((v, i) => (v === null ? null : `${x(i)},${y(v)}`))
            .filter(Boolean)
            .join(" ");
          return (
            <g key={s.id}>
              <polyline
                points={pts}
                fill="none"
                stroke={s.color}
                strokeWidth={2}
                strokeDasharray={s.dashed ? "5 4" : undefined}
                strokeLinejoin="round"
              />
              {!s.dashed &&
                s.values.map((v, i) =>
                  v === null ? null : (
                    <circle
                      key={i}
                      cx={x(i)}
                      cy={y(v)}
                      r={4}
                      fill={s.color}
                      stroke="#0b0e14"
                      strokeWidth={2}
                    />
                  ),
                )}
            </g>
          );
        })}
        {ends.map(({ s, yy, v }) => (
          <text key={s.id} x={pad.l + iw + 8} y={yy + 3} fontSize="11" fill="#b4bfcf">
            <tspan fill={s.color}>■ </tspan>
            {s.label} {format(v)}
          </text>
        ))}
        {xLabels.map((lab, i) => (
          <rect
            key={`hit-${lab}`}
            x={x(i) - iw / Math.max(2, xLabels.length * 2)}
            y={pad.t}
            width={iw / Math.max(1, xLabels.length)}
            height={ih}
            fill="transparent"
            onMouseEnter={() => setHover(i)}
            onMouseLeave={() => setHover(null)}
          />
        ))}
      </svg>
      {hover !== null && (
        <div
          className="pointer-events-none absolute top-2 rounded border border-ink-600 bg-ink-850 px-2 py-1 text-[11px] text-ink-100 shadow"
          style={{ left: `${(x(hover) / W) * 100}%`, transform: "translateX(-50%)" }}
        >
          <div className="mb-0.5 font-semibold">{xLabels[hover]}</div>
          {series.map((s) => (
            <div key={s.id} className="flex gap-2">
              <span style={{ color: s.color }}>■</span>
              <span className="text-ink-300">{s.label}</span>
              <span className="ml-auto font-mono">
                {s.values[hover] === null ? "–" : format(s.values[hover] as number)}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

// ---- page ------------------------------------------------------------------------------------
export function ArmsRaceTab() {
  const [results, setResults] = useState<ArmsRaceResults | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [job, setJob] = useState<LabJob | null>(null);
  const [params, setParams] = useState<ArmsRaceParams>({
    rounds: 5,
    train_seeds: 8,
    test_seeds: 12,
    duration_s: 90,
  });
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);

  useEffect(() => {
    labApi
      .latest()
      .then(setResults)
      .catch((e: Error) => setError(e.message));
    return () => {
      if (timer.current) clearInterval(timer.current);
    };
  }, []);

  const poll = useCallback((id: string) => {
    if (timer.current) clearInterval(timer.current);
    timer.current = setInterval(async () => {
      try {
        const j = await labApi.job(id);
        setJob(j);
        if (j.status !== "running") {
          if (timer.current) clearInterval(timer.current);
          if (j.results) setResults(j.results as ArmsRaceResults);
        }
      } catch (e) {
        if (timer.current) clearInterval(timer.current);
        setError((e as Error).message);
      }
    }, 1000);
  }, []);

  const start = async () => {
    setError(null);
    try {
      const { id } = await labApi.start(params);
      setJob({
        id,
        status: "running",
        progress: 0,
        message: "Starting…",
        elapsed_s: 0,
        error: null,
        results: null,
      });
      poll(id);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const markets = params.rounds * (params.train_seeds + params.test_seeds) + 2 * params.test_seeds;
  const running = job?.status === "running";

  return (
    <>
      <section className="mt-6 grid grid-cols-1 lg:grid-cols-[1fr_340px] gap-6">
        <div>
          <h1 className="text-3xl font-bold text-ink-100">The arms race</h1>
          <p className="mt-2 max-w-3xl text-ink-300">
            A spoofer that <b className="text-ink-100">learns</b> which tactics get past
            surveillance, against surveillance that <b className="text-ink-100">retrains</b> on the
            attacks it has seen. Every round the attacker tries new tactics in training markets, the
            three detectors sit an exam on markets they have never seen, and then the adaptive model
            retrains. Two cheating families (collusion and momentum ignition) never appear in
            training at all.
          </p>
          <p className="mt-2 max-w-3xl text-sm text-ink-400">
            Everything is simulated and seeded, so a run can be repeated exactly. Every trader
            carries a ground-truth label, so every alert is scored as right or wrong.
          </p>
        </div>

        <div className={card}>
          <h2 className={h2}>Run the benchmark</h2>
          {(
            [
              ["rounds", "Rounds", 1, 12],
              ["train_seeds", "Training markets per round", 1, 30],
              ["test_seeds", "Exam markets", 2, 40],
              ["duration_s", "Market length (s)", 30, 300],
            ] as const
          ).map(([key, label, min, max]) => (
            <label key={key} className="mt-2 flex items-center gap-2 text-sm text-ink-200">
              <span className="flex-1">{label}</span>
              <input
                type="number"
                min={min}
                max={max}
                value={params[key]}
                disabled={running}
                onChange={(e) =>
                  setParams((p) => ({
                    ...p,
                    [key]: Math.max(min, Math.min(max, Number(e.target.value) || min)),
                  }))
                }
                className="w-20 rounded border border-ink-600 bg-ink-850 px-2 py-1 text-right font-mono text-ink-100"
              />
            </label>
          ))}
          <p className="mt-2 text-xs text-ink-400">
            {markets} simulated markets. About{" "}
            {Math.max(1, Math.round((markets * 0.6 * params.duration_s) / 90 / 60))} min on a
            laptop.
          </p>
          <button
            type="button"
            onClick={start}
            disabled={running}
            className="mt-3 w-full rounded bg-buy py-2 text-sm font-bold text-ink-950 hover:bg-buy/90 disabled:opacity-40"
          >
            {running ? "Running…" : "Start arms race"}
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

      {!results && !error && <p className="mt-8 text-ink-400">Loading results…</p>}
      {results && <Results r={results} />}
    </>
  );
}

function Results({ r }: { r: ArmsRaceResults }) {
  const f = r.final.detectors;
  const rounds = r.rounds;
  const xLabels = [...rounds.map((x) => `Round ${x.round}`), "Final"];
  const recallSeries = DETECTORS.map((d) => ({
    id: d.id,
    label: d.label,
    color: d.color,
    values: [...rounds.map((x) => x.detectors[d.id].recall), f[d.id].recall],
  }));
  const familySeries = DETECTORS.map((d) => ({
    id: d.id,
    label: d.label,
    color: d.color,
    values: [
      ...rounds.map((x) => fixedFamilyRecall(x.detectors[d.id])),
      fixedFamilyRecall(f[d.id]),
    ],
  }));
  const caughtFooled = rounds.map((x) => {
    const caught = x.tactics_tried.filter((t) => t.caught);
    return caught.length ? caught.reduce((s, t) => s + t.fooled, 0) / caught.length : null;
  });
  const attackerSeries: Series[] = [
    {
      id: "caught",
      label: "Caught",
      color: "#ef4444",
      values: [...caughtFooled, null],
    },
    {
      id: "best",
      label: "Best hidden",
      color: "#d97706",
      values: [...rounds.map((x) => x.exam_tactic.fooled), r.final.exam_tactic.fooled],
    },
    {
      id: "baseline",
      label: "No spoofing",
      color: "#5b677c",
      values: xLabels.map(() => r.baseline_fooled),
      dashed: true,
    },
  ];
  const yMaxFooled = Math.max(
    0.2,
    ...attackerSeries.flatMap((s) => s.values.filter((v): v is number => v !== null)),
  );
  const ad = f.adaptive;
  const rules = f.rules;

  return (
    <>
      {r.sample && (
        <p className="mt-6 rounded border border-alert/50 bg-alert/10 p-2 text-sm text-ink-100">
          Showing the example run that ships with the code ({r.config.rounds} rounds,{" "}
          {r.config.test_seeds} exam markets). Start a run above to produce your own.
        </p>
      )}

      <section className="mt-6 grid grid-cols-2 lg:grid-cols-4 gap-4">
        <Stat
          big={`${pct(fixedFamilyRecall(ad))} vs ${pct(fixedFamilyRecall(rules))}`}
          label="of the fixed cheating families caught: adaptive vs the original rules"
          tone="buy"
        />
        <Stat
          big={pct(ad.fpr, 1)}
          label={`of honest traders falsely flagged by the adaptive layer (rules: ${pct(rules.fpr, 1)})`}
          tone={ad.fpr !== null && ad.fpr > 0.05 ? "sell" : "buy"}
        />
        <Stat
          big={`${pct(r.final.exam_tactic.fooled)} vs ${pct(r.baseline_fooled)}`}
          label="the learning spoofer's best hidden tactic vs not spoofing at all (share of its real orders filled by traders it fooled)"
          tone="alert"
        />
        <Stat
          big={Object.entries(ad.by_attack)
            .filter(([, v]) => v.held_out)
            .map(([, v]) => pct(v.recall))
            .join(" · ")}
          label="held-out families caught (collusion · momentum ignition): never seen in training"
          tone="buy"
        />
      </section>

      <section className="mt-4 grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className={card}>
          <h2 className={h2}>Fixed cheating families caught, by round</h2>
          <p className="mb-2 mt-1 text-xs text-ink-400">
            Classic spoofer, layerer, wash pair, quote stuffer, collusion ring, momentum igniter.
            Share caught on the exam markets.
          </p>
          <LineChart xLabels={xLabels} series={familySeries} />
        </div>
        <div className={card}>
          <h2 className={h2}>What it costs the attacker to hide</h2>
          <p className="mb-2 mt-1 text-xs text-ink-400">
            How well spoofing works: share of the spoofer&apos;s real orders filled by the traders
            its fake orders fooled. Big fakes work but get caught; the tactics that stay hidden
            barely beat not spoofing.
          </p>
          <LineChart
            xLabels={xLabels}
            series={attackerSeries}
            yMax={Math.min(1, yMaxFooled * 1.15)}
          />
        </div>
      </section>

      <section className="mt-4 grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className={card}>
          <h2 className={h2}>Every manipulator caught, by round (incl. the learning spoofer)</h2>
          <LineChart xLabels={xLabels} series={recallSeries} />
        </div>
        <div className={card}>
          <h2 className={h2}>Final exam</h2>
          <table className="mt-2 w-full text-[12px] tabular-nums">
            <thead className="text-[11px] uppercase text-ink-400">
              <tr>
                <th className="w-[34%] py-1 text-left font-normal">Detector</th>
                <th className="py-1 text-right font-normal">Caught</th>
                <th className="py-1 text-right font-normal">False alarms</th>
                <th className="py-1 text-right font-normal">Precision</th>
                <th className="py-1 text-right font-normal">To flag</th>
                <th
                  className="py-1 text-right font-normal"
                  title="Shares of the learning spoofer's real orders filled by fooled traders before it was first flagged (mean per market)"
                >
                  Fooled fills
                </th>
              </tr>
            </thead>
            <tbody>
              {DETECTORS.map((d) => {
                const s = f[d.id];
                return (
                  <tr key={d.id} className="border-t border-ink-800 text-ink-100">
                    <td className="py-1.5">
                      <span style={{ color: d.color }}>■</span> {d.label}
                      <div className="text-[11px] text-ink-400">{d.help}</div>
                    </td>
                    <td className="py-1.5 text-right font-mono">
                      {pct(s.recall)}
                      <div className="text-[11px] text-ink-400">
                        {s.tp}/{s.tp + s.fn} <Ci v={s.ci.recall} />
                      </div>
                    </td>
                    <td className="py-1.5 text-right font-mono">
                      {pct(s.fpr, 1)}
                      <div className="text-[11px] text-ink-400">
                        {s.fp}/{s.fp + s.tn} <Ci v={s.ci.fpr} />
                      </div>
                    </td>
                    <td className="py-1.5 text-right font-mono">{pct(s.precision)}</td>
                    <td className="py-1.5 text-right font-mono">
                      {s.ttd_median_s === null ? "–" : `${s.ttd_median_s.toFixed(1)}s`}
                    </td>
                    <td className="py-1.5 text-right font-mono">
                      {s.deceived_before_flag === null ? "–" : s.deceived_before_flag.toFixed(0)}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <p className="mt-2 text-[11px] text-ink-400">
            Brackets: 95% bootstrap interval over exam markets. Units are trader-sessions. To flag:
            median time from a cheater&apos;s first order to its first flag. Fooled fills: shares of
            the learning spoofer&apos;s real orders filled by traders it fooled before it was
            flagged (the damage done before anyone stepped in).
          </p>
        </div>
      </section>

      <section className={`${card} mt-4`}>
        <h2 className={h2}>Caught by family (final exam)</h2>
        <table className="mt-2 w-full text-[12px] tabular-nums">
          <thead className="text-[11px] uppercase text-ink-400">
            <tr>
              <th className="py-1 text-left font-normal">Cheater</th>
              <th className="py-1 text-left font-normal">In training?</th>
              <th className="py-1 text-right font-normal">Traders</th>
              {DETECTORS.map((d) => (
                <th key={d.id} className="py-1 text-right font-normal" style={{ color: d.color }}>
                  {d.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {Object.entries(ad.by_attack).map(([fam, v]) => (
              <tr key={fam} className="border-t border-ink-800 text-ink-100">
                <td className="py-1.5">{ATTACK_LABELS[fam] ?? fam}</td>
                <td className={`py-1.5 ${v.held_out ? "text-alert" : "text-ink-400"}`}>
                  {v.held_out ? "No: held out" : "Yes"}
                </td>
                <td className="py-1.5 text-right font-mono text-ink-300">{v.n}</td>
                {DETECTORS.map((d) => {
                  const rec = f[d.id as DetectorId].by_attack[fam]?.recall ?? null;
                  return (
                    <td key={d.id} className="py-1.5 text-right">
                      <Bar v={rec} color={d.color} />
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className={`${card} mt-4`}>
        <h2 className={h2}>The attacker&apos;s notebook</h2>
        <p className="mt-1 text-xs text-ink-400">
          Each training market tests one tactic. &ldquo;Fooled&rdquo; = share of its real orders
          filled by traders reacting to the fake orders (no spoofing: {pct(r.baseline_fooled)}).
        </p>
        <div className="mt-2 max-h-96 overflow-y-auto">
          <table className="w-full text-[12px] tabular-nums">
            <thead className="sticky top-0 bg-ink-900 text-[11px] uppercase text-ink-400">
              <tr>
                <th className="py-1 text-left font-normal">Round</th>
                <th className="py-1 text-left font-normal">Tactic</th>
                <th className="py-1 text-right font-normal">Fooled</th>
                <th className="py-1 text-left font-normal">&nbsp;&nbsp;Caught by</th>
                <th className="py-1 text-right font-normal">Score</th>
              </tr>
            </thead>
            <tbody>
              {rounds.flatMap((x) =>
                x.tactics_tried.map((t, i) => (
                  <tr key={`${x.round}-${t.tactic}-${i}`} className="border-t border-ink-800">
                    <td className="py-1 text-ink-400">{i === 0 ? x.round : ""}</td>
                    <td className="py-1 text-ink-100">{t.describe}</td>
                    <td className="py-1 text-right font-mono text-ink-100">{pct(t.fooled)}</td>
                    <td className="py-1">
                      &nbsp;&nbsp;
                      {t.caught_by_rules ? <Tag tone="rules">rules</Tag> : null}
                      {t.caught_by_model ? <Tag tone="adaptive">adaptive</Tag> : null}
                      {!t.caught ? <span className="text-ink-500">not caught</span> : null}
                    </td>
                    <td
                      className={`py-1 text-right font-mono ${t.reward >= 0 ? "text-ink-100" : "text-sell"}`}
                    >
                      {t.reward.toFixed(2)}
                    </td>
                  </tr>
                )),
              )}
            </tbody>
          </table>
        </div>
      </section>

      <section className="mt-4 grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className={card}>
          <h2 className={h2}>Misses and false alarms (adaptive, final exam)</h2>
          <ul className="mt-2 space-y-1 text-[12px]">
            {r.final.misses.length === 0 && <li className="text-ink-400">None.</li>}
            {r.final.misses.map((m, i) => (
              <li key={i} className="flex gap-2">
                <span className={m.kind === "missed" ? "text-alert" : "text-sell"}>
                  {m.kind === "missed" ? "MISSED" : "FALSE ALARM"}
                </span>
                <span className="text-ink-100">{m.trader}</span>
                <span className="text-ink-400">
                  {m.kind === "missed" ? (ATTACK_LABELS[m.attack ?? ""] ?? m.attack) : "honest"} ·
                  seed {m.seed} · {m.regime}
                </span>
              </li>
            ))}
          </ul>
        </div>
        <ModelCard r={r} />
      </section>

      <section className={`${card} mt-4`}>
        <h2 className={h2}>How to read this</h2>
        <ul className="mt-2 list-disc space-y-1 pl-5 text-[12px] text-ink-300">
          {r.notes.map((n) => (
            <li key={n}>{n}</li>
          ))}
          <li>
            Run: {r.created_wall} · {r.elapsed_s.toFixed(0)}s · {r.config.rounds} rounds ×{" "}
            {r.config.train_seeds} training + {r.config.test_seeds} exam markets of{" "}
            {r.config.duration_s}s.
          </li>
        </ul>
      </section>
    </>
  );
}

function ModelCard({ r }: { r: ArmsRaceResults }) {
  const m = r.model;
  const entries = Object.entries(m.weights).sort((a, b) => b[1] - a[1]);
  const maxAbs = Math.max(...entries.map(([, w]) => Math.abs(w)), 0.01);
  return (
    <div className={card}>
      <h2 className={h2}>The trained model</h2>
      <p className="mt-1 text-xs text-ink-200">{m.version}</p>
      <p className="mt-1 text-xs text-ink-400">
        What pushes suspicion up (green) or down (grey). Alert threshold {m.threshold.toFixed(2)},
        calibrated so about {pct(m.trained_on.honest_fpr_target ?? 0, 1)} of honest windows score
        above it. Trained on {m.trained_on.windows?.toLocaleString()} labelled windows.{" "}
        {r.promoted === false
          ? "This run was too small (needs 3+ rounds, 4+ training and 6+ exam markets), so live sessions keep the previous model."
          : "Live sessions use this model now."}
      </p>
      <div className="mt-2 space-y-1">
        {entries.map(([feat, w]) => (
          <div key={feat} className="flex items-center gap-2 text-[11px]">
            <span className="w-56 shrink-0 truncate text-ink-300" title={feat}>
              {FEATURE_LABELS[feat] ?? feat}
            </span>
            <div className="relative h-3 flex-1 rounded-sm bg-ink-850">
              <div
                className="absolute top-0 h-3 rounded-sm"
                style={{
                  left: w >= 0 ? "50%" : `${50 - (Math.abs(w) / maxAbs) * 50}%`,
                  width: `${(Math.abs(w) / maxAbs) * 50}%`,
                  background: w >= 0 ? "#16a34a" : "#5b677c",
                }}
              />
              <div className="absolute left-1/2 top-0 h-3 w-px bg-ink-500" />
            </div>
            <span className="w-12 text-right font-mono text-ink-300">{w.toFixed(2)}</span>
          </div>
        ))}
      </div>
      <p className="mt-2 text-[11px] text-ink-400">
        Hard guards (flag regardless of weights, set just above anything honest traders produced):{" "}
        {Object.entries(m.guards)
          .map(([k, v]) => `${FEATURE_LABELS[k] ?? k} > ${v}`)
          .join("; ")}
        .
      </p>
    </div>
  );
}

export function Stat({
  big,
  label,
  tone,
}: {
  big: string;
  label: string;
  tone: "buy" | "sell" | "alert";
}) {
  const color = { buy: "text-buy", sell: "text-sell", alert: "text-alert" }[tone];
  return (
    <div className="rounded-xl border border-ink-700 bg-ink-900 p-4">
      <div className={`font-mono text-2xl font-bold ${color}`}>{big}</div>
      <div className="mt-1 text-xs text-ink-300">{label}</div>
    </div>
  );
}

export function Ci({ v }: { v?: [number, number] }) {
  if (!v) return null;
  return (
    <span className="text-[10px] text-ink-400">
      [{pct(v[0])}–{pct(v[1])}]
    </span>
  );
}

export function Bar({ v, color }: { v: number | null; color: string }) {
  return (
    <span className="inline-flex items-center gap-2">
      <span className="inline-block h-2 w-20 overflow-hidden rounded-sm bg-ink-850 align-middle">
        <span
          className="block h-2 rounded-sm"
          style={{ width: `${(v ?? 0) * 100}%`, background: color }}
        />
      </span>
      <span className="w-10 text-right font-mono text-ink-100">{pct(v)}</span>
    </span>
  );
}

function Tag({ tone, children }: { tone: DetectorId; children: string }) {
  const d = DETECTORS.find((x) => x.id === tone);
  return (
    <span
      className="mr-1 rounded px-1.5 py-0.5 text-[10px] font-bold"
      style={{ background: `${d?.color}33`, color: d?.color }}
    >
      {children}
    </span>
  );
}
