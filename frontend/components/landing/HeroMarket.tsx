"use client";

import { useEffect, useRef } from "react";

import { usePrefersReducedMotion } from "./hooks";

/** A price line that keeps drawing itself, with bid and ask depth breathing on the right. */
export function HeroMarket() {
  const canvas = useRef<HTMLCanvasElement>(null);
  const reduced = usePrefersReducedMotion();

  useEffect(() => {
    const c = canvas.current;
    if (!c) return;
    const ctx = c.getContext("2d");
    if (!ctx) return;
    let w = 0;
    let h = 0;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const resize = () => {
      w = c.clientWidth;
      h = c.clientHeight;
      c.width = Math.round(w * dpr);
      c.height = Math.round(h * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };
    resize();
    window.addEventListener("resize", resize);

    // A seeded random walk, so the line looks like a market rather than noise.
    let seed = 7;
    const rand = () => {
      seed = (seed * 16807) % 2147483647;
      return seed / 2147483647;
    };
    const pts: number[] = [];
    let price = 0;
    let vel = 0;
    const step = () => {
      vel = vel * 0.9 + (rand() - 0.5) * 0.9;
      price += vel - price * 0.004;
      pts.push(price);
      if (pts.length > 240) pts.shift();
    };
    for (let i = 0; i < 240; i++) step();

    const depth = Array.from({ length: 14 }, () => 0.3 + rand() * 0.7);
    let raf = 0;
    let last = 0;
    let visible = true;
    const io = new IntersectionObserver(([e]) => {
      visible = e.isIntersecting;
    });
    io.observe(c);

    const draw = (t: number) => {
      raf = requestAnimationFrame(draw);
      if (!visible) return;
      if (t - last > 90 && !reduced) {
        step();
        for (let i = 0; i < depth.length; i++) {
          depth[i] = Math.min(1, Math.max(0.15, depth[i] + (rand() - 0.5) * 0.18));
        }
        last = t;
      }
      ctx.clearRect(0, 0, w, h);
      const lineW = w * 0.82;
      const min = Math.min(...pts);
      const max = Math.max(...pts);
      const span = Math.max(1, max - min);
      const y = (v: number) => h * 0.22 + (1 - (v - min) / span) * h * 0.56;
      const x = (i: number) => (i / (pts.length - 1)) * lineW;

      // Grid
      ctx.strokeStyle = "rgba(233,238,245,0.05)";
      ctx.lineWidth = 1;
      for (let gy = 0; gy < 6; gy++) {
        const yy = (h / 6) * gy + 0.5;
        ctx.beginPath();
        ctx.moveTo(0, yy);
        ctx.lineTo(w, yy);
        ctx.stroke();
      }

      // Area under the line
      const grad = ctx.createLinearGradient(0, h * 0.2, 0, h);
      grad.addColorStop(0, "rgba(43,214,123,0.22)");
      grad.addColorStop(1, "rgba(43,214,123,0)");
      ctx.beginPath();
      ctx.moveTo(x(0), y(pts[0]));
      for (let i = 1; i < pts.length; i++) ctx.lineTo(x(i), y(pts[i]));
      ctx.lineTo(lineW, h);
      ctx.lineTo(0, h);
      ctx.closePath();
      ctx.fillStyle = grad;
      ctx.fill();

      // The line
      ctx.beginPath();
      ctx.moveTo(x(0), y(pts[0]));
      for (let i = 1; i < pts.length; i++) ctx.lineTo(x(i), y(pts[i]));
      ctx.strokeStyle = "#2BD67B";
      ctx.lineWidth = 2;
      ctx.shadowColor = "rgba(43,214,123,0.6)";
      ctx.shadowBlur = 12;
      ctx.stroke();
      ctx.shadowBlur = 0;

      // Last price dot and dashed level
      const ly = y(pts[pts.length - 1]);
      ctx.setLineDash([4, 6]);
      ctx.strokeStyle = "rgba(43,214,123,0.35)";
      ctx.beginPath();
      ctx.moveTo(lineW, ly);
      ctx.lineTo(w, ly);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = "#2BD67B";
      ctx.beginPath();
      ctx.arc(lineW, ly, 4 + Math.sin(t / 300) * 1.2, 0, Math.PI * 2);
      ctx.fill();

      // Depth ladder: asks above the last price, bids below
      const barMax = w - lineW - 16;
      const rowH = Math.max(8, h / 40);
      for (let i = 0; i < 7; i++) {
        const askY = ly - (i + 1) * (rowH + 3);
        const bidY = ly + i * (rowH + 3) + 6;
        ctx.fillStyle = `rgba(255,90,95,${0.18 + 0.05 * (7 - i)})`;
        ctx.fillRect(w - barMax * depth[i], askY, barMax * depth[i], rowH);
        ctx.fillStyle = `rgba(43,214,123,${0.18 + 0.05 * (7 - i)})`;
        ctx.fillRect(w - barMax * depth[i + 7], bidY, barMax * depth[i + 7], rowH);
      }
    };
    raf = requestAnimationFrame(draw);
    return () => {
      cancelAnimationFrame(raf);
      io.disconnect();
      window.removeEventListener("resize", resize);
    };
  }, [reduced]);

  return <canvas ref={canvas} aria-hidden className="absolute inset-0 h-full w-full" />;
}
