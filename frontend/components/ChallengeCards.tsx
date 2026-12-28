"use client";

import { useEffect, useState } from "react";

import { arenaApi, type Card } from "@/lib/arena";

/** The session's challenge cards, shown beside the order entry. */
export function ChallengeCards({ sessionId }: { sessionId: string }) {
  const [cards, setCards] = useState<Card[]>([]);
  useEffect(() => {
    arenaApi
      .session(sessionId)
      .then((a) => setCards(a.challenges))
      .catch(() => undefined);
  }, [sessionId]);
  if (cards.length === 0) return null;
  return (
    <div className="rounded-md border border-ink-700 bg-ink-900 p-2">
      <div className="text-[10px] font-semibold uppercase tracking-wider text-ink-400">
        Challenge cards
      </div>
      {cards.map((c) => (
        <div key={c.id} className="mt-1 text-[11px]">
          <span className="font-semibold text-alert">◆ {c.label}</span>{" "}
          <span className="text-ink-400">{c.goal}</span>
        </div>
      ))}
    </div>
  );
}
