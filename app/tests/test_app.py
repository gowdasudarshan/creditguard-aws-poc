"""Unit tests for CreditGuard FastAPI app and scanner."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from fastapi.testclient import TestClient

# Ensure app/ is importable when pytest runs from repo root or app/
APP_DIR = Path(__file__).resolve().parents[1]
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

os.environ["DEMO_MODE"] = "true"
os.environ["REDIS_URL"] = ""
os.environ["CREDIT_BALANCE_USD"] = "77.21"

from main import app  # noqa: E402

client = TestClient(app)


def test_healthz() -> None:
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_readyz_without_redis() -> None:
    resp = client.get("/readyz")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ready"


def test_dashboard_renders() -> None:
    resp = client.get("/")
    assert resp.status_code == 200
    assert "CreditGuard" in resp.text


def test_api_identity_demo() -> None:
    resp = client.get("/api/identity")
    assert resp.status_code == 200
    data = resp.json()
    assert data["demo_mode"] is True
    assert data["aws_identity"]["mode"] == "demo"


def test_api_summary_demo() -> None:
    resp = client.get("/api/summary")
    assert resp.status_code == 200
    data = resp.json()
    assert data["mode"] == "demo"
    assert data["credit_balance_usd"] == 77.21
    assert data["total_cost_usd"] > 0
    assert len(data["services"]) >= 1


def test_api_idle_demo() -> None:
    resp = client.get("/api/idle")
    assert resp.status_code == 200
    data = resp.json()
    assert data["mode"] == "demo"
    assert data["count"] >= 1
    assert data["estimated_monthly_waste_usd"] > 0


def test_metrics_endpoint() -> None:
    resp = client.get("/metrics")
    assert resp.status_code == 200
    assert "creditguard_http_requests_total" in resp.text
