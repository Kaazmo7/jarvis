"""Milestone AQ (step 1) — build version surfacing.

The installed app's version + build date are stamped in at build time:
`desktop/build-installer.ps1` writes `build_info.json` (from `desktop/package.json`'s
version + the build date) and PyInstaller bundles it into the onefile exe, where
it extracts to `sys._MEIPASS` at runtime. In a dev run the file is absent, so we
report a plain "dev" build. `/health` and Settings → About read this.

This is only step 1 (surfacing). The update *check* against a hosted manifest is
the rest of Milestone AQ, deliberately deferred (low priority while dev == prod).
"""
import json
import sys
from pathlib import Path


def _build_info_path() -> Path:
    # PyInstaller onefile extracts --add-data files under sys._MEIPASS; in dev
    # this resolves beside the module, where build_info.json is normally absent.
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / "build_info.json"


def get_version() -> dict:
    """`{"version": str, "build_date": str | None}` — the stamped build values,
    or the dev fallback when no build_info.json was bundled."""
    path = _build_info_path()
    if path.is_file():
        try:
            # utf-8-sig: the build writes build_info.json via PowerShell, whose
            # Set-Content -Encoding utf8 prepends a BOM; plain utf-8 leaves it in
            # the string and json.loads chokes, silently falling back to "dev"
            # (which also disables the update check). utf-8-sig strips any BOM and
            # is a no-op without one.
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            return {
                "version": data.get("version") or "dev",
                "build_date": data.get("build_date") or None,
            }
        except (OSError, ValueError):
            pass
    return {"version": "dev", "build_date": None}
