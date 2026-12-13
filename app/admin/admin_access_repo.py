"""Who besides the main admin account can use the admin portal.

Mirrors app/agents/agent_repo.py's user_kb_permissions pattern: a small
grant table the main admin (ADMIN_EMAIL in app/routers/admin.py) manages
from the Admin Access tab, instead of sharing that account's own password.
"""
from datetime import datetime, timezone
from app.core.database import get_supabase


def is_admin_granted(user_id: str) -> bool:
    db = get_supabase()
    result = db.table("admin_access_grants").select("user_id").eq("user_id", user_id).limit(1).execute()
    return bool(result.data)


def grant_admin_access(user_id: str, email: str, granted_by: str) -> dict:
    db = get_supabase()
    existing = db.table("admin_access_grants").select("user_id").eq("user_id", user_id).limit(1).execute().data
    if existing:
        result = db.table("admin_access_grants").update({
            "email":      email,
            "granted_at": datetime.now(timezone.utc).isoformat(),
            "granted_by": granted_by,
        }).eq("user_id", user_id).execute()
    else:
        result = db.table("admin_access_grants").insert({
            "user_id":    user_id,
            "email":      email,
            "granted_at": datetime.now(timezone.utc).isoformat(),
            "granted_by": granted_by,
        }).execute()
    if not result.data:
        raise RuntimeError("Failed to grant admin access")
    return result.data[0]


def revoke_admin_access(user_id: str) -> None:
    db = get_supabase()
    db.table("admin_access_grants").delete().eq("user_id", user_id).execute()


def list_admin_grants() -> list[dict]:
    db = get_supabase()
    return db.table("admin_access_grants").select("*").execute().data
