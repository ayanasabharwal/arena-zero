"use client";

import { useEffect, useState, type FormEvent } from "react";

import { ApiError, api } from "@/lib/api";
import { loadAccount, saveAccount, type SignedIn } from "@/lib/storage";

import { useToast } from "./Toasts";

/** The signed-in account, kept in sync across components and tabs. */
export function useAccount(): SignedIn | null {
  const [account, setAccount] = useState<SignedIn | null>(null);
  useEffect(() => {
    const sync = () => setAccount(loadAccount());
    sync();
    window.addEventListener("arenazero:account", sync);
    window.addEventListener("storage", sync);
    return () => {
      window.removeEventListener("arenazero:account", sync);
      window.removeEventListener("storage", sync);
    };
  }, []);
  return account;
}

/** Sign in, create an account, or sign out. Guests can still play. */
export function AccountBox() {
  const toast = useToast();
  const account = useAccount();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const res =
        mode === "login"
          ? await api.login(username.trim(), password)
          : await api.register(username.trim(), password);
      saveAccount(res);
      setPassword("");
      toast(mode === "login" ? `Signed in as ${res.username}` : `Account ${res.username} created`);
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Could not sign in.", "error");
    } finally {
      setBusy(false);
    }
  };

  if (account) {
    return (
      <div className="rounded-md border border-ink-700 bg-ink-900 p-4">
        <div className="text-xs uppercase tracking-wide text-ink-400">Signed in</div>
        <div className="mt-1 flex items-center justify-between">
          <span className="font-semibold text-ink-100">{account.username}</span>
          <button
            type="button"
            onClick={() => saveAccount(null)}
            className="text-xs text-ink-400 hover:text-ink-200"
          >
            Sign out
          </button>
        </div>
        <p className="mt-1 text-xs text-ink-400">
          You play under this name everywhere; your sessions and league points are kept for it.
        </p>
      </div>
    );
  }

  return (
    <form onSubmit={submit} className="rounded-md border border-ink-700 bg-ink-900 p-4">
      <div className="flex gap-3 text-sm">
        {(["login", "register"] as const).map((m) => (
          <button
            key={m}
            type="button"
            onClick={() => setMode(m)}
            className={
              mode === m ? "font-semibold text-ink-100" : "text-ink-400 hover:text-ink-200"
            }
          >
            {m === "login" ? "Sign in" : "Create account"}
          </button>
        ))}
      </div>
      <input
        value={username}
        onChange={(e) => setUsername(e.target.value)}
        placeholder="Username"
        autoComplete="username"
        aria-label="Username"
        className="mt-3 w-full rounded border border-ink-600 bg-ink-850 px-3 py-2 text-sm text-ink-100 outline-none focus:border-ink-400"
      />
      <input
        value={password}
        onChange={(e) => setPassword(e.target.value)}
        type="password"
        placeholder={mode === "register" ? "Password (8+ characters)" : "Password"}
        autoComplete={mode === "register" ? "new-password" : "current-password"}
        aria-label="Password"
        className="mt-2 w-full rounded border border-ink-600 bg-ink-850 px-3 py-2 text-sm text-ink-100 outline-none focus:border-ink-400"
      />
      <button
        type="submit"
        disabled={busy || !username.trim() || !password}
        className="mt-3 w-full rounded bg-ink-600 py-2 text-sm font-bold text-ink-100 hover:bg-ink-500 disabled:opacity-40"
      >
        {busy ? "…" : mode === "login" ? "Sign in" : "Create account"}
      </button>
      <p className="mt-2 text-xs text-ink-400">
        Optional. Guests can play; an account keeps your name, sessions and league record.
      </p>
    </form>
  );
}
