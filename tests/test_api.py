import os, pathlib, sys, tempfile
os.environ["DB_PATH"] = str(pathlib.Path(tempfile.mkdtemp()) / "test.db")
os.environ["SUPABASE_JWT_SECRET"] = "offline-test-jwt-secret"          # tests only, never a real secret
os.environ["SUPABASE_AUTH_ALLOW_TEST_TOKENS"] = "1"
for _k in ("SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY"):
    os.environ.pop(_k, None)                                            # force the offline claims path
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from backend import supabase_auth as sa
from backend.app import app

SECRET = os.environ["SUPABASE_JWT_SECRET"]
ADMIN = {"Authorization": "Bearer " + sa.mint_token(SECRET, "11111111-1111-1111-1111-111111111111",
                                                     "admin@test.local", "admin", None, "Regional Admin")}
c = TestClient(app)


def test_auth_config_is_public_and_shapes_well():
    r = TestClient(app).get("/api/auth/config")          # no token needed
    assert r.status_code == 200
    assert {"configured", "supabase_url", "anon_key"} <= set(r.json())


def test_meta_and_dashboard():
    assert c.get("/api/meta", headers=ADMIN).json()["is_demo"] is True
    assert c.get("/api/dashboard", headers=ADMIN).json()["kpi"]["pairs"] > 0


def test_workflow_updates_dashboard():
    before = c.get("/api/dashboard", headers=ADMIN).json()["kpi"]["open_high"]
    top = c.get("/api/flags?min_risk=70", headers=ADMIN).json()["items"][0]
    r = c.post("/api/inspections", headers=ADMIN, json={"store_id": top["store_id"], "sku": top["sku"], "assignee": "Test User"})
    assert r.status_code == 201
    assert c.post("/api/inspections", headers=ADMIN, json={"store_id": top["store_id"], "sku": top["sku"], "assignee": "Test User"}).status_code == 409
    iid = r.json()["id"]
    assert c.patch(f"/api/inspections/{iid}", headers=ADMIN, json={"status": "completed"}).status_code == 422   # outcome required
    assert c.patch(f"/api/inspections/{iid}", headers=ADMIN, json={"status": "completed", "outcome": "confirmed_phantom", "notes": "Shelf empty"}).status_code == 200
    assert c.get("/api/dashboard", headers=ADMIN).json()["kpi"]["open_high"] == before - 1


def test_validation_and_404():
    assert c.post("/api/inspections", headers=ADMIN, json={"store_id": "S01", "sku": "P001", "assignee": "x"}).status_code == 422
    assert c.get("/api/products/NOPE/NOPE", headers=ADMIN).status_code == 404
    assert c.patch("/api/inspections/99999", headers=ADMIN, json={"status": "pending"}).status_code == 404
