-- StockGuard AI: profiles, stores, secure role helpers and Row Level Security.
-- Apply with: supabase db push   (or paste into the SQL editor of your project).

-- ---------------------------------------------------------------- stores
create table if not exists public.stores (
  store_id   text primary key,
  name       text not null,
  created_at timestamptz not null default now()
);

-- ---------------------------------------------------------------- profiles
create table if not exists public.profiles (
  id         uuid primary key references auth.users (id) on delete cascade,
  full_name  text not null default '',
  email      text not null unique,
  role       text not null default 'staff' check (role in ('admin', 'manager', 'staff')),
  store_id   text references public.stores (store_id),
  is_active  boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists profiles_role_idx  on public.profiles (role);
create index if not exists profiles_store_idx on public.profiles (store_id);

-- ------------------------------------------------------- helper functions
create or replace function public.set_updated_at()
returns trigger language plpgsql security definer set search_path = pg_catalog
as $$ begin new.updated_at = now(); return new; end $$;

create trigger profiles_touch before update on public.profiles
  for each row execute function public.set_updated_at();

-- Role/store of the caller. SECURITY DEFINER so policies can read profiles
-- without recursing into the profiles policies themselves.
create or replace function public.current_app_role()
returns text language sql stable security definer set search_path = pg_catalog, public
as $$ select role from public.profiles where id = auth.uid() $$;

create or replace function public.current_store_ids()
returns text[] language sql stable security definer set search_path = pg_catalog, public
as $$ select coalesce(array[store_id], array[]::text[]) from public.profiles where id = auth.uid() $$;

-- ------------------------------------------------------- signup behaviour
-- Every new auth user gets a profile with the least-privileged role. Nobody can
-- pick admin/manager during public signup: role is fixed to 'staff' here.
create or replace function public.handle_new_user()
returns trigger language plpgsql security definer set search_path = pg_catalog, public
as $$
begin
  insert into public.profiles (id, full_name, email, role, store_id, is_active)
  values (new.id,
          coalesce(new.raw_user_meta_data ->> 'full_name', ''),
          new.email,
          'staff', null, true)
  on conflict (id) do nothing;
  return new;
end $$;

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created after insert on auth.users
  for each row execute function public.handle_new_user();

-- Non-admins may edit only their display name; role, store, email, active flag
-- and the profile owner are admin-controlled fields.
create or replace function public.guard_profile_changes()
returns trigger language plpgsql security definer set search_path = pg_catalog
as $$
declare caller_role text := public.current_app_role();
begin
  if caller_role is distinct from 'admin' then
    if new.role      is distinct from old.role
    or new.store_id  is distinct from old.store_id
    or new.is_active is distinct from old.is_active
    or new.email     is distinct from old.email
    or new.id        is distinct from old.id then
      raise exception 'Only an admin may change role, store, email or active status';
    end if;
  end if;
  return new;
end $$;

create trigger profiles_guard before update on public.profiles
  for each row execute function public.guard_profile_changes();

-- ------------------------------------------------------------- RLS
alter table public.profiles enable row level security;
alter table public.stores   enable row level security;

-- profiles: everyone reads their own row; admins read all rows (user management).
create policy profiles_select on public.profiles
  for select to authenticated
  using (id = auth.uid() or public.current_app_role() = 'admin');

-- profiles: users may update their own row (the trigger blocks privilege fields);
-- admins may update any row.
create policy profiles_update on public.profiles
  for update to authenticated
  using (id = auth.uid() or public.current_app_role() = 'admin')
  with check (id = auth.uid() or public.current_app_role() = 'admin');

-- profiles: inserts only through the admin process or the signup trigger
-- (security definer), never through a self-service request from authenticated.
create policy profiles_insert on public.profiles
  for insert to authenticated
  with check (public.current_app_role() = 'admin');

create policy profiles_delete on public.profiles
  for delete to authenticated
  using (public.current_app_role() = 'admin');

-- stores: admins see every store; managers and staff see only their assigned store.
create policy stores_select on public.stores
  for select to authenticated
  using (public.current_app_role() = 'admin' or public.current_store_ids() @> array[store_id]);

create policy stores_admin_write on public.stores
  for insert to authenticated with check (public.current_app_role() = 'admin');

create policy stores_admin_update on public.stores
  for update to authenticated using (public.current_app_role() = 'admin')
  with check (public.current_app_role() = 'admin');

create policy stores_admin_delete on public.stores
  for delete to authenticated using (public.current_app_role() = 'admin');

-- Inspection rows live in the StockGuard API's own database and are authorized
-- by backend/permissions.py (admin: all stores; manager/staff: own store only).
