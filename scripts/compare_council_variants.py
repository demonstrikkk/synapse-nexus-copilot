"""Live comparison: baseline investigation vs. the council variants.

Runs the same question through the verified single-engine path and through the
opt-in council variants, then prints one honest table: latency, model calls,
tokens, evidence count, decision, agreement, confidence.

Usage (API must be running with NEXUS_COUNCIL_ENABLED=true):

    .\\.venv\\Scripts\\python.exe scripts\\compare_council_variants.py
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

ROOT = Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:8000"
QUERY = "Why is the customer Apex Components delayed?"
VARIANTS = ["v1_direct", "v3_supervisor", "v5_council"]


def _dotenv(path: Path) -> Dict[str, str]:
    values: Dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def _login(client: httpx.Client, dotenv: Dict[str, str]) -> str:
    response = client.post(
        "/api/auth/login",
        json={
            "username": dotenv.get("NEXUS_DEMO_USER", "maya.lin"),
            "password": dotenv.get("NEXUS_DEMO_PASSWORD", "ops-manager-2026"),
        },
    )
    response.raise_for_status()
    return response.json()["access_token"]


def _baseline(client: httpx.Client, headers: Dict[str, str]) -> Dict[str, Any]:
    started = time.perf_counter()
    response = client.post("/api/nexus/investigations", json={"query": QUERY}, headers=headers, timeout=300)
    elapsed = round((time.perf_counter() - started) * 1000, 1)
    response.raise_for_status()
    body = response.json()
    return {
        "pipeline": "baseline",
        "status": body.get("status"),
        "decision": "-",
        "agreement": None,
        "confidence": body.get("confidence"),
        "evidence": len(body.get("evidence") or []),
        "tool_calls": body.get("tool_calls"),
        "llm_calls": None,
        "tokens": None,
        "elapsed_ms": elapsed,
    }


def _council(client: httpx.Client, headers: Dict[str, str], variant: str) -> Dict[str, Any]:
    response = client.post(
        "/api/council/runs",
        json={"query": QUERY, "variant": variant},
        headers=headers,
        timeout=900,
    )
    response.raise_for_status()
    body = response.json()
    usage = body.get("usage") or {}
    consensus = body.get("consensus") or {}
    return {
        "pipeline": variant,
        "status": body.get("status"),
        "decision": consensus.get("decision"),
        "agreement": consensus.get("agreement"),
        "confidence": consensus.get("confidence"),
        "evidence": len(body.get("evidence") or []),
        "tool_calls": body.get("tool_calls"),
        "llm_calls": usage.get("calls"),
        "tokens": usage.get("total_tokens"),
        "elapsed_ms": body.get("elapsed_ms"),
    }


def _print(rows: List[Dict[str, Any]]) -> None:
    headers = ["pipeline", "status", "decision", "agreement", "confidence", "evidence", "tool_calls", "llm_calls", "tokens", "elapsed_ms"]
    widths = {h: max(len(h), *(len(str(row.get(h))) for row in rows)) for h in headers}
    print(" | ".join(h.ljust(widths[h]) for h in headers))
    print("-+-".join("-" * widths[h] for h in headers))
    for row in rows:
        print(" | ".join(str(row.get(h)).ljust(widths[h]) for h in headers))


def main() -> int:
    dotenv = _dotenv(ROOT / ".env.local")
    rows: List[Dict[str, Any]] = []
    with httpx.Client(base_url=BASE, timeout=300) as client:
        status = client.get("/api/council/status")
        status.raise_for_status()
        if not status.json().get("enabled"):
            print("Council is disabled. Start the API with NEXUS_COUNCIL_ENABLED=true.")
            return 2
        headers = {"Authorization": f"Bearer {_login(client, dotenv)}"}
        print(f"query: {QUERY}\n")

        rows.append(_baseline(client, headers))
        for variant in VARIANTS:
            try:
                rows.append(_council(client, headers, variant))
            except httpx.HTTPStatusError as exc:
                rows.append({"pipeline": variant, "status": f"HTTP {exc.response.status_code}"})
            _print(rows)

        print()
        _print(rows)
    return 0


if __name__ == "__main__":
    sys.exit(main())
