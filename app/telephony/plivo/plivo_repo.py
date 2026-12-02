from app.core.database import get_supabase


def get_phone_numbers(user_id: str) -> list[dict]:
    db = get_supabase()
    return (
        db.table("plivo_phone_numbers")
        .select("*")
        .eq("user_id", user_id)
        .order("created_at", desc=False)
        .execute()
        .data
    )


def get_phone_number(number_id: str, user_id: str) -> dict | None:
    db = get_supabase()
    result = (
        db.table("plivo_phone_numbers")
        .select("*")
        .eq("id", number_id)
        .eq("user_id", user_id)
        .limit(1)
        .execute()
    )
    return result.data[0] if result.data else None


def get_number_by_phone(phone_number: str) -> dict | None:
    """Look up an active number record by phone number string.
    A number set to direction='outbound' is caller-ID-only, and direction='none'
    is not used by Lumen at all (freeing the number up for another agent) -
    inbound calls to either are not routed to an agent, so both are excluded here.

    Numbers are stored in E.164 (with a leading '+', enforced by the add-number
    form), but Plivo's inbound voice webhook posts "To" without the leading
    '+' - an exact match against the stored value would never hit, so both
    forms are tried here.

    Nothing stops the same phone_number string from existing in more than one
    row (e.g. re-adding a number and attaching it to a different agent leaves
    the old row behind instead of replacing it) - ordered by created_at desc
    so the most recently (re)assigned row wins instead of whichever one the
    database happened to return first, which was silently routing live calls
    to a stale agent (found live 2026-11-27)."""
    db = get_supabase()
    candidates = {phone_number, phone_number.lstrip("+"), "+" + phone_number.lstrip("+")}
    result = (
        db.table("plivo_phone_numbers")
        .select("*")
        .in_("phone_number", list(candidates))
        .eq("is_active", True)
        .neq("direction", "outbound")
        .neq("direction", "none")
        .order("created_at", desc=True)
        .limit(1)
        .execute()
    )
    return result.data[0] if result.data else None


def _resolve_direction_conflicts(
    phone_number: str, user_id: str, new_direction: str, exclude_id: str | None = None
) -> list[dict]:
    """A number can be inbound for one agent and outbound for another, but
    never inbound (or outbound) for two agents at once - call routing can
    only ever answer with one of them (see get_number_by_phone's own
    most-recent-wins fallback, which this prevents from ever having to
    apply). Any other active row for this phone_number whose direction
    already overlaps with new_direction's capability is forced to 'none'
    instead of being left as a silently-stale duplicate. Returns the rows
    that were demoted, so the caller can warn whoever just made this change.
    Matches both +-prefixed and bare forms, same as get_number_by_phone."""
    wants_inbound = new_direction in ("inbound", "both")
    wants_outbound = new_direction in ("outbound", "both")
    if not wants_inbound and not wants_outbound:
        return []
    db = get_supabase()
    candidates = list({phone_number, phone_number.lstrip("+"), "+" + phone_number.lstrip("+")})
    query = (
        db.table("plivo_phone_numbers")
        .select("id, agent_id, direction")
        .eq("user_id", user_id)
        .in_("phone_number", candidates)
        .eq("is_active", True)
    )
    if exclude_id:
        query = query.neq("id", exclude_id)
    demoted = []
    for row in query.execute().data:
        direction = row.get("direction", "both")
        has_inbound = direction in ("inbound", "both")
        has_outbound = direction in ("outbound", "both")
        if (wants_inbound and has_inbound) or (wants_outbound and has_outbound):
            db.table("plivo_phone_numbers").update({"direction": "none"}).eq("id", row["id"]).execute()
            demoted.append(row)
    return demoted


def create_phone_number(
    user_id: str,
    phone_number: str,
    friendly_name: str | None = None,
    plivo_account_id: str | None = None,
) -> dict:
    db = get_supabase()
    phone_number = phone_number.strip()
    result = (
        db.table("plivo_phone_numbers")
        .insert(
            {
                "user_id": user_id,
                "phone_number": phone_number,
                "friendly_name": friendly_name,
                "plivo_account_id": plivo_account_id,
            }
        )
        .execute()
    )
    if not result.data:
        raise RuntimeError("Failed to add phone number")
    # Deliberately no conflict check here: a brand-new row always starts at
    # the DB's own direction='both' default (migration 0030) before anyone
    # has actually assigned it a direction, and PlivoPhoneNumberCreate above
    # has no direction field - there's nothing to resolve yet. Conflicts are
    # only ever real once update_phone_number sets an explicit direction;
    # checking here too would wrongly demote a legitimate existing inbound
    # assignment the instant a second row for the same number is added,
    # even if that new row is about to be set to outbound, not inbound.
    return result.data[0]


def update_phone_number(number_id: str, user_id: str, **fields) -> dict:
    allowed = {"friendly_name", "is_active", "plivo_account_id", "direction"}
    update = {k: v for k, v in fields.items() if k in allowed}
    db = get_supabase()
    result = (
        db.table("plivo_phone_numbers")
        .update(update)
        .eq("id", number_id)
        .eq("user_id", user_id)
        .execute()
    )
    if not result.data:
        raise RuntimeError("Phone number not found")
    row = result.data[0]
    if "direction" in update:
        demoted = _resolve_direction_conflicts(row["phone_number"], user_id, update["direction"], exclude_id=number_id)
        if demoted:
            row["_direction_conflicts"] = demoted
    return row


def attach_number_to_agent(number_id: str, user_id: str, agent_id: str) -> dict:
    db = get_supabase()
    result = (
        db.table("plivo_phone_numbers")
        .update({"agent_id": agent_id})
        .eq("id", number_id)
        .eq("user_id", user_id)
        .execute()
    )
    if not result.data:
        raise RuntimeError("Phone number not found")
    return result.data[0]


def detach_number_from_agent(number_id: str, user_id: str) -> dict:
    db = get_supabase()
    result = (
        db.table("plivo_phone_numbers")
        .update({"agent_id": None})
        .eq("id", number_id)
        .eq("user_id", user_id)
        .execute()
    )
    if not result.data:
        raise RuntimeError("Phone number not found")
    return result.data[0]


def delete_phone_number(number_id: str, user_id: str) -> None:
    db = get_supabase()
    db.table("plivo_phone_numbers").delete().eq("id", number_id).eq(
        "user_id", user_id
    ).execute()


def get_from_number(user_id: str, agent_id: str) -> dict | None:
    """
    Pick a Plivo 'from' number for an outbound call: the agent's own attached
    number, falling back to any other active number for the user. Mirrors
    app/twilio_repo.py's get_from_number for the Plivo side.
    """
    db = get_supabase()
    # direction='inbound' numbers are answer-only and direction='none' numbers
    # aren't used by Lumen at all, so neither is ever used as the outbound
    # caller ID; 'outbound' and 'both' qualify.
    result = (
        db.table("plivo_phone_numbers")
        .select("phone_number, plivo_account_id")
        .eq("user_id", user_id)
        .eq("agent_id", agent_id)
        .eq("is_active", True)
        .neq("direction", "inbound")
        .neq("direction", "none")
        .limit(1)
        .execute()
    )
    if not result.data:
        result = (
            db.table("plivo_phone_numbers")
            .select("phone_number, plivo_account_id")
            .eq("user_id", user_id)
            .eq("is_active", True)
            .neq("direction", "inbound")
            .neq("direction", "none")
            .limit(1)
            .execute()
        )
    return result.data[0] if result.data else None


def get_number_for_agent(user_id: str, agent_id: str) -> dict | None:
    """Active Plivo number attached specifically to this agent (no
    user-wide fallback) - used to decide, additively, whether an outbound
    HR call should go out over Plivo instead of Twilio. direction='none'
    numbers aren't used by Lumen at all, so they're excluded here too."""
    db = get_supabase()
    result = (
        db.table("plivo_phone_numbers")
        .select("phone_number, plivo_account_id")
        .eq("user_id", user_id)
        .eq("agent_id", agent_id)
        .eq("is_active", True)
        .neq("direction", "none")
        .limit(1)
        .execute()
    )
    return result.data[0] if result.data else None
