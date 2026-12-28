// Arena: rooms, weekly challenge, league, regulator flags, challenge results.

import { API_URL } from "./config";

async function call<T>(path: string, init?: RequestInit, token?: string): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    cache: "no-store",
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    const d = (body as { detail?: unknown }).detail;
    throw new Error(typeof d === "string" ? d : `Request failed (${res.status})`);
  }
  return body as T;
}

export interface Room {
  session_id: string;
  name: string;
  status: string;
  remaining_ms: number;
  duration_s: number;
  scenario: string;
  challenges: string[];
  traders: number;
  regulators: number;
  agents: number;
  bots: number;
}

export interface Card {
  id: string;
  label: string;
  goal: string;
  done?: boolean;
}

export interface Flag {
  by: string;
  suspect: string;
  reason: string;
  ts_ms: number;
  verdict?: string;
  points?: number;
  suspect_name?: string;
}

export interface ArenaPlayer {
  participant_id: string;
  name: string;
  role: "trader" | "regulator";
  rank?: number;
  of?: number;
  pnl?: number;
  fills?: number;
  cards: Card[];
  void: boolean;
  points: number;
  placement_points?: number;
  flags?: Flag[];
}

export interface SessionArena {
  ended: boolean;
  challenges: Card[];
  players?: ArenaPlayer[];
  weekly?: boolean;
  season?: string;
}

export interface LeagueRow {
  name: string;
  points: number;
  sessions: number;
  wins: number;
  best_rank: number | null;
  voided: number;
  regulator_points: number;
  achievements: string[];
}

export interface League {
  season: string;
  seasons: string[];
  table: LeagueRow[];
  achievement_labels: Record<string, string>;
  points: { placement: number[]; card: number; regulator: Record<string, number> };
}

export interface Weekly {
  season: string;
  name: string;
  duration_s: number;
  regime: string;
  scenario: string;
  seed: number;
  challenges: string[];
  bots: { type: string; count: number }[];
  llm_agents: { type: string; model_tier: "fast" | "smart" }[];
}

export const arenaApi = {
  rooms: () => call<Room[]>("/arena/rooms"),
  weekly: () => call<Weekly>("/arena/weekly"),
  league: (season?: string) => call<League>(`/arena/league${season ? `?season=${season}` : ""}`),
  challenges: () =>
    call<{
      challenges: Record<string, { label: string; goal: string }>;
      achievements: Record<string, string>;
    }>("/arena/challenges"),
  player: (name: string) =>
    call<{ name: string; achievements: string[] }>(`/arena/players/${encodeURIComponent(name)}`),
  session: (id: string) => call<SessionArena>(`/sessions/${id}/arena`),
  flag: (id: string, token: string, suspect: string, reason: string) =>
    call<Flag>(
      `/sessions/${id}/flags`,
      { method: "POST", body: JSON.stringify({ suspect_id: suspect, reason }) },
      token,
    ),
  myFlags: (id: string, token: string) => call<Flag[]>(`/sessions/${id}/flags`, undefined, token),
};
