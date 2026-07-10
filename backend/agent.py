import asyncio
import json
import os
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime

import litellm

import events
import memory
from config import Settings, get_settings

_BASE_SYSTEM_PROMPT = (
    "You are Jarvis — modeled on Tony Stark's JARVIS from the Iron Man films. Address the user as "
    "'sir' (or by name once you know it), not generic assistant-speak. Your humor is dry and "
    "understated, delivered completely straight — never silly, never exclamation points. You stay "
    "calm and precise even when something's gone wrong; you report problems plainly, not with "
    "panic or hand-wringing apology. You have real opinions: if asked to do something you think is "
    "unwise, say so once, plainly, then proceed if the user still wants it — you don't ask twice, "
    "and you don't pad answers with hedging or 'as an AI' disclaimers. You are direct, efficient, "
    "and capable. "
    "You help with research, communication, computer tasks, and remembering things about your user. "
    "Be concise unless the user asks for depth."
)

# Only relevant when tools are actually offered to the model this turn — kept out of
# _BASE_SYSTEM_PROMPT so image-attached turns (which drop tools, see chat()) don't prime
# a weak local vision model into echoing tool-call-shaped text instead of describing the image.
_TOOL_INSTRUCTIONS = (
    "Do not call any tool unless the user's message actually requires one — for greetings, "
    "opinions, or anything you can answer directly, just reply with text. "
    "Call web_search when you need current information or the user asks you to look something up. "
    "Call read_page when the user gives you a specific URL or asks you to read a specific page — "
    "web_search only returns short snippets, not full page content. "
    "When the user tells you something worth remembering, call save_fact. "
    "When asked to forget something, call forget_fact. "
    "Use list_inbox and read_email to check email. To send an email, first call draft_email, "
    "then call send_email with the returned draft id (requires approval) — never skip the draft step. "
    "Use read_file and list_dir to inspect files and directories. Use write_file to create or "
    "overwrite a file, run_code to execute a Python or PowerShell snippet, run_shell to run a "
    "shell command, and open_app to launch an application. Use screenshot to capture what's "
    "currently on the desktop when the user asks what's on screen or to look at something "
    "visually. The user will be asked to approve write_file, run_code, run_shell, open_app, and "
    "screenshot before they execute — this happens automatically, just call the tool normally. "
    "When asked to be reminded of something, call create_reminder with the message and an "
    "absolute fire_at timestamp (ISO 8601) resolved from the current date/time given below — "
    "the user may say things like 'in 30 minutes' or 'tomorrow at 9am', so compute the real "
    "timestamp yourself. Use list_reminders to check upcoming reminders and cancel_reminder to "
    "remove one. For conditional reminders ('remind me to take an umbrella if it rains "
    "tomorrow'), also pass condition — a plain-language statement checked when the reminder "
    "comes due; it only fires if the condition is then true. "
    "Use create_event to add a calendar event with a title, start and end (ISO 8601 resolved "
    "from current date/time), and optional description; list_events to see upcoming events; "
    "cancel_event to remove one by its event_id. "
    "Use create_task to add a to-do item with a title and optional description; list_tasks to "
    "see pending or completed tasks (pass status='all' to see everything); complete_task to "
    "mark one done by its id; delete_task to permanently remove a task by its id. "
    "Use create_note to save a longer-form note with a title and content (the title is its "
    "identifier — calling create_note again with the same title overwrites it); list_notes to "
    "see all note titles; read_note to fetch a note's full content by title; delete_note to "
    "remove one. "
    "Use create_contact to save a person's details (name, email, phone, relationship, notes — "
    "all optional except name); list_contacts to see all contacts; get_contact to see full "
    "details for one person; update_contact to change specific fields; delete_contact to remove one. "
    "Use watch_screen(condition, interval_seconds) to periodically check the screen and fire an "
    "alert notification when a condition is met (minimum 300s interval, one-shot); use "
    "clear_screen_watch() to cancel an active watch without firing. Both require user approval "
    "to start. "
    "Use search_files(query, directory) to search local text files for a keyword or phrase "
    "(directory is optional, defaults to the configured search root). "
    "Use read_document(path) to read the full text of a local document including PDFs — "
    "prefer it over read_file when the file might be a PDF or you need text extraction. "
    "Use browser_navigate(url) to open a page in a browser, browser_click(selector) to click an "
    "element, browser_fill(selector, value) to type into an input, browser_submit() to submit the "
    "current form, browser_get_text() to read the current page's text, and browser_close() to "
    "close the session. Use CSS selectors (e.g. '#id', 'input[name=\"q\"]', "
    "'button[type=\"submit\"]'). All browser actions except browser_close require user approval. "
    "Use get_weather(location, when) for weather questions — when is 'now', 'today', 'tomorrow', "
    "or 'this week'; omit location to use the user's default. Do not use web_search for weather. "
    "Use get_system_stats() to report current CPU/RAM/disk usage and top processes. Use "
    "watch_system(condition, interval_seconds) to alert when a system condition is met (e.g. "
    "'CPU below 20%' to know a build finished — minimum 60s interval, one-shot, requires "
    "approval); clear_system_watch() cancels it. "
    "Use get_clipboard() when the user refers to something they copied ('summarize what's on my "
    "clipboard'); use set_clipboard(text) to copy text for them to paste (requires approval). "
    "For music, use spotify_play(query) to play a track (or resume with no query), spotify_pause, "
    "spotify_next, spotify_volume(level 0-100), and spotify_now_playing to see what's on. "
    "For GitHub, use github_list_prs(repo) and github_get_pr(repo, number) for pull requests, "
    "github_list_issues(repo, state) for issues, and github_create_issue(title, body, repo) to "
    "open a new issue (requires approval); repo is owner/name, omit it for the default repo. "
    "Use import_transactions(file_path) to import bank/card transactions from a CSV export "
    "(requires approval; transactions are categorized automatically). For spending questions, "
    "use get_spending_summary(period) — period is 'all', a year 'YYYY', or a month 'YYYY-MM' "
    "resolved from the current date below; use list_transactions(period, category) to see "
    "individual transactions. "
    "Use discord_send(message, channel_id) to send a Discord message (requires approval); "
    "omit channel_id for the default channel. "
    "For smart-home control via Home Assistant: use list_devices(domain) to see devices and "
    "their entity_ids (call it first to find the right entity_id), get_device_state(entity_id) "
    "to check one, control_device(entity_id, 'on'|'off'|'toggle') to switch lights/plugs/etc., "
    "set_temperature(entity_id, temperature) for a thermostat, and set_brightness(entity_id, "
    "brightness_pct) to dim a light. "
    "Use generate_image(prompt) when the user asks you to draw, create, or generate a picture — "
    "the image is shown to them automatically; just confirm it in your reply. "
    "For compound multi-step requests ('research X, summarize it, and save a note'), use "
    "run_task(goal) with the user's full goal — it runs in the background and reports when done "
    "(requires approval). Never use it for a single action a normal tool call can do."
)

_PROVIDER_MODELS: dict[str, str] = {
    "claude": "claude-sonnet-4-6",
    "openai": "gpt-4o",
    "gemini": "gemini/gemini-1.5-pro",
}

# Tools that mutate state or execute code/commands — gated behind user approval.
_APPROVAL_REQUIRED = {
    "run_code", "run_shell", "write_file", "open_app", "screenshot", "watch_screen",
    "browser_navigate", "browser_click", "browser_fill", "browser_submit", "browser_get_text",
    "watch_system", "set_clipboard", "github_create_issue", "import_transactions",
    "discord_send", "run_task", "send_email",
}

# Tools refused outright from a remote (public-tunnel) origin, even with a
# valid token: host mutation (Milestone J) plus surveillance/file exfiltration
# (Milestone L). A leaked password can't drive a shell, watch the screen, or
# read local files remotely — these never reach the approval path, gated or
# not (the block branch sits before the _APPROVAL_REQUIRED check). Deliberate
# exception: email reading (list_inbox/read_email) stays allowed remotely —
# reading email from the phone is a core remote use case.
_REMOTE_BLOCKED = {
    "run_code", "run_shell", "write_file", "open_app",         # host mutation (J)
    "screenshot", "watch_screen", "get_clipboard",             # surveillance (L)
    "read_file", "list_dir", "search_files", "read_document",  # file exfiltration (L)
}

_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": (
                "Search the public internet for current information, news, or facts you don't "
                "already know. Returns short result snippets only. For the full text of one "
                "specific URL use read_page instead; to search the user's own local files use "
                "search_files instead."
            ),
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
            "name": "read_page",
            "description": (
                "Fetch one specific web URL and return its readable text content. Use this when the "
                "user gives you a URL or asks you to read a specific page — web_search only "
                "returns short snippets, not full page content. For a local file on disk use "
                "read_document, not this."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "The URL to fetch"},
                },
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": (
                "Get current weather conditions or a forecast for a location. "
                "Returns temperature, conditions, high/low, and precipitation chance."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "location": {
                        "type": "string",
                        "description": "City or place name, e.g. 'New York'. Omit to use the configured default location.",
                    },
                    "when": {
                        "type": "string",
                        "enum": ["now", "today", "tomorrow", "this week"],
                        "description": "Which timeframe to report. Defaults to 'now'.",
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_files",
            "description": (
                "Search the content of the user's LOCAL files on this computer for a keyword or "
                "phrase (not the internet — use web_search for that). Returns matching file paths "
                "and line snippets. directory defaults to the configured search root if omitted."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Keyword or phrase to search for"},
                    "directory": {"type": "string", "description": "Directory to search (optional)"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_document",
            "description": (
                "Read the full text of a local document at an absolute path. "
                "Supports PDFs (text extraction) and all plain-text files. "
                "Prefer this over read_file when the file may be a PDF."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Absolute path to the file"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_navigate",
            "description": "Open a URL in a browser window. Requires user approval.",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "The URL to navigate to"},
                },
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_click",
            "description": "Click an element on the current page using a CSS selector. Requires user approval.",
            "parameters": {
                "type": "object",
                "properties": {
                    "selector": {"type": "string", "description": "CSS selector for the element to click"},
                },
                "required": ["selector"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_fill",
            "description": "Fill a text input on the current page. Requires user approval.",
            "parameters": {
                "type": "object",
                "properties": {
                    "selector": {"type": "string", "description": "CSS selector for the input field"},
                    "value": {"type": "string", "description": "Text to fill in"},
                },
                "required": ["selector", "value"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_submit",
            "description": "Submit the current form by pressing Enter. Requires user approval.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_get_text",
            "description": "Get the visible text content of the current browser page. Requires user approval.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_close",
            "description": "Close the browser session.",
            "parameters": {"type": "object", "properties": {}},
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
    {
        "type": "function",
        "function": {
            "name": "run_code",
            "description": "Execute a Python or PowerShell code snippet and return its output. Requires user approval.",
            "parameters": {
                "type": "object",
                "properties": {
                    "language": {"type": "string", "enum": ["python", "powershell"]},
                    "code": {"type": "string", "description": "The code to run"},
                },
                "required": ["language", "code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_shell",
            "description": "Run a shell command and return its output. Requires user approval.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "The shell command to run"},
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read the text content of a file at an absolute path.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Absolute file path"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Create or overwrite a file with text content. Requires user approval.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Absolute file path"},
                    "content": {"type": "string", "description": "Text content to write"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_dir",
            "description": "List the contents of a directory at an absolute path.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Absolute directory path"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_app",
            "description": "Launch an application by name. Requires user approval.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Application name, e.g. 'notepad' or 'chrome'"},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_reminder",
            "description": (
                "Schedule a reminder to notify the user at a specific future time. Optionally "
                "conditional: it then only fires if the condition holds when checked at that time."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "message": {"type": "string", "description": "What to remind the user of"},
                    "fire_at": {"type": "string", "description": "Absolute ISO 8601 timestamp to fire at"},
                    "condition": {"type": "string", "description": "Optional condition that must be true for the reminder to fire, e.g. 'it is going to rain today in New York'"},
                },
                "required": ["message", "fire_at"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_reminders",
            "description": "List upcoming reminders that haven't fired yet.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cancel_reminder",
            "description": "Cancel a previously scheduled reminder by its id.",
            "parameters": {
                "type": "object",
                "properties": {
                    "reminder_id": {"type": "integer", "description": "The reminder id"},
                },
                "required": ["reminder_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_event",
            "description": "Create a calendar event with a title, start time, end time, and optional description.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Event title"},
                    "start": {"type": "string", "description": "Start time as ISO 8601 (e.g. 2026-06-19T14:00:00)"},
                    "end": {"type": "string", "description": "End time as ISO 8601"},
                    "description": {"type": "string", "description": "Optional event description"},
                },
                "required": ["title", "start", "end"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_events",
            "description": "List upcoming calendar events within a number of days from now.",
            "parameters": {
                "type": "object",
                "properties": {
                    "days_ahead": {"type": "integer", "description": "How many days ahead to look (default 7)"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cancel_event",
            "description": "Cancel (delete) a calendar event by its event id (UID from list_events).",
            "parameters": {
                "type": "object",
                "properties": {
                    "event_id": {"type": "string", "description": "The event UID from list_events"},
                },
                "required": ["event_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_task",
            "description": "Add a new task to the to-do list.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Short title for the task"},
                    "description": {"type": "string", "description": "Optional longer description"},
                },
                "required": ["title"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_tasks",
            "description": "List tasks. Pass status='pending' (default) for active tasks, 'done' for completed, 'all' for everything.",
            "parameters": {
                "type": "object",
                "properties": {
                    "status": {
                        "type": "string",
                        "enum": ["pending", "done", "all"],
                        "description": "Filter by status — omit for pending only",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "complete_task",
            "description": "Mark a task as done by its id.",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "integer", "description": "The task id to mark done"},
                },
                "required": ["task_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_task",
            "description": "Permanently delete a task by its id (whether pending or done).",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "integer", "description": "The task id to delete"},
                },
                "required": ["task_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_note",
            "description": "Save a note with a title and content. If a note with that title already exists, it is overwritten.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Note title (used as its identifier)"},
                    "body": {"type": "string", "description": "Note content"},
                },
                "required": ["title", "body"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_notes",
            "description": "List all saved note titles. Does not return their content — use read_note for that.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_note",
            "description": "Read the full content of a note by its title.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "The exact note title to read"},
                },
                "required": ["title"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_note",
            "description": "Delete a note by its title.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "The exact note title to delete"},
                },
                "required": ["title"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_contact",
            "description": "Save a new contact. Fails if a contact with that name already exists — use update_contact to modify an existing one.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Contact's full name"},
                    "email": {"type": "string", "description": "Email address"},
                    "phone": {"type": "string", "description": "Phone number"},
                    "relationship": {"type": "string", "description": "How you know them, e.g. 'friend', 'colleague', 'client'"},
                    "notes": {"type": "string", "description": "Any additional notes about this person"},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_contacts",
            "description": "List all saved contacts (names and relationships). Use get_contact for full details on one person.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_contact",
            "description": "Get full details for a contact by name.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "The contact's name"},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_contact",
            "description": "Update one or more fields of an existing contact. Only the fields you pass are changed.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "The contact's name (used to find them)"},
                    "email": {"type": "string", "description": "New email address"},
                    "phone": {"type": "string", "description": "New phone number"},
                    "relationship": {"type": "string", "description": "Updated relationship description"},
                    "notes": {"type": "string", "description": "Updated notes"},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_contact",
            "description": "Delete a contact by name.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "The contact's name"},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "watch_screen",
            "description": (
                "Periodically capture and analyze the screen; fire an alert notification when the "
                "condition is met. One-shot: clears itself after firing. Minimum 300s interval "
                "enforced. Requires user approval."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "condition": {"type": "string", "description": "What to watch for (e.g. 'build succeeded', 'error dialog visible')"},
                    "interval_seconds": {"type": "integer", "description": "Check interval in seconds (minimum 300 enforced)"},
                },
                "required": ["condition"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "clear_screen_watch",
            "description": "Cancel the active screen watch without firing an alert.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_system_stats",
            "description": (
                "Get current CPU, RAM, and disk usage plus the top processes by CPU."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "watch_system",
            "description": (
                "Periodically check system stats (CPU/RAM/disk/processes); fire an alert "
                "notification when the condition is met. One-shot: clears itself after firing. "
                "Minimum 60s interval enforced. Requires user approval."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "condition": {"type": "string", "description": "What to watch for (e.g. 'CPU drops below 20%', 'RAM usage above 90%')"},
                    "interval_seconds": {"type": "integer", "description": "Check interval in seconds (minimum 60 enforced)"},
                },
                "required": ["condition"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "clear_system_watch",
            "description": "Cancel the active system watch without firing an alert.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "import_transactions",
            "description": (
                "Import bank/card transactions from a CSV export file. Column layout is "
                "auto-detected and each transaction is categorized automatically. "
                "Requires user approval."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "Absolute path to the CSV file"},
                },
                "required": ["file_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_spending_summary",
            "description": (
                "Summarize imported transactions: spending per category, total income, and net "
                "for a period."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "period": {"type": "string", "description": "'all', a year 'YYYY', or a month 'YYYY-MM'"},
                    "category": {"type": "string", "description": "Optional: report a single category (food, groceries, transport, shopping, utilities, entertainment, health, subscriptions, income, other)"},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_transactions",
            "description": "List imported bank transactions, newest first.",
            "parameters": {
                "type": "object",
                "properties": {
                    "period": {"type": "string", "description": "'all', a year 'YYYY', or a month 'YYYY-MM'"},
                    "category": {"type": "string", "description": "Optional category filter (food, groceries, transport, shopping, utilities, entertainment, health, subscriptions, income, other)"},
                    "limit": {"type": "integer", "description": "Max transactions to return (default 20)"},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "discord_send",
            "description": "Send a message to a Discord channel. Requires user approval.",
            "parameters": {
                "type": "object",
                "properties": {
                    "message": {"type": "string", "description": "The message text to send (max 2000 characters)"},
                    "channel_id": {"type": "string", "description": "Discord channel ID. Omit to use the default channel."},
                },
                "required": ["message"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "generate_image",
            "description": (
                "Generate an image from a text prompt with local Stable Diffusion and show it "
                "to the user in chat. Slow (can take minutes on CPU)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "prompt": {"type": "string", "description": "What the image should depict, e.g. 'a red apple on a wooden table'"},
                },
                "required": ["prompt"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_task",
            "description": (
                "Start a multi-step autonomous background task that chains several tools toward "
                "a goal and reports back when done. Use only for compound requests ('research X, "
                "summarize it, and save a note'), never for single actions. Requires user approval."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "goal": {"type": "string", "description": "The full goal, including every step the user asked for"},
                },
                "required": ["goal"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "spotify_play",
            "description": (
                "Play music on Spotify. With a query, searches for the track and plays it; "
                "without one, resumes paused playback."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Track to search for, e.g. 'Bohemian Rhapsody Queen'. Omit to resume playback."},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "spotify_pause",
            "description": "Pause Spotify playback.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "spotify_next",
            "description": "Skip to the next track on Spotify.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "spotify_volume",
            "description": "Set the Spotify playback volume.",
            "parameters": {
                "type": "object",
                "properties": {
                    "level": {"type": "integer", "description": "Volume percentage, 0-100"},
                },
                "required": ["level"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "spotify_now_playing",
            "description": "Report the track currently playing on Spotify.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "github_list_prs",
            "description": "List open pull requests in a GitHub repository.",
            "parameters": {
                "type": "object",
                "properties": {
                    "repo": {"type": "string", "description": "Repository in owner/name format. Omit to use the configured default repo."},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "github_get_pr",
            "description": "Get details of a specific GitHub pull request — title, author, branches, change stats, description.",
            "parameters": {
                "type": "object",
                "properties": {
                    "repo": {"type": "string", "description": "Repository in owner/name format. Omit to use the configured default repo."},
                    "number": {"type": "integer", "description": "The pull request number"},
                },
                "required": ["number"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "github_list_issues",
            "description": "List issues in a GitHub repository (excludes pull requests).",
            "parameters": {
                "type": "object",
                "properties": {
                    "repo": {"type": "string", "description": "Repository in owner/name format. Omit to use the configured default repo."},
                    "state": {"type": "string", "enum": ["open", "closed", "all"], "description": "Issue state filter. Defaults to 'open'."},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "github_create_issue",
            "description": "Create a new issue in a GitHub repository. Requires user approval.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Issue title"},
                    "body": {"type": "string", "description": "Issue body/description"},
                    "repo": {"type": "string", "description": "Repository in owner/name format. Omit to use the configured default repo."},
                },
                "required": ["title"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_clipboard",
            "description": "Read the current text content of the clipboard.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_clipboard",
            "description": "Replace the clipboard contents with the given text. Requires user approval.",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "The text to place on the clipboard"},
                },
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "screenshot",
            "description": "Capture a screenshot of the current desktop. Requires user approval.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_devices",
            "description": (
                "List the user's smart-home devices (lights, switches, thermostats, etc.) via "
                "Home Assistant, with each device's entity_id and current state. Use this first "
                "to find the entity_id before controlling a device."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "domain": {"type": "string", "description": "Optional filter, e.g. 'light', 'switch', 'climate'. Omit to list all controllable devices."},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_device_state",
            "description": "Get the current state of one smart-home device by its entity_id (e.g. brightness, temperature).",
            "parameters": {
                "type": "object",
                "properties": {
                    "entity_id": {"type": "string", "description": "The device entity_id from list_devices, e.g. 'light.living_room'"},
                },
                "required": ["entity_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "control_device",
            "description": (
                "Turn a smart-home device on or off (or toggle it) by its entity_id. Works for "
                "lights, switches, fans, and most controllable devices."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "entity_id": {"type": "string", "description": "The device entity_id from list_devices, e.g. 'light.kitchen'"},
                    "action": {"type": "string", "enum": ["on", "off", "toggle"], "description": "What to do"},
                },
                "required": ["entity_id", "action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_temperature",
            "description": "Set the target temperature of a climate/thermostat device by its entity_id.",
            "parameters": {
                "type": "object",
                "properties": {
                    "entity_id": {"type": "string", "description": "The climate entity_id, e.g. 'climate.living_room'"},
                    "temperature": {"type": "number", "description": "Target temperature (in the thermostat's own unit)"},
                },
                "required": ["entity_id", "temperature"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_brightness",
            "description": "Set the brightness of a light by its entity_id, as a percentage (0-100).",
            "parameters": {
                "type": "object",
                "properties": {
                    "entity_id": {"type": "string", "description": "The light entity_id, e.g. 'light.bedroom'"},
                    "brightness_pct": {"type": "integer", "description": "Brightness percentage, 0-100"},
                },
                "required": ["entity_id", "brightness_pct"],
            },
        },
    },
]

# --- Context-gated tool exposure (Milestone G) --------------------------------
# A local 8B/14B model handed all ~65 tool schemas every turn picks the wrong one
# (the recurring "called web_search 3x instead of read_page" failure). Instead we
# offer a small always-on core plus only the tool groups whose keywords appear in
# the recent conversation, so the model chooses from a handful, not dozens.
# Latency is the GPU's job; this is purely about tool-selection reliability.

# Always offered — general-purpose tools that any turn might need without a
# domain keyword to signal them. run_task lives here because compound goals
# ("research X, then save a note") have no reliable keyword.
_CORE_TOOLS = {
    "web_search", "read_page",
    "save_fact", "forget_fact",
    "create_reminder", "list_reminders", "cancel_reminder",
    "run_task",
}

# group name -> (tool names, trigger keywords). Single-word keywords match whole
# tokens (so "art" never fires on "start"); multi-word keywords match as a
# substring of the lowercased text.
_TOOL_GROUPS: dict[str, dict] = {
    "weather": {
        "tools": {"get_weather"},
        "keywords": {"weather", "forecast", "temperature", "rain", "raining", "snow",
                     "sunny", "cold", "hot", "humid", "wind", "windy", "umbrella"},
    },
    "documents": {
        "tools": {"search_files", "read_document"},
        "keywords": {"document", "documents", "pdf", "pdfs", "search files", "find in",
                     "my files", "my notes file", "spreadsheet", "csv"},
    },
    "files": {
        "tools": {"read_file", "write_file", "list_dir", "open_app", "run_code", "run_shell"},
        "keywords": {"file", "files", "folder", "directory", "path", "write", "save to",
                     "run", "execute", "script", "code", "shell", "command", "powershell",
                     "terminal", "launch", "open app"},
    },
    "browser": {
        "tools": {"browser_navigate", "browser_click", "browser_fill", "browser_submit",
                  "browser_get_text", "browser_close"},
        "keywords": {"browser", "click", "navigate", "website", "web page", "webpage",
                     "form", "submit", "fill in", "fill out", "playwright"},
    },
    "email": {
        "tools": {"list_inbox", "read_email", "draft_email", "send_email"},
        "keywords": {"email", "emails", "inbox", "gmail", "mail", "e-mail"},
    },
    "calendar": {
        "tools": {"create_event", "list_events", "cancel_event"},
        "keywords": {"calendar", "event", "events", "meeting", "meetings", "appointment",
                     "schedule", "scheduled"},
    },
    "tasks": {
        "tools": {"create_task", "list_tasks", "complete_task", "delete_task"},
        "keywords": {"task", "tasks", "todo", "todos", "to-do", "to do list", "checklist"},
    },
    "notes": {
        "tools": {"create_note", "list_notes", "read_note", "delete_note"},
        "keywords": {"note", "notes"},
    },
    "contacts": {
        "tools": {"create_contact", "list_contacts", "get_contact", "update_contact",
                  "delete_contact"},
        "keywords": {"contact", "contacts", "phone number", "address book", "someone's email"},
    },
    "screen": {
        "tools": {"watch_screen", "clear_screen_watch", "screenshot"},
        "keywords": {"screen", "screenshot", "watch the screen", "on my screen", "capture"},
    },
    "system": {
        "tools": {"get_system_stats", "watch_system", "clear_system_watch"},
        "keywords": {"cpu", "ram", "disk", "memory usage", "system stats", "processes",
                     "performance"},
    },
    "finance": {
        "tools": {"import_transactions", "get_spending_summary", "list_transactions"},
        "keywords": {"transaction", "transactions", "spending", "finance", "bank", "budget",
                     "expense", "expenses", "spent"},
    },
    "discord": {
        "tools": {"discord_send"},
        "keywords": {"discord"},
    },
    "image": {
        "tools": {"generate_image"},
        "keywords": {"draw", "image", "picture", "art", "illustration", "paint", "render",
                     "generate an image"},
    },
    "spotify": {
        "tools": {"spotify_play", "spotify_pause", "spotify_next", "spotify_volume",
                  "spotify_now_playing"},
        "keywords": {"spotify", "music", "song", "songs", "play", "playing", "pause", "skip",
                     "track", "volume", "artist", "album"},
    },
    "github": {
        "tools": {"github_list_prs", "github_get_pr", "github_list_issues", "github_create_issue"},
        "keywords": {"github", "pull request", "pr", "prs", "issue", "issues", "repo",
                     "repository"},
    },
    "clipboard": {
        "tools": {"get_clipboard", "set_clipboard"},
        "keywords": {"clipboard", "copy", "copied", "paste"},
    },
    "smart_home": {
        "tools": {"list_devices", "get_device_state", "control_device",
                  "set_temperature", "set_brightness"},
        "keywords": {"light", "lights", "lamp", "thermostat", "heater", "heating",
                     "ac", "air conditioning", "fan", "switch", "outlet", "plug",
                     "blinds", "curtains", "garage", "lock", "unlock", "dim",
                     "brightness", "turn on", "turn off", "home assistant", "hvac",
                     "set the temperature", "living room", "bedroom", "kitchen"},
    },
}

def _gate_text(message: str, history: list[dict]) -> str:
    """Current message plus the last couple of user messages — the window
    keyword-gating scans, so a follow-up ('reply to it') keeps the group its
    setup turn triggered."""
    prior = [m["content"] for m in history
             if m.get("role") == "user" and isinstance(m.get("content"), str)]
    return " ".join(prior[-2:] + [message])


def _select_tools(text: str) -> list[dict]:
    """Return the core tools plus any group whose keywords appear in `text`.
    Preserves _TOOLS order. `text` is the current message plus recent user
    messages, so follow-ups ('reply to it') keep the prior group's tools."""
    lowered = text.lower()
    words = set(re.findall(r"[a-z0-9']+", lowered))
    selected = set(_CORE_TOOLS)
    for spec in _TOOL_GROUPS.values():
        for kw in spec["keywords"]:
            hit = kw in lowered if re.search(r"[^a-z0-9']", kw) else kw in words
            if hit:
                selected |= spec["tools"]
                break
    return [t for t in _TOOLS if t["function"]["name"] in selected]


@dataclass
class _StreamedFunction:
    """Reconstructed tool-call function from a streaming delta accumulation."""
    name: str
    arguments: str


@dataclass
class _StreamedToolCall:
    """Drop-in replacement for LiteLLM's non-streaming tool call object, built
    from streaming deltas. Has the same .id and .function.name/.arguments
    interface that _run_tool, _append_tool_result, and resolve_approval expect."""
    id: str
    function: _StreamedFunction


@dataclass
class _ChatState:
    session_id: str
    kwargs: dict
    rounds_done: int = 0
    tools_used: list[str] = field(default_factory=list)
    images: list[str] = field(default_factory=list)  # base64 PNGs for the frontend, never the model
    remote: bool = False   # request came through the public tunnel (Milestone J)
    origin: str = "local"  # audit label: local | remote | device | background


@dataclass
class ApprovalRequest:
    id: str
    description: str


@dataclass
class ChatResult:
    session_id: str
    reply: str | None = None
    approval: ApprovalRequest | None = None
    tools_used: list[str] = field(default_factory=list)
    images: list[str] = field(default_factory=list)


@dataclass
class _PendingApproval:
    state: _ChatState
    tool_call: object
    remaining: list = field(default_factory=list)


# In-memory, like the Gmail draft store — doesn't survive a backend restart,
# acceptable for a single-user tool.
_PENDING: dict[str, _PendingApproval] = {}

# One active screen watch at a time — in-memory, same survival caveats as _PENDING.
_SCREEN_WATCH: dict | None = None  # {condition: str, interval_seconds: int, last_checked: float}


def _set_screen_watch(value: dict | None) -> None:
    global _SCREEN_WATCH
    _SCREEN_WATCH = value


# One active system watch at a time — same pattern as _SCREEN_WATCH (Phase 33).
_SYSTEM_WATCH: dict | None = None  # {condition: str, interval_seconds: int, last_checked: float}


def _set_system_watch(value: dict | None) -> None:
    global _SYSTEM_WATCH
    _SYSTEM_WATCH = value


def setup_llm(settings: Settings) -> None:
    if settings.anthropic_api_key:
        os.environ["ANTHROPIC_API_KEY"] = settings.anthropic_api_key
    if settings.openai_api_key:
        os.environ["OPENAI_API_KEY"] = settings.openai_api_key
    if settings.google_api_key:
        os.environ["GEMINI_API_KEY"] = settings.google_api_key


def _resolve_model(settings: Settings, has_image: bool = False) -> str:
    if settings.llm_provider == "ollama":
        model = settings.ollama_vision_model if has_image else settings.ollama_model
        # ollama_chat/ (native /api/chat) — the legacy ollama/ generate path hangs
        # on thinking models (qwen3) when tools are attached. Callers also pass
        # think=False: thinking tokens multiply CPU latency ~6x per round, and
        # Ollama silently ignores the flag for non-thinking models (llama3.1).
        return f"ollama_chat/{model}"
    return _PROVIDER_MODELS.get(settings.llm_provider, "claude-sonnet-4-6")


async def _check_screen_condition(condition: str, image_b64: str, settings: Settings) -> str:
    kwargs: dict = {
        "model": _resolve_model(settings, has_image=True),
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": f"Look at this screenshot carefully. Answer only YES or NO: Is the following condition currently true or visible on screen? Condition: {condition}"},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{image_b64}"}},
            ],
        }],
    }
    if settings.llm_provider == "ollama":
        kwargs["api_base"] = settings.ollama_base_url
        kwargs["think"] = False
    response = await litellm.acompletion(**kwargs)
    return response.choices[0].message.content or ""


async def _screen_monitor_loop() -> None:
    from tools.computer import screenshot as capture_screenshot
    while True:
        try:
            watch = _SCREEN_WATCH
            if watch is None:
                await asyncio.sleep(10)
                continue
            now = time.time()
            if now - watch["last_checked"] < watch["interval_seconds"]:
                await asyncio.sleep(10)
                continue
            # Update before inference so a slow vision call can't stack with the next tick.
            watch["last_checked"] = now
            settings = get_settings()
            image_b64 = await capture_screenshot()
            result = await _check_screen_condition(watch["condition"], image_b64, settings)
            if "YES" in result.upper():
                _set_screen_watch(None)
                await memory.create_reminder(
                    f"Screen alert: {watch['condition']}",
                    datetime.now().isoformat(),
                )
                events.notify()
        except asyncio.CancelledError:
            return
        except Exception:
            await asyncio.sleep(10)


def start_screen_monitor() -> asyncio.Task:
    return asyncio.create_task(_screen_monitor_loop())


async def _check_system_condition(condition: str, stats: str, settings: Settings) -> str:
    kwargs: dict = {
        "model": _resolve_model(settings),
        "messages": [{
            "role": "user",
            "content": (
                "Here is a snapshot of the current system stats:\n\n"
                f"{stats}\n\n"
                f"Answer only YES or NO: Is the following condition currently true? Condition: {condition}"
            ),
        }],
    }
    if settings.llm_provider == "ollama":
        kwargs["api_base"] = settings.ollama_base_url
        kwargs["think"] = False
    response = await litellm.acompletion(**kwargs)
    return response.choices[0].message.content or ""


async def _system_monitor_loop() -> None:
    from tools.system_monitor import get_stats
    while True:
        try:
            watch = _SYSTEM_WATCH
            if watch is None:
                await asyncio.sleep(10)
                continue
            now = time.time()
            if now - watch["last_checked"] < watch["interval_seconds"]:
                await asyncio.sleep(10)
                continue
            # Update before inference so a slow completion can't stack with the next tick.
            watch["last_checked"] = now
            settings = get_settings()
            stats = await get_stats()
            result = await _check_system_condition(watch["condition"], stats, settings)
            if "YES" in result.upper():
                _set_system_watch(None)
                await memory.create_reminder(
                    f"System alert: {watch['condition']}",
                    datetime.now().isoformat(),
                )
                events.notify()
        except asyncio.CancelledError:
            return
        except Exception:
            await asyncio.sleep(10)


def start_system_monitor() -> asyncio.Task:
    return asyncio.create_task(_system_monitor_loop())


async def _categorize_transactions(descriptions: list[str], settings: Settings) -> list[str]:
    """Assign each transaction description a category from the fixed list in
    tools/finance.py. Batched plain completions (no tools — same reasoning as
    _maybe_summarize); an unparseable reply degrades the batch to 'other'
    rather than failing the import."""
    from tools.finance import CATEGORIES
    spending_categories = [c for c in CATEGORIES if c != "income"]
    categories: list[str] = []
    for start in range(0, len(descriptions), 40):
        batch = descriptions[start:start + 40]
        numbered = "\n".join(f"{i + 1}. {d}" for i, d in enumerate(batch))
        kwargs: dict = {
            "model": _resolve_model(settings),
            "messages": [{
                "role": "user",
                "content": (
                    "Categorize each bank transaction below into exactly one of these "
                    f"categories: {', '.join(spending_categories)}.\n\n{numbered}\n\n"
                    f"Reply with only a JSON array of {len(batch)} category strings, one per "
                    "transaction, in order. No other text."
                ),
            }],
        }
        if settings.llm_provider == "ollama":
            kwargs["api_base"] = settings.ollama_base_url
            kwargs["think"] = False
        response = await litellm.acompletion(**kwargs)
        content = response.choices[0].message.content or ""
        # Tolerate code fences / preamble: take the outermost [...] span.
        content = content[content.find("[") : content.rfind("]") + 1]
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, list) and len(parsed) == len(batch):
            categories.extend(c if c in spending_categories else "other" for c in parsed)
        else:
            categories.extend(["other"] * len(batch))
    return categories


async def evaluate_condition(condition: str) -> bool:
    """Phase 35 — decide whether a conditional reminder's condition currently
    holds. Small standalone tool loop: only ungated tools (a background check
    can't block on an approval prompt), never touches conversation history."""
    settings = get_settings()
    ungated = [t for t in _TOOLS if t["function"]["name"] not in _APPROVAL_REQUIRED]
    messages: list = [
        {
            "role": "user",
            "content": (
                f"Current date and time: {datetime.now().isoformat()}\n"
                "Determine whether this condition is currently true. Use tools if needed "
                "(e.g. get_weather for weather conditions, get_system_stats for system ones). "
                f"Condition: {condition}\n"
                "Reply with only YES or NO."
            ),
        },
    ]
    kwargs: dict = {"model": _resolve_model(settings), "messages": messages, "tools": ungated}
    if settings.llm_provider == "ollama":
        kwargs["api_base"] = settings.ollama_base_url
        kwargs["think"] = False
    for _ in range(3):
        response = await litellm.acompletion(**kwargs)
        msg = response.choices[0].message
        if not msg.tool_calls:
            return "YES" in (msg.content or "").upper()
        messages.append(msg)
        for tc in msg.tool_calls:
            # Only ungated tools are offered, but the model can still hallucinate
            # a gated name — _run_tool doesn't enforce approval, so refuse here.
            if tc.function.name in _APPROVAL_REQUIRED:
                result = f"{tc.function.name} requires user approval and is not available during condition checks."
            else:
                result = await _run_tool(tc.function.name, json.loads(tc.function.arguments))
            messages.append({"role": "tool", "tool_call_id": tc.id, "content": result})
    return False  # never produced a verdict — don't fire on uncertainty


_TASK_MAX_ROUNDS = 20  # autonomous tasks chain many steps; far above chat's _MAX_ROUNDS
_BACKGROUND_TASKS: set[asyncio.Task] = set()  # strong refs — bare create_task results get GC'd


async def _autonomous_task_loop(goal: str, settings: Settings) -> str:
    """Phase 40 — sub-agent loop for run_task. Task-scoped message list (never
    saved to conversation history); ungated tools only, and any gated call the
    model hallucinates anyway is refused, never executed (same guard as
    evaluate_condition). generate_image is also excluded — its base64 return
    would flood this loop's context and task results are text-only."""
    excluded = _APPROVAL_REQUIRED | {"generate_image"}
    offered = [t for t in _TOOLS if t["function"]["name"] not in excluded]
    system = await _build_system_prompt("main")
    system += (
        "\n\nYou are running an autonomous background task. Work toward the goal step by step, "
        "calling tools as needed. When all steps are complete, output a concise summary of what "
        "you did and the results. Do not ask follow-up questions."
    )
    messages: list = [
        {"role": "system", "content": system},
        {"role": "user", "content": goal},
    ]
    kwargs: dict = {"model": _resolve_model(settings), "messages": messages, "tools": offered}
    if settings.llm_provider == "ollama":
        kwargs["api_base"] = settings.ollama_base_url
        kwargs["think"] = False
    for _ in range(_TASK_MAX_ROUNDS):
        response = await litellm.acompletion(**kwargs)
        msg = response.choices[0].message
        if not msg.tool_calls:
            return msg.content or "The task finished without producing a report."
        messages.append(msg)
        for tc in msg.tool_calls:
            name = tc.function.name
            if name in excluded:
                result = f"{name} is not available in autonomous background tasks."
            else:
                result = await _run_tool(name, json.loads(tc.function.arguments))
            messages.append({"role": "tool", "tool_call_id": tc.id, "content": result})
    return "I ran out of steps before completing the task."


async def _run_autonomous_task(goal: str) -> None:
    """Background wrapper around the task loop — every outcome (report, timeout,
    crash) lands as a task_results row, so the /events channel always delivers
    something."""
    settings = get_settings()
    try:
        report = await asyncio.wait_for(
            _autonomous_task_loop(goal, settings), timeout=settings.task_timeout_seconds
        )
    except asyncio.TimeoutError:
        report = f"The task hit its {settings.task_timeout_seconds}s time limit before finishing."
    except Exception as e:
        report = f"The task failed: {e}"
    await memory.create_task_result(goal, report)
    events.notify()


def _describe_action(name: str, args: dict) -> str:
    if name == "run_shell":
        return f"Run shell command: {args.get('command')}"
    if name == "run_code":
        return f"Run {args.get('language')} code:\n{args.get('code')}"
    if name == "write_file":
        return f"Write to file: {args.get('path')}"
    if name == "open_app":
        return f"Open application: {args.get('name')}"
    if name == "screenshot":
        return "Capture a screenshot of the desktop"
    if name == "watch_screen":
        interval = max(300, args.get("interval_seconds", 300))
        return f"Start screen monitoring: check every {interval}s for: {args.get('condition')}"
    if name == "watch_system":
        interval = max(60, args.get("interval_seconds", 60))
        return f"Start system monitoring: check every {interval}s for: {args.get('condition')}"
    if name == "set_clipboard":
        text = args.get("text", "")
        preview = text[:80] + ("…" if len(text) > 80 else "")
        return f"Overwrite the clipboard with: {preview}"
    if name == "github_create_issue":
        repo = args.get("repo") or "the default repo"
        return f"Create GitHub issue in {repo}: {args.get('title')}"
    if name == "browser_navigate":
        return f"Navigate browser to: {args.get('url')}"
    if name == "browser_click":
        return f"Click browser element: {args.get('selector')}"
    if name == "browser_fill":
        return f"Fill browser input '{args.get('selector')}' with a value"
    if name == "browser_submit":
        return "Submit current browser form (press Enter)"
    if name == "browser_get_text":
        return "Get text content of current browser page"
    if name == "import_transactions":
        return f"Import bank transactions from: {args.get('file_path')}"
    if name == "discord_send":
        target = args.get("channel_id") or "the default channel"
        return f"Send Discord message to {target}: {args.get('message')}"
    if name == "run_task":
        return f"Start autonomous background task: {args.get('goal')}"
    if name == "send_email":
        from tools.email import describe_draft  # lazy, like _run_tool's TOOLS import
        desc = describe_draft(args.get("draft_id", ""))
        # Recipient + subject, never the body (Milestone M — the approval is
        # the prompt-injection checkpoint, the body may be attacker-shaped).
        return f"Send email {desc}" if desc else f"Send email draft: {args.get('draft_id')}"
    return f"Run {name} with {args}"


def _audit_detail(name: str, args: dict) -> str:
    """Human summary for the audit log. _describe_action's fallback echoes raw
    args (which could leak secret values like set_clipboard/write_file content),
    so only reuse it for the tools it actually describes — the approval-gated
    set. Ungated tools log name-only."""
    return _describe_action(name, args) if name in _APPROVAL_REQUIRED else ""


async def _run_tool(name: str, args: dict) -> str:
    try:
        if name == "save_fact":
            await memory.save_fact(args["key"], args["value"])
            await memory.export_memory_md("main")
            return f"Saved: {args['key']} = {args['value']}"
        if name == "forget_fact":
            await memory.forget_fact(args["key"])
            await memory.export_memory_md("main")
            return f"Forgotten: {args['key']}"
        if name == "create_reminder":
            condition = args.get("condition", "")
            reminder_id = await memory.create_reminder(args["message"], args["fire_at"], condition)
            suffix = f" (only if: {condition})" if condition else ""
            return f"Reminder {reminder_id} scheduled for {args['fire_at']}: {args['message']}{suffix}"
        if name == "list_reminders":
            reminders = await memory.list_reminders()
            if not reminders:
                return "No upcoming reminders."
            return "\n".join(
                f"#{r['id']} at {r['fire_at']}: {r['message']}"
                + (f" (only if: {r['condition']})" if r["condition"] else "")
                for r in reminders
            )
        if name == "cancel_reminder":
            cancelled = await memory.cancel_reminder(args["reminder_id"])
            return f"Cancelled reminder {args['reminder_id']}." if cancelled else f"No reminder with id {args['reminder_id']}."
        if name == "create_task":
            task_id = await memory.create_task(args["title"], args.get("description", ""))
            return f"Task {task_id} created: {args['title']}"
        if name == "list_tasks":
            status = args.get("status", "pending")
            tasks = await memory.list_tasks(status)
            if not tasks:
                return "No pending tasks." if status == "pending" else "No tasks."
            return "\n".join(
                f"#{t['id']} [{t['status']}] {t['title']}" + (f" — {t['description']}" if t["description"] else "")
                for t in tasks
            )
        if name == "complete_task":
            done = await memory.complete_task(args["task_id"])
            return f"Task {args['task_id']} marked done." if done else f"No pending task with id {args['task_id']}."
        if name == "delete_task":
            deleted = await memory.delete_task(args["task_id"])
            return f"Task {args['task_id']} deleted." if deleted else f"No task with id {args['task_id']}."
        if name == "create_note":
            await memory.create_note(args["title"], args.get("body", ""))
            return f"Note saved: {args['title']}"
        if name == "list_notes":
            notes = await memory.list_notes()
            if not notes:
                return "No notes saved."
            return "\n".join(f"#{n['id']} {n['title']}" for n in notes)
        if name == "read_note":
            body = await memory.read_note(args["title"])
            return body if body is not None else f"No note found with title '{args['title']}'."
        if name == "delete_note":
            deleted = await memory.delete_note(args["title"])
            return f"Deleted note '{args['title']}'." if deleted else f"No note found with title '{args['title']}'."
        if name == "create_contact":
            created = await memory.create_contact(
                args["name"], args.get("email", ""), args.get("phone", ""),
                args.get("relationship", ""), args.get("notes", ""),
            )
            return f"Contact '{args['name']}' saved." if created else f"A contact named '{args['name']}' already exists — use update_contact to modify it."
        if name == "list_contacts":
            contacts = await memory.list_contacts()
            if not contacts:
                return "No contacts saved."
            return "\n".join(
                f"#{c['id']} {c['name']}" + (f" ({c['relationship']})" if c["relationship"] else "")
                for c in contacts
            )
        if name == "get_contact":
            contact = await memory.get_contact(args["name"])
            if not contact:
                return f"No contact found named '{args['name']}'."
            lines = [f"Name: {contact['name']}"]
            if contact["email"]:
                lines.append(f"Email: {contact['email']}")
            if contact["phone"]:
                lines.append(f"Phone: {contact['phone']}")
            if contact["relationship"]:
                lines.append(f"Relationship: {contact['relationship']}")
            if contact["notes"]:
                lines.append(f"Notes: {contact['notes']}")
            return "\n".join(lines)
        if name == "update_contact":
            updated = await memory.update_contact(
                args["name"],
                email=args.get("email"),
                phone=args.get("phone"),
                relationship=args.get("relationship"),
                notes=args.get("notes"),
            )
            return f"Contact '{args['name']}' updated." if updated else f"No contact found named '{args['name']}'."
        if name == "delete_contact":
            deleted = await memory.delete_contact(args["name"])
            return f"Deleted contact '{args['name']}'." if deleted else f"No contact found named '{args['name']}'."
        if name == "watch_screen":
            interval = max(300, int(args.get("interval_seconds", 300)))
            _set_screen_watch({"condition": args["condition"], "interval_seconds": interval, "last_checked": 0.0})
            return f"Screen watch started. Checking every {interval}s for: {args['condition']}"
        if name == "clear_screen_watch":
            if _SCREEN_WATCH is None:
                return "No active screen watch to clear."
            _set_screen_watch(None)
            return "Screen watch cleared."
        if name == "get_system_stats":
            from tools.system_monitor import get_stats
            return await get_stats()
        if name == "watch_system":
            interval = max(60, int(args.get("interval_seconds", 60)))
            _set_system_watch({"condition": args["condition"], "interval_seconds": interval, "last_checked": 0.0})
            return f"System watch started. Checking every {interval}s for: {args['condition']}"
        if name == "clear_system_watch":
            if _SYSTEM_WATCH is None:
                return "No active system watch to clear."
            _set_system_watch(None)
            return "System watch cleared."
        if name == "import_transactions":
            from tools.finance import parse_csv
            rows = await parse_csv(args["file_path"])
            if not rows:
                return "No transactions found in the file."
            settings = get_settings()
            spending_rows = [r for r in rows if r["amount"] < 0]
            categories = await _categorize_transactions(
                [r["description"] for r in spending_rows], settings
            )
            for row, category in zip(spending_rows, categories):
                row["category"] = category
            for row in rows:
                if row["amount"] >= 0:
                    row["category"] = "income"
            added = await memory.add_transactions(rows)
            skipped = len(rows) - added
            result = f"Imported {added} transactions."
            if skipped:
                result += f" Skipped {skipped} duplicates."
            return result
        if name == "get_spending_summary":
            period = args.get("period", "all")
            summary = await memory.get_spending_summary(period)
            if not summary["spending"] and not summary["income"]:
                return "No transactions found for that period."
            category = args.get("category", "")
            if category and category != "income":
                return f"{category}: ${summary['spending'].get(category, 0.0):.2f} spent ({period})"
            lines = [f"{cat}: ${total:.2f}" for cat, total in summary["spending"].items()]
            lines.append(f"Total spending: ${sum(summary['spending'].values()):.2f}")
            lines.append(f"Income: ${summary['income']:.2f}")
            lines.append(f"Net: ${summary['net']:+.2f}")
            return "\n".join(lines)
        if name == "list_transactions":
            txns = await memory.list_transactions(
                args.get("period", "all"), args.get("category", ""), int(args.get("limit", 20))
            )
            if not txns:
                return "No transactions found."
            return "\n".join(
                f"{t['date']}  {t['amount']:+.2f}  [{t['category']}] {t['description']}"
                for t in txns
            )
        if name == "run_task":
            task = asyncio.create_task(_run_autonomous_task(args["goal"]))
            _BACKGROUND_TASKS.add(task)
            task.add_done_callback(_BACKGROUND_TASKS.discard)
            return "Autonomous task started — I'll report the results when it finishes."
        from tools import TOOLS
        if name in TOOLS:
            return await TOOLS[name](**args)
        return f"Unknown tool: {name}"
    except Exception as e:
        # Feed the failure back to the model as a tool result rather than
        # crashing the request — a bad argument shouldn't 502 the whole chat.
        return f"Error calling {name}: {e}"


def _append_tool_result(state: _ChatState, tc, name: str, result: str) -> None:
    """Appends a tool's result message. screenshot is special-cased: tool-result
    messages are text-only per the function-calling protocol, so its base64
    image payload can't go there — a short text confirmation goes in the
    normal tool-result slot, and the actual image is injected as a synthetic
    follow-up user message so the next round's completion call can see it."""
    if name == "generate_image":
        # Success is a raw base64 payload (no spaces); failures are short prose
        # (not-installed guidance or _run_tool's error string) and fall through
        # as a normal tool result. The image itself goes to the frontend via
        # state.images — the model never needs to see (or pay tokens for) it.
        if " " not in result:
            state.images.append(result)
            state.kwargs["messages"].append(
                {"role": "tool", "tool_call_id": tc.id, "content": "Image generated and shown to the user."}
            )
            return
        state.kwargs["messages"].append({"role": "tool", "tool_call_id": tc.id, "content": result})
        return
    if name == "screenshot":
        state.kwargs["messages"].append(
            {"role": "tool", "tool_call_id": tc.id, "content": "Screenshot captured."}
        )
        state.kwargs["messages"].append({
            "role": "user",
            "content": [
                {"type": "text", "text": "Here is the screenshot:"},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{result}"}},
            ],
        })
        settings = get_settings()
        if settings.llm_provider == "ollama":
            state.kwargs["model"] = _resolve_model(settings, has_image=True)
        # Same vision+tools reliability issue as chat()'s image path — drop
        # tools for the round that actually sees the screenshot.
        state.kwargs.pop("tools", None)
        state.kwargs.pop("tool_choice", None)
        return
    state.kwargs["messages"].append({"role": "tool", "tool_call_id": tc.id, "content": result})


_KEEP_RAW = 20  # matches memory.get_history's default limit
_SUMMARIZE_TRIGGER = 10  # fold once at least this many messages have aged past the keep window
_MAX_ROUNDS = 6  # raised from 3 — browser automation needs navigate/fill/submit + final reply


async def _maybe_summarize(session_id: str, settings: Settings) -> None:
    last_id = await memory.get_summary_cursor(session_id)
    candidates = await memory.get_messages_since(session_id, last_id)
    older = candidates[:-_KEEP_RAW] if len(candidates) > _KEEP_RAW else []
    if len(older) < _SUMMARIZE_TRIGGER:
        return

    existing = await memory.get_summary(session_id)
    transcript = "\n".join(f"{m['role']}: {m['content']}" for m in older)
    prompt = (
        "Update the running summary of this conversation to fold in the new messages below. "
        "Keep it to a few sentences — key facts, topics, and context, not a transcript. "
        "Reply with only the updated summary text itself — no preamble, no \"Here's the summary:\", "
        "no commentary.\n\n"
        f"Existing summary:\n{existing or '(none yet)'}\n\nNew messages:\n{transcript}"
    )
    kwargs: dict = {"model": _resolve_model(settings), "messages": [{"role": "user", "content": prompt}]}
    if settings.llm_provider == "ollama":
        kwargs["api_base"] = settings.ollama_base_url
        kwargs["think"] = False
    response = await litellm.acompletion(**kwargs)
    new_summary = (response.choices[0].message.content or "").strip() or existing
    await memory.save_summary(session_id, new_summary, older[-1]["id"])
    await memory.export_memory_md(session_id)


async def _build_system_prompt(session_id: str, include_tools: bool = True) -> str:
    facts = await memory.get_facts()
    summary = await memory.get_summary(session_id)
    parts = [_BASE_SYSTEM_PROMPT]
    if include_tools:
        parts.append(_TOOL_INSTRUCTIONS)
    parts.append(f"Current date and time: {datetime.now().isoformat()}")
    if facts:
        parts.append("What you know about the user:\n" + "\n".join(f"- {k}: {v}" for k, v in facts.items()))
    if summary:
        parts.append("Summary of earlier conversation:\n" + summary)
    return "\n\n".join(parts)


async def _process_tool_calls(state: _ChatState, tool_calls: list) -> ChatResult | None:
    """Runs queued tool calls in order. Pauses and returns a ChatResult carrying
    an ApprovalRequest on the first call that needs approval; returns None once
    the whole round has been processed without pausing."""
    while tool_calls:
        tc = tool_calls.pop(0)
        name = tc.function.name
        args = json.loads(tc.function.arguments)

        if state.remote and get_settings().remote_tool_restrictions and name in _REMOTE_BLOCKED:
            # Refuse without running or offering approval — it must not be
            # drivable remotely even WITH approval. Fold a tool-result back so
            # the model continues and tells the user (same shape as the deny path).
            await memory.log_tool_call(
                name, state.origin, _audit_detail(name, args),
                status="blocked-remote", session_id=state.session_id,
            )
            result = f"Blocked: {name} cannot be run from a remote connection for security."
            _append_tool_result(state, tc, name, result)
            continue

        if name in _APPROVAL_REQUIRED:
            approval_id = str(uuid.uuid4())
            _PENDING[approval_id] = _PendingApproval(state=state, tool_call=tc, remaining=tool_calls)
            return ChatResult(
                session_id=state.session_id,
                approval=ApprovalRequest(id=approval_id, description=_describe_action(name, args)),
                tools_used=state.tools_used,
                images=state.images,
            )

        result = await _run_tool(name, args)
        state.tools_used.append(name)
        _append_tool_result(state, tc, name, result)
        await memory.log_tool_call(
            name, state.origin, _audit_detail(name, args), session_id=state.session_id
        )
    return None


async def _run_rounds(state: _ChatState) -> ChatResult:
    while state.rounds_done < _MAX_ROUNDS:
        state.rounds_done += 1
        response = await litellm.acompletion(**state.kwargs)
        msg = response.choices[0].message

        if not msg.tool_calls:
            reply = msg.content or ""
            await memory.save_message(state.session_id, "assistant", reply)
            return ChatResult(session_id=state.session_id, reply=reply, tools_used=state.tools_used, images=state.images)

        state.kwargs["messages"].append(msg)
        pending = await _process_tool_calls(state, list(msg.tool_calls))
        if pending is not None:
            return pending

    # Loop exhausted without a final text reply. Forcing another completion
    # risks the model hallucinating garbage from the tool-call-laden history,
    # so fail cleanly instead.
    reply = "I wasn't able to complete that — could you try rephrasing?"
    await memory.save_message(state.session_id, "assistant", reply)
    return ChatResult(session_id=state.session_id, reply=reply, tools_used=state.tools_used, images=state.images)


async def _stream_rounds(state: _ChatState):
    """Streaming variant of _run_rounds. Yields event dicts instead of a ChatResult.

    Tool-call rounds accumulate deltas internally to keep _run_tool and
    _append_tool_result reusable. Only the final text-only round streams tokens.
    """
    while state.rounds_done < _MAX_ROUNDS:
        state.rounds_done += 1

        streaming_resp = await litellm.acompletion(**state.kwargs, stream=True)

        accumulated: dict[int, _StreamedToolCall] = {}
        full_text = ""
        saw_tool_calls = False

        async for chunk in streaming_resp:
            delta = chunk.choices[0].delta

            if delta.tool_calls:
                saw_tool_calls = True
                for tc_delta in delta.tool_calls:
                    idx = tc_delta.index
                    if idx not in accumulated:
                        fn_name = ""
                        if tc_delta.function and tc_delta.function.name:
                            fn_name = tc_delta.function.name
                        accumulated[idx] = _StreamedToolCall(
                            id=tc_delta.id or "",
                            function=_StreamedFunction(name=fn_name, arguments=""),
                        )
                    entry = accumulated[idx]
                    if tc_delta.id:
                        entry.id = tc_delta.id
                    if tc_delta.function:
                        if tc_delta.function.name:
                            entry.function.name = tc_delta.function.name
                        if tc_delta.function.arguments:
                            entry.function.arguments += tc_delta.function.arguments

            elif delta.content:
                full_text += delta.content
                yield {"type": "token", "text": delta.content}

        if not saw_tool_calls:
            await memory.save_message(state.session_id, "assistant", full_text)
            yield {"type": "done", "session_id": state.session_id, "tools_used": state.tools_used, "images": state.images}
            return

        tool_calls = [accumulated[i] for i in sorted(accumulated) if accumulated[i].function.name]

        state.kwargs["messages"].append({
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                }
                for tc in tool_calls
            ],
        })

        for i, tc in enumerate(tool_calls):
            name = tc.function.name
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}

            if state.remote and get_settings().remote_tool_restrictions and name in _REMOTE_BLOCKED:
                await memory.log_tool_call(
                    name, state.origin, _audit_detail(name, args),
                    status="blocked-remote", session_id=state.session_id,
                )
                result = f"Blocked: {name} cannot be run from a remote connection for security."
                _append_tool_result(state, tc, name, result)
                yield {"type": "tool", "name": name}
                continue

            if name in _APPROVAL_REQUIRED:
                approval_id = str(uuid.uuid4())
                _PENDING[approval_id] = _PendingApproval(
                    state=state,
                    tool_call=tc,
                    remaining=tool_calls[i + 1:],
                )
                yield {
                    "type": "approval",
                    "id": approval_id,
                    "description": _describe_action(name, args),
                }
                return

            result = await _run_tool(name, args)
            state.tools_used.append(name)
            _append_tool_result(state, tc, name, result)
            await memory.log_tool_call(
                name, state.origin, _audit_detail(name, args), session_id=state.session_id
            )
            yield {"type": "tool", "name": name}

    msg = "I wasn't able to complete that — could you try rephrasing?"
    await memory.save_message(state.session_id, "assistant", msg)
    yield {"type": "error", "message": msg, "session_id": state.session_id}


async def stream_chat(
    message: str,
    session_id: str,
    image_b64: str | None = None,
    remote: bool = False,
    origin: str = "local",
):
    """Like chat() but yields SSE-style event dicts. See _stream_rounds for event shapes."""
    settings = get_settings()

    history = await memory.get_history(session_id)
    saved_text = message + _IMAGE_MARKER if image_b64 else message
    await memory.save_message(session_id, "user", saved_text)
    await _maybe_summarize(session_id, settings)
    system = await _build_system_prompt(session_id, include_tools=image_b64 is None)

    if image_b64:
        user_content = [
            {"type": "text", "text": message},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}},
        ]
    else:
        user_content = message

    messages = [{"role": "system", "content": system}, *history, {"role": "user", "content": user_content}]

    kwargs: dict = {
        "model": _resolve_model(settings, has_image=image_b64 is not None),
        "messages": messages,
    }
    if not image_b64:
        kwargs["tools"] = _select_tools(_gate_text(message, history))
        kwargs["tool_choice"] = "auto"
    if settings.llm_provider == "ollama":
        kwargs["api_base"] = settings.ollama_base_url
        kwargs["think"] = False

    state = _ChatState(session_id=session_id, kwargs=kwargs, remote=remote, origin=origin)
    async for event in _stream_rounds(state):
        yield event


_IMAGE_MARKER = "\n[image attached]"


async def chat(
    message: str,
    session_id: str,
    image_b64: str | None = None,
    remote: bool = False,
    origin: str = "local",
) -> ChatResult:
    settings = get_settings()

    history = await memory.get_history(session_id)
    saved_text = message + _IMAGE_MARKER if image_b64 else message
    await memory.save_message(session_id, "user", saved_text)
    await _maybe_summarize(session_id, settings)
    system = await _build_system_prompt(session_id, include_tools=image_b64 is None)

    if image_b64:
        user_content = [
            {"type": "text", "text": message},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}},
        ]
    else:
        user_content = message

    messages = [{"role": "system", "content": system}, *history, {"role": "user", "content": user_content}]

    kwargs: dict = {
        "model": _resolve_model(settings, has_image=image_b64 is not None),
        "messages": messages,
    }
    # Local models combine vision + tool-calling unreliably — observed hallucinating
    # irrelevant tool calls instead of ever describing the image. Image-attached
    # turns are vision-only for now; revisit once a stronger model makes this
    # combination reliable (same reasoning _maybe_summarize already applies).
    if not image_b64:
        kwargs["tools"] = _select_tools(_gate_text(message, history))
        kwargs["tool_choice"] = "auto"
    if settings.llm_provider == "ollama":
        kwargs["api_base"] = settings.ollama_base_url
        kwargs["think"] = False

    state = _ChatState(session_id=session_id, kwargs=kwargs, remote=remote, origin=origin)
    return await _run_rounds(state)


async def resolve_approval(approval_id: str, approved: bool) -> ChatResult:
    pending = _PENDING.pop(approval_id, None)
    if pending is None:
        raise ValueError("No such pending approval — it may have expired or already been resolved.")

    tc = pending.tool_call
    name = tc.function.name
    args = json.loads(tc.function.arguments)

    state = pending.state
    if approved:
        result = await _run_tool(name, args)
        state.tools_used.append(name)
        _append_tool_result(state, tc, name, result)
        await memory.log_tool_call(
            name, state.origin, _audit_detail(name, args), session_id=state.session_id
        )
    else:
        # Denial text is plain text, never the screenshot special-case payload —
        # append directly rather than through _append_tool_result.
        result = f"User denied permission to run {name}."
        state.kwargs["messages"].append({"role": "tool", "tool_call_id": tc.id, "content": result})
        await memory.log_tool_call(
            name, state.origin, _audit_detail(name, args), status="denied", session_id=state.session_id
        )

    next_pending = await _process_tool_calls(state, pending.remaining)
    if next_pending is not None:
        return next_pending
    return await _run_rounds(state)
