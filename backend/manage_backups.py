"""Take, list, and restore Jarvis DB snapshots (Milestone I) from the command
line — the on-the-PC recovery path. Scheduled snapshots run automatically in the
backend (a lifespan loop); this script is for on-demand backups and restores,
and talks to the DB / filesystem directly, no running backend needed.

Run from backend/:
    python manage_backups.py backup          # snapshot now, print its path
    python manage_backups.py list            # list snapshots, newest first
    python manage_backups.py restore <name>  # copy a snapshot over jarvis.db

Restore overwrites the live DB — stop the backend first, then restart after.
"""

import argparse
import asyncio
import shutil
from datetime import datetime
from pathlib import Path

import memory
from config import get_settings

# Keep the same retention as the scheduled loop for on-demand backups.
_KEEP = 7


def _backup_dir() -> Path:
    return memory.resolve_backup_dir(get_settings())


def _live_db() -> Path:
    return memory._db_path()  # single source of truth (frozen-safe, ~/.jarvis)


async def _backup() -> None:
    dest = await memory.backup_db(_backup_dir(), _KEEP)
    print(f"Snapshot written: {dest}")


def _list() -> None:
    snaps = sorted(_backup_dir().glob("jarvis-*.db"), reverse=True)
    if not snaps:
        print(f"No snapshots in {_backup_dir()}.")
        return
    for s in snaps:
        size_kb = s.stat().st_size / 1024
        mtime = datetime.fromtimestamp(s.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
        print(f"{s.name}  {size_kb:8.1f} KB  {mtime}")


def _restore(name: str) -> None:
    src = _backup_dir() / name
    if not src.exists():
        print(f"No such snapshot: {name}  (in {_backup_dir()})")
        return
    live = _live_db()
    if live.exists():
        pre = live.with_suffix(live.suffix + ".pre-restore")
        shutil.copy2(live, pre)
        print(f"Saved current DB to {pre}")
    shutil.copy2(src, live)
    print(f"Restored {name} -> {live}")
    print("If the backend is running, restart it to pick up the restored DB.")


async def _main() -> None:
    parser = argparse.ArgumentParser(description="Manage Jarvis DB snapshots.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("backup", help="take a snapshot now")
    sub.add_parser("list", help="list snapshots")
    restore = sub.add_parser("restore", help="restore a snapshot by name")
    restore.add_argument("name")
    args = parser.parse_args()

    if args.cmd == "backup":
        await _backup()
    elif args.cmd == "list":
        _list()
    elif args.cmd == "restore":
        _restore(args.name)


if __name__ == "__main__":
    asyncio.run(_main())
