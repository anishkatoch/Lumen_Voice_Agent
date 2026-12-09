"""
Text-only heuristic for "did the caller actually finish talking?"

Pure string checks on the live partial transcript - no model, no extra
network call, no added latency. Meant to sit on top of silence-based VAD
endpointing: when the caller goes quiet, this decides whether the pause
looks like a real end-of-turn or a mid-sentence hesitation, so the pipeline
can grant a short extension instead of cutting them off.

Deliberately conservative - on anything ambiguous it returns False ("let the
turn end"), so it can only ever extend the wait, never shorten it.
"""

import re

# Public (no leading underscore): read by app/routers/admin.py to show the
# admin "Turn-taking" settings panel what this heuristic actually looks for,
# so the frontend never hardcodes a second copy of this list.
FILLER_WORDS = {
    # Only non-lexical disfluency sounds - Deepgram's *live* transcript lags
    # the actual audio by a word or two, so by the time our silence timer
    # fires, the partial routinely ends on an ordinary word ("the", "and",
    # "is"...) simply because recognition hasn't caught up yet, not because
    # the speaker paused there. That false signal was confirmed in testing:
    # a fully-finished question ("...leave policy?") showed its partial as
    # "...about the" right at decision time, wrongly extending the wait by
    # a full second on an already-complete turn. "um"/"uh" don't have that
    # problem - STT never hallucinates a disfluency sound that wasn't
    # actually spoken, so these are safe regardless of lag.
    "um", "uh", "umm", "uhh",
}

CONNECTOR_PHRASES = (
    "i mean", "you know", "i think", "i guess", "like i said",
    "sort of", "kind of", "let me think", "give me a second",
    "hold on", "one sec", "one second",
)

# A bare number sitting alone at the end of a partial is usually only half
# of a longer number a caller is still saying - a time ("nine" ... "fifteen"),
# a phone number, a price, a quantity. Those have a natural micro-pause
# between words that a single tight phrase ("nine-thirty", "ten o'clock")
# doesn't, so the plain silence timer can fire mid-number. Flagging it costs
# nothing when the caller really was done (one extra ~1s extension, capped),
# but recovers the rest of the number when they weren't.
NUMBER_WORDS = {
    "oh", "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
    "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen",
    "nineteen", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety",
    "hundred", "thousand", "quarter", "half",
}

_WORD_RE = re.compile(r"[a-z']+")
_TRAILING_DIGITS_RE = re.compile(r"\d\s*$")


def _split(value: str) -> list[str]:
    return [w.strip().lower() for w in value.split(",") if w.strip()]


def _effective_words() -> tuple[set[str], tuple[str, ...], set[str]]:
    """The admin panel (app/routers/admin.py) lets an admin add to or edit
    these lists without a redeploy - stored as comma-separated strings in
    admin_config, empty meaning "use the built-in defaults above"."""
    from app.admin.admin_config_service import get_all
    cfg = get_all()

    filler_override = cfg.get("turn_heuristic_filler_words", "")
    connector_override = cfg.get("turn_heuristic_connector_phrases", "")
    number_override = cfg.get("turn_heuristic_number_words", "")

    filler_words = set(_split(filler_override)) if filler_override.strip() else FILLER_WORDS
    connector_phrases = tuple(_split(connector_override)) if connector_override.strip() else CONNECTOR_PHRASES
    number_words = set(_split(number_override)) if number_override.strip() else NUMBER_WORDS
    return filler_words, connector_phrases, number_words


def sounds_unfinished(text: str | None) -> bool:
    """Best-effort guess that `text` is a mid-thought fragment rather than
    a completed utterance."""
    if not text:
        return False
    stripped = text.strip()
    if not stripped:
        return False
    lowered = stripped.lower()

    filler_words, connector_phrases, number_words = _effective_words()

    if lowered.endswith(connector_phrases):
        return True
    if stripped.endswith((",", "-", "–", "—")):
        return True
    if _TRAILING_DIGITS_RE.search(stripped):
        return True

    words = _WORD_RE.findall(lowered)
    if words and (words[-1] in filler_words or words[-1] in number_words):
        return True

    return False


async def check_turn_unfinished(text: str | None, method: str = "heuristic") -> bool:
    """Dispatches to sounds_unfinished() above, or to one of the model-based
    alternatives, based on the admin `turn_detection_method` setting. Call
    sites await this instead of calling sounds_unfinished() directly so any
    method can be selected without touching the pipeline code.

    - "semantic": app/voice/semantic_turn_detection.py (OpenAI call)
    - "livekit":  app/voice/livekit_turn_detector_service.py (LiveKit's
      open-source multilingual model, run in-process - no LiveKit server)
    """
    if method == "semantic":
        from app.voice.semantic_turn_detection import sounds_unfinished as semantic_sounds_unfinished
        return await semantic_sounds_unfinished(text)
    if method == "livekit":
        from app.voice.livekit_turn_detector_service import sounds_unfinished as livekit_sounds_unfinished
        return await livekit_sounds_unfinished(text)
    return sounds_unfinished(text)
