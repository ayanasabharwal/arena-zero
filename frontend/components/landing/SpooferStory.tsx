"use client";

import { useScrollProgress } from "./hooks";

const STEPS = [
  {
    title: "A wall appears",
    body: "Spoofer 1 places a sell order for 235 shares, twelve times the market’s usual size, four ticks from the best price. It has no intention of letting it fill.",
  },
  {
    title: "The market flinches",
    body: "Other traders see heavy selling and lean the same way. While they do, the spoofer quietly buys on the other side at the better price.",
  },
  {
    title: "Pulled, and noticed",
    body: "Two seconds later the wall is gone, with nothing filled. Surveillance flags it: big size, far from the touch, cancelled after a fill on the other side.",
  },
  {
    title: "Caught",
    body: "The pattern repeats, so the alert turns critical and the exchange kill-switches the account. No more orders. The evidence stays on the record.",
  },
];

const ASKS = [
  [100.09, 46],
  [100.08, 20],
  [100.07, 50],
  [100.06, 20],
  [100.05, 12],
];
const BIDS = [
  [100.01, 18],
  [100.0, 24],
  [99.99, 55],
  [99.98, 30],
  [99.97, 19],
];

/** The signature scroll scene: a spoofer is caught, step by step, in the order book itself. */
export function SpooferStory() {
  const [ref, p] = useScrollProgress<HTMLDivElement>();
  const step = Math.min(STEPS.length - 1, Math.floor(p * STEPS.length * 0.999));
  const local = p * STEPS.length - step; // 0..1 inside the step

  const wall = step === 0 ? Math.min(1, local * 2.2) : step === 1 ? 1 : 0;
  const mid = step >= 1 ? 100.02 - Math.min(step === 1 ? local : 1, 1) * 0.02 : 100.03;

  return (
    <section ref={ref} className="relative h-[420vh]" aria-label="How a spoofer gets caught">
      <div className="sticky top-0 flex h-screen flex-col justify-center overflow-hidden px-5 sm:px-8">
        <div className="mx-auto grid w-full max-w-6xl items-center gap-8 md:grid-cols-[minmax(0,1.05fr)_minmax(0,1fr)] md:gap-16">
          {/* The book */}
          <div
            className="relative rounded-[28px] border border-white/10 bg-[#0B1017]/90 p-4 shadow-[0_40px_120px_-40px_rgba(0,0,0,0.9)] transition-[padding] duration-500 sm:p-6"
            style={{ paddingBottom: step >= 3 ? 150 : step >= 2 ? 88 : undefined }}
          >
            <div className="mb-3 flex items-center justify-between text-[11px] text-ink-400 sm:text-xs">
              <span>Order book · ZERO</span>
              <span className="font-mono tabular-nums text-ink-200">{mid.toFixed(2)}</span>
            </div>
            <div className="space-y-[3px] font-mono text-[12px] tabular-nums sm:text-sm">
              {ASKS.map(([px, q]) => {
                const isWall = px === 100.06;
                const qty = isWall ? Math.round(q + 235 * wall) : q;
                const width = Math.min(100, (qty / 260) * 100);
                return (
                  <div
                    key={px}
                    className="relative flex h-7 items-center justify-between px-3 sm:h-8"
                  >
                    <div
                      className="absolute inset-y-0 right-0 rounded-md transition-[width,background-color,box-shadow] duration-500"
                      style={{
                        width: `${Math.max(6, width)}%`,
                        backgroundColor:
                          isWall && wall > 0.1 ? "rgba(255,90,95,0.55)" : "rgba(255,90,95,0.14)",
                        boxShadow: isWall && wall > 0.6 ? "0 0 40px rgba(255,90,95,0.45)" : "none",
                      }}
                    />
                    <span className="relative text-[#FF6B6F]">{px.toFixed(2)}</span>
                    <span className="relative text-ink-100">{qty}</span>
                  </div>
                );
              })}
              <div className="my-2 h-px bg-white/10" />
              {BIDS.map(([px, q], i) => {
                const hit = step >= 1 && i === 0;
                return (
                  <div
                    key={px}
                    className="relative flex h-7 items-center justify-between px-3 sm:h-8"
                  >
                    <div
                      className="absolute inset-y-0 right-0 rounded-md bg-[rgba(43,214,123,0.14)] transition-[width] duration-500"
                      style={{
                        width: `${Math.max(6, ((hit ? 0 : q) / 260) * 100 + (hit ? 3 : 0))}%`,
                      }}
                    />
                    <span className="relative text-[#2BD67B]">{px.toFixed(2)}</span>
                    <span className="relative text-ink-100">{hit ? "filled" : q}</span>
                  </div>
                );
              })}
            </div>

            {/* Alerts slide in over the book */}
            <div className="pointer-events-none absolute inset-x-4 bottom-4 space-y-2 sm:inset-x-6 sm:bottom-6">
              <div
                className="rounded-xl border border-[#FFB020]/40 bg-[#1C1608]/95 px-4 py-3 text-sm backdrop-blur transition-all duration-500"
                style={{
                  opacity: step >= 2 ? 1 : 0,
                  transform: `translateY(${step >= 2 ? 0 : 16}px)`,
                }}
              >
                <span className="font-semibold text-[#FFB020]">Warning · spoofing</span>
                <span className="ml-2 text-ink-300">
                  SELL 235 at 100.06, cancelled after 2.0 s, 0 filled
                </span>
              </div>
              <div
                className="rounded-xl border border-[#FF5A5F]/50 bg-[#200C0D]/95 px-4 py-3 text-sm backdrop-blur transition-all duration-500"
                style={{
                  opacity: step >= 3 ? 1 : 0,
                  transform: `translateY(${step >= 3 ? 0 : 16}px)`,
                }}
              >
                <span className="font-semibold text-[#FF6B6F]">Critical · pattern #3 in 60 s</span>
                <span className="ml-2 text-ink-300">Kill switch activated</span>
              </div>
            </div>

            {/* Kill stamp */}
            <div
              className="pointer-events-none absolute inset-0 flex items-center justify-center"
              style={{
                opacity: step >= 3 ? Math.min(1, local * 3) : 0,
                transform: `scale(${step >= 3 ? 1 : 1.4}) rotate(-8deg)`,
                transition: "transform 0.5s cubic-bezier(0.2,0.8,0.2,1.2)",
              }}
            >
              <span className="rounded-2xl border-4 border-[#FF5A5F] px-6 py-2 font-display text-4xl font-bold tracking-tight text-[#FF5A5F] shadow-[0_0_60px_rgba(255,90,95,0.35)] sm:text-6xl">
                Kill-switched
              </span>
            </div>
          </div>

          {/* The story */}
          <div className="relative min-h-[230px] md:min-h-[320px]">
            {STEPS.map((s, i) => (
              <div
                key={s.title}
                className="absolute inset-0 transition-all duration-700 ease-[cubic-bezier(0.2,0.7,0.2,1)]"
                style={{
                  opacity: i === step ? 1 : 0,
                  transform: `translateY(${i === step ? 0 : i < step ? -28 : 28}px)`,
                  filter: i === step ? "none" : "blur(6px)",
                }}
                aria-hidden={i !== step}
              >
                <p className="font-mono text-sm text-ink-400">
                  {i + 1} of {STEPS.length}
                </p>
                <h3 className="mt-3 font-display text-[clamp(2.25rem,5vw,4rem)] font-semibold leading-[1.02] tracking-[-0.03em] text-ink-100">
                  {s.title}
                </h3>
                <p className="mt-5 max-w-md text-lg leading-relaxed text-ink-300 sm:text-xl">
                  {s.body}
                </p>
              </div>
            ))}
          </div>
        </div>

        {/* Progress rail */}
        <div className="mx-auto mt-10 flex w-full max-w-6xl gap-2">
          {STEPS.map((s, i) => (
            <div key={s.title} className="h-[3px] flex-1 overflow-hidden rounded-full bg-white/10">
              <div
                className="h-full rounded-full bg-ink-100"
                style={{ width: `${i < step ? 100 : i === step ? local * 100 : 0}%` }}
              />
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
