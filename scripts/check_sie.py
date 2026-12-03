"""Verify the optional Superlinked SIE key against the hosted API.

Calls the real endpoints the product can use:
  GET  /v1/models
  POST /v1/encode/{model}          embeddings
  POST /v1/chat/completions        OpenAI-compatible generation (fallback LLM)

Usage:
    .\\.venv\\Scripts\\python.exe scripts\\check_sie.py [--skip-chat]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]


def _dotenv(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def _request(client: httpx.Client, method: str, url: str, **kwargs) -> httpx.Response:
    """Retry the documented cold-start responses with their Retry-After hint."""
    for attempt in range(6):
        response = client.request(method, url, **kwargs)
        if response.status_code not in (429, 503):
            return response
        retry_after = response.headers.get("Retry-After")
        wait = float(retry_after) if retry_after and retry_after.isdigit() else 2.0 * (attempt + 1)
        print(f"  {response.status_code}; retrying in {wait:.0f}s")
        time.sleep(wait)
    return response


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-chat", action="store_true")
    args = parser.parse_args()

    env = _dotenv(ROOT / ".env.local")
    key = os.environ.get("SIE_API_KEY") or env.get("SIE_API_KEY", "")
    base = (os.environ.get("SIE_BASE_URL") or env.get("SIE_BASE_URL", "https://api.superlinked.com")).rstrip("/")
    model = os.environ.get("SIE_ENCODE_MODEL") or env.get("SIE_ENCODE_MODEL", "BAAI/bge-m3")
    chat_model = env.get("LLM_FALLBACK_MODEL", "")
    if not key:
        print("SIE_API_KEY is not set in the environment or .env.local")
        return 2

    headers = {"Authorization": f"Bearer {key}", "Accept": "application/json"}
    failures = 0
    with httpx.Client(base_url=base, headers=headers, timeout=180.0) as client:
        models = _request(client, "GET", "/v1/models")
        if models.status_code != 200:
            print(f"[FAIL] GET /v1/models -> {models.status_code}: {models.text[:300]}")
            return 1
        ids = [row.get("id") for row in models.json().get("data", [])]
        print(f"[PASS] GET /v1/models -> {len(ids)} models")
        print(f"       encode model present: {model in ids}")

        encoded = _request(
            client,
            "POST",
            f"/v1/encode/{model}",
            json={"items": [{"id": "probe", "text": "Apex Components rotor order delayed"}],
                  "params": {"output_types": ["dense"]}},
        )
        if encoded.status_code != 200:
            print(f"[FAIL] POST /v1/encode -> {encoded.status_code}: {encoded.text[:300]}")
            failures += 1
        else:
            dense = encoded.json()["items"][0]["dense"]
            print(f"[PASS] POST /v1/encode/{model} -> {dense['dims']} dimensions")

        if not args.skip_chat and chat_model:
            chat = _request(
                client,
                "POST",
                "/v1/chat/completions",
                json={
                    "model": chat_model,
                    "temperature": 0,
                    "max_tokens": 128,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": "Return only JSON."},
                        {"role": "user", "content": 'Reply with {"ok": true}.'},
                    ],
                },
            )
            if chat.status_code != 200:
                print(f"[FAIL] POST /v1/chat/completions -> {chat.status_code}: {chat.text[:300]}")
                failures += 1
            else:
                payload = chat.json()
                content = (payload.get("choices") or [{}])[0].get("message", {}).get("content", "")
                print(f"[PASS] POST /v1/chat/completions ({chat_model}) -> {content[:120]}")
        elif not args.skip_chat:
            print("[SKIP] chat check: LLM_FALLBACK_MODEL is not set")

        # The product's own semantic intent assist, against the real model.
        os.environ.setdefault("SIE_API_KEY", key)
        os.environ.setdefault("SIE_BASE_URL", base)
        os.environ.setdefault("SIE_ENCODE_MODEL", model)
        os.environ.setdefault("SYNAPSE_CONTROL_DB_PATH", str(ROOT / "data" / "synapse_control.db"))
        from agent_orchestrator.config import SIEConfig
        from agent_orchestrator.intelligence.intent import deterministic_classify
        from agent_orchestrator.intelligence.semantic import SemanticIndex, assist

        index = SemanticIndex(SIEConfig(api_key=key, base_url=base, encode_model=model))
        cases = [
            ("Which products are running short and need replenishing?", "inventory_procurement"),
            ("The Apex consignment is stuck in the warehouse queue.", "fulfilment_investigation"),
            ("Should we raise a case with ops about the open complaint?", "support_escalation"),
        ]
        for query, expected in cases:
            baseline = deterministic_classify(query)
            result = assist(query, baseline.intent, baseline.confidence, index)
            if result is None:
                print(f"[SKIP] assist '{query}' -> baseline {baseline.intent} kept (confident or no match)")
                continue
            ok = result["intent"] == expected
            print(
                f"[{'PASS' if ok else 'FAIL'}] assist '{query}' -> {result['intent']} "
                f"(cosine {result['similarity']}, baseline {baseline.intent})"
            )
            if not ok:
                failures += 1

    print(json.dumps({"base": base, "failures": failures}))
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
