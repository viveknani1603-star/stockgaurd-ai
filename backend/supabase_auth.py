"""Supabase-backed authentication for the StockGuard API.

The browser signs in with Supabase Auth (email + password) using the public anon key and
keeps the session in localStorage (Supabase's recommended client practice). Every API
call sends the Supabase access token as an Authorization: Bearer header. This module:

1. verifies the token's HS256 signature against SUPABASE_JWT_SECRET and checks expiry;
2. loads the caller's role, store and active flag from the `profiles` table through
   PostgREST using the server-only service-role key (profiles are the source of truth,
   never a role sent by the browser);
3. returns a user dict in the shape backend/permissions.py already expects.

Offline test support: when SUPABASE_AUTH_ALLOW_TEST_TOKENS=1 and no SUPABASE_URL/service
key is configured, tokens minted by mint_token() carry test claims. This switch exists so
the role and workflow tests can run without real credentials; leave it unset in production.
"""
import base64, hashlib, hmac, json, os, time

import httpx

ROLE_TO_PERMISSIONS = {"admin": "regional_admin", "manager": "store_manager", "staff": "store_employee"}
_PROFILE_TTL = 60                      # seconds to cache a profile per token subject
_cache: dict = {}


def _env(k): return os.environ.get(k, "")


def configured() -> bool:
    return bool(_env("SUPABASE_URL") and _env("SUPABASE_ANON_KEY") and _env("SUPABASE_JWT_SECRET"))


def _secret() -> str:
    return _env("SUPABASE_JWT_SECRET")


def _b64u_decode(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _b64u_encode(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def mint_token(secret: str, sub: str, email: str, role: str, store_id=None, full_name: str = "",
               is_active: bool = True, minutes: int = 60) -> str:
    """Sign an HS256 test token. Used only by the offline test suite."""
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {"sub": sub, "email": email, "exp": int(time.time()) + minutes * 60,
               "app_metadata": {"role": role, "store_id": store_id, "full_name": full_name, "is_active": is_active}}
    signing = _b64u_encode(json.dumps(header, separators=(",", ":")).encode()) + "." + \
              _b64u_encode(json.dumps(payload, separators=(",", ":")).encode())
    sig = hmac.new(secret.encode(), signing.encode(), hashlib.sha256).digest()
    return signing + "." + _b64u_encode(sig)


def verify_token(token: str):
    """Return the JWT payload if the signature and expiry check out, else None."""
    if not token or not _secret():
        return None
    parts = token.split(".")
    if len(parts) != 3:
        return None
    signing = (parts[0] + "." + parts[1]).encode()
    expected = hmac.new(_secret().encode(), signing, hashlib.sha256).digest()
    if not hmac.compare_digest(_b64u_encode(expected), parts[2]):
        return None
    try:
        payload = json.loads(_b64u_decode(parts[1]))
    except Exception:
        return None
    if not isinstance(payload, dict) or not payload.get("sub"):
        return None
    exp = payload.get("exp")
    if isinstance(exp, (int, float)) and exp < time.time():
        return None
    return payload


def _fetch_profile(sub: str, payload: dict):
    """Load role/store from profiles via PostgREST; fall back to test claims offline."""
    url, key = _env("SUPABASE_URL"), _env("SUPABASE_SERVICE_ROLE_KEY")
    if url and key:
        try:
            r = httpx.get(f"{url.rstrip('/')}/rest/v1/profiles",
                          params={"id": f"eq.{sub}", "select": "id,full_name,email,role,store_id,is_active"},
                          headers={"apikey": key, "Authorization": f"Bearer {key}"}, timeout=6.0)
            rows = r.json() if r.status_code == 200 else []
            return rows[0] if rows else None
        except Exception:
            return None
    if _env("SUPABASE_AUTH_ALLOW_TEST_TOKENS") == "1":
        meta = payload.get("app_metadata") or {}
        return {"id": sub, "email": payload.get("email", ""), "full_name": meta.get("full_name", ""),
                "role": meta.get("role", ""), "store_id": meta.get("store_id"), "is_active": bool(meta.get("is_active", False))}
    return None


def user_from_token(token: str | None):
    """Map a Supabase access token to the user dict permissions.py expects, or None."""
    payload = verify_token(token or "")
    if not payload:
        return None
    sub = payload["sub"]
    hit = _cache.get(sub)
    if hit and time.time() - hit[0] < _PROFILE_TTL:
        profile = hit[1]
    else:
        profile = _fetch_profile(sub, payload)
        _cache[sub] = (time.time(), profile)
    if not profile or not profile.get("is_active"):
        return None
    app_role = profile.get("role") or ""
    if app_role not in ROLE_TO_PERMISSIONS:
        return None
    email = profile.get("email") or payload.get("email") or sub
    return {"id": sub, "username": email.split("@")[0], "email": email,
            "display_name": profile.get("full_name") or email,
            "role": ROLE_TO_PERMISSIONS[app_role], "app_role": app_role,
            "store_id": profile.get("store_id") or None}
