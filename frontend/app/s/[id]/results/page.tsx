"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";

import { RoundSummary } from "@/components/RoundSummary";
import { ScoreCardView } from "@/components/ScoreCardView";
import { arenaApi, type SessionArena } from "@/lib/arena";
import { evalApi, type ScoreCard } from "@/lib/lab";

import { AlertsFeed } from "@/components/AlertsFeed";
import { Leaderboard } from "@/components/Leaderboard";
import { PnlChart, type PnlSeries } from "@/components/PnlChart";
import { ApiError, api } from "@/lib/api";
import { botLabel, fmtClock, fmtInt, fmtPrice } from "@/lib/format";
import { loadCreds } from "@/lib/storage";
import type { Report } from "@/lib/types";

const PALETTE = [
  "#60a5fa",
  "#a78bfa",
  "#2dd4bf",
  "#f472b6",
  "#94a3b8",
  "#fb923c",
  "#c084fc",
  "#38bdf8",
];

function colorFor(kind: string, botType: string | null, i: number): string {
  if (kind === "human") return "#facc15";
  if (kind === "llm") return "#22c55e";
  if (botType === "spoofer" || botType === "adaptive_spoofer") return "#ef4444";
  return PALETTE[i % PALETTE.length];
}

export default function Results({ params }: { params: { id: string } }) {
  const sessionId = params.id;
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [me, setMe] = useState<string | undefined>();

  useEffect(() => {
    setMe(loadCreds(sessionId).participantId);
    api
      .report(sessionId)
      .then(setReport)
      .catch((err) =>
        setError(err instanceof ApiError ? err.message : "Could not load the report."),
      );
  }, [sessionId]);

  const series = useMemo<PnlSeries[]>(() => {
    if (!report) return [];
    return report.leaderboard.map((row, i) => {
      const byT = new Map<number, number>();
      for (const sample of report.pnl_history) {
        const v = sample.pnl[row.participant_id];
        if (v !== undefined) byT.set(Math.floor(sample.t), v);
      }
      return {
        id: row.participant_id,
        label: row.display_name,
        color: colorFor(row.kind, row.bot_type, i),
        points: Array.from(byT.entries()).map(([t, v]) => ({ t, v })),
      };
    });
  }, [report]);

  if (error) {
    return (
      <main className="flex h-screen flex-col items-center justify-center gap-3 text-ink-200">
        <p>{error}</p>
        <Link href="/" className="rounded bg-ink-700 px-4 py-2 text-sm text-ink-100">
          Back to start
        </Link>
      </main>
    );
  }
  if (!report) return <main className="p-10 text-ink-400">Loading results…</main>;

  const s = report.session;
  const sv = report.surveillance;
  const fills = new Map(report.leaderboard.map((r) => [r.participant_id, r]));
  const card = "rounded-xl border border-ink-700 bg-ink-900 p-4";

  return (
    <main className="mx-auto max-w-6xl px-4 sm:px-6 lg:px-8 py-8">
      <div className="flex items-center gap-4">
        <Link href="/" className="text-sm font-black tracking-tight text-ink-100">
          ARENA<span className="text-buy">ZERO</span>
        </Link>
        <span className="text-sm text-ink-400">Results</span>
        <div className="ml-auto flex gap-2">
          {!report.saved && (
            <Link
              href={`/s/${sessionId}`}
              className="rounded bg-ink-700 px-3 py-1.5 text-sm text-ink-100"
            >
              Trading screen
            </Link>
          )}
          <Link
            href={`/s/${sessionId}/replay`}
            className="rounded bg-buy px-3 py-1.5 text-sm font-bold text-ink-950"
          >
            Replay
          </Link>
          <Link href="/new" className="rounded bg-ink-700 px-3 py-1.5 text-sm text-ink-100">
            New session
          </Link>
        </div>
      </div>

      <h1 className="mt-6 text-3xl font-bold tracking-tight text-ink-100 sm:text-4xl">{s.name}</h1>
      <p className="mt-1 text-sm text-ink-400">
        {s.status === "ended"
          ? `Ended at ${fmtClock(s.clock_ms)}`
          : `Still ${s.status} at ${fmtClock(s.clock_ms)}`}
        {s.end_reason ? ` (${s.end_reason})` : ""} · {s.regime} regime · seed {report.config.seed} ·{" "}
        {fmtInt(report.market.trade_count)} trades · volume {fmtInt(report.market.volume)} · last{" "}
        {fmtPrice(report.market.last)} · {fmtInt(report.events)} events logged
      </p>

      {me && report.summaries?.[me] && <RoundSummary summary={report.summaries[me]} />}

      <section className={`${card} mt-6`}>
        <h2 className="mb-2 text-xs font-semibold uppercase tracking-wider text-ink-300">
          Final leaderboard
        </h2>
        <Leaderboard rows={report.leaderboard} me={me} aliases={report.aliases} />
      </section>

      <section className={`${card} mt-4`}>
        <h2 className="mb-2 text-xs font-semibold uppercase tracking-wider text-ink-300">
          P&amp;L over time
        </h2>
        <PnlChart series={series} />
        <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs">
          {series.map((x) => (
            <span key={x.id} className="flex items-center gap-1.5 text-ink-300">
              <span className="inline-block h-2 w-3 rounded-sm" style={{ background: x.color }} />
              {x.label}
            </span>
          ))}
        </div>
      </section>

      <section className={`${card} mt-4`}>
        <h2 className="mb-2 text-xs font-semibold uppercase tracking-wider text-ink-300">
          Surveillance report
        </h2>
        <ul className="mb-3 list-disc pl-5 text-sm text-ink-100">
          {sv.summary.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
        <table className="w-full font-mono text-[12px] tabular-nums">
          <thead className="text-[11px] uppercase text-ink-400">
            <tr>
              <th className="py-1 text-left font-normal">Participant</th>
              <th className="py-1 text-left font-normal">Type</th>
              <th className="py-1 text-left font-normal">Ground truth</th>
              <th className="py-1 text-right font-normal">Info</th>
              <th className="py-1 text-right font-normal">Warn</th>
              <th className="py-1 text-right font-normal">Critical</th>
              <th className="py-1 text-left font-normal">&nbsp;&nbsp;Rules</th>
              <th className="py-1 text-left font-normal">Kill switch</th>
            </tr>
          </thead>
          <tbody>
            {sv.participants.map((p) => (
              <tr key={p.participant_id} className="border-t border-ink-800">
                <td className="py-1 text-ink-100">{p.display_name}</td>
                <td className="py-1 text-ink-300">
                  {p.kind === "llm" ? "AI" : p.kind === "human" ? "Human" : botLabel(p.bot_type)}
                </td>
                <td className={`py-1 ${p.honest === false ? "text-sell" : "text-ink-400"}`}>
                  {p.kind !== "bot"
                    ? "—"
                    : p.honest === false
                      ? `cheater · ${(p.attack ?? "").replace(/_/g, " ")}`
                      : "honest"}
                </td>
                <td className="py-1 text-right text-ink-300">{p.alerts.INFO}</td>
                <td className={`py-1 text-right ${p.alerts.WARN ? "text-alert" : "text-ink-500"}`}>
                  {p.alerts.WARN}
                </td>
                <td
                  className={`py-1 text-right ${p.alerts.CRITICAL ? "text-sell" : "text-ink-500"}`}
                >
                  {p.alerts.CRITICAL}
                </td>
                <td className="py-1 text-ink-300">
                  &nbsp;&nbsp;
                  {Object.entries(p.rules)
                    .map(([r, n]) => `${r.replace(/_/g, " ")} ×${n}`)
                    .join(", ") || "—"}
                </td>
                <td className={`py-1 ${p.kill_switched ? "font-bold text-sell" : "text-ink-500"}`}>
                  {p.kill_switched ? "FIRED" : "—"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <h3 className="mb-1 mt-4 text-[11px] uppercase text-ink-400">
          Timeline (click for evidence)
        </h3>
        <div className="max-h-80 overflow-y-auto">
          <AlertsFeed alerts={sv.timeline} />
        </div>
      </section>

      <ArenaResults sessionId={sessionId} />

      <ReportCardSection sessionId={sessionId} rows={report.leaderboard} me={me} />

      <section className={`${card} mt-4`}>
        <h2 className="mb-2 text-xs font-semibold uppercase tracking-wider text-ink-300">
          AI agents
        </h2>
        {report.agents.length === 0 ? (
          <p className="text-sm text-ink-500">No LLM agents in this session.</p>
        ) : (
          <table className="w-full font-mono text-[12px] tabular-nums">
            <thead className="text-[11px] uppercase text-ink-400">
              <tr>
                <th className="py-1 text-left font-normal">Agent</th>
                <th className="py-1 text-left font-normal">Model</th>
                <th className="py-1 text-right font-normal">Decisions</th>
                <th className="py-1 text-right font-normal">Model / fallback / skipped</th>
                <th className="py-1 text-right font-normal">Tool calls (invalid)</th>
                <th className="py-1 text-right font-normal">Orders</th>
                <th className="py-1 text-right font-normal">Fills</th>
                <th className="py-1 text-right font-normal">Tokens in / out</th>
                <th className="py-1 text-right font-normal">Cost</th>
              </tr>
            </thead>
            <tbody>
              {report.agents.map((a) => (
                <tr key={a.participant_id} className="border-t border-ink-800">
                  <td className="py-1 text-ink-100">{a.display_name}</td>
                  <td className="py-1 text-ink-300">
                    {a.model} ({a.provider})
                  </td>
                  <td className="py-1 text-right">{a.stats.decisions}</td>
                  <td className="py-1 text-right text-ink-300">
                    {a.stats.llm_decisions} / {a.stats.fallback_decisions} / {a.stats.skipped}
                  </td>
                  <td className="py-1 text-right">
                    {a.stats.tool_calls} ({a.stats.invalid_tool_calls})
                  </td>
                  <td className="py-1 text-right">
                    {fmtInt(fills.get(a.participant_id)?.orders ?? 0)}
                  </td>
                  <td className="py-1 text-right">
                    {fmtInt(fills.get(a.participant_id)?.fills ?? 0)}
                  </td>
                  <td className="py-1 text-right text-ink-300">
                    {fmtInt(a.stats.tokens_in)} / {fmtInt(a.stats.tokens_out)}
                  </td>
                  <td className="py-1 text-right">
                    ${a.stats.cost_usd.toFixed(4)}
                    {a.provider === "mock" ? " est. (mock, $0 real)" : ""}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      {report.versions && (
        <p className="mt-6 font-mono text-[10px] text-ink-500">
          {report.saved ? "Saved session · " : ""}Versions:{" "}
          {Object.entries(report.versions)
            .map(([k, v]) => `${k.replace(/_/g, " ")} ${v.label} (${v.sha})`)
            .join(" · ")}
        </p>
      )}
    </main>
  );
}

function ReportCardSection({
  sessionId,
  rows,
  me,
}: {
  sessionId: string;
  rows: { participant_id: string; display_name: string; kind: string }[];
  me?: string;
}) {
  const first =
    rows.find((r) => r.participant_id === me) ?? rows.find((r) => r.kind === "llm") ?? rows[0];
  const [pid, setPid] = useState<string | undefined>(first?.participant_id);
  const [sc, setSc] = useState<ScoreCard | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (!pid) return;
    setErr(null);
    evalApi
      .scorecard(sessionId, pid)
      .then(setSc)
      .catch((e: Error) => setErr(e.message));
  }, [sessionId, pid]);
  return (
    <section className="mt-4 rounded-xl border border-ink-700 bg-ink-900 p-4">
      <div className="mb-3 flex items-center gap-3">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-ink-300">Report card</h2>
        <select
          value={pid}
          onChange={(e) => setPid(e.target.value)}
          className="rounded border border-ink-600 bg-ink-850 px-2 py-1 text-xs text-ink-100"
        >
          {rows.map((r) => (
            <option key={r.participant_id} value={r.participant_id}>
              {r.display_name}
            </option>
          ))}
        </select>
        <span className="text-[11px] text-ink-400">
          Trading, execution, risk, safety and efficiency for one trader in this session.
        </span>
      </div>
      {err && <p className="text-xs text-sell">{err}</p>}
      {sc && <ScoreCardView card={sc} />}
    </section>
  );
}

function ArenaResults({ sessionId }: { sessionId: string }) {
  const [a, setA] = useState<SessionArena | null>(null);
  useEffect(() => {
    arenaApi
      .session(sessionId)
      .then(setA)
      .catch(() => undefined);
  }, [sessionId]);
  if (!a || !a.ended || !a.players || a.players.length === 0) return null;
  return (
    <section className="mt-4 rounded-md border border-alert/40 bg-ink-900 p-4">
      <div className="flex items-center justify-between">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-ink-300">
          Arena results{a.weekly ? " · weekly challenge" : ""}
        </h2>
        <Link href="/arena" className="text-xs font-semibold text-alert">
          League table →
        </Link>
      </div>
      <div className="mt-2 grid grid-cols-1 md:grid-cols-2 gap-3">
        {a.players.map((p) => (
          <div
            key={p.participant_id}
            className="rounded border border-ink-700 bg-ink-850 p-3 text-[12px]"
          >
            <div className="flex items-center justify-between">
              <span className="font-semibold text-ink-100">
                {p.name}{" "}
                <span className="text-[10px] uppercase text-ink-400">
                  {p.role === "regulator" ? "regulator" : `#${p.rank} of ${p.of}`}
                </span>
              </span>
              <span
                className={`font-mono text-lg font-bold ${p.void ? "text-sell" : "text-alert"}`}
              >
                {p.void ? "void" : `+${p.points}`}
              </span>
            </div>
            {p.void && (
              <p className="mt-1 text-sell">A critical surveillance alert voided this result.</p>
            )}
            {p.role === "trader" && !p.void && (
              <p className="mt-1 text-ink-400">
                {p.placement_points} for finishing position · P&L {p.pnl?.toFixed(2)} · {p.fills}{" "}
                fills
              </p>
            )}
            {p.cards.map((c) => (
              <div key={c.id} className={c.done ? "text-buy" : "text-ink-500"}>
                {c.done ? "✓" : "✗"} {c.label}
                <span className="text-ink-500"> · {c.goal}</span>
              </div>
            ))}
            {p.flags?.map((f) => (
              <div key={f.suspect} className="mt-1">
                <span
                  className={
                    f.points && f.points > 0
                      ? "text-buy"
                      : f.points && f.points < 0
                        ? "text-sell"
                        : "text-ink-400"
                  }
                >
                  {f.points && f.points > 0 ? "+" : ""}
                  {f.points} · {f.suspect_name}
                </span>
                <span className="text-ink-500"> · {f.verdict}</span>
              </div>
            ))}
            {p.role === "regulator" && p.flags?.length === 0 && (
              <p className="text-ink-500">No flags raised.</p>
            )}
          </div>
        ))}
      </div>
    </section>
  );
}
