"""Local FastAPI dashboard for backtest and paper-run artifacts."""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from tradecore.artifacts import load_run
from tradecore.config import load_config, resolve_path

STATIC_DIR = Path(__file__).resolve().parent / "static"

app = FastAPI(title="TradeCore Dashboard", docs_url="/api/docs")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


def _runs_dir() -> Path:
    try:
        cfg = load_config(os.getenv("TRADECORE_CONFIG"))
        return resolve_path(cfg.dashboard.runs_dir)
    except Exception:
        return resolve_path(os.getenv("TRADECORE_RUNS_DIR", "runs"))


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "service": "tradecore-dashboard"}


@app.get("/favicon.ico")
def favicon() -> dict:
    return {"ok": True}


@app.get("/api/run")
def api_run(name: str = "latest") -> dict:
    payload = load_run(_runs_dir(), name=name)
    if payload.get("error"):
        raise HTTPException(status_code=404, detail=payload["error"])
    return payload


@app.get("/api/runs")
def api_runs() -> dict:
    root = _runs_dir()
    if not root.exists():
        return {"runs": []}
    names = sorted([p.name for p in root.iterdir() if p.is_dir()])
    return {"runs": names}
