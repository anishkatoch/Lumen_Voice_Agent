"""
LLM-based ("semantic") alternative to the keyword heuristic in
turn_heuristics.py. Same job - guess whether the live partial transcript is
a finished thought or a mid-sentence fragment - but by asking a small model
to judge the sentence's meaning instead of matching words/punctuation.

Opt-in via the admin `turn_detection_method` setting ("heuristic" | "semantic"
in admin_config, default "heuristic") - see turn_heuristics.check_turn_unfinished
for the dispatch. This is a second method, not a replacement: the keyword
heuristic stays the default so existing calls are unaffected.

Deliberately conservative, same as sounds_unfinished(): any error, timeout,
or unclear model reply returns False ("let the turn end"), so this can only
ever extend the wait, never shorten it.
"""

import logging

logger = logging.getLogger(__name__)

# Small/fast model and a short timeout - this sits on the silence-timer hot
# path of a live call, so it must come back well inside the pause an admin
# configured, not just "eventually".
SEMANTIC_TURN_MODEL = "gpt-4o-mini"
SEMANTIC_TURN_TIMEOUT_S = 1.5

_SYSTEM_PROMPT = (
    "You judge whether a live speech-to-text transcript is a complete "
    "thought or a sentence the speaker is still in the middle of. The "
    "transcript may be informal, cut off, or missing punctuation. Reply "
    "with exactly one word: COMPLETE or INCOMPLETE."
)


async def sounds_unfinished(text: str | None) -> bool:
    """Best-effort guess that `text` is a mid-thought fragment rather than
    a completed utterance, using an LLM instead of keyword matching."""
    if not text or not text.strip():
        return False

    try:
        from app.voice.llm_service import _get_openai
        client = _get_openai()
        response = await client.chat.completions.create(
            model=SEMANTIC_TURN_MODEL,
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": text.strip()},
            ],
            max_tokens=5,
            temperature=0,
            timeout=SEMANTIC_TURN_TIMEOUT_S,
        )
        verdict = (response.choices[0].message.content or "").strip().upper()
        return verdict.startswith("INCOMPLETE")
    except Exception:
        logger.debug("Semantic turn detection failed, treating turn as complete", exc_info=True)
        return False
