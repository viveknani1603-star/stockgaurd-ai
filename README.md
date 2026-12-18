# StockGuard AI: Phantom Stock-Out Detector (prototype)
ZENITH '26 AI Voyage, Retail R1. A local web app that ranks products where the system shows stock but the shelf may be empty, explains why, and tracks the physical inspection.

**Stack:** Python FastAPI + SQLite (inspections), pandas/numpy risk engine, plain HTML/CSS/JS frontend with Chart.js bundled locally (no build step, no cloud, no paid services).

**Why this stack:** fewest moving parts for a beginner under time pressure. One command starts everything. The frontend can be moved to React later; the API stays the same.

## Run
See START_HERE.md. Short version: `pip install -r requirements.txt` then `python -m uvicorn backend.app:app --port 8000`.

## Layout
- `ai_engine/` risk_engine.py (scoring), data_loader.py (validation, missing values)
- `backend/app.py` API + serves the frontend
- `frontend/` index.html, app.js, styles.css, vendor/chart.umd.js
- `data/demo/` synthetic data (clearly labelled DEMO DATA); `data/official/` for the real dataset
- `database/` SQLite file is created here at first run
- `tests/` pytest; `docs/` architecture, dataset integration, security, limitations; `scripts/`

## Config (.env, see .env.example)
`DATA_SOURCE=demo|official`, `DATA_DIR`, `DB_PATH`. Supabase (fill from your project's Settings -> API page): `SUPABASE_URL`, `SUPABASE_ANON_KEY` (public, used by the browser), `SUPABASE_SERVICE_ROLE_KEY` and `SUPABASE_JWT_SECRET` (server-only, never in frontend code or git). Ingestion: `MAX_UPLOAD_MB`, `ENABLE_SCHEDULER`, `SCHEDULER_INTERVAL_MINUTES`, `EXTERNAL_SOURCE_URL` (kept empty until a real POS/inventory source exists). Migrations live in `supabase/migrations/`.

## Status of each feature
Working and verified: dashboard, inspection centre (search, filters, sorting), product investigation, store intelligence, inspection workflow with dashboard updates, scenarios, impact estimate, data quality page, tests; Supabase email/password login implemented end to end (client, token verification middleware, profile-based roles) and role rules enforced on the server in `backend/permissions.py`: admin sees and does everything; manager and staff (Supabase profiles roles) see only their own store's flags, products, store pages, inspections and dashboard numbers; staff cannot assign inspections; only admin can use Business Impact and the Data and model page. RLS policies for profiles and stores are provided in `supabase/migrations/`. Daily ingestion is working and verified offline: CSV preview/import with validation, duplicate prevention, audited corrections, per-batch error reports, import/analysis/job history, dashboard freshness tiles and warnings, and an idempotent daily job endpoint plus optional background scheduler (manager uploads own store, admin anywhere; staff blocked).
Pending real credentials: the Supabase connection itself is NOT yet verified - until SUPABASE_URL, SUPABASE_ANON_KEY, SUPABASE_JWT_SECRET (and SUPABASE_SERVICE_ROLE_KEY for profile lookups) are filled in and the migration is applied, the app shows a setup message instead of a login form, and only the offline test suite runs.
Illustrative: all demo data and the 8 scenarios. Business impact numbers are estimates from stated assumptions.
Needs the official dataset: validating column names (use column_map.json), tuning thresholds, measuring accuracy.
Not built: user-management UI inside the app (create/promote users via the Supabase dashboard for now), an adapter that fetches a real retailer/POS feed (EXTERNAL_SOURCE_URL is reserved but unimplemented), trained ML model, deployment. XLSX uploads additionally require `pip install openpyxl`.
