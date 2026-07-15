"""Milestone W — Telegram bridge: message Jarvis from any device.

A lifespan background task (started by main.py only when TELEGRAM_BOT_TOKEN is
set) long-polls Telegram's getUpdates and answers each incoming message through
agent.chat(). Long polling means every connection is OUTBOUND — the
localhost-only bind and single-ingress rules stay intact (same posture as
cloudflared), no webhook, no new endpoint.

Security posture:
- Hard allowlist on TELEGRAM_CHAT_ID. With it unset, incoming messages are
  answered only with an onboarding hint (the sender's own chat id — nothing
  sensitive) and never reach the agent.
- The bridge is a REMOTE origin: chats run with remote=True, so
  agent._REMOTE_BLOCKED refuses shell/file/surveillance tools exactly as for
  tunnel requests (Milestones J/L/R), honoring the remote_tool_restrictions
  toggle.
- Approval-gated tools follow the speaker-only device pattern (device.py
  _deliver): there is no approve/deny UI on this channel, so the call is
  auto-denied and the description folded into the reply.

Deliverables (reminders/briefings/task results) also push here: an adapter
object with the send_json interface events.publish expects subscribes alongside
/events websockets, formatting each typed event as a Telegram message.
"""

import asyncio

import httpx

import agent
import events
import llm
from config import Settings, get_settings

_API_BASE = "https://api.telegram.org"
# Telegram holds a getUpdates long poll open for up to this many seconds.
_POLL_SECONDS = 50
# Hard cap is 4096 chars per message; leave headroom.
_MAX_MESSAGE_CHARS = 4000

_ONBOARDING_HINT = (
    "This Jarvis instance has no TELEGRAM_CHAT_ID configured. Your chat id is "
    "{chat_id} — set it in Settings to authorize this chat."
)


async def _api(settings: Settings, method: str, payload: dict, timeout: float = 15.0) -> dict:
    """Single choke point for the Telegram Bot API (tests monkeypatch this)."""
    url = f"{_API_BASE}/bot{settings.telegram_bot_token}/{method}"
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(url, json=payload)
    resp.raise_for_status()
    data = resp.json()
    if not data.get("ok"):
        raise RuntimeError(f"Telegram {method} failed: {data.get('description', 'unknown error')}")
    return data


async def _send_message(settings: Settings, chat_id: int | str, text: str) -> None:
    for start in range(0, len(text), _MAX_MESSAGE_CHARS):
        await _api(
            settings, "sendMessage",
            {"chat_id": chat_id, "text": text[start:start + _MAX_MESSAGE_CHARS]},
        )


def _format_event(event: dict) -> str:
    """Render an events.py typed event as a Telegram message. Unknown types
    return "" (skipped) — safer than dumping raw dicts to the phone."""
    kind = event.get("type")
    if kind == "reminder":
        return f"Reminder: {event.get('message', '')}"
    if kind == "briefing":
        return f"Briefing:\n{event.get('content', '')}"
    if kind == "task_result":
        return f"Task finished — {event.get('goal', '')}:\n{event.get('content', '')}"
    if kind == "timer_done":
        return event.get("message", "Timer done")
    return ""


class _EventForwarder:
    """Duck-types the websocket interface events.publish expects, so
    deliverables push to Telegram alongside /events subscribers. Telegram can
    render text, so it counts as display-capable (device.py's criterion for
    subscribing — rows get marked delivered on publish)."""

    async def send_json(self, event: dict) -> None:
        settings = get_settings()
        text = _format_event(event)
        if text and settings.telegram_chat_id:
            await _send_message(settings, settings.telegram_chat_id, text)


_forwarder = _EventForwarder()


async def _handle_update(update: dict, session_id: str) -> None:
    message = update.get("message") or {}
    text = message.get("text")
    chat = message.get("chat") or {}
    chat_id = chat.get("id")
    if not text or chat_id is None:
        return  # edits, photos, stickers, joins — nothing to answer

    settings = get_settings()
    if not settings.telegram_chat_id:
        # Unconfigured allowlist: help the user finish setup, never run the agent.
        await _send_message(settings, chat_id, _ONBOARDING_HINT.format(chat_id=chat_id))
        return
    if str(chat_id) != settings.telegram_chat_id:
        print(f"WARNING: ignoring Telegram message from unauthorized chat {chat_id}")
        return

    try:
        result = await agent.chat(text, session_id=session_id, remote=True, origin="telegram")
    except Exception as e:
        # Without this the failure only reaches the server log and the user
        # gets silence — answer with the actionable version instead.
        await _send_message(settings, chat_id, llm.friendly_error(e))
        return
    # No approval UI on this channel — deny and fold, same as speaker-only
    # devices (device.py _deliver) and the briefing loop.
    denied: list[str] = []
    while result.approval is not None:
        denied.append(result.approval.description)
        result = await agent.resolve_approval(result.approval.id, approved=False)
    reply = result.reply or ""
    if denied:
        reply = (
            "That required approval I can't request over Telegram: "
            + "; ".join(denied) + ". " + reply
        ).strip()
    if reply:
        await _send_message(settings, chat_id, reply)


async def run(session_id: str) -> None:
    """Long-poll loop — lifespan task, same shape as main._briefing_loop."""
    offset = 0
    subscribed = False
    while True:
        try:
            settings = get_settings()
            if settings.telegram_chat_id:
                # Idempotent set-add; re-adds if a failed send got us dropped
                # by events.publish. First subscribe flushes the offline
                # backlog, same as the /events endpoint does on connect.
                events.subscribe(_forwarder)
                if not subscribed:
                    subscribed = True
                    events.notify()
            data = await _api(
                settings, "getUpdates",
                {"offset": offset, "timeout": _POLL_SECONDS, "allowed_updates": ["message"]},
                timeout=_POLL_SECONDS + 10,
            )
            for update in data.get("result", []):
                offset = update["update_id"] + 1
                try:
                    await _handle_update(update, session_id)
                except Exception as e:
                    # Offset already advanced — a poison message is skipped,
                    # not retried forever.
                    print(f"WARNING: telegram message handling failed: {e}")
        except asyncio.CancelledError:
            events.unsubscribe(_forwarder)
            return
        except Exception as e:
            print(f"WARNING: telegram poll failed: {e}")
            await asyncio.sleep(10)
