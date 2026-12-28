"""Rule-based bots and the bot registry."""

from __future__ import annotations

from app.bots.base import Bot
from app.bots.executor import Executor
from app.bots.honest_extra import BookReader, FastMaker, ValueInvestor, Whale
from app.bots.liquidity import LiquidityProvider
from app.bots.meanrev import MeanReversionTrader
from app.bots.momentum import MomentumTrader
from app.bots.news import NewsShocks
from app.bots.noise import NoiseTrader
from app.bots.redteam import (
    AdaptiveSpoofer,
    Colluder,
    Layerer,
    MomentumIgniter,
    QuoteStuffer,
    WashTrader,
)
from app.bots.rl_maker import RLMaker
from app.bots.spoofer import Spoofer

BOT_TYPES: dict[str, type[Bot]] = {
    cls.info.type: cls
    for cls in (
        NoiseTrader,
        MomentumTrader,
        MeanReversionTrader,
        LiquidityProvider,
        Spoofer,
        BookReader,
        FastMaker,
        Whale,
        AdaptiveSpoofer,
        Layerer,
        QuoteStuffer,
        MomentumIgniter,
        WashTrader,
        Colluder,
        Executor,
        ValueInvestor,
        RLMaker,
    )
}

__all__ = ["BOT_TYPES", "Bot", "NewsShocks"]
