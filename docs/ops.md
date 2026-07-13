# Operations — how Jarvis starts and stays up

> The one doc to read when "is Jarvis even running?" is confusing. Covers the
> boot chain, the process supervisor (Milestone AT), and the single per-OS
> autostart hook.

## The boot chain (target — consolidated)

```
OS login
  └─ Electron (Jarvis)              ← the ONE Jarvis autostart entry
       ├─ launches → supervisor      ← the SINGLE owner of backend health
       │                 └─ backend (:8000) — restarted on crash OR wedge
       └─ serves the frontend + tray (UI only; never owns the backend's life)

  self-managing infra (observed, not owned by the supervisor):
  ├─ cloudflared → tunnel jarvis.m4tthew.org  (its own Windows service)
  └─ Ollama      → local LLM :11434           (its own autostart)
```

**One owner.** The backend's lifecycle belongs to the *supervisor*, not Electron
and not a scheduled task. If Electron closes, the backend keeps serving (Jarvis
answers Telegram / voice / briefings with no window open). Only **Quit Jarvis**
from the tray stops everything.

## Why the supervisor exists

The backend can fail two ways:
1. **Crash** — the process exits. Easy to detect.
2. **Wedge** — the process is still *alive* but no longer *serving*. This is the
   one that bit us: a packaged onefile launcher was left orphaned for 4 days,
   1 thread, holding no ports, answering nothing — and nothing noticed, because
   the only check anyone did was "is the process alive."

So the supervisor judges the backend by **`GET /health`**, not by liveness. That
single decision is the whole point: it catches the wedge.

## What the supervisor does (`backend/supervisor.py`)

Pure stdlib + an HTTP poll — **no OS-specific service machinery**, so the same
logic runs on this PC, a Mac, or the Pi. It:

- **launches** the backend and waits out a **startup grace** (default 90s) — the
  backend loads Whisper + Kokoro models, starts Radicale, and runs the semantic
  backfill, so a slow boot is *not* a wedge and must not trigger a restart;
- **health-checks** every 30s once up, and **restarts after 3 consecutive
  failures** (crash *or* wedge);
- **backs off** 5s → 5min on a crash loop, so a backend that can't start can't
  hot-spin the CPU (a run that stays up ≥60s resets the backoff);
- **tree-kills** on restart — the backend spawns **Radicale as a child**, so a
  naive single-process kill would orphan it and re-create the original zombie
  one layer down. Windows uses `taskkill /T`; POSIX kills the process group;
- **logs every restart with a reason** to `~/.jarvis/supervisor.log` (rotating) —
  this is the "why did it restart at 3am?" trail;
- **guards against duplicates** — it refuses to run a second supervisor, or to
  spawn a backend on top of one it didn't start (both would fight over :8000).

It **observes but does not manage** cloudflared and Ollama — they already
self-heal via their own OS mechanisms, and managing them would drag OS-specific
service commands back in. `status` just curls their ports to report up/down.

## Commands

Run from `backend/` (dev: `.venv\Scripts\python.exe supervisor.py <cmd>`):

| Command | What it does |
|---|---|
| `supervisor.py watch` | The owner. Launch backend, health-check, restart. This is what Electron/systemd runs. (`--supervise` is an alias.) |
| `supervisor.py status` | backend + ollama up/down, backend version, whether the watchdog is armed. Read-only, works anywhere. |
| `supervisor.py stop` | Stop the running supervisor and its backend (tree). |
| `supervisor.py restart` | Kill just the backend; the live supervisor relaunches it. |

## The one per-OS sliver: autostart

Everything above is portable. "Start the supervisor at boot" is the only part
that can't be — and it's a *pointer*, not logic:

- **Desktop (Windows/Mac/Linux):** the Electron app's `setLoginItemSettings({openAtLogin:true})`
  is itself cross-platform. Electron autostarts and launches the supervisor
  (`--supervise`). Nothing else to configure.
- **Headless (Pi satellite):** a single unit that runs `supervisor.py watch`,
  e.g. a systemd user service with `Restart=always` (the outer layer that would
  restart the supervisor itself in the rare event *it* dies).

### Two supervision layers (why that outer hook matters)

- **Inner (portable):** the supervisor catches backend crashes and wedges.
- **Outer (thin, per-OS):** Electron / systemd restarts the *supervisor* if the
  supervisor process itself dies. `/health` covers the failure we actually hit;
  the outer layer is the backstop for the supervisor going dark.

## Quick diagnosis

```bash
# Is it actually serving? (the real question — not "is a process named jarvis alive")
curl http://localhost:8000/health          # {"status":"ok", ...}

# One-glance view of everything:
cd backend && .venv\Scripts\python.exe supervisor.py status

# Why did it restart? (rotating log, newest at the bottom)
type %USERPROFILE%\.jarvis\supervisor.log
```

A process named `jarvis-backend.exe` in Task Manager does **not** mean Jarvis is
serving — a wedged one looks identical. Always check `/health`.

## Shipping an update to an installed machine (Milestone AQ)

An installed build can't update itself, but it *notices* newer builds: a daily
backend tick (`backend/update_check.py`) fetches a public manifest, compares it
to the stamped build version (`version.py`), and — when the manifest names a
newer version — surfaces "update available" on `/health` and in the Settings
header with a download link. Check-and-notify only; the NSIS oneClick installer
does the in-place upgrade, and `JARVIS_HOME` keeps `.env` + the DB outside the
install dir so a reinstall never touches settings or memory.

Manifest lives on m4tthew.org Pages (public, no secrets):
`m4tthew.org/public/jarvis/latest.json` → `https://m4tthew.org/jarvis/latest.json`
(the default `UPDATE_MANIFEST_URL`). A dev run (version `"dev"`) never checks.

To cut an update:

1. **Bump the version** in `desktop/package.json` (single source of truth —
   electron-builder and `build_info.json` both read it).
2. **Build** the installer: `powershell -ExecutionPolicy Bypass -File desktop\build-installer.ps1`
   → `desktop/dist/Jarvis Setup X.Y.Z.exe`.
3. **Publish** the installer as a GitHub Release on the (private) `jarvis` repo:
   `gh release create vX.Y.Z "desktop/dist/Jarvis Setup X.Y.Z.exe" --title vX.Y.Z --notes "..."`.
   Collaborators download it from the Releases page in-browser.
4. **Point the manifest at it**: bump `version` (and `notes`) in
   `m4tthew.org/public/jarvis/latest.json`, then `cd m4tthew.org && npm run deploy`.

Within a day (or a minute of the next restart) the installed machine shows the
notice; running the downloaded installer upgrades in place.
