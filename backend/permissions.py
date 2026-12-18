"""Who may see and do what. Every rule here is enforced on the server in backend/app.py.

Roles (mapped from the Supabase profiles table by backend/supabase_auth.py):
  admin   (regional_admin)  every store; may assign and update inspections; sees Business Impact and Data and model.
  manager (store_manager)   own store only; may assign and update inspections there.
  staff   (store_employee)   own store only; may update inspections there but cannot assign new ones.
"""
ADMIN = "regional_admin"


def is_admin(user) -> bool:
    return bool(user) and user.get("role") == ADMIN


def store_scope(user):
    """None means every store (admin). Otherwise the one store this user may see."""
    return None if is_admin(user) else (user or {}).get("store_id")


def can_see_store(user, store_id) -> bool:
    scope = store_scope(user)
    return scope is None or scope == store_id


def can_assign(user) -> bool:
    return bool(user) and user.get("role") in (ADMIN, "store_manager")


def can_update(user, inspection) -> bool:
    """Employees and managers may update inspections, but only inside their own store."""
    return can_see_store(user, inspection["store_id"])


def can_view_impact(user) -> bool:
    return is_admin(user)


def can_view_data_quality(user) -> bool:
    return is_admin(user)


def can_manage_data(user) -> bool:
    """Admins manage every store's imports; managers upload and inspect their own store only."""
    return bool(user) and user.get("role") in (ADMIN, "store_manager")


def can_manage_jobs(user) -> bool:
    return is_admin(user)
