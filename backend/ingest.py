"""Daily data ingestion for StockGuard AI.

Storage model (no duplicate systems):
- SQLite (the app's own database) is the operational store for uploaded daily records,
  import batches, validation errors, the correction audit trail, analysis runs and job runs.
- When Supabase service credentials are configured, the same rows are mirrored best-effort
  into the Supabase tables created by supabase/migrations/20260102000000_ingestion.sql.
  Without credentials the mirror is skipped and reported as not connected; nothing is faked.

File format support: CSV fully (text sniffed, never trusting the extension). XLSX is accepted
only when openpyxl is installed; otherwise the caller gets a clear actionable error.
"""
import datetime as dt, io, json, os
import pandas as pd

from ai_engine.data_loader import REQUIRED, OPTIONAL_DEFAULTS   # reuse the loader's schema rules

MAX_BYTES_DEFAULT = 10 * 1024 * 1024
NUMERIC = ("sales", "on_hand", "receipts", "promo", "festival")


class IngestError(Exception):
    """Rejected file or request; message is safe to show to the user."""


def _now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def init_tables(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS import_batches(id INTEGER PRIMARY KEY AUTOINCREMENT,
      store_id TEXT NOT NULL, business_date TEXT NOT NULL, filename TEXT NOT NULL, status TEXT NOT NULL,
      rows_total INTEGER NOT NULL, rows_valid INTEGER NOT NULL, rows_invalid INTEGER NOT NULL,
      duplicates_skipped INTEGER NOT NULL DEFAULT 0, replaced INTEGER NOT NULL DEFAULT 0,
      created_by TEXT NOT NULL, created_at TEXT NOT NULL, notes TEXT NOT NULL DEFAULT '')""")
    conn.execute("""CREATE TABLE IF NOT EXISTS daily_records(store_id TEXT NOT NULL, sku TEXT NOT NULL,
      business_date TEXT NOT NULL, sales REAL, on_hand REAL, receipts REAL DEFAULT 0, promo INTEGER DEFAULT 0,
      festival INTEGER DEFAULT 0, batch_id INTEGER NOT NULL, imported_at TEXT NOT NULL,
      UNIQUE(store_id, sku, business_date))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS import_errors(id INTEGER PRIMARY KEY AUTOINCREMENT,
      batch_id INTEGER NOT NULL, row_number INTEGER, field TEXT, message TEXT NOT NULL, raw TEXT NOT NULL DEFAULT '')""")
    conn.execute("""CREATE TABLE IF NOT EXISTS record_audit(id INTEGER PRIMARY KEY AUTOINCREMENT,
      store_id TEXT NOT NULL, sku TEXT NOT NULL, business_date TEXT NOT NULL,
      old_sales REAL, old_on_hand REAL, old_receipts REAL, old_promo INTEGER, old_festival INTEGER,
      batch_id INTEGER NOT NULL, changed_at TEXT NOT NULL, changed_by TEXT NOT NULL)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS analysis_runs(id INTEGER PRIMARY KEY AUTOINCREMENT,
      started_at TEXT NOT NULL, finished_at TEXT, status TEXT NOT NULL, records_used INTEGER,
      stores INTEGER, alerts INTEGER, triggered_by TEXT NOT NULL DEFAULT 'system')""")
    conn.execute("""CREATE TABLE IF NOT EXISTS job_runs(id INTEGER PRIMARY KEY AUTOINCREMENT,
      run_date TEXT NOT NULL UNIQUE, status TEXT NOT NULL, message TEXT NOT NULL DEFAULT '',
      started_at TEXT NOT NULL, finished_at TEXT)""")
    conn.execute("CREATE INDEX IF NOT EXISTS daily_records_date_idx ON daily_records(business_date)")
    conn.execute("CREATE INDEX IF NOT EXISTS daily_records_batch_idx ON daily_records(batch_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS import_errors_batch_idx ON import_errors(batch_id)")


# ----------------------------------------------------------------- parsing/validation
def column_map(data_dir, source):
    """Reuse the loader's column_map.json so the official dataset needs no code changes."""
    try:
        p = os.path.join(str(data_dir), source, "column_map.json")
        if os.path.exists(p):
            return json.loads(open(p, encoding="utf-8").read()).get("daily", {})
    except Exception:
        pass
    return {}


def _read_frame(filename: str, raw: bytes):
    """Return a DataFrame or raise IngestError. Extension is a hint; bytes decide the format."""
    if len(raw) > int(os.environ.get("MAX_UPLOAD_MB", "10")) * 1024 * 1024:
        raise IngestError("File is larger than the configured limit.")
    if not raw:
        raise IngestError("The uploaded file is empty.")
    if raw[:2] == b"PK":                                   # zip container: xlsx
        try:
            import openpyxl                                # noqa: F401
        except ImportError:
            raise IngestError("Excel upload needs the 'openpyxl' package. Install it, or upload CSV.")
        try:
            return pd.read_excel(io.BytesIO(raw), sheet_name=0)
        except Exception as e:
            raise IngestError(f"Could not read that Excel file: {e}")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise IngestError("Only CSV (text) or XLSX files are accepted; this file is neither.")
    if "," not in text and "\t" not in text:
        raise IngestError("That file does not look like a CSV table.")
    try:
        return pd.read_csv(io.StringIO(text))
    except Exception as e:
        raise IngestError(f"Could not parse that CSV file: {e}")


def _business_date(value, fallback: str):
    s = str(value or "").strip()[:10]
    try:
        d = dt.date.fromisoformat(s)
        return d.isoformat()
    except Exception:
        return fallback


def _num(value):
    s = str(value).strip() if value is not None else ""
    if s == "" or s.lower() == "nan":
        return None
    try:
        f = float(s)
    except Exception:
        raise ValueError(f"'{s}' is not a number")
    return f


def validate_frame(df: pd.DataFrame, store_id: str, business_date: str, cmap: dict):
    """Return (valid_rows, errors). Missing sales stay missing - never zero, never invented."""
    df = df.rename(columns=cmap or {})
    missing_cols = [c for c in REQUIRED["daily"] if c not in df.columns]
    if missing_cols:
        raise IngestError(f"File is missing required columns {missing_cols}. "
                          f"Expected: store_id, sku, date, sales, on_hand (+ optional receipts, promo, festival).")
    seen, rows, errors = set(), [], []
    for i, rec in enumerate(df.to_dict("records"), start=2):     # +1 header, 1-indexed like a spreadsheet
        raw = {k: (None if pd.isna(v) else v) for k, v in rec.items()}
        errs = []
        sid = str(raw.get("store_id") or store_id).strip()
        sku = str(raw.get("sku") or "").strip()
        if not sku:
            errs.append(("sku", "SKU is empty"))
        if sid != store_id:
            errs.append(("store_id", f"row belongs to store '{sid}' but the upload is for '{store_id}'"))
        bdate = _business_date(raw.get("date"), business_date)
        row = {"store_id": sid, "sku": sku, "business_date": bdate}
        for c in NUMERIC:
            try:
                v = _num(raw.get(c) if c in raw else (OPTIONAL_DEFAULTS["daily"].get(c, 0)))
            except ValueError as e:
                errs.append((c, str(e)))
                v = None
            row[c] = v
        for c in ("receipts", "promo", "festival"):
            if row[c] is None:
                row[c] = OPTIONAL_DEFAULTS["daily"].get(c, 0)
        if errs:
            errors.append({"row_number": i, "problems": errs, "raw": {k: str(v) for k, v in raw.items() if k in REQUIRED["daily"] + list(NUMERIC)}})
            continue
        key = (sid, sku, bdate)
        if key in seen:
            errors.append({"row_number": i, "problems": [("duplicate", "same store/SKU/date appears twice in this file")], "raw": {"sku": sku, "date": bdate}})
            continue
        seen.add(key)
        rows.append(row)
    return rows, errors


def _existing(conn, keys):
    out = set()
    for sid, sku, bd in keys:
        r = conn.execute("SELECT 1 FROM daily_records WHERE store_id=? AND sku=? AND business_date=?", (sid, sku, bd)).fetchone()
        if r:
            out.add((sid, sku, bd))
    return out


def preview(conn, store_id: str, business_date: str, filename: str, raw: bytes, data_dir, source):
    df = _read_frame(filename, raw)
    rows, errors = validate_frame(df, store_id, business_date, column_map(data_dir, source))
    dup = _existing(conn, [(r["store_id"], r["sku"], r["business_date"]) for r in rows])
    sample = rows[:8]
    return {"filename": filename, "store_id": store_id, "business_date": business_date,
            "columns": list(df.columns), "rows_total": int(len(df)), "rows_valid": len(rows),
            "rows_invalid": len(errors), "already_imported": len(dup),
            "sample": sample, "errors": errors[:50], "error_count": len(errors)}


def commit(conn, user, store_id: str, business_date: str, filename: str, raw: bytes, replace: bool, data_dir, source):
    """Insert valid rows once. replace=True performs an audited correction of existing records."""
    df = _read_frame(filename, raw)
    rows, errors = validate_frame(df, store_id, business_date, column_map(data_dir, source))
    cur = conn.execute("""INSERT INTO import_batches(store_id,business_date,filename,status,rows_total,rows_valid,
        rows_invalid,duplicates_skipped,replaced,created_by,created_at) VALUES(?,?,?,?,?,?,?,?,0,?,?)""",
        (store_id, business_date, filename, "committed", int(len(df)), len(rows), len(errors), 0,
         str(user.get("email") or user.get("id")), _now()))
    batch_id = cur.lastrowid
    dup, replaced = 0, 0
    for r in rows:
        old = conn.execute("SELECT * FROM daily_records WHERE store_id=? AND sku=? AND business_date=?",
                           (r["store_id"], r["sku"], r["business_date"])).fetchone()
        if old:
            if not replace:
                dup += 1
                continue
            conn.execute("""INSERT INTO record_audit(store_id,sku,business_date,old_sales,old_on_hand,old_receipts,
                old_promo,old_festival,batch_id,changed_at,changed_by) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (r["store_id"], r["sku"], r["business_date"], old["sales"], old["on_hand"], old["receipts"],
                 old["promo"], old["festival"], batch_id, _now(), str(user.get("email") or user.get("id"))))
            conn.execute("""UPDATE daily_records SET sales=?,on_hand=?,receipts=?,promo=?,festival=?,batch_id=?,imported_at=?
                WHERE store_id=? AND sku=? AND business_date=?""",
                (r["sales"], r["on_hand"], r["receipts"], int(r["promo"] or 0), int(r["festival"] or 0),
                 batch_id, _now(), r["store_id"], r["sku"], r["business_date"]))
            replaced += 1
        else:
            conn.execute("""INSERT INTO daily_records(store_id,sku,business_date,sales,on_hand,receipts,promo,festival,batch_id,imported_at)
                VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (r["store_id"], r["sku"], r["business_date"], r["sales"], r["on_hand"], r["receipts"],
                 int(r["promo"] or 0), int(r["festival"] or 0), batch_id, _now()))
    for e in errors:
        conn.execute("INSERT INTO import_errors(batch_id,row_number,field,message,raw) VALUES(?,?,?,?,?)",
                     (batch_id, e["row_number"], "; ".join(f for f, _ in e["problems"]),
                      "; ".join(m for _, m in e["problems"]), json.dumps(e["raw"])[:500]))
    conn.execute("UPDATE import_batches SET duplicates_skipped=?, replaced=?, notes=? WHERE id=?",
                 (dup, replaced, f"{dup} duplicate rows skipped; {replaced} corrected with audit entries", batch_id))
    return {"batch_id": batch_id, "rows_total": int(len(df)), "rows_valid": len(rows), "rows_invalid": len(errors),
            "duplicates_skipped": dup, "replaced": replaced}


# ----------------------------------------------------------------- status / analysis / jobs
def overlay_rows(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM daily_records ORDER BY imported_at, batch_id")]


def batches(conn, store_id=None):
    q = "SELECT * FROM import_batches" + (" WHERE store_id=?" if store_id else "") + " ORDER BY id DESC LIMIT 100"
    return [dict(r) for r in conn.execute(q, (store_id,) if store_id else ())]


def batch_errors(conn, batch_id):
    rows = [dict(r) for r in conn.execute("SELECT row_number,field,message,raw FROM import_errors WHERE batch_id=? ORDER BY id", (batch_id,))]
    b = conn.execute("SELECT * FROM import_batches WHERE id=?", (batch_id,)).fetchone()
    return dict(b) if b else None, rows


def record_analysis(conn, started, status, records_used, stores, alerts, triggered_by):
    conn.execute("INSERT INTO analysis_runs(started_at,finished_at,status,records_used,stores,alerts,triggered_by) VALUES(?,?,?,?,?,?,?)",
                 (started, _now(), status, records_used, stores, alerts, triggered_by))
    return conn.execute("SELECT * FROM analysis_runs ORDER BY id DESC LIMIT 1").fetchone()


def status(conn, store_id=None):
    q = "SELECT MAX(business_date) d, COUNT(*) n FROM daily_records" + (" WHERE store_id=?" if store_id else "")
    r = conn.execute(q, (store_id,) if store_id else ()).fetchone()
    b = conn.execute("SELECT * FROM import_batches" + (" WHERE store_id=?" if store_id else "") + " ORDER BY id DESC LIMIT 1",
                     (store_id,) if store_id else ()).fetchone()
    a = conn.execute("SELECT * FROM analysis_runs ORDER BY id DESC LIMIT 1").fetchone()
    j = conn.execute("SELECT * FROM job_runs ORDER BY id DESC LIMIT 1").fetchone()
    return {"latest_record_date": r["d"], "imported_rows": r["n"],
            "last_import": dict(b) if b else None, "last_analysis": dict(a) if a else None,
            "last_job": dict(j) if j else None}


def stores_with_data(conn, business_date):
    return [r["store_id"] for r in conn.execute("SELECT DISTINCT store_id FROM daily_records WHERE business_date=?", (business_date,))]


def upsert_job(conn, run_date: str, status: str, message: str, started: str):
    cur = conn.execute("INSERT INTO job_runs(run_date,status,message,started_at) VALUES(?,?,?,?) "
                       "ON CONFLICT(run_date) DO UPDATE SET status=excluded.status, message=excluded.message, started_at=excluded.started_at",
                       (run_date, status, message, started))
    return cur.lastrowid


def finish_job(conn, run_date: str):
    conn.execute("UPDATE job_runs SET finished_at=? WHERE run_date=?", (_now(), run_date))


def job_history(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM job_runs ORDER BY id DESC LIMIT 20")]


# ----------------------------------------------------------------- optional Supabase mirror
def mirror_enabled():
    return bool(os.environ.get("SUPABASE_URL") and os.environ.get("SUPABASE_SERVICE_ROLE_KEY"))


def mirror_batch(batch_summary: dict, rows: list):
    """Best-effort mirror into Supabase. Never raises; returns a status string for the caller."""
    if not mirror_enabled():
        return "supabase mirror skipped (no service credentials)"
    try:
        import httpx
        url = os.environ["SUPABASE_URL"].rstrip("/")
        key = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
        headers = {"apikey": key, "Authorization": f"Bearer {key}", "Prefer": "return=minimal,resolution=ignore-duplicates"}
        b = {k: batch_summary[k] for k in ("batch_id",) if k in batch_summary}
        b.update({"store_id": batch_summary.get("store_id"), "business_date": batch_summary.get("business_date"),
                  "filename": batch_summary.get("filename"), "status": batch_summary.get("status", "committed"),
                  "rows_total": batch_summary.get("rows_total"), "rows_valid": batch_summary.get("rows_valid"),
                  "rows_invalid": batch_summary.get("rows_invalid"), "created_by": batch_summary.get("created_by")})
        httpx.post(f"{url}/rest/v1/import_batches", json=b, headers=headers, timeout=8.0)
        if rows:
            httpx.post(f"{url}/rest/v1/import_records",
                       json=[{**{k: r[k] for k in ("store_id", "sku", "business_date", "sales", "on_hand", "receipts", "promo", "festival")},
                              "batch_id": batch_summary.get("batch_id")} for r in rows], headers=headers, timeout=12.0)
        return "supabase mirror attempted"
    except Exception as e:
        return f"supabase mirror failed: {e}"
