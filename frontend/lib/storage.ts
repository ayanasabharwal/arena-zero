// Per-session credentials kept in the browser's localStorage.

export interface SessionCreds {
  participantId?: string;
  token?: string;
  adminToken?: string;
  displayName?: string;
  role?: "trader" | "regulator";
}

const key = (sessionId: string) => `arenazero:${sessionId}`;

/** Read saved credentials for a session (empty object if none or storage is unavailable). */
export function loadCreds(sessionId: string): SessionCreds {
  try {
    const raw = window.localStorage.getItem(key(sessionId));
    return raw ? (JSON.parse(raw) as SessionCreds) : {};
  } catch {
    return {};
  }
}

/** Merge and save credentials for a session. */
export function saveCreds(sessionId: string, creds: SessionCreds): SessionCreds {
  const merged = { ...loadCreds(sessionId), ...creds };
  try {
    window.localStorage.setItem(key(sessionId), JSON.stringify(merged));
  } catch {
    // Storage can be blocked (private mode); credentials then live only in memory.
  }
  return merged;
}

/** The name to prefill: your account name if signed in, else the last guest name used. */
export function lastDisplayName(): string {
  try {
    const account = loadAccount();
    if (account) return account.username;
    return window.localStorage.getItem("arenazero:name") ?? "";
  } catch {
    return "";
  }
}

/** Remember the display name for next time. */
export function rememberDisplayName(name: string): void {
  try {
    window.localStorage.setItem("arenazero:name", name);
  } catch {
    // ignore
  }
}

export interface SignedIn {
  username: string;
  token: string;
}

/** The signed-in account (null for guests). */
export function loadAccount(): SignedIn | null {
  try {
    const raw = window.localStorage.getItem("arenazero:account");
    return raw ? (JSON.parse(raw) as SignedIn) : null;
  } catch {
    return null;
  }
}

/** Remember (or forget, with null) the signed-in account, and tell open pages. */
export function saveAccount(account: SignedIn | null): void {
  try {
    if (account) window.localStorage.setItem("arenazero:account", JSON.stringify(account));
    else window.localStorage.removeItem("arenazero:account");
    window.dispatchEvent(new Event("arenazero:account"));
  } catch {
    // ignore
  }
}
