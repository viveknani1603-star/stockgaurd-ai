"""Token verification tests. Offline mode: SUPABASE_AUTH_ALLOW_TEST_TOKENS=1 (set by tests/test_api.py)."""
import tests.test_api as base                                    # noqa: F401  (env + offline claims setup)
from fastapi.testclient import TestClient
from backend import supabase_auth as sa
from backend.app import app

SECRET = base.SECRET
SUB = "22222222-2222-2222-2222-222222222222"


def hdr(tok): return {"Authorization": "Bearer " + tok}


def test_api_without_token_is_rejected():
    c = TestClient(app)
    for p in ["/api/dashboard", "/api/flags", "/api/inspections", "/api/meta", "/api/auth/me"]:
        assert c.get(p).status_code == 401
    assert c.post("/api/inspections", json={"store_id": "S01", "sku": "P001", "assignee": "Hacker"}).status_code == 401


def test_malformed_and_tampered_tokens_are_rejected():
    c = TestClient(app)
    assert c.get("/api/dashboard", headers={"Authorization": "Bearer not-a-jwt"}).status_code == 401
    good = sa.mint_token(SECRET, SUB, "a@t.local", "admin")
    bad_sig = good[:-2] + ("AA" if not good.endswith("AA") else "BB")     # break the signature
    assert c.get("/api/dashboard", headers=hdr(bad_sig)).status_code == 401
    p = good.split(".")                                                    # tamper with the payload segment
    p[1] = p[1][:-1] + ("A" if p[1][-1] != "A" else "B")
    assert sa.verify_token(".".join(p)) is None                            # signature no longer matches


def test_expired_token_is_rejected():
    c = TestClient(app)
    tok = sa.mint_token(SECRET, SUB, "a@t.local", "admin", minutes=-5)
    assert sa.verify_token(tok) is None
    assert c.get("/api/dashboard", headers=hdr(tok)).status_code == 401


def test_inactive_or_unknown_role_profile_is_rejected():
    c = TestClient(app)
    inactive = sa.mint_token(SECRET, "33333333-3333-3333-3333-333333333333", "off@t.local", "admin", None, "", is_active=False)
    unknown = sa.mint_token(SECRET, "44444444-4444-4444-4444-444444444444", "x@t.local", "superuser")
    assert c.get("/api/dashboard", headers=hdr(inactive)).status_code == 401
    assert c.get("/api/dashboard", headers=hdr(unknown)).status_code == 401


def test_valid_token_maps_supabase_role_to_permissions_role():
    c = TestClient(app)
    tok = sa.mint_token(SECRET, SUB, "admin@stockguard.test", "admin", None, "Regional Admin")
    me = c.get("/api/auth/me", headers=hdr(tok)).json()
    assert me["role"] == "regional_admin" and me["app_role"] == "admin"
    assert me["email"] == "admin@stockguard.test" and me["display_name"] == "Regional Admin"
    mgr = sa.mint_token(SECRET, "55555555-5555-5555-5555-555555555555", "m@t.local", "manager", "S01", "Store Manager")
    me2 = c.get("/api/auth/me", headers=hdr(mgr)).json()
    assert me2["role"] == "store_manager" and me2["app_role"] == "manager" and me2["store_id"] == "S01"
