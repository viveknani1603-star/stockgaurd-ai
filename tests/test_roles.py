"""Role enforcement tests. Import tests.test_api first: it sets the env, the temp database and offline token claims."""
import tests.test_api as base                                   # noqa: F401  (side effects on import)
from fastapi.testclient import TestClient
from backend import supabase_auth as sa
from backend.app import app

SECRET = base.SECRET
SUBS = {"admin": "aaaa0000-0000-0000-0000-000000000001",
        "manager1": "aaaa0000-0000-0000-0000-000000000002",
        "employee1": "aaaa0000-0000-0000-0000-000000000003"}


def as_user(name):
    role, store = {"admin": ("admin", None), "manager1": ("manager", "S01"), "employee1": ("staff", "S01")}[name]
    tok = sa.mint_token(SECRET, SUBS[name], f"{name}@stockguard.test", role, store, name)
    return TestClient(app), {"Authorization": "Bearer " + tok}


def suspect_pair(client, hdr, store):
    items = client.get(f"/api/flags?store={store}&prediction=ALL", headers=hdr).json()["items"]
    assert items, f"demo data has no flags for {store}"
    pick = next((i for i in items if i["prediction"] in ("PHANTOM", "MISPLACED")), items[0])
    return pick["store_id"], pick["sku"]


def ensure_open_inspection(client, hdr, store):
    sid, sku = suspect_pair(client, hdr, store)
    client.post("/api/inspections", headers=hdr, json={"store_id": sid, "sku": sku, "assignee": "Roles Test"})   # 201 or 409 is fine
    rows = [i for i in client.get("/api/inspections", headers=hdr).json() if i["store_id"] == sid and i["sku"] == sku]
    row = next((i for i in rows if i["status"] != "completed"), rows[0])
    if row["status"] == "completed":
        assert client.patch(f"/api/inspections/{row['id']}", headers=hdr, json={"status": "pending"}).status_code == 200
    return row["id"]


def test_employee_sees_own_store_only():
    admin, ah = as_user("admin"); emp, eh = as_user("employee1")
    sid, sku = suspect_pair(admin, ah, "S02")
    assert emp.get(f"/api/products/{sid}/{sku}", headers=eh).status_code == 403          # direct call for another store
    assert emp.get("/api/stores/S02", headers=eh).status_code == 403
    assert emp.get("/api/flags?store=S02", headers=eh).json() == {"total": 0, "items": []}
    fl = emp.get("/api/flags", headers=eh).json()["items"]
    assert fl and all(i["store_id"] == "S01" for i in fl)
    assert [s["store_id"] for s in emp.get("/api/stores", headers=eh).json()] == ["S01"]
    d = emp.get("/api/dashboard", headers=eh).json()
    assert d["kpi"]["stores"] == 1 and [s["store_id"] for s in d["stores"]] == ["S01"]
    assert all(a["store_id"] == "S01" for a in d["alerts"])
    assert all(i["store_id"] == "S01" for i in emp.get("/api/inspections", headers=eh).json())


def test_employee_cannot_assign_but_can_update_own_store():
    admin, ah = as_user("admin"); emp, eh = as_user("employee1")
    sid, sku = suspect_pair(admin, ah, "S01")
    assert emp.post("/api/inspections", headers=eh, json={"store_id": sid, "sku": sku, "assignee": "Employee"}).status_code == 403
    other = suspect_pair(admin, ah, "S02")
    assert emp.post("/api/inspections", headers=eh, json={"store_id": other[0], "sku": other[1], "assignee": "Employee"}).status_code == 403
    iid = ensure_open_inspection(admin, ah, "S01")
    assert emp.patch(f"/api/inspections/{iid}", headers=eh, json={"status": "in_progress"}).status_code == 200


def test_manager_cannot_touch_another_store():
    admin, ah = as_user("admin"); mgr, mh = as_user("manager1")
    sid, sku = suspect_pair(admin, ah, "S02")
    assert mgr.get(f"/api/products/{sid}/{sku}", headers=mh).status_code == 403
    assert mgr.post("/api/inspections", headers=mh, json={"store_id": sid, "sku": sku, "assignee": "Manager"}).status_code == 403
    assert mgr.patch(f"/api/inspections/{ensure_open_inspection(admin, ah, 'S02')}", headers=mh,
                     json={"status": "in_progress"}).status_code == 403
    s1, k1 = suspect_pair(admin, ah, "S01")
    assert mgr.get(f"/api/products/S01/{k1}", headers=mh).status_code == 200
    assert mgr.post("/api/inspections", headers=mh, json={"store_id": s1, "sku": k1, "assignee": "Manager"}).status_code in (201, 409)
    own = next(i for i in mgr.get("/api/inspections", headers=mh).json() if i["status"] != "completed")
    assert mgr.patch(f"/api/inspections/{own['id']}", headers=mh, json={"notes": "manager update"}).status_code == 200


def test_admin_can_do_everything():
    admin, ah = as_user("admin")
    assert admin.get("/api/impact?minutes=10", headers=ah).status_code == 200
    assert admin.get("/api/meta", headers=ah).json()["quality"].get("rows_total", 0) > 0
    sid, sku = suspect_pair(admin, ah, "S02")
    assert admin.get(f"/api/products/{sid}/{sku}", headers=ah).status_code == 200
    assert admin.get("/api/stores/S02", headers=ah).status_code == 200
    assert admin.post("/api/inspections", headers=ah, json={"store_id": sid, "sku": sku, "assignee": "Admin"}).status_code in (201, 409)
    assert admin.get("/api/dashboard", headers=ah).json()["kpi"]["stores"] >= 2


def test_role_escalation_is_blocked_end_to_end():
    bare = TestClient(app)
    assert bare.get("/api/dashboard").status_code == 401                                   # no token at all
    assert bare.post("/api/inspections", json={"store_id": "S01", "sku": "P001", "assignee": "Hacker"}).status_code == 401
    emp, eh = as_user("employee1"); mgr, mh = as_user("manager1")
    assert emp.get("/api/impact", headers=eh).status_code == 403                            # logged in, still not allowed
    assert mgr.get("/api/impact", headers=mh).status_code == 403
    assert emp.get("/api/meta", headers=eh).json()["quality"] == {}                         # data-quality detail is admin-only
    forged = sa.mint_token("wrong-secret-entirely", SUBS["employee1"], "h@x.test", "admin")  # attacker-signed admin token
    assert TestClient(app).get("/api/dashboard", headers={"Authorization": "Bearer " + forged}).status_code == 401
