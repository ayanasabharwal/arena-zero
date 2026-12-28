"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";

import { AccountPanel } from "@/components/AccountPanel";
import { AgentBrain } from "@/components/AgentBrain";
import { ChallengeCards } from "@/components/ChallengeCards";
import { RegulatorPanel } from "@/components/RegulatorPanel";
import { AlertsFeed } from "@/components/AlertsFeed";
import { KillBanner } from "@/components/KillBanner";
import { Leaderboard } from "@/components/Leaderboard";
import { OrderBook } from "@/components/OrderBook";
import { OrderEntry } from "@/components/OrderEntry";
import { PriceChart } from "@/components/PriceChart";
import { TopBar } from "@/components/TopBar";
import { TradeTape } from "@/components/TradeTape";
import { useToast } from "@/components/Toasts";
import { ApiError, api } from "@/lib/api";
import {
  lastDisplayName,
  loadCreds,
  rememberDisplayName,
  saveCreds,
  type SessionCreds,
} from "@/lib/storage";
import { useSessionStream } from "@/lib/useSessionStream";

type Tab = "leaderboard" | "surveillance" | "brain";

const TAB_LABEL: Record<Tab, string> = {
  leaderboard: "Leaderboard",
  surveillance: "Surveillance",
  brain: "Agent Brain",
};

export default function TradingScreen({ params }: { params: { id: string } }) {
  const sessionId = params.id;
  const toast = useToast();
  const [creds, setCreds] = useState<SessionCreds | null>(null);
  const [spectator, setSpectator] = useState(false);
  const [joinName, setJoinName] = useState("");
  const [picked, setPicked] = useState<{ price: number; nonce: number } | null>(null);
  const [tab, setTab] = useState<Tab>("leaderboard");
  const [seenAlerts, setSeenAlerts] = useState(0);

  const [role, setRole] = useState<"trader" | "regulator">("trader");

  useEffect(() => {
    setCreds(loadCreds(sessionId));
    setJoinName(lastDisplayName() || "Trader");
    const q = new URLSearchParams(window.location.search);
    if (q.get("watch")) setSpectator(true);
    if (q.get("role") === "regulator") setRole("regulator");
  }, [sessionId]);

  const { state, status } = useSessionStream(sessionId, creds?.token);
  const { session, book, trades, candles, candleVersion, leaderboard, alerts, account } = state;
  const { agents, decisions } = state;
  const warnings = alerts.filter((a) => a.severity !== "INFO").length;
  const unseen = tab === "surveillance" ? 0 : Math.max(0, warnings - seenAlerts);

  useEffect(() => {
    if (tab === "surveillance") setSeenAlerts(warnings);
  }, [tab, warnings]);

  const resetKill = async (participantId: string) => {
    if (!creds?.adminToken) return;
    try {
      await api.resetKill(sessionId, participantId, creds.adminToken);
      toast("Kill switch lifted.", "info");
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Reset failed.", "error");
    }
  };

  const join = async (e: FormEvent) => {
    e.preventDefault();
    try {
      const name = joinName.trim() || "Trader";
      const res = await api.join(sessionId, name, role);
      rememberDisplayName(name);
      setCreds(
        saveCreds(sessionId, {
          token: res.token,
          participantId: res.participant_id,
          displayName: name,
          role,
        }),
      );
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Could not join.", "error");
    }
  };

  if (status === "not_found") {
    return (
      <main className="flex h-screen flex-col items-center justify-center gap-3 text-ink-200">
        <p>Session {sessionId} was not found. It may have ended and expired.</p>
        <Link href="/" className="rounded bg-ink-700 px-4 py-2 text-sm text-ink-100">
          Back to start
        </Link>
      </main>
    );
  }

  const needsJoin = creds !== null && !creds.token && !spectator;
  const disabledReason =
    session?.status === "ended"
      ? "Session ended"
      : session?.status === "paused"
        ? "Session paused"
        : session?.status === "created"
          ? creds?.adminToken
            ? "Press Start to begin"
            : "Waiting for the host to start"
          : account?.killed
            ? "Kill-switched"
            : null;

  return (
    <div className="flex min-h-screen flex-col bg-ink-950 lg:h-screen lg:overflow-hidden">
      <TopBar
        sessionId={sessionId}
        session={session}
        adminToken={creds?.adminToken}
        connection={status}
      />
      <KillBanner alerts={alerts} meKilled={Boolean(account?.killed)} />
      {session?.status === "ended" && (
        <div className="flex h-10 shrink-0 items-center justify-center gap-4 bg-ink-800 text-sm text-ink-100">
          <span>Session ended{session.end_reason ? ` (${session.end_reason})` : ""}.</span>
          <Link
            href={`/s/${sessionId}/results`}
            className="rounded bg-buy px-3 py-1 text-xs font-bold text-ink-950"
          >
            View results
          </Link>
          <Link
            href={`/s/${sessionId}/replay`}
            className="rounded bg-ink-600 px-3 py-1 text-xs font-bold text-ink-100"
          >
            Replay
          </Link>
        </div>
      )}
      <div className="grid min-h-0 flex-1 grid-cols-1 gap-2 p-2 md:grid-cols-[260px_1fr] lg:grid-cols-[280px_1fr_300px] lg:grid-rows-[minmax(0,1fr)]">
        <div className="order-last flex h-[480px] min-h-0 flex-col md:order-none md:h-[560px] lg:h-auto">
          <OrderBook
            book={book}
            myOrders={account?.open_orders ?? []}
            onPick={(price) => setPicked({ price, nonce: Date.now() })}
          />
        </div>
        <div className="order-first grid h-[440px] min-h-0 grid-cols-1 grid-rows-[minmax(0,1fr)_200px] gap-2 sm:grid-cols-[minmax(0,1fr)_210px] sm:grid-rows-[minmax(0,1fr)] md:col-span-2 lg:order-none lg:col-span-1 lg:h-auto">
          <PriceChart candles={candles} version={candleVersion} />
          <TradeTape trades={trades} />
        </div>
        <div className="flex min-h-0 flex-col gap-2">
          {creds?.token && creds.role === "regulator" ? (
            <RegulatorPanel
              sessionId={sessionId}
              token={creds.token}
              rows={leaderboard}
              me={creds.participantId}
              running={session?.status === "running"}
            />
          ) : creds?.token ? (
            <>
              <OrderEntry
                sessionId={sessionId}
                token={creds.token}
                book={book}
                pickedPrice={picked}
                disabledReason={disabledReason}
              />
              <AccountPanel sessionId={sessionId} token={creds.token} account={account} />
              <ChallengeCards sessionId={sessionId} />
            </>
          ) : (
            <div className="rounded-md border border-ink-700 bg-ink-900 p-4 text-sm text-ink-300">
              You are watching. Join to trade.
              <button
                type="button"
                onClick={() => setSpectator(false)}
                className="mt-3 block w-full rounded bg-buy py-2 font-bold text-ink-950"
              >
                Join this session
              </button>
            </div>
          )}
        </div>
      </div>
      <section className="flex h-[380px] shrink-0 flex-col border-t border-ink-700 bg-ink-900 lg:h-[250px]">
        <nav className="flex gap-1 overflow-x-auto border-b border-ink-700 px-2 pt-1 [scrollbar-width:none]">
          {(["leaderboard", "surveillance", "brain"] as const).map((t) => (
            <button
              key={t}
              type="button"
              onClick={() => setTab(t)}
              className={`shrink-0 whitespace-nowrap rounded-t px-4 py-1.5 text-xs font-semibold uppercase tracking-wider transition-colors ${
                tab === t ? "bg-ink-800 text-ink-100" : "text-ink-400 hover:text-ink-200"
              }`}
            >
              {TAB_LABEL[t]}
              {t === "surveillance" && warnings > 0 && (
                <span
                  className={`ml-2 rounded px-1.5 text-[10px] ${unseen ? "bg-alert text-ink-950" : "bg-ink-700 text-alert"}`}
                >
                  {warnings}
                </span>
              )}
            </button>
          ))}
        </nav>
        <div className="min-h-0 flex-1 overflow-y-auto px-3 py-1">
          {tab === "leaderboard" && (
            <Leaderboard
              rows={leaderboard}
              me={creds?.participantId}
              onResetKill={creds?.adminToken ? resetKill : undefined}
            />
          )}
          {tab === "surveillance" && <AlertsFeed alerts={alerts} />}
          {tab === "brain" && (
            <AgentBrain agents={agents} decisions={decisions} sessionId={sessionId} />
          )}
        </div>
      </section>

      {needsJoin && (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-ink-950/80">
          <form
            onSubmit={join}
            className="w-[min(24rem,calc(100vw-2rem))] rounded-md border border-ink-600 bg-ink-900 p-5"
          >
            <h2 className="text-lg font-semibold text-ink-100">
              Join {session?.name ?? "session"}
            </h2>
            <p className="mt-1 text-sm text-ink-400">Pick a display name for the leaderboard.</p>
            <div className="mt-3 flex gap-1">
              {(
                [
                  ["trader", "Trader", "Trade against people, bots and AI"],
                  ["regulator", "Regulator", "Don't trade: catch the cheaters"],
                ] as const
              ).map(([id, label, help]) => (
                <button
                  key={id}
                  type="button"
                  onClick={() => setRole(id)}
                  className={`flex-1 rounded border p-2 text-left ${
                    role === id ? "border-buy bg-buy/10" : "border-ink-600 bg-ink-850"
                  }`}
                >
                  <span className="block text-sm font-semibold text-ink-100">{label}</span>
                  <span className="block text-[11px] text-ink-400">{help}</span>
                </button>
              ))}
            </div>
            <input
              value={joinName}
              maxLength={32}
              onChange={(e) => setJoinName(e.target.value)}
              className="mt-3 w-full rounded border border-ink-600 bg-ink-850 px-3 py-2 text-ink-100 outline-none focus:border-ink-400"
            />
            <div className="mt-4 flex gap-2">
              <button
                type="submit"
                className="flex-1 rounded bg-buy py-2 text-sm font-bold text-ink-950"
              >
                {role === "regulator" ? "Join as regulator" : "Join and trade"}
              </button>
              <button
                type="button"
                onClick={() => setSpectator(true)}
                className="rounded bg-ink-700 px-3 text-sm text-ink-200"
              >
                Just watch
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
