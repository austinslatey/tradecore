"""CLI entrypoints: backtest, stress-test, paper-run, dashboard."""

from __future__ import annotations

import argparse
import json
import sys
import time
from copy import deepcopy
from datetime import datetime
from pathlib import Path

from tradecore.artifacts import save_backtest_run, save_stress_report
from tradecore.backtest.engine import BacktestEngine
from tradecore.backtest.montecarlo import monte_carlo_trades
from tradecore.backtest.sensitivity import cost_sensitivity, parameter_sweep
from tradecore.backtest.walkforward import walk_forward
from tradecore.config import load_config, resolve_path
from tradecore.data.yahoo import YahooDataProvider
from tradecore.paper import run_paper_loop


def _load_bars(cfg):
    if cfg.universe is None:
        raise RuntimeError("Universe missing")
    provider = YahooDataProvider(cache_dir=str(resolve_path(cfg.data.cache_dir)), auto_adjust=cfg.data.auto_adjust)
    end = cfg.end_date or datetime.utcnow().strftime("%Y-%m-%d")
    print(f"Loading {cfg.timeframe} bars for {len(cfg.universe.symbols)} symbols from {cfg.start_date} to {end}...")
    return provider.get_bars(cfg.universe.symbols, start=cfg.start_date, end=end, timeframe=cfg.timeframe)


def _print_metrics(title: str, metrics: dict) -> None:
    print(f"\n=== {title} ===")
    keys = [
        "start",
        "end",
        "cagr",
        "sharpe",
        "sortino",
        "max_drawdown",
        "calmar",
        "win_rate",
        "profit_factor",
        "n_trades",
        "turnover",
        "slippage_drag",
        "total_return",
        "benchmark_cagr",
        "benchmark_sharpe",
        "benchmark_max_drawdown",
        "benchmark_total_return",
        "excess_cagr",
    ]
    for k in keys:
        if k in metrics:
            v = metrics[k]
            if isinstance(v, float):
                print(f"{k:28s} {v: .4f}")
            else:
                print(f"{k:28s} {v}")


def _strategy_config(strategy: str | None, config: str | None) -> str | None:
    if config:
        return config
    if strategy:
        key = strategy.lower()
        if key == "v3":
            return "config/v3.yaml"
        if key == "v4":
            return "config/v4.yaml"
        if key == "v4-vol":
            return "config/v4_vol.yaml"
    return config


def _universe_arg(value: str | None) -> str | None:

    if value is None:
        return None
    if value.lower() in {"etf", "etfs", "universe_etf"}:
        return "config/universe_etf.yaml"
    if value.lower() in {"v3", "universe_v3", "dual_momentum"}:
        return "config/universe_v3.yaml"
    if value.lower() in {"v4", "universe_v4", "adaptive"}:
        return "config/universe_v4.yaml"
    return value


def cmd_backtest(args: argparse.Namespace) -> int:
    cfg = load_config(
        _strategy_config(getattr(args, "strategy", None), args.config),
        universe_file=_universe_arg(getattr(args, "universe", None)),
    )
    if getattr(args, "strategy", None):
        cfg.strategy = args.strategy.lower()
    if args.start:
        cfg.start_date = args.start
    if args.end:
        cfg.end_date = args.end
    if args.slippage_bps is not None:
        cfg.costs.slippage_bps = args.slippage_bps
    bars = _load_bars(cfg)
    result = BacktestEngine(cfg).run(bars)
    out = save_backtest_run(result, cfg.dashboard.runs_dir, name=args.name)
    _print_metrics("Backtest vs SPY buy-and-hold", result.metrics)
    print(f"\nWrote artifacts to {out}")
    return 0


def cmd_stress(args: argparse.Namespace) -> int:
    cfg = load_config(
        _strategy_config(getattr(args, "strategy", None), args.config),
        universe_file=_universe_arg(getattr(args, "universe", None)),
    )
    if getattr(args, "strategy", None):
        cfg.strategy = args.strategy.lower()
    if args.start:
        cfg.start_date = args.start
    if args.end:
        cfg.end_date = args.end
    bars = _load_bars(cfg)
    workers = args.workers if getattr(args, "workers", None) is not None else cfg.backtest.workers
    started = time.perf_counter()

    print("Running baseline backtest...")
    baseline = BacktestEngine(cfg).run(bars)
    run_name = "latest" if args.report_stem == "latest_stress_test" else args.report_stem
    save_backtest_run(baseline, cfg.dashboard.runs_dir, name=run_name)
    _print_metrics("Baseline full-sample (in-sample parameters)", baseline.metrics)

    print("\nRunning walk-forward validation...")
    wf = walk_forward(cfg, bars, workers=workers)
    _print_metrics("Walk-forward out-of-sample", wf["metrics"])

    print("\nRunning cost-sensitivity sweep...")
    costs = cost_sensitivity(cfg, bars, workers=workers)
    for row in costs:
        m = row["metrics"]
        print(f"  slippage {row['slippage_bps']:5.1f} bps  CAGR={m['cagr']:.4f}  Sharpe={m['sharpe']:.4f}  MaxDD={m['max_drawdown']:.4f}")

    sweep = []
    if not args.skip_sweep:
        print("\nRunning parameter sensitivity sweep...")
        sweep = parameter_sweep(cfg, bars, workers=workers)
        print(f"  evaluated {len(sweep)} parameter combinations")

    print("\nRunning Monte Carlo trade resampling...")
    mc = monte_carlo_trades(
        baseline.trades,
        initial_cash=cfg.initial_cash,
        n_sims=cfg.monte_carlo.n_sims,
        seed=cfg.monte_carlo.seed,
    )
    print(
        f"  DD p05/p50/p95 = {mc['max_drawdown_p05']:.4f} / {mc['max_drawdown_p50']:.4f} / {mc['max_drawdown_p95']:.4f}"
    )
    print(f"  P(terminal < start) = {mc['prob_loss']:.3f}")

    payload = {
        "baseline": baseline.metrics,
        "walk_forward": {
            "metrics": wf["metrics"],
            "windows": [
                {
                    "train_start": w["train_start"],
                    "train_end": w["train_end"],
                    "test_start": w["test_start"],
                    "test_end": w["test_end"],
                    "best_params": w["best_params"],
                    "train_score": w["train_score"],
                    "oos_metrics": w["oos_metrics"],
                }
                for w in wf["windows"]
            ],
        },
        "cost_sensitivity": costs,
        "parameter_sweep": [
            {"params": r["params"], "cagr": r["metrics"]["cagr"], "sharpe": r["metrics"]["sharpe"], "max_drawdown": r["metrics"]["max_drawdown"]}
            for r in sweep
        ],
        "monte_carlo": mc,
    }
    # Persist walk-forward equity for the dashboard extras.
    extras = {
        "walk_forward_metrics": wf["metrics"],
        "monte_carlo": mc,
        "cost_sensitivity": [
            {"slippage_bps": r["slippage_bps"], "cagr": r["metrics"]["cagr"], "sharpe": r["metrics"]["sharpe"]}
            for r in costs
        ],
    }
    save_backtest_run(baseline, cfg.dashboard.runs_dir, name=run_name, extras=extras)
    path = save_stress_report(payload, cfg.dashboard.runs_dir, name=f"stress_{run_name}")
    reports = resolve_path("reports")
    reports.mkdir(parents=True, exist_ok=True)
    report_path = reports / f"{args.report_stem}.json"
    report_path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    elapsed = time.perf_counter() - started
    print(f"\nWrote stress artifacts to {path}")
    print(f"Wrote report to {report_path}")
    print(f"Stress test elapsed: {elapsed:.1f}s")
    return 0


def cmd_paper(args: argparse.Namespace) -> int:
    cfg = load_config(
        _strategy_config(getattr(args, "strategy", None), args.config),
        universe_file=_universe_arg(args.universe),
    )
    if getattr(args, "strategy", None):
        cfg.strategy = args.strategy.lower()
    snapshot = run_paper_loop(cfg, dry_run=args.dry_run, once=not args.loop)
    print(json.dumps({k: snapshot[k] for k in ("timestamp", "broker", "paper", "dry_run", "regime", "halted")}, indent=2))
    print(f"Orders: {len(snapshot['orders'])}  Targets: {len(snapshot['targets'])}")
    return 0


def cmd_dashboard(args: argparse.Namespace) -> int:
    import uvicorn

    cfg = load_config(args.config, universe_file=_universe_arg(getattr(args, "universe", None)))
    host = args.host or cfg.dashboard.host
    port = args.port or cfg.dashboard.port
    print(f"Dashboard: http://{host}:{port}")
    uvicorn.run("tradecore.dashboard.app:app", host=host, port=port, reload=False)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="tradecore", description="TradeCore automated trading engine")
    p.add_argument("--config", default=None, help="Path to YAML config")
    p.add_argument(
        "--universe",
        default=None,
        help="Universe YAML path, or 'etf' / 'v3' for the built-in universes",
    )
    p.add_argument(
        "--strategy",
        default=None,
        choices=["v1", "v2", "v3", "v4", "v4-vol"],
        help="Strategy preset. v3 loads config/v3.yaml; v4 loads config/v4.yaml; v4-vol loads config/v4_vol.yaml",
    )
    sub = p.add_subparsers(dest="command", required=True)

    universe_help = "Universe YAML path, or 'etf' / 'v3' for the built-in universes"

    b = sub.add_parser("backtest", help="Run a no-lookahead historical backtest")
    b.add_argument("--start", default=None)
    b.add_argument("--end", default=None)
    b.add_argument("--slippage-bps", type=float, default=None)
    b.add_argument("--name", default="latest")
    b.add_argument("--universe", default=None, help=universe_help)
    b.add_argument("--strategy", default=argparse.SUPPRESS, choices=["v1", "v2", "v3", "v4", "v4-vol"])
    b.set_defaults(func=cmd_backtest)

    s = sub.add_parser("stress-test", help="Walk-forward, cost, sensitivity, and Monte Carlo tests")
    s.add_argument("--start", default=None)
    s.add_argument("--end", default=None)
    s.add_argument("--skip-sweep", action="store_true")
    s.add_argument("--universe", default=None, help=universe_help)
    s.add_argument("--report-stem", default="latest_stress_test", help="Report filename stem under reports/")
    s.add_argument("--workers", type=int, default=None, help="Process workers for sweeps (default: all CPUs)")
    s.add_argument("--strategy", default=argparse.SUPPRESS, choices=["v1", "v2", "v3", "v4", "v4-vol"])
    s.set_defaults(func=cmd_stress)

    pr = sub.add_parser("paper-run", help="Run one paper/dry-run rebalance cycle")
    pr.add_argument("--dry-run", action="store_true", help="Force SimulatedBroker even if Alpaca keys exist")
    pr.add_argument("--loop", action="store_true", help="Keep polling (default is a single cycle)")
    pr.add_argument("--universe", default=None, help=universe_help)
    pr.add_argument("--strategy", default=argparse.SUPPRESS, choices=["v1", "v2", "v3", "v4", "v4-vol"])
    pr.set_defaults(func=cmd_paper)

    d = sub.add_parser("dashboard", help="Serve the local results dashboard")
    d.add_argument("--host", default=None)
    d.add_argument("--port", type=int, default=None)
    d.set_defaults(func=cmd_dashboard)
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
