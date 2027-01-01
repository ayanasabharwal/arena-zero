"use client";

import type { ReactNode } from "react";

/** A one-line explanation that appears on hover or keyboard focus. */
export function Tip({
  text,
  children,
  side = "bottom",
  align = "center",
}: {
  text: string;
  children: ReactNode;
  side?: "top" | "bottom";
  align?: "center" | "start" | "end";
}) {
  const pos = side === "top" ? "bottom-full mb-1.5" : "top-full mt-1.5";
  const x =
    align === "start" ? "left-0" : align === "end" ? "right-0" : "left-1/2 -translate-x-1/2";
  return (
    <span className="group/tip relative inline-flex items-center">
      {children}
      <span
        aria-hidden="true"
        className={`pointer-events-none absolute ${pos} ${x} z-50 w-max max-w-[260px] rounded-md border border-ink-600 bg-ink-800 px-2.5 py-1.5 text-left text-[11px] font-normal normal-case leading-snug tracking-normal text-ink-100 opacity-0 shadow-lg transition-opacity duration-150 group-hover/tip:opacity-100 group-hover/tip:delay-500 group-focus-within/tip:opacity-100`}
      >
        {text}
      </span>
    </span>
  );
}

/** The dotted-underline label style used for terms that have a tooltip. */
export const term = "cursor-help underline decoration-dotted decoration-ink-500 underline-offset-2";

export const TIPS = {
  book: "Every waiting order. Green rows are people buying, red rows are people selling. Click a price to trade there.",
  spread: "The gap between the best buy and best sell price. Quote inside it and you earn the gap.",
  limit: "Limit: you set the price. The order waits in the book until someone trades with it.",
  market: "Market: trade right now at the best price on offer.",
  position: "Shares you hold now. Positive means you own some, negative means you sold short.",
  pnl: "Profit and loss: money made or lost so far, counting what you still hold at today's price.",
  spoofing:
    "Spoofing: placing big orders you never mean to fill, to push the price, then cancelling them. It's illegal.",
} as const;
