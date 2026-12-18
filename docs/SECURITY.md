# Security notes (baseline only, not certified)
## Done
- Authentication is Supabase Auth (email + password). The app never stores or hashes passwords itself; no demo or hardcoded credentials exist.
- The browser keeps the Supabase session (Supabase's recommended client practice) and sends the access token as an Authorization: Bearer header on every API call. Tokens are never accepted from cookies or query strings.
- Every /api/ route except the public /api/auth/config requires a valid token (one middleware checks this, so new routes are protected by default). The backend verifies the token's HS256 signature against SUPABASE_JWT_SECRET and its expiry; forged or expired tokens are rejected (covered by tests).
- Roles come from the Supabase `profiles` table (admin, manager, staff), read server-side through PostgREST with the service-role key. The browser's word about a role is never trusted; an attacker-signed "admin" token fails signature verification.
- Server-side role rules (backend/permissions.py): admin sees every store and may assign/update inspections and see Business Impact and Data and model; manager and staff are limited to their own store; staff cannot assign inspections. Verified by tests/test_roles.py.
- Supabase Row Level Security is enabled on profiles and stores: users read/update only their own profile row (a trigger blocks non-admins from changing role, store_id, email or is_active), signup always creates a 'staff' profile, and store rows are visible only to admins or that store's assigned users.
- Inputs validated server-side (pydantic limits, allowed status/outcome lists). SQL uses parameters. Frontend escapes dynamic text. Only the public anon key is exposed to the browser; the service-role key and JWT secret stay server-side in .env (git-ignored).
- Daily uploads are authorized server-side (admin anywhere, manager own store only, staff refused) and validated before anything is stored: size limit from MAX_UPLOAD_MB, format detected from the file's bytes rather than its extension, required columns and numeric types checked, in-file duplicates and already-imported store/SKU/business-date rows skipped, and every invalid row is logged to a per-batch error report instead of being silently discarded.
- Corrections never overwrite history silently: replacing a record writes the previous values to an audit table first. The unique key on (store_id, sku, business_date) prevents accidental duplicate imports at the database level.
- The daily AI job is idempotent per business date and serialized behind a lock; each run records status and timestamps in job_runs, and failures are recorded rather than swallowed. It fabricates nothing: with no records and no configured external source it reports 'awaiting_data'.
## Not done yet (planned)
- Login lockout/rate limiting on repeated failed sign-ins (configure Supabase Auth rate limits and add backend throttling), upload antivirus scanning, audit log UI, password change UI.
- HTTPS in deployment (serve over TLS), a real fetch adapter for EXTERNAL_SOURCE_URL when a retailer source exists, and a formal security review before any internet exposure.
Do not expose this prototype to the internet.
