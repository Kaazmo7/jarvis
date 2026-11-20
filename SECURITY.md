# Security Policy

## Supported versions

Security fixes are made on the current `main` branch and the latest GitHub
Release. Older installers should be upgraded to the latest release.

## Reporting a vulnerability

Please do **not** open a public issue for a suspected vulnerability. Instead,
open a private GitHub security advisory for this repository, or contact the
repository owner privately through GitHub. Include enough information to
reproduce the problem, its likely impact, and any safe proof of concept.

We will acknowledge reports, investigate them privately, and coordinate a fix
before public disclosure when practical. Please do not access other users'
data, disrupt services, or use a proof of concept beyond what is needed to
demonstrate the issue.

## Scope and expectations

Jarvis runs local commands and can connect to third-party services, so reports
involving authentication, authorization, command execution, secrets, local
network access, update delivery, and data exposure are particularly valuable.
For configuration and architecture details, see
[docs/security.md](docs/security.md).
