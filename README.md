<div align="center">

# 🧠 AlphaNeuron

### Your Zerodha portfolio. One intelligent, local-first dashboard.

Track multiple Zerodha accounts, understand portfolio-level fundamentals, monitor market sentiment, and follow performance over time — all from a dashboard that runs on your own machine.

<p>
  <img src="https://img.shields.io/badge/status-v1.0.0-2563eb?style=for-the-badge" alt="Version 1.0.0">
  <img src="https://img.shields.io/badge/deployment-local--first-0f766e?style=for-the-badge" alt="Local first">
  <img src="https://img.shields.io/badge/backend-FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white" alt="FastAPI">
  <img src="https://img.shields.io/badge/frontend-React-149eca?style=for-the-badge&logo=react&logoColor=white" alt="React">
  <img src="https://img.shields.io/badge/database-SQLite-003b57?style=for-the-badge&logo=sqlite&logoColor=white" alt="SQLite">
</p>

<p>
  <a href="#-what-alpha-neuron-does">Overview</a> ·
  <a href="#-features">Features</a> ·
  <a href="#-quick-start">Quick start</a> ·
  <a href="#-documentation">Documentation</a> ·
  <a href="#-roadmap">Roadmap</a>
</p>

</div>

---

## 👋 What AlphaNeuron does

AlphaNeuron is a **locally-run portfolio dashboard** for analysing Zerodha equity portfolios. It brings multiple accounts into one view and combines portfolio-level metrics, sector allocation, market indicators, and historical performance.

| Portfolio overview | Market context | Performance |
|---|---|---|
| Combined or account-wise holdings | Major Indian index tiles | Historical portfolio chart |
| Weighted PE, PEG and Beta | Market Mood Index | Daily portfolio snapshots |
| Sector allocation | Live prices and fundamentals | Multiple chart ranges |

> **Local-first by design:** Phase 1 uses a local SQLite database and local login. Your portfolio database and environment configuration are intended to stay on your machine. Do not commit personal portfolio data, `.env` files, broker credentials, or access tokens.

## ✨ Features

- **Multiple Zerodha accounts** — add, delete, filter, and switch between individual or combined account views.
- **Kite Connect integration** — sync holdings and today's trades through the [Kite Connect API](https://kite.trade/docs/connect/v3/).
- **Live market data** — prices and fundamentals via `yfinance` (no API key required for this source).
- **Portfolio-level KPIs** — weighted PE, PEG, and Beta.
- **Sector allocation** — visual breakdown of portfolio exposure.
- **Major market indices** — NIFTY 50, SENSEX, BANK NIFTY, NIFTY IT, and NIFTY 100.
- **Market Mood Index** — sentiment indicator sourced from Tickertape.
- **Performance history** — chart ranges for 1W, 1M, 3M, 6M, 1Y, 3Y, and ALL.
- **Daily snapshots** — scheduled portfolio snapshots at 4:00 pm IST, Monday to Friday.
- **Manual refresh controls** — trigger a snapshot and refresh portfolio data when needed.

## 🧱 Architecture

```mermaid
flowchart LR
    A[Zerodha] <-->|OAuth + REST| B[Kite Connect]
    B <--> C[FastAPI backend]
    D[yfinance] --> C
    E[Tickertape] --> C
    C <--> F[(SQLite)]
    C <--> G[React frontend]
```

**Core stack**

| Layer | Technology |
|---|---|
| Frontend | React, TypeScript, Vite |
| Backend | Python, FastAPI |
| Database | SQLite, SQLAlchemy |
| Broker integration | Zerodha Kite Connect |
| Market data | yfinance |
| Market sentiment | Tickertape scraper |
| Scheduled jobs | APScheduler |
| Optional container runtime | Docker Compose |

## 🚀 Quick start

### Prerequisites

- Python 3.11+
- Node.js 20.19+
- npm
- Optional: Docker and Docker Compose

### Option A — Start the application

From the project root:

```bash
python3 start.py
```

The startup script checks the machine, installs missing dependencies, and starts the application. In VS Code, you can also use the **AlphaNeuron: Start app** task.

### Option B — Run backend and frontend separately

**1. Start the backend**

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

Backend: `http://localhost:8000`  
API documentation: `http://localhost:8000/docs`

**2. Start the frontend** in a separate terminal:

```bash
cd frontend
npm install
npm run dev
```

Frontend: `http://localhost:5173`

Vite proxies `/api/*` requests to the backend on port `8000`.

### 🔐 First-time configuration

1. Create/configure `backend/.env` using the project's environment configuration.
2. Set `KITE_API_KEY` and `KITE_API_SECRET`.
3. Register the same redirect URL in your [Kite developer app](https://developers.kite.trade) and in `KITE_REDIRECT_URL`.
4. Start AlphaNeuron and create an account from the **Account** control.
5. Connect or re-login through **Kite** in the header.
6. Select **Sync from Kite** to load holdings and today's trades.
7. Use **Snapshot** to seed the portfolio performance chart.

The local login defaults are intended for local development. Change the credentials in `backend/.env` before exposing the application beyond your own machine. Never commit `backend/.env`.

## 🔗 Account & Kite flow

AlphaNeuron supports multiple account labels. Each label can be connected to a Zerodha account using Kite Connect.

### Path A — Create an account and connect immediately

1. Open the **Account** switcher in the top-right corner.
2. Enter an account label, such as `Primary`. The label does not need to match your Zerodha user ID.
3. Keep the option to open Zerodha after adding the account enabled.
4. Select **Add**.
5. AlphaNeuron creates the account record and redirects you to Zerodha.
6. Sign in to Zerodha and complete its authentication steps.
7. Zerodha redirects to the registered callback URL. The backend exchanges the one-time `request_token` for an `access_token` and stores the session for that account.
8. Return to AlphaNeuron, open **Kite**, select the account, and choose **Sync from Kite**.

Kite sessions typically need to be refreshed on a later trading day. Use **Kite → Connect / re-login** when the session expires.

### Path B — Create the account label now, connect later

1. Open the **Account** switcher.
2. Enter the account name.
3. Disable the option to open Zerodha immediately.
4. Select **Add**.
5. When ready, use **Kite → Connect / re-login**, then **Sync from Kite**.

### First launch with no accounts

The welcome card offers a way to create a `Primary` account. If Kite is configured, you can choose whether to continue directly to Zerodha sign-in or connect later.

## 🐳 Run with Docker

From the project root:

```bash
docker compose up --build
```

| Service | URL |
|---|---|
| Frontend | `http://localhost:8080` |
| Backend | `http://localhost:8000` |

The SQLite database is persisted at `backend/data/portfolio.db`. Keep this personal database out of Git and protect it with appropriate local backups.

## 🗂️ Project structure

```text
project/
├── backend/
│   ├── app/
│   │   ├── main.py
│   │   ├── config.py
│   │   ├── db.py
│   │   ├── models.py
│   │   ├── schemas/
│   │   ├── routers/
│   │   └── services/
│   │       ├── zerodha_csv.py
│   │       ├── yfinance_client.py
│   │       ├── mmi_scraper.py
│   │       ├── portfolio.py
│   │       ├── performance.py
│   │       └── snapshot_job.py
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── pages/
│   │   ├── components/
│   │   ├── api/
│   │   ├── lib/
│   │   └── types/
│   ├── vite.config.ts
│   └── tailwind.config.js
├── docker-compose.yml
├── start.py
├── SETUP.md
└── README.md
```

## 🔌 Key API endpoints

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/health` | Health / liveness check |
| `GET` | `/api/accounts` | List accounts, including Kite readiness |
| `POST` | `/api/accounts` | Create an account |
| `PUT` | `/api/accounts/{id}/kite-app` | Set or update an account's Kite app credentials |
| `DELETE` | `/api/accounts/{id}` | Delete an account |
| `GET` | `/api/portfolio/summary?accounts=all` | Portfolio KPIs and holdings |
| `GET` | `/api/portfolio/performance?accounts=all&range=3M` | Portfolio performance time series |
| `POST` | `/api/portfolio/snapshot` | Write a portfolio snapshot |
| `GET` | `/api/indices` | Major index data |
| `GET` | `/api/mmi` | Market Mood Index |

## ⚙️ Configuration

The backend reads environment variables, optionally from `backend/.env`.

| Variable | Default | Description |
|---|---|---|
| `APP_NAME` | `AlphaNeuron` | Application name |
| `DATABASE_URL` | `sqlite:///backend/data/portfolio.db` | SQLAlchemy database URL |
| `CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Comma-separated allowed origins |
| `PRICE_CACHE_TTL_SECONDS` | `900` | Price cache lifetime (15 minutes) |
| `INDEX_CACHE_TTL_SECONDS` | `300` | Index cache lifetime (5 minutes) |
| `MMI_CACHE_TTL_SECONDS` | `1800` | MMI cache lifetime (30 minutes) |
| `SNAPSHOT_HOUR_IST` | `16` | Snapshot hour (4 pm IST) |
| `SNAPSHOT_MINUTE_IST` | `0` | Snapshot minute |
| `KITE_API_KEY` | — | Kite developer app key |
| `KITE_API_SECRET` | — | Kite developer app secret — keep private |
| `KITE_REDIRECT_URL` | `http://127.0.0.1:8000/api/kite/callback` | Must match the Kite developer console |
| `KITE_POST_LOGIN_URL` | `http://127.0.0.1:5173` | Frontend URL after Kite login |

## 📊 Data handling notes

- Zerodha symbols such as `RELIANCE-EQ` are normalized to `RELIANCE` and mapped to Yahoo Finance symbols such as `RELIANCE.NS`. BSE holdings use `.BO`.
- Unmatched symbols (for example, newly listed stocks or symbols unavailable from Yahoo Finance) appear in a warning banner and are excluded from totals and weighted KPIs.
- PEG is taken from yfinance when available; otherwise, it is calculated as `trailingPE / (earningsGrowth * 100)`.
- PE, PEG, and Beta are weighted by each holding's current market value.
- The performance chart prefers daily snapshots. Where snapshots are missing, it reconstructs history by replaying stored trades against historical daily closes from yfinance.

## 🧭 Roadmap

Planned Phase 2 work:

- [ ] Detailed analysis: portfolio vs. NIFTY 50 returns, rolling alpha/beta, and per-stock attribution.
- [ ] Allocation optimizer using PyPortfolioOpt (maximum Sharpe and minimum variance).
- [ ] Deeper Kite integration, including scheduled auto-sync once stable.
- [ ] Cloud deployment options and PostgreSQL with proper migrations.
- [ ] Stronger broker credential/session separation, encryption, or a secrets manager.

See [`PROJECT.md`](PROJECT.md) for the broader product vision, architecture, design decisions, and Phase 2 details.

## 🛠️ Troubleshooting

<details>
<summary><strong>yfinance returns None for Indian stocks</strong></summary>

Yahoo Finance can occasionally rate-limit requests. Use **Refresh** or wait for the configured cache period (default: 15 minutes) before retrying.

</details>

<details>
<summary><strong>Market Mood Index displays “—”</strong></summary>

Tickertape may have changed its page structure. Check `backend/app/services/mmi_scraper.py`, especially `_extract_from_html`.

</details>

<details>
<summary><strong>Performance chart is empty</strong></summary>

The chart needs stored trades and/or snapshots. After syncing from Kite, use **Snapshot** to create the first data point. The history builds as snapshots accumulate.

</details>

## 📚 Documentation

- [`SETUP.md`](SETUP.md) — setup and installation details.
- [`PROJECT.md`](PROJECT.md) — master project reference, architecture, data model, API, design decisions, and Phase 2.
- [Kite Connect documentation](https://kite.trade/docs/connect/v3/) — broker integration reference.
- [Kite developer console](https://developers.kite.trade) — app credentials and redirect URL configuration.

---

<div align="center">

**AlphaNeuron v1.0.0**

Built for a clearer view of your portfolio. 🧠

<sub>Local-first portfolio analytics · FastAPI · React · SQLite</sub>

</div>
