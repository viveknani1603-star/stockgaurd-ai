# START HERE (StockGuard AI)

## Run it (Windows PowerShell, from this folder)
```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m uvicorn backend.app:app --port 8000
```
Open http://127.0.0.1:8000 in your browser. (Mac/Linux: `source .venv/bin/activate` instead of the activate line.)
Shortcut: run `scripts\start.bat`.

## Sign in (Supabase)
Sign-in uses Supabase Auth with email and password; the app itself no longer stores any passwords.
1. Create a project at supabase.com, then fill `.env`: `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, `SUPABASE_JWT_SECRET` (all under Settings -> API in the dashboard).
2. Apply the schema once: `supabase db push` (or paste `supabase/migrations/20260101000000_profiles_stores_rls.sql` and then `supabase/seed.sql` into the SQL editor).
3. Create your users in Authentication -> Users (email + password). Each new user automatically gets a `staff` profile; promote them with SQL such as `update public.profiles set role='admin' where email='you@example.com';` and set `store_id` (S01..S08) for managers/staff.
4. Restart the server; the login page appears once Supabase is configured. Until then the app shows a setup message.
Telugu: Supabase lo email/password tho login; roles admin dashboard SQL tho set cheyyali.

## Check it works
```
python -m pytest -q
```
You should see `29 passed`.

## Daily data uploads (new)
1. Sign in as an admin or a store manager, open **Data Management**.
2. Choose the store and business date, pick the store's daily CSV (columns: `store_id, sku, date, sales, on_hand`, optional `receipts, promo, festival`; the official dataset can be mapped via `data/<source>/column_map.json`), click **Preview**, read the validation summary, then **Import**.
3. Invalid rows and duplicates are never silently dropped: they are logged per batch, and the Errors button downloads a CSV report. Importing the same store/SKU/date twice skips duplicates; tick correction mode to replace rows, which keeps an audit of previous values.
4. Every import reruns the risk engine and refreshes the dashboard, which now shows the data date, last import time, last analysis time and missing-data warnings.
5. Admins can also click **Run daily job now** (idempotent per business date) or enable the background scheduler with `ENABLE_SCHEDULER=true` plus `SCHEDULER_INTERVAL_MINUTES`. For Windows Task Scheduler instead, call `POST /api/jobs/run` with an admin token.
6. Excel (`.xlsx`) uploads need `pip install openpyxl`; CSV works out of the box.
Telugu: Rojuki file upload cheyyi, preview chusi import; automatic ga dashboard update avutundi.

## What to try in the demo (about 3 minutes)
1. **Dashboard**: see high-risk count, charts, alerts. Note the DEMO DATA badge (top right).
2. **Inspection Centre**: search "toor", sort, filter. Click a row.
3. **Product page**: read "Why this was flagged". Click **Assign inspection**.
4. **Inspections** page: **Update**, choose status Completed (it asks for an outcome), save.
5. Go back to **Dashboard**: the high-risk number dropped by one.
6. **Retail Scenarios**: eight real-world cases. **Business Impact**: change assumptions.

## Troubleshooting
- `ModuleNotFoundError`: you forgot to activate the virtual environment, or skipped `pip install -r requirements.txt`.
- Port already in use: change `--port 8000` to `--port 8001`.
- Blank page / "Cannot reach the server": the backend is not running. Start it and refresh.
- To reset your inspections: stop the server and delete `database/stockguard.db`.
- To regenerate demo data: `python scripts/generate_demo_data.py`.

## Honest status
Verified: engine and API tests pass, and the main screens and inspection workflow were clicked through in a headless browser.
Not verified: behaviour on the official dataset (not available here), and any model accuracy. See docs/LIMITATIONS.md.
