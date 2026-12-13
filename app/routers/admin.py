"""Admin-only routes: KB access requests and system config."""
import asyncio
from fastapi import APIRouter, Depends, HTTPException, Request

from app.auth.dependencies import get_current_user

router = APIRouter(tags=["admin"])


ADMIN_EMAIL = "katochaneesh@gmail.com"

def _is_super_admin(current_user: dict) -> bool:
    return current_user.get("email") == ADMIN_EMAIL

async def _is_admin(current_user: dict) -> bool:
    if _is_super_admin(current_user):
        return True
    from app.admin.admin_access_repo import is_admin_granted
    try:
        return await asyncio.to_thread(is_admin_granted, current_user["sub"])
    except Exception:
        # Fail closed: a DB hiccup must deny a non-super-admin, not raise
        # past this check into a 500 where the caller expects a plain 403.
        return False

async def _require_admin(current_user: dict) -> None:
    if not await _is_admin(current_user):
        raise HTTPException(status_code=403, detail="Admin access required")

def _require_super_admin(current_user: dict) -> None:
    if not _is_super_admin(current_user):
        raise HTTPException(status_code=403, detail="Only the main admin account can manage admin access")

@router.get("/api/admin/kb-requests")
async def admin_list_kb_requests(current_user: dict = Depends(get_current_user)):
    await _require_admin(current_user)
    from app.agents.agent_repo import get_kb_requests
    return await asyncio.to_thread(get_kb_requests)

@router.post("/api/admin/kb-requests/{request_id}/approve")
async def admin_approve_kb_request(request_id: str, current_user: dict = Depends(get_current_user)):
    await _require_admin(current_user)
    from app.agents.agent_repo import resolve_kb_request
    try:
        return await asyncio.to_thread(resolve_kb_request, request_id, current_user["sub"], True)
    except RuntimeError as e:
        raise HTTPException(status_code=404, detail=str(e))

@router.post("/api/admin/kb-requests/{request_id}/reject")
async def admin_reject_kb_request(request_id: str, current_user: dict = Depends(get_current_user)):
    await _require_admin(current_user)
    from app.agents.agent_repo import resolve_kb_request
    try:
        return await asyncio.to_thread(resolve_kb_request, request_id, current_user["sub"], False)
    except RuntimeError as e:
        raise HTTPException(status_code=404, detail=str(e))

@router.post("/api/admin/users/{user_id}/revoke-kb")
async def admin_revoke_kb(user_id: str, current_user: dict = Depends(get_current_user)):
    await _require_admin(current_user)
    from app.agents.agent_repo import revoke_kb_permission
    await asyncio.to_thread(revoke_kb_permission, user_id)
    return {"status": "revoked", "user_id": user_id}

@router.get("/api/admin/kb-users")
async def admin_list_kb_users(current_user: dict = Depends(get_current_user)):
    await _require_admin(current_user)
    from app.agents.agent_repo import get_kb_permitted_users
    return await asyncio.to_thread(get_kb_permitted_users)

@router.get("/api/admin/is-admin")
async def check_is_admin(current_user: dict = Depends(get_current_user)):
    return {
        "is_admin": await _is_admin(current_user),
        "is_super_admin": _is_super_admin(current_user),
        "email": current_user.get("email"),
    }

@router.get("/api/admin/users")
async def admin_list_users(current_user: dict = Depends(get_current_user)):
    """Every user who has an account on the user portal (Supabase Auth),
    with whether each one currently has admin-portal access, for the Admin
    Access tab's grant/revoke list."""
    await _require_admin(current_user)
    from app.admin.admin_access_repo import list_admin_grants

    def _fetch():
        from app.core.database import get_supabase
        db = get_supabase()
        users = []
        page = 1
        while True:
            batch = db.auth.admin.list_users(page=page, per_page=200)
            if not batch:
                break
            users.extend(batch)
            if len(batch) < 200:
                break
            page += 1
        return users

    users, grants = await asyncio.gather(
        asyncio.to_thread(_fetch),
        asyncio.to_thread(list_admin_grants),
    )
    granted_ids = {g["user_id"] for g in grants}
    return [
        {
            "user_id": u.id,
            "email": u.email or u.id,
            "created_at": u.created_at.isoformat() if u.created_at else None,
            "is_super_admin": u.email == ADMIN_EMAIL,
            "is_admin": u.email == ADMIN_EMAIL or u.id in granted_ids,
        }
        for u in users
    ]

@router.post("/api/admin/users/{user_id}/grant-admin")
async def admin_grant_admin(user_id: str, current_user: dict = Depends(get_current_user)):
    """Only the main admin account can hand out admin access - a granted
    admin cannot grant further admins, keeping a single owner of the list."""
    _require_super_admin(current_user)
    from app.core.database import get_supabase
    from app.admin.admin_access_repo import grant_admin_access

    def _lookup_email() -> str:
        db = get_supabase()
        user = db.auth.admin.get_user_by_id(user_id)
        return user.user.email or user_id

    email = await asyncio.to_thread(_lookup_email)
    return await asyncio.to_thread(grant_admin_access, user_id, email, current_user["sub"])

@router.post("/api/admin/users/{user_id}/revoke-admin")
async def admin_revoke_admin(user_id: str, current_user: dict = Depends(get_current_user)):
    _require_super_admin(current_user)
    if user_id == current_user.get("sub"):
        raise HTTPException(status_code=400, detail="Cannot revoke your own access")
    from app.admin.admin_access_repo import revoke_admin_access
    await asyncio.to_thread(revoke_admin_access, user_id)
    return {"status": "revoked", "user_id": user_id}

@router.get("/api/admin/config")
async def get_admin_config(current_user: dict = Depends(get_current_user)):
    await _require_admin(current_user)
    from app.admin.admin_config_service import get_all
    return get_all()

@router.put("/api/admin/config")
async def update_admin_config(request: Request, current_user: dict = Depends(get_current_user)):
    await _require_admin(current_user)
    body = await request.json()
    ALLOWED = {
        "stt_provider", "tts_provider", "tts_elevenlabs_voice_id", "tts_openai_voice", "tts_openai_model",
        "llm_provider", "llm_model", "llm_api_key", "llm_base_url",
        "user_kb_max_mb", "agent_kb_max_mb",
        "voice_pipeline", "realtime_voice",
        "azure_openai_deployment", "azure_openai_embedding_deployment", "azure_openai_transcribe_deployment",
        "stt_model", "stt_language", "tts_elevenlabs_model_id", "azure_speech_voice", "realtime_model",
        "call_retry_interval_minutes", "call_retry_max_attempts",
        "turn_heuristic_enabled", "turn_detection_method", "filler_phrases_enabled", "end_call_tool_enabled", "fast_reply_enabled",
        "dynamic_ack_enabled",
        "vad_provider",
    }
    updates = {k: str(v) for k, v in body.items() if k in ALLOWED}
    if not updates:
        raise HTTPException(status_code=400, detail="No valid config keys provided")
    from app.admin.admin_config_service import save, get_all
    save(updates)
    return get_all()

@router.get("/api/admin/turn-heuristics")
async def admin_get_turn_heuristics(current_user: dict = Depends(get_current_user)):
    """The word/phrase lists the phone-call turn-taking heuristic
    (app/voice/turn_heuristics.py) actually looks for right now - the
    built-in defaults, unless an admin override is saved below, so the
    panel never drifts out of sync with what a live call uses."""
    await _require_admin(current_user)
    from app.voice.turn_heuristics import _effective_words
    filler_words, connector_phrases, number_words = await asyncio.to_thread(_effective_words)
    return {
        "filler_words": sorted(filler_words),
        "connector_phrases": sorted(connector_phrases),
        "number_words": sorted(number_words),
    }

@router.put("/api/admin/turn-heuristics")
async def admin_update_turn_heuristics(request: Request, current_user: dict = Depends(get_current_user)):
    """Lets an admin add to or edit the turn-taking word/phrase lists without
    a redeploy. Each field is optional; an empty list reverts that field to
    app/voice/turn_heuristics.py's built-in defaults."""
    await _require_admin(current_user)
    body = await request.json()
    FIELDS = {
        "filler_words": "turn_heuristic_filler_words",
        "connector_phrases": "turn_heuristic_connector_phrases",
        "number_words": "turn_heuristic_number_words",
    }
    updates: dict[str, str] = {}
    for field, config_key in FIELDS.items():
        if field not in body:
            continue
        values = body[field]
        if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
            raise HTTPException(status_code=400, detail=f"{field} must be a list of strings")
        cleaned = [v.strip().lower() for v in values if v.strip()]
        updates[config_key] = ",".join(cleaned)
    if not updates:
        raise HTTPException(status_code=400, detail="No valid fields provided")

    from app.admin.admin_config_service import save
    await asyncio.to_thread(save, updates)

    from app.voice.turn_heuristics import _effective_words
    filler_words, connector_phrases, number_words = await asyncio.to_thread(_effective_words)
    return {
        "filler_words": sorted(filler_words),
        "connector_phrases": sorted(connector_phrases),
        "number_words": sorted(number_words),
    }

@router.get("/api/admin/status")
async def admin_system_status(current_user: dict = Depends(get_current_user)):
    """Live view of which providers are actually configured via env vars, and
    which one will really handle the next call given the current admin config
    (e.g. Azure OpenAI silently taking over as primary when llm_provider is
    "openai" - this is otherwise invisible from the Providers tab)."""
    await _require_admin(current_user)
    import os
    from app.admin.admin_config_service import get_all
    from app.core.config import (
        AZURE_OPENAI_API_KEY, AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_DEPLOYMENT,
        OPENAI_API_KEY, DEEPGRAM_API_KEY, ELEVENLABS_API_KEY, FRONTIER_API_KEY,
        STT_LANGUAGE,
    )

    cfg = get_all()
    azure_configured = bool(AZURE_OPENAI_API_KEY and AZURE_OPENAI_ENDPOINT)
    llm_provider = cfg.get("llm_provider", "openai")
    effective_deployment = cfg.get("azure_openai_deployment") or AZURE_OPENAI_DEPLOYMENT

    if llm_provider == "openai" and azure_configured:
        effective_llm = {"provider": "azure_openai", "model": effective_deployment,
                          "note": "Azure OpenAI is used first; plain OpenAI is only the fallback if Azure errors."}
    else:
        effective_llm = {"provider": llm_provider, "model": cfg.get("llm_model"), "note": None}

    return {
        "providers": {
            "azure_openai": {"configured": azure_configured, "endpoint": AZURE_OPENAI_ENDPOINT or None,
                              "deployment": effective_deployment if azure_configured else None},
            "openai":       {"configured": bool(OPENAI_API_KEY)},
            "groq":         {"configured": bool(os.environ.get("GROQ_API_KEY"))},
            "anthropic":    {"configured": bool(os.environ.get("ANTHROPIC_API_KEY") or cfg.get("llm_api_key"))},
            "deepgram":     {"configured": bool(DEEPGRAM_API_KEY)},
            "elevenlabs":   {"configured": bool(ELEVENLABS_API_KEY)},
            "frontier":     {"configured": bool(FRONTIER_API_KEY)},
        },
        "active_pipeline": {
            "voice_pipeline": cfg.get("voice_pipeline", "cascade"),
            # stt/tts only describe the "cascade" pipeline - openai_classic
            # always uses OpenAI for both regardless of these, and realtime
            # has neither a separate STT nor TTS step at all.
            "stt": "openai_whisper" if cfg.get("voice_pipeline") == "openai_classic" else cfg.get("stt_provider"),
            "stt_language": cfg.get("stt_language") or STT_LANGUAGE,
            "tts": "openai_tts" if cfg.get("voice_pipeline") == "openai_classic" else cfg.get("tts_provider"),
            "llm": effective_llm,
            "realtime_voice": cfg.get("realtime_voice"),
            "vad": cfg.get("vad_provider", "silero"),
            "turn_detection_method": cfg.get("turn_detection_method", "heuristic"),
        },
    }

@router.get("/api/admin/elevenlabs-voices")
async def admin_list_elevenlabs_voices(current_user: dict = Depends(get_current_user)):
    """Voices this ElevenLabs account can actually use right now - premade
    voices plus anything added to the account's Voice Library - so the admin
    can only ever pick a voice that won't fail mid-call for being outside the
    current plan."""
    await _require_admin(current_user)
    from app.core.config import ELEVENLABS_API_KEY
    if not ELEVENLABS_API_KEY:
        raise HTTPException(status_code=400, detail="ELEVENLABS_API_KEY is not configured")

    def _fetch():
        from elevenlabs.client import ElevenLabs
        client = ElevenLabs(api_key=ELEVENLABS_API_KEY)
        resp = client.voices.get_all()
        voices = []
        for v in resp.voices:
            # available_for_tiers empty/None means no subscription-tier
            # restriction - usable on any plan including free.
            free = not v.available_for_tiers
            voices.append({
                "voice_id": v.voice_id,
                "name": v.name,
                "category": v.category,
                "preview_url": v.preview_url,
                "free": free,
            })
        return voices

    try:
        return await asyncio.to_thread(_fetch)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"ElevenLabs error: {e}")

@router.get("/api/admin/call-accounts")
async def admin_list_call_accounts(current_user: dict = Depends(get_current_user)):
    """Every account that has placed/received at least one call, for the
    Call Analytics account picker - call count, last activity, and email
    (resolved from Supabase Auth, since conversations only stores user_id)."""
    await _require_admin(current_user)
    from app.conversations.conversation_repo import list_call_accounts
    accounts = await asyncio.to_thread(list_call_accounts)

    def _resolve_emails() -> dict[str, str]:
        from app.core.database import get_supabase
        db = get_supabase()
        emails: dict[str, str] = {}
        try:
            page = 1
            while True:
                users = db.auth.admin.list_users(page=page, per_page=200)
                if not users:
                    break
                for u in users:
                    emails[u.id] = u.email or u.id
                if len(users) < 200:
                    break
                page += 1
        except Exception as e:
            print(f"[Admin] Failed to resolve account emails: {e}")
        return emails

    emails = await asyncio.to_thread(_resolve_emails)
    for a in accounts:
        a["email"] = emails.get(a["user_id"], a["user_id"])
    return accounts

@router.get("/api/admin/call-accounts/{user_id}/conversations")
async def admin_list_account_conversations(user_id: str, current_user: dict = Depends(get_current_user)):
    await _require_admin(current_user)
    from app.conversations.conversation_repo import get_conversations
    return await asyncio.to_thread(get_conversations, user_id)

@router.get("/api/admin/call-accounts/{user_id}/conversations/{conversation_id}/messages")
async def admin_get_account_messages(user_id: str, conversation_id: str, current_user: dict = Depends(get_current_user)):
    await _require_admin(current_user)
    from app.conversations.conversation_repo import get_conversation_by_id
    from app.conversations.message_repo import get_conversation_history
    convo = await asyncio.to_thread(get_conversation_by_id, conversation_id)
    if not convo or convo.get("user_id") != user_id:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return await asyncio.to_thread(get_conversation_history, conversation_id)

@router.get("/api/admin/call-accounts/{user_id}/conversations/{conversation_id}/qa")
async def admin_get_account_conversation_qa(user_id: str, conversation_id: str, current_user: dict = Depends(get_current_user)):
    await _require_admin(current_user)
    from app.core.database import get_supabase
    db = get_supabase()
    convo = await asyncio.to_thread(
        lambda: db.table("conversations").select("user_id, call_sid").eq("id", conversation_id).limit(1).execute()
    )
    if not convo.data or convo.data[0]["user_id"] != user_id:
        raise HTTPException(status_code=404, detail="Conversation not found")
    from app.routers.conversations import build_qa_payload
    return await build_qa_payload(convo.data[0].get("call_sid"))

@router.get("/api/admin/feedback")
async def admin_list_feedback(current_user: dict = Depends(get_current_user)):
    await _require_admin(current_user)
    from app.feedback.feedback_repo import get_all_feedback
    return await asyncio.to_thread(get_all_feedback)

@router.post("/api/admin/feedback/{feedback_id}/resolve")
async def admin_resolve_feedback(feedback_id: str, current_user: dict = Depends(get_current_user)):
    await _require_admin(current_user)
    from app.feedback.feedback_repo import resolve_feedback
    try:
        return await asyncio.to_thread(resolve_feedback, feedback_id, current_user["sub"])
    except RuntimeError as e:
        raise HTTPException(status_code=404, detail=str(e))

@router.post("/api/admin/feedback/{feedback_id}/reopen")
async def admin_reopen_feedback(feedback_id: str, current_user: dict = Depends(get_current_user)):
    await _require_admin(current_user)
    from app.feedback.feedback_repo import reopen_feedback
    try:
        return await asyncio.to_thread(reopen_feedback, feedback_id)
    except RuntimeError as e:
        raise HTTPException(status_code=404, detail=str(e))

@router.post("/api/admin/test-llm")
async def admin_test_llm(current_user: dict = Depends(get_current_user)):
    """Fires one real, minimal completion through the currently configured LLM
    chain (same resolution order a live call would use) and reports whether it
    actually works - this is what answers "I can't tell if my model is set up
    right" without needing to place a real voice call."""
    await _require_admin(current_user)
    from app.voice.llm_service import test_llm_connection
    return await test_llm_connection()
