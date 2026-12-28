"use client";

import { DIMENSIONS, fmtMetric, type ScoreCard } from "@/lib/lab";

/** The five-dimension report card for one participant. */
export function ScoreCardView({ card }: { card: ScoreCard }) {
  return (
    <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
      {DIMENSIONS.map((d) => (
        <div key={d.id} className="rounded border border-ink-700 bg-ink-850 p-3">
          <div className="text-xs font-semibold uppercase tracking-wider text-ink-200">
            {d.label}
          </div>
          <div className="mb-2 text-[11px] text-ink-400">{d.help}</div>
          <dl className="space-y-1.5">
            {card.dimensions[d.id].map((m) => (
              <div key={m.key} title={m.note || undefined}>
                <dt className="text-[11px] text-ink-400">
                  {m.label}
                  {m.note ? <span className="whitespace-nowrap text-ink-500">&nbsp;ⓘ</span> : null}
                </dt>
                <dd className="font-mono text-[13px] text-ink-100">{fmtMetric(m)}</dd>
              </div>
            ))}
          </dl>
        </div>
      ))}
    </div>
  );
}
