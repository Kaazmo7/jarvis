# Installing Jarvis (Windows)

A short guide for a new user setting up the Jarvis desktop app. No coding
required — you just run an installer and follow the setup screen.

## 1. Download the installer

Open the [latest release](https://github.com/Kaazmo7/jarvis/releases/latest),
and under **Assets** download **`Jarvis Setup <version>.exe`**.

(The download is on a private repo, so you need to be signed in to GitHub with an
account that has access. If you can't see it, ask for an invite.)

## 2. Run it

Double-click the downloaded file.

- Windows may show a blue **"Windows protected your PC"** box (the app isn't code-signed).
  Click **More info → Run anyway**. It's safe — it just isn't registered with Microsoft.
- It installs for your user only (**no admin password needed**), then launches on
  its own and sets itself to start automatically when you log in.

## 3. First login

The app opens to a login screen. The first time, the default login is:

- **Username:** `admin`
- **Password:** `changeme`

(These are filled in for you on a fresh install — just click **Authenticate**.)
You'll set your own password on the very next screen.

## 4. Setup wizard

On first run you land in a short setup wizard. You can **skip** anything except
the first step.

1. **Security** *(required)* — choose your own password. Do this even if nothing
   else.
2. **Brain** — the AI Jarvis thinks with. Two options:
   - **Claude / OpenAI / Gemini (easiest):** paste an API key (there's a link to
     where you get one). Works instantly, costs a small amount per use.
   - **Ollama (free & private):** runs on your own PC. Click **Install Ollama**,
     then download a model. No key, no per-use cost, but needs a fairly strong
     computer and a large one-time download.
   - Not sure? Pick **Claude**. Then hit **Save & test brain** to confirm it works.
3. **Email / GitHub / Spotify / Telegram** — all optional. Skip any you don't want.
4. **Voice & models** — optional. Set your mic/speakers and install the voice
   files if you want to talk to Jarvis ("hey jarvis").
5. **Finish** — you're in.

## 5. Using it

The chat screen shows **tap-to-try suggestions** to get you started, and a
**? help** button (top right) that lists everything Jarvis can do. You can also
just type or talk naturally — "remind me to…", "what's the weather?",
"add … to my tasks", and so on.

## If something goes wrong

- The app stays running in the background (a tray service) and restarts itself if
  it crashes.
- In **Settings** there's a status line ("✓ Jarvis is ready" / "⚠ no brain set up
  yet") and a **Copy diagnostics** button — click it and paste the result when
  asking for help. It contains no passwords or keys.
- **Forgot your password?** (For whoever is helping:) it's the `JARVIS_PASSWORD=`
  line in `C:\Users\<name>\.jarvis\.env` — edit it to a new value, quit Jarvis
  from its tray icon, and open it again. If the line starts with `keyring:`, the
  password lives in Windows Credential Manager instead (look for a Jarvis entry).

## Updates

When a newer version is published, Jarvis shows an **"update available"** banner
with a download link. Click it, download the new installer, and run it — your
settings and history carry over automatically.
