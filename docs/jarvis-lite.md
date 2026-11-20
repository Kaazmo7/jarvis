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

Open **Plugins** to enable **Notes**, **Prompt Templates**, or **Google Workspace**.
Plugins start off. Notes and templates are stored on your device and kept
when you disable the plugin.

### Look up a note in chat

Enable **Notes** and save a note. In the composer, type `@` and choose **Notes**.
Search by title, select a match, and read the preview. Attach the note if you
want to include it, then send your question. You can remove the attachment
before sending. The lookup and preview happen on your device. Sending the
message shares the approved note with NVIDIA for that reply. The note itself
is kept out of the saved chat and later requests. The reply can quote the note
and is saved and used in follow-up messages like other replies.

### Connect Gmail and Google Calendar

In a build with Google sign-in configured, open **Plugins**, enable
**Google Workspace**, and choose **Connect Google**. Pick your Google account
and approve access in your browser, then return to Jarvis Lite. Each person
connects their own account on their own device.

Open an inbox message to read it, or compose a message or reply. On your primary
calendar, create an event or edit a one-time event you organize without guests. Use **Review** to
see the exact recipient, subject, and message, or the calendar change. The
preview requires a separate confirmation before Jarvis calls Google to send
the email or save the event.

#### Ask Jarvis about your email and calendar

While Google Workspace is enabled and connected, Jarvis can search your Gmail
and primary calendar by itself when a question needs it, such as "what's my
latest email?" or "what's on my calendar this week?". It uses read-only
searches of up to five emails or events. The results go to NVIDIA for that
reply only and are not saved in the chat. A note under the reply names what
Jarvis checked. To stop automatic lookups, disable the plugin or disconnect.

Ask Jarvis to write an email or add an event and it prepares a draft, then
opens the same **Review** dialog the Plugins panel uses. Nothing is sent or
saved until you confirm there. Use **Back to editing** to change the draft. The
confirmation is never shared with NVIDIA, so the model cannot send anything by
itself. A draft stays confirmable for 10 minutes.

To share one specific email or event instead, type `@Gmail` or `@Calendar` in
the composer, preview the item, and attach it, as with `@Notes`.

Use **Disconnect** to remove the account connection. Jarvis Lite stores
your connection credentials in your operating system’s credential store and
asks Google to revoke its access when you disconnect.

#### Configure a private Windows build

The person who makes the installer registers one Google **Desktop app** OAuth
client in a dedicated Cloud project. Enable the [Gmail API](https://console.cloud.google.com/apis/library/gmail.googleapis.com)
and [Google Calendar API](https://console.cloud.google.com/apis/library/calendar-json.googleapis.com)
there. In Google Auth Platform, configure Gmail `gmail.readonly` and
`gmail.send`, and Calendar `calendar.events.owned`. Google **External** in
**Testing** lets you name the test accounts. Test authorizations expire after
seven days. **In production** supports longer-lived sign-in for a limited
audience and can show an unverified-app notice. [Google Desktop OAuth](https://developers.google.com/identity/protocols/oauth2/native-app)
· [Audience settings](https://support.google.com/cloud/answer/15549945)
· [Limited-audience exemption](https://support.google.com/cloud/answer/13464323)

Use the Desktop app's client ID when making the installer. The installer
includes the ID. Account tokens are created separately when each user connects.

Google's token endpoint also requires the Desktop app's client secret, which
Google does not treat as confidential for installed apps.

```powershell
powershell -ExecutionPolicy Bypass -File .\desktop-lite\build-installer.ps1 -GoogleClientId '<client ID>' -GoogleClientSecret '<client secret>'
```

For source development, set `JARVIS_LITE_GOOGLE_CLIENT_ID` and `JARVIS_LITE_GOOGLE_CLIENT_SECRET` in your environment
or local `.env`. A build made without a Google client ID shows Google sign-in
as unavailable.

### Add a bundled plugin

For a plugin that stores text, copy the `templates` folder under
`lite/plugin_packages/` and give it a unique folder name and manifest `id`.
Set the name, description, and entry labels in `manifest.json`. Restart Lite
from source to see the plugin in the catalog. The existing editor and storage
work for entries plugins. Launcher builds include each bundled manifest, so
rebuild the Windows installer to distribute the new plugin.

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
