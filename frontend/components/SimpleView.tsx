"use client";

import { useState, type ReactNode } from "react";

import { ApiError, api } from "@/lib/api";
import { explainReject, fmtClock, fmtPrice, fmtSigned, pnlClass } from "@/lib/format";
import type { Account, Book, Candle, LeaderboardRow, SessionClock } from "@/lib/types";

import { PriceChart } from "./PriceChart";
import { TIPS, Tip, term } from "./Tip";
import { useToast } from "./Toasts";

const SIZES = [5, 10, 25];

/** Beginner view: the chart, two big buttons, your profit and the clock. Nothing else. */
export function SimpleView({
  sessionId,
  token,
  session,
  book,
  candles,
  version,
  account,
  leaderboard,
  me,
  disabledReason,
  overlay,
}: {
  sessionId: string;
  token: string;
  session: SessionClock | null;
  book: Book | null;
  candles: Candle[];
  version: number;
  account: Account | null;
  leaderboard: LeaderboardRow[];
  me?: string;
  disabledReason: string | null;
  /** Shown over the chart, e.g. the round's goal before Start. */
  overlay?: ReactNode;
}) {
  const toast = useToast();
  const [size, setSize] = useState(10);
  const [busy, setBusy] = useState(false);
  const rank = leaderboard.findIndex((r) => r.participant_id === me) + 1;
  const position = account?.position ?? 0;

  const trade = async (side: "BUY" | "SELL", qty: number) => {
    if (qty <= 0) return;
    setBusy(true);
    try {
      const res = await api.placeOrder(sessionId, token, { side, type: "MARKET", qty });
      if (res.status === "REJECTED") toast(explainReject(res.reject_reason), "error");
      else if (res.filled_qty)
        toast(`${side === "BUY" ? "Bought" : "Sold"} ${res.filled_qty}`, "success");
      else toast("Nothing filled: no one to trade with right now.", "warn");
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Order failed.", "error");
    } finally {
      setBusy(false);
    }
  };

  const off = busy || disabledReason !== null;
  return (
    <div className="grid min-h-0 flex-1 grid-cols-1 gap-3 p-3 lg:grid-cols-[minmax(0,1fr)_340px]">
      <div className="relative h-[360px] min-h-0 lg:h-auto">
        <PriceChart candles={candles} version={version} />
        {overlay}
      </div>
      <div className="flex min-h-0 flex-col gap-3">
        <div className="rounded-xl border border-ink-700 bg-ink-900 p-4 text-center">
          <div className="text-[11px] uppercase tracking-wider text-ink-400">Time left</div>
          <div className="font-mono text-4xl font-bold tabular-nums text-ink-100">
            {session ? fmtClock(session.remaining_ms) : "—:—"}
          </div>
          <div className="mt-1 font-mono text-sm text-ink-300">Price {fmtPrice(book?.last)}</div>
        </div>
        <div className="rounded-xl border border-ink-700 bg-ink-900 p-4 text-center">
          <div className="text-[11px] uppercase tracking-wider text-ink-400">
            <Tip text={TIPS.pnl}>
              <span className={term}>Your profit</span>
            </Tip>
          </div>
          <div
            className={`font-mono text-4xl font-bold tabular-nums ${pnlClass(account?.total_pnl ?? 0)}`}
          >
            {account ? fmtSigned(account.total_pnl) : "0.00"}
          </div>
          <div className="mt-1 text-sm text-ink-300">
            <Tip text={TIPS.position}>
              <span className={term}>You hold {position > 0 ? `+${position}` : position}</span>
            </Tip>{" "}
            {rank > 0 && (
              <span className="text-ink-400">
                · rank {rank} of {leaderboard.length}
              </span>
            )}
          </div>
        </div>
        <div className="rounded-xl border border-ink-700 bg-ink-900 p-4">
          <div className="mb-2 flex items-center justify-center gap-1 text-xs text-ink-400">
            Shares per trade
            {SIZES.map((n) => (
              <button
                key={n}
                type="button"
                onClick={() => setSize(n)}
                className={`rounded px-2.5 py-1 font-mono ${size === n ? "bg-ink-600 text-ink-100" : "bg-ink-800 text-ink-300 hover:bg-ink-700"}`}
              >
                {n}
              </button>
            ))}
          </div>
          <div className="grid grid-cols-2 gap-2">
            <button
              type="button"
              disabled={off}
              onClick={() => trade("BUY", size)}
              className="rounded-lg bg-buy py-5 text-xl font-black text-ink-950 hover:bg-buy/90 disabled:opacity-40"
            >
              Buy {size}
            </button>
            <button
              type="button"
              disabled={off}
              onClick={() => trade("SELL", size)}
              className="rounded-lg bg-sell py-5 text-xl font-black text-ink-950 hover:bg-sell/90 disabled:opacity-40"
            >
              Sell {size}
            </button>
          </div>
          <button
            type="button"
            disabled={off || position === 0}
            onClick={() => trade(position > 0 ? "SELL" : "BUY", Math.abs(position))}
            className="mt-2 w-full rounded-lg border border-ink-600 py-2 text-sm font-semibold text-ink-100 hover:bg-ink-800 disabled:opacity-40"
          >
            {position === 0 ? "You're flat" : `Close my ${Math.abs(position)} shares`}
          </button>
          <p className="mt-2 text-center text-[11px] text-ink-400">
            {disabledReason ??
              "Buy low, sell higher, and finish close to zero shares. Switch to Pro view to place limit orders and earn the spread."}
          </p>
        </div>
      </div>
    </div>
  );
}
