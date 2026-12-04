"""Create a consistent, verified backup of the SQLite control plane.

SQLite's online backup API is used instead of a file copy so a backup is
consistent even while the service is running. Each archive is written with a
SHA-256 sidecar and an integrity check on the copy before it is reported as
successful.

Usage:
    python scripts/backup_control_db.py [--out DIR] [--keep N]
"""
from __future__ import annotations

import argparse
import hashlib
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent_orchestrator.control_db import get_control_db_path  # noqa: E402


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def backup(out_dir: Path) -> Path:
    source = get_control_db_path()
    if not source.exists():
        raise SystemExit(f"Control database not found: {source}")
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target = out_dir / f"synapse_control-{stamp}.db"

    src = sqlite3.connect(str(source))
    dst = sqlite3.connect(str(target))
    try:
        src.backup(dst)
        dst.execute("PRAGMA wal_checkpoint(FULL)")
        check = dst.execute("PRAGMA integrity_check").fetchone()[0]
        if check != "ok":
            raise SystemExit(f"Backup integrity check failed: {check}")
    finally:
        dst.close()
        src.close()

    digest = sha256(target)
    target.with_suffix(".db.sha256").write_text(f"{digest}  {target.name}\n", encoding="utf-8")
    print(f"backup={target}")
    print(f"sha256={digest}")
    return target


def prune(out_dir: Path, keep: int) -> None:
    if keep <= 0:
        return
    backups = sorted(out_dir.glob("synapse_control-*.db"), reverse=True)
    for stale in backups[keep:]:
        stale.unlink(missing_ok=True)
        stale.with_suffix(".db.sha256").unlink(missing_ok=True)
        print(f"pruned={stale.name}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=str(ROOT / "backups"), help="Backup directory")
    parser.add_argument("--keep", type=int, default=14, help="Number of backups to retain (0 = keep all)")
    args = parser.parse_args()

    out_dir = Path(args.out)
    backup(out_dir)
    prune(out_dir, args.keep)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
