"use client";

import { fmtClock, fmtInt, fmtPrice } from "@/lib/format";
import type { TapeTrade } from "@/lib/types";

/** Most recent trades first. The tape is anonymous, as on a real exchange. */
export function TradeTape({ trades }: { trades: TapeTrade[] }) {
  return (
    <section className="flex h-full flex-col rounded-md border border-ink-700 bg-ink-900">
      <header className="flex items-center justify-between border-b border-ink-700 px-3 py-2">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-ink-300">Trade tape</h2>
      </header>
      <div className="flex px-3 py-1 text-[11px] uppercase text-ink-400">
        <span className="w-14">Time</span>
        <span className="w-20 text-right">Price</span>
        <span className="flex-1 text-right">Qty</span>
      </div>
      <div className="min-h-0 flex-1 overflow-hidden font-mono text-[12px] tabular-nums">
        {trades.length === 0 ? (
          <p className="px-3 py-2 text-ink-500">No trades yet</p>
        ) : (
          trades.map((t) => (
            <div
              key={t.id}
              className={`flex h-5 items-center px-3 ${t.aggressor === "BUY" ? "animate-flash-buy" : "animate-flash-sell"}`}
            >
              <span className="w-14 text-ink-400">{fmtClock(t.ts_ms)}</span>
              <span
                className={`w-20 text-right ${t.aggressor === "BUY" ? "text-buy" : "text-sell"}`}
              >
                {fmtPrice(t.price)}
              </span>
              <span className="flex-1 text-right text-ink-100">{fmtInt(t.qty)}</span>
            </div>
          ))
        )}
      </div>
    </section>
  );
}
