import json
import os

import litellm

import memory
from config import Settings, get_settings

_BASE_SYSTEM_PROMPT = (
    "You are Jarvis, a personal AI assistant. You are direct, efficient, and capable. "
    "You help with research, communication, computer tasks, and remembering things about your user. "
    "Be concise unless the user asks for depth. "
    "Do not call any tool unless the user's message actually requires one — for greetings, "
    "opinions, or anything you can answer directly, just reply with text. "
    "Call web_search when you need current information or the user asks you to look something up. "
    "When the user tells you something worth remembering, call save_fact. "
    "When asked to forget something, call forget_fact. "
    "Use list_inbox and read_email to check email. To send an email, first call draft_email, "
    "then call send_email with the returned draft id — never skip the draft step."
)

_PROVIDER_MODELS: dict[str, str] = {
    "claude": "claude-sonnet-4-6",
    "openai": "gpt-4o",
    "gemini": "gemini/gemini-1.5-pro",
}

_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "Search the web for current information, news, or facts.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "The search query"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_fact",
            "description": "Persist a fact about the user for future conversations.",
            "parameters": {
                "type": "object",
                "properties": {
                    "key": {"type": "string", "description": "Short snake_case identifier, e.g. 'user_name'"},
                    "value": {"type": "string", "description": "The value to remember"},
                },
                "required": ["key", "value"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "forget_fact",
            "description": "Remove a previously saved fact.",
            "parameters": {
                "type": "object",
                "properties": {
                    "key": {"type": "string", "description": "The fact key to delete"},
                },
                "required": ["key"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_inbox",
            "description": "List recent emails in the inbox.",
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "description": "Number of emails to list (default 10)"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_email",
            "description": "Read the full content of one email by its id (from list_inbox).",
            "parameters": {
                "type": "object",
                "properties": {
                    "email_id": {"type": "string", "description": "The email id from list_inbox"},
                },
                "required": ["email_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "draft_email",
            "description": "Create an email draft. Does not send it — call send_email with the returned draft id to actually send.",
            "parameters": {
                "type": "object",
                "properties": {
                    "to": {"type": "string", "description": "Recipient email address"},
                    "subject": {"type": "string", "description": "Email subject"},
                    "body": {"type": "string", "description": "Email body text"},
                },
                "required": ["to", "subject", "body"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "send_email",
            "description": "Send a previously created draft by its draft id.",
            "parameters": {
                "type": "object",
                "properties": {
                    "draft_id": {"type": "string", "description": "The draft id returned by draft_email"},
                },
                "required": ["draft_id"],
            },
        },
    },
]


def setup_llm(settings: Settings) -> None:
    if settings.anthropic_api_key:
        os.environ["ANTHROPIC_API_KEY"] = settings.anthropic_api_key
    if settings.openai_api_key:
        os.environ["OPENAI_API_KEY"] = settings.openai_api_key
    if settings.google_api_key:
        os.environ["GEMINI_API_KEY"] = settings.google_api_key


def _resolve_model(settings: Settings) -> str:
    if settings.llm_provider == "ollama":
        return f"ollama/{settings.ollama_model}"
    return _PROVIDER_MODELS.get(settings.llm_provider, "claude-sonnet-4-6")


async def _run_tool(name: str, args: dict) -> str:
    try:
        if name == "save_fact":
            await memory.save_fact(args["key"], args["value"])
            return f"Saved: {args['key']} = {args['value']}"
        if name == "forget_fact":
            await memory.forget_fact(args["key"])
            return f"Forgotten: {args['key']}"
        from tools import TOOLS
        if name in TOOLS:
            return await TOOLS[name](**args)
        return f"Unknown tool: {name}"
    except Exception as e:
        # Feed the failure back to the model as a tool result rather than
        # crashing the request — a bad argument shouldn't 502 the whole chat.
        return f"Error calling {name}: {e}"


async def _build_system_prompt() -> str:
    facts = await memory.get_facts()
    if not facts:
        return _BASE_SYSTEM_PROMPT
    facts_block = "\n".join(f"- {k}: {v}" for k, v in facts.items())
    return f"{_BASE_SYSTEM_PROMPT}\n\nWhat you know about the user:\n{facts_block}"


async def chat(message: str, session_id: str) -> str:
    settings = get_settings()

    system = await _build_system_prompt()
    history = await memory.get_history(session_id)

    messages = [{"role": "system", "content": system}, *history, {"role": "user", "content": message}]
    await memory.save_message(session_id, "user", message)

    kwargs: dict = {
        "model": _resolve_model(settings),
        "messages": messages,
        "tools": _TOOLS,
        "tool_choice": "auto",
    }
    if settings.llm_provider == "ollama":
        kwargs["api_base"] = settings.ollama_base_url

    # Tool call loop — max 3 rounds to handle chained calls
    for _ in range(3):
        response = await litellm.acompletion(**kwargs)
        msg = response.choices[0].message

        if not msg.tool_calls:
            break

        kwargs["messages"].append(msg)
        for tc in msg.tool_calls:
            result = await _run_tool(tc.function.name, json.loads(tc.function.arguments))
            kwargs["messages"].append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": result,
            })
    else:
        # Loop exhausted without a final text reply. Forcing another completion
        # risks the model hallucinating garbage from the tool-call-laden history,
        # so fail cleanly instead.
        reply = "I wasn't able to complete that — could you try rephrasing?"
        await memory.save_message(session_id, "assistant", reply)
        return reply

    reply = msg.content or ""
    await memory.save_message(session_id, "assistant", reply)
    return reply
