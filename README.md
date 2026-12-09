# MedPulse AI — Predictive Medicine Supply & MILP Redistribution Platform

**MedPulse AI** prevents healthcare medicine stockouts and avoidable expiry wastage across multi-facility hospital and clinic networks. Running 100% offline with zero external API dependencies, it couples **adaptive FEFO demand forecasting** with a **SciPy HiGHS Integer MILP optimizer**, **net-of-transfer procurement planning**, and **deterministic causal decision intelligence**.

**Live Demo:** https://medpulse-ai-0zfa.onrender.com *(Demo sandbox: `coordinator` / `medpulse-coord`; register a new account or sign in as `admin` / `medpulse-admin` to upload real CSV data)*

---

## App Screenshots

### 1. Command Matrix & AI Decision Intelligence
![Command Matrix](docs/screenshots/command-matrix.png)

### 2. 30-Day FEFO-Coupled Stockout Forecast Drawer
![30-Day FEFO Forecast Drawer](docs/screenshots/forecast-drawer.png)

### 3. MILP-Optimized Redistribution Queue & Net Procurement
![MILP Redistribution Queue](docs/screenshots/redistribution-queue.png)

---

## Core Capabilities

1. **Predictive Stockout Intelligence (FEFO-Coupled):**
   - Adaptive demand model selector (`>=21d` damped Holt linear trend + 7-day seasonality; `7–20d` EWMA; `<7d` or `>40%` zero-demand Croston SBA) with 95% confidence bounds and dynamic safety stock ($SS = z_{0.95} \cdot \sigma \cdot \sqrt{L}$).
   - Simulates day-by-day **FEFO batch depletion** over a 30-day horizon so expiring lots drop out of usable inventory on their expiry date.
2. **Medicine Expiry Intelligence:**
   - Projects local consumption per lot in `expiry_date ASC` order to quantify `at_risk_expiring_units`, value at risk, and concrete actions (`REDISTRIBUTE_PRIORITY`, `CONSUME_FIRST`, `RETURN_OR_DISCOUNT`, `HEALTHY`).
3. **Smart Resource Redistribution (Integer MILP via HiGHS):**
   - Global sparse integer MILP (`scipy.optimize.linprog` with HiGHS) enforcing:
     - Integer transfer units + binary route dispatch indicators (`min_transfer_qty` + fixed dispatch cost to prevent 1-unit micro-transfers)
     - Donor safety floor (never pushes donor below safety coverage)
     - Recipient FEFO absorption cap (never relocates expiry waste)
     - Facility `storage_capacity_units`, cold-chain compatibility, post-transit usable shelf life, max transit distance, and in-transit pipeline stock awareness
4. **Intelligent Net Procurement Planning:**
   - Computes Reorder Point (`ROP = mu_d * L + SS`) on post-redistribution net stock, rounds up to supplier MOQ, and reports exact **dollars saved via redistribution**.
5. **AI Decision Intelligence & 5-View Clinical UI:**
   - Structured causal explanations (`why_happening`, `affected_facilities`, `recommended_actions`, `quantified_impact`) + offline Q&A Copilot.
   - Includes the exact **Facility A / B / C & Medicine X / Y / Z** benchmark (`benchmark_abc`) as the default landing scenario, plus an **8-Facility × 12-Medicine Regional Network** (`regional_network`) and debounced **What-If Crisis Simulator**.

---

## Architecture / Codebase Floorplan

| Subsystem | Path | Responsibility |
| :--- | :--- | :--- |
| **Pure AI & MILP Engine** | `backend/app/engine/` | Framework-agnostic FEFO forecaster, expiry analyzer, global sparse SciPy HiGHS MILP optimizer, MOQ procurement planner, and deterministic causal explainer (`mypy --strict`) |
| **Security & Middleware** | `backend/app/core/` | Startup secret guard, PBKDF2-HMAC-SHA256 hashing, HttpOnly JWT cookies, facility-scoped RBAC, CSP/security headers, and bounded per-IP rate limiter |
| **Persistence & Seeding** | `backend/app/db/`, `backend/app/models/` | SQLAlchemy 2.0 ORM with SQLite WAL mode, `CHECK (quantity >= 0)`, composite indexes, and `benchmark_abc` + `regional_network` datasets |
| **Services & API v1** | `backend/app/services/`, `backend/app/api/v1/` | Bounded LRU snapshot cache (`maxsize=64`), atomic `rowcount == 1` transfer execution, formula-safe CSV import/export, and REST endpoints |
| **Clinical Command Center** | `frontend/src/` | React 19 + strict TypeScript 5-view UI: Command Matrix (+ 30d FEFO Forecast Drawer), Redistribution & POs, Expiry Radar, What-If Simulator, and Ops & AI |

```mermaid
flowchart TB
    subgraph Frontend["Frontend (React 19 + Strict TS + Vite + Tailwind + Recharts)"]
        V1["1. Command Matrix + 30d FEFO Forecast Drawer"]
        V2["2. Redistribution Queue & Net Procurement"]
        V3["3. FEFO Expiry Radar"]
        V4["4. Debounced What-If Crisis Simulator"]
        V5["5. Ops & AI (Offline Q&A, CSV Guard, Audit Log, Demo Personas)"]
    end

    subgraph Backend["FastAPI Backend (/api/v1)"]
        MW["Security Middleware (CSP, X-Frame-Options, No-Sniff, Bounded IP Rate Limiter)"]
        Auth["HttpOnly Cookie JWT + Facility-Scoped RBAC"]
        Svc["Services (Bounded LRU Cache + Atomic SQLite Transfers + CSV Guard)"]
    end

    subgraph Engine["Pure Domain Engine (mypy --strict, Zero Framework Imports)"]
        FC["FEFO-Coupled Adaptive Forecaster"]
        EXP["FEFO Expiry Analyzer"]
        MILP["Global Sparse SciPy HiGHS MILP Optimizer"]
        PROC["MOQ & Net Procurement Planner"]
        XAI["ExplanationProvider Protocol + CausalExplainer & OfflineCopilot"]
    end

    DB[("SQLite WAL Mode + CHECK(quantity >= 0) + AuditLog")]

    Frontend --> MW --> Auth --> Svc
    Svc --> FC & EXP & MILP & PROC & XAI
    Svc --> DB
```

---

## Security & Concurrency Design

- **Authentication & Sessions:** Passwords hashed with `PBKDF2-HMAC-SHA256` (600,000 iterations + per-user cryptographic salt, constant-time `hmac.compare_digest`). JWTs are issued strictly in `HttpOnly; SameSite=Lax` cookies (never stored in `localStorage`).
- **Startup Secret Guard:** Fails fast at startup if `MEDPULSE_SECRET_KEY` is unset outside `DEV_MODE=true`.
- **Facility-Scoped RBAC:** `VIEWER` (read-only), `PHARMACIST` (facility-scoped proposals/CSV imports), `SUPPLY_COORDINATOR` & `ADMIN` (cross-facility transfer execution, procurement approvals, scenario switching).
- **Atomic SQLite Concurrency:** Transfers execute under SQLite WAL mode (`BEGIN IMMEDIATE`) using conditional `UPDATE ... WHERE id = :id AND quantity >= :qty` asserting `rowcount == 1` (HTTP `409 Conflict` on concurrent double-approval), backed by `CHECK (quantity >= 0)` on `inventory_batches`.
- **Ingestion & Header Hardening:** `Content-Security-Policy`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Cache-Control: no-store`, bounded LRU IP rate limiter (direct peer IP, ignoring spoofable `X-Forwarded-For`), 2 MB CSV upload cap, and formula-injection neutralization (`'`, prefixing `= + - @ \t \r`).

---

## Quickstart

### One-Command Dev Launch
```bash
./start.sh
```
- Backend API: `http://127.0.0.1:8000` (OpenAPI docs at `/docs`, `X-Solve-Time-Ms` header on intelligence endpoints)
- Frontend UI: `http://127.0.0.1:5173`

### Demo vs. Real Data Workspaces
- **Demo Sandbox (`workspace = "demo"`):** The 3 demo personas (`coordinator`, `pharmacist_a`, `viewer`) operate strictly inside the pre-seeded demo sandbox (`benchmark_abc` and `regional_network`).
- **Real Data Workspace (`workspace = "real"`):** `admin` and **any new user registered via "New Account (Real Data)"** operate in an isolated Real Data Workspace starting empty of fake records, where evaluators can upload real hospital inventory batch & consumption CSVs (auto-registering new facility/medicine codes) or enter records manually.

| Role | Username | Password | Workspace & Scope |
| :--- | :--- | :--- | :--- |
| `SUPPLY_COORDINATOR` | `coordinator` | `medpulse-coord` | `demo` — Network-wide approvals & scenario switching |
| `PHARMACIST` | `pharmacist_a` | `medpulse-pharm` | `demo` — Scoped to Facility A (`FAC-A`) |
| `VIEWER` | `viewer` | `medpulse-view` | `demo` — Read-only auditor |
| `ADMIN` | `admin` | `medpulse-admin` | `real` — Real Data Workspace administrator |

---

## Verification & Observed Benchmark

### Backend (`backend/`)
```bash
cd backend
uv run ruff check .
uv run mypy --strict app
uv run pytest --cov=app --cov-report=term-missing --cov-fail-under=90 -v
```
- **50-Facility × 50-Medicine Scale Benchmark (2,500 pairs):** `459.30 ms` end-to-end (forecasts + expiry + global sparse HiGHS MILP producing `499` integer transfers + procurement + causal explanations). Live `benchmark_abc` API solve latency: `15.74 ms`.
- **Test Coverage:** 19 automated tests with 92% backend line coverage, covering adaptive model selection, FEFO-coupled expiry stockouts, `benchmark_abc` prompt verification, recipient absorption cap, cold-chain/storage/pipeline constraints, 50×50 `<500 ms` benchmark, startup fail-fast secret check, PBKDF2 hashing, HttpOnly cookie auth, facility-scoped RBAC, concurrent double-approval race (`200` + `409`), security headers on rate-limited responses, and CSV injection / size / non-finite-value validation with transactional rollback.

### Frontend (`frontend/`)
```bash
cd frontend
npm run lint
npm run typecheck
npm run test:coverage
npm run build
```
- **UI Verification:** 9 component tests covering matrix drill-down, RBAC affordances, real-data onboarding, destructive-action confirmation, forecast-dialog focus restoration, and simulator failure labeling. The chart-heavy forecast drawer is lazy-loaded separately from the initial application bundle.
- **CI:** `.github/workflows/verify.yml` runs all backend and frontend quality, test, coverage, build, and dependency-audit gates on pushes and pull requests.
