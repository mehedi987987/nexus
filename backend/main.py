"""
Nexus AI Studio — backend/main.py
=================================

A FastAPI server that drives the *original* web interfaces of:

  • Google Gemini            (LLM chat)            -> POST /api/chat
  • Google AI Studio         (text-to-speech)      -> POST /api/tts
  • Suno AI                  (music generation)    -> POST /api/music
  • health probe             (frontend indicator)  -> GET  /api/health

... using Playwright with a **persistent browser profile** so that the
one-time manual login performed by `backend/login_setup.py` is reused on
every later run — no official/paid API keys required.

Run it:
    python backend/main.py                # serves UI + API on http://localhost:8000
    # or: uvicorn backend.main:app --reload

SELECTOR MAINTENANCE
--------------------
Google and Suno redesign their UIs often. Every UI interaction below is
grouped into `*_SELECTORS` lists marked with a `# SELECTOR:` comment.
The candidates are tried top-to-bottom; if an endpoint suddenly reports
"Could not find ...", add/adjust a selector to match the new markup — no
other code changes are needed.
"""

from __future__ import annotations

import asyncio
import base64
import logging
import os
import re
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, List, Optional, Tuple

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from playwright.async_api import (
    BrowserContext,
    Page,
    TimeoutError as PlaywrightTimeoutError,
    async_playwright,
)
from pydantic import BaseModel, Field

# Shared browser-channel picker: opens the profile with the PC's real
# Chrome/Edge (Google blocks automation Chromium at sign-in), falling back
# to the bundled Chromium only if neither is installed.
try:  # imported as `python backend/main.py` (backend dir on sys.path)
    import browser_channel as _bchannel
except ImportError:  # imported as `uvicorn backend.main:app` from the repo root
    from backend import browser_channel as _bchannel

# ---------------------------------------------------------------------------
# playwright-stealth compatibility shim
# (1.x exposes `stealth_async(page)`, 2.x exposes `Stealth().apply_stealth_async(page)`;
#  both are supported here and stealth is always best-effort — it must never
#  crash an automation run if the package changes again.)
# ---------------------------------------------------------------------------
try:  # playwright-stealth >= 2.0
    from playwright_stealth import Stealth as _StealthClass

    _STEALTH = _StealthClass()

    async def apply_stealth(page: Page) -> None:
        try:
            await _STEALTH.apply_stealth_async(page)
        except Exception:
            pass

except ImportError:  # playwright-stealth 1.x (or not installed at all)
    try:
        from playwright_stealth import stealth_async as _stealth_async

        async def apply_stealth(page: Page) -> None:
            try:
                await _stealth_async(page)
            except Exception:
                pass

    except ImportError:

        async def apply_stealth(page: Page) -> None:
            pass


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent            # .../nexus-ai-studio/backend
ROOT_DIR = BASE_DIR.parent                            # .../nexus-ai-studio
FRONTEND_DIR = ROOT_DIR / "frontend"
OUTPUT_DIR = BASE_DIR / "outputs"                     # generated audio files
SESSION_DIR = BASE_DIR / "browser_session"            # persistent Playwright profile
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
SESSION_DIR.mkdir(parents=True, exist_ok=True)

__version__ = "1.0.0"

HEADLESS = os.getenv("NEXUS_HEADLESS", "1").lower() not in ("0", "false", "no")

CHROMIUM_ARGS = [
    "--disable-blink-features=AutomationControlled",  # hide the WebDriver flag
    "--no-sandbox",                                   # required inside containers
    "--disable-dev-shm-usage",
    "--hide-crash-restore-bubble",                    # no scary "restore pages?" popup
    "--window-size=1440,900",
]
VIEWPORT = {"width": 1440, "height": 900}

# IMPORTANT: the Google login saved by login_setup.py is stored for the whole
# *.google.com domain, so ONE manual login covers Gemini, AI Studio and plain
# google.com. Override any of these via environment variables if the sites move.
GEMINI_URL = os.getenv("NEXUS_GEMINI_URL", "https://gemini.google.com/app")
AI_STUDIO_URL = os.getenv("NEXUS_AISTUDIO_URL", "https://aistudio.google.com")
# Optional direct URL of AI Studio's speech page (escape hatch when the UI moves):
AI_STUDIO_SPEECH_URL = os.getenv("NEXUS_AISTUDIO_SPEECH_URL", "")
SUNO_URL = os.getenv("NEXUS_SUNO_URL", "https://suno.com")

NAV_TIMEOUT_MS = 60_000
CHAT_WAIT_TIMEOUT = float(os.getenv("NEXUS_CHAT_TIMEOUT", "120"))   # seconds
TTS_WAIT_TIMEOUT = float(os.getenv("NEXUS_TTS_TIMEOUT", "180"))     # seconds
MUSIC_WAIT_TIMEOUT = float(os.getenv("NEXUS_MUSIC_TIMEOUT", "300"))  # seconds

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)
logger = logging.getLogger("nexus")


class AutomationError(RuntimeError):
    """Raised when a UI automation step fails (selector drift, missing login, timeout)."""


# ---------------------------------------------------------------------------
# Browser manager — one persistent Chromium context shared by all endpoints
# ---------------------------------------------------------------------------
class BrowserManager:
    """Owns the Playwright driver and the persistent browser context.

    `launch_persistent_context` stores every cookie / localStorage entry inside
    ./browser_session, so the one-time manual login done by login_setup.py is
    transparently reused by all automations.
    """

    def __init__(self) -> None:
        self._pw = None                     # Playwright driver
        self._context: Optional[BrowserContext] = None
        self._lock = asyncio.Lock()
        self.channel: str = "chromium"      # browser engine actually in use

    def is_running(self) -> bool:
        if self._context is None:
            return False
        try:
            browser = self._context.browser
            return bool(browser is None or browser.is_connected())
        except Exception:
            return False

    async def get_context(self) -> BrowserContext:
        async with self._lock:
            if self._context is None or not self.is_running():
                logger.info("Launching persistent browser context (headless=%s) ...", HEADLESS)
                try:
                    if self._pw is None:
                        self._pw = await async_playwright().start()
                    self._context, self.channel = await _bchannel.launch_persistent_context(
                        self._pw,
                        headless=HEADLESS,
                        args=CHROMIUM_ARGS,
                        viewport=VIEWPORT,
                    )
                except Exception as exc:
                    raise AutomationError(
                        "Could not start the browser (tried Chrome, Edge, Chromium). "
                        "Did you run setup.bat / `playwright install chromium`? If a "
                        "previous session is stuck, delete backend/browser_session and "
                        f"run login_setup.py again. ({exc})"
                    ) from exc
                context = self._context
                context.set_default_timeout(30_000)
                context.set_default_navigation_timeout(NAV_TIMEOUT_MS)
                logger.info("Persistent context ready (browser=%s).", self.channel)
            return self._context

    async def new_page(self) -> Page:
        context = await self.get_context()
        page = await context.new_page()
        await apply_stealth(page)
        return page

    async def reset(self) -> None:
        async with self._lock:
            if self._context is not None:
                try:
                    await self._context.close()
                except Exception:
                    pass
                self._context = None

    async def shutdown(self) -> None:
        await self.reset()
        async with self._lock:
            if self._pw is not None:
                try:
                    await self._pw.stop()
                except Exception:
                    pass
                self._pw = None

    def describe(self) -> str:
        if self.is_running():
            return f"running ({self.channel})"
        return f"idle ({self.channel})"


browser_manager = BrowserManager()
# UI automations are serialized: one interaction at a time keeps the shared
# persistent profile stable and avoids tripping bot detection.
AUTOMATION_LOCK = asyncio.Lock()


# ---------------------------------------------------------------------------
# Generic locator helpers
# ---------------------------------------------------------------------------
LocatorSpec = Any  # "css selector" str, or ("role"|"placeholder"|"label"|"text", value[, name])


def to_locator(page: Page, spec: LocatorSpec):
    """Translate a selector spec into a Playwright locator.

    Supports plain CSS/XPath strings plus readable role/placeholder/label/text
    tuples so the candidate lists below stay easy to maintain.
    """
    if isinstance(spec, str):
        return page.locator(spec)
    kind, value = spec[0], spec[1]
    if kind == "role":
        return page.get_by_role(value, name=spec[2])
    if kind == "placeholder":
        return page.get_by_placeholder(value)
    if kind == "label":
        return page.get_by_label(value)
    if kind == "text":
        return page.get_by_text(value)
    raise ValueError(f"Unknown locator spec: {spec!r}")


async def find_first_visible(page: Page, specs: List[LocatorSpec], description: str,
                             timeout_ms: int = 8_000):
    """Try each candidate locator in order; return the first that becomes visible."""
    for spec in specs:
        locator = to_locator(page, spec)
        try:
            await locator.first.wait_for(state="visible", timeout=timeout_ms)
            return locator.first
        except PlaywrightTimeoutError:
            continue
        except Exception:
            continue
    raise AutomationError(
        f"Could not find {description}. Either you are not logged in "
        "(run: python backend/login_setup.py) or the website UI changed — "
        "update the matching '# SELECTOR:' candidate list in backend/main.py."
    )


async def fill_element(page: Page, locator, text: str) -> None:
    """Click + fill a field; falls back to keyboard insertion for stubborn
    contenteditable editors (ProseMirror-style inputs)."""
    await locator.click(timeout=8_000)
    try:
        await locator.fill(text)
    except Exception:
        await page.keyboard.insert_text(text)
    await page.wait_for_timeout(250)


async def dismiss_popups(page: Page) -> None:
    """Best-effort dismissal of cookie banners / welcome dialogs."""
    try:
        await page.keyboard.press("Escape")
    except Exception:
        pass
    # SELECTOR: add new button captions here when Google/Suno introduce new popups.
    captions = ["Accept all", "I agree", "Accept", "Allow all",
                "Got it", "No thanks", "Maybe later", "Done", "Continue"]
    for caption in captions:
        try:
            button = page.get_by_role("button", name=re.compile(re.escape(caption), re.I))
            if await button.count() and await button.first.is_visible():
                await button.first.click(timeout=3_000)
                await page.wait_for_timeout(400)
        except Exception:
            continue


# ---------------------------------------------------------------------------
# Shared audio helpers
# ---------------------------------------------------------------------------
def _ext_for(content_type: str) -> str:
    ct = (content_type or "").lower()
    if "wav" in ct:
        return ".wav"
    if "mpeg" in ct or "mp3" in ct:
        return ".mp3"
    if "ogg" in ct:
        return ".ogg"
    if "flac" in ct:
        return ".flac"
    if "aac" in ct or "m4a" in ct or "mp4" in ct:
        return ".m4a"
    return ""


def _sniff_ext(data: bytes) -> str:
    """Identify an audio container from its magic bytes (fallback when the
    content-type header is missing)."""
    if data[:4] == b"RIFF":
        return ".wav"
    if data[:4] == b"OggS":
        return ".ogg"
    if data[:3] == b"ID3" or (len(data) > 2 and data[0] == 0xFF and (data[1] & 0xE0) == 0xE0):
        return ".mp3"
    if len(data) > 8 and data[4:8] == b"ftyp":
        return ".m4a"
    return ""


def _unique_filename(prefix: str, ext: str) -> str:
    ext = ext or ".mp3"
    return f"{prefix}_{int(time.time() * 1000)}{ext}"


async def _save_audio_response(response, prefix: str) -> Optional[Tuple[str, int]]:
    """Persist an audio/* HTTP response body into backend/outputs/."""
    try:
        content_type = response.headers.get("content-type", "")
        if not content_type.lower().startswith("audio/"):
            return None
        body = await response.body()
        if not body or len(body) < 4_096:  # ignore tiny preflight/range requests
            return None
        ext = _ext_for(content_type) or _sniff_ext(body) or ".mp3"
        filename = _unique_filename(prefix, ext)
        (OUTPUT_DIR / filename).write_bytes(body)
        logger.info("Captured audio response -> %s (%d bytes)", filename, len(body))
        return filename, len(body)
    except Exception:
        return None


BLOB_TO_BASE64_JS = """
async (url) => {
    const res = await fetch(url);
    const buf = await res.arrayBuffer();
    const bytes = new Uint8Array(buf);
    let binary = '';
    const chunk = 0x8000;
    for (let i = 0; i < bytes.length; i += chunk) {
        binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
    }
    return btoa(binary);
}
"""

AUDIO_SOURCES_JS = """
() => Array.from(document.querySelectorAll('audio, video'))
           .map(m => m.currentSrc || m.src)
           .filter(Boolean)
"""


async def _capture_page_audio(page: Page, context: BrowserContext, src: str, prefix: str,
                              referer: Optional[str] = None,
                              default_ext: str = ".mp3") -> Optional[str]:
    """Download audio from an <audio>/<video> element src.

    Handles both `blob:` URLs (fetched inside the page, returned as base64)
    and remote http(s) URLs (fetched with the browser's own cookies).
    """
    data: Optional[bytes] = None
    content_type = ""
    if src.startswith("blob:"):
        b64 = await page.evaluate(BLOB_TO_BASE64_JS, src)
        data = base64.b64decode(b64)
    elif src.startswith("http"):
        headers = {"referer": referer} if referer else None
        response = await context.request.get(src, headers=headers, timeout=60_000)
        if not response.ok:
            return None
        data = await response.body()
        content_type = response.headers.get("content-type", "")
    if not data:
        return None
    ext = _ext_for(content_type) or _sniff_ext(data) or default_ext
    filename = _unique_filename(prefix, ext)
    (OUTPUT_DIR / filename).write_bytes(data)
    logger.info("Captured page audio -> %s (%d bytes)", filename, len(data))
    return filename


async def _download_remote_audio(context: BrowserContext, url: str, dest: Path,
                                 referer: Optional[str] = None) -> bool:
    """Best-effort server-side download of a remote audio file."""
    try:
        headers = {"referer": referer} if referer else None
        response = await context.request.get(url, headers=headers, timeout=60_000)
        if response.ok:
            body = await response.body()
            if body:
                dest.write_bytes(body)
                return True
    except Exception:
        pass
    return False


# ===========================================================================
# FEATURE B — Gemini LLM chat  (POST /api/chat)
# ===========================================================================
CHAT_INPUT_SELECTORS: List[LocatorSpec] = [
    # SELECTOR: Gemini's prompt box. Update here if Google redesigns it.
    "div[role='textbox'][contenteditable='true']",
    "rich-textarea div[role='textbox']",
    "div[role='textbox']",
    "textarea[aria-label*='prompt' i]",
    "textarea",
]

CHAT_SEND_SELECTORS: List[LocatorSpec] = [
    # SELECTOR: the send button (icon buttons usually expose an aria-label).
    ("role", "button", re.compile(r"^send( message)?$", re.I)),
    "button[aria-label*='send' i]",
    "button:has-text('Submit')",
]

CHAT_REPLY_SELECTORS: List[LocatorSpec] = [
    # SELECTOR: container of the model's answer (first match wins and is then
    # reused for both counting and text extraction, so keep them consistent).
    "model-response .markdown",
    "model-response",
    "response-container .markdown",
    ".response-container-content",
    "div[class*='model-response']",
    "message-content",
    ".markdown",
]

CHAT_BUSY_SELECTORS: List[LocatorSpec] = [
    # SELECTOR: the "stop generating" button — visible only while Gemini is
    # still streaming, used to detect that generation has finished.
    "button[aria-label*='stop' i]",
    "button:has(mat-icon[aria-label*='stop' i])",
    "button[aria-label='Stop']",
]


async def _pick_reply_selector(page: Page) -> Optional[str]:
    for selector in CHAT_REPLY_SELECTORS:
        try:
            if await page.locator(selector).count():
                return selector
        except Exception:
            continue
    return None


async def _generation_in_progress(page: Page) -> bool:
    for spec in CHAT_BUSY_SELECTORS:
        try:
            locator = to_locator(page, spec)
            if await locator.count() and await locator.first.is_visible():
                return True
        except Exception:
            continue
    return False


async def _latest_reply_text(page: Page, selector: str) -> str:
    try:
        return (await page.locator(selector).last.inner_text()).strip()
    except Exception:
        return ""


async def run_gemini_chat(prompt: str) -> str:
    """Open Gemini, send the prompt, wait for the streamed answer to finish,
    and extract its text."""
    context = await browser_manager.get_context()
    async with AUTOMATION_LOCK:
        page = await browser_manager.new_page()
        try:
            logger.info("Gemini chat: navigating to %s", GEMINI_URL)
            try:
                await page.goto(GEMINI_URL, wait_until="domcontentloaded", timeout=NAV_TIMEOUT_MS)
            except Exception as exc:
                raise AutomationError(f"Could not load {GEMINI_URL}: {exc}") from exc
            await page.wait_for_timeout(1_500)
            await dismiss_popups(page)

            box = await find_first_visible(
                page, CHAT_INPUT_SELECTORS,
                description="the Gemini prompt box", timeout_ms=25_000,
            )
            await fill_element(page, box, prompt)

            # Baseline: how many model replies exist *before* this turn.
            reply_selector = await _pick_reply_selector(page)
            baseline = (await page.locator(reply_selector).count()) if reply_selector else 0

            # Submit: Enter usually sends; a dedicated send button is the fallback.
            submitted = False
            try:
                await box.press("Enter")
                await page.wait_for_timeout(1_500)
                if await _generation_in_progress(page):
                    submitted = True
            except Exception:
                pass
            if not submitted:
                try:
                    send = await find_first_visible(
                        page, CHAT_SEND_SELECTORS,
                        description="the send button (optional)", timeout_ms=5_000,
                    )
                    await send.click()
                    submitted = True
                except AutomationError:
                    pass
            logger.info("Gemini chat: prompt submitted (baseline=%s)", baseline)

            # Wait for the new reply to appear, stream, and stabilize.
            deadline = time.monotonic() + CHAT_WAIT_TIMEOUT
            last_text, stable_polls = "", 0
            while time.monotonic() < deadline:
                await page.wait_for_timeout(800)
                reply_selector = reply_selector or await _pick_reply_selector(page)
                if not reply_selector:
                    continue
                try:
                    count = await page.locator(reply_selector).count()
                except Exception:
                    continue
                if count <= baseline:
                    continue
                text = await _latest_reply_text(page, reply_selector)
                if not text:
                    continue
                if text == last_text:
                    stable_polls += 1
                else:
                    stable_polls, last_text = 0, text
                still_generating = await _generation_in_progress(page)
                if stable_polls >= 3 and not still_generating:
                    logger.info("Gemini chat: reply captured (%d chars)", len(text))
                    return text
            raise AutomationError(
                f"Gemini did not finish a reply within {CHAT_WAIT_TIMEOUT:.0f}s. "
                "If Google redesigned the response area, update CHAT_REPLY_SELECTORS / "
                "CHAT_BUSY_SELECTORS in backend/main.py, or raise NEXUS_CHAT_TIMEOUT."
            )
        finally:
            try:
                await page.close()
            except Exception:
                pass


# ===========================================================================
# FEATURE C — Google AI Studio text-to-speech  (POST /api/tts)
# ===========================================================================
TTS_MODE_SELECTORS: List[LocatorSpec] = [
    # SELECTOR: how to switch AI Studio into speech/audio generation mode.
    ("role", "button", re.compile(r"generate speech", re.I)),
    ("role", "tab", re.compile(r"speech|audio", re.I)),
    ("role", "menuitem", re.compile(r"speech|audio", re.I)),
    "a[aria-label*='speech' i]",
    "button:has-text('Speech')",
    "a:has-text('Speech')",
]

TTS_VOICE_MENU_SELECTORS: List[LocatorSpec] = [
    # SELECTOR: control that opens the voice picker dropdown, if there is one.
    "button[aria-label*='voice' i]",
    "div[role='listbox']",
    "div[role='combobox']",
    "button:has-text('Voice')",
]

TTS_TEXT_SELECTORS: List[LocatorSpec] = [
    # SELECTOR: the script/prompt textarea on the speech page.
    "textarea[aria-label*='prompt' i]",
    "ms-autosize-textarea textarea",
    "textarea",
    "div[role='textbox']",
]

TTS_RUN_SELECTORS: List[LocatorSpec] = [
    # SELECTOR: the Run / Generate button.
    ("role", "button", re.compile(r"^(run|generate|submit)$", re.I)),
    "button[aria-label*='run' i]",
    "button:has-text('Run')",
    "button:has-text('Generate')",
]


async def _visible(locator) -> bool:
    try:
        return bool(await locator.count()) and await locator.first.is_visible()
    except Exception:
        return False


async def enable_speech_mode(page: Page) -> bool:
    """Click whichever control switches AI Studio into speech mode (best effort)."""
    for spec in TTS_MODE_SELECTORS:
        try:
            locator = to_locator(page, spec)
            if await _visible(locator):
                await locator.first.click(timeout=5_000)
                await page.wait_for_timeout(1_000)
                logger.info("AI Studio: speech mode toggled via %r", spec)
                return True
        except Exception:
            continue
    return False


async def select_voice(page: Page, voice: str) -> bool:
    """Try to select the requested TTS voice chip / dropdown item."""
    candidates = [
        page.get_by_role("button", name=voice, exact=True),
        page.get_by_role("option", name=voice, exact=True),
        page.get_by_role("menuitem", name=voice, exact=True),
        page.get_by_text(voice, exact=True),
    ]

    for candidate in candidates:
        try:
            if await _visible(candidate):
                await candidate.first.click(timeout=4_000)
                logger.info("AI Studio: voice '%s' selected", voice)
                return True
        except Exception:
            continue

    # Voice not directly visible — try opening a dropdown first, then re-check.
    for spec in TTS_VOICE_MENU_SELECTORS:
        try:
            opener = to_locator(page, spec)
            if await _visible(opener):
                await opener.first.click(timeout=3_000)
                await page.wait_for_timeout(700)
                for candidate in candidates:
                    try:
                        if await _visible(candidate):
                            await candidate.first.click(timeout=3_000)
                            logger.info("AI Studio: voice '%s' selected via dropdown", voice)
                            return True
                    except Exception:
                        continue
        except Exception:
            continue
    logger.warning("AI Studio: voice picker for '%s' not found — using UI default.", voice)
    return False


async def run_tts(text: str, voice: str) -> dict:
    """Generate speech on Google AI Studio and capture the resulting audio."""
    context = await browser_manager.get_context()
    async with AUTOMATION_LOCK:
        page = await browser_manager.new_page()
        safe_voice = re.sub(r"[^a-z0-9_-]", "", voice.lower())[:20] or "voice"
        prefix = f"tts_{safe_voice}"
        captured: List[str] = []

        async def on_audio_response(response) -> None:
            saved = await _save_audio_response(response, prefix)
            if saved:
                captured.append(saved[0])

        try:
            page.on("response", on_audio_response)

            target = AI_STUDIO_SPEECH_URL or AI_STUDIO_URL
            logger.info("TTS: navigating to %s", target)
            try:
                await page.goto(target, wait_until="domcontentloaded", timeout=NAV_TIMEOUT_MS)
            except Exception as exc:
                raise AutomationError(f"Could not load {target}: {exc}") from exc
            await page.wait_for_timeout(1_500)
            await dismiss_popups(page)
            enable_speech_mode(page)  # best effort — already-correct page is fine too

            voice_used = voice
            if not await select_voice(page, voice):
                voice_used = f"{voice} (voice picker not found — AI Studio default used)"

            box = await find_first_visible(
                page, TTS_TEXT_SELECTORS,
                description="the AI Studio text input", timeout_ms=20_000,
            )
            await fill_element(page, box, text)

            run_button = await find_first_visible(
                page, TTS_RUN_SELECTORS,
                description="the AI Studio Run/Generate button", timeout_ms=10_000,
            )
            await run_button.click()
            logger.info("TTS: generation triggered, waiting for audio ...")

            # Wait for the audio: network capture first, then <audio> element scan.
            deadline = time.monotonic() + TTS_WAIT_TIMEOUT
            while not captured and time.monotonic() < deadline:
                await page.wait_for_timeout(1_000)
                try:
                    sources = await page.evaluate(AUDIO_SOURCES_JS)
                except Exception:
                    continue
                for src in sources:
                    try:
                        filename = await _capture_page_audio(
                            page, context, src, prefix,
                            referer="https://aistudio.google.com/", default_ext=".wav",
                        )
                    except Exception:
                        filename = None
                    if filename:
                        captured.append(filename)
                        break

            if not captured:
                raise AutomationError(
                    f"No audio was produced within {TTS_WAIT_TIMEOUT:.0f}s. If AI Studio "
                    "changed its speech UI, update the TTS_* selector lists in "
                    "backend/main.py (and consider setting NEXUS_AISTUDIO_SPEECH_URL)."
                )

            # If several audio responses arrived (e.g. chunked streams), keep the largest.
            captured.sort(key=lambda name: (OUTPUT_DIR / name).stat().st_size, reverse=True)
            saved_file = captured[0]
            for extra in captured[1:]:
                try:
                    (OUTPUT_DIR / extra).unlink(missing_ok=True)
                except Exception:
                    pass

            logger.info("TTS: audio ready -> %s", saved_file)
            return {
                "status": "success",
                "audio_url": f"/outputs/{saved_file}",
                "file": saved_file,
                "voice": voice_used,
            }
        finally:
            try:
                page.remove_listener("response", on_audio_response)
            except Exception:
                pass
            try:
                await page.close()
            except Exception:
                pass


# ===========================================================================
# FEATURE D — Suno AI music generation  (POST /api/music)
# ===========================================================================
SUNO_CREATE_NAV_SELECTORS: List[LocatorSpec] = [
    # SELECTOR: sidebar/topbar link that opens the Create page.
    ("role", "link", re.compile(r"^create", re.I)),
    "a[href*='/create']",
    "button:has-text('Create')",
]

SUNO_CUSTOM_MODE_SELECTORS: List[LocatorSpec] = [
    # SELECTOR: the Simple/Custom mode toggle.
    "button:has-text('Custom')",
    ("role", "button", re.compile(r"custom", re.I)),
    "label:has-text('Custom')",
]

SUNO_LYRICS_SELECTORS: List[LocatorSpec] = [
    # SELECTOR: the Lyrics textarea (Custom mode).
    "textarea[placeholder*='lyrics' i]",
    "textarea[aria-label*='lyrics' i]",
    ("placeholder", re.compile(r"lyrics", re.I)),
    "textarea[name*='lyric' i]",
]

SUNO_STYLE_SELECTORS: List[LocatorSpec] = [
    # SELECTOR: the "Style of Music" field (avoid the "Exclude Styles" box).
    "textarea[placeholder*='style' i]:not([placeholder*='exclude' i])",
    "input[placeholder*='style' i]:not([placeholder*='exclude' i])",
    ("placeholder", re.compile(r"^(?!.*exclude).*style", re.I)),
]

SUNO_SIMPLE_PROMPT_SELECTORS: List[LocatorSpec] = [
    # SELECTOR: the single prompt box in Simple mode.
    ("placeholder", re.compile(r"song (idea|description)|describe|prompt", re.I)),
    "textarea[placeholder*='song' i]",
    "textarea",
]

SUNO_CREATE_SELECTORS: List[LocatorSpec] = [
    # SELECTOR: the Create button.
    ("role", "button", re.compile(r"^create\b", re.I)),
    "button:has-text('Create')",
]

_CLIP_FIELDS = {
    "id", "clip_id", "song_id", "title", "status", "audio_url", "audioUrl",
    "audio_src", "source_audio_url", "source_url", "share_url", "tags", "style", "prompt",
}


class SunoClipCollector:
    """Watches every JSON response from suno.com and extracts clip/song dicts.

    Suno's own frontend polls its API while a track renders, so simply
    eavesdropping on those responses is far more robust than scraping DOM.
    """

    def __init__(self) -> None:
        self.clips: dict[str, dict] = {}
        self.media_urls: List[str] = []

    async def on_response(self, response) -> None:
        url = response.url
        try:
            if re.search(r"\.mp3($|\?)|audiopipe|cdn\d*\.suno", url):
                self.media_urls.append(url)
            try:
                content_type = response.headers.get("content-type", "")
            except Exception:
                content_type = ""
            if "json" not in content_type:
                return
            data = await response.json()
            self._extract(data)
        except Exception:
            pass

    def _extract(self, node: Any) -> None:
        stack = [node]
        while stack:
            current = stack.pop()
            if isinstance(current, dict):
                clip_id = current.get("id") or current.get("clip_id") or current.get("song_id")
                audio = (current.get("audio_url") or current.get("audioUrl")
                         or current.get("audio_src") or current.get("source_audio_url")
                         or current.get("source_url"))
                if clip_id or audio:
                    key = str(clip_id or audio)
                    merged = {**self.clips.get(key, {})}
                    for field in _CLIP_FIELDS:
                        value = current.get(field)
                        if value not in (None, ""):
                            merged[field] = value
                    self.clips[key] = merged
                stack.extend(current.values())
            elif isinstance(current, list):
                stack.extend(current)

    def best_clip(self) -> Optional[dict]:
        clips = list(self.clips.values())
        complete = [c for c in clips
                    if c.get("audio_url") and str(c.get("status", "complete")).lower()
                    in ("complete", "streaming")]
        if complete:
            return complete[-1]
        with_audio = [c for c in clips if c.get("audio_url")]
        return with_audio[-1] if with_audio else None


async def _ensure_suno_create_page(page: Page) -> None:
    """Land on the Suno Create screen (handles URL changes / redirects)."""
    try:
        await page.goto(f"{SUNO_URL}/create", wait_until="domcontentloaded", timeout=NAV_TIMEOUT_MS)
    except Exception:
        try:
            await page.goto(SUNO_URL, wait_until="domcontentloaded", timeout=NAV_TIMEOUT_MS)
        except Exception as exc:
            raise AutomationError(f"Could not load {SUNO_URL}: {exc}") from exc
    await page.wait_for_timeout(2_000)
    await dismiss_popups(page)
    if "/create" not in page.url:
        for spec in SUNO_CREATE_NAV_SELECTORS:
            try:
                locator = to_locator(page, spec)
                if await _visible(locator):
                    await locator.first.click(timeout=5_000)
                    await page.wait_for_timeout(1_500)
                    break
            except Exception:
                continue


async def _ensure_custom_mode(page: Page) -> None:
    """Switch to Custom mode when it is not already active (best effort)."""
    try:
        if await page.locator("textarea[placeholder*='lyrics' i]").count():
            return  # lyrics field present -> already in Custom mode
    except Exception:
        pass
    for spec in SUNO_CUSTOM_MODE_SELECTORS:
        try:
            locator = to_locator(page, spec)
            if await _visible(locator):
                await locator.first.click(timeout=4_000)
                await page.wait_for_timeout(900)
                logger.info("Suno: Custom mode enabled.")
                return
        except Exception:
            continue
    logger.info("Suno: Custom mode toggle not found — continuing with current mode.")


async def run_suno_music(lyrics: str, style: str) -> dict:
    """Create a song on Suno and capture its share link + audio stream URL."""
    context = await browser_manager.get_context()
    async with AUTOMATION_LOCK:
        page = await browser_manager.new_page()
        collector = SunoClipCollector()
        try:
            page.on("response", collector.on_response)
            await _ensure_suno_create_page(page)

            style_applied = False
            if style:
                await _ensure_custom_mode(page)
                lyrics_box = await find_first_visible(
                    page, SUNO_LYRICS_SELECTORS,
                    description="the Suno Lyrics field", timeout_ms=15_000,
                )
                await fill_element(page, lyrics_box, lyrics)
                try:
                    style_box = await find_first_visible(
                        page, SUNO_STYLE_SELECTORS,
                        description="the Suno Style of Music field", timeout_ms=6_000,
                    )
                    await fill_element(page, style_box, style)
                    style_applied = True
                except AutomationError:
                    logger.warning("Suno style field not found — appending style to lyrics.")
                    await fill_element(page, lyrics_box, f"{lyrics}\n\nStyle: {style}")
            else:
                box = await find_first_visible(
                    page, SUNO_SIMPLE_PROMPT_SELECTORS,
                    description="the Suno prompt box", timeout_ms=15_000,
                )
                await fill_element(page, box, lyrics)

            collector.media_urls.clear()  # only count audio that appears after Create

            create_button = await find_first_visible(
                page, SUNO_CREATE_SELECTORS,
                description="the Suno Create button", timeout_ms=15_000,
            )
            clicked = False
            for _ in range(3):
                try:
                    await create_button.click(timeout=5_000)
                    clicked = True
                    break
                except Exception:
                    await page.wait_for_timeout(2_000)
            if not clicked:
                raise AutomationError(
                    "Could not click the Suno Create button (it may be disabled — "
                    "check your lyrics/style fields)."
                )
            logger.info("Suno: Create clicked — waiting for the track to render ...")

            # Poll the eavesdropped API responses until the track has audio.
            deadline = time.monotonic() + MUSIC_WAIT_TIMEOUT
            clip: Optional[dict] = None
            while time.monotonic() < deadline:
                await page.wait_for_timeout(2_000)
                clip = collector.best_clip()
                if clip and clip.get("audio_url"):
                    break

            audio_url = (clip or {}).get("audio_url")
            if not audio_url and collector.media_urls:
                audio_url = collector.media_urls[-1]
            clip_id = (clip or {}).get("id") or (clip or {}).get("clip_id")
            title = (clip or {}).get("title")
            share_link = (clip or {}).get("share_url")
            if not share_link and clip_id:
                # SELECTOR/URL: Suno share pages live at /song/<id>.
                share_link = f"https://suno.com/song/{clip_id}"

            if not share_link and not audio_url:
                raise AutomationError(
                    f"No generated track was detected within {MUSIC_WAIT_TIMEOUT:.0f}s. "
                    "Suno may have hit its free-tier limit, or the UI/API changed — "
                    "update the SUNO_* selector lists in backend/main.py."
                )

            note = None
            if not audio_url:
                note = ("The track is still rendering on Suno's side. Use the share link "
                        "with the built-in downloader below in a minute.")

            # Best-effort local copy so the preview player always works.
            local_audio_url = None
            if audio_url:
                local_name = f"suno_{clip_id or int(time.time())}.mp3"
                if await _download_remote_audio(
                    context, audio_url, OUTPUT_DIR / local_name, referer="https://suno.com/"
                ):
                    local_audio_url = f"/outputs/{local_name}"

            status = "success" if audio_url else "partial"
            logger.info("Suno: done (status=%s, audio=%s)", status, bool(audio_url))
            return {
                "status": status,
                "title": title,
                "share_link": share_link,
                "audio_url": audio_url,
                "local_audio_url": local_audio_url,
                "note": note,
            }
        finally:
            try:
                page.remove_listener("response", collector.on_response)
            except Exception:
                pass
            try:
                await page.close()
            except Exception:
                pass


# ===========================================================================
# FastAPI application
# ===========================================================================
@asynccontextmanager
async def lifespan(_: FastAPI):
    logger.info("Nexus AI Studio v%s starting — frontend at %s", __version__, FRONTEND_DIR)
    warmup = asyncio.create_task(_warm_browser())
    yield
    warmup.cancel()
    await browser_manager.shutdown()
    logger.info("Nexus AI Studio shut down cleanly.")


async def _warm_browser() -> None:
    """Pre-launch the persistent context so the first request is instant."""
    try:
        await browser_manager.get_context()
    except Exception as exc:
        logger.warning("Browser warmup skipped: %s", exc)


app = FastAPI(
    title="Nexus AI Studio",
    description=(
        "Browser-automated Gemini chat, Google AI Studio TTS and Suno music "
        "generation — no official API keys required."
    ),
    version=__version__,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(AutomationError)
async def automation_error_handler(_: Request, exc: AutomationError) -> JSONResponse:
    return JSONResponse(status_code=502, content={"status": "error", "detail": str(exc)})


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    details = "; ".join(
        f"{'.'.join(str(p) for p in err.get('loc', []))}: {err.get('msg', 'invalid')}"
        for err in exc.errors()
    )
    return JSONResponse(
        status_code=422,
        content={"status": "error", "detail": f"Invalid request — {details}"},
    )


@app.exception_handler(Exception)
async def unhandled_error_handler(_: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled server error")
    return JSONResponse(
        status_code=500,
        content={"status": "error", "detail": f"Unexpected server error: {exc}"},
    )


# ---- request models -------------------------------------------------------
class ChatRequest(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=8_000)


class TTSRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=8_000)
    voice: str = Field("Puck", max_length=40)


class MusicRequest(BaseModel):
    lyrics: str = Field(..., min_length=1, max_length=8_000)
    style: str = Field("", max_length=400)


# ---- endpoints ------------------------------------------------------------
@app.get("/api/health")
async def health() -> dict:
    session_saved = any(SESSION_DIR.iterdir())
    return {
        "status": "ok",
        "app": "Nexus AI Studio",
        "version": __version__,
        "browser": browser_manager.describe(),
        "session": "saved" if session_saved else "missing — run backend/login_setup.py",
    }


@app.post("/api/chat")
async def api_chat(request: ChatRequest) -> dict:
    """Send a prompt to Gemini through the real web UI and return its reply."""
    try:
        reply = await run_gemini_chat(request.prompt)
    except AutomationError as exc:
        return JSONResponse(status_code=502, content={"status": "error", "detail": str(exc)})
    return {"status": "success", "reply": reply}


@app.post("/api/tts")
async def api_tts(request: TTSRequest) -> dict:
    """Generate speech on Google AI Studio and return a playable file URL."""
    try:
        result = await run_tts(request.text, request.voice)
    except AutomationError as exc:
        return JSONResponse(status_code=502, content={"status": "error", "detail": str(exc)})
    return result


@app.post("/api/music")
async def api_music(request: MusicRequest) -> dict:
    """Create a Suno track and return its share link + audio stream URL."""
    try:
        result = await run_suno_music(request.lyrics, request.style)
    except AutomationError as exc:
        return JSONResponse(status_code=502, content={"status": "error", "detail": str(exc)})
    return result


@app.post("/api/reset-browser")
async def api_reset_browser() -> dict:
    """Maintenance helper: close and relaunch the persistent browser context."""
    await browser_manager.reset()
    return {"status": "success", "browser": "idle"}


# ---- static frontend + generated audio ------------------------------------
@app.get("/", include_in_schema=False)
async def serve_index() -> FileResponse:
    return FileResponse(FRONTEND_DIR / "index.html")


@app.get("/index.html", include_in_schema=False)
async def serve_index_alt() -> FileResponse:
    return FileResponse(FRONTEND_DIR / "index.html")


app.mount("/outputs", StaticFiles(directory=str(OUTPUT_DIR)), name="outputs")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8000")))
