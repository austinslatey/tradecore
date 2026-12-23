"""Persist backtest / paper outputs for the local dashboard."""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import pandas as pd

from tradecore.backtest.engine import BacktestResult
from tradecore.config import resolve_path


def _json_default(obj: Any) -> Any:
    if isinstance(obj, (pd.Timestamp, datetime)):
        return obj.isoformat()
    if hasattr(obj, "item"):
        return obj.item()
    return str(obj)


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, default=_json_default)


def save_backtest_run(
    result: BacktestResult,
    runs_dir: str | Path,
    name: str = "latest",
    extras: Optional[dict[str, Any]] = None,
) -> Path:
    root = resolve_path(runs_dir) / name
    root.mkdir(parents=True, exist_ok=True)
    equity = pd.DataFrame({"equity": result.equity, "benchmark": result.benchmark, "drawdown": result.drawdown})
    equity.to_csv(root / "equity.csv")
    if not result.positions.empty:
        result.positions.to_csv(root / "positions.csv")
    write_json(root / "metrics.json", result.metrics)
    write_json(root / "trades.json", [asdict(t) for t in result.trades])
    write_json(root / "signals.json", result.signals[-500:])
    write_json(root / "regimes.json", result.regimes)
    write_json(root / "telemetry.json", result.telemetry)
    if extras:
        write_json(root / "extras.json", extras)
    write_json(
        root / "manifest.json",
        {
            "name": name,
            "created_at": datetime.utcnow().isoformat(),
            "kind": "backtest",
            "metrics": result.metrics,
        },
    )
    latest = resolve_path(runs_dir) / "latest"
    if latest.resolve() != root.resolve():
        # Copy a pointer file rather than a symlink for portability.
        write_json(resolve_path(runs_dir) / "latest.json", {"path": str(root), "name": name})
    return root


def save_stress_report(payload: dict[str, Any], runs_dir: str | Path, name: str = "stress") -> Path:
    root = resolve_path(runs_dir) / name
    root.mkdir(parents=True, exist_ok=True)
    write_json(root / "stress.json", payload)
    write_json(
        root / "manifest.json",
        {"name": name, "created_at": datetime.utcnow().isoformat(), "kind": "stress"},
    )
    return root


def load_run(runs_dir: str | Path, name: str = "latest") -> dict[str, Any]:
    base = resolve_path(runs_dir)
    pointer = base / "latest.json"
    if name == "latest" and pointer.exists():
        meta = json.loads(pointer.read_text(encoding="utf-8"))
        root = Path(meta["path"])
    else:
        root = base / name
    if not root.exists():
        return {"error": f"run not found: {root}"}

    def _read_json(fname: str, default: Any) -> Any:
        path = root / fname
        if not path.exists():
            return default
        return json.loads(path.read_text(encoding="utf-8"))

    equity = []
    eq_path = root / "equity.csv"
    if eq_path.exists():
        df = pd.read_csv(eq_path, index_col=0, parse_dates=True)
        equity = [
            {
                "timestamp": idx.isoformat(),
                "equity": float(row["equity"]),
                "benchmark": float(row["benchmark"]) if "benchmark" in row and pd.notna(row["benchmark"]) else None,
                "drawdown": float(row["drawdown"]) if "drawdown" in row and pd.notna(row["drawdown"]) else None,
            }
            for idx, row in df.iterrows()
        ]

    positions = []
    pos_path = root / "positions.csv"
    if pos_path.exists():
        pdf = pd.read_csv(pos_path, index_col=0, parse_dates=True)
        if not pdf.empty:
            last = pdf.iloc[-1].to_dict()
            positions = [{"symbol": k, "qty": float(v)} for k, v in last.items() if k not in {"equity", "cash"} and abs(float(v)) > 1e-8]

    metrics = _read_json("metrics.json", {})
    stress = _read_json("stress.json", {})
    if (not metrics or metrics.get("cagr") is None) and isinstance(stress, dict) and stress.get("baseline"):
        metrics = stress["baseline"]

    extras = _read_json("extras.json", {})
    positions_out = positions
    if not positions_out and isinstance(extras, dict) and extras.get("positions"):
        positions_out = [
            {"symbol": p.get("symbol"), "qty": float(p.get("qty", 0.0))}
            for p in extras["positions"]
            if abs(float(p.get("qty", 0.0))) > 1e-8
        ]

    return {
        "manifest": _read_json("manifest.json", {}),
        "metrics": metrics,
        "trades": _read_json("trades.json", []),
        "signals": _read_json("signals.json", []),
        "regimes": _read_json("regimes.json", []),
        "telemetry": _read_json("telemetry.json", {}),
        "extras": extras,
        "stress": stress,
        "equity": equity,
        "positions": positions_out,
        "path": str(root),
    }
