"""Configuration loading from YAML plus environment overrides."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field


class DataConfig(BaseModel):
    provider: str = "yahoo"
    cache_dir: str = "data/cache"
    auto_adjust: bool = True


class MomentumConfig(BaseModel):
    horizons: list[int] = Field(default_factory=lambda: [20, 60, 120])
    weights: list[float] = Field(default_factory=lambda: [0.25, 0.45, 0.30])
    breakout_lookback: int = 20
    rs_lookback: int = 60
    volume_lookback: int = 20
    sma_fast: int = 50
    min_score: float = 0.15
    require_positive_abs_mom: bool = True
    require_breakout_or_trend: bool = True


class MeanReversionConfig(BaseModel):
    rsi_period: int = 2
    entry_rsi: float = 10.0
    exit_rsi: float = 65.0
    trend_sma: int = 100
    pullback_lookback: int = 5


class DualMomentumConfig(BaseModel):
    horizons: list[int] = Field(default_factory=lambda: [63, 126, 252])
    vol_lookback: int = 63
    top_k: int = 4
    rebalance: str = "monthly"
    cash_proxy: str = "SHY"
    risk_on: list[str] = Field(
        default_factory=lambda: [
            "SPY", "QQQ", "IWM", "DIA", "XLK", "XLF", "XLE", "XLV", "XLI", "XLY", "XLP", "XLU", "GLD", "EFA", "EEM",
        ]
    )
    defensive: list[str] = Field(default_factory=lambda: ["IEF", "TLT", "GLD"])


class AdaptiveConfig(BaseModel):
    horizons: list[int] = Field(default_factory=lambda: [21, 63, 126, 252])
    weights: list[float] = Field(default_factory=lambda: [12.0, 4.0, 2.0, 1.0])
    vol_lookback: int = 63
    top_k: int = 3
    rebalance: str = "monthly"
    cash_proxy: str = "SHY"
    canaries: list[str] = Field(default_factory=lambda: ["SPY", "QQQ", "EFA", "EEM", "IEF"])
    offensive: list[str] = Field(
        default_factory=lambda: [
            "SPY", "QQQ", "IWM", "XLK", "SMH", "XLF", "XLE", "XLY", "XLI", "XLV", "GLD", "EFA", "EEM",
        ]
    )
    defensive: list[str] = Field(default_factory=lambda: ["SHY", "IEF", "TLT", "GLD"])
    weighting: str = "equal"
    vol_target: bool = False
    target_vol: float = 0.155
    max_leverage: float = 1.50
    min_leverage: float = 0.25


class RegimeConfig(BaseModel):
    benchmark: str = "SPY"
    sma_trend: int = 200
    sma_fast: int = 50
    vol_lookback: int = 20
    vol_risk_off: float = 0.28
    vol_choppy: float = 0.20
    atr_lookback: int = 14
    risk_on_scale: float = 1.0
    choppy_scale: float = 0.50
    risk_off_scale: float = 0.0


class SignalsConfig(BaseModel):
    modules: list[str] = Field(default_factory=lambda: ["momentum", "mean_reversion", "regime"])
    momentum: MomentumConfig = Field(default_factory=MomentumConfig)
    mean_reversion: MeanReversionConfig = Field(default_factory=MeanReversionConfig)
    regime: RegimeConfig = Field(default_factory=RegimeConfig)
    dual_momentum: DualMomentumConfig = Field(default_factory=DualMomentumConfig)
    adaptive: AdaptiveConfig = Field(default_factory=AdaptiveConfig)


class RouterConfig(BaseModel):
    max_candidates: int = 6
    min_score: float = 0.15
    exit_score: float = 0.05
    hold_buffer: int = 3
    min_hold_bars: int = 5
    rebalance_band: float = 0.25
    conflict: str = "highest_score"
    core_symbols: list[str] = Field(default_factory=lambda: ["SPY", "QQQ"])
    core_floor_risk_on: float = 0.40
    core_floor_choppy: float = 0.25
    core_trend_sma: int = 200


class RiskConfig(BaseModel):
    risk_per_trade: float = 0.015
    atr_lookback: int = 14
    atr_stop_mult: float = 3.0
    trail_atr_mult: float = 3.5
    use_stops: bool = True
    allow_margin: bool = False
    margin_spread: float = 0.015
    core_max_position_pct: float = 0.35
    max_positions: int = 8
    max_position_pct: float = 0.20
    max_gross_exposure: float = 1.00
    daily_loss_halt: float = 0.03
    max_drawdown_halt: float = 0.15
    drawdown_cooldown_bars: int = 21
    allow_shorts: bool = False


class CostsConfig(BaseModel):
    slippage_bps: float = 5.0
    commission_per_share: float = 0.0
    commission_bps: float = 0.5
    min_commission: float = 0.0


class BacktestConfig(BaseModel):
    execution: str = "next_open"
    warmup_bars: int = 220
    workers: int = 0  # 0 = use all available CPUs


class WalkForwardConfig(BaseModel):
    train_bars: int = 756
    test_bars: int = 252
    step_bars: int = 252
    expanding: bool = False
    metric: str = "sharpe"


class SensitivityConfig(BaseModel):
    atr_stop_mult: list[float] = Field(default_factory=lambda: [2.5, 3.0, 3.5])
    risk_per_trade: list[float] = Field(default_factory=lambda: [0.01, 0.015, 0.02])
    breakout_lookback: list[int] = Field(default_factory=lambda: [15, 20, 30])
    slippage_bps: list[float] = Field(default_factory=lambda: [0.0, 5.0, 10.0, 20.0])
    top_k: list[int] = Field(default_factory=lambda: [3, 4])
    rebalance: list[str] = Field(default_factory=lambda: ["monthly", "weekly"])


class MonteCarloConfig(BaseModel):
    n_sims: int = 1000
    seed: int = 42


class PaperConfig(BaseModel):
    broker: str = "alpaca"
    poll_seconds: int = 60
    once: bool = True


class DashboardConfig(BaseModel):
    host: str = "127.0.0.1"
    port: int = 8000
    runs_dir: str = "runs"


class UniverseConfig(BaseModel):
    benchmark: str = "SPY"
    symbols: list[str]


class EngineConfig(BaseModel):
    universe_file: str = "config/universe.yaml"
    strategy: str = "v2"
    timeframe: str = "1d"
    start_date: str = "2018-01-01"
    end_date: Optional[str] = None
    initial_cash: float = 100_000.0
    data: DataConfig = Field(default_factory=DataConfig)
    signals: SignalsConfig = Field(default_factory=SignalsConfig)
    router: RouterConfig = Field(default_factory=RouterConfig)
    risk: RiskConfig = Field(default_factory=RiskConfig)
    costs: CostsConfig = Field(default_factory=CostsConfig)
    backtest: BacktestConfig = Field(default_factory=BacktestConfig)
    walk_forward: WalkForwardConfig = Field(default_factory=WalkForwardConfig)
    sensitivity: SensitivityConfig = Field(default_factory=SensitivityConfig)
    monte_carlo: MonteCarloConfig = Field(default_factory=MonteCarloConfig)
    paper: PaperConfig = Field(default_factory=PaperConfig)
    dashboard: DashboardConfig = Field(default_factory=DashboardConfig)
    universe: Optional[UniverseConfig] = None


def project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _read_yaml(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    if not isinstance(data, dict):
        raise ValueError(f"YAML root must be a mapping: {path}")
    return data


def load_universe(path: str | Path) -> UniverseConfig:
    raw = _read_yaml(Path(path))
    symbols = [str(s).upper() for s in raw.get("symbols", [])]
    if not symbols:
        raise ValueError(f"Universe file has no symbols: {path}")
    benchmark = str(raw.get("benchmark", "SPY")).upper()
    if benchmark not in symbols:
        symbols = [benchmark, *symbols]
    return UniverseConfig(benchmark=benchmark, symbols=symbols)


def load_config(path: Optional[str | Path] = None, universe_file: Optional[str | Path] = None) -> EngineConfig:
    load_dotenv()
    root = project_root()
    cfg_path = Path(path or os.getenv("TRADECORE_CONFIG", "config/default.yaml"))
    if not cfg_path.is_absolute():
        cfg_path = (root / cfg_path).resolve()
    raw = _read_yaml(cfg_path) if cfg_path.exists() else {}
    cfg = EngineConfig.model_validate(raw)
    if universe_file:
        cfg.universe_file = str(universe_file)

    universe_path = Path(cfg.universe_file)
    if not universe_path.is_absolute():
        universe_path = (root / universe_path).resolve()
    cfg.universe = load_universe(universe_path)

    cache_dir = os.getenv("TRADECORE_DATA_DIR")
    if cache_dir:
        cfg.data.cache_dir = cache_dir
    runs_dir = os.getenv("TRADECORE_RUNS_DIR")
    if runs_dir:
        cfg.dashboard.runs_dir = runs_dir
    return cfg


def resolve_path(path: str | Path) -> Path:
    p = Path(path)
    if p.is_absolute():
        return p
    return (project_root() / p).resolve()


def is_v4_strategy(strategy: str) -> bool:
    return str(strategy).lower() in {"v4", "v4-vol"}


def is_rotation_strategy(strategy: str) -> bool:
    return str(strategy).lower() in {"v3", "v4", "v4-vol"}
