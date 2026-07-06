# Live Verification + Wake Word Tuning Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Confirm Phases 9 (reminders), 10 (wake word), and 12 (HUD + tool badges) work correctly in a real browser, then tune the wake-word silence/threshold constants based on live results.

**Architecture:** This is mostly verification, not new code. Phases 9, 10, and 12 were built and type-checked but never visually confirmed in a live browser. Phase 10 (always-listening wake word) explicitly requires at least one round of constant tuning after a real mic test — the constants in `main.py`/`voice.py` were calibrated against synthetic TTS audio only. Any constant adjustments are small, targeted edits to two files.

**Tech Stack:** FastAPI backend (`uvicorn`), Next.js frontend (`npm run dev`), Ollama (`llama3.1:8b`), openwakeword, faster-whisper, piper-tts.

---

## Files

- **Read/tune only:** `backend/voice.py:29` (`WAKEWORD_THRESHOLD = 0.6`)
- **Read/tune only:** `backend/main.py:24-26` (`_SILENCE_RMS_THRESHOLD`, `_SILENCE_FRAMES_TO_STOP`, `_MAX_COMMAND_FRAMES`)
- **No other files change** — if something looks broken, diagnose before editing.

---

### Task 1: Start the backend and frontend

**Files:** none modified

- [ ] **Step 1: Verify no servers are already running**

```powershell
netstat -ano | findstr ":8000 :3000"
```

Expected: no output (ports free). If you see PIDs, either reuse the existing session or kill those processes before starting new ones.

- [ ] **Step 2: Start the backend**

```powershell
cd C:\Users\dudle\Projects\jarvis\backend
.venv\Scripts\activate
uvicorn main:app --reload
```

Expected last line: `Application startup complete.`

Watch for `WARNING: JWT_SECRET is still the default` — that's normal for local dev, not an error.

- [ ] **Step 3: Start the frontend (new terminal)**

```powershell
cd C:\Users\dudle\Projects\jarvis\frontend
npm run dev
```

Expected: `✓ Ready in ...ms` and `Local: http://localhost:3000`

If you see `Error: ENOENT ... .next`: the cache is stale. Run `Remove-Item -Recurse -Force .next` then `npm run dev` again.

---

### Task 2: Verify Phase 12 — HUD theme + tool-use badges

**Files:** none modified (this is visual confirmation only)

- [ ] **Step 1: Log in and check the HUD theme**

Open `http://localhost:3000`. You should see the login page — not plain gray/white, but dark (`#030712` background) with subtle scanlines, a glowing cyan title, and a `clip-path`-notched panel. Log in with the credentials in `.env` (`JARVIS_USERNAME` / `JARVIS_PASSWORD`).

Expected on the chat screen:
- Header reads "JARVIS" in Orbitron font with a cyan glow
- Body text is in Share Tech Mono
- "Awaiting input, sir." placeholder in the empty message area
- Voice console row visible below the messages area (mic icon, ear icon, status dot)

- [ ] **Step 2: Trigger a tool call and check the badge**

Type: `search for today's AI news` and send.

Expected response: a Jarvis reply bubble below the text with a small `⚙ web_search` badge and a timestamp (e.g. `04:32 PM`).

If the local Ollama model (llama3.1:8b) doesn't call the tool and just replies in text (the Known Issue from HANDOFF), retry the send or rephrase. The Known Issue is the model, not the badge system — if you see a tool badge at all, the feature is working.

If chat never returns a reply at all (the "I wasn't able to complete that" fallback), the model looped without producing text — this is also the Known Issue. Test the badge by temporarily using a direct curl to inject a fake tool_used response, or just accept the type-check as the confidence signal and move on.

- [ ] **Step 3: Check timestamps on both message types**

Send any message (e.g. `hello`). The user bubble (right, cyan) and the Jarvis reply bubble (left, dark) should each show a `HH:MM AM/PM` timestamp beneath them.

- [ ] **Step 4: Commit if no fixes were needed**

```bash
git add -A
git commit -m "verify: Phase 12 HUD theme and tool badges confirmed in browser"
```

If you had to fix something: commit the fix instead with a descriptive message.

---

### Task 3: Verify Phase 9 — reminders + browser notifications

**Files:** none modified

- [ ] **Step 1: Grant notification permission**

The first time you load the chat page, the browser asks for notification permission. Click **Allow**. If you missed it, go to the browser address bar → the lock/info icon → Site settings → Notifications → Allow.

- [ ] **Step 2: Create a reminder via chat**

Send: `remind me in 1 minute to check the reminders feature`

Expected: Jarvis confirms the reminder (something like "Reminder set for [time], sir."). If the model calls `create_reminder` you'll see a `⚙ create_reminder` badge.

If the model doesn't call `create_reminder` (Known Issue), create it directly via curl to bypass the LLM:

```powershell
$token = (Invoke-WebRequest -Uri "http://localhost:8000/auth/login" -Method POST -ContentType "application/json" -Body '{"username":"admin","password":"changeme"}' | ConvertFrom-Json).access_token

$fireAt = (Get-Date).AddMinutes(1).ToString("yyyy-MM-ddTHH:mm:ss")
Invoke-WebRequest -Uri "http://localhost:8000/chat" -Method POST -ContentType "application/json" -Headers @{Authorization="Bearer $token"} -Body "{`"message`":`"create_reminder test — fire at $fireAt`",`"session_id`":null}"
```

Or more directly, use the existing direct-tool-test pattern from HANDOFF:

```python
# backend/tmp_test.py — delete after use
import asyncio, sys, os
sys.path.insert(0, ".")
from datetime import datetime, timedelta
from memory import create_reminder
fire_at = (datetime.now() + timedelta(minutes=1)).isoformat()
print(asyncio.run(create_reminder("Reminders feature test", fire_at)))
```

Run: `.venv\Scripts\python.exe tmp_test.py` then delete the file.

- [ ] **Step 3: Wait and observe**

Wait ~1 minute. The frontend polls `GET /reminders/due` every 30 seconds, so the notification should fire within 30s of the reminder's scheduled time (not exactly at it).

Expected:
1. A browser OS-level notification popup: title "Jarvis", body "Reminders feature test" (or whatever you set)
2. A Jarvis message bubble appears in the chat with the same text

- [ ] **Step 4: Confirm no double-delivery**

Wait another 30 seconds (let the next poll cycle pass). The notification should NOT fire again — `get_due_reminders()` marks rows delivered on first return.

- [ ] **Step 5: Commit**

```bash
git commit -m "verify: Phase 9 reminders and browser notifications confirmed"
```

---

### Task 4: Verify Phase 10 — always-listening wake word (live mic)

**Files:** potentially `backend/voice.py` and `backend/main.py` if tuning is needed — see Task 5.

- [ ] **Step 1: Enable Always Listen**

Click the ear icon (right of the mic icon in the voice console). The status dot should turn cyan and animate slowly, and the status text should read `Listening for "hey jarvis"...`

If the WebSocket fails to connect (dot turns red / "Disconnected"), check the backend terminal for errors. Most common cause: `hey_jarvis_v0.1.onnx` not found. Verify it exists at `backend/voice_models/hey_jarvis_v0.1.onnx` — the zip should have extracted it there.

- [ ] **Step 2: Test the wake word**

Say clearly: **"Hey Jarvis, what time is it?"**

Expected sequence:
1. Status dot turns amber + fast-pulse → `Listening...` (wake word detected, now recording command)
2. Dot turns cyan slow-pulse → `Thinking...` (transcribing + sending to LLM)
3. Dot returns to slow-pulse → `Listening for "hey jarvis"...` (back to idle-listen)
4. A Jarvis reply appears in chat **and auto-plays via TTS** (always-listening path auto-speaks, unlike push-to-talk)

Note what actually happened — use the backend logs to diagnose if the expected sequence doesn't occur.

- [ ] **Step 3: Test that non-wake-word speech doesn't trigger**

With Always Listen still on, say some random sentences without "hey jarvis". The dot should stay cyan slow-pulse throughout — no `Listening...` / amber transition.

- [ ] **Step 4: Record results for tuning**

In the backend terminal, look for logged wake-word scores on any mis-triggers or missed detections. Note:
- Did it false-trigger on non-wake speech? → threshold needs to go **up**
- Did it miss a clear "hey jarvis"? → threshold needs to go **down**
- Did it cut off your command mid-sentence? → `_SILENCE_FRAMES_TO_STOP` needs to go **up**
- Did it keep recording too long after you stopped? → `_SILENCE_FRAMES_TO_STOP` needs to go **down**

If everything worked well on the first try, skip Task 5.

---

### Task 5: Tune wake word constants (only if Task 4 revealed problems)

**Files:**
- Modify: `backend/voice.py:29`
- Modify: `backend/main.py:24-26`

Current values:
```python
# backend/voice.py:29
WAKEWORD_THRESHOLD = 0.6

# backend/main.py:24-26
_SILENCE_RMS_THRESHOLD = 500
_SILENCE_FRAMES_TO_STOP = 15  # ~1.2s of silence
_MAX_COMMAND_FRAMES = 100     # ~8s safety cap
```

- [ ] **Step 1: Apply adjustments based on Task 4 results**

**If false-triggering on non-wake speech** (threshold too low):
```python
# backend/voice.py:29
WAKEWORD_THRESHOLD = 0.75  # raise by 0.05–0.1 increments
```

**If missing clear "hey jarvis" utterances** (threshold too high):
```python
# backend/voice.py:29
WAKEWORD_THRESHOLD = 0.5  # lower by 0.05–0.1 increments
```

**If command cuts off mid-sentence** (silence detection too eager):
```python
# backend/main.py:24-26
_SILENCE_RMS_THRESHOLD = 500   # leave — this is the RMS energy level
_SILENCE_FRAMES_TO_STOP = 20   # ~1.6s; raise to give more buffer
```

**If command keeps recording long after you finished speaking** (too slow to stop):
```python
# backend/main.py:24-26
_SILENCE_RMS_THRESHOLD = 600   # raise — less ambient noise counts as "silence"
_SILENCE_FRAMES_TO_STOP = 12   # ~1.0s; lower for snappier cutoff
```

Only change one variable at a time. The backend hot-reloads (`--reload`), so changes take effect immediately — no restart needed.

- [ ] **Step 2: Repeat Task 4's test**

Say "Hey Jarvis, what time is it?" again. Observe behaviour. Repeat Step 1 if still off.

- [ ] **Step 3: Run type check to confirm no regressions**

```powershell
cd C:\Users\dudle\Projects\jarvis\frontend
npx tsc --noEmit
```

Expected: no errors.

- [ ] **Step 4: Commit the tuned constants**

```bash
git add backend/voice.py backend/main.py
git commit -m "tune: adjust wake word threshold and silence detection constants after live test"
```

---

## After This Plan

Once all three verifications pass, the project state will be:

| Phase | Status |
|---|---|
| 9 — Reminders | Verified live |
| 10 — Wake word | Verified live + tuned |
| 12 — HUD + badges | Verified live |

**Remaining open items (each needs a decision before work can start):**

- **Phase 5 (remote access):** Needs a pick between Tailscale (private mesh, per-device install) vs. Cloudflare Tunnel (one URL, no client app, JWT is sole gate). See HANDOFF.md §Phase 5 for the full trade-off discussion.
- **Phase 11 (custom wake word):** "Jarvis" without "hey" — needs synthetic speech generation + classifier training from scratch. A genuine separate multi-day effort, not a weekend task.
- **Phase 2 continuation (ProtonMail):** Needs ProtonMail Bridge running on a paid Proton plan. No code work until then.
- **Model upgrade:** Switching `LLM_PROVIDER` to `claude` (+ `ANTHROPIC_API_KEY` in `.env`) would immediately fix the Known Issue of `llama3.1:8b` over-calling tools with 16 registered. Zero code changes — just an env var swap.
