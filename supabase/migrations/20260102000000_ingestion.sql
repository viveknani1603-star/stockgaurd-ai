-- StockGuard AI: daily ingestion tables (mirror of the app's operational schema) with RLS.
-- The FastAPI backend is the writer (service-role key). These tables let dashboards and
-- audits live in Supabase without duplicating the app's auth: roles and stores come from
-- public.profiles via the helper functions created in the profiles migration.

create table if not exists public.import_batches (
  id             bigint primary key,
  store_id       text not null references public.stores (store_id),
  business_date  date not null,
  filename       text not null,
  status         text not null check (status in ('committed', 'failed')),
  rows_total     integer not null default 0,
  rows_valid     integer not null default 0,
  rows_invalid   integer not null default 0,
  created_by     text not null default '',
  created_at     timestamptz not null default now()
);
create index if not exists import_batches_store_idx on public.import_batches (store_id, business_date);

create table if not exists public.import_records (
  store_id       text not null references public.stores (store_id),
  sku            text not null,
  business_date  date not null,
  sales          double precision,          -- null means the feed sent no value; never invented
  on_hand        double precision,
  receipts       double precision default 0,
  promo          integer default 0,
  festival       integer default 0,
  batch_id       bigint not null references public.import_batches (id) on delete cascade,
  imported_at    timestamptz not null default now(),
  primary key (store_id, sku, business_date)   -- prevents accidental duplicate imports
);
create index if not exists import_records_date_idx on public.import_records (business_date);

create table if not exists public.import_errors (
  id         bigint primary key,
  batch_id   bigint not null references public.import_batches (id) on delete cascade,
  row_number integer,
  field      text,
  message    text not null,
  raw        text default ''
);
create index if not exists import_errors_batch_idx on public.import_errors (batch_id);

create table if not exists public.analysis_runs (
  id            bigint primary key,
  started_at    timestamptz not null,
  finished_at   timestamptz,
  status        text not null,
  records_used  integer,
  stores        integer,
  alerts        integer,
  triggered_by  text not null default 'system'
);

create table if not exists public.risk_alerts (
  id            bigint primary key,
  run_id        bigint not null references public.analysis_runs (id) on delete cascade,
  store_id      text not null references public.stores (store_id),
  sku           text not null,
  risk_score    double precision not null,
  prediction    text not null,
  confidence    double precision,
  reasons       jsonb not null default '[]',
  recommended_action text not null default ''
);
create index if not exists risk_alerts_run_idx on public.risk_alerts (run_id);

create table if not exists public.job_runs (
  id          bigint primary key,
  run_date    date not null unique,          -- idempotent daily job
  status      text not null check (status in ('completed', 'failed', 'awaiting_data', 'already_completed')),
  message     text not null default '',
  started_at  timestamptz not null,
  finished_at timestamptz
);

-- ----------------------------------------------------------------------------- RLS
alter table public.import_batches  enable row level security;
alter table public.import_records  enable row level security;
alter table public.import_errors   enable row level security;
alter table public.analysis_runs   enable row level security;
alter table public.risk_alerts     enable row level security;
alter table public.job_runs        enable row level security;

-- Managers and admins manage imports; staff can read their own store's imports for context.
create policy import_batches_select on public.import_batches for select to authenticated
  using (public.current_app_role() = 'admin' or public.current_store_ids() @> array[store_id]);
create policy import_batches_write on public.import_batches for all to authenticated
  using (public.current_app_role() in ('admin', 'manager') and (
    public.current_app_role() = 'admin' or public.current_store_ids() @> array[store_id]))
  with check (public.current_app_role() in ('admin', 'manager') and (
    public.current_app_role() = 'admin' or public.current_store_ids() @> array[store_id]));

create policy import_records_select on public.import_records for select to authenticated
  using (public.current_app_role() = 'admin' or public.current_store_ids() @> array[store_id]);
create policy import_records_write on public.import_records for all to authenticated
  using (public.current_app_role() in ('admin', 'manager') and (
    public.current_app_role() = 'admin' or public.current_store_ids() @> array[store_id]))
  with check (public.current_app_role() in ('admin', 'manager') and (
    public.current_app_role() = 'admin' or public.current_store_ids() @> array[store_id]));

-- Error reports follow the same store scoping; staff cannot read them.
create policy import_errors_select on public.import_errors for select to authenticated
  using (exists (select 1 from public.import_batches b
                 where b.id = import_errors.batch_id
                   and (public.current_app_role() = 'admin'
                        or public.current_store_ids() @> array[b.store_id])));

-- Analysis runs and risk alerts are read-only for humans; the backend writes them.
create policy analysis_runs_select on public.analysis_runs for select to authenticated
  using (public.current_app_role() = 'admin');
create policy risk_alerts_select on public.risk_alerts for select to authenticated
  using (public.current_app_role() = 'admin' or public.current_store_ids() @> array[store_id]);

-- Scheduled-job configuration and history are admin-only.
create policy job_runs_admin on public.job_runs for select to authenticated
  using (public.current_app_role() = 'admin');
