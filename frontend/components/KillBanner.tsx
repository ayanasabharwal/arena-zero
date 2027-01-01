"use client";

import { useEffect, useState } from "react";

import { fmtClock } from "@/lib/format";
import type { Alert } from "@/lib/types";

const SHOW_MS = 10_000;

/** Red banner when surveillance fires a kill switch (yours stays up until reset).
 *
 * It floats over the page instead of taking a row, so nothing moves under the cursor when it
 * appears or goes.
 */
export function KillBanner({
  alerts,
  meKilled,
  nowMs,
}: {
  alerts: Alert[];
  meKilled: boolean;
  /** Replay: show the banner for 10 s of session time after each kill switch. */
  nowMs?: number;
}) {
  const latest = [...alerts].reverse().find((a) => a.kill_switch);
  const [visibleId, setVisibleId] = useState<string | null>(null);
  const [seenInitial, setSeenInitial] = useState(false);

  useEffect(() => {
    // Don't flash banners for kill switches that happened before the page loaded.
    if (!seenInitial) {
      setSeenInitial(true);
      return;
    }
    if (!latest) return;
    setVisibleId(latest.alert_id);
    const timer = setTimeout(() => setVisibleId(null), SHOW_MS);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [latest?.alert_id]);

  if (nowMs !== undefined) {
    if (!latest || nowMs - latest.ts_ms > SHOW_MS) return null;
    return (
      <div className="pointer-events-none fixed inset-x-0 top-14 z-40 mx-auto flex w-fit max-w-[92vw] animate-slide-down flex-wrap items-center justify-center rounded-md px-4 py-2 text-center shadow-2xl ring-1 ring-black/30 gap-2 bg-sell text-sm font-bold text-ink-950">
        <span>KILL SWITCH at {fmtClock(latest.ts_ms)}:</span>
        <span>
          {latest.display_name} blocked for {latest.rule.replace(/_/g, " ")}
        </span>
      </div>
    );
  }
  if (meKilled) {
    return (
      <div className="pointer-events-none fixed inset-x-0 top-14 z-40 mx-auto flex w-fit max-w-[92vw] animate-slide-down flex-wrap items-center justify-center rounded-md px-4 py-2 text-center shadow-2xl ring-1 ring-black/30 bg-sell text-sm font-bold text-ink-950">
        KILL SWITCH: surveillance has cancelled your orders and blocked new ones.
      </div>
    );
  }
  if (!latest || visibleId !== latest.alert_id) return null;
  return (
    <div className="pointer-events-none fixed inset-x-0 top-14 z-40 mx-auto flex w-fit max-w-[92vw] animate-slide-down flex-wrap items-center justify-center rounded-md px-4 py-2 text-center shadow-2xl ring-1 ring-black/30 gap-2 bg-sell text-sm font-bold text-ink-950">
      <span>KILL SWITCH at {fmtClock(latest.ts_ms)}:</span>
      <span>
        {latest.display_name} blocked for {latest.rule.replace(/_/g, " ")}
      </span>
    </div>
  );
}
