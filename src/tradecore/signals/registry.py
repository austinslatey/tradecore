"""Signal module registry so additional strategies can be plugged in later."""

from __future__ import annotations

from typing import Callable

from tradecore.config import EngineConfig
from tradecore.signals.base import SignalModule
from tradecore.signals.adaptive import AdaptiveMomentumModule
from tradecore.signals.dual_momentum import DualMomentumModule
from tradecore.signals.mean_reversion import MeanReversionModule
from tradecore.signals.momentum import MomentumBreakoutModule
from tradecore.signals.regime import VolatilityRegimeModule

ModuleFactory = Callable[[EngineConfig], SignalModule]

_REGISTRY: dict[str, ModuleFactory] = {}


def register_module(name: str, factory: ModuleFactory) -> None:
    _REGISTRY[name.lower()] = factory


def _momentum_factory(cfg: EngineConfig) -> SignalModule:
    bench = cfg.universe.benchmark if cfg.universe else "SPY"
    return MomentumBreakoutModule(cfg.signals.momentum, benchmark=bench)


def _regime_factory(cfg: EngineConfig) -> SignalModule:
    return VolatilityRegimeModule(cfg.signals.regime)


def _mean_reversion_factory(cfg: EngineConfig) -> SignalModule:
    return MeanReversionModule(cfg.signals.mean_reversion)


def _dual_momentum_factory(cfg: EngineConfig) -> SignalModule:
    return DualMomentumModule(cfg.signals.dual_momentum)


def _adaptive_momentum_factory(cfg: EngineConfig) -> SignalModule:
    return AdaptiveMomentumModule(cfg.signals.adaptive)


register_module("momentum", _momentum_factory)
register_module("mean_reversion", _mean_reversion_factory)
register_module("regime", _regime_factory)
register_module("dual_momentum", _dual_momentum_factory)
register_module("adaptive_momentum", _adaptive_momentum_factory)


def available_modules() -> list[str]:
    return sorted(_REGISTRY)


def build_modules(cfg: EngineConfig) -> list[SignalModule]:
    modules: list[SignalModule] = []
    for name in cfg.signals.modules:
        key = name.lower()
        if key not in _REGISTRY:
            raise KeyError(f"Unknown signal module '{name}'. Registered: {available_modules()}")
        modules.append(_REGISTRY[key](cfg))
    return modules
