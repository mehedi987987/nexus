"""
Nexus AI Studio — backend/login_setup.py
========================================

ONE-TIME interactive login helper.

Launches a *visible* (headless=False) Chromium that uses the SAME persistent
profile directory (backend/browser_session) as the main app. Log in once:

  • Google account  -> covers Gemini chat AND Google AI Studio (TTS);
    Google shares its session cookie across every *.google.com property.
  • Suno account    -> covers music generation + the downloader.

When every tab shows you logged in, press ENTER in this terminal — the
cookies are persisted into backend/browser_session and every later
automation run reuses them silently (fully headless).

IMPORTANT: run this script while the main server (backend/main.py) is NOT
running — two processes cannot share the same browser profile at once.

Run:  python backend/login_setup.py
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from playwright.async_api import async_playwright

BASE_DIR = Path(__file__).resolve().parent
SESSION_DIR = BASE_DIR / "browser_session"

# SELECTOR/URL MAINTENANCE: tweak these if Google/Suno move their login pages.
# The Google login is shared across google.com, gemini.google.com and
# aistudio.google.com — that is why two of the tabs are Google properties.
LOGIN_TABS = [
    ("https://google.com", "Google account — signs you in for Gemini + AI Studio"),
    ("https://gemini.google.com/app", "Gemini — same Google session, verify you are logged in"),
    ("https://aistudio.google.com", "Google AI Studio — same Google session (accept the ToS once)"),
    ("https://suno.com", "Suno AI — log in or create a free account"),
]

# playwright-stealth shim (2.x vs 1.x — best effort, never fatal).
try:  # playwright-stealth >= 2.0
    from playwright_stealth import Stealth as _StealthClass

    _STEALTH = _StealthClass()

    async def _stealth(page) -> None:
        try:
            await _STEALTH.apply_stealth_async(page)
        except Exception:
            pass

except ImportError:  # playwright-stealth 1.x (or not installed)
    try:
        from playwright_stealth import stealth_async as _stealth_async

        async def _stealth(page) -> None:
            try:
                await _stealth_async(page)
            except Exception:
                pass

    except ImportError:

        async def _stealth(page) -> None:
            pass


BANNER = r"""
====================================================================
   N E X U S   A I   S T U D I O   —   O N E - T I M E   L O G I N
====================================================================
A visible Chromium window just opened with the login tabs below.

  1. Google        -> log in with your Google account (covers Gemini
                      AND Google AI Studio — same session cookie).
  2. Gemini        -> confirm you are signed in (no action if tab 1 done).
  3. AI Studio     -> accept the terms of service once, if asked.
  4. Suno          -> log in / create your free Suno account.

When ALL tabs show you logged in, come back here and press ENTER.
Your cookies are saved permanently into backend/browser_session and
every automation afterwards runs headless — you never log in again.

Keep this window open while logging in. Close other apps that use the
same profile (the Nexus server must not be running right now).
====================================================================
"""


async def main() -> None:
    SESSION_DIR.mkdir(parents=True, exist_ok=True)
    print(BANNER)

    async with async_playwright() as pw:
        context = await pw.chromium.launch_persistent_context(
            str(SESSION_DIR),
            headless=False,          # visible on purpose — you log in manually
            args=[
                "--disable-blink-features=AutomationControlled",
                "--start-maximized",
                "--no-sandbox",
            ],
            no_viewport=True,        # let the OS window size apply
        )
        context.set_default_navigation_timeout(60_000)

        for index, (url, why) in enumerate(LOGIN_TABS, start=1):
            # Reuse the blank tab persistent contexts open with, for tab 1.
            if index == 1 and context.pages and context.pages[0].url in ("about:blank", ""):
                page = context.pages[0]
            else:
                page = await context.new_page()
            await _stealth(page)
            print(f"  [{index}] opening {url}  —  {why}")
            try:
                await page.goto(url, wait_until="domcontentloaded")
            except Exception as exc:
                print(f"      (could not load automatically: {exc} — open it manually)")

        await asyncio.to_thread(
            input, "\n>> Press ENTER here AFTER logging in on all tabs: "
        )

        await context.close()

    print("\n  Session saved to backend/browser_session")
    print("  Next step:  python backend/main.py   ->   http://localhost:8000\n")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nLogin setup cancelled — no changes were saved beyond any pages "
              "you already had open.")
