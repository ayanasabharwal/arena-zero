// Client-side replay: rebuilds the book, tape, candles, leaderboard, alerts and agent decisions from
// the session's event log, so a finished session can be re-rendered at any speed.

import type {
  AgentDecision,
  AgentInfo,
  Alert,
  Book,
  Candle,
  LeaderboardRow,
  SessionClock,
  Side,
  TapeTrade,
} from "./types";

export interface LogEvent {
  seq: number;
  ts_ms: number;
  type: string;
  payload: Record<string, unknown>;
}

interface RestingOrder {
  pid: string;
  side: Side;
  price: number; // ticks
  remaining: number;
}

interface Participant {
  pid: string;
  name: string;
  kind: string;
  botType: string | null;
  hidden: boolean;
  position: number;
  cash: number; // cents
  costBasis: number; // cents, signed (avg_cost * position)
  realised: number; // cents
  fills: number;
  volume: number;
  orders: number;
}

const STARTING_CASH_CENTS = 100_000_000;
const MAX_TAPE = 80;

/** Mutable replay state. Feed events in seq order with `apply`; read views with `view`. */
export class ReplayState {
  private orders = new Map<string, RestingOrder>();
  private people = new Map<string, Participant>();
  private candles: Candle[] = [];
  private lastClose: number;
  private tape: TapeTrade[] = [];
  private alerts: Alert[] = [];
  private decisions: AgentDecision[] = [];
  private killed = new Set<string>();
  private alertsBy = new Map<string, number>();
  last: number;
  status: SessionClock["status"] = "created";
  name = "Session";
  regime = "normal";
  durationMs = 0;
  clockMs = 0;
  tradeCount = 0;
  volume = 0;
  cursor = 0; // index of the next event to apply
  candleVersion = 0;

  constructor(startTicks = 10_000) {
    this.last = startTicks;
    this.lastClose = startTicks;
  }

  apply(e: LogEvent): void {
    const p = e.payload;
    switch (e.type) {
      case "session_state": {
        this.status = p.state as SessionClock["status"];
        const cfg = p.config as { name?: string; regime?: string; duration_s?: number } | undefined;
        const eng = p.engine_config as { start_price_ticks?: number } | undefined;
        if (cfg) {
          this.name = cfg.name ?? this.name;
          this.regime = cfg.regime ?? this.regime;
          this.durationMs = (cfg.duration_s ?? 0) * 1000;
        }
        if (eng?.start_price_ticks) {
          this.last = eng.start_price_ticks;
          this.lastClose = eng.start_price_ticks;
        }
        break;
      }
      case "participant_joined": {
        const meta = (p.meta ?? {}) as { bot_type?: string; hidden?: boolean };
        this.people.set(p.participant_id as string, {
          pid: p.participant_id as string,
          name: p.display_name as string,
          kind: p.kind as string,
          botType: meta.bot_type ?? null,
          hidden: Boolean(meta.hidden) || p.kind === "system",
          position: 0,
          cash: STARTING_CASH_CENTS,
          costBasis: 0,
          realised: 0,
          fills: 0,
          volume: 0,
          orders: 0,
        });
        break;
      }
      case "order_submitted": {
        const who = this.people.get(p.participant_id as string);
        if (who) who.orders += 1;
        break;
      }
      case "order_accepted":
        if (p.type === "LIMIT") {
          this.orders.set(p.order_id as string, {
            pid: p.participant_id as string,
            side: p.side as Side,
            price: p.price_ticks as number,
            remaining: p.qty as number,
          });
        }
        break;
      case "trade":
        this.onTrade(e);
        break;
      case "order_cancelled":
        this.orders.delete(p.order_id as string);
        break;
      case "kill_switch":
        this.killed.add(p.participant_id as string);
        break;
      case "kill_reset":
        this.killed.delete(p.participant_id as string);
        break;
      case "alert_raised": {
        const alert = p as unknown as Alert;
        this.alerts.push(alert);
        this.alertsBy.set(alert.participant_id, (this.alertsBy.get(alert.participant_id) ?? 0) + 1);
        break;
      }
      case "agent_decision":
        this.decisions.push(p as unknown as AgentDecision);
        break;
      default:
        break;
    }
  }

  private onTrade(e: LogEvent): void {
    const p = e.payload;
    const price = p.price_ticks as number;
    const qty = p.qty as number;
    const aggressorBuys = p.aggressor_side === "BUY";
    const restingId = (aggressorBuys ? p.sell_order_id : p.buy_order_id) as string;
    const aggressorId = (aggressorBuys ? p.buy_order_id : p.sell_order_id) as string;
    this.setRemaining(restingId, p.resting_remaining as number);
    this.setRemaining(aggressorId, p.aggressor_remaining as number);
    this.fill(p.buyer_id as string, "BUY", price, qty);
    this.fill(p.seller_id as string, "SELL", price, qty);
    this.last = price;
    this.tradeCount += 1;
    this.volume += qty;
    this.tape.unshift({
      id: p.trade_id as number,
      ts_ms: e.ts_ms,
      price: price / 100,
      qty,
      aggressor: p.aggressor_side as Side,
    });
    if (this.tape.length > MAX_TAPE) this.tape.pop();
    const candle = this.candleFor(Math.floor(e.ts_ms / 1000));
    candle.h = Math.max(candle.h, price / 100);
    candle.l = Math.min(candle.l, price / 100);
    candle.c = price / 100;
    candle.v += qty;
    this.lastClose = price;
    this.candleVersion += 1;
  }

  private setRemaining(orderId: string, remaining: number): void {
    const order = this.orders.get(orderId);
    if (!order) return;
    if (remaining <= 0) this.orders.delete(orderId);
    else order.remaining = remaining;
  }

  /** Average-cost accounting, mirroring backend/app/engine/accounts.py (in cents). */
  private fill(pid: string, side: Side, price: number, qty: number): void {
    const a = this.people.get(pid);
    if (!a) return;
    a.cash += side === "BUY" ? -price * qty : price * qty;
    a.fills += 1;
    a.volume += qty;
    const dq = side === "BUY" ? qty : -qty;
    if (a.position === 0 || a.position > 0 === dq > 0) {
      a.costBasis += price * dq;
      a.position += dq;
      return;
    }
    const sign = a.position > 0 ? 1 : -1;
    const closing = Math.min(Math.abs(dq), Math.abs(a.position));
    const avg = a.costBasis / a.position;
    a.realised += (price - avg) * closing * sign;
    a.costBasis -= avg * closing * sign;
    a.position -= closing * sign;
    const remainder = Math.abs(dq) - closing;
    if (a.position === 0) a.costBasis = 0;
    if (remainder > 0) {
      a.position = remainder * (dq > 0 ? 1 : -1);
      a.costBasis = price * a.position;
    }
  }

  private candleFor(second: number): Candle {
    const lastCandle = this.candles[this.candles.length - 1];
    if (lastCandle && lastCandle.t === second) return lastCandle;
    let next = lastCandle ? lastCandle.t + 1 : second;
    while (next <= second) {
      const c = this.lastClose / 100;
      this.candles.push({ t: next, o: c, h: c, l: c, c, v: 0 });
      next += 1;
    }
    return this.candles[this.candles.length - 1];
  }

  /** Fill flat candles up to the current clock (seconds with no trades). */
  roll(ms: number): void {
    const before = this.candles.length;
    this.candleFor(Math.floor(ms / 1000));
    if (this.candles.length !== before) this.candleVersion += 1;
  }

  private bestBid(): number | null {
    let best: number | null = null;
    this.orders.forEach((o) => {
      if (o.side === "BUY" && (best === null || o.price > best)) best = o.price;
    });
    return best;
  }

  private bestAsk(): number | null {
    let best: number | null = null;
    this.orders.forEach((o) => {
      if (o.side === "SELL" && (best === null || o.price < best)) best = o.price;
    });
    return best;
  }

  private mark(): number {
    const bid = this.bestBid();
    const ask = this.bestAsk();
    return bid !== null && ask !== null ? (bid + ask) / 2 : this.last;
  }

  book(levels = 10): Book {
    const agg = { BUY: new Map<number, number>(), SELL: new Map<number, number>() };
    this.orders.forEach((o) =>
      agg[o.side].set(o.price, (agg[o.side].get(o.price) ?? 0) + o.remaining),
    );
    const bids = Array.from(agg.BUY.entries())
      .sort((a, b) => b[0] - a[0])
      .slice(0, levels)
      .map(([p, q]) => [p / 100, q] as [number, number]);
    const asks = Array.from(agg.SELL.entries())
      .sort((a, b) => a[0] - b[0])
      .slice(0, levels)
      .map(([p, q]) => [p / 100, q] as [number, number]);
    const bid = this.bestBid();
    const ask = this.bestAsk();
    return {
      last: this.last / 100,
      mid: bid !== null && ask !== null ? (bid + ask) / 200 : null,
      best_bid: bid !== null ? bid / 100 : null,
      best_ask: ask !== null ? ask / 100 : null,
      spread: bid !== null && ask !== null ? (ask - bid) / 100 : null,
      bids,
      asks,
      trade_count: this.tradeCount,
      volume: this.volume,
    };
  }

  leaderboard(): LeaderboardRow[] {
    const mark = this.mark();
    const rows = Array.from(this.people.values())
      .filter((a) => !a.hidden)
      .map((a) => {
        const unreal = a.position ? a.position * mark - a.costBasis : 0;
        return {
          rank: 0,
          participant_id: a.pid,
          display_name: a.name,
          kind: a.kind as LeaderboardRow["kind"],
          bot_type: a.botType,
          position: a.position,
          realised_pnl: a.realised / 100,
          unrealised_pnl: unreal / 100,
          total_pnl: (a.realised + unreal) / 100,
          fills: a.fills,
          volume: a.volume,
          orders: a.orders,
          alerts: this.alertsBy.get(a.pid) ?? 0,
          kill_switched: this.killed.has(a.pid),
        };
      })
      .sort((x, y) => y.total_pnl - x.total_pnl);
    rows.forEach((r, i) => (r.rank = i + 1));
    return rows;
  }

  agents(): AgentInfo[] {
    const byAgent = new Map<string, AgentDecision[]>();
    for (const d of this.decisions)
      byAgent.set(d.agent_id, [...(byAgent.get(d.agent_id) ?? []), d]);
    const agents: AgentInfo[] = [];
    byAgent.forEach((list, id) => {
      const last = list[list.length - 1];
      const calls = list.flatMap((d) => d.tool_calls.filter((c) => !c.context));
      agents.push({
        participant_id: id,
        display_name: last.display_name,
        agent_type: last.agent_type,
        tier: last.tier,
        model: last.model,
        provider: last.provider,
        interval_s: 0,
        fallback: last.fallback,
        stats: {
          decisions: list.length,
          llm_decisions: list.filter((d) => !d.skipped && d.mode !== "fallback").length,
          fallback_decisions: list.filter((d) => d.mode === "fallback").length,
          skipped: list.filter((d) => d.skipped).length,
          tool_calls: calls.length,
          invalid_tool_calls: calls.filter((c) => c.result.status === "ERROR").length,
          ignored_tool_calls: list.reduce((n, d) => n + d.ignored_tool_calls, 0),
          tokens_in: list.reduce((n, d) => n + d.tokens_in, 0),
          tokens_out: list.reduce((n, d) => n + d.tokens_out, 0),
          cost_usd: list.reduce((n, d) => n + d.cost_usd, 0),
        },
        budget: (last as unknown as { budget: AgentInfo["budget"] }).budget,
      });
    });
    return agents;
  }

  view() {
    return {
      session: {
        session_id: "",
        name: this.name,
        status: this.status,
        clock_ms: this.clockMs,
        duration_ms: this.durationMs,
        remaining_ms: Math.max(0, this.durationMs - this.clockMs),
        regime: this.regime,
        end_reason: null,
      } satisfies SessionClock,
      book: this.book(),
      trades: [...this.tape],
      candles: [...this.candles],
      candleVersion: this.candleVersion,
      leaderboard: this.leaderboard(),
      alerts: [...this.alerts],
      agents: this.agents(),
      decisions: [...this.decisions],
    };
  }
}

/** Build the replay state at time `ms` by applying every event with ts_ms <= ms. */
export function stateAt(events: LogEvent[], ms: number): ReplayState {
  const state = new ReplayState();
  advance(state, events, ms);
  return state;
}

/** Apply events up to and including time `ms` (forward only). */
export function advance(state: ReplayState, events: LogEvent[], ms: number): void {
  while (state.cursor < events.length && events[state.cursor].ts_ms <= ms) {
    state.apply(events[state.cursor]);
    state.cursor += 1;
  }
  state.clockMs = ms;
  if (state.status !== "created") state.roll(ms);
}
