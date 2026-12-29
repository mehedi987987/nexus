"""
Nexus AI Studio — backend/login_setup.py
========================================

ONE-TIME interactive login helper — ZERO-automation edition.

WHY: Google blocks sign-ins from ANY browser that was started with
automation flags ("This browser or app may not be secure"). So this script
does NOT use Playwright at all. It simply starts your PC's own installed
Google Chrome (or Edge) as a 100% normal browser, pointed at our dedicated
profile folder:

    backend/browser_session/

You log in by hand inside that normal Chrome window — Google sees a
perfectly ordinary browser. After you close it, the saved cookies in that
folder are reused by the main app (which opens the SAME browser through
Playwright, but only AFTER the login is already done).

Login order matters:
  1. Google tab first  -> direct Gmail sign-in. This session cookie covers
     Gemini, AI Studio AND the Suno "Continue with Google" button.
  2. Suno tab after    -> "Continue with Google" and just pick your
     account (no password needed — Google is already signed in).

IMPORTANT: run this script while the main server (backend/main.py) is NOT
running — two processes cannot share the same browser profile at once.

Run:  python backend/login_setup.py      (or double-click login.bat)
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

try:
    import browser_channel as bchannel
except ImportError:  # when run from the repo root instead of the backend dir
    from backend import browser_channel as bchannel

BASE_DIR = Path(__file__).resolve().parent
SESSION_DIR = BASE_DIR / "browser_session"

# SELECTOR/URL MAINTENANCE: tweak these if Google/Suno move their login pages.
# The Google properties come FIRST — sign in there before touching Suno's
# "Continue with Google" button.
LOGIN_URLS = [
    "https://google.com",          # tab 1 — STEP 1: Gmail sign-in happens here
    "https://gemini.google.com/app",   # verify the Google session (optional)
    "https://aistudio.google.com",     # accept the ToS once, if asked
    "https://suno.com",            # STEP 2: 'Continue with Google' -> pick account
]

BANNER = r"""
====================================================================
   N E X U S   A I   S T U D I O   —   O N E - T I M E   L O G I N
====================================================================
Your OWN normal browser is about to open (NOT an automation bot —
that is exactly why Google will accept the login).

  STEP 1 (Google tab):  sign in with your Gmail account. This ONE
      login also covers Gemini AND Google AI Studio.
  STEP 2 (Suno tab):    click 'Continue with Google' and just pick
      your account — no password needed, Google is already in.

If Google ever shows 'Couldn't sign you in', click 'Try again' —
that is Google's extra check, not a browser problem.

After logging in on all tabs:
      >>> CLOSE the browser window completely <<<
      then come back here and press ENTER.

Your cookies are saved permanently into backend/browser_session and
every automation afterwards runs headless — you never log in again.

NOTE: the Nexus server (run.bat) must NOT be running right now.
====================================================================
"""


def find_installed_browser() -> tuple[str | None, str]:
    """Locate the PC's real Chrome or Edge executable (Chrome preferred)."""
    candidates: list[tuple[str, str]] = []
    if os.name == "nt":  # Windows
        candidates += [
            (r"C:\Program Files\Google\Chrome\Application\chrome.exe", "chrome"),
            (r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe", "chrome"),
            (os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"), "chrome"),
            (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", "msedge"),
            (r"C:\Program Files\Microsoft\Edge\Application\msedge.exe", "msedge"),
        ]
    elif sys.platform == "darwin":  # macOS
        candidates += [
            ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "chrome"),
            ("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge", "msedge"),
        ]
    else:  # Linux
        for name, channel in (
            ("google-chrome", "chrome"),
            ("google-chrome-stable", "chrome"),
            ("microsoft-edge", "msedge"),
            ("microsoft-edge-stable", "msedge"),
        ):
            found = shutil.which(name)
            if found:
                candidates.append((found, channel))

    for exe, channel in candidates:
        if exe and os.path.exists(exe):
            return exe, channel
    return None, "chromium"


def open_normal_browser() -> bool:
    """Start a completely normal (non-automation) Chrome/Edge on our profile."""
    exe, channel = find_installed_browser()
    if not exe:
        return False

    channel = "msedge" if "edge" in os.path.basename(exe).lower() else "chrome"
    bchannel.remember_channel(channel)
    print(f"  Browser used: {bchannel.HUMAN_NAMES.get(channel, channel)}\n")

    subprocess.Popen(
        [
            exe,
            f"--user-data-dir={SESSION_DIR}",
            "--no-first-run",
            "--no-default-browser-check",
            "--hide-crash-restore-bubble",
            "--start-maximized",
            *LOGIN_URLS,
        ],
        # Detach: the browser must survive this script's own console handling.
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    return True


def open_with_playwright_fallback() -> None:
    """Only used when neither Chrome nor Edge is installed on the PC."""
    print("  Google Chrome / Microsoft Edge was NOT found on this PC.")
    print("  Falling back to the bundled automation browser — Google may")
    print("  still block its sign-in. Installing Google Chrome is recommended.\n")

    import asyncio
    from playwright.async_api import async_playwright

    async def _run() -> None:
        async with async_playwright() as pw:
            context, channel = await bchannel.launch_persistent_context(
                pw,
                headless=False,
                args=[
                    "--disable-blink-features=AutomationControlled",
                    "--test-type",
                    "--start-maximized",
                    "--no-sandbox",
                ],
                no_viewport=True,
            )
            context.set_default_navigation_timeout(60_000)
            for index, url in enumerate(LOGIN_URLS, start=1):
                if index == 1 and context.pages and context.pages[0].url in ("about:blank", ""):
                    page = context.pages[0]
                else:
                    page = await context.new_page()
                try:
                    await page.goto(url, wait_until="domcontentloaded")
                except Exception as exc:
                    print(f"      (could not load {url}: {exc} — open it manually)")
            await asyncio.to_thread(input, "\n>> Press ENTER after logging in: ")
            await context.close()

    asyncio.run(_run())
    bchannel.remember_channel("chromium")


def main() -> None:
    SESSION_DIR.mkdir(parents=True, exist_ok=True)
    print(BANNER)

    opened = False
    try:
        opened = open_normal_browser()
    except Exception as exc:
        print(f"  (could not start the installed browser directly: {exc})")

    if not opened:
        open_with_playwright_fallback()
    else:
        print("  Browser window opened with 4 tabs. Log in now (Google FIRST, then Suno).")
        try:
            input("\n>> AFTER logging in, CLOSE the browser window, then press ENTER here: ")
        except (EOFError, KeyboardInterrupt):
            print()
        # Give the browser a moment to finish writing cookies when it was closed.
        for _ in range(10):
            time.sleep(0.5)

    saved = bchannel.saved_channel()
    print("\n  Session folder: backend/browser_session")
    print(f"  Browser engine recorded: {saved or 'chromium'}")
    print("  Next step:  run.bat  (or: python backend/main.py)  ->   http://localhost:8000\n")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nLogin setup cancelled.")
    except Exception:
        # NEVER let the console window vanish silently — show the full error
        # and keep the window open until the user has read it.
        import traceback

        print("\n" + "=" * 68)
        print("UNEXPECTED ERROR — screenshot this window and send it to the developer:")
        print("=" * 68)
        traceback.print_exc()
    finally:
        try:
            input("\n>> Press ENTER to close this window: ")
        except (EOFError, KeyboardInterrupt):
            pass
