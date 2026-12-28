"use client";

import { useScrollProgress } from "./hooks";

/** A statement that lights up word by word as you scroll through it. */
export function ScrollWords({ text }: { text: string }) {
  const [ref, p] = useScrollProgress<HTMLDivElement>();
  const words = text.split(" ");
  // Light words over the middle 70% of the scroll, so the last word lands before the section leaves.
  const lit = Math.max(0, Math.min(1, (p - 0.1) / 0.7)) * words.length;
  return (
    <div ref={ref} className="relative h-[220vh]">
      <div className="sticky top-0 flex h-screen items-center">
        <p className="mx-auto max-w-5xl px-6 font-display text-[clamp(2rem,6vw,4.75rem)] font-semibold leading-[1.08] tracking-[-0.03em]">
          {words.map((wd, i) => (
            <span
              key={i}
              className="transition-[color] duration-300"
              style={{ color: i < lit ? "#E9EEF5" : "rgba(233,238,245,0.14)" }}
            >
              {wd}{" "}
            </span>
          ))}
        </p>
      </div>
    </div>
  );
}
