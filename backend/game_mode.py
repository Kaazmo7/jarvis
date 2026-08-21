"""Best-effort local Steam game detection for a user-created gaming scene."""
import asyncio

import psutil

import activity
import events
import memory
from scenes_api import _run

_STEAM_HELPERS = {"steam.exe", "steamwebhelper.exe", "steamservice.exe", "gameoverlayui.exe"}

def _game_running() -> bool:
    steam_pids = {process.pid for process in psutil.process_iter(["name"]) if (process.info.get("name") or "").lower() == "steam.exe"}
    if not steam_pids: return False
    for process in psutil.process_iter(["name", "ppid"]):
        name = (process.info.get("name") or "").lower()
        if name in _STEAM_HELPERS: continue
        parent = process.info.get("ppid")
        # Most games are a child/grandchild of Steam. Limit traversal so an
        # unrelated process with a recycled pid cannot trigger the scene.
        for _ in range(4):
            if parent in steam_pids: return True
            try: parent = psutil.Process(parent).ppid()
            except (psutil.NoSuchProcess, psutil.AccessDenied): break
    return False

async def run() -> None:
    was_running = False
    while True:
        try:
            running = await asyncio.to_thread(_game_running)
            if running and not was_running:
                scene = await memory.find_room_scene_trigger("gaming mode")
                if scene:
                    result = await _run(scene)
                    await activity.record("game_mode", "Gaming mode activated", " ".join(result), "info", "game-mode:start")
                    events.notify()
            was_running = running
            await asyncio.sleep(20)
        except asyncio.CancelledError: return
        except Exception as exc:
            print(f"WARNING: game-mode detection failed: {exc}")
            await asyncio.sleep(60)
