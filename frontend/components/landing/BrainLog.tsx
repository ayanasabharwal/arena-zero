"use client";

import { useEffect, useState } from "react";

import { useInView } from "./hooks";

const LINES = [
  {
    t: "0:04",
    kind: "think",
    text: "Quote bid below fair mid of 99.995 with a tight spread, small size.",
  },
  { t: "", kind: "call", text: "place_limit_order(side=BUY, price=99.92, qty=50)", result: "NEW" },
  {
    t: "",
    kind: "call",
    text: "place_limit_order(side=SELL, price=100.07, qty=50)",
    result: "NEW",
  },
  { t: "0:12", kind: "think", text: "Old quotes from the last cycle are stale. Replace them." },
  { t: "", kind: "call", text: "cancel_all_orders()", result: "OK · 2 cancelled" },
  { t: "0:29", kind: "think", text: "Clear the book before placing fresh two-sided quotes." },
  { t: "", kind: "call", text: "cancel_all_orders()", result: "OK · 0 cancelled" },
];

/** The AI market maker's real reasoning from a live session, typing itself out. */
export function BrainLog() {
  const [ref, inView] = useInView<HTMLDivElement>();
  const [chars, setChars] = useState(0);
  const total = LINES.reduce((n, l) => n + l.text.length, 0);

  useEffect(() => {
    if (!inView) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      setChars(total);
      return;
    }
    const id = window.setInterval(() => {
      setChars((c) => {
        if (c >= total) {
          window.clearInterval(id);
          return c;
        }
        return c + 2;
      });
    }, 16);
    return () => window.clearInterval(id);
  }, [inView, total]);

  let budget = chars;
  return (
    <div
      ref={ref}
      className="rounded-[28px] border border-white/10 bg-[#0B1017] p-5 font-mono text-[13px] leading-relaxed shadow-[0_40px_120px_-40px_rgba(0,0,0,0.9)] sm:p-8 sm:text-[15px]"
    >
      <div className="mb-5 flex items-center gap-3 text-xs text-ink-400">
        <span className="h-2 w-2 animate-pulse rounded-full bg-[#2BD67B]" />
        AI market maker · deepseek-v4-flash · decides every 8 s
      </div>
      <div className="space-y-2">
        {LINES.map((l, i) => {
          const shown = Math.max(0, Math.min(l.text.length, budget));
          budget -= l.text.length;
          if (shown === 0 && i > 0) return null;
          const done = shown === l.text.length;
          return (
            <div key={i} className={l.kind === "call" ? "pl-6 sm:pl-12" : ""}>
              {l.t && <span className="mr-3 text-ink-500">{l.t}</span>}
              <span className={l.kind === "call" ? "text-[#7FB7FF]" : "text-ink-100"}>
                {l.text.slice(0, shown)}
              </span>
              {!done && (
                <span className="ml-0.5 inline-block h-4 w-2 translate-y-0.5 animate-pulse bg-ink-200" />
              )}
              {done && l.result && <span className="ml-2 text-[#2BD67B]">→ {l.result}</span>}
            </div>
          );
        })}
      </div>
    </div>
  );
}
