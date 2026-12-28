"""Derived market data: 1-second OHLC candles and volume, built from trade events."""

from __future__ import annotations

from dataclasses import dataclass

from app.engine.events import Event, EventType


@dataclass
class Candle:
    """One 1-second OHLC bar. Prices in ticks; ``t`` is the session second."""

    t: int
    o: int
    h: int
    low: int
    c: int
    v: int

    def to_dict(self) -> dict:
        """Serialise in display units."""
        return {
            "t": self.t,
            "o": self.o / 100,
            "h": self.h / 100,
            "l": self.low / 100,
            "c": self.c / 100,
            "v": self.v,
        }


class MarketData:
    """Consumes events and maintains a continuous 1-second candle series.

    Seconds with no trades get a flat candle at the previous close so the chart has no gaps.
    """

    def __init__(self, start_price_ticks: int) -> None:
        self.candles: list[Candle] = []
        self._last_close = start_price_ticks
        self.volume = 0
        self.dirty: set[int] = set()

    def on_event(self, event: Event) -> None:
        """Feed one event (only trades matter)."""
        if event.type is not EventType.TRADE:
            return
        price, qty = event.payload["price_ticks"], event.payload["qty"]
        candle = self._candle_for(event.ts_ms // 1000)
        candle.h = max(candle.h, price)
        candle.low = min(candle.low, price)
        candle.c = price
        candle.v += qty
        self._last_close = price
        self.volume += qty
        self.dirty.add(candle.t)

    def roll(self, ts_ms: int) -> None:
        """Make sure a candle exists for every second up to ``ts_ms``."""
        self._candle_for(ts_ms // 1000)

    def _candle_for(self, second: int) -> Candle:
        if self.candles and self.candles[-1].t == second:
            return self.candles[-1]
        next_t = self.candles[-1].t + 1 if self.candles else second
        while next_t <= second:
            close = self._last_close
            self.candles.append(Candle(next_t, close, close, close, close, 0))
            self.dirty.add(next_t)
            next_t += 1
        return self.candles[-1]

    def take_dirty(self) -> list[dict]:
        """Candles changed since the last call (for streaming)."""
        out = [c.to_dict() for c in self.candles if c.t in self.dirty]
        self.dirty.clear()
        return out

    def last(self, n: int) -> list[dict]:
        """The last ``n`` candles."""
        return [c.to_dict() for c in self.candles[-n:]]
