"use client";

import { createContext, useCallback, useContext, useRef, useState, type ReactNode } from "react";

type Tone = "info" | "success" | "error" | "warn";

interface Toast {
  id: number;
  tone: Tone;
  text: string;
}

const ToastContext = createContext<(text: string, tone?: Tone) => void>(() => undefined);

const TONE_CLASS: Record<Tone, string> = {
  info: "border-ink-500 bg-ink-800 text-ink-100",
  success: "border-buy/60 bg-ink-800 text-ink-100",
  error: "border-sell/70 bg-ink-800 text-ink-100",
  warn: "border-alert/70 bg-ink-800 text-ink-100",
};

/** Provides `useToast()` and renders the toast stack (bottom right). */
export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const next = useRef(1);

  const push = useCallback((text: string, tone: Tone = "info") => {
    const id = next.current++;
    setToasts((list) => [...list.slice(-3), { id, tone, text }]);
    setTimeout(() => setToasts((list) => list.filter((t) => t.id !== id)), 4500);
  }, []);

  return (
    <ToastContext.Provider value={push}>
      {children}
      <div className="pointer-events-none fixed bottom-4 right-4 z-50 flex w-[min(24rem,calc(100vw-2rem))] flex-col gap-2">
        {toasts.map((t) => (
          <div
            key={t.id}
            role="status"
            className={`pointer-events-auto animate-fade-up rounded-md border-l-4 px-3 py-2 text-sm shadow-lg ${TONE_CLASS[t.tone]}`}
          >
            {t.text}
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

/** Show a toast: `toast("Order rejected", "error")`. */
export function useToast() {
  return useContext(ToastContext);
}
