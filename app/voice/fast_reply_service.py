"""
Fast, no-LLM "triage" layer for the most common, completely unambiguous
caller turns - a bare goodbye, a bare thanks, a bare greeting. These get an
instant spoken reply with no RAG lookup, no tool-calling, and no LLM round
trip at all, which is exactly where the full pipeline's latency is spent on
turns that never needed any of it.

Deliberately conservative: classify_fast_intent only matches when the WHOLE
utterance (after normalizing case/punctuation) is one of a short curated set
of phrases below. A fast reply REPLACES the real answer instead of just
covering a wait like a filler phrase does, so a false match here is far more
costly than picking the wrong filler category - anything that isn't an exact
match falls through to the normal dynamic pipeline unchanged.
"""
import random
import re

FAST_REPLY_PHRASES_BY_CATEGORY: dict[str, list[str]] = {
    # Pairs with schedule_end_call in the telephony pipelines - same closing
    # intent the end_call tool already covers, just skipping the LLM
    # round-trip for the unambiguous cases below.
    "goodbye": [
        "Thanks for calling, take care!",
        "Goodbye, have a great day!",
        "Bye now, take care!",
        "Thanks, bye!",
    ],
    "thanks": [
        "You're welcome!",
        "Anytime!",
        "No problem at all!",
        "Happy to help!",
    ],
    "greeting": [
        "Hi there! How can I help?",
        "Hello! What can I do for you?",
        "Hey! Go ahead, I'm listening.",
    ],
}

_FAST_INTENT_CATEGORIES = ("goodbye", "thanks", "greeting")

# Whole-utterance matches only - never a substring/keyword check inside a
# longer sentence. "no thanks I don't want that" or "bye, actually wait"
# must NOT match; only these exact (normalized) forms do.
_GOODBYE_PHRASES = {
    "bye", "goodbye", "bye bye", "good bye", "see you", "see ya",
    "thats all", "that is all", "thats it", "that is it", "nothing else",
    "no thats all", "ok bye", "okay bye", "alright bye", "bye thanks", "thanks bye",
}
_THANKS_PHRASES = {
    "thanks", "thank you", "thanks a lot", "thank you so much", "appreciate it",
    "ok thanks", "okay thanks", "alright thanks", "cool thanks", "great thanks",
    "thank you very much", "much appreciated",
}
_GREETING_PHRASES = {
    "hi", "hello", "hey", "hi there", "hello there", "hey there", "yo",
}

_PUNCT_RE = re.compile(r"[^\w\s]")
_WS_RE = re.compile(r"\s+")


def _normalize(text: str) -> str:
    text = _PUNCT_RE.sub("", (text or "").strip().lower())
    return _WS_RE.sub(" ", text).strip()


def classify_fast_intent(transcript: str) -> str | None:
    """Returns 'goodbye' / 'thanks' / 'greeting' only for a whole-utterance
    match against the curated sets above, else None - meaning: send this
    through the real pipeline, same as always. Never guesses."""
    text = _normalize(transcript)
    if not text:
        return None
    if text in _GOODBYE_PHRASES:
        return "goodbye"
    if text in _THANKS_PHRASES:
        return "thanks"
    if text in _GREETING_PHRASES:
        return "greeting"
    return None


def get_fast_reply_phrases(category: str) -> list[str]:
    if category not in _FAST_INTENT_CATEGORIES:
        return []
    return FAST_REPLY_PHRASES_BY_CATEGORY.get(category, [])


def pick_fast_reply(category: str, last_used: str | None = None) -> str:
    """random.choice over get_fast_reply_phrases(category), excluding
    `last_used` when there's another option - mirrors pick_filler_phrase's
    anti-repeat logic in app/voice/llm_service.py."""
    options = get_fast_reply_phrases(category)
    if not options:
        return ""
    if last_used and len(options) > 1:
        narrowed = [o for o in options if o != last_used]
        if narrowed:
            options = narrowed
    return random.choice(options)
