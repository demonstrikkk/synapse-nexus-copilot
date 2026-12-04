"""Verify the audit hash chain without starting the API.

Exit code 0 means every chained entry is intact. Exit code 1 means a break was
found and prints the first broken audit id. Legacy unchained rows are reported
separately and do not fail the command unless ``--strict`` is passed.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent_orchestrator.control_db import init_control_db, verify_audit_chain  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strict", action="store_true", help="Fail if any legacy row is unchained")
    args = parser.parse_args()

    init_control_db()
    result = verify_audit_chain()
    print(f"intact={result['intact']} checked={result['checked']} unchained={result['unchained']}")
    if result["broken_at"]:
        print(f"broken_at={result['broken_at']} reason={result['reason']}")
    if not result["intact"]:
        return 1
    if args.strict and result["unchained"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
