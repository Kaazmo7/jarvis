# Running Jarvis Lite

Jarvis Lite uses NVIDIA NIM for replies and saves conversations on your
device. Each request sends your new message and recent messages from the
selected conversation to NVIDIA.

## Getting started

For Windows 10 or 11 (64-bit). Setup takes about five minutes.

1. **Download** `Jarvis-Lite-Setup-<version>.exe` from the
   [latest Jarvis Lite release](https://github.com/Kaazmo7/jarvis-lite-releases/releases/latest).
   No GitHub account is needed.
2. **Run the installer.** It isn't code-signed, so Windows may show
   "Windows protected your PC". Choose **More info**, then **Run anyway**. The
   app installs for your account only and opens when it finishes.
3. **Add an NVIDIA API key.** Jarvis answers with NVIDIA's hosted models.
   Create a free key in the [NVIDIA model catalog](https://build.nvidia.com/)
   (sign in, open any model, choose **Get API Key**). In Jarvis Lite, choose
   **Paste your key** in the setup guide, paste it, and choose **Save key**.
   The key is kept in Windows Credential Manager on your PC.
4. **Turn on plugins** under **Plugins** in the sidebar. All are optional:
   - **Hey Jarvis**: say "Hey Jarvis", then your request. Jarvis chimes,
     records until you stop talking, transcribes on your PC, sends, and reads
     the answer aloud. Then it listens for a few seconds, so you can ask a
     follow-up without "Hey Jarvis". Say "thanks" or stay quiet to finish. To
     cut an answer off, say "Hey Jarvis" again or press **Esc**. While
     it is on, Jarvis stays in the tray when you close the window and starts
     when you sign in to Windows. The bar above the message box shows that it
     hears you.
   - **Voice**: a push-to-talk microphone button in the message box.
   - **Computer Use**: Jarvis can work in Windows apps and save files you ask
     for (briefs, Excel charts). You approve each task first.
   - **Google Workspace**: Gmail and Calendar. The Google sign-in is in
     testing mode, so the owner has to add your Google account as a test user
     before you can connect.
5. **Optional: pick a model.** Jarvis uses Nemotron 3 Ultra unless you
   choose another model from the model name under the message box. To use a
   model that isn't in that list, such as one NVIDIA just released, add its ID
   in **Settings → Connections → Your models**.
6. **Try it.** Ask a question, attach a file with **+**, or say "Hey Jarvis".

Chats, notes and settings stay on your PC in `%USERPROFILE%\.jarvis-lite`.
Each message and the recent messages of that chat go to NVIDIA. Speech is
transcribed on your PC; the wake word is detected on your PC.

Jarvis Lite updates itself from 0.14.0 on. When it starts, and twice a day
while it runs in the tray, it checks for a newer release. It asks before it
downloads anything and again before it restarts. If you choose **Later** after
the download, the update installs the next time you quit. Your chats and
settings are kept. Versions before 0.14.0 can't update themselves: install
0.14.0 once by hand.

## Windows desktop application

To build the 64-bit Windows installer from this repository, use Python 3.12
and Node.js 22 or later. Run this from the repository root.

```powershell
powershell -ExecutionPolicy Bypass -File .\desktop-lite\build-installer.ps1
```

The installer is in `desktop-lite/dist/`. You can also open
`desktop-lite/dist/win-unpacked/Jarvis Lite.exe` while it is beside the
other files in that folder. The desktop build includes chat, history,
settings, and the bundled plugins, including local Whisper and the Kokoro
voice for read-aloud replies. The Windows voice is used if Kokoro can't load.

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
Under **Connections**, paste your NVIDIA key and select **Save key**. Lite uses the
key for the next message and keeps it in your operating system’s credential
store. To replace a saved key, enter a new one in the same field.

## Sidebar and plugins

Use the button beside the Jarvis Lite wordmark to collapse or expand the
sidebar. Desktop Lite remembers your choice. On small screens, open the
sidebar from the top left. Choose **Search chats** to filter saved titles.

On a new chat, choose a prompt such as **Learn** or **Write** to start an
editable draft. Select the model name in the composer to search NVIDIA chat
models or enter another NVIDIA model ID. The choice applies to your next
message, including in an existing chat, and is saved on this device.

Open **Plugins** to enable **Notes**, **Prompt Templates**, **Voice**, **Computer Use**, or **Google Workspace**.
Plugins start off. Notes and templates are stored on your device and kept
when you disable the plugin.

### Work with a folder

Select **+ → Add folder** in the composer. Search by filename or path,
select a file, and preview the text before choosing **Attach**. Select the
folder name beside **+** to browse it again. For a single file, choose
**+ → Add file**.
The picker supports PDF, Word (.docx), Excel (.xlsx), and PowerPoint (.pptx)
documents up to 10 MB. It also supports text, Markdown, CSV, JSON, and common
source files up to 256 KB. Previews show up to 24,000 characters. Scanned PDFs
need a text layer.

The selected folder is available for the current app session.
**+ → Remove folder** clears the folder and any attachment from it.
Jarvis reads the selected file locally. Sending your message shares the previewed
text and relative filename with NVIDIA for that turn. Jarvis keeps the attachment
itself out of conversation history. Replies can quote the file.

### Reuse prompts in chat

Choose **+ → Prompt templates** to insert a saved prompt or save your current
draft as a reusable template. The first save can enable Prompt Templates.

### Look up a note in chat

Enable **Notes** and save a note. In the composer, press **+** or type `@`,
then choose **@Notes**.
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

## Talk to Jarvis

Enable **Voice** in **Plugins**. In chat, press the microphone to record and
press it again to stop. Local Whisper puts the transcript in your draft so
you can edit it before sending. Only the text you send goes to NVIDIA.

On Windows, turn on **Read replies aloud** in the Voice plugin to hear replies
to dictated messages. Use the stop button beside the microphone to end playback.
The Windows installer bundles the Whisper base model. When running from source,
install `lite/requirements-voice.txt` separately. The first recording from source may
download the model.

## Research in chat

Jarvis can search public webpages and read public HTML, text, and text-based
PDFs when a task needs outside facts. It can answer directly when the chat or
an attached file already has what it needs. Say “look this up” to request
research or “use only the attached file” to keep web access off for that turn.

Researched answers show the pages Jarvis actually opened under **Sources opened**.
Jarvis checks sourced answers against those pages before posting. Public
queries go to the search service, and selected excerpts go to the chat model.
Search uses the public DuckDuckGo results page by default. If that page limits
automated lookups, Jarvis can still read a public link you provide. An optional
Brave Search API key selects Brave instead.

## Start a Windows computer task

Enable **Computer Use** in **Plugins**, then return to your chat and select
**+ → Use computer**. Describe your task, submit it for review, and select
**Approve and start**. The composer shows progress and offers **Stop task**.
With a model that supports tools, you can also describe what you want in normal
chat. Jarvis can suggest Computer Use and will wait for your approval.
Choose **+ → Add file** or **Add folder** to include a file preview in the task.
The result appears in the conversation.

For a simple launch, type “Can you open Excel for me?” directly in chat and
approve the request. The same shortcut works for File Explorer, Notepad, and
Calculator. Simple launches run locally and work without a model connection.

Jarvis can inspect visible text across open Windows apps and switch between
their windows. It can also launch File Explorer, Notepad, or Calculator,
click supported File Explorer navigation and Calculator buttons, and type into
Notepad drafts it starts. Jarvis checks each result before taking the next step
and reports partial or blocked work in the conversation. It can create an
editable workbook with a bar, line, or pie chart and open it in Excel. It can
also save a written brief. Jarvis reopens the saved file to check its contents
against your request and any available evidence. It can revise the output if
the checks find a problem. The composer shows downloads by filename and the
result includes each full path. New files go into the operating system's
temporary folder by default. Ask Jarvis to save a file to keep it in
`%LOCALAPPDATA%\Jarvis Lite\Saved Files`. Existing names get a numbered suffix.
Interactive controls depend on the app and Windows version.

Jarvis pauses to show the exact Gmail message, file, or Windows app color
mode before taking the action. Sending requires a connected Google Workspace
account. Approved file removals move a regular file from your user folder to
the displayed Jarvis recovery folder. You can decline any action and stop
the task. If an approved action has already started, stopping prevents
additional steps.

Visible window titles and supported text may be sent to NVIDIA during
the task. Use a model that supports function tools.

## Chat preferences

Open **Workspace settings** at the bottom of the sidebar, then **Preferences**,
to choose a theme or change how Enter and the microphone behave in the
composer. These preferences are saved in your
browser. The NVIDIA section shows the model and where the current key is
configured. A key saved in Settings takes priority over `NVIDIA_API_KEY`
supplied as an environment variable or in the project’s `.env`.

## Server settings

| Setting | Default | Purpose |
| --- | --- | --- |
| `NVIDIA_API_KEY` | Empty | Fallback when Settings has no saved key |
| `JARVIS_LITE_MODEL` | `nvidia/nemotron-3-ultra-550b-a55b` | Model used when **Use app default** is selected |
| `JARVIS_LITE_HOME` | `~/.jarvis-lite` | Location of `history.sqlite3` |
| `JARVIS_LITE_PORT` | `8001` | HTTP port on the loopback interface |
| `JARVIS_LITE_VOICE` | `false` | Initial Voice plugin state when no preference has been saved |
| `JARVIS_LITE_BRAVE_SEARCH_KEY` | Empty | Optional key for the Brave Search API |

Lite is intended for use under your own OS account. Close the desktop window
to stop its service. When running Lite from source, keep the server on its
loopback interface and stop it with Ctrl+C.

## Tests

Run `python -m unittest discover -s lite/tests` from the repository root
using the Lite environment. The tests use temporary history and a simulated
NVIDIA response.
