"""StockGuard AI backend (FastAPI + SQLite). Run: python -m uvicorn backend.app:app --port 8000"""
import datetime as dt, os, pathlib, sqlite3, sys, threading, time
import pandas as pd
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend import permissions as perm, supabase_auth as sauth   # noqa: E402
from backend import ingest                                     # noqa: E402
from ai_engine.data_loader import load_data, DataError   # noqa: E402
from ai_engine.risk_engine import run_engine, CFG        # noqa: E402


def _env():
    env = dict(DATA_SOURCE="demo", DATA_DIR="data", DB_PATH="database/stockguard.db",
               SUPABASE_URL="", SUPABASE_ANON_KEY="", SUPABASE_SERVICE_ROLE_KEY="", SUPABASE_JWT_SECRET="",
               SUPABASE_AUTH_ALLOW_TEST_TOKENS="",
               MAX_UPLOAD_MB="10", ENABLE_SCHEDULER="false", SCHEDULER_INTERVAL_MINUTES="60",
               EXTERNAL_SOURCE_URL="")
    f = ROOT / ".env"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.split("#")[0].strip()
    for k in env:
        env[k] = os.environ.get(k, env[k])
    return env


ENV = _env()
for _k in ("SUPABASE_URL", "SUPABASE_ANON_KEY", "SUPABASE_SERVICE_ROLE_KEY", "SUPABASE_JWT_SECRET",
           "SUPABASE_AUTH_ALLOW_TEST_TOKENS"):
    os.environ.setdefault(_k, ENV[_k])
DB = ROOT / ENV["DB_PATH"]
STATUSES = ("pending", "in_progress", "completed")
OUTCOMES = {"confirmed_phantom": "Confirmed: shelf empty", "found_on_shelf": "False alarm: stock on shelf",
            "misplaced_found": "Found in wrong place", "delisted_confirmed": "Delisted: empty is intended",
            "data_issue": "Data problem found", "not_checked": "Could not check"}

try:
    DATA = load_data(ROOT / ENV["DATA_DIR"], ENV["DATA_SOURCE"])
except DataError as e:
    raise SystemExit(f"Data problem: {e}")
FLAGS = run_engine(DATA)
FLAG_MAP = {(f["store_id"], f["sku"]): f for f in FLAGS}
STORE_NAMES = DATA.stores.set_index("store_id")["name"].to_dict()


def db():
    DB.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    return c


with db() as c:
    c.execute("""CREATE TABLE IF NOT EXISTS inspections(id INTEGER PRIMARY KEY AUTOINCREMENT, store_id TEXT NOT NULL,
      sku TEXT NOT NULL, status TEXT NOT NULL, assignee TEXT NOT NULL, outcome TEXT, notes TEXT DEFAULT '',
      created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""")

with db() as c:
    ingest.init_tables(c)

app = FastAPI(title="StockGuard AI", docs_url="/api/docs", openapi_url="/api/openapi.json")


PUBLIC_API = {"/api/auth/config"}


@app.middleware("http")
async def require_login(request: Request, call_next):
    path = request.url.path
    if path.startswith("/api/") and path not in PUBLIC_API:
        header = request.headers.get("authorization") or ""
        token = header[7:].strip() if header.lower().startswith("bearer ") else ""
        user = sauth.user_from_token(token) if token else None
        if not user:
            return JSONResponse({"detail": "Please sign in."}, status_code=401)
        request.state.user = user
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    return resp


@app.get("/api/auth/config")
def auth_config():
    """Public bootstrap info for the frontend. Only the public anon key is ever exposed here."""
    return {"configured": sauth.configured(), "supabase_url": ENV["SUPABASE_URL"], "anon_key": ENV["SUPABASE_ANON_KEY"]}


@app.get("/api/auth/me")
def me(request: Request):
    return request.state.user


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def insp_rows():
    with db() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM inspections ORDER BY id DESC")]
    for r in rows:
        r["product_name"] = FLAG_MAP.get((r["store_id"], r["sku"]), {}).get("product_name", r["sku"])
        r["store_name"] = STORE_NAMES.get(r["store_id"], r["store_id"])
        r["outcome_label"] = OUTCOMES.get(r["outcome"] or "", "")
    return rows


def latest_map():
    m = {}
    for r in insp_rows():  # newest first
        m.setdefault((r["store_id"], r["sku"]), r)
    return m


def decorate(f, lm):
    i = lm.get((f["store_id"], f["sku"]))
    suspect = f["prediction"] in ("PHANTOM", "MISPLACED")
    return {**f, "inspection": i, "inspection_status": i["status"] if i else "none",
            "level": "High" if f["risk_score"] >= CFG.high else "Medium" if f["risk_score"] >= CFG.medium else "Low",
            "open_high": bool(suspect and f["risk_score"] >= CFG.high and not (i and i["status"] == "completed"))}


@app.get("/api/meta")
def meta(request: Request):
    user = request.state.user
    quality = DATA.quality if perm.can_view_data_quality(user) else {}   # data-quality detail is admin-only
    return {"source": DATA.source, "is_demo": DATA.source == "demo", "as_of": DATA.as_of, "quality": quality,
            "thresholds": {"high": CFG.high, "medium": CFG.medium}, "outcomes": OUTCOMES}


def scoped(user):
    """Flags, inspections and store names, limited to the stores this user may see."""
    scope = perm.store_scope(user)
    if scope is None:
        return FLAGS, insp_rows(), STORE_NAMES
    names = {scope: STORE_NAMES[scope]} if scope in STORE_NAMES else {}
    return ([f for f in FLAGS if f["store_id"] == scope],
            [i for i in insp_rows() if i["store_id"] == scope], names)


def _dashboard(user):
    fl_all, insp, names = scoped(user)
    lm = latest_map(); fl = [decorate(f, lm) for f in fl_all]
    sus = [f for f in fl if f["prediction"] in ("PHANTOM", "MISPLACED")]
    live = [f for f in fl if f["prediction"] not in ("DELISTED", "DATA_ISSUE")]
    dist = {k: sum(1 for f in live if f["level"] == k) for k in ("High", "Medium", "Low")}
    stores = []
    for sid, name in names.items():
        s = [f for f in fl if f["store_id"] == sid]
        stores.append({"store_id": sid, "name": name, "open_high": sum(f["open_high"] for f in s),
                       "suspects": sum(f["prediction"] in ("PHANTOM", "MISPLACED") for f in s),
                       "open_inspections": sum(1 for i in insp if i["store_id"] == sid and i["status"] != "completed"),
                       "data_issue": any(f["prediction"] == "DATA_ISSUE" for f in s)})
    d = DATA.daily.merge(DATA.products[["sku", "status"]], on="sku")
    scope = perm.store_scope(user)
    if scope is not None:
        d = d[d["store_id"] == scope]
    d = d[d["status"] != "delisted"].sort_values(["store_id", "sku", "date"]).copy()
    d["q"] = (d["sales"] == 0) & (d["on_hand"] > 0)
    d["run"] = d.groupby(["store_id", "sku"])["q"].transform(lambda s: s.groupby((~s).cumsum()).cumsum())
    t = d[d["run"] >= 3].groupby("date").size().reindex(sorted(d["date"].unique()), fill_value=0).tail(30)
    return {"kpi": {"stores": len(names), "pairs": len(FLAGS) if scope is None else len(fl), "open_high": sum(f["open_high"] for f in fl),
                    "open_inspections": sum(1 for i in insp if i["status"] != "completed"),
                    "completed": sum(1 for i in insp if i["status"] == "completed"),
                    "confirmed": sum(1 for i in insp if i["outcome"] in ("confirmed_phantom", "misplaced_found")),
                    "false_alarms": sum(1 for i in insp if i["outcome"] == "found_on_shelf"),
                    "delisted": sum(f["prediction"] == "DELISTED" for f in fl), "data_issues": sum(f["prediction"] == "DATA_ISSUE" for f in fl)},
            "distribution": dist, "stores": stores, "alerts": [f for f in sus[:8]],
            "trend": {"dates": [str(x.date()) for x in t.index], "values": [int(v) for v in t.values]}}


@app.get("/api/dashboard")
def dashboard(request: Request):
    d = _dashboard(request.state.user)
    with db() as c:
        st = ingest.status(c, perm.store_scope(request.state.user))
    d["data_status"] = {"as_of": DATA.as_of, "latest_record_date": st["latest_record_date"],
                        "last_import_at": (st["last_import"] or {}).get("created_at"),
                        "last_analysis_at": (st["last_analysis"] or {}).get("finished_at"),
                        "warnings": data_warnings(request.state.user)}
    return d


@app.get("/api/flags")
def flags(request: Request, store: str = "", prediction: str = "SUSPECTS", q: str = "", min_risk: float = 0, status: str = "",
          sort: str = "risk", order: str = "desc", limit: int = Query(200, le=500)):
    scope = perm.store_scope(request.state.user)
    if scope is not None and store and store != scope:
        return {"total": 0, "items": []}          # another store: nothing to show, not an error
    if scope is not None:
        store = scope
    lm = latest_map(); fl = [decorate(f, lm) for f in FLAGS]
    if store: fl = [f for f in fl if f["store_id"] == store]
    if prediction == "SUSPECTS": fl = [f for f in fl if f["prediction"] != "NORMAL"]
    elif prediction != "ALL": fl = [f for f in fl if f["prediction"] == prediction]
    if q: fl = [f for f in fl if q.lower() in (f["product_name"] + f["sku"] + f["store_name"]).lower()]
    fl = [f for f in fl if f["risk_score"] >= min_risk]
    if status: fl = [f for f in fl if f["inspection_status"] == status]
    keys = {"risk": "risk_score", "confidence": "confidence", "revenue": "daily_revenue_at_risk", "name": "product_name", "store": "store_name"}
    fl.sort(key=lambda f: f[keys.get(sort, "risk_score")], reverse=(order == "desc"))
    return {"total": len(fl), "items": fl[:limit]}


@app.get("/api/products/{store_id}/{sku}")
def product(store_id: str, sku: str, request: Request):
    if not perm.can_see_store(request.state.user, store_id):
        raise HTTPException(403, "Your account does not cover this store.")
    f = FLAG_MAP.get((store_id, sku))
    if not f: raise HTTPException(404, "No such store/product pair")
    g = DATA.daily[(DATA.daily.store_id == store_id) & (DATA.daily.sku == sku)].sort_values("date")
    series = [{"date": str(r.date.date()), "sales": None if pd.isna(r.sales) else float(r.sales), "on_hand": float(r.on_hand),
               "receipts": float(r.receipts), "promo": int(r.promo), "festival": int(r.festival)} for r in g.itertuples()]
    sc = DATA.scenarios[(DATA.scenarios.sku == sku) & (DATA.scenarios.store_id.isin([store_id, "ALL"]))]
    hist = [i for i in insp_rows() if i["store_id"] == store_id and i["sku"] == sku]
    return {"flag": decorate(f, latest_map()), "series": series, "history": hist, "scenario": sc.fillna("").to_dict("records")[:1],
            "promo_days": int(g.promo.sum()), "festival_days": int(g.festival.sum())}


@app.get("/api/stores")
def stores(request: Request):
    return _dashboard(request.state.user)["stores"]


@app.get("/api/stores/{store_id}")
def store(store_id: str, request: Request):
    user = request.state.user
    if store_id not in STORE_NAMES: raise HTTPException(404, "Unknown store")
    if not perm.can_see_store(user, store_id): raise HTTPException(403, "Your account does not cover this store.")
    lm = latest_map(); fl = [decorate(f, lm) for f in FLAGS if f["store_id"] == store_id]
    return {"store_id": store_id, "name": STORE_NAMES[store_id], "flags": [f for f in fl if f["prediction"] != "NORMAL"],
            "backlog": [i for i in insp_rows() if i["store_id"] == store_id and i["status"] != "completed"],
            "summary": next(s for s in _dashboard(user)["stores"] if s["store_id"] == store_id)}


class NewInspection(BaseModel):
    store_id: str; sku: str
    assignee: str = Field(min_length=2, max_length=40)
    notes: str = Field("", max_length=500)


class UpdateInspection(BaseModel):
    status: str | None = None
    assignee: str | None = Field(None, min_length=2, max_length=40)
    outcome: str | None = None
    notes: str | None = Field(None, max_length=500)


@app.get("/api/inspections")
def inspections(request: Request, status: str = ""):
    scope = perm.store_scope(request.state.user)
    rows = [r for r in insp_rows() if scope is None or r["store_id"] == scope]
    return [r for r in rows if not status or r["status"] == status]


@app.post("/api/inspections", status_code=201)
def create_inspection(b: NewInspection, request: Request):
    user = request.state.user
    if not perm.can_assign(user) or not perm.can_see_store(user, b.store_id):
        raise HTTPException(403, "Your role cannot assign inspections for this store.")
    if (b.store_id, b.sku) not in FLAG_MAP: raise HTTPException(404, "No such store/product pair")
    if any(i["store_id"] == b.store_id and i["sku"] == b.sku and i["status"] != "completed" for i in insp_rows()):
        raise HTTPException(409, "An open inspection already exists for this product and store.")
    with db() as c:
        cur = c.execute("INSERT INTO inspections(store_id,sku,status,assignee,notes,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
                        (b.store_id, b.sku, "pending", b.assignee.strip(), b.notes.strip(), now(), now()))
    return {"id": cur.lastrowid}


@app.patch("/api/inspections/{iid}")
def update_inspection(iid: int, b: UpdateInspection, request: Request):
    with db() as c:
        row = c.execute("SELECT * FROM inspections WHERE id=?", (iid,)).fetchone()
        if not row: raise HTTPException(404, "Inspection not found")
        if not perm.can_update(request.state.user, row):
            raise HTTPException(403, "This inspection belongs to another store.")
        v = dict(row)
        for k in ("status", "assignee", "outcome", "notes"):
            if getattr(b, k) is not None: v[k] = getattr(b, k).strip() if isinstance(getattr(b, k), str) else getattr(b, k)
        if v["status"] not in STATUSES: raise HTTPException(422, "Status must be pending, in_progress or completed.")
        if v["outcome"] and v["outcome"] not in OUTCOMES: raise HTTPException(422, "Unknown outcome.")
        if v["status"] == "completed" and not v["outcome"]: raise HTTPException(422, "Choose an outcome before completing an inspection.")
        c.execute("UPDATE inspections SET status=?,assignee=?,outcome=?,notes=?,updated_at=? WHERE id=?",
                  (v["status"], v["assignee"], v["outcome"], v["notes"], now(), iid))
    return {"ok": True}


@app.get("/api/scenarios")
def scenarios(request: Request):
    scope = perm.store_scope(request.state.user)
    lm = latest_map(); out = []
    for r in DATA.scenarios.fillna("").to_dict("records"):
        sid = r["store_id"] if r["store_id"] != "ALL" else next((f["store_id"] for f in FLAGS if f["sku"] == r["sku"]), "")
        f = FLAG_MAP.get((sid, r["sku"]))
        out.append({**r, "link_store": sid, "live": decorate(f, lm) if (f and scope in (None, sid)) else None})
    return out


@app.get("/api/impact")
def impact(request: Request, minutes: float = Query(12, ge=1, le=240), hourly_cost: float = Query(250, ge=0, le=5000),
           recovery: float = Query(0.5, ge=0, le=1), horizon_days: int = Query(7, ge=1, le=30), min_level: str = "High"):
    if not perm.can_view_impact(request.state.user):
        raise HTTPException(403, "Business Impact is available to the regional admin only.")
    lm = latest_map(); fl = [decorate(f, lm) for f in FLAGS]
    th = CFG.high if min_level == "High" else CFG.medium
    pick = [f for f in fl if f["prediction"] in ("PHANTOM", "MISPLACED") and f["risk_score"] >= th and f["inspection_status"] != "completed"]
    daily = sum(f["daily_revenue_at_risk"] for f in pick)
    hours = len(pick) * minutes / 60
    return {"inspections": len(pick), "hours": round(hours, 1), "inspection_cost": round(hours * hourly_cost),
            "daily_sales_at_risk": round(daily), "horizon_sales_at_risk": round(daily * horizon_days),
            "recoverable": round(daily * horizon_days * recovery),
            "assumptions": [f"Each inspection takes {minutes:g} minutes.", f"Staff time costs INR {hourly_cost:g} per hour.",
                            f"Daily sales at risk = typical daily units x price for each flagged product.",
                            f"Only {int(recovery * 100)}% of that is assumed recoverable by restocking after an inspection.",
                            f"Estimated over {horizon_days} days. Includes {min_level}-risk open items only."],
            "disclaimer": "Estimates from a model and the assumptions above. Not verified business results."}


# ------------------------------------------------------------------ ingestion pipeline
JOB_LOCK = threading.Lock()


def _overlay(base_daily: pd.DataFrame, extra: list):
    if not extra:
        return base_daily
    ov = pd.DataFrame([{"store_id": r["store_id"], "sku": r["sku"], "date": pd.to_datetime(r["business_date"]),
                        "sales": r["sales"], "on_hand": r["on_hand"], "receipts": r["receipts"],
                        "promo": int(r["promo"] or 0), "festival": int(r["festival"] or 0)} for r in extra])
    cols = [c for c in base_daily.columns if c in ov.columns]
    combined = pd.concat([base_daily, ov[cols]], ignore_index=True)
    combined = combined.drop_duplicates(["store_id", "sku", "date"], keep="last")   # latest import wins
    return combined.sort_values(["store_id", "sku", "date"]).reset_index(drop=True)


def run_analysis(triggered_by="system"):
    """Rebuild the dataset (CSV base + imported rows) and rerun the risk engine, then log the run."""
    started = ingest._now()
    data = load_data(ROOT / ENV["DATA_DIR"], ENV["DATA_SOURCE"])
    with db() as c:
        extra = ingest.overlay_rows(c)
    if extra:
        data.daily = _overlay(data.daily, extra)
        data.quality = {**data.quality, "imported_rows": len(extra)}
        data.as_of = str(data.daily["date"].max().date())
    flags = run_engine(data)
    g = globals()
    g["DATA"], g["FLAGS"], g["FLAG_MAP"] = data, flags, {(f["store_id"], f["sku"]): f for f in flags}
    g["STORE_NAMES"] = data.stores.set_index("store_id")["name"].to_dict()
    alerts = sum(1 for f in flags if f["prediction"] in ("PHANTOM", "MISPLACED"))
    with db() as c:
        ingest.record_analysis(c, started, "completed", int(len(data.daily)), len(g["STORE_NAMES"]), alerts, triggered_by)
    return {"records_used": int(len(data.daily)), "stores": len(g["STORE_NAMES"]), "alerts": alerts,
            "as_of": data.as_of, "imported_rows": len(extra), "started_at": started}


def data_warnings(user):
    scope = perm.store_scope(user)
    expected = [scope] if scope else list(STORE_NAMES)
    latest = DATA.as_of
    with db() as c:
        rec_latest = ingest.status(c, scope)["latest_record_date"]
        job = ingest.status(c)["last_job"]
    check_date = rec_latest or latest
    have = set(DATA.daily[DATA.daily["date"] == pd.to_datetime(check_date)]["store_id"].unique())
    warns = [f"{STORE_NAMES.get(s, s)} has no records for {check_date}." for s in expected if s not in have]
    if not ingest.mirror_enabled():
        warns.append("Supabase data mirror is not connected (service credentials missing); uploads are stored in the app database only.")
    if job and job["status"] in ("awaiting_data", "failed"):
        warns.append(f"Last daily job: {job['status']} - {job['message']}")
    return warns[:10]


def run_daily_job(force=False, actor="system"):
    """Idempotent per business date. Fabricates nothing: with no records and no configured
    external source it records an explicit 'awaiting_data' status."""
    started = ingest._now()
    with db() as c:
        latest = ingest.status(c)["latest_record_date"]
    run_date = latest or DATA.as_of
    with JOB_LOCK:
        with db() as c:
            prev = c.execute("SELECT status FROM job_runs WHERE run_date=?", (run_date,)).fetchone()
            if prev and prev["status"] == "completed" and not force:
                ingest.upsert_job(c, run_date, "already_completed", "This business date already ran successfully; nothing redone.", started)
                ingest.finish_job(c, run_date)
                return {"status": "already_completed", "run_date": run_date}
        with db() as c:
            stores = ingest.stores_with_data(c, run_date)
        base_stores = set(DATA.daily[DATA.daily["date"] == pd.to_datetime(run_date)]["store_id"].unique())
        stores = set(stores) | base_stores          # CSV base data counts as available data too
        src = ENV["EXTERNAL_SOURCE_URL"]
        if not stores and not src:
            with db() as c:
                ingest.upsert_job(c, run_date, "awaiting_data",
                                  "No records exist for this business date and no external source URL is configured. Upload data on the Data Management page.", started)
                ingest.finish_job(c, run_date)
            return {"status": "awaiting_data", "run_date": run_date}
        if not stores and src:
            with db() as c:
                ingest.upsert_job(c, run_date, "failed",
                                  "EXTERNAL_SOURCE_URL is set but no fetch adapter is implemented yet; import data manually.", started)
                ingest.finish_job(c, run_date)
            return {"status": "failed", "run_date": run_date}
        try:
            summary = run_analysis(actor)
            with db() as c:
                ingest.upsert_job(c, run_date, "completed",
                                  f"Validated stored records and reran the risk engine: {summary['alerts']} suspects from {summary['records_used']} rows.", started)
                ingest.finish_job(c, run_date)
            return {"status": "completed", "run_date": run_date, "analysis": summary}
        except Exception as e:
            with db() as c:
                ingest.upsert_job(c, run_date, "failed", f"Analysis failed: {e}", started)
                ingest.finish_job(c, run_date)
            raise


@app.on_event("startup")
def start_scheduler():
    def loop():
        interval = max(1, int(ENV["SCHEDULER_INTERVAL_MINUTES"])) * 60
        while True:
            time.sleep(interval)
            try:
                run_daily_job(False, "scheduler")
            except Exception:
                pass                                   # failures are recorded inside job_runs
    if ENV["ENABLE_SCHEDULER"].lower() == "true":
        threading.Thread(target=loop, daemon=True, name="stockguard-daily-job").start()


@app.get("/api/data/status")
def data_status(request: Request):
    scope = perm.store_scope(request.state.user)
    with db() as c:
        st = ingest.status(c, scope)
    return {**st, "as_of": DATA.as_of, "warnings": data_warnings(request.state.user),
            "mirror": "connected" if ingest.mirror_enabled() else "not_connected",
            "external_source_configured": bool(ENV["EXTERNAL_SOURCE_URL"])}


def _require_data_manager(request: Request, store_id: str):
    user = request.state.user
    if not perm.can_manage_data(user) or not perm.can_see_store(user, store_id):
        raise HTTPException(403, "Your role cannot manage data for this store.")


@app.post("/api/data/preview")
async def data_preview(request: Request, store_id: str = Query(...), business_date: str = Query(...),
                       filename: str = Query("upload.csv")):
    _require_data_manager(request, store_id)
    try:
        with db() as c:
            return ingest.preview(c, store_id, business_date, filename, await request.body(),
                                  ROOT / ENV["DATA_DIR"], ENV["DATA_SOURCE"])
    except ingest.IngestError as e:
        raise HTTPException(422, str(e))


@app.post("/api/data/import")
async def data_import(request: Request, store_id: str = Query(...), business_date: str = Query(...),
                      filename: str = Query("upload.csv"), replace: bool = Query(False)):
    _require_data_manager(request, store_id)
    user = request.state.user
    try:
        with db() as c:
            summary = ingest.commit(c, user, store_id, business_date, filename,
                                    await request.body(), replace, ROOT / ENV["DATA_DIR"], ENV["DATA_SOURCE"])
        mirror_note = ingest.mirror_batch({**summary, "store_id": store_id, "business_date": business_date,
                                            "filename": filename, "status": "committed",
                                            "created_by": user.get("email")}, [])
        analysis = run_analysis(user.get("email") or user.get("id"))
        with db() as c:
            st = ingest.status(c, perm.store_scope(user))
        return {**summary, "mirror": mirror_note, "analysis": analysis, "status": st}
    except ingest.IngestError as e:
        raise HTTPException(422, str(e))


@app.get("/api/data/batches")
def data_batches(request: Request):
    user = request.state.user
    if not perm.can_manage_data(user):
        raise HTTPException(403, "Only managers and admins can view import history.")
    with db() as c:
        return ingest.batches(c, perm.store_scope(user))


@app.get("/api/data/errors/{batch_id}")
def data_errors(request: Request, batch_id: int):
    user = request.state.user
    if not perm.can_manage_data(user):
        raise HTTPException(403, "Only managers and admins can view import error reports.")
    with db() as c:
        batch, rows = ingest.batch_errors(c, batch_id)
    if not batch:
        raise HTTPException(404, "No such import batch")
    if not perm.can_see_store(user, batch["store_id"]):
        raise HTTPException(403, "That import belongs to another store.")
    csv = "row,field,message,raw\n" + "\n".join(f'"{r["row_number"]}","{r["field"]}","{r["message"]}","{str(r["raw"]).replace(chr(34), chr(39))}"' for r in rows)
    return JSONResponse({"batch": batch, "errors": rows, "csv": csv})


@app.post("/api/jobs/run")
def jobs_run(request: Request, force: bool = Query(False)):
    if not perm.can_manage_jobs(request.state.user):
        raise HTTPException(403, "Only the admin can run the daily job.")
    return run_daily_job(force, request.state.user.get("email") or "admin")


@app.get("/api/jobs/status")
def jobs_status(request: Request):
    if not perm.can_manage_jobs(request.state.user):
        raise HTTPException(403, "Only the admin can view scheduled-job status.")
    with db() as c:
        return {"scheduler_enabled": ENV["ENABLE_SCHEDULER"].lower() == "true",
                "interval_minutes": ENV["SCHEDULER_INTERVAL_MINUTES"],
                "external_source_configured": bool(ENV["EXTERNAL_SOURCE_URL"]),
                "mirror": "connected" if ingest.mirror_enabled() else "not_connected",
                "history": ingest.job_history(c)}


app.mount("/", StaticFiles(directory=ROOT / "frontend", html=True), name="frontend")
