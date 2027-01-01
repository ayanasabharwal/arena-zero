"use client";

import { useEffect, useState } from "react";

const SEEN_KEY = "az_howto_seen_v1";
const STEP_MS = 5000;

const STEPS: { title: string; body: string; tone: "buy" | "sell" | "neutral" }[] = [
  {
    title: "Click a green price to buy",
    body: "Green rows in the order book are buy prices. Click one to place your own buy order there, then press the green button.",
    tone: "buy",
  },
  {
    title: "Click a red price to sell",
    body: "Red rows are sell prices. Click one to offer shares at that price. You can sell shares you don't own yet.",
    tone: "sell",
  },
  {
    title: "Earn the gap",
    body: "Buy a little lower than you sell. Every round trip earns the gap between the two, called the spread. Market orders fill instantly but pay that gap.",
    tone: "neutral",
  },
  {
    title: "Finish close to zero shares",
    body: "Before time runs out, sell what you bought (or buy back what you sold) to lock in your profit. One trader is cheating: see who Surveillance catches.",
    tone: "neutral",
  },
];

function seen(): boolean {
  try {
    return window.localStorage.getItem(SEEN_KEY) === "1";
  } catch {
    return false;
  }
}

function markSeen(): void {
  try {
    window.localStorage.setItem(SEEN_KEY, "1");
  } catch {
    /* private mode: the guide just shows again next time */
  }
}

/** The ~20-second skippable guide: four steps, five seconds each. */
export function HowToPlay({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [step, setStep] = useState(0);
  const [started, setStarted] = useState(0);

  useEffect(() => {
    if (!open) return;
    setStep(0);
    setStarted(Date.now());
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const t = setTimeout(() => {
      if (step < STEPS.length - 1) {
        setStep(step + 1);
        setStarted(Date.now());
      }
    }, STEP_MS);
    return () => clearTimeout(t);
  }, [open, step]);

  if (!open) return null;
  const close = () => {
    markSeen();
    onClose();
  };
  const s = STEPS[step];
  const last = step === STEPS.length - 1;
  const accent = s.tone === "buy" ? "text-buy" : s.tone === "sell" ? "text-sell" : "text-ink-100";
  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-ink-950/70 p-4"
      role="dialog"
      aria-modal="true"
      aria-label="How to play"
      onClick={close}
    >
      <div
        className="w-[min(30rem,100%)] rounded-xl border border-ink-600 bg-ink-900 p-5 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between text-[11px] text-ink-400">
          <span>
            How to play · {step + 1} of {STEPS.length}
          </span>
          <button type="button" onClick={close} className="text-ink-300 hover:text-ink-100">
            Skip
          </button>
        </div>
        <div className="mt-3 flex gap-1">
          {STEPS.map((_, i) => (
            <div key={i} className="h-1 flex-1 overflow-hidden rounded bg-ink-700">
              <div
                key={i === step ? started : i}
                className={`h-full bg-buy ${i === step ? "animate-[grow_5s_linear_forwards]" : ""}`}
                style={{ width: i < step ? "100%" : i === step ? undefined : "0%" }}
              />
            </div>
          ))}
        </div>
        <h2 className={`mt-4 text-xl font-bold ${accent}`}>{s.title}</h2>
        <p className="mt-2 text-sm leading-relaxed text-ink-200">{s.body}</p>
        <div className="mt-5 flex justify-end gap-2">
          {step > 0 && (
            <button
              type="button"
              onClick={() => {
                setStep(step - 1);
                setStarted(Date.now());
              }}
              className="rounded border border-ink-600 px-3 py-1.5 text-sm text-ink-200 hover:bg-ink-800"
            >
              Back
            </button>
          )}
          <button
            type="button"
            onClick={() => {
              if (last) close();
              else {
                setStep(step + 1);
                setStarted(Date.now());
              }
            }}
            className="rounded bg-buy px-4 py-1.5 text-sm font-bold text-ink-950"
          >
            {last ? "Let's trade" : "Next"}
          </button>
        </div>
      </div>
    </div>
  );
}

/** The goal of the round, shown over the chart until the round starts. */
export function RoundGoal({
  minutes,
  isHost,
  onHelp,
  regulator = false,
}: {
  minutes: number;
  isHost: boolean;
  onHelp?: () => void;
  regulator?: boolean;
}) {
  return (
    <div className="pointer-events-none absolute inset-0 z-20 flex items-center justify-center p-4">
      <div className="pointer-events-auto w-[min(28rem,100%)] rounded-xl border border-ink-600 bg-ink-900/95 p-5 text-center shadow-2xl backdrop-blur">
        <div className="text-[11px] font-semibold uppercase tracking-wider text-buy">Your goal</div>
        <p className="mt-2 text-lg font-semibold leading-snug text-ink-100">
          You have {minutes} {minutes === 1 ? "minute" : "minutes"}. Make more profit than the other
          traders. One of them is cheating.
        </p>
        <div className="mt-4 flex flex-wrap items-center justify-center gap-2">
          <button
            type="button"
            onClick={onHelp}
            className="rounded border border-ink-600 px-3 py-1.5 text-sm text-ink-100 hover:bg-ink-800"
          >
            How to play (20 s)
          </button>
          <span className="text-sm text-ink-400">
            {isHost ? "Then press Start, top right." : "Waiting for the host to start."}
          </span>
        </div>
      </div>
    </div>
  );
}

export { seen as guideSeen };
