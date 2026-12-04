"""Verify the full Nexus path against live Dolibarr and Gitea.

What this proves (or disproves) end to end:

1. Nexus -> read-only adapters -> Synapse-hosted MCP servers -> investigation
   evidence, with the transport and provenance recorded on every record.
2. Approval lifecycle: propose -> sign -> RBAC -> decide -> execute -> re-fetch
   the external record -> postcondition checks -> receipt.
3. Mutations land in the external systems, not in SQLite.
4. Read credentials cannot write; the governed path uses the dedicated write
   credential.
5. Idempotent re-approval does not repeat the mutation.

The vendors must already be running (Dolibarr on :8081, Gitea on :3000) and
seeded with ``scripts/seed_vendors.py``. The script copies the control database
to a temp file so verification runs never pollute the demo state, then starts
its own API on :8010.

Usage:

    .\\.venv\\Scripts\\python.exe scripts\\verify_end_to_end.py [--keep]

Exit code 0 means every check passed. Logs are written to a temp directory and
printed on failure.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

ROOT = Path(__file__).resolve().parents[1]
PYTHON = sys.executable
NEXUS_PORT = 8010
ADAPTER_PORTS = {"dolibarr": 8121, "gitea": 8122}


class VerificationFailure(AssertionError):
    pass


class Checks:
    def __init__(self) -> None:
        self.results: List[Dict[str, Any]] = []

    def expect(self, name: str, condition: bool, detail: Any = "") -> None:
        status = "PASS" if condition else "FAIL"
        self.results.append({"check": name, "status": status, "detail": detail})
        print(f"[{status}] {name}" + (f"  ({detail})" if detail and status == "FAIL" else ""))
        if not condition:
            raise VerificationFailure(f"{name}: {detail}")

    def skip(self, name: str, detail: str = "") -> None:
        self.results.append({"check": name, "status": "SKIPPED", "detail": detail})
        print(f"[SKIP] {name}" + (f"  ({detail})" if detail else ""))

    def summary(self) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        for row in self.results:
            counts[row["status"]] = counts.get(row["status"], 0) + 1
        return counts


def _load_dotenv(path: Path) -> Dict[str, str]:
    values: Dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def _port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.4)
        return sock.connect_ex(("127.0.0.1", port)) != 0


def _wait(url: str, timeout: float = 60.0, label: str = "") -> None:
    deadline = time.time() + timeout
    last = ""
    while time.time() < deadline:
        try:
            response = httpx.get(url, timeout=3.0)
            if response.status_code < 500:
                return
            last = f"{response.status_code}"
        except Exception as exc:  # noqa: BLE001 - readiness probe
            last = str(exc)
        time.sleep(0.4)
    raise VerificationFailure(f"{label or url} did not become ready: {last}")


def _env(dotenv: Dict[str, str], control_db: Path) -> Dict[str, str]:
    env = os.environ.copy()
    # The API loads .env.local itself; these explicit values win and keep the
    # verification isolated from whatever is currently running on :8000.
    for key, value in dotenv.items():
        env.setdefault(key, value)
    env.update(
        {
            "NEXUS_MODE": "live",
            "PYTHONUNBUFFERED": "1",
            "SYNAPSE_CONTROL_DB_PATH": str(control_db),
            "SYNAPSE_APPROVAL_SECRET": dotenv.get(
                "SYNAPSE_APPROVAL_SECRET", "verify-approval-secret"
            ),
            "NEXUS_DOLIBARR_ADAPTER_URL": f"http://127.0.0.1:{ADAPTER_PORTS['dolibarr']}",
            "NEXUS_GITEA_ADAPTER_URL": f"http://127.0.0.1:{ADAPTER_PORTS['gitea']}",
        }
    )
    return env


def _launch(name: str, target: str, port: int, env: Dict[str, str], logdir: Path) -> subprocess.Popen:
    log_path = logdir / f"{name}.log"
    log = open(log_path, "w", encoding="utf-8")  # noqa: SIM115 - lifetime tied to process
    creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    return subprocess.Popen(
        [PYTHON, "-m", "uvicorn", target, "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
        cwd=ROOT,
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
        creationflags=creationflags,
    )


def _stop(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        else:
            proc.terminate()
    except Exception:  # noqa: BLE001 - best effort
        pass
    try:
        proc.wait(timeout=10)
    except Exception:  # noqa: BLE001
        pass


def _login(client: httpx.Client, username: str, password: str) -> str:
    response = client.post("/api/auth/login", json={"username": username, "password": password})
    if response.status_code != 200:
        raise VerificationFailure(f"login failed for {username}: {response.status_code} {response.text[:200]}")
    return response.json()["access_token"]


def _authorized(token: str) -> httpx.Client:
    return httpx.Client(
        base_url=f"http://127.0.0.1:{NEXUS_PORT}",
        timeout=600.0,
        headers={"Authorization": f"Bearer {token}"},
    )


def _investigate(client: httpx.Client, query: str) -> Dict[str, Any]:
    response = client.post("/api/nexus/investigations", json={"query": query})
    if response.status_code != 200:
        raise VerificationFailure(f"investigation failed ({response.status_code}): {response.text[:500]}")
    return response.json()


def _propose(client: httpx.Client, investigation_id: str, action_id: str) -> Dict[str, Any]:
    response = client.post(
        "/api/nexus/approvals",
        json={"investigation_id": investigation_id, "action_id": action_id},
    )
    if response.status_code != 200:
        raise VerificationFailure(f"proposal failed ({response.status_code}): {response.text[:500]}")
    return response.json()


def _decide(client: httpx.Client, approval_id: str, approve: bool = True) -> httpx.Response:
    return client.post(f"/api/nexus/approvals/{approval_id}/decide", json={"approve": approve})


def _mutation_result(execution: Dict[str, Any]) -> Dict[str, Any]:
    for step in execution.get("steps") or []:
        if step.get("step") == "mutation" and isinstance(step.get("detail"), dict):
            return step["detail"]
    return {}


def _browser_dom(url: str) -> Optional[str]:
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    executable = next((path for path in candidates if Path(path).exists()), None)
    if not executable:
        return None
    profile = tempfile.mkdtemp(prefix="nexus-headless-")
    try:
        result = subprocess.run(
            [
                executable,
                "--headless=new",
                "--disable-gpu",
                "--no-first-run",
                "--no-default-browser-check",
                f"--user-data-dir={profile}",
                "--virtual-time-budget=8000",
                "--dump-dom",
                url,
            ],
            capture_output=True,
            text=True,
            timeout=90,
            check=False,
        )
        return result.stdout or ""
    finally:
        shutil.rmtree(profile, ignore_errors=True)


class Vendor:
    def __init__(self, env: Dict[str, str]) -> None:
        self.dolibarr_url = env.get("DOLIBARR_BASE_URL", "http://127.0.0.1:8081").rstrip("/")
        self.dolibarr_read = env.get("DOLIBARR_API_KEY", "")
        self.dolibarr_write = env.get("DOLIBARR_WRITE_API_KEY", "")
        self.gitea_url = env.get("GITEA_BASE_URL", "http://127.0.0.1:3000").rstrip("/")
        self.gitea_read = env.get("GITEA_TOKEN", "")
        self.gitea_write = env.get("GITEA_WRITE_TOKEN", "")
        self.gitea_repo = env.get("GITEA_REPO", "support")
        self.gitea_owner = env.get("GITEA_OWNER", "nexus-admin")

    def _dolibarr(self, path: str, key: str, **kwargs: Any) -> httpx.Response:
        return httpx.request(
            kwargs.pop("method", "GET"),
            f"{self.dolibarr_url}/api/index.php{path}",
            headers={"DOLAPIKEY": key},
            timeout=30.0,
            **kwargs,
        )

    def supplier_orders(self) -> List[Dict[str, Any]]:
        response = self._dolibarr("/supplierorders", self.dolibarr_read, params={"limit": 100})
        response.raise_for_status()
        return response.json() or []

    def supplier_order(self, order_id: int) -> Dict[str, Any]:
        response = self._dolibarr(f"/supplierorders/{order_id}", self.dolibarr_read)
        response.raise_for_status()
        return response.json()

    def delete_supplier_order(self, order_id: int) -> int:
        response = self._dolibarr(f"/supplierorders/{order_id}", self.dolibarr_write, method="DELETE")
        return response.status_code

    def issue(self, number: int) -> Dict[str, Any]:
        response = httpx.get(
            f"{self.gitea_url}/api/v1/repos/{self.gitea_owner}/{self.gitea_repo}/issues/{number}",
            headers={"Authorization": f"token {self.gitea_read}"},
            timeout=20.0,
        )
        response.raise_for_status()
        return response.json()

    def comments(self, number: int) -> List[Dict[str, Any]]:
        response = httpx.get(
            f"{self.gitea_url}/api/v1/repos/{self.gitea_owner}/{self.gitea_repo}/issues/{number}/comments",
            headers={"Authorization": f"token {self.gitea_read}"},
            timeout=20.0,
        )
        response.raise_for_status()
        return response.json() or []

    def delete_comment(self, comment_id: int) -> int:
        response = httpx.delete(
            f"{self.gitea_url}/api/v1/repos/{self.gitea_owner}/{self.gitea_repo}/issues/comments/{comment_id}",
            headers={"Authorization": f"token {self.gitea_write}"},
            timeout=20.0,
        )
        return response.status_code

    def read_credential_write_attempt(self) -> int:
        response = self._dolibarr(
            "/supplierorders",
            self.dolibarr_read,
            method="POST",
            json={"socid": 4, "ref": "auto"},
        )
        return response.status_code


def _provenance_expectation(status: Dict[str, Any]) -> str:
    mcp = status.get("synapse", {}).get("mcp") or {}
    if mcp.get("hosted_ready") and mcp.get("transport_mode") != "local":
        return "synapse_hosted_mcp"
    return "mcp_stdio_tool"


def run(keep: bool = False) -> int:
    checks = Checks()
    dotenv = _load_dotenv(ROOT / ".env.local")
    control_source = ROOT / "data" / "synapse_control.db"
    if not control_source.exists():
        print(f"Control database not found: {control_source}. Start the API once first.")
        return 2
    for key in ("DOLIBARR_API_KEY", "DOLIBARR_WRITE_API_KEY", "GITEA_TOKEN", "GITEA_WRITE_TOKEN"):
        if not dotenv.get(key):
            print(f"Missing {key} in .env.local")
            return 2

    workdir = Path(tempfile.mkdtemp(prefix="nexus-e2e-"))
    control_db = workdir / "control.db"
    # Use SQLite's backup API so a WAL-mode control DB is copied consistently
    # (a plain file copy can miss the newest builds).
    import sqlite3

    with sqlite3.connect(control_source) as src, sqlite3.connect(control_db) as dst:
        src.backup(dst)
    env = _env(dotenv, control_db)
    vendor = Vendor(env)

    if not _port_free(NEXUS_PORT):
        raise VerificationFailure(f"port {NEXUS_PORT} is already in use; stop it before verifying")

    # The vendors are real services that must already be running.
    try:
        vendor.supplier_orders()
        vendor.issue(1)
    except Exception as exc:  # noqa: BLE001
        print(f"Vendor stack is not reachable: {exc}")
        print("Start Dolibarr (:8081), Gitea (:3000) and run scripts/seed_vendors.py first.")
        return 2

    procs: Dict[str, subprocess.Popen] = {}
    created_order: Optional[int] = None
    created_comment: Optional[int] = None
    try:
        for integration_id, port in ADAPTER_PORTS.items():
            if _port_free(port):
                procs[integration_id] = _launch(
                    f"{integration_id}_adapter",
                    f"integrations.{integration_id}.main:app",
                    port,
                    env,
                    workdir,
                )
        _wait(f"http://127.0.0.1:{ADAPTER_PORTS['dolibarr']}/openapi.json", label="dolibarr adapter")
        _wait(f"http://127.0.0.1:{ADAPTER_PORTS['gitea']}/openapi.json", label="gitea adapter")
        checks.expect("read-only adapters are reachable", True)

        procs["nexus"] = _launch("nexus", "agent_orchestrator.main:app", NEXUS_PORT, env, workdir)
        _wait(f"http://127.0.0.1:{NEXUS_PORT}/api/nexus/status", timeout=120, label="nexus api")

        with httpx.Client(base_url=f"http://127.0.0.1:{NEXUS_PORT}", timeout=600.0) as anon:
            analyst_token = _login(anon, "junior.analyst", "analyst-2026")
            ops_token = _login(anon, "maya.lin", "ops-manager-2026")
            finance_token = _login(anon, "arjun.mehta", "finance-2026")

        with _authorized(ops_token) as ops:
            # The detailed status (config snapshot, counts, builds) is operator
            # data, so it is fetched with the operator token rather than
            # anonymously. The public /api/nexus/health summary is what the
            # sign-in screen uses.
            status = ops.get("/api/nexus/status").json()
            checks.expect("Dolibarr reports CONNECTED", status["dolibarr"]["status"] == "CONNECTED", status["dolibarr"].get("detail"))
            checks.expect("Gitea reports CONNECTED", status["gitea"]["status"] == "CONNECTED", status["gitea"].get("detail"))
            checks.expect("Synapse CLI reports AVAILABLE", status["synapse"]["status"] == "AVAILABLE", status["synapse"].get("status"))

            expected_provenance = _provenance_expectation(status)

            integrations = ops.get("/api/nexus/integrations").json()
            for integration in integrations["integrations"]:
                build = integration["latest_build"]
                checks.expect(
                    f"{integration['integration_id']} has a SUCCEEDED Synapse build",
                    bool(build) and build["status"] == "SUCCEEDED",
                    build,
                )
                checks.expect(
                    f"{integration['integration_id']} build is hosted by Synapse",
                    bool(build) and build.get("transport") == "hosted" and bool(build.get("server_id")),
                    {"transport": build.get("transport"), "server_id": build.get("server_id")},
                )
                checks.expect(
                    f"{integration['integration_id']} generated tools are recorded",
                    len(integration["tools"]) > 0,
                    len(integration["tools"]),
                )
                checks.expect(
                    f"{integration['integration_id']} serves tools from the recorded MCP server",
                    bool(integration.get("mcp", {}).get("available")),
                    integration.get("mcp"),
                )

            # ---------------------------------------------------------- fulfilment
            fulfilment = _investigate(
                ops,
                "Why is the delivery for SO2612-0001 delayed, and is there an open support issue?",
            )
            provenance = {row["provenance"] for row in fulfilment["evidence"]}
            checks.expect(
                f"fulfilment evidence came through {expected_provenance}",
                expected_provenance in provenance,
                sorted(provenance),
            )
            checks.expect(
                "fulfilment recorded Dolibarr and Gitea evidence",
                {"dolibarr", "gitea"}.issubset({row["source_system"] for row in fulfilment["evidence"]}),
                sorted({row["source_system"] for row in fulfilment["evidence"]}),
            )
            checks.expect(
                "every evidence record is CURRENT and retrieved",
                all(row["retrieval_status"] == "CURRENT" for row in fulfilment["evidence"]),
                sorted({row["retrieval_status"] for row in fulfilment["evidence"]}),
            )
            checks.expect("fulfilment produced findings", len(fulfilment["findings"]) > 0)
            events = ops.get(
                f"/api/nexus/investigations/{fulfilment['investigation_id']}/events",
                params={"after": 0},
            ).json()["events"]
            sequences = [row["sequence"] for row in events]
            checks.expect(
                "durable events replay with monotonic sequence numbers",
                sequences == sorted(set(sequences)) and len(sequences) > 3,
                sequences[:10],
            )

            # ------------------------------------------------------------- support
            issue = vendor.issue(1)
            before_comments = vendor.comments(1)
            support = _investigate(ops, "Escalate issue 1, the rotor order is still unresolved.")
            comment_action = next(
                (a for a in support["proposed_actions"] if a["action_type"] == "gitea.comment_issue"),
                None,
            )
            checks.expect("support investigation proposed a Gitea comment", comment_action is not None, support["proposed_actions"])
            checks.expect(
                "proposed comment cites evidence",
                bool(
                    comment_action
                    and "Evidence:" in str(comment_action["parameters"].get("body", ""))
                ),
                comment_action,
            )
            # Separation of duties: the requester must not be the approver. The
            # analyst requests the comment and the operations manager approves
            # it, which also exercises the denied path below.
            with _authorized(analyst_token) as analyst:
                approval = _propose(analyst, support["investigation_id"], comment_action["action_id"])
            checks.expect(
                "approval is signed and pending",
                approval["status"] == "PENDING_APPROVAL" and len(approval["approval_signature"]) == 64,
            )
            checks.expect(
                "approval captured pre-state from the live issue",
                approval["pre_state"].get("number") == 1
                and approval["pre_state"].get("comments") == len(before_comments),
                approval["pre_state"],
            )

            with _authorized(analyst_token) as analyst:
                forbidden = _decide(analyst, approval["approval_id"])
            checks.expect("analyst cannot approve a mutation", forbidden.status_code == 403, forbidden.text[:200])

            decision = _decide(ops, approval["approval_id"])
            checks.expect("approver executed the issue mutation", decision.status_code == 200, decision.text[:300])
            body = decision.json()
            execution = body["execution"]
            checks.expect("issue execution status is SUCCEEDED", execution["status"] == "SUCCEEDED", execution)
            checks.expect("issue postconditions verified", execution["verification"].get("verified") is True, execution["verification"])
            checks.expect(
                "every issue verification check passed",
                all(row["passed"] for row in execution["verification"].get("checks", [])),
                execution["verification"].get("checks"),
            )

            after_comments = vendor.comments(1)
            checks.expect(
                "external issue gained exactly one comment",
                len(after_comments) == len(before_comments) + 1,
                len(after_comments) - len(before_comments),
            )
            created_comment = _mutation_result(execution).get("comment_id")
            checks.expect("comment id was returned for audit", bool(created_comment), created_comment)

            repeated = _decide(ops, approval["approval_id"]).json()
            checks.expect("re-approval is idempotent", repeated.get("duplicate") is True, repeated.get("duplicate"))
            checks.expect(
                "idempotent replay did not write a second comment",
                len(vendor.comments(1)) == len(after_comments),
            )

            # ----------------------------------------------------------- inventory
            inventory = _investigate(ops, "Which products are at risk of a stock shortage?")
            purchase = next(
                (a for a in inventory["proposed_actions"] if a["action_type"] == "dolibarr.create_supplier_order"),
                None,
            )
            checks.expect("inventory investigation proposed a supplier order", purchase is not None, inventory["proposed_actions"])
            checks.expect(
                "supplier order uses the product's verified supplier",
                bool(purchase and purchase["parameters"].get("supplier_id")),
                purchase["parameters"] if purchase else None,
            )
            orders_before = vendor.supplier_orders()
            approval = _propose(ops, inventory["investigation_id"], purchase["action_id"])
            checks.expect("supplier-order approval is pending", approval["status"] == "PENDING_APPROVAL")

            with _authorized(finance_token) as finance:
                decision = _decide(finance, approval["approval_id"])
            checks.expect("finance approver executed the supplier order", decision.status_code == 200, decision.text[:300])
            execution = decision.json()["execution"]
            checks.expect("supplier-order execution is SUCCEEDED", execution["status"] == "SUCCEEDED", execution)
            checks.expect(
                "supplier-order postconditions verified",
                execution["verification"].get("verified") is True,
                execution["verification"],
            )
            checks.expect(
                "every supplier-order verification check passed",
                all(row["passed"] for row in execution["verification"].get("checks", [])),
                execution["verification"].get("checks"),
            )

            orders_after = vendor.supplier_orders()
            checks.expect(
                "Dolibarr now contains one more supplier order",
                len(orders_after) == len(orders_before) + 1,
                len(orders_after),
            )
            created_order = _mutation_result(execution).get("id") or execution["verification"]["post_state"].get("id")
            fresh = vendor.supplier_order(int(created_order))
            checks.expect("created supplier order is a draft", int(fresh.get("statut", -1)) == 0, fresh.get("statut"))
            checks.expect(
                "created supplier order carries the approved supplier",
                int(fresh.get("socid", -1)) == int(purchase["parameters"]["supplier_id"]),
                fresh.get("socid"),
            )
            lines = fresh.get("lines") or []
            checks.expect(
                "created supplier order carries the approved line",
                len(lines) == len(purchase["parameters"]["lines"])
                and int(lines[0].get("fk_product")) == int(purchase["parameters"]["lines"][0]["product_id"]),
                lines,
            )

            read_write_status = vendor.read_credential_write_attempt()
            checks.expect("read credential is rejected for writes", read_write_status in (401, 403), read_write_status)

            executions = ops.get("/api/nexus/executions").json()
            receipts = [row for row in executions["receipts"] if row.get("execution_id") == execution["execution_id"]]
            checks.expect("a receipt was written for the verified execution", len(receipts) == 1, len(receipts))

            status = ops.get("/api/nexus/status").json()
            checks.expect(
                "control plane counts verified executions",
                status["counts"]["verified_executions"] >= 2,
                status["counts"],
            )

        dom = _browser_dom(f"http://127.0.0.1:{NEXUS_PORT}/")
        if dom is None:
            checks.skip("frontend renders in a headless browser", "no Edge/Chrome executable found")
        else:
            checks.expect(
                "landing page renders at /",
                "Synapse Nexus" in dom and "Open the console" in dom,
                dom[:300],
            )
            console_dom = _browser_dom(f"http://127.0.0.1:{NEXUS_PORT}/console")
            checks.expect(
                "console route serves the sign-in surface",
                console_dom is not None and "Synapse Nexus" in console_dom and ("Sign in" in console_dom or "Operator" in console_dom),
                (console_dom or "")[:300],
            )

        counts = checks.summary()
        print("\n" + json.dumps({"workdir": str(workdir), "checks": counts}, indent=2))
        return 0
    except VerificationFailure as exc:
        print(f"\nVERIFICATION FAILED: {exc}")
        for name, proc in procs.items():
            log_path = workdir / f"{name}.log"
            if log_path.exists():
                tail = log_path.read_text(encoding="utf-8", errors="replace").strip().splitlines()[-25:]
                if tail:
                    print(f"\n--- {name}.log (tail) ---")
                    print("\n".join(tail))
        return 1
    finally:
        # Remove records this verification created so the live demo stays tidy.
        if created_comment:
            try:
                vendor.delete_comment(int(created_comment))
            except Exception:  # noqa: BLE001
                pass
        if created_order:
            try:
                vendor.delete_supplier_order(int(created_order))
            except Exception:  # noqa: BLE001
                pass
        if keep:
            print(f"\nServices left running. Logs: {workdir}")
            print(f"  Nexus:            http://127.0.0.1:{NEXUS_PORT}/")
            print(f"  Dolibarr adapter: http://127.0.0.1:{ADAPTER_PORTS['dolibarr']}/docs")
            print(f"  Gitea adapter:    http://127.0.0.1:{ADAPTER_PORTS['gitea']}/docs")
        else:
            for proc in procs.values():
                _stop(proc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Verify Nexus end to end against live Dolibarr and Gitea.")
    parser.add_argument("--keep", action="store_true", help="Leave the services running after the checks.")
    args = parser.parse_args()
    sys.exit(run(keep=args.keep))
