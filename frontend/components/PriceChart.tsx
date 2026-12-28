"use client";

import {
  ColorType,
  createChart,
  type IChartApi,
  type ISeriesApi,
  type UTCTimestamp,
} from "lightweight-charts";
import { useEffect, useRef } from "react";

import type { Candle } from "@/lib/types";

interface Props {
  candles: Candle[];
  version: number;
}

/** 1-second candlestick chart with volume, labelled in session time (m:ss). */
export function PriceChart({ candles, version }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const chart = useRef<IChartApi | null>(null);
  const price = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const volume = useRef<ISeriesApi<"Histogram"> | null>(null);
  const shown = useRef<{ count: number; lastT: number }>({ count: 0, lastT: -1 });

  useEffect(() => {
    if (!box.current) return;
    const c = createChart(box.current, {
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
        rightOffset: 4,
        tickMarkFormatter: (t: number) =>
          `${Math.floor(t / 60)}:${String(t % 60).padStart(2, "0")}`,
      },
      localization: {
        timeFormatter: (t: number) => `${Math.floor(t / 60)}:${String(t % 60).padStart(2, "0")}`,
        priceFormatter: (p: number) => p.toFixed(2),
      },
      crosshair: { mode: 0 },
    });
    price.current = c.addCandlestickSeries({
      upColor: "#22c55e",
      downColor: "#ef4444",
      wickUpColor: "#22c55e",
      wickDownColor: "#ef4444",
      borderVisible: false,
      priceFormat: { type: "price", precision: 2, minMove: 0.01 },
    });
    volume.current = c.addHistogramSeries({
      priceScaleId: "vol",
      priceFormat: { type: "volume" },
      color: "#2a3343",
      lastValueVisible: false,
      priceLineVisible: false,
    });
    c.priceScale("vol").applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
    chart.current = c;
    shown.current = { count: 0, lastT: -1 };
    return () => {
      c.remove();
      chart.current = null;
    };
  }, []);

  useEffect(() => {
    const p = price.current;
    const v = volume.current;
    if (!p || !v || !candles.length) return;
    const toBar = (c: Candle) => ({
      time: c.t as UTCTimestamp,
      open: c.o,
      high: c.h,
      low: c.l,
      close: c.c,
    });
    const toVol = (c: Candle) => ({
      time: c.t as UTCTimestamp,
      value: c.v,
      color: c.c >= c.o ? "rgba(34,197,94,0.35)" : "rgba(239,68,68,0.35)",
    });
    const prev = shown.current;
    const appendOnly =
      prev.count > 0 && candles.length - prev.count <= 3 && candles[0].t <= prev.lastT;
    if (appendOnly) {
      for (const c of candles.filter((x) => x.t >= prev.lastT)) {
        p.update(toBar(c));
        v.update(toVol(c));
      }
    } else {
      p.setData(candles.map(toBar));
      v.setData(candles.map(toVol));
    }
    shown.current = { count: candles.length, lastT: candles[candles.length - 1].t };
  }, [candles, version]);

  return (
    <section className="flex h-full flex-col rounded-md border border-ink-700 bg-ink-900">
      <header className="flex items-center justify-between border-b border-ink-700 px-3 py-2">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-ink-300">
          ZERO · 1s candles
        </h2>
      </header>
      {/* Absolute positioning stops the auto-sized canvas from feeding back into the layout. */}
      <div className="relative min-h-0 flex-1">
        <div ref={box} className="absolute inset-0" />
      </div>
    </section>
  );
}
