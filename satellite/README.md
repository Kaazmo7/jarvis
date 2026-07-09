# Jarvis voice satellite (Milestone F)

A thin client that turns any machine with a mic + speaker into an ambient Jarvis
in that room — a Raspberry Pi, or this laptop for testing. The backend does all
the hard work (wake word → speech-to-text → chat → text-to-speech) behind the
`/device` WebSocket; the satellite only streams mic audio in and plays the reply
audio out.

## How it works

- Streams 16kHz mono int16 mic frames (1280 samples / 80ms) to
  `wss://<backend>/device?token=<device-token>`.
- Declares capabilities `["mic", "speaker"]` — no screen. Approval-gated tools
  are auto-denied and folded into the spoken reply; ungated tools (web search,
  reminders, **Home Assistant** — "hey jarvis, turn off the lights") work
  hands-free.
- Replies stream (Milestone K): several `speak` chunks arrive per reply — one
  per sentence, while the rest is still generating — closed by `speak_done`.
  The satellite plays them in order and reports one `playback_done` at the end
  so the server knows the device has stopped talking.
- **Barge-in**: say "hey jarvis" while Jarvis is talking to interrupt — the mic
  keeps streaming during playback, the server detects the wake phrase and sends
  `stop_playback` (current audio stops, queued chunks are discarded), then
  listens for your follow-up immediately.

## Setup

### 1. Mint a device token on the PC

On the machine running the backend (where you're logged in):

```bash
cd backend
python manage_devices.py add "living room"
```

Copy the printed token. (You can also mint/list/revoke from the app under
**Settings → Satellites**, or `python manage_devices.py list` / `revoke <id>`.)

### 2. Configure the satellite

```bash
cp config.sample config
# edit config: set JARVIS_URL and paste JARVIS_DEVICE_TOKEN
```

`JARVIS_URL` is `wss://jarvis.m4tthew.org` over the public tunnel, or
`ws://<pc-ip>:8000` on the same LAN for testing.

### 3. Install and run

```bash
pip install -r requirements.txt
python satellite.py
```

On a Raspberry Pi / Debian, `sounddevice` needs PortAudio first:

```bash
sudo apt install libportaudio2
```

Then say **"hey jarvis"** followed by your request.

## Notes

- **One mic source at a time.** The backend's wake-word model is process-global,
  so don't run the satellite at the same time as the PC's native local ear
  (`LOCAL_VOICE_ENABLED`) or a browser always-listen session pointed at the same
  backend — they'd corrupt each other's detection.
- If replies retrigger the wake word, raise `PLAYBACK_TAIL_SECONDS` in
  `satellite.py`.
- Rotating the Jarvis password (Settings → secure credentials) invalidates all
  device tokens — re-mint after a rotation.
