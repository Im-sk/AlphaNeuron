# AlphaNeuron

A locally-run dashboard for analysing your Zerodha equity portfolio — combined across multiple accounts, with portfolio-level KPIs (weighted PE / PEG / Beta), sector allocation, Market Mood Index, major index tiles, and a performance chart over time.

**Phase 1 (this repo):** Single Home dashboard, **local login** (default: user `admin`, password `admin@123` — override in `APP_AUTH_*` in `backend/.env`) and **required [Kite Connect](https://kite.trade/docs/connect/v3/)** for positions (`KITE_*` in `.env`, same **Redirect URL** in the [Kite app](https://developers.kite.trade)). New accounts can **launch Zerodha sign-in** right after you add a name, or you use the **Kite** button in the header for connect / re-login and **Sync from Kite**. See [Account & Kite flow (step by step)](#account--kite-flow-step-by-step) below.
**Phase 2 (planned):** Detailed analysis page, allocation optimizer, cloud deploy (Postgres), optional paid Kite data tier, and **stronger persistence** (split broker credentials / sessions, encryption or secrets manager) when you leave pure local solo use — see [`PROJECT.md`](PROJECT.md) §Phase 2.

> **Run it:** `python3 start.py` (VS Code task **AlphaNeuron: Start app**) checks the machine, installs what is missing and starts the app. Needs Python and Node 20.19+. Details: [`SETUP.md`](SETUP.md) → Quick start.

> **New to the project?** Read [`PROJECT.md`](PROJECT.md) first — it's the master reference for vision, architecture, data model, API, design decisions, and the full setup-from-scratch guide. This README focuses on *running* the app.

## Features

- Multiple Zerodha accounts; add / delete / filter / combined view
- [Kite Connect](https://kite.trade/docs/connect/v3/) to pull holdings and today’s trades (no file upload in the app)
- Live prices + fundamentals via `yfinance` (free, no API key)
- Portfolio-level KPIs: weighted PE, PEG, Beta
- Sector allocation donut
- Major index tiles: NIFTY 50, SENSEX, BANK NIFTY, NIFTY IT, NIFTY 100
- Market Mood Index (scraped from Tickertape)
- Portfolio performance chart with ranges: 1W / 1M / 3M / 6M / 1Y / 3Y / ALL
- Daily portfolio snapshots via APScheduler (4:00 pm IST, Mon-Fri)
- Manual snapshot trigger + full data refresh

## Architecture

```
Zerodha (Kite API)  ─OAuth & REST─>  FastAPI backend  ─(SQLite)─>  React frontend
                                           │
                                           ├─ yfinance (prices, fundamentals, indices)
                                           └─ Tickertape (Market Mood Index scrape)
```

## Quick start (local)

### Prerequisites

- Python 3.11+
- Node.js 20+
- (optional) Docker + Docker Compose

### 1. Backend

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

Backend is now at `http://localhost:8000` with docs at `http://localhost:8000/docs`.

### 2. Frontend

In a separate terminal:

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`. Vite proxies `/api/*` to the backend on port 8000.

### 3. First-time setup (short)

Set `KITE_API_KEY` / `KITE_API_SECRET` in `backend/.env` and register the same **Redirect URL** in your [Kite app](https://developers.kite.trade). Add an account under **Account:** → (optional) you are sent to Zerodha → return here → open **Kite** in the header → **Sync from Kite** to load positions. Use **Snapshot** to seed the performance chart over time. See [Account & Kite flow](#account--kite-flow-step-by-step) for the full path.

### Account & Kite flow (step by step)

This is what happens in the **top-right Account** control (`Account:` and the down-arrow).

#### Path A — New account, then link Zerodha (default when Kite is configured)

1. Click **Account:** (or the current label) to open the **account switcher** panel.
2. In **New account name**, type a label (e.g. `Primary` or a family account name). This is only a **label** in AlphaNeuron; it does not have to match your Zerodha id.
3. (Default) The checkbox to open Zerodha right after add is **on** when Kite is configured. Uncheck to create the label only and use the **Kite** control later.
4. Click **Add** (or **+** with “Add”).

**What the app does**

5. The browser **creates** the new row in the database with that name.
6. The app then **navigates** to Kite’s login: same as **Kite** → “Connect / re-login” in the header — the backend `GET /api/kite/login?account_id=…` redirects to Zerodha.
7. You **log in to Zerodha** (2FA, etc.) and approve the app. Zerodha redirects to your registered **Redirect URL** (must match `KITE_REDIRECT_URL` in `backend/.env` — e.g. `http://127.0.0.1:8000/api/kite/callback`).
8. The backend **exchanges** the one-time `request_token` for an `access_token` and stores it on **that** account, then **redirects** the browser to your app (`KITE_POST_LOGIN_URL`, e.g. `http://127.0.0.1:5173?kite=ok`). You may see a short “Kite session saved…” banner.
9. Open **Kite** in the header → pick the same account → **Sync from Kite** to **pull** holdings and today’s trades. Your dashboard and holdings table update from Kite.
10. Later, if the session expires (typically by next trading day morning), use **Kite** → **Connect / re-login** and sync again.

#### Path B — New account, label only (connect later)

1. Open the **Account** switcher.
2. Type the **new account name**.
3. **Uncheck** the option to open Zerodha immediately.
4. Click **Add** — the account is created; there is **no** redirect. When ready, use **Kite** → **Connect / re-login** and **Sync from Kite** for that account.

#### First run with **no** accounts (empty home)

The welcome card offers **Create 'Primary' & continue** (with the same Kite link checkbox if Kite is configured) or a plain create if it is not. The steps match Path A or B, with a fixed name `Primary`.

#### Ongoing: add another account later

Use the same **Account** → **Add** flow. Each account can be linked via the redirect (Path A) or created as label-only (Path B) and connected later. **Kite** → **Connect** works for re-login and for accounts that are not yet linked.

## Run with Docker

```bash
docker compose up --build
```

- Frontend: `http://localhost:8080`
- Backend: `http://localhost:8000`
- SQLite DB persisted in `backend/data/portfolio.db`

## Project layout

```
project/
  backend/
    app/
      main.py               # FastAPI entrypoint + lifespan
      config.py             # Settings (env-driven)
      db.py                 # SQLAlchemy engine + session
      models.py             # ORM models
      schemas/common.py     # Pydantic response models
      routers/              # accounts, portfolio, market
      services/
        zerodha_csv.py      # Trading symbol normalisation (Kite)
        yfinance_client.py  # quotes / fundamentals / indices + DB cache
        mmi_scraper.py      # Tickertape MMI scraper
        portfolio.py        # Summary aggregation (weighted KPIs, sectors)
        performance.py      # Historical reconstruction (trades + snapshots)
        snapshot_job.py     # APScheduler daily snapshot
    requirements.txt
    Dockerfile
  frontend/
    src/
      pages/Home.tsx
      components/           # KpiCard, IndexTile, MmiGauge, PerformanceChart,
                            # SectorDonut, AccountSwitcher, KiteDialog, HoldingsTable
      api/client.ts
      lib/format.ts
      types/api.ts
    vite.config.ts
    tailwind.config.js
    Dockerfile
  docker-compose.yml
```

## Key endpoints (backend)

| Method | Path | Purpose |
|---|---|---|
| GET  | `/api/health` | Liveness |
| GET  | `/api/accounts` | List accounts (includes `kite_app_ready`) |
| POST | `/api/accounts` | Create account (optional `kite_api_key` / `kite_api_secret` per account) |
| PUT  | `/api/accounts/{id}/kite-app` | Set or change this account’s Kite app key+secret |
| DELETE | `/api/accounts/{id}` | Delete account |
| GET  | `/api/portfolio/summary?accounts=all` | KPIs + holdings detail |
| GET  | `/api/portfolio/performance?accounts=all&range=3M` | Time series for chart |
| POST | `/api/portfolio/snapshot` | Manually write today's snapshot |
| GET  | `/api/indices` | Major index tiles |
| GET  | `/api/mmi` | Tickertape Market Mood Index |

## Configuration

Backend reads env vars (optionally from `backend/.env`):

| Variable | Default | Notes |
|---|---|---|
| `APP_NAME` | `AlphaNeuron` | Shown in API + optional branding |
| `DATABASE_URL` | `sqlite:///backend/data/portfolio.db` | SQLAlchemy URL |
| `CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Comma-separated |
| `PRICE_CACHE_TTL_SECONDS` | `900` | 15 min |
| `INDEX_CACHE_TTL_SECONDS` | `300` | 5 min |
| `MMI_CACHE_TTL_SECONDS` | `1800` | 30 min |
| `SNAPSHOT_HOUR_IST` | `16` | 4 pm IST |
| `SNAPSHOT_MINUTE_IST` | `0` | |
| `KITE_API_KEY` | — | From [Kite app](https://developers.kite.trade); optional |
| `KITE_API_SECRET` | — | Same; never commit |
| `KITE_REDIRECT_URL` | `http://127.0.0.1:8000/api/kite/callback` | **Must** match the Redirect URL in the Kite developer console |
| `KITE_POST_LOGIN_URL` | `http://127.0.0.1:5173` | After login, open this (your Vite URL in dev) |

## Notes on data

- **Zerodha symbols** like `RELIANCE-EQ` are normalized to `RELIANCE` and mapped to Yahoo's `RELIANCE.NS`. BSE holdings use `.BO`.
- **Unmatched symbols** (newly-listed or Yahoo-missing) are shown in a warning banner and excluded from totals / weighted KPIs.
- **PEG**: used directly from yfinance when available, otherwise computed as `trailingPE / (earningsGrowth * 100)`.
- **PE / PEG / Beta** are weighted by each holding's current market value.
- **Performance chart**: prefers daily snapshots; gaps are filled by replaying stored trades (from Kite’s today’s sync and historical rows in `trades`) against historical daily closes from yfinance.

## Phase 2 roadmap

- Detailed Analysis page: portfolio vs. NIFTY 50 returns, rolling alpha / beta, per-stock attribution.
- "Better allocation" optimizer via `PyPortfolioOpt` (max Sharpe, min variance).
- Deeper Kite use (e.g. scheduled auto-sync) once stable.
- Cloud deploy (Fly.io / Railway + Vercel) and **Postgres** with proper migrations.
- **Broker data layout**: optional split of Kite app credentials / sessions from `accounts`, encryption or secrets manager — deferred from Phase 1; see `PROJECT.md` Phase 2.

## Troubleshooting

- **yfinance returning None for Indian stocks**: occasional rate limits. Hit the **Refresh** button or wait ~15 min for the cache to bypass.
- **MMI shows "—"**: Tickertape may have changed the page structure. Check `backend/app/services/mmi_scraper.py` `_extract_from_html`.
- **Performance chart empty**: no stored trades and no snapshots yet. After **Sync from Kite**, use **Snapshot** to build the series; history grows over time.
