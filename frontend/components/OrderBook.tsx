"use client";

import { fmtInt, fmtPrice } from "@/lib/format";
import { TIPS, Tip, term } from "./Tip";
import type { Book, OpenOrder } from "@/lib/types";

const LEVELS = 10;

interface Props {
  book: Book | null;
  myOrders: OpenOrder[];
  onPick: (price: number, side: "BUY" | "SELL") => void;
}

/** Order book ladder: 10 asks above the spread, 10 bids below, with depth bars. */
export function OrderBook({ book, myOrders, onPick }: Props) {
  const asks = book?.asks ?? [];
  const bids = book?.bids ?? [];
  const maxQty = Math.max(1, ...asks.map((l) => l[1]), ...bids.map((l) => l[1]));
  const mine = new Set(myOrders.map((o) => `${o.side}:${o.price?.toFixed(2)}`));
  const askRows: ([number, number] | null)[] = [
    ...Array(Math.max(0, LEVELS - asks.length)).fill(null),
    ...[...asks].reverse(),
  ];
  const bidRows: ([number, number] | null)[] = [
    ...bids,
    ...Array(Math.max(0, LEVELS - bids.length)).fill(null),
  ];

  const row = (level: [number, number] | null, side: "BUY" | "SELL", i: number) => {
    if (!level) {
      return (
        <div key={`${side}-empty-${i}`} className="flex h-[22px] items-center px-3 text-ink-500">
          <span className="w-20">—</span>
        </div>
      );
    }
    const [price, qty] = level;
    const width = `${Math.round((qty / maxQty) * 100)}%`;
    const isMine = mine.has(`${side}:${price.toFixed(2)}`);
    return (
      <button
        type="button"
        key={`${side}-${price}`}
        onClick={() => onPick(price, side)}
        title={
          side === "BUY"
            ? "Click to place a buy at this price"
            : "Click to place a sell at this price"
        }
        className="relative flex h-[22px] w-full items-center px-3 text-left hover:bg-ink-700/60"
      >
        <span
          className={`absolute inset-y-0.5 right-0 ${side === "BUY" ? "bg-buy/15" : "bg-sell/15"}`}
          style={{ width }}
        />
        <span className={`relative w-20 ${side === "BUY" ? "text-buy" : "text-sell"}`}>
          {fmtPrice(price)}
        </span>
        <span className="relative flex-1 text-right text-ink-100">{fmtInt(qty)}</span>
        <span className="relative w-4 text-right text-alert">{isMine ? "•" : ""}</span>
      </button>
    );
  };

  return (
    <section className="flex h-full min-h-0 flex-col overflow-hidden rounded-md border border-ink-700 bg-ink-900">
      <header className="flex items-center justify-between border-b border-ink-700 px-3 py-2">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-ink-300">
          <Tip text={TIPS.book} align="start">
            <span className={term}>Order book</span>
          </Tip>
        </h2>
        <span className="text-[11px] text-ink-400">
          <span className="text-buy">green</span> buy · <span className="text-sell">red</span> sell
        </span>
      </header>
      <div className="flex px-3 py-1 text-[11px] uppercase text-ink-400">
        <span className="w-20">Price</span>
        <span className="flex-1 text-right">Qty</span>
        <span className="w-4" />
      </div>
      <div className="min-h-0 flex-1 overflow-hidden font-mono text-[13px] tabular-nums">
        {askRows.map((l, i) => row(l, "SELL", i))}
        <div className="flex h-8 items-center justify-between border-y border-ink-700 bg-ink-850 px-3">
          <span className="text-sm font-semibold text-ink-100">{fmtPrice(book?.last)}</span>
          <span className="text-[11px] text-ink-400">
            <Tip text={TIPS.spread} align="end">
              <span className={term}>spread</span>
            </Tip>{" "}
            {book?.spread === null || book?.spread === undefined ? "—" : fmtPrice(book.spread)}
          </span>
        </div>
        {bidRows.map((l, i) => row(l, "BUY", i))}
      </div>
    </section>
  );
}
