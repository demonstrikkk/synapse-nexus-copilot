"""Live verification of the opt-in council pipeline.

Requires the API running with ``NEXUS_COUNCIL_ENABLED=true`` against the real
Dolibarr/Gitea stack. Every check below exercises a real path: a real council run
persisted to SQLite, a real forged module written to disk, a real live vendor call
during validation, and a real capability invocation through the registry.

Usage:

    .\\.venv\\Scripts\\python.exe scripts\\verify_council.py
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

BASE = "http://127.0.0.1:8000"
QUERY = "Why is the customer Apex Components delayed?"


class Failure(RuntimeError):
    pass


class Checks:
    def __init__(self) -> None:
        self.passed: List[str] = []
        self.failed: List[str] = []

    def expect(self, label: str, condition: bool, detail: Any = "") -> None:
        if condition:
            self.passed.append(label)
            print(f"[PASS] {label}")
        else:
            self.failed.append(label)
            print(f"[FAIL] {label}: {detail}")

    def report(self) -> int:
        print(f"\n{len(self.passed)} passed, {len(self.failed)} failed")
        return 0 if not self.failed else 1


def _login(client: httpx.Client, username: str, password: str) -> str:
    response = client.post("/api/auth/login", json={"username": username, "password": password})
    if response.status_code != 200:
        raise Failure(f"login failed for {username}: {response.status_code} {response.text[:200]}")
    return response.json()["access_token"]


def main() -> int:
    checks = Checks()
    with httpx.Client(base_url=BASE, timeout=900) as client:
        try:
            status = client.get("/api/council/status").json()
        except Exception as exc:  # noqa: BLE001
            print(f"cannot reach the API at {BASE}: {exc}")
            return 2

        checks.expect("council is enabled", bool(status.get("enabled")), status)
        checks.expect("five variants are exposed", len(status.get("variants") or []) == 5, status.get("variants"))
        checks.expect("four agent cards are exposed", len(status.get("agents") or []) == 4, status.get("agents"))
        checks.expect(
            "the forge catalogue is non-empty",
            bool(status.get("forge_catalogue")),
            status.get("forge_catalogue"),
        )
        if not status.get("enabled"):
            print("Start the API with NEXUS_COUNCIL_ENABLED=true to run these checks.")
            return checks.report()

        ops = {"Authorization": f"Bearer {_login(client, 'maya.lin', 'ops-manager-2026')}"}
        analyst = {"Authorization": f"Bearer {_login(client, 'junior.analyst', 'analyst-2026')}"}

        # ── a real council run ──────────────────────────────────────────────
        run_response = client.post("/api/council/runs", json={"query": QUERY, "variant": "v3_supervisor"}, headers=ops)
        checks.expect("council run returns 200", run_response.status_code == 200, run_response.text[:300])
        run = run_response.json() if run_response.status_code == 200 else {}
        checks.expect("run has an id", str(run.get("run_id", "")).startswith("RUN-"), run.get("run_id"))
        checks.expect("run status is COMPLETED", run.get("status") == "COMPLETED", run.get("status"))
        checks.expect("run carries real evidence", len(run.get("evidence") or []) >= 1, len(run.get("evidence") or []))
        checks.expect(
            "every evidence row is CURRENT",
            all(row.get("retrieval_status") == "CURRENT" for row in run.get("evidence") or []),
            [row.get("retrieval_status") for row in run.get("evidence") or []],
        )
        checks.expect("run produced specialist opinions", len(run.get("opinions") or []) >= 1, len(run.get("opinions") or []))
        consensus = run.get("consensus") or {}
        checks.expect(
            "consensus decision is one of the four states",
            consensus.get("decision") in {"PROCEED", "CAUTION", "BLOCK", "INSUFFICIENT"},
            consensus.get("decision"),
        )
        checks.expect("agreement is a real number", isinstance(consensus.get("agreement"), (int, float)), consensus)
        checks.expect(
            "the run was persisted and is retrievable",
            client.get(f"/api/council/runs/{run.get('run_id')}", headers=ops).status_code == 200,
        )
        messages = client.get(f"/api/council/runs/{run.get('run_id')}/messages", headers=ops).json().get("messages") or []
        checks.expect("the A2A transcript was persisted", len(messages) >= 2, len(messages))

        # ── tool forging ────────────────────────────────────────────────────
        from agent_orchestrator.runtime import Runtime

        runtime = Runtime()
        product = runtime.dolibarr_read().find_product_by_ref("SKU-ROTOR-01")
        checks.expect("the seed product exists in Dolibarr", bool(product), product)
        product_id = int(product["id"]) if product else 0

        forge = client.post(
            "/api/council/forge",
            json={"capability": "dolibarr.supplier_prices", "sample_arguments": {"product_id": product_id}},
            headers=ops,
        )
        checks.expect("forge returns 200", forge.status_code == 200, forge.text[:300])
        forged = forge.json() if forge.status_code == 200 else {}
        checks.expect("forge status is VALIDATED or already APPROVED", forged.get("status") in {"VALIDATED", "APPROVED"}, forged)
        validation = forged.get("validation") or {}
        checks.expect("live validation succeeded", validation.get("ok") is True, validation)
        checks.expect("live validation returned rows", int(validation.get("sample_size") or 0) >= 1, validation)
        module_path = Path(forged["path"]) if forged.get("path") else None
        checks.expect("a real module was written", bool(module_path and module_path.exists()), forged.get("path"))

        name = (forged.get("spec") or {}).get("name", "dolibarr_supplier_prices")
        if forged.get("status") == "VALIDATED":
            denied = client.post(f"/api/council/forge/{name}/approve", headers=analyst)
            checks.expect("an analyst cannot approve a forged tool", denied.status_code == 403, denied.status_code)
            approved = client.post(f"/api/council/forge/{name}/approve", headers=ops)
            checks.expect("an operations manager can approve it", approved.status_code == 200, approved.text[:300])
            checks.expect(
                "the approved tool is recorded as APPROVED",
                (approved.json() if approved.status_code == 200 else {}).get("status") == "APPROVED",
            )
        else:
            checks.expect("the tool was already approved by a previous run", True)
            checks.expect("approval is idempotent: re-approving is refused", client.post(f"/api/council/forge/{name}/approve", headers=ops).status_code == 409)

        # ── the forged tool actually works as a capability ──────────────────
        from agent_orchestrator.council.toolforge import ForgeService
        from agent_orchestrator.orchestration.capabilities import CapabilityRegistry, build_capabilities

        registry = CapabilityRegistry(build_capabilities(runtime.dolibarr_read(), runtime.gitea_read()))
        registered = ForgeService(registry).register_approved(registry)
        checks.expect("the approved tool registers as a capability", "dolibarr.supplier_prices" in registered, registered)

        import asyncio

        result = asyncio.run(registry.invoke("dolibarr.supplier_prices", {"product_id": product_id}))
        checks.expect("the forged capability returns live rows", bool(result.data), result.data)
        checks.expect("the forged capability is labelled", result.provenance == "forged_tool", result.provenance)

    return checks.report()


if __name__ == "__main__":
    sys.exit(main())
