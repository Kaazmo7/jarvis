import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor

_playwright_instance = None
_browser_instance = None
_page_instance = None

# Playwright's sync API is greenlet-bound to the thread that starts it —
# calling it from any other thread raises "Cannot switch to a different
# thread". asyncio.to_thread rotates pool threads, so every call here must
# run on this one dedicated browser thread instead.
_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="browser")


async def _run(fn, *args):
    return await asyncio.get_running_loop().run_in_executor(_EXECUTOR, fn, *args)


def _ensure_page():
    global _playwright_instance, _browser_instance, _page_instance
    if _page_instance is None:
        from playwright.sync_api import sync_playwright
        _playwright_instance = sync_playwright().start()
        _browser_instance = _playwright_instance.chromium.launch(headless=False)
        _page_instance = _browser_instance.new_page()
    return _page_instance


def _browser_navigate_sync(url: str) -> str:
    try:
        page = _ensure_page()
        page.goto(url, wait_until="domcontentloaded", timeout=15000)
        return f"Navigated to {url}"
    except Exception as e:
        return f"Error navigating: {e}"


def _browser_click_sync(selector: str) -> str:
    try:
        page = _ensure_page()
        page.click(selector, timeout=5000)
        return f"Clicked: {selector}"
    except Exception as e:
        return f"Error clicking: {e}"


def _browser_fill_sync(selector: str, value: str) -> str:
    try:
        page = _ensure_page()
        page.fill(selector, value, timeout=5000)
        return f"Filled: {selector}"
    except Exception as e:
        return f"Error filling: {e}"


def _browser_submit_sync() -> str:
    try:
        page = _ensure_page()
        page.keyboard.press("Enter")
        return "Submitted form."
    except Exception as e:
        return f"Error submitting: {e}"


def _browser_get_text_sync() -> str:
    _MAX_READ_CHARS = 8000
    try:
        page = _ensure_page()
        text = page.inner_text("body", timeout=5000)
        if len(text) > _MAX_READ_CHARS:
            return text[:_MAX_READ_CHARS] + "\n[truncated]"
        return text or "(no text content)"
    except Exception as e:
        return f"Error getting text: {e}"


def _browser_close_sync() -> str:
    global _playwright_instance, _browser_instance, _page_instance
    if _page_instance is None:
        return "No active browser session."
    try:
        _browser_instance.close()
        _playwright_instance.stop()
    except Exception:
        pass
    _playwright_instance = None
    _browser_instance = None
    _page_instance = None
    return "Browser closed."


def _browser_state_sync() -> dict:
    """Read-only snapshot for the workspace browser panel (Milestone BH):
    where the automation session is and what it sees. Never creates a page —
    an idle backend must not spawn a browser just because the panel opened."""
    if _page_instance is None:
        return {"active": False}
    try:
        return {
            "active": True,
            "url": _page_instance.url,
            "title": _page_instance.title(),
            "screenshot": base64.b64encode(_page_instance.screenshot(type="png")).decode("ascii"),
        }
    except Exception as e:
        return {"active": False, "error": str(e)}


# Milestone BN — the workspace browser panel is drivable by the user (URL bar,
# click-through on the screenshot, typing, scrolling) against the SAME page
# the agent's browser_* tools use. Special keys are allowlisted; anything not
# listed is ignored rather than guessed at.
USER_ACTION_KEYS = {
    "Enter", "Backspace", "Tab", "Delete", "Escape", "Home", "End",
    "PageUp", "PageDown", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight",
}


def _normalized_url(url: str) -> str:
    return url if "://" in url else f"https://{url}"


def _browser_user_action_sync(action: dict) -> dict:
    """One user-driven browser step; always returns {result, state} so the
    panel can repaint immediately. Fail-soft like the tool wrappers — a bad
    page is a result string, not a 500."""
    kind = action.get("kind")
    result = "ok"
    known = {"navigate", "click", "type", "press", "scroll", "back", "reload"}
    try:
        if kind not in known:
            result = f"Unknown action: {kind}"
        elif kind == "navigate":
            url = _normalized_url(str(action.get("url") or "").strip())
            page = _ensure_page()  # the user starting a session from the URL bar is fine
            page.goto(url, wait_until="domcontentloaded", timeout=15000)
        elif _page_instance is None:
            result = "No active browser session."
        elif kind == "click":
            _page_instance.mouse.click(float(action.get("x") or 0), float(action.get("y") or 0))
        elif kind == "type":
            _page_instance.keyboard.type(str(action.get("text") or "")[:1000])
        elif kind == "press":
            key = str(action.get("key") or "")
            if key in USER_ACTION_KEYS:
                _page_instance.keyboard.press(key)
            else:
                result = f"Unsupported key: {key}"
        elif kind == "scroll":
            _page_instance.mouse.wheel(0, float(action.get("dy") or 0))
        elif kind == "back":
            _page_instance.go_back(wait_until="domcontentloaded", timeout=10000)
        elif kind == "reload":
            _page_instance.reload(wait_until="domcontentloaded", timeout=15000)
    except Exception as e:
        result = f"Error: {e}"
    return {"result": result, "state": _browser_state_sync()}


async def browser_user_action(action: dict) -> dict:
    return await _run(_browser_user_action_sync, action)


async def browser_state() -> dict:
    return await _run(_browser_state_sync)


async def browser_navigate(url: str) -> str:
    return await _run(_browser_navigate_sync, url)


async def browser_click(selector: str) -> str:
    return await _run(_browser_click_sync, selector)


async def browser_fill(selector: str, value: str) -> str:
    return await _run(_browser_fill_sync, selector, value)


async def browser_submit() -> str:
    return await _run(_browser_submit_sync)


async def browser_get_text() -> str:
    return await _run(_browser_get_text_sync)


async def browser_close() -> str:
    return await _run(_browser_close_sync)
