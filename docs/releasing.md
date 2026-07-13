# Releasing an update

How to ship a new version of Jarvis to an already-installed machine (Milestone
AQ). This is the step-by-step; `docs/ops.md` has the one-paragraph summary.

## How updates work (the mental model)

An installed build can't update itself, but it **notices** newer builds:

- The build version is stamped in at build time (`desktop/build-installer.ps1`
  writes `build_info.json` from `desktop/package.json`; `backend/version.py`
  reads it; a dev run reports `"dev"` and never checks).
- A daily backend loop (`backend/update_check.py`) fetches a small public
  manifest, `https://m4tthew.org/jarvis/latest.json`, and compares its `version`
  to the running build. When the manifest is **newer**, an "update available"
  notice appears on `/health`, as a banner on the main chat screen, and in the
  Settings header — each with a download link.
- **Check-and-notify only.** The user downloads and runs the new installer
  themselves. The NSIS oneClick installer upgrades in place, and `JARVIS_HOME`
  keeps `.env` + the database **outside** the install dir, so settings and
  memory survive a reinstall untouched.

Distribution channels (chosen because the `jarvis` repo is private):

- **Manifest** (`latest.json`) → m4tthew.org Pages. Public, carries no secrets.
- **Installer** (`Jarvis Setup X.Y.Z.exe`) → a GitHub Release on the private
  `jarvis` repo. Collaborators download it from the Releases page in-browser.

## Prerequisites (one-time)

- Backend venv built at `backend/.venv` (the build script uses its Python).
- `gh` authenticated with `repo` scope: `gh auth status`.
- Wrangler authenticated for the m4tthew.org deploy: `npx wrangler login`
  (interactive browser OAuth — run it in a terminal, not through the agent).

## Steps

### 1. Bump the version

Edit `desktop/package.json` → `"version"`. This is the **single source of
truth**: electron-builder and `build_info.json` both read it.

```jsonc
// desktop/package.json
"version": "1.0.1",
```

### 2. Build the installer

```powershell
powershell -ExecutionPolicy Bypass -File desktop\build-installer.ps1
```

Five stages: deps → PyInstaller backend exe → frozen-exe `/health` smoke test →
frontend static export → electron-builder NSIS. Output:
`desktop/dist/Jarvis Setup X.Y.Z.exe` (~340 MB). Pass `-IncludeImageGen` to
bundle torch/diffusers (much larger); omit it and image-gen answers with a
friendly "not installed" message.

### 3. Publish the GitHub Release

Run from the repo root (mind the space in the filename):

```bash
gh release create vX.Y.Z "desktop/dist/Jarvis Setup X.Y.Z.exe" \
  --title vX.Y.Z --notes "What changed in this version."
```

The tag (`vX.Y.Z`) is what `.../releases/latest` resolves to.

### 4. Point the manifest at it and deploy

Edit the manifest in the **m4tthew.org** project (a sibling repo, not this one):
`m4tthew.org/public/jarvis/latest.json`

```json
{
  "version": "1.0.1",
  "url": "https://github.com/Kaazmo7/jarvis/releases/latest",
  "notes": "One-line summary shown in the update notice."
}
```

Then commit it and deploy the site. **`npm run deploy` redeploys the whole
m4tthew.org Worker from `main`** — sync `main` first so you don't ship a stale
tree or unrelated work-in-progress:

```bash
cd ../m4tthew.org
git add public/jarvis/latest.json && git commit -m "bump Jarvis manifest to X.Y.Z"
git pull --rebase origin main && git push
npx wrangler deploy        # `npm run deploy` calls bare `wrangler`, which isn't installed — use npx
```

### 5. Verify

```bash
curl https://m4tthew.org/jarvis/latest.json     # shows the new version
```

Within a day (or a minute of its next restart) the installed machine shows the
notice. Running the downloaded installer upgrades it in place; `.env` and the DB
are untouched.

## Gotchas (learned the hard way)

- **"Access is denied" on `backend/dist/jarvis-backend.exe` during a rebuild.**
  A previous build's smoke-test process (or a child it spawned) is still running
  and holding the file locked. Clear it before rebuilding:
  ```powershell
  Get-Process jarvis-backend -ErrorAction SilentlyContinue | Stop-Process -Force
  ```
- **`'wrangler' is not recognized`.** Wrangler isn't a local dependency of the
  m4tthew.org project; `npm run deploy` calls it bare. Use `npx wrangler deploy`.
- **Push to m4tthew.org rejected ("git pull before pushing").** That repo moves
  independently; its `origin/main` is often ahead of a stale local clone.
  `git pull --rebase origin main` before pushing — and before deploying, so
  production doesn't get an outdated tree.
- **A production deploy needs your own hands.** `wrangler deploy` to a live site
  is gated by the agent's safety classifier; run it yourself in a terminal.
- **Private-repo download.** The tester needs collaborator access to the private
  `jarvis` repo and to be logged into GitHub in their browser to download the
  release asset. (If Jarvis is ever shared more widely, that's the trigger for
  AQ step 3 — a real publish feed / public distribution repo.)

## What the tester experiences

1. A banner appears on the main screen: **"⬆ Update available — Jarvis vX.Y is
   ready to install"** with a **download** link (also in the Settings header).
2. They click download → GitHub release page → grab `Jarvis Setup X.Y.Z.exe`.
3. They run it. It upgrades in place; their password, settings, and memory carry
   over. On next login they're back where they were, on the new version.
