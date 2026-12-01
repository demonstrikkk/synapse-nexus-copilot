"""
Unified Launcher for Synapse Nexus Copilot.
Starts:
  1. nexus-orders-erp (FastAPI + SQLite on :8101)
  2. pulse-support-desk (FastAPI + SQLite on :8102)
  3. agent_orchestrator + Mission Control UI (FastAPI + MCP stdio on :8000)
"""
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main():
    env = os.environ.copy()
    parts = [str(ROOT)]
    if env.get("PYTHONPATH"):
        parts.append(env["PYTHONPATH"])
    env["PYTHONPATH"] = os.pathsep.join(parts)

    procs = [
        subprocess.Popen([sys.executable, "-m", "uvicorn", "services.orders_erp.main:app", "--host", "127.0.0.1", "--port", "8101"], cwd=str(ROOT), env=env),
        subprocess.Popen([sys.executable, "-m", "uvicorn", "services.support_desk.main:app", "--host", "127.0.0.1", "--port", "8102"], cwd=str(ROOT), env=env),
        subprocess.Popen([sys.executable, "-m", "uvicorn", "agent_orchestrator.main:app", "--host", "127.0.0.1", "--port", "8000"], cwd=str(ROOT), env=env),
    ]

    print("Synapse Nexus Copilot running:")
    print("  - Mission Control UI & Orchestrator : http://127.0.0.1:8000")
    print("  - Nexus Orders ERP (Legacy API)     : http://127.0.0.1:8101/docs")
    print("  - Pulse Support Desk (Legacy API)   : http://127.0.0.1:8102/docs")

    def shutdown(sig, frame):
        for p in procs:
            p.terminate()
        sys.exit(0)

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    while True:
        time.sleep(1)


if __name__ == "__main__":
    main()
