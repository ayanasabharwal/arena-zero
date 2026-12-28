"use client";

import { ColorType, createChart, type UTCTimestamp } from "lightweight-charts";
import { useEffect, useRef } from "react";

export interface PnlSeries {
  id: string;
  label: string;
  color: string;
  points: { t: number; v: number }[];
}

const clock = (t: number) => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}`;

/** One line per participant: total P&L over session time. */
export function PnlChart({ series }: { series: PnlSeries[] }) {
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!box.current) return;
    const chart = createChart(box.current, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: "#0b0e14" },
        textColor: "#8592a6",
        fontSize: 11,
      },
      grid: { vertLines: { color: "#151a24" }, horzLines: { color: "#151a24" } },
      rightPriceScale: { borderColor: "#1e2532" },
      timeScale: {
        borderColor: "#1e2532",
        timeVisible: true,
        secondsVisible: true,
        tickMarkFormatter: (t: number) => clock(t),
      },
      localization: {
        timeFormatter: (t: number) => clock(t),
        priceFormatter: (p: number) => p.toFixed(2),
      },
    });
    for (const s of series) {
      const line = chart.addLineSeries({
        color: s.color,
        lineWidth: 2,
        title: s.label,
        priceLineVisible: false,
        lastValueVisible: true,
      });
      const seen = new Set<number>();
      line.setData(
        s.points
          .filter((p) => {
            const t = Math.floor(p.t);
            if (seen.has(t)) return false;
            seen.add(t);
            return true;
          })
          .map((p) => ({ time: Math.floor(p.t) as UTCTimestamp, value: p.v })),
      );
    }
    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [series]);

  return (
    <div className="relative h-80 w-full">
      <div ref={box} className="absolute inset-0" />
    </div>
  );
}
