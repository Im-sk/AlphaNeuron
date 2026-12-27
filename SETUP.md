# AlphaNeuron — Complete Setup Guide

Personal portfolio intelligence system.

## Quick start (plug and play)

The Python and Node versions the app runs with are the two `needs-` lines in `requirements.txt`; `start.py` asks before installing them with Homebrew.

Needs **Python** and **Node.js 20.19+** (macOS: `brew install python@3.14 node`). Then, from the project folder:

```bash
python3 start.py          # checks this Mac, installs what is missing or changed, starts the app (Ctrl+C stops)
```

Open http://127.0.0.1:5173. The login is in `backend/.env` (`APP_AUTH_USERNAME` / `APP_AUTH_PASSWORD`).

| Command | What it does | VS Code task |
|---|---|---|
| `python3 start.py` | check, install if needed, start | Start app |
| `python3 start.py stop` | stop the app | Stop app |
| `python3 start.py restart` | restart the backend (`--backup`: database copy first) | Restart backend (safe) |
| `python3 start.py setup` | check and install without starting (starting does this anyway) | |
| `python3 start.py setup --fresh` | download all packages again; code and data untouched | |
| `python3 start.py report` | what is wrong on this Mac, without keys, to send for help | |
| `python3 start.py pack` | make a zip for another Mac | Pack for another Mac |
| `python3 start.py logs` | summary of recent problems | |

It's all in `start.py`. It never overwrites an existing `.env`; the only folders it rebuilds are `backend/.venv` and `frontend/node_modules`.

| File | What it is |
|---|---|
| `requirements.txt` (root) | Points to `backend/requirements.txt`, so `pip install -r requirements.txt` works from the root |
| `backend/requirements.txt` | All Python packages, exact pinned versions (runtime) |
| `backend/requirements-dev.txt` | Test tools (pytest) on top of the runtime list |
| `frontend/package.json` + `package-lock.json` | Node packages, exact versions (`npm ci`) |
| `backend/.env.example` | Every setting with comments: login, Kite, Telegram, AI providers. Copied to `backend/.env` by setup |
| `docker-compose.yml` | Optional alternative: `docker compose up --build` → http://localhost:8080. Uses `backend/.env`, `backend/data` and `backend/logs` from this folder. Never run it together with `python3 start.py` (same Telegram bot + database). Not yet tested on this machine. |

## Moving to another Mac

1. On the old Mac: `python3 start.py pack` (VS Code task **Pack for another Mac**). It makes `AlphaNeuron_transfer_….zip` next to the project folder, with the code and a safe copy of the database, plus your keys (`backend/.env`) and tradebooks, so both Macs behave the same (`--no-secrets` leaves them out). Keep the file private.
2. On the new Mac: unzip, then in the folder run `python3 start.py` (VS Code task **Start app**).

Don't copy `backend/.venv` or `frontend/node_modules`: they only work on the Mac that installed them, and macOS blocks copied files such as `rollup.darwin-arm64.node`. If they were copied anyway, or an update changed the package lists, `start.py` notices and installs first (needs internet). Run the app on one Mac only, or both send Telegram messages.

**Company laptops:** if pip or npm are set up to use an internal package mirror, the setup uses that mirror, so make sure you're logged in to it first.

The detailed step-by-step guide below is only needed if the quick start fails.

---

Follow every step in order on a **brand-new Mac**.

---

## What you need before starting

- A Mac running macOS 13 (Ventura) or later
- Terminal access
- The project folder (transferred via USB, AirDrop, or git clone)
- Your Kite Connect API credentials (for live portfolio sync — optional for local use)

---

## Part 1 — System Prerequisites

These are installed **once** on the machine. Skip any step if already installed.

### 1.1 — Xcode Command Line Tools

Required by Homebrew and Python compilation.

```bash
xcode-select --install
```

A popup will appear — click Install and wait (~5 min).

Verify:
```bash
xcode-select -p
# Expected: /Library/Developer/CommandLineTools
```

---

### 1.2 — Homebrew (Mac package manager)

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
```

Follow the prompts. At the end, run the two `eval` and `export` commands it shows you (adds brew to PATH).

Verify:
```bash
brew --version
# Expected: Homebrew 4.x.x
```

---

### 1.3 — Node.js (for the frontend)

```bash
brew install node
```

Verify:
```bash
node --version   # v20.0.0 or higher
npm --version    # 10.0.0 or higher
```

---

### 1.4 — Python 3.12+ (for the backend)

Check if you already have a suitable version:
```bash
python3 --version
```

If it shows 3.12 or higher, skip to Part 2.  
If it shows 3.9 or lower (macOS default), install a newer version:

```bash
brew install pyenv

# Add pyenv to your shell (paste all 4 lines at once):
echo 'export PYENV_ROOT="$HOME/.pyenv"' >> ~/.zshrc
echo 'export PATH="$PYENV_ROOT/bin:$PATH"' >> ~/.zshrc
echo 'eval "$(pyenv init -)"' >> ~/.zshrc
source ~/.zshrc

# Install Python 3.12
pyenv install 3.12.0
pyenv global 3.12.0
```

Verify:
```bash
python3 --version
# Expected: Python 3.12.0
```

---

## Part 2 — Project Setup

Do this from the project root folder (e.g. `/Users/yourname/Documents/Saurav/Project`).

### 2.1 — Backend: Create virtual environment

The virtual environment (`.venv`) isolates all Python packages — nothing is installed system-wide.

```bash
cd /path/to/Project/backend

python3 -m venv .venv
```

Verify:
```bash
ls .venv/bin/python
# Expected: .venv/bin/python
```

---

### 2.2 — Backend: Install all dependencies

```bash
cd /path/to/Project/backend

.venv/bin/pip install -r requirements.txt
```

This installs all 61 packages (FastAPI, SQLAlchemy, pandas, yfinance, etc.)  
at the exact pinned versions. Takes ~3–5 minutes on first run.

Verify:
```bash
.venv/bin/pip list | grep fastapi
# Expected: fastapi  0.136.1
```

---

### 2.3 — Backend: Set up environment variables

```bash
cd /path/to/Project/backend

cp .env.example .env
```

Open `.env` in any text editor and set:

| Variable | What to set |
|----------|-------------|
| `APP_AUTH_USERNAME` | Your login username (default: `admin`) |
| `APP_AUTH_PASSWORD` | Your login password (change from default) |
| `AUTH_JWT_SECRET` | Any long random string (e.g. `openssl rand -hex 32`) |
| `KITE_API_KEY` | From [developers.kite.trade](https://developers.kite.trade) — optional |
| `KITE_API_SECRET` | From Kite Connect — optional |

Everything else can stay as default for local use.

**⚠️ Never commit `.env` to git.** It contains secrets.

---

### 2.4 — Frontend: Install dependencies

```bash
cd /path/to/Project/frontend

npm install
```

This installs React, Vite, TypeScript and all UI libraries into `node_modules/`.  
Takes ~1–2 minutes.

Verify:
```bash
ls node_modules/.bin/vite
# Expected: node_modules/.bin/vite
```

---

## Part 3 — Run the App

### Start everything (recommended)

From the project root:
```bash
cd /path/to/Project

python3 start.py
```

This starts both backend and frontend with auto-restart on crash.

| Service | URL |
|---------|-----|
| Frontend (app UI) | http://localhost:5173 |
| Backend API | http://localhost:8000 |
| API docs | http://localhost:8000/docs |
| Health check | http://localhost:8000/api/health |

---

### Stop the app

Press `Ctrl+C` in the terminal running `start.py`, or:
```bash
lsof -ti:8000 -ti:5173 | xargs kill -9
```

---

### Start manually (alternative)

If you prefer to run backend and frontend in separate terminals:

**Terminal 1 — Backend:**
```bash
cd /path/to/Project/backend
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

**Terminal 2 — Frontend:**
```bash
cd /path/to/Project/frontend
npm run dev
```

---

## Part 4 — First Login

1. Open http://localhost:5173 in your browser
2. Log in with the username/password you set in `.env`
3. The database (`backend/data/portfolio.db`) is created automatically on first run

---

## Part 5 — Kite Connect (for live portfolio sync)

Optional — only needed for live holdings, P&L, and trade sync.

1. Register at [developers.kite.trade](https://developers.kite.trade)
2. Create an app and get your `API Key` and `API Secret`
3. Set the **Redirect URL** in the Kite developer console to: `http://127.0.0.1:8000/api/kite/callback`
4. Add the keys to your `.env` file
5. Go to Portfolio → Connect Kite in the app

---

## Part 6 — Updating dependencies

If new packages are added to the project:

```bash
cd /path/to/Project/backend
.venv/bin/pip install -r requirements.txt
```

If the frontend packages change:
```bash
cd /path/to/Project/frontend
npm install
```

---

## Troubleshooting

### "command not found: brew"
Homebrew PATH not set. Run: `source ~/.zshrc` or restart Terminal.

### "No module named 'app'"
You're running `python` instead of `.venv/bin/python`. Always use `.venv/bin/python` or run through `start.py`.

### Port already in use (8000 or 5173)
```bash
lsof -ti:8000 | xargs kill -9
lsof -ti:5173 | xargs kill -9
```

### pip install fails with "error: legacy-install-failure"
You may need the Xcode tools:
```bash
xcode-select --install
```

### Frontend shows blank page
```bash
cd /path/to/Project/frontend
npm install   # re-install node_modules
npm run dev
```

---

## File structure reference

```
Project/
├── start.py                    ← run this to start everything
├── SETUP.md                    ← this file
├── backend/
│   ├── .env.example            ← copy to .env and fill in secrets
│   ├── .env                    ← your secrets (never commit)
│   ├── requirements.txt        ← all Python dependencies (pinned)
│   ├── .venv/                  ← Python virtual environment (not committed)
│   ├── app/                    ← FastAPI application code
│   └── data/
│       └── portfolio.db        ← SQLite database (auto-created)
└── frontend/
    ├── package.json            ← Node.js dependencies
    ├── node_modules/           ← installed packages (not committed)
    └── src/                    ← React/TypeScript source
```
