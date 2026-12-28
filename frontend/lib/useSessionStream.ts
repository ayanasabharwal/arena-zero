"use client";

// Live session state from the backend WebSocket, with automatic reconnect.

import { useEffect, useReducer, useRef, useState } from "react";

import { WS_URL } from "./config";
import type {
  Account,
  AgentDecision,
  AgentInfo,
  Alert,
  Book,
  Candle,
  LeaderboardRow,
  ServerMessage,
  SessionClock,
  TapeTrade,
} from "./types";

const MAX_TAPE = 80;
const MAX_DECISIONS = 80;

export interface StreamState {
  session: SessionClock | null;
  book: Book | null;
  trades: TapeTrade[];
  candles: Candle[];
  candleVersion: number;
  leaderboard: LeaderboardRow[];
  alerts: Alert[];
  account: Account | null;
  agents: AgentInfo[];
  decisions: AgentDecision[];
}

const initial: StreamState = {
  session: null,
  book: null,
  trades: [],
  candles: [],
  candleVersion: 0,
  leaderboard: [],
  alerts: [],
  account: null,
  agents: [],
  decisions: [],
};

type Action = { kind: "message"; msg: ServerMessage } | { kind: "reset" };

function mergeCandles(existing: Candle[], incoming: Candle[], replace: boolean): Candle[] {
  const byT = new Map<number, Candle>(replace ? [] : existing.map((c) => [c.t, c]));
  for (const c of incoming) byT.set(c.t, c);
  return Array.from(byT.values()).sort((a, b) => a.t - b.t);
}

function reducer(state: StreamState, action: Action): StreamState {
  if (action.kind === "reset") return initial;
  const msg = action.msg;
  switch (msg.type) {
    case "session": {
      const { type: _t, ...clock } = msg;
      return { ...state, session: clock };
    }
    case "book": {
      const { type: _t, ...book } = msg;
      return { ...state, book };
    }
    case "trade": {
      if (msg.initial) return { ...state, trades: [...msg.trades].reverse().slice(0, MAX_TAPE) };
      const seen = new Set(state.trades.map((t) => t.id));
      const fresh = msg.trades.filter((t) => !seen.has(t.id)).reverse();
      if (!fresh.length) return state;
      return { ...state, trades: [...fresh, ...state.trades].slice(0, MAX_TAPE) };
    }
    case "candle":
      return {
        ...state,
        candles: mergeCandles(state.candles, msg.candles, Boolean(msg.initial)),
        candleVersion: state.candleVersion + 1,
      };
    case "leaderboard":
      return { ...state, leaderboard: msg.rows };
    case "alert": {
      const seen = new Set(state.alerts.map((a) => a.alert_id));
      const fresh = msg.alerts.filter((a) => !seen.has(a.alert_id));
      if (!fresh.length && !msg.initial) return state;
      const base = msg.initial ? [] : state.alerts;
      const merged = msg.initial ? msg.alerts : [...base, ...fresh];
      return { ...state, alerts: merged };
    }
    case "agent_decision": {
      const key = (d: AgentDecision) => `${d.agent_id}#${d.decision}`;
      const base = msg.initial ? [] : state.decisions;
      const seen = new Set(base.map(key));
      const fresh = msg.decisions.filter((d) => !seen.has(key(d)));
      return {
        ...state,
        agents: msg.agents,
        decisions: [...base, ...fresh].slice(-MAX_DECISIONS),
      };
    }
    case "account": {
      const { type: _t, ...account } = msg;
      return { ...state, account };
    }
    default:
      return state;
  }
}

export type ConnectionStatus = "connecting" | "open" | "closed" | "not_found";

/** Subscribe to a session's live stream. Pass the participant token to receive your account. */
export function useSessionStream(sessionId: string, token: string | undefined) {
  const [state, dispatch] = useReducer(reducer, initial);
  const [status, setStatus] = useState<ConnectionStatus>("connecting");
  const retry = useRef(0);

  useEffect(() => {
    let socket: WebSocket | null = null;
    let stopped = false;
    let ping: ReturnType<typeof setInterval> | undefined;
    let reconnect: ReturnType<typeof setTimeout> | undefined;

    const connect = () => {
      setStatus("connecting");
      const query = token ? `?token=${encodeURIComponent(token)}` : "";
      socket = new WebSocket(`${WS_URL}/ws/sessions/${sessionId}${query}`);
      socket.onopen = () => {
        retry.current = 0;
        setStatus("open");
        ping = setInterval(() => socket?.send(JSON.stringify({ type: "ping" })), 20_000);
      };
      socket.onmessage = (event) => {
        try {
          dispatch({ kind: "message", msg: JSON.parse(event.data) as ServerMessage });
        } catch {
          // ignore malformed frames
        }
      };
      socket.onclose = (event) => {
        clearInterval(ping);
        if (stopped) return;
        if (event.code === 4404) {
          setStatus("not_found");
          return;
        }
        setStatus("closed");
        const delay = Math.min(5000, 500 * 2 ** retry.current);
        retry.current += 1;
        reconnect = setTimeout(connect, delay);
      };
    };

    dispatch({ kind: "reset" });
    connect();
    return () => {
      stopped = true;
      clearInterval(ping);
      clearTimeout(reconnect);
      socket?.close();
    };
  }, [sessionId, token]);

  return { state, status };
}
