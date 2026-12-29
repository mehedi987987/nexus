# ⚡ Nexus AI Studio

An all-in-one, **browser-automated AI studio** that runs entirely on your own machine.
It drives the *original* web interfaces of **Google Gemini**, **Google AI Studio (TTS)** and
**Suno AI** with **Playwright** — no official or paid API keys — and ships with an integrated
**Suno Song Downloader**.

| Feature | What it does | Endpoint |
|---|---|---|
| 💬 **Gemini LLM Chat** | Sends your prompt to the real Gemini web UI and streams back the reply | `POST /api/chat` |
| 🔊 **AI Studio Voice (TTS)** | Generates speech (Puck, Kore, Charon, Fenrir, …) and captures the audio file | `POST /api/tts` |
| 🎵 **Suno AI Music** | Creates a song in Custom/Simple mode, captures the share link + MP3 stream URL | `POST /api/music` |
| ⬇️ **Suno Song Downloader** | Embedded MP3/MP4/Lyrics downloader (with human-verification slider) in the Music tab | frontend |
| 🩺 **Live status** | Sidebar connection indicator polling the backend | `GET /api/health` |

## 📦 Delivering to another PC (client handover)

This is a local program — each PC that runs it does its own one-time setup + its own
login. Double-click helpers are included so nobody needs to type commands:

| File | Who runs it | What it does |
|---|---|---|
| `setup.bat` | once | Installs everything (venv, packages, Chromium) automatically |
| `login.bat` | once | Opens the visible browser for the one-time login |
| `run.bat` | daily | Starts the server and opens http://localhost:8000 |
| `make_zip.bat` | developer | Builds `Nexus-AI-Studio-client.zip` excluding your session/outputs |

**Never send** `backend/browser_session/` (contains your own login cookies), `.venv/`
or `outputs/` to anyone — `make_zip.bat` already excludes them. Bengali handover guide
for the end user: [`CLIENT-GUIDE-BANGLA.md`](CLIENT-GUIDE-BANGLA.md).

## 🧱 Project structure

```text
nexus-ai-studio/
├── backend/
│   ├── main.py              # FastAPI server + all Playwright automation endpoints
│   ├── login_setup.py       # One-time script: visible browser for manual login
│   ├── requirements.txt     # Python dependencies
│   ├── browser_session/     # (created at runtime) persistent Chromium profile — your logins
│   └── outputs/             # (created at runtime) generated .wav/.mp3 files, served at /outputs
├── frontend/
│   └── index.html           # Complete dark-mode dashboard (Tailwind CDN + vanilla JS)
└── README.md
```

## 🚀 Quick start

### 1 — Install dependencies

> Requires **Python 3.10+**. Node.js is *not* needed.

```bash
cd nexus-ai-studio

python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS / Linux:
source .venv/bin/activate

pip install -r backend/requirements.txt
playwright install chromium          # downloads the automation browser (~150 MB)
```

> **Linux servers only:** if Chromium fails to start due to missing system libraries, run
> `playwright install-deps chromium` once (needs sudo).

### 2 — One-time manual login

```bash
python backend/login_setup.py
```

A **visible** Chromium window opens with tabs for **Google**, **Gemini**, **Google AI Studio**
and **Suno**. Log in once in each:

- The **Google** login covers **both** Gemini and AI Studio (Google shares its session across
  all `*.google.com` properties — accept AI Studio's terms once).
- Log in to **Suno** in the last tab.

When every tab is logged in, press **ENTER** in the terminal. Cookies are saved permanently to
`backend/browser_session` and every later automation runs headless — you never log in again.

> ⚠️ Don't run the main server while `login_setup.py` is open — two processes can't share the
> same browser profile.

### 3 — Launch the studio

```bash
python backend/main.py
# or, with auto-reload during development:
uvicorn backend.main:app --reload
```

Open **http://localhost:8000** — the dashboard, API and generated audio are all served from
this single address.

## 🖥️ Using the dashboard

1. **Gemini LLM Chat** — chat history (persisted in your browser), prompt box, typing
   indicator. Press `Enter` to send, `Shift+Enter` for a new line.
2. **AI Studio Voice (TTS)** — script textarea, voice dropdown (Puck, Kore, Charon, Fenrir, …),
   Generate button, HTML5 player + **Download audio file**.
3. **Suno AI Music + Downloader** — style tags + lyrics, **Create Song**, result card with the
   **share link**, a **Copy Link** button and an audio preview. Right below sits the embedded
   **Suno Song Downloader (MP3 / MP4 / Lyrics)** — paste the share link there and complete the
   human-verification slider. If the site refuses embedding, use **Open in New Tab**.

The sidebar shows a live backend indicator (polls `GET /api/health` every 12 s) plus the
browser/session state. `↻ Restart browser` re-launches the automation browser if a session
ever gets stuck.

## 🔌 API reference

```bash
# health / status
curl http://localhost:8000/api/health

# Gemini chat
curl -X POST http://localhost:8000/api/chat \
  -H "Content-Type: application/json" -d '{"prompt":"Explain DNS in one sentence"}'

# Text-to-speech
curl -X POST http://localhost:8000/api/tts \
  -H "Content-Type: application/json" -d '{"text":"Hello from Nexus!","voice":"Puck"}'
# -> {"status":"success","audio_url":"/outputs/tts_puck_....wav","file":"...","voice":"Puck"}

# Suno music
curl -X POST http://localhost:8000/api/music \
  -H "Content-Type: application/json" \
  -d '{"lyrics":"[Verse] neon rivers...\n[Chorus] run until morning...","style":"synthwave"}'
# -> {"status":"success","share_link":"https://suno.com/song/<id>","audio_url":"https://...mp3", ...}
```

All errors return `{"status": "error", "detail": "..."}` with an HTTP 4xx/5xx code — the server
never crashes on a selector timeout.

## ⚙️ Configuration (environment variables)

| Variable | Default | Purpose |
|---|---|---|
| `NEXUS_HEADLESS` | `1` | Set `0` to watch the automations run in a visible browser (great for debugging) |
| `NEXUS_GEMINI_URL` | `https://gemini.google.com/app` | Chat target (login from `google.com` covers it) |
| `NEXUS_AISTUDIO_URL` | `https://aistudio.google.com` | TTS target |
| `NEXUS_AISTUDIO_SPEECH_URL` | *(empty)* | Optional direct URL of AI Studio's speech page |
| `NEXUS_SUNO_URL` | `https://suno.com` | Music target |
| `NEXUS_CHAT_TIMEOUT` | `120` | Seconds to wait for a Gemini reply |
| `NEXUS_TTS_TIMEOUT` | `180` | Seconds to wait for generated audio |
| `NEXUS_MUSIC_TIMEOUT` | `300` | Seconds to wait for a finished Suno track |
| `PORT` | `8000` | HTTP port |

## 🔧 Maintenance — when Google/Suno redesign their UI

Automation depends on selectors, and those sites change often. Every UI interaction in
`backend/main.py` is grouped into candidate lists marked with **`# SELECTOR:`** comments
(`CHAT_INPUT_SELECTORS`, `TTS_MODE_SELECTORS`, `SUNO_LYRICS_SELECTORS`, …). If an endpoint
starts returning *"Could not find …"*:

1. Run with `NEXUS_HEADLESS=0` to see exactly where it stalls.
2. Open the target site in your normal browser, inspect the element.
3. Add/update one line in the matching `*_SELECTORS` list — the lists are tried top-to-bottom.

URLs are also overridable via the environment variables above, so an upstream URL change
usually needs **zero** code edits.

## 🩺 Troubleshooting

| Symptom | Fix |
|---|---|
| `Could not start the Chromium browser` | Run `playwright install chromium`; if a session is stuck delete `backend/browser_session` and redo login |
| Google says *"Couldn't sign you in — this browser may not be secure"* | `login.bat` now opens your **real Chrome/Edge**, which Google accepts — make sure Chrome or Edge is installed, click *Try again* once if it still appears |
| `Backend offline` in the sidebar | Start the server: `python backend/main.py` |
| `session missing` in the sidebar | Run `python backend/login_setup.py` once |
| Chat says "could not find the Gemini prompt box" | Not logged in (redo step 2) or UI drift — see *Maintenance* above |
| Suno reports nothing generated | Free-tier limit reached, or you're logged out; also try `NEXUS_MUSIC_TIMEOUT=600` |
| TTS returns no audio | AI Studio speech UI changed — set `NEXUS_AISTUDIO_SPEECH_URL` or update `TTS_*` selectors |
| Downloader iframe blank | The site blocks embedding — use **Open in New Tab** |
| Two browsers fighting over the profile | Only one of `login_setup.py` / `main.py` may run at a time |

## ⚠️ Fair use

Nexus AI Studio automates the free, original web interfaces of Gemini, AI Studio and Suno for
**personal use** — it doesn't bypass payment systems and stores nothing remotely. Respect each
platform's Terms of Service, rate limits and content policies. Selector-based automation can
break at any time; this project is provided as-is, without warranty.
