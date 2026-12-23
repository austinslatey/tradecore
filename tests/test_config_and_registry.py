from __future__ import annotations

from tradecore.config import load_config, load_universe, project_root
from tradecore.signals.registry import available_modules, build_modules, register_module
from tradecore.signals.base import SignalModule


def test_default_universe_has_requested_names():
    uni = load_universe(project_root() / "config" / "universe.yaml")
    expected = {"SPY", "QQQ", "IWM", "TLT", "GLD", "XLE", "XLF", "XLK", "SMH", "NVDA", "AAPL", "MSFT", "META", "AMZN", "AMD"}
    assert expected.issubset(set(uni.symbols))
    assert uni.benchmark == "SPY"


def test_etf_universe_is_survivorship_light():
    uni = load_universe(project_root() / "config" / "universe_etf.yaml")
    expected = {
        "SPY", "QQQ", "IWM", "DIA", "XLK", "XLF", "XLE", "XLV", "XLI", "XLP",
        "XLU", "XLY", "TLT", "IEF", "GLD", "EFA", "EEM",
    }
    assert expected == set(uni.symbols)
    assert uni.benchmark == "SPY"
    # Single stocks from the default book must not leak into the ETF universe.
    assert {"NVDA", "AAPL", "MSFT", "META", "AMZN", "AMD", "SMH"}.isdisjoint(set(uni.symbols))


def test_load_etf_universe_override():
    cfg = load_config(project_root() / "config" / "default.yaml", universe_file="config/universe_etf.yaml")
    assert cfg.universe is not None
    assert "EFA" in cfg.universe.symbols
    assert "NVDA" not in cfg.universe.symbols


def test_load_default_config():
    cfg = load_config(project_root() / "config" / "default.yaml")
    assert cfg.universe is not None
    assert cfg.risk.risk_per_trade == 0.015
    assert "momentum" in cfg.signals.modules
    assert "mean_reversion" in cfg.signals.modules
    assert "regime" in cfg.signals.modules


def test_v4_universe_excludes_slow_defensive_sectors():
    uni = load_universe(project_root() / "config" / "universe_v4.yaml")
    expected = {
        "SPY", "QQQ", "IWM", "XLK", "SMH", "XLF", "XLE", "XLY", "XLI", "XLV",
        "GLD", "EFA", "EEM", "SHY", "IEF", "TLT",
    }
    assert expected == set(uni.symbols)
    assert "XLP" not in uni.symbols
    assert "XLU" not in uni.symbols
    cfg = load_config(project_root() / "config" / "v4.yaml")
    assert cfg.strategy == "v4"
    assert "adaptive_momentum" in available_modules()


def test_v3_universe_includes_cash_proxy_and_defensive_sleeves():
    uni = load_universe(project_root() / "config" / "universe_v3.yaml")
    expected = {
        "SPY", "QQQ", "IWM", "DIA", "XLK", "XLF", "XLE", "XLV", "XLI", "XLY",
        "XLP", "XLU", "GLD", "EFA", "EEM", "SHY", "IEF", "TLT",
    }
    assert expected == set(uni.symbols)
    cfg = load_config(project_root() / "config" / "v3.yaml")
    assert cfg.strategy == "v3"
    assert cfg.signals.modules == ["dual_momentum"]
    assert cfg.risk.use_stops is False
    assert "SHY" in cfg.universe.symbols


def test_registry_builds_configured_modules(cfg):
    mods = build_modules(cfg)
    names = [m.name for m in mods]
    assert names == ["momentum", "mean_reversion", "regime"]
    assert "momentum" in available_modules()
    assert "mean_reversion" in available_modules()


def test_registry_accepts_new_module(cfg):
    class Dummy(SignalModule):
        name = "dummy"

        def generate(self, bars, asof, regime=None):
            return []

    register_module("dummy", lambda _cfg: Dummy())
    cfg.signals.modules = ["dummy"]
    mods = build_modules(cfg)
    assert mods[0].name == "dummy"
