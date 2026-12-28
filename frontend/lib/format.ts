// Number and time formatting used everywhere in the UI.

const price2 = new Intl.NumberFormat("en-US", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});
const int = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });

/** A price with 2 decimals, or an em dash when missing. */
export function fmtPrice(value: number | null | undefined): string {
  return value === null || value === undefined ? "—" : price2.format(value);
}

/** Money with thousand separators and 2 decimals. */
export function fmtMoney(value: number | null | undefined): string {
  return value === null || value === undefined ? "—" : price2.format(value);
}

/** Signed money, e.g. +1,234.50 / -12.00. */
export function fmtSigned(value: number): string {
  const sign = value > 0 ? "+" : value < 0 ? "−" : "";
  return `${sign}${price2.format(Math.abs(value))}`;
}

/** Integer with thousand separators. */
export function fmtInt(value: number | null | undefined): string {
  return value === null || value === undefined ? "—" : int.format(value);
}

/** Session milliseconds as m:ss. */
export function fmtClock(ms: number): string {
  const total = Math.max(0, Math.floor(ms / 1000));
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
}

/** Tailwind text colour for a signed number. */
export function pnlClass(value: number): string {
  if (value > 0) return "text-buy";
  if (value < 0) return "text-sell";
  return "text-ink-200";
}

const REASONS: Record<string, string> = {
  INVALID_QTY: "Quantity must be between 1 and the max order size (500).",
  INVALID_PRICE: "Price must be positive and on the 0.01 tick grid.",
  PRICE_BAND: "Limit price is more than 20% away from the last trade.",
  INSUFFICIENT_BUYING_POWER: "Not enough buying power for this order.",
  POSITION_LIMIT: "This order could take your position past the ±1,000 limit.",
  KILL_SWITCHED: "You are kill-switched: surveillance has blocked your orders.",
  SESSION_NOT_RUNNING: "The session is not running.",
  RATE_LIMIT: "Too many orders: humans may send at most 5 per second.",
  UNKNOWN_PARTICIPANT: "You are not a participant in this session.",
  UNKNOWN_ORDER: "That order does not exist.",
  NOT_OWNER: "You can only cancel your own orders.",
  ORDER_NOT_OPEN: "That order is no longer open.",
};

/** Human-readable explanation of an engine reject code. */
export function explainReject(code: string | undefined): string {
  if (!code) return "Rejected.";
  return `${code}: ${REASONS[code] ?? "Rejected by the exchange."}`;
}

const BOT_LABELS: Record<string, string> = {
  liquidity: "Market maker",
  noise: "Noise",
  momentum: "Momentum",
  meanrev: "Mean reversion",
  spoofer: "Spoofer",
  book_reader: "Book reader",
  fast_maker: "Fast maker",
  whale: "Whale",
  adaptive_spoofer: "Adaptive spoofer",
  layerer: "Layerer",
  quote_stuffer: "Quote stuffer",
  ignition: "Momentum igniter",
  wash: "Wash trader",
  colluder: "Colluder",
  market_maker: "Market Maker",
  external_agent: "Your agent",
  value: "Value investor",
  rl_maker: "RL market maker",
  executor: "Executor",
  sdk_agent: "Your agent",
  llm_market_maker: "Market Maker",
  llm_directional: "Directional (Agent B)",
};

/** Short label for a bot type. */
export function botLabel(type: string | null): string {
  return type ? (BOT_LABELS[type] ?? type) : "";
}
