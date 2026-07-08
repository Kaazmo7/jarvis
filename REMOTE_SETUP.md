# Jarvis Remote Access — Setup & Operation Guide

Jarvis is reachable from anywhere at **https://jarvis.m4tthew.org**. This page
explains how it works, how it was set up, and everything you ever need to do
to keep it running or set it up again from scratch.

## How it works (30 seconds)

```
 phone / laptop / any browser
        │  https://jarvis.m4tthew.org
        ▼
 Cloudflare edge  ──── outbound tunnel ────  cloudflared (Windows service on this PC)
                                                    │  http://localhost:8000
                                                    ▼
                                             Jarvis backend (uvicorn)
                                             serves the UI + API + /device socket
```

- The backend only ever listens on `localhost:8000`. Nothing on this PC is
  exposed directly — `cloudflared` dials **out** to Cloudflare and holds the
  connection; visitors are routed back down it. No port forwarding, no router
  config, no firewall holes.
- Your **password is the only gate**. Anyone on the internet can reach the
  login page. This is why the password must be long and random (see step 1)
  and why login is rate-limited to 5 attempts/minute per IP.
- Jarvis is reachable **only while this PC is on** with both the backend and
  the cloudflared service running (both auto-start, see "Daily operation").

---

## One-time setup (from scratch)

Everything happens on this PC. Your phone needs nothing except the URL.

### Step 1 — Secure your credentials (DO THIS BEFORE ANYTHING ELSE)

The default password `changeme` must never be live on a public URL.

1. Start the backend if it isn't running:
   `cd backend && .venv\Scripts\activate && python run_packaged.py`
2. Open http://localhost:8000 → log in → **Settings**.
3. Use **Secure credentials** and set a long random password (20+ characters
   from a password manager — you'll save it there, never type it).
4. Restart the backend and confirm the startup log **no longer prints** the
   `WARNING: JARVIS_PASSWORD is still the default` line.

### Step 2 — Install cloudflared

```powershell
winget install --id Cloudflare.cloudflared
```

### Step 3 — Authorize cloudflared against your Cloudflare account

```powershell
cloudflared tunnel login
```

This opens your browser. Log in to the Cloudflare account that owns
**m4tthew.org** and click **Authorize** on the m4tthew.org zone. This drops a
certificate at `%USERPROFILE%\.cloudflared\cert.pem` — it's what lets the next
commands create tunnels and DNS records. One time only.

### Step 4 — Create the tunnel

```powershell
cloudflared tunnel create jarvis
```

Prints a tunnel UUID and writes credentials to
`%USERPROFILE%\.cloudflared\<UUID>.json`. Keep that file — it IS the tunnel's
identity.

### Step 5 — Point the tunnel at the backend

Create `%USERPROFILE%\.cloudflared\config.yml`:

```yaml
tunnel: <UUID from step 4>
credentials-file: C:\Users\dudle\.cloudflared\<UUID>.json

ingress:
  - hostname: jarvis.m4tthew.org
    service: http://localhost:8000
  - service: http_status:404
```

### Step 6 — Create the DNS record

```powershell
cloudflared tunnel route dns jarvis jarvis.m4tthew.org
```

Adds the `jarvis` CNAME to the m4tthew.org zone (visible in the Cloudflare
dashboard under DNS). **This is the moment Jarvis goes public** — which is why
step 1 comes first.

### Step 7 — Run cloudflared as a Windows service (auto-start at boot)

```powershell
cloudflared service install
```

Then verify it's running:

```powershell
cloudflared tunnel info jarvis     # should show active connections
```

> **Known gotcha:** on some cloudflared versions `service install` registers the
> service with the bare exe and **no `tunnel run` argument**, so it starts, does
> nothing, and `tunnel info` shows *no active connection* (and the service can
> hang in `StopPending`). Fix by recreating the service with the full command,
> in an **Administrator** PowerShell:
> ```powershell
> sc.exe stop cloudflared; sc.exe delete cloudflared
> $bin = '"C:\Program Files (x86)\cloudflared\cloudflared.exe" --config "C:\Users\dudle\.cloudflared\config.yml" tunnel run jarvis'
> sc.exe create cloudflared binPath= $bin start= auto DisplayName= "Cloudflare Tunnel (jarvis)"
> sc.exe start cloudflared
> ```
> (If it's stuck in `StopPending`, kill the PID from `sc.exe queryex cloudflared` first.)

### Step 8 — Test

- On this PC: open https://jarvis.m4tthew.org — you should get the Jarvis
  login page over HTTPS. Log in, send a message.
- On your phone (any network, Wi-Fi off is the real test): same URL, same
  login.

### Step 9 — Install the phone app (PWA)

- **Android (Chrome):** open https://jarvis.m4tthew.org → ⋮ menu →
  **Add to Home screen** / **Install app**.
- **iPhone (Safari):** open the URL → Share button → **Add to Home Screen**.

You get a home-screen Jarvis icon that opens fullscreen like a native app.

---

## Daily operation

Nothing, normally. Both halves auto-start:

| Piece | How it runs | If it's not running |
|---|---|---|
| cloudflared | Windows service ("Cloudflared agent"), starts at boot | `net start cloudflared` or Services app |
| Jarvis backend | you start it (or the Electron tray app does) | `cd backend && .venv\Scripts\activate && python run_packaged.py` |

The site is only up while **both** are running on this PC.

## Troubleshooting

| Symptom | Check |
|---|---|
| Site unreachable (Cloudflare error 1033) | cloudflared service not running → `net start cloudflared`, then `cloudflared tunnel info jarvis` |
| Cloudflare error 502/522 | tunnel is up but the backend isn't → start the backend, check http://localhost:8000/health locally |
| Login page loads but login fails | wrong password, or you hit the rate limit (5/min) — wait a minute |
| Site shows an old UI | the static export is stale → `cd frontend && npm run build`, restart the backend |
| Kicked back to login on the phone | token expired (30 days) — just log in again |

## Security notes

- Change the password anytime via Settings → Secure credentials. That also
  rotates the JWT secret, which instantly logs out every device.
- To take Jarvis off the internet in one command:
  `cloudflared tunnel route dns` records can be deleted in the Cloudflare
  dashboard (DNS → delete the `jarvis` CNAME), or just
  `net stop cloudflared`. The backend itself never listens beyond localhost.
- `/docs` (the API reference page) is publicly viewable — it reveals the API's
  shape, not any data; every real endpoint still requires your login token.
