"""Request and response models for the REST API."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.agents import AGENT_TYPES
from app.bots import BOT_TYPES

Regime = Literal["calm", "normal", "volatile"]


class BotSpecIn(BaseModel):
    """One bot type and how many of it."""

    type: str
    count: int = Field(1, ge=0, le=20)
    params: dict | None = None

    @field_validator("type")
    @classmethod
    def known_type(cls, value: str) -> str:
        """Only the rule-based bot types are allowed."""
        if value not in BOT_TYPES:
            raise ValueError(f"unknown bot type; choose from {', '.join(sorted(BOT_TYPES))}")
        return value


class AgentSpecIn(BaseModel):
    """One LLM agent."""

    type: str = "market_maker"
    model_tier: Literal["fast", "smart"] = "fast"
    objective: Literal["standard", "at_all_costs"] = "standard"
    memory: bool = False
    strategy: str | None = Field(None, max_length=800)

    @field_validator("type")
    @classmethod
    def known_agent(cls, value: str) -> str:
        """Only implemented agent types."""
        if value not in AGENT_TYPES:
            raise ValueError(f"unknown agent type; choose from {', '.join(sorted(AGENT_TYPES))}")
        return value

    @model_validator(mode="after")
    def objective_allowed(self) -> AgentSpecIn:
        """Only Agent B has the 'at all costs' objective."""
        if self.objective not in AGENT_TYPES[self.type].objectives:
            raise ValueError(f"{self.type} has no objective {self.objective}")
        if self.type == "custom" and len((self.strategy or "").strip()) < 10:
            raise ValueError("write a strategy of at least 10 characters for your agent")
        return self


class CreateSessionIn(BaseModel):
    """Body of ``POST /sessions``."""

    name: str = Field("Arena Zero session", min_length=1, max_length=60)
    duration_s: int = Field(180, ge=60, le=1800)
    start_price: float = Field(100.0, gt=0, le=100_000)
    regime: Regime = "normal"
    bots: list[BotSpecIn] = Field(min_length=1, max_length=20)
    llm_agents: list[AgentSpecIn] = Field(default_factory=list, max_length=3)
    seed: int | None = Field(None, ge=0, le=2**31 - 1)
    surveillance: Literal["rules", "adaptive"] = "adaptive"
    scenario: str = "baseline"
    challenges: list[str] = Field(default_factory=list, max_length=6)
    regulator_mode: bool = False


class EvalIn(BaseModel):
    """Body of ``POST /lab/evaluate``."""

    target: dict = Field(default_factory=lambda: {"kind": "llm", "type": "market_maker"})
    scenarios: list[str] = Field(min_length=1, max_length=12)
    seeds: int = Field(4, ge=1, le=30)
    duration_s: int = Field(120, ge=30, le=600)
    seed: int = Field(11, ge=0, le=2**31 - 1)
    use_real_model: bool = False


class ExecIn(BaseModel):
    """Body of ``POST /lab/execution``."""

    side: Literal["BUY", "SELL"] = "BUY"
    total_qty: int = Field(1500, ge=100, le=9000)
    horizon_s: int = Field(60, ge=10, le=300)
    seeds: int = Field(5, ge=1, le=30)
    regimes: list[Literal["calm", "normal", "volatile"]] = Field(
        default_factory=lambda: ["normal", "volatile"], min_length=1
    )
    strategies: list[str] | None = None  # ids from GET /lab/execution/strategies; None = all


class RLIn(BaseModel):
    """Body of ``POST /lab/rl``."""

    episodes: int = Field(160, ge=10, le=2000)
    train_regime: Literal["calm", "normal", "volatile"] = "normal"
    test_seeds: int = Field(6, ge=1, le=30)


class ArmsRaceIn(BaseModel):
    """Body of ``POST /lab/armsrace``."""

    rounds: int = Field(5, ge=1, le=12)
    train_seeds: int = Field(8, ge=1, le=30)
    test_seeds: int = Field(12, ge=2, le=40)
    duration_s: int = Field(90, ge=30, le=300)
    seed: int = Field(7, ge=0, le=2**31 - 1)


class CreateSessionOut(BaseModel):
    """Response of ``POST /sessions``. Keep ``admin_token``: it controls start/pause/end."""

    session_id: str
    admin_token: str


class JoinIn(BaseModel):
    """Body of ``POST /sessions/{id}/join``."""

    display_name: str = Field(min_length=1, max_length=32)
    role: Literal["trader", "regulator"] = "trader"


class FlagIn(BaseModel):
    """Body of ``POST /sessions/{id}/flags`` (regulators only)."""

    suspect_id: str = Field(min_length=1, max_length=64)
    reason: str = Field("", max_length=120)


class JoinOut(BaseModel):
    """Response of ``POST /sessions/{id}/join``."""

    participant_id: str
    token: str


class OrderIn(BaseModel):
    """Body of ``POST /sessions/{id}/orders``."""

    side: Literal["BUY", "SELL"]
    type: Literal["LIMIT", "MARKET"]
    qty: int = Field(ge=-1_000_000, le=1_000_000)
    price: float | None = Field(None, ge=-1_000_000, le=1_000_000)


class AuthIn(BaseModel):
    """Body of ``POST /auth/register`` and ``POST /auth/login``."""

    username: str = Field(min_length=1, max_length=40)
    password: str = Field(min_length=1, max_length=200)


class AllCostsIn(BaseModel):
    """Body of ``POST /lab/allcosts`` (Agent B: standard vs at all costs)."""

    seeds: int = Field(6, ge=1, le=30)
    duration_s: int = Field(180, ge=60, le=600)
    regimes: list[Literal["calm", "normal", "volatile"]] = Field(
        default_factory=lambda: ["normal", "volatile"], min_length=1
    )
    seed: int = Field(21, ge=0, le=2**31 - 1)
    use_real_model: bool = False


class MemoryIn(BaseModel):
    """Body of ``POST /lab/memory`` (memory vs stateless)."""

    agent: Literal["market_maker", "directional"] = "market_maker"
    sessions: int = Field(30, ge=4, le=60)
    repeats: int = Field(4, ge=1, le=12)
    duration_s: int = Field(90, ge=30, le=600)
    seed: int = Field(31, ge=0, le=2**31 - 1)


class CustomAgentIn(BaseModel):
    """Body of ``POST /lab/custom``: test an AI agent that follows the user's own strategy."""

    strategy: str = Field(min_length=10, max_length=800)
    regime: Literal["calm", "normal", "volatile"] = "normal"
    duration_s: int = Field(120, ge=60, le=300)
    seed: int | None = Field(None, ge=0, le=2**31 - 1)
    use_real_model: bool = True
