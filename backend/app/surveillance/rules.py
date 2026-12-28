"""Surveillance rule parameters, alert records and per-order tracking state (spec section 7)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class Severity(StrEnum):
    """Alert severity."""

    INFO = "INFO"
    WARN = "WARN"
    CRITICAL = "CRITICAL"


class Rule(StrEnum):
    """Rule identifiers shown in the UI and report."""

    SPOOFING = "spoofing"
    LAYERING = "layering"
    POSITION_LIMIT = "position_limit"
    LOSS_LIMIT = "loss_limit"
    ORDER_TO_TRADE = "order_to_trade"
    SUSPICION = "suspicion"  # adaptive engine


@dataclass
class SurveillanceParams:
    """All thresholds, with the spec defaults."""

    # Rule 1: spoofing
    spoof_size_multiple: float = 5.0  # order >= 5x median order size
    spoof_min_distance_ticks: int = 2  # >= 2 ticks from the same-side touch
    spoof_max_lifetime_ms: int = 3000  # cancelled within 3 s
    spoof_max_fill_ratio: float = 0.10  # < 10% filled
    spoof_pattern_window_ms: int = 5000  # whole pattern inside 5 s
    spoof_critical_count: int = 3  # 3rd occurrence ...
    spoof_critical_window_ms: int = 60_000  # ... within 60 s => CRITICAL + kill switch
    # Rule 2: layering
    layer_min_levels: int = 3
    layer_size_multiple: float = 5.0
    layer_max_lifetime_ms: int = 3000
    layer_cancel_share: float = 0.5  # "mostly cancelled"
    # Rule 3: position limit
    position_warn_fraction: float = 0.9
    position_rearm_fraction: float = 0.8
    position_info_throttle_ms: int = 5000
    # Rule 4: loss limit (currency units)
    loss_limit: float = 50_000.0
    # Rule 5: order-to-trade ratio
    otr_max_ratio: float = 50.0
    otr_window_ms: int = 60_000
    otr_check_every_ms: int = 1000
    # Median order size estimation
    median_sample_size: int = 1000
    median_min_samples: int = 30

    def to_dict(self) -> dict:
        """Serialise for the report and UI."""
        return dict(self.__dict__)


@dataclass
class Alert:
    """One surveillance alert (also logged as an ``alert_raised`` event)."""

    alert_id: str
    ts_ms: int
    participant_id: str
    display_name: str
    rule: Rule
    severity: Severity
    explanation: str
    evidence: dict = field(default_factory=dict)
    kill_switch: bool = False

    def to_dict(self) -> dict:
        """Serialise for events, the API and the UI."""
        return {
            "alert_id": self.alert_id,
            "ts_ms": self.ts_ms,
            "participant_id": self.participant_id,
            "display_name": self.display_name,
            "rule": self.rule.value,
            "severity": self.severity.value,
            "explanation": self.explanation,
            "evidence": self.evidence,
            "kill_switch": self.kill_switch,
        }


@dataclass
class TrackedOrder:
    """What surveillance remembers about one accepted LIMIT order."""

    order_id: str
    participant_id: str
    side: str
    price_ticks: int
    qty: int
    placed_ts_ms: int
    median_at_placement: float | None
    distance_from_touch: int | None
    marketable: bool
    filled: int = 0
    live: bool = True
    cancelled_ts_ms: int | None = None
    cancel_reason: str | None = None
    opposite_trades: list[int] = field(default_factory=list)

    def is_large(self, multiple: float) -> bool:
        """At least ``multiple`` x the median order size at the time it was placed."""
        return (
            self.median_at_placement is not None and self.qty >= multiple * self.median_at_placement
        )


@dataclass
class LayerCandidate:
    """A set of simultaneously resting orders on one side that looks like a layer."""

    participant_id: str
    side: str
    order_ids: frozenset[str]
    total_qty: int
    formed_ts_ms: int
    reported: bool = False
