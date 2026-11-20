# Releasing Jarvis

This guide is the source of truth for turning merged source code into installable
Windows, macOS, and Linux downloads. Build artifacts belong in GitHub Releases,
never in Git: `dist/`, `build/`, generated frontend output, and PyInstaller
executables are ignored on purpose.

## Versioning

`desktop/package.json` is the version source of truth. Bump its `version` using
semantic versioning: patch for fixes, minor for user-visible features, and major
for incompatible changes. The release tag must be `v` plus that exact version;
for example package version `1.0.3` uses tag `v1.0.3`.

Do not reuse or move an existing release tag. Make the next version instead.

## Automated multi-OS release (recommended)

The `.github/workflows/release.yml` workflow runs when a `v*` tag is pushed. It
uses native GitHub-hosted runners because PyInstaller bundles OS-native Python
and audio libraries:

| Runner | Assets |
| --- | --- |
| Windows | NSIS `.exe` |
| macOS | `.dmg` and `.zip` |
| Linux | `.AppImage` and `.deb` |

The workflow installs the backend requirements, runs `desktop/build-backend.py`,
exports the Next.js frontend, then invokes Electron Builder. It attaches all
successful artifacts to the GitHub Release for the tag.

Release checklist:

1. Merge all intended changes into `main` and make sure the working tree is clean.
2. Bump `desktop/package.json`, update user-facing release notes, test locally.
3. Commit and push the version bump to `main`.
4. Create and push the matching tag:

   ```powershell
   git tag v1.0.3
   git push origin v1.0.3
   ```

5. Open the Actions run. All three matrix jobs must finish before announcing the
   release. A platform may fail because a Python/audio dependency has no wheel;
   fix that platform instead of uploading a different platform's artifact.
6. Open the GitHub Release, verify the tag points at the intended `main` commit,
   download-test at least the Windows installer, verify its SHA-256 checksum
   against `SHA256SUMS.txt`, and publish clear notes.

## Verifying a download

Every automated release includes a `SHA256SUMS.txt` asset. Before installing,
download that file and the installer for your platform from the same release,
then compare its listed hash to a locally calculated one:

```powershell
Get-FileHash ".\Jarvis.Setup.1.0.7.exe" -Algorithm SHA256
```

The value must exactly match the entry in `SHA256SUMS.txt`. Do not install a
file whose hash differs: re-download it from the release page instead. Checksums
detect a corrupted or substituted download, but they are not a replacement for
code signing (see the security notes below).

`workflow_dispatch` is useful for testing packaging but does not create a
tagged release; use a version tag for distribution.

## Local Windows build

Use this before a release to catch packaging errors on the Windows machine:

```powershell
powershell -ExecutionPolicy Bypass -File desktop\build-installer.ps1
```

It builds the PyInstaller backend, starts it briefly and checks `/health`,
exports `frontend/out`, then produces `desktop/dist/Jarvis Setup X.Y.Z.exe`.
The build may take many minutes because the backend includes Whisper, ONNX,
Piper, Kokoro, and wake-word runtimes. Do not commit its output.

If a frozen backend is holding the executable open, stop it before rebuilding:

```powershell
Get-Process jarvis-backend -ErrorAction SilentlyContinue | Stop-Process -Force
```

## Updating existing installations

Packaged Jarvis apps query this repository's GitHub Releases for updates on
launch. When an update is available, the user chooses whether to download it;
once downloaded, they choose when to restart and install. Jarvis never silently
restarts or applies an update during an active session.

Electron Builder creates small update-metadata files (`latest*.yml`), blockmaps,
and platform-specific update archives alongside the installers. The release
workflow uploads those files as release assets—do not delete them. Windows NSIS,
macOS ZIP, and Linux AppImage use them to apply updates; the Linux `.deb` remains
an ordinary package-manager install.

Automatic update downloads require users to be able to access the GitHub Release.
For a private repository, GitHub's unauthenticated update endpoint cannot serve
your installers to ordinary installed apps. Make the repository public, or later
configure an authenticated update server, before treating auto-update as a
distribution channel for people outside the repository.

## Security and distribution notes

- Releases are unsigned today. Windows/macOS may show a reputation warning.
  Code signing is a future distribution improvement, not a reason to bypass OS
  warnings blindly.
- `SHA256SUMS.txt` is generated from the exact assets uploaded by the release
  workflow. It makes each published binary independently verifiable.
- Keep release assets out of source control. GitHub Releases are designed for
  these large binaries.
- A private repository requires the downloader to be a collaborator and logged
  into GitHub. Make a deliberate distribution decision before making releases
  public.
