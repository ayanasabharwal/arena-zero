"use client";

import { useEffect, useState, type FormEvent } from "react";

import { ApiError, api } from "@/lib/api";
import { explainReject, fmtPrice } from "@/lib/format";
import type { Book, OrderKind, Side } from "@/lib/types";

import { TIPS, Tip } from "./Tip";
import { useToast } from "./Toasts";

interface Props {
  sessionId: string;
  token: string;
  book: Book | null;
  pickedPrice: { price: number; side?: Side; nonce: number } | null;
  disabledReason: string | null;
}

const QUICK_QTY = [1, 10, 50];

/** Buy/sell ticket: limit or market, quick quantities, price prefilled from the book. */
export function OrderEntry({ sessionId, token, book, pickedPrice, disabledReason }: Props) {
  const toast = useToast();
  const [side, setSide] = useState<Side>("BUY");
  const [kind, setKind] = useState<OrderKind>("LIMIT");
  const [qty, setQty] = useState("10");
  const [price, setPrice] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (pickedPrice) {
      setPrice(pickedPrice.price.toFixed(2));
      setKind("LIMIT");
      if (pickedPrice.side) setSide(pickedPrice.side);
    }
  }, [pickedPrice]);

  useEffect(() => {
    if (price === "" && book?.last) setPrice(book.last.toFixed(2));
  }, [book?.last, price]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const q = Number(qty);
    const p = Number(price);
    if (!Number.isInteger(q)) {
      toast("Quantity must be a whole number.", "error");
      return;
    }
    if (kind === "LIMIT" && (price.trim() === "" || Number.isNaN(p))) {
      toast("Enter a limit price, or switch to a market order.", "error");
      return;
    }
    setBusy(true);
    try {
      const res = await api.placeOrder(sessionId, token, {
        side,
        type: kind,
        qty: q,
        ...(kind === "LIMIT" ? { price: p } : {}),
      });
      if (res.status === "REJECTED") {
        toast(explainReject(res.reject_reason), "error");
      } else if (res.order_status === "FILLED") {
        toast(`${side} ${res.filled_qty} filled`, "success");
      } else if (res.order_status === "CANCELLED") {
        toast(
          res.filled_qty
            ? `${side} market: ${res.filled_qty} filled, ${res.remaining_qty} cancelled (no liquidity inside the 5% band)`
            : "Market order found no liquidity inside the 5% band; nothing filled.",
          "warn",
        );
      } else {
        const filled = res.filled_qty ? `, ${res.filled_qty} filled` : "";
        toast(`${side} ${q} @ ${fmtPrice(p)} resting${filled}`, "info");
      }
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Order failed.", "error");
    } finally {
      setBusy(false);
    }
  };

  const tab = (active: boolean, tone: "buy" | "sell" | "neutral") =>
    `flex-1 rounded px-3 py-1.5 text-sm font-semibold transition-colors ${
      active
        ? tone === "buy"
          ? "bg-buy text-ink-950"
          : tone === "sell"
            ? "bg-sell text-ink-950"
            : "bg-ink-600 text-ink-100"
        : "bg-ink-800 text-ink-300 hover:bg-ink-700"
    }`;

  return (
    <form onSubmit={submit} className="shrink-0 rounded-md border border-ink-700 bg-ink-900 p-2.5">
      <h2 className="mb-1.5 text-xs font-semibold uppercase tracking-wider text-ink-300">
        Order entry
      </h2>
      <div className="mb-1.5 flex gap-1">
        <button type="button" className={tab(side === "BUY", "buy")} onClick={() => setSide("BUY")}>
          Buy
        </button>
        <button
          type="button"
          className={tab(side === "SELL", "sell")}
          onClick={() => setSide("SELL")}
        >
          Sell
        </button>
      </div>
      <div className="mb-1.5 flex gap-1">
        {(["LIMIT", "MARKET"] as const).map((k) => (
          <button
            key={k}
            type="button"
            className={tab(kind === k, "neutral")}
            onClick={() => setKind(k)}
          >
            <Tip text={k === "LIMIT" ? TIPS.limit : TIPS.market}>
              {k === "LIMIT" ? "Limit" : "Market"}
            </Tip>
          </button>
        ))}
      </div>
      <label className="mb-1 block text-[11px] uppercase text-ink-400" htmlFor="qty">
        Quantity
      </label>
      <div className="mb-1.5 flex gap-1">
        <input
          id="qty"
          inputMode="numeric"
          value={qty}
          onChange={(e) => setQty(e.target.value)}
          className="w-full rounded border border-ink-600 bg-ink-850 px-2 py-1 font-mono text-sm tabular-nums text-ink-100 outline-none focus:border-ink-400"
        />
        {QUICK_QTY.map((n) => (
          <button
            key={n}
            type="button"
            onClick={() => setQty(String(n))}
            className="rounded bg-ink-800 px-2.5 text-xs text-ink-200 hover:bg-ink-700"
          >
            {n}
          </button>
        ))}
      </div>
      <label className="mb-1 block text-[11px] uppercase text-ink-400" htmlFor="price">
        Limit price
      </label>
      <input
        id="price"
        inputMode="decimal"
        value={kind === "MARKET" ? "" : price}
        placeholder={kind === "MARKET" ? "market: best available" : ""}
        disabled={kind === "MARKET"}
        onChange={(e) => setPrice(e.target.value)}
        className="mb-1.5 w-full rounded border border-ink-600 bg-ink-850 px-2 py-1 font-mono text-sm tabular-nums text-ink-100 outline-none focus:border-ink-400 disabled:text-ink-500"
      />
      <button
        type="submit"
        disabled={busy || disabledReason !== null}
        className={`w-full rounded py-1.5 text-sm font-bold text-ink-950 disabled:cursor-not-allowed disabled:opacity-40 ${
          side === "BUY" ? "bg-buy hover:bg-buy/90" : "bg-sell hover:bg-sell/90"
        }`}
      >
        {disabledReason ??
          `${side === "BUY" ? "Buy" : "Sell"} ${qty || 0} ${kind === "MARKET" ? "at market" : `@ ${price || "—"}`}`}
      </button>
    </form>
  );
}
