# Architecture
Browser (frontend/app.js, hash routes) -> FastAPI (/api/*) -> ai_engine (risk scoring on pandas data) and SQLite (inspections).
- On startup the backend loads data from `data/<DATA_SOURCE>/`, validates and cleans it, and scores every store-product pair once.
- Inspections live in SQLite. Dashboard numbers combine engine output with inspection status, so completing an inspection changes the dashboard.
- `score_series()` in `ai_engine/risk_engine.py` is the single place to swap in a trained model later. Keep the same output keys.
- Path to PostgreSQL: replace `db()` in backend/app.py with a SQLAlchemy session; the table has 9 columns.
