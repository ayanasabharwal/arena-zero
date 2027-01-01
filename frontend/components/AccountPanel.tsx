"use client";

import { ApiError, api } from "@/lib/api";
import { explainReject, fmtInt, fmtMoney, fmtPrice, fmtSigned, pnlClass } from "@/lib/format";
import type { Account } from "@/lib/types";

import { useToast } from "./Toasts";
import { TIPS, Tip, term } from "./Tip";

interface Props {
  sessionId: string;
  token: string;
  account: Account | null;
}

/** Your position, cash, P&L and open orders (with cancel buttons). */
export function AccountPanel({ sessionId, token, account }: Props) {
  const toast = useToast();

  const cancel = async (orderId: string) => {
    try {
      const res = await api.cancelOrder(sessionId, token, orderId);
      if (res.status === "REJECTED") toast(explainReject(res.reject_reason), "error");
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Cancel failed.", "error");
    }
  };

  const stat = (label: string, value: string, cls = "text-ink-100", tip?: string) => (
    <div className="flex min-w-0 flex-col">
      <span className="text-[10px] uppercase text-ink-400">
        {tip ? (
          <Tip text={tip} align="start">
            <span className={term}>{label}</span>
          </Tip>
        ) : (
          label
        )}
      </span>
      <span className={`truncate font-mono text-[13px] tabular-nums ${cls}`}>{value}</span>
    </div>
  );

  return (
    <section className="flex min-h-[150px] flex-1 flex-col rounded-md border border-ink-700 bg-ink-900 p-2.5">
      <h2 className="mb-1.5 truncate text-xs font-semibold uppercase tracking-wider text-ink-300">
        My account {account ? `· ${account.display_name}` : ""}
      </h2>
      <div className="grid grid-cols-3 gap-x-2 gap-y-1">
        {stat(
          "Position",
          account ? `${account.position > 0 ? "+" : ""}${fmtInt(account.position)}` : "—",
          "text-ink-100",
          TIPS.position,
        )}
        {stat("Avg cost", account && account.position !== 0 ? fmtPrice(account.avg_cost) : "—")}
        {stat(
          "Cash",
          account && Math.abs(account.cash) >= 1e6
            ? `${(account.cash / 1e6).toFixed(3)}M`
            : fmtMoney(account?.cash),
        )}
        {stat(
          "Total P&L",
          account ? fmtSigned(account.total_pnl) : "—",
          pnlClass(account?.total_pnl ?? 0),
          TIPS.pnl,
        )}
        {stat(
          "Realised",
          account ? fmtSigned(account.realised_pnl) : "—",
          pnlClass(account?.realised_pnl ?? 0),
        )}
        {stat(
          "Unrealised",
          account ? fmtSigned(account.unrealised_pnl) : "—",
          pnlClass(account?.unrealised_pnl ?? 0),
        )}
      </div>
      <h3 className="mb-0.5 mt-2 text-[11px] uppercase text-ink-400">
        Open orders ({account?.open_orders.length ?? 0})
      </h3>
      <div className="min-h-0 flex-1 overflow-y-auto font-mono text-[12px] tabular-nums">
        {!account || account.open_orders.length === 0 ? (
          <p className="text-ink-500">None</p>
        ) : (
          account.open_orders.map((o) => (
            <div key={o.order_id} className="flex h-6 items-center gap-2">
              <span className={`w-9 ${o.side === "BUY" ? "text-buy" : "text-sell"}`}>{o.side}</span>
              <span className="w-16 text-right text-ink-100">{fmtInt(o.qty_remaining)}</span>
              <span className="w-16 text-right text-ink-200">@ {fmtPrice(o.price)}</span>
              <button
                type="button"
                onClick={() => cancel(o.order_id)}
                className="ml-auto rounded bg-ink-800 px-2 text-[11px] text-ink-200 hover:bg-sell/30"
              >
                Cancel
              </button>
            </div>
          ))
        )}
      </div>
    </section>
  );
}
