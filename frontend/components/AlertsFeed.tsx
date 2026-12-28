"use client";

import { useState } from "react";

import { fmtClock } from "@/lib/format";
import type { Alert } from "@/lib/types";

const SEVERITY_CLASS: Record<Alert["severity"], string> = {
  INFO: "bg-ink-700 text-ink-200",
  WARN: "bg-alert/20 text-alert",
  CRITICAL: "bg-sell/25 text-sell",
};

function evidenceValue(value: unknown): string {
  if (Array.isArray(value)) return value.length ? value.join(", ") : "—";
  if (value === null || value === undefined) return "—";
  return String(value);
}

/** Live surveillance alerts, newest first. Click one to see its evidence. */
export function AlertsFeed({ alerts }: { alerts: Alert[] }) {
  const [open, setOpen] = useState<string | null>(null);
  if (alerts.length === 0) {
    return (
      <p className="py-2 text-sm text-ink-500">
        No alerts yet. Surveillance is watching every order.
      </p>
    );
  }
  return (
    <ul className="text-[12px]">
      {[...alerts].reverse().map((a) => (
        <li key={a.alert_id} className="animate-fade-in border-t border-ink-800 first:border-t-0">
          <button
            type="button"
            onClick={() => setOpen(open === a.alert_id ? null : a.alert_id)}
            className="flex w-full items-start gap-2 py-1.5 text-left hover:bg-ink-800/60"
          >
            <span className="w-10 shrink-0 font-mono text-ink-400">{fmtClock(a.ts_ms)}</span>
            <span
              className={`w-[70px] shrink-0 rounded px-1 text-center text-[10px] font-bold ${SEVERITY_CLASS[a.severity]}`}
            >
              {a.severity}
            </span>
            <span className="w-28 shrink-0 text-ink-300">{a.rule.replace(/_/g, " ")}</span>
            <span className="w-40 shrink-0 font-semibold text-ink-100">{a.display_name}</span>
            <span className="text-ink-200">{a.explanation}</span>
          </button>
          {open === a.alert_id && (
            <dl className="mb-2 ml-12 grid grid-cols-1 sm:grid-cols-[180px_1fr] gap-x-3 rounded bg-ink-850 p-2 font-mono text-[11px]">
              {Object.entries(a.evidence).map(([k, v]) => (
                <div key={k} className="contents">
                  <dt className="text-ink-400">{k.replace(/_/g, " ")}</dt>
                  <dd className="break-all text-ink-100">{evidenceValue(v)}</dd>
                </div>
              ))}
            </dl>
          )}
        </li>
      ))}
    </ul>
  );
}
