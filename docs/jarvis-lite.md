# Running Jarvis Lite

Jarvis Lite uses NVIDIA NIM for replies and saves conversations on your
device. Each request sends your new message and recent messages from the
selected conversation to NVIDIA.

## Windows desktop application

Run **Jarvis Lite Setup** and open **Jarvis Lite** from the Start menu.
The installer includes the app and its local service. Get a key from the
[NVIDIA model catalog](https://build.nvidia.com/), then open **Settings**,
paste it under **NVIDIA NIM**, and choose **Save key**.

To build the 64-bit Windows installer from this repository, use Python 3.12
and Node.js 22 or later. Run this from the repository root.

```powershell
powershell -ExecutionPolicy Bypass -File .\desktop-lite\build-installer.ps1
```

The installer is in `desktop-lite/dist/`. You can also open
`desktop-lite/dist/win-unpacked/Jarvis Lite.exe` while it is beside the
other files in that folder. The desktop build includes chat, history,
settings, and the bundled plugins. Push-to-talk is available when running
Lite from source with its optional speech dependencies.

## Run Lite from source

From PowerShell in the repository root, run these commands.

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r lite\requirements.txt
.venv\Scripts\python.exe -m lite
```

If you already have the Full Jarvis development environment, you can launch
with `backend\.venv\Scripts\python.exe -m lite` from the same directory.

On macOS and Linux, run `python3 -m venv .venv`, then use `.venv/bin/python`
for the install and launch commands.

Open [Jarvis Lite Settings](http://127.0.0.1:8001/#settings) in a browser.
Under **NVIDIA NIM**, paste your key and select **Save key**. Lite uses the
key for the next message and keeps it in your operating system’s credential
store. To replace a saved key, enter a new one in the same field.

## Sidebar and plugins

Use the sidebar button next to the chat title to collapse or reopen the
sidebar. Desktop Lite remembers your choice.

Open **Plugins** to enable **Notes** or **Prompt Templates**. Both start off.
After enabling a plugin, open it to save and edit entries. **Use in chat**
adds that entry to the current draft so you can review it before sending.
Disabling a plugin keeps its saved entries on this device.

## Enable push-to-talk

Install `faster-whisper>=1.1` in the environment that runs Lite and set
`JARVIS_LITE_VOICE=true` in `.env`. Restart Lite, press the microphone button
to record, and press it again to stop. The transcript goes into the composer,
where you can edit it before sending. Audio is processed on your device. The
first transcription may download the Whisper base model.

## Chat preferences

Open **Settings** in the sidebar to choose a theme or change how Enter and
the microphone behave in the composer. These preferences are saved in your
browser. The NVIDIA section shows the model and where the current key is
configured. A key saved in Settings takes priority over `NVIDIA_API_KEY`
supplied as an environment variable or in the project’s `.env`.

## Server settings

| Setting | Default | Purpose |
| --- | --- | --- |
| `NVIDIA_API_KEY` | Empty | Fallback when Settings has no saved key |
| `JARVIS_LITE_MODEL` | `google/gemma-4-31b-it` | One model served through NVIDIA NIM |
| `JARVIS_LITE_HOME` | `~/.jarvis-lite` | Location of `history.sqlite3` |
| `JARVIS_LITE_PORT` | `8001` | HTTP port on the loopback interface |
| `JARVIS_LITE_VOICE` | `false` | Enable the optional local transcription route |

Lite is intended for use under your own OS account. Close the desktop window
to stop its service. When running Lite from source, keep the server on its
loopback interface and stop it with Ctrl+C.

## Tests

Run `python -m unittest discover -s lite/tests` from the repository root
using the Lite environment. The tests use temporary history and a simulated
NVIDIA response.
