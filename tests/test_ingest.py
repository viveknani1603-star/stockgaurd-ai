"""Daily ingestion pipeline tests (offline SQLite path; Supabase mirror stays unconfigured)."""
import datetime as dt
import tests.test_api as base                                   # noqa: F401  (env + offline token claims)
from fastapi.testclient import TestClient
from backend import supabase_auth as sa
from backend.app import app, ENV, ROOT

SECRET = base.SECRET
SUBS = {"admin": "bbbb0000-0000-0000-0000-000000000001", "mgr": "bbbb0000-0000-0000-0000-000000000002",
        "emp": "bbbb0000-0000-0000-0000-000000000003"}


def as_user(kind):
    role, store = {"admin": ("admin", None), "mgr": ("manager", "S01"), "emp": ("staff", "S01")}[kind]
    tok = sa.mint_token(SECRET, SUBS[kind], f"{kind}@stockguard.test", role, store, kind)
    return TestClient(app), {"Authorization": "Bearer " + tok}


def csv_bytes(skus, date):
    rows = ["store_id,sku,date,sales,on_hand,receipts,promo,festival"]
    for s in skus:
        rows.append(f"S01,{s},{date},6,12,0,0,0")
    rows.append(f"S01,{skus[0]},{date},7,15,0,0,0")            # duplicate key inside the file
    rows.append(f"S01,{skus[0]},{date},abc,15,0,0,0")          # invalid number
    rows.append(f"S02,{skus[0]},{date},5,9,0,0,0")             # wrong store for this upload
    return ("\n".join(rows) + "\n").encode()


def setup_module():
    admin, ah = as_user("admin")
    items = admin.get("/api/flags?store=S01&prediction=ALL", headers=ah).json()["items"]
    assert len(items) >= 2
    globals()["SKUS"] = [items[0]["sku"], items[1]["sku"]]
    globals()["DATE"] = dt.date.today().isoformat()


def test_preview_reports_counts_and_problems():
    admin, ah = as_user("admin")
    url = f"/api/data/preview?store_id=S01&business_date={DATE}&filename=daily.csv"
    r = admin.post(url, headers=ah, data=csv_bytes(SKUS, DATE))
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["rows_total"] == 5 and p["rows_valid"] == 2 and p["rows_invalid"] == 3
    assert len(p["sample"]) == 2 and p["error_count"] == 3


def test_import_stores_records_and_triggers_analysis():
    admin, ah = as_user("admin")
    url = f"/api/data/import?store_id=S01&business_date={DATE}&filename=daily.csv"
    r = admin.post(url, headers=ah, data=csv_bytes(SKUS, DATE))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["rows_valid"] == 2 and body["duplicates_skipped"] == 0 and body["replaced"] == 0
    assert body["analysis"]["records_used"] > 0 and body["analysis"]["alerts"] >= 0
    assert body["status"]["last_import"] and body["status"]["last_analysis"]["finished_at"]
    assert body["status"]["imported_rows"] == 2
    assert "skipped (no service credentials)" in body["mirror"]
    d = admin.get("/api/dashboard", headers=ah).json()
    assert d["data_status"]["last_import_at"] and d["data_status"]["last_analysis_at"]
    assert admin.get("/api/flags", headers=ah).status_code == 200


def test_duplicate_import_is_prevented_and_replace_is_audited():
    admin, ah = as_user("admin")
    url = f"/api/data/import?store_id=S01&business_date={DATE}&filename=daily.csv"
    again = admin.post(url, headers=ah, data=csv_bytes(SKUS, DATE)).json()
    assert again["duplicates_skipped"] == 2 and again["replaced"] == 0      # nothing silently duplicated
    fixed = admin.post(url + "&replace=true", headers=ah, data=csv_bytes(SKUS, DATE)).json()
    assert fixed["replaced"] == 2 and fixed["duplicates_skipped"] == 0
    batches = admin.get("/api/data/batches", headers=ah).json()
    assert len(batches) >= 3 and all(b["store_id"] == "S01" for b in batches)
    bid = batches[0]["id"]
    rep = admin.get(f"/api/data/errors/{bid}", headers=ah).json()
    assert rep["batch"]["rows_invalid"] == 3 and len(rep["errors"]) == 3 and "row,field,message" in rep["csv"]


def test_invalid_files_are_rejected():
    admin, ah = as_user("admin")
    url = f"/api/data/preview?store_id=S01&business_date={DATE}&filename=daily.xlsx"
    binary = admin.post(url, headers=ah, data=b"PK\x03\x04" + bytes(range(256)))
    assert binary.status_code == 422 and "openpyxl" in binary.json()["detail"]
    junk = admin.post(url.replace(".xlsx", ".csv"), headers=ah, data=b"\x00\xff\xfe not text at all")
    assert junk.status_code == 422
    empty = admin.post(url.replace(".xlsx", ".csv"), headers=ah, data=b"")
    assert empty.status_code == 422


def test_store_and_role_authorization_on_uploads():
    mgr, mh = as_user("mgr"); emp, eh = as_user("emp"); admin, ah = as_user("admin")
    ok = admin.get("/api/data/status", headers=ah).json()
    assert ok["last_import"] is not None
    assert mgr.post(f"/api/data/preview?store_id=S02&business_date={DATE}&filename=x.csv",
                    headers=mh, data=csv_bytes(SKUS, DATE)).status_code == 403
    assert mgr.post(f"/api/data/import?store_id=S02&business_date={DATE}&filename=x.csv",
                    headers=mh, data=csv_bytes(SKUS, DATE)).status_code == 403
    assert mgr.get("/api/data/status", headers=mh).json()["last_import"]["store_id"] == "S01"
    assert emp.post(f"/api/data/import?store_id=S01&business_date={DATE}&filename=x.csv",
                    headers=eh, data=csv_bytes(SKUS, DATE)).status_code == 403
    assert emp.get("/api/data/batches", headers=eh).status_code == 403
    assert emp.get(f"/api/data/errors/1", headers=eh).status_code == 403


def test_scheduled_job_runs_idempotently_and_recovers():
    mgr, mh = as_user("mgr"); admin, ah = as_user("admin")
    assert mgr.post("/api/jobs/run", headers=mh).status_code == 403
    assert mgr.get("/api/jobs/status", headers=mh).status_code == 403
    first = admin.post("/api/jobs/run", headers=ah).json()
    assert first["status"] == "completed" and first["analysis"]["records_used"] > 0
    second = admin.post("/api/jobs/run", headers=ah).json()
    assert second["status"] == "already_completed"                       # no duplicate processing
    recovered = admin.post("/api/jobs/run?force=true", headers=ah).json()
    assert recovered["status"] == "completed"                            # failed/rerun path ends completed
    hist = admin.get("/api/jobs/status", headers=ah).json()
    assert hist["history"] and hist["scheduler_enabled"] in (True, False)


def test_missing_data_day_is_reported_not_fabricated():
    admin, ah = as_user("admin")
    far = (dt.date.today() + dt.timedelta(days=30)).isoformat()
    r = admin.post(f"/api/data/import?store_id=S01&business_date={far}&filename=empty.csv",
                   headers=ah, data=b"store_id,sku,date,sales,on_hand\n")   # header only, no rows
    body = r.json()
    assert body["rows_valid"] == 0 and body["status"]["imported_rows"] >= 2   # nothing invented for that date
    st = admin.get("/api/data/status", headers=ah).json()
    assert st["latest_record_date"] != far or st["imported_rows"] == 0
