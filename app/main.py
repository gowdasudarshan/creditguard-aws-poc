"""CreditGuard FastAPI application: AWS FinOps & Idle Resource Auditor."""

from __future__ import annotations

import json
import os
import socket
import time
from pathlib import Path
from typing import Any

import redis
from fastapi import FastAPI, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.templating import Jinja2Templates

from aws_scanner import fetch_cost_summary, get_caller_identity, is_demo_mode, scan_idle_resources

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

app = FastAPI(
    title="CreditGuard",
    description="On-demand AWS FinOps & Idle Resource Auditor for Ephemeral EKS",
    version="1.0.0",
)

# Simple in-process counters exposed on /metrics
METRICS: dict[str, int] = {
    "http_requests_total": 0,
    "cache_hits_total": 0,
    "cache_misses_total": 0,
}


def _get_cache_ttl() -> int:
    try:
        return max(10, int(os.getenv("CACHE_TTL_SECONDS", "900")))
    except ValueError:
        return 900


def _get_redis_client() -> redis.Redis | None:
    redis_url = os.getenv("REDIS_URL", "").strip()
    if not redis_url:
        return None
    try:
        client = redis.Redis.from_url(redis_url, decode_responses=True, socket_connect_timeout=1.5)
        client.ping()
        return client
    except redis.RedisError:
        return None


def _cached_fetch(cache_key: str, refresh: bool, fetcher: Any) -> dict[str, Any]:
    """Read-through Redis cache helper to avoid repeated AWS Cost Explorer API fees."""
    client = _get_redis_client()
    if client and not refresh:
        try:
            cached = client.get(cache_key)
            if cached:
                METRICS["cache_hits_total"] += 1
                payload = json.loads(cached)
                payload["cache_status"] = "HIT"
                return payload
        except (redis.RedisError, json.JSONDecodeError):
            pass

    METRICS["cache_misses_total"] += 1
    payload = fetcher()
    payload["cache_status"] = "MISS"
    payload["generated_at"] = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime())

    if client and payload.get("mode") != "error":
        try:
            client.setex(cache_key, _get_cache_ttl(), json.dumps(payload))
        except redis.RedisError:
            pass

    return payload


@app.middleware("http")
async def count_requests(request: Request, call_next: Any) -> Any:
    METRICS["http_requests_total"] += 1
    return await call_next(request)


@app.get("/healthz")
def healthz() -> dict[str, str]:
    """Kubernetes liveness probe."""
    return {"status": "ok"}


@app.get("/readyz")
def readyz() -> JSONResponse:
    """Kubernetes readiness probe (verifies Redis when REDIS_URL is configured)."""
    redis_url = os.getenv("REDIS_URL", "").strip()
    if not redis_url:
        return JSONResponse({"status": "ready", "redis": "disabled"})

    client = _get_redis_client()
    if client is None:
        return JSONResponse({"status": "not_ready", "redis": "unreachable"}, status_code=503)
    return JSONResponse({"status": "ready", "redis": "connected"})


@app.get("/metrics", response_class=PlainTextResponse)
def metrics() -> str:
    """Prometheus-compatible text metrics endpoint."""
    lines = [
        "# HELP creditguard_http_requests_total Total HTTP requests served",
        "# TYPE creditguard_http_requests_total counter",
        f"creditguard_http_requests_total {METRICS['http_requests_total']}",
        "# HELP creditguard_cache_hits_total Redis cache hits",
        "# TYPE creditguard_cache_hits_total counter",
        f"creditguard_cache_hits_total {METRICS['cache_hits_total']}",
        "# HELP creditguard_cache_misses_total Redis cache misses",
        "# TYPE creditguard_cache_misses_total counter",
        f"creditguard_cache_misses_total {METRICS['cache_misses_total']}",
    ]
    return "\n".join(lines) + "\n"


@app.get("/api/identity")
def api_identity() -> dict[str, Any]:
    """Return runtime pod metadata and active AWS IAM identity."""
    return {
        "pod_hostname": socket.gethostname(),
        "demo_mode": is_demo_mode(),
        "redis_connected": _get_redis_client() is not None,
        "aws_identity": get_caller_identity(),
    }


@app.get("/api/summary")
def api_summary(refresh: bool = Query(default=False)) -> dict[str, Any]:
    """Return 30-day AWS cost summary and credit runway (cached in Redis)."""
    return _cached_fetch("creditguard:summary:30d", refresh, fetch_cost_summary)


@app.get("/api/idle")
def api_idle(refresh: bool = Query(default=False)) -> dict[str, Any]:
    """Return multi-region idle AWS resource findings (cached in Redis)."""
    return _cached_fetch("creditguard:idle:scan", refresh, scan_idle_resources)


@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request) -> HTMLResponse:
    """Render the CreditGuard FinOps dashboard."""
    return templates.TemplateResponse(request=request, name="index.html")
