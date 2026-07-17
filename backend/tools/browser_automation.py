import asyncio
import base64

_playwright_instance = None
_browser_instance = None
_page_instance = None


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


async def browser_state() -> dict:
    return await asyncio.to_thread(_browser_state_sync)


async def browser_navigate(url: str) -> str:
    return await asyncio.to_thread(_browser_navigate_sync, url)


async def browser_click(selector: str) -> str:
    return await asyncio.to_thread(_browser_click_sync, selector)


async def browser_fill(selector: str, value: str) -> str:
    return await asyncio.to_thread(_browser_fill_sync, selector, value)


async def browser_submit() -> str:
    return await asyncio.to_thread(_browser_submit_sync)


async def browser_get_text() -> str:
    return await asyncio.to_thread(_browser_get_text_sync)


async def browser_close() -> str:
    return await asyncio.to_thread(_browser_close_sync)
