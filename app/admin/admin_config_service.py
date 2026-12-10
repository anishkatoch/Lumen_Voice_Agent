"""
Admin configuration service.
Stores provider/limit settings in the admin_config table.
In-memory cache with 5-second TTL so changes propagate to new sessions quickly.

Stale-while-revalidate: once the cache has been filled, a stale read returns
the cached values immediately and refreshes in a background thread. get() is
called synchronously from async hot paths on every live call turn (LLM client
resolution, TTS, STT setup), where a blocking Supabase round trip used to
stall the event loop - and with it the audio receive loop of every active
call - each time the 5s TTL expired.
"""
import threading
import time
from datetime import datetime, timezone
from app.core.database import get_supabase

_cache: dict[str, str] = {}
_cache_time: float = 0.0
CACHE_TTL = 5.0
_refresh_lock = threading.Lock()
_refreshing = False

# Defaults used when a key has no DB row
DEFAULTS: dict[str, str] = {
    "stt_provider":      "deepgram",    # deepgram | openai_whisper | frontier_breaking_silence
    "tts_provider":      "elevenlabs",  # elevenlabs | openai_tts | frontier_game_of_tones
    "tts_elevenlabs_voice_id": "",      # empty = use ELEVENLABS_VOICE_ID env default
    "tts_openai_voice":  "alloy",       # alloy | echo | fable | onyx | nova | shimmer
    "tts_openai_model":  "tts-1",       # tts-1 | tts-1-hd
    "llm_provider":      "openai",      # openai | groq | anthropic | ollama
    "llm_model":         "gpt-4o-mini",
    "llm_api_key":       "",            # override; empty = use env var
    "llm_base_url":      "",            # used for ollama or custom openai-compat endpoints
    "user_kb_max_mb":    "5",
    "agent_kb_max_mb":   "5",
    # The three voice pipelines:
    #   cascade        - Deepgram/Whisper STT -> LLM provider above -> ElevenLabs/OpenAI TTS (per stt_provider/tts_provider)
    #   openai_classic - single-vendor cascade: OpenAI STT (gpt-4o-transcribe/Whisper) -> LLM -> OpenAI TTS, always, regardless of stt_provider/tts_provider
    #   realtime       - OpenAI Realtime API, speech-to-speech, no separate STT/LLM/TTS steps
    "voice_pipeline":    "cascade",
    "realtime_voice":    "marin",       # marin | cedar | alloy | ash | ballad | coral | echo | sage | shimmer | verse
    # Model/deployment name overrides - empty string = use the env/config.yaml
    # default (app.core.config) unchanged. Lets an admin change the model a
    # live call actually uses without a redeploy.
    "azure_openai_deployment":            "",  # overrides AZURE_OPENAI_DEPLOYMENT (the real primary chat model when Azure is configured)
    "azure_openai_embedding_deployment":  "",  # overrides AZURE_OPENAI_EMBEDDING_DEPLOYMENT
    "azure_openai_transcribe_deployment": "",  # overrides AZURE_OPENAI_TRANSCRIBE_DEPLOYMENT
    "stt_model":           "",          # overrides STT_MODEL (Deepgram model, e.g. nova-2)
    "stt_language":        "",          # overrides STT_LANGUAGE (Deepgram language, e.g. en-IN; "multi" needs stt_model=nova-3 for Hindi/English code-switching)
    "tts_elevenlabs_model_id": "",      # overrides TTS_MODEL_ID (ElevenLabs model, e.g. eleven_turbo_v2_5)
    "azure_speech_voice":  "",          # overrides AZURE_SPEECH_VOICE
    "realtime_model":      "",          # overrides REALTIME_MODEL
    # Call retry on no-answer/failure - standalone HR interviews and new HR
    # campaigns' default retry settings both read these.
    "call_retry_interval_minutes": "3",
    "call_retry_max_attempts":     "5",
    # Phone calls only (Twilio/Plivo) - lets a stalled turn (caller mid-number,
    # "um", trailing connector phrase) get a short extension instead of being
    # cut off. "false" disables the extension outright, so every turn ends on
    # the plain silence timer alone. See app/voice/turn_heuristics.py.
    "turn_heuristic_enabled": "true",
    # Which implementation turn_heuristic_enabled above actually runs:
    # heuristic (default) is the keyword/punctuation check in
    # app/voice/turn_heuristics.py; semantic calls a small LLM instead (see
    # app/voice/semantic_turn_detection.py) to judge the transcript's meaning
    # rather than matching words; livekit runs LiveKit's open-source
    # multilingual end-of-turn model in-process instead (see
    # app/voice/livekit_turn_detector_service.py) - no LiveKit server
    # involved, but its first use downloads a ~400MB model. All three are
    # slower than the default except heuristic itself; pick the one worth
    # the extra latency for your traffic.
    "turn_detection_method": "heuristic",   # heuristic | semantic | livekit
    # Spoken filler phrases ("let me check that for you") played while a call
    # is waiting on an actual knowledge-base lookup, so the caller doesn't
    # hear dead air. "false" turns this off for every agent, existing and
    # future, regardless of that agent's own filler_phrases field.
    "filler_phrases_enabled": "true",
    # A short, freshly-generated (not templated) spoken reaction fired the
    # instant any turn ends, covering the dead air before RAG+the real reply
    # produce a first sentence - unlike filler_phrases_enabled above (a fixed
    # per-agent phrase list, scoped only to KB-search tool calls), this calls
    # a cheap LLM fresh on every single turn and applies generally. Off by
    # default - it's an extra LLM call on every turn. See
    # generate_dynamic_ack in app/voice/llm_service.py.
    "dynamic_ack_enabled": "false",
    # Lets the model end a phone call itself (the end_call tool, offered on
    # every call by default - see app.telephony.shared.build_end_call_tool)
    # once the conversation has genuinely finished. "false" is an instant
    # kill switch for every agent, existing and future, if anything about
    # automatic hangups misbehaves in production.
    "end_call_tool_enabled": "true",
    # Instant, no-LLM replies for a bare goodbye/thanks/greeting (see
    # app.voice.fast_reply_service) - skips the RAG+LLM round trip entirely
    # for these unambiguous turns. "false" is an instant kill switch for
    # every agent, existing and future, if a fast reply ever fires on
    # something it shouldn't have.
    "fast_reply_enabled": "true",
    # Which voice activity detector decides speech vs. silence on every call
    # (browser and phone). silero is the default; ten switches to TEN VAD
    # (app/voice/ten_vad_service.py) - lower latency on end-of-speech, but
    # needs the system package libc++1 on the host or it silently falls back
    # to RMS energy detection (see that module's exception handling).
    "vad_provider": "silero",   # silero | ten
    # Turn-taking heuristic word/phrase lists (app/voice/turn_heuristics.py) -
    # comma-separated, empty string meaning "use that module's built-in
    # defaults". Lets an admin add or edit entries from the panel without a
    # redeploy; see app/voice/turn_heuristics.py:_effective_words.
    "turn_heuristic_filler_words": "",
    "turn_heuristic_connector_phrases": "",
    "turn_heuristic_number_words": "",
}


def _load() -> None:
    global _cache, _cache_time
    try:
        db = get_supabase()
        rows = db.table("admin_config").select("key,value").execute().data
        _cache = {**DEFAULTS, **{r["key"]: r["value"] for r in rows}}
    except Exception as e:
        # A transient DB/network hiccup here must not abort every live call
        # that checks e.g. voice_pipeline mid-setup - fall back to defaults
        # and retry after the normal TTL rather than raising.
        print(f"[AdminConfig] Failed to load config, using defaults: {e}")
        _cache = dict(DEFAULTS)
    _cache_time = time.monotonic()


def _refresh_in_background() -> None:
    global _refreshing
    try:
        _load()
    finally:
        with _refresh_lock:
            _refreshing = False


def get_all() -> dict[str, str]:
    global _refreshing
    if not _cache:
        # First read in the process: nothing to serve stale, load inline.
        _load()
    elif time.monotonic() - _cache_time > CACHE_TTL:
        start = False
        with _refresh_lock:
            if not _refreshing:
                _refreshing = True
                start = True
        if start:
            threading.Thread(target=_refresh_in_background, daemon=True).start()
    return dict(_cache)


def get(key: str) -> str:
    return get_all().get(key, DEFAULTS.get(key, ""))


def save(updates: dict[str, str]) -> None:
    db = get_supabase()
    now = datetime.now(timezone.utc).isoformat()
    rows = [{"key": k, "value": str(v), "updated_at": now} for k, v in updates.items()]
    db.table("admin_config").upsert(rows).execute()
    # Update cache immediately so next call in the same process sees the change
    if _cache:
        _cache.update(updates)
