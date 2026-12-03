"""Unified launcher for Synapse Nexus.

Starts:
  1. Dolibarr read-only adapter          :8121  (Synapse scans this surface)
  2. Gitea read-only adapter             :8122  (Synapse scans this surface)
  3. API + Investigation Workbench UI    :8000

Dolibarr and Gitea themselves run as separate applications (see
``docs/VENDOR_STACK.md``). The legacy self-authored sandbox services are only
started when ``NEXUS_SANDBOX=1``; they are not part of the product path.
"""
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main() -> None:
    env = os.environ.copy()
    parts = [str(ROOT)]
    if env.get("PYTHONPATH"):
        parts.append(env["PYTHONPATH"])
    env["PYTHONPATH"] = os.pathsep.join(parts)

    procs = []

    def start(module: str, port: int, label: str) -> None:
        procs.append(
            subprocess.Popen(
                [sys.executable, "-m", "uvicorn", module, "--host", "127.0.0.1", "--port", str(port)],
                cwd=str(ROOT),
                env=env,
            )
        )
        print(f"  - {label:<38} http://127.0.0.1:{port}")

    print("Synapse Nexus starting:")
    start("integrations.dolibarr.main:app", 8121, "Dolibarr read-only adapter")
    start("integrations.gitea.main:app", 8122, "Gitea read-only adapter")
    if env.get("NEXUS_SANDBOX") == "1":
        start("services.orders_erp.main:app", 8101, "Legacy sandbox orders (NEXUS_SANDBOX=1)")
        start("services.support_desk.main:app", 8102, "Legacy sandbox support (NEXUS_SANDBOX=1)")
    start("agent_orchestrator.main:app", 8000, "API + Investigation Workbench")

    print("\nOpen http://127.0.0.1:8000 and sign in as maya.lin / ops-manager-2026")

    def shutdown(sig, frame):
        for proc in procs:
            proc.terminate()
        sys.exit(0)

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    while True:
        time.sleep(1)


if __name__ == "__main__":
    main()
