"use client";

import { fmtPrice, fmtSigned, pnlClass } from "@/lib/format";
import type { RoundSummary as Summary, TradeTrip } from "@/lib/types";

function trip(t: TradeTrip | null, label: string) {
  if (!t) return null;
  const what =
    t.side === "long"
      ? `Bought ${t.qty} at ${fmtPrice(t.entry)}, ${t.open ? "still held at" : "sold at"} ${fmtPrice(t.exit)}`
      : `Sold ${t.qty} at ${fmtPrice(t.entry)}, ${t.open ? "still short at" : "bought back at"} ${fmtPrice(t.exit)}`;
  return (
    <div className="rounded-lg border border-ink-700 bg-ink-850 p-3">
      <div className="text-[11px] uppercase tracking-wider text-ink-400">{label}</div>
      <div className={`mt-1 font-mono text-xl font-bold ${pnlClass(t.pnl)}`}>
        {fmtSigned(t.pnl)}
      </div>
      <div className="mt-1 text-xs text-ink-300">{what}</div>
    </div>
  );
}

/** "Your round": profit, rank, best and worst trade, who cheated and how, and one tip. */
export function RoundSummary({ summary }: { summary: Summary }) {
  const { me } = summary;
  const regulator = me.role === "regulator";
  return (
    <section className="mt-6 rounded-xl border border-buy/40 bg-ink-900 p-5">
      <div className="text-[11px] font-semibold uppercase tracking-wider text-buy">Your round</div>
      <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {regulator ? (
          <div className="rounded-lg border border-ink-700 bg-ink-850 p-3 sm:col-span-2">
            <div className="text-[11px] uppercase tracking-wider text-ink-400">Your calls</div>
            {summary.flags.length === 0 ? (
              <p className="mt-1 text-sm text-ink-300">You didn&apos;t flag anyone.</p>
            ) : (
              summary.flags.map((f, i) => (
                <p key={i} className="mt-1 text-sm">
                  <span className="font-semibold text-ink-100">{f.suspect_name}</span>{" "}
                  <span
                    className={
                      f.points > 0 ? "text-buy" : f.points < 0 ? "text-sell" : "text-ink-300"
                    }
                  >
                    {f.verdict} ({f.points > 0 ? "+" : ""}
                    {f.points})
                  </span>
                </p>
              ))
            )}
          </div>
        ) : (
          <>
            <div className="rounded-lg border border-ink-700 bg-ink-850 p-3">
              <div className="text-[11px] uppercase tracking-wider text-ink-400">Your profit</div>
              <div className={`mt-1 font-mono text-3xl font-bold ${pnlClass(me.pnl)}`}>
                {fmtSigned(me.pnl)}
              </div>
              <div className="mt-1 text-xs text-ink-400">
                {me.fills} fills · finished {me.position > 0 ? "+" : ""}
                {me.position} shares
              </div>
            </div>
            <div className="rounded-lg border border-ink-700 bg-ink-850 p-3">
              <div className="text-[11px] uppercase tracking-wider text-ink-400">Your rank</div>
              <div className="mt-1 font-mono text-3xl font-bold text-ink-100">
                {me.rank ?? "–"}
                <span className="text-base text-ink-400"> of {me.of}</span>
              </div>
              <div className="mt-1 text-xs text-ink-400">traders, bots and AI, by profit</div>
            </div>
            {trip(summary.best_trade, "Best trade")}
            {trip(summary.worst_trade, "Worst trade")}
          </>
        )}
      </div>
      {summary.cheaters.length > 0 && (
        <div className="mt-4 rounded-lg border border-sell/40 bg-sell/5 p-3">
          <div className="text-[11px] uppercase tracking-wider text-sell">Who cheated</div>
          {summary.cheaters.map((c) => (
            <p key={c.name} className="mt-1 text-sm text-ink-200">
              <b className="text-ink-100">{c.alias ? `${c.alias} was ${c.name}` : c.name}</b>. It{" "}
              {c.how}.{" "}
              {c.first_alert_s !== null
                ? `Surveillance first flagged it at ${Math.round(c.first_alert_s)}s`
                : "Surveillance didn't flag it this round"}
              {c.killed_s !== null ? ` and blocked it at ${Math.round(c.killed_s)}s.` : "."}
            </p>
          ))}
        </div>
      )}
      <p className="mt-4 text-sm text-ink-200">
        <span className="mr-2 rounded bg-alert/20 px-1.5 py-0.5 text-[10px] font-bold text-alert">
          TIP
        </span>
        {summary.tip}
      </p>
    </section>
  );
}
