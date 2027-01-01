"use client";

import Link from "next/link";

import { ConnectAgent } from "@/components/ConnectAgent";
import { useState } from "react";

import { ApiError, api } from "@/lib/api";
import { fmtClock } from "@/lib/format";
import type { SessionClock } from "@/lib/types";
import type { ConnectionStatus } from "@/lib/useSessionStream";

import { useToast } from "./Toasts";

interface Props {
  sessionId: string;
  session: SessionClock | null;
  adminToken: string | undefined;
  connection: ConnectionStatus;
  onHelp?: () => void;
  view?: "simple" | "pro";
  onToggleView?: () => void;
}

const STATUS_CLASS: Record<string, string> = {
  created: "bg-ink-700 text-ink-200",
  running: "bg-buy/20 text-buy",
  paused: "bg-alert/20 text-alert",
  ended: "bg-ink-700 text-ink-300",
};

/** Session name, clock, regime, connection state and admin controls. */
export function TopBar({
  sessionId,
  session,
  adminToken,
  connection,
  onHelp,
  view,
  onToggleView,
}: Props) {
  const toast = useToast();
  const [copied, setCopied] = useState(false);

  const control = async (action: "start" | "pause" | "end") => {
    if (!adminToken) return;
    if (action === "end" && !window.confirm("End the session for everyone?")) return;
    try {
      await api.control(sessionId, action, adminToken);
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Request failed.", "error");
    }
  };

  const copyId = async () => {
    try {
      await navigator.clipboard.writeText(sessionId);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      toast(`Session id: ${sessionId}`, "info");
    }
  };

  const status = session?.status ?? "created";
  const btn = "rounded px-3 py-1 text-xs font-semibold disabled:opacity-30";

  return (
    <header className="flex min-h-12 shrink-0 flex-wrap items-center gap-x-4 gap-y-2 border-b border-ink-700 bg-ink-900 px-3 py-2 sm:px-4">
      <Link href="/" className="text-sm font-black tracking-tight text-ink-100">
        ARENA<span className="text-buy">ZERO</span>
      </Link>
      <span className="min-w-0 max-w-[50vw] truncate text-sm text-ink-200 sm:max-w-none">
        {session?.name ?? "Loading session…"}
      </span>
      <button
        type="button"
        onClick={copyId}
        title="Copy the session id so others can join"
        className="rounded bg-ink-800 px-2 py-0.5 font-mono text-[11px] text-ink-300 hover:bg-ink-700"
      >
        {copied ? "copied" : `id ${sessionId}`}
      </button>
      {status !== "ended" && <ConnectAgent sessionId={sessionId} />}
      <span
        className={`rounded px-2 py-0.5 text-[11px] font-bold uppercase ${STATUS_CLASS[status]}`}
      >
        {status}
      </span>
      {session && (
        <span className="hidden text-[11px] uppercase text-ink-400 sm:inline">
          regime · {session.regime}
        </span>
      )}
      <div className="ml-auto flex items-center gap-4">
        {onToggleView && (
          <button
            type="button"
            onClick={onToggleView}
            title={view === "simple" ? "Show the full trading screen" : "Show the beginner screen"}
            className="rounded border border-ink-600 px-2 py-0.5 text-[11px] font-semibold text-ink-200 hover:bg-ink-800"
          >
            {view === "simple" ? "Pro view" : "Simple view"}
          </button>
        )}
        {onHelp && (
          <button
            type="button"
            onClick={onHelp}
            className="rounded px-2 py-0.5 text-[11px] font-semibold text-ink-300 hover:bg-ink-800 hover:text-ink-100"
          >
            How to play
          </button>
        )}
        <span className="font-mono text-lg tabular-nums text-ink-100" title="Time remaining">
          {session ? fmtClock(session.remaining_ms) : "—:—"}
        </span>
        {adminToken && (
          <div className="flex gap-1">
            <button
              type="button"
              className={`${btn} bg-buy text-ink-950`}
              disabled={status === "running" || status === "ended"}
              onClick={() => control("start")}
            >
              {status === "paused" ? "Resume" : "Start"}
            </button>
            <button
              type="button"
              className={`${btn} bg-alert text-ink-950`}
              disabled={status !== "running"}
              onClick={() => control("pause")}
            >
              Pause
            </button>
            <button
              type="button"
              className={`${btn} bg-ink-600 text-ink-100`}
              disabled={status === "ended"}
              onClick={() => control("end")}
            >
              End
            </button>
          </div>
        )}
        <span
          title={`WebSocket ${connection}`}
          className={`h-2.5 w-2.5 rounded-full ${
            connection === "open" ? "bg-buy" : connection === "connecting" ? "bg-alert" : "bg-sell"
          }`}
        />
      </div>
    </header>
  );
}
