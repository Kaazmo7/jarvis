from typing import Callable

from schedules import schedule_task
from semantic import recall_memory
from skills import list_skills, read_skill, write_skill
from tools.browser import read_page
from tools.browser_automation import (
    browser_click, browser_close, browser_fill,
    browser_get_text, browser_navigate, browser_submit,
)
from tools.calendar import cancel_event, create_event, list_events
from tools.clipboard import get_clipboard, set_clipboard
from tools.computer import list_dir, open_app, read_file, run_code, run_shell, screenshot, write_file
from tools.discord import discord_send
from tools.document import read_document, search_files
from tools.email import draft_email, list_inbox, read_email, send_email
from tools.github import github_create_issue, github_get_pr, github_list_issues, github_list_prs
from tools.homeassistant import (
    control_device, get_device_state, list_devices, set_brightness, set_temperature,
)
from tools.image_gen import generate_image
from tools.search import web_search
from tools.spotify import (
    spotify_next, spotify_now_playing, spotify_pause, spotify_play, spotify_volume,
)
from tools.timers import cancel_timer, list_timers, set_timer
from tools.weather import get_weather

# Maps tool name → async callable.
# Add new tools here as phases are implemented.
TOOLS: dict[str, Callable] = {
    "web_search": web_search,
    "read_page": read_page,
    "get_weather": get_weather,
    "set_timer": set_timer,
    "cancel_timer": cancel_timer,
    "list_timers": list_timers,
    "schedule_task": schedule_task,
    "list_skills": list_skills,
    "read_skill": read_skill,
    "write_skill": write_skill,
    "recall_memory": recall_memory,
    "search_files": search_files,
    "read_document": read_document,
    "browser_navigate": browser_navigate,
    "browser_click": browser_click,
    "browser_fill": browser_fill,
    "browser_submit": browser_submit,
    "browser_get_text": browser_get_text,
    "browser_close": browser_close,
    "list_inbox": list_inbox,
    "read_email": read_email,
    "draft_email": draft_email,
    "send_email": send_email,
    "run_code": run_code,
    "run_shell": run_shell,
    "read_file": read_file,
    "write_file": write_file,
    "list_dir": list_dir,
    "open_app": open_app,
    "screenshot": screenshot,
    "create_event": create_event,
    "list_events": list_events,
    "cancel_event": cancel_event,
    "get_clipboard": get_clipboard,
    "set_clipboard": set_clipboard,
    "spotify_play": spotify_play,
    "spotify_pause": spotify_pause,
    "spotify_next": spotify_next,
    "spotify_volume": spotify_volume,
    "spotify_now_playing": spotify_now_playing,
    "github_list_prs": github_list_prs,
    "github_get_pr": github_get_pr,
    "github_list_issues": github_list_issues,
    "github_create_issue": github_create_issue,
    "discord_send": discord_send,
    "generate_image": generate_image,
    "list_devices": list_devices,
    "get_device_state": get_device_state,
    "control_device": control_device,
    "set_temperature": set_temperature,
    "set_brightness": set_brightness,
}
