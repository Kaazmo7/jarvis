# Contributing to Jarvis

Thanks for helping improve Jarvis. The detailed development guide is in
[docs/contributing.md](docs/contributing.md); this file covers the GitHub
workflow expected for every contribution.

## Before opening a pull request

1. Open an issue or discussion first for substantial changes so the intended
   behaviour and safety boundaries are clear.
2. Branch from current `main` and keep the change focused.
3. Never commit `.env` files, API keys, OAuth credentials, generated models, or
   installer artifacts.
4. Add or update tests for changed behaviour, and update the closest relevant
   documentation page.
5. Run the backend and frontend checks described in
   [docs/testing.md](docs/testing.md).

## Pull requests

Explain the user-visible effect, test evidence, and any setup or migration
requirements. Keep unrelated formatting and refactors out of the same PR.

Jarvis can perform actions on the local computer and connected services. New
commands that launch software, change devices, or send data must preserve the
project's explicit confirmation and least-privilege safeguards. See
[docs/security.md](docs/security.md) before changing auth, remote access,
secrets, or tool execution.

## Releases

Maintainers follow [docs/releasing.md](docs/releasing.md). Release tags are
immutable: publish a new version instead of replacing an existing installer.
