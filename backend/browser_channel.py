"""
Nexus AI Studio — backend/browser_channel.py
============================================

Chooses WHICH browser engine opens the persistent profile.

Google rejects sign-ins from unbranded automation Chromium builds with
"This browser or app may not be secure". The reliable fix is to open the
profile with the PC's *real, branded* browser instead:

    1. installed Google Chrome      (channel="chrome")
    2. installed Microsoft Edge     (channel="msedge", built into Windows)
    3. Playwright's bundled Chromium (last-resort fallback)

`login_setup.py` writes the winning channel into browser_session/.channel
and `main.py` reuses it, so the profile is ALWAYS opened by the same
browser family (cookies/profile formats must not be mixed).
"""

from __future__ import annotations

from pathlib import Path

SESSION_DIR = Path(__file__).resolve().parent / "browser_session"
CHANNEL_FILE = SESSION_DIR / ".channel"

# Branded browsers pass Google's security check; bundled Chromium is the fallback.
PREFERRED_CHANNELS = ["chrome", "msedge"]

HUMAN_NAMES = {
    "chrome": "Google Chrome (your installed browser)",
    "msedge": "Microsoft Edge (your installed browser)",
    "chromium": "Playwright's bundled Chromium (fallback)",
}


def saved_channel() -> str | None:
    """Channel chosen by a previous run, or None. 'chromium' means no channel."""
    try:
        name = CHANNEL_FILE.read_text(encoding="utf-8").strip()
        if not name or name == "chromium":
            return None
        return name
    except Exception:
        return None


def remember_channel(name: str) -> None:
    try:
        SESSION_DIR.mkdir(parents=True, exist_ok=True)
        CHANNEL_FILE.write_text(name or "chromium", encoding="utf-8")
    except Exception:
        pass


async def launch_persistent_context(pw, *, headless: bool, args, viewport=None,
                                    no_viewport: bool = False):
    """Launch the persistent context, trying channels in a safe order.

    Order: remembered channel -> chrome -> msedge -> bundled Chromium.
    Returns (context, channel) where channel is 'chrome' | 'msedge' | 'chromium'.
    """
    order: list = []
    saved = saved_channel()
    if saved:
        order.append(saved)
    for candidate in PREFERRED_CHANNELS:
        if candidate not in order:
            order.append(candidate)
    order.append(None)  # bundled Chromium fallback

    last_error: Exception | None = None
    for channel in order:
        kwargs: dict = {"headless": headless, "args": list(args)}
        if channel:
            kwargs["channel"] = channel
        if no_viewport:
            kwargs["no_viewport"] = True
        elif viewport:
            kwargs["viewport"] = viewport
        try:
            context = await pw.chromium.launch_persistent_context(str(SESSION_DIR), **kwargs)
            used = channel or "chromium"
            remember_channel(used)
            return context, used
        except Exception as exc:  # channel not installed on this PC -> try next
            last_error = exc
            continue

    raise RuntimeError(
        "Could not launch any browser (tried Google Chrome, Microsoft Edge and "
        f"the bundled Chromium). Last error: {last_error}"
    )
