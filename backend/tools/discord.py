import httpx

from config import get_settings

_API_BASE = "https://discord.com/api/v10"
_TIMEOUT_SECONDS = 10
_MAX_MESSAGE_CHARS = 2000  # Discord's hard limit per message

_NOT_CONFIGURED = (
    "Discord is not configured. Create a bot at https://discord.com/developers/applications "
    "and set DISCORD_BOT_TOKEN in the Settings tab (or .env)."
)


async def discord_send(message: str, channel_id: str = "") -> str:
    settings = get_settings()
    if not settings.discord_bot_token:
        return _NOT_CONFIGURED
    channel_id = channel_id or settings.discord_default_channel_id
    if not channel_id:
        return "No channel given and no DISCORD_DEFAULT_CHANNEL_ID configured — pass a channel_id."
    if len(message) > _MAX_MESSAGE_CHARS:
        return (
            f"Message is {len(message)} characters; Discord's limit is {_MAX_MESSAGE_CHARS}. "
            "Shorten it and try again."
        )
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            resp = await client.post(
                f"{_API_BASE}/channels/{channel_id}/messages",
                headers={"Authorization": f"Bot {settings.discord_bot_token}"},
                json={"content": message},
            )
        resp.raise_for_status()
    except httpx.HTTPError as e:
        return f"Discord error: {e}"
    return f"Message sent to Discord channel {channel_id}."
