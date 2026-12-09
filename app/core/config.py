import os
import yaml
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

_ROOT = Path(__file__).parent.parent.parent
_cfg: dict = {}


def _load() -> dict:
    global _cfg
    if not _cfg:
        with open(_ROOT / "config.yaml") as f:
            _cfg = yaml.safe_load(f)
    return _cfg


def cfg(*keys: str, default=None):
    """Traverse nested config keys. cfg('llm', 'model') → config.yaml llm.model"""
    node = _load()
    for k in keys:
        if not isinstance(node, dict):
            return default
        node = node.get(k, default)
        if node is None:
            return default
    return node


# ─── Secrets from .env ───────────────────────────────────────────────
# DB params stored separately so special characters ($, @, #) in passwords
# are passed raw to psycopg2 - no URL encoding needed, no parsing issues.
DB_HOST     = os.environ["DB_HOST"]
DB_PORT     = int(os.environ.get("DB_PORT", "5432"))
DB_USER     = os.environ["DB_USER"]
DB_PASSWORD = os.environ["DB_PASSWORD"]
DB_NAME     = os.environ.get("DB_NAME", "postgres")

# Convenience URL for tools that need it - password is URL-encoded safely here
from urllib.parse import quote_plus as _qp
DATABASE_URL = f"postgresql://{DB_USER}:{_qp(DB_PASSWORD)}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
SUPABASE_URL            = os.environ["SUPABASE_URL"]
SUPABASE_ANON_KEY       = os.environ["SUPABASE_ANON_KEY"]
# Must be the real service-role key, not a silent fallback to the anon key -
# get_supabase() uses this for every DB call in the app, with no DB-level RLS
# backstop (see app/core/database.py); a silent anon-key fallback would cause
# widespread, hard-to-diagnose empty-result/permission failures the moment
# RLS is enabled on any table, with nothing in the logs pointing at the cause.
SUPABASE_SERVICE_ROLE_KEY = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
SUPABASE_JWT_SECRET     = os.environ.get("SUPABASE_JWT_SECRET") or ""
OPENAI_API_KEY          = os.environ["OPENAI_API_KEY"]

# Azure OpenAI - primary LLM source when configured (falls back to plain OpenAI
# below if unset or if a request to Azure fails). Optional: leaving these unset
# keeps today's plain-OpenAI-only behavior unchanged.
AZURE_OPENAI_API_KEY     = os.environ.get("AZURE_OPENAI_API_KEY", "")
AZURE_OPENAI_ENDPOINT    = os.environ.get("AZURE_OPENAI_ENDPOINT", "")
AZURE_OPENAI_API_VERSION = os.environ.get("AZURE_OPENAI_API_VERSION", "2024-10-21")
AZURE_OPENAI_DEPLOYMENT  = os.environ.get("AZURE_OPENAI_DEPLOYMENT", "gpt-4.1-mini")
AZURE_OPENAI_EMBEDDING_DEPLOYMENT = os.environ.get("AZURE_OPENAI_EMBEDDING_DEPLOYMENT", "text-embedding-3-small")
AZURE_OPENAI_TRANSCRIBE_DEPLOYMENT = os.environ.get("AZURE_OPENAI_TRANSCRIBE_DEPLOYMENT", "gpt-4o-transcribe")

# Azure AI Speech (Cognitive Services neural TTS) - a DIFFERENT resource from
# Azure OpenAI above (own key/region, not an OpenAI-compatible endpoint).
# Primary TTS source for the "openai_classic" voice pipeline; optional -
# falls back to plain OpenAI TTS if unset or if a call fails.
AZURE_SPEECH_KEY    = os.environ.get("AZURE_SPEECH_KEY", "")
AZURE_SPEECH_REGION = os.environ.get("AZURE_SPEECH_REGION", "")
AZURE_SPEECH_VOICE  = os.environ.get("AZURE_SPEECH_VOICE", "en-US-AndrewNeural")

# Inventiv Frontier (Breaking Silence STT / Game of Tones TTS) - optional
# alternate stt_provider/tts_provider pair, selectable from the admin console.
FRONTIER_API_KEY = os.environ.get("FRONTIER_API_KEY", "")

DEEPGRAM_API_KEY        = os.environ["DEEPGRAM_API_KEY"]
if not DEEPGRAM_API_KEY:
    raise RuntimeError("DEEPGRAM_API_KEY is set but empty - provide a valid Deepgram API key")
ELEVENLABS_API_KEY      = os.environ["ELEVENLABS_API_KEY"]
WEBHOOK_SECRET          = os.environ.get("WEBHOOK_SECRET", "")
HUGGINGFACE_API_KEY     = os.environ.get("HUGGINGFACE_API_KEY", "")

# ─── Non-secrets from config.yaml ────────────────────────────────────
STORAGE_BUCKET          = cfg("storage", "bucket", default="documents")
# Per-agent uploaded background-ambience WAV files (app/voice/ambience_service.py)
# - separate bucket from STORAGE_BUCKET above since these are binary audio
# loops, not KB documents, and have their own lifecycle (one object per
# upload, deleted when replaced or removed).
AMBIENCE_STORAGE_BUCKET = cfg("storage", "ambience_bucket", default="agent-ambience")

CORS_ORIGINS            = cfg("cors", "allowed_origins", default=[])

VAD_SENSITIVITY          = float(cfg("vad", "speech_sensitivity",    default=0.70))
VAD_BARGE_IN_SENSITIVITY = float(cfg("vad", "barge_in_sensitivity",  default=0.50))
VAD_SILENCE_LIMIT        = int(cfg("vad",   "silence_limit_chunks",  default=4))
VAD_MIN_SPEECH           = int(cfg("vad",   "min_speech_chunks",     default=2))
VAD_SILERO_MIN           = float(cfg("vad", "silero_threshold_min",  default=0.20))
VAD_SILERO_MAX           = float(cfg("vad", "silero_threshold_max",  default=0.80))
VAD_TEN_MIN              = float(cfg("vad", "ten_threshold_min",     default=0.66))
VAD_TEN_MAX              = float(cfg("vad", "ten_threshold_max",     default=0.95))

TURN_HEURISTIC_ENABLED        = bool(cfg("vad", "turn_heuristic_enabled", default=True))
# Which implementation decides "did the caller actually finish talking?" -
# heuristic is the keyword/punctuation check in app/voice/turn_heuristics.py
# (default, no added latency); semantic calls a small LLM instead, see
# app/voice/semantic_turn_detection.py. Admin-overridable without a redeploy.
TURN_DETECTION_METHOD         = cfg("vad", "turn_detection_method", default="heuristic")

# Silence (ms) Deepgram must see before it marks a transcript result
# speech_final=True - its own ASR-integrated end-of-turn signal, exposed by
# StreamingTranscriber.has_speech_final() alongside the existing VAD silence
# count. Nothing reads has_speech_final() yet, so this is additive only.
DEEPGRAM_ENDPOINTING_MS       = int(cfg("vad", "deepgram_endpointing_ms", default=300))

LLM_MODEL               = cfg("llm", "model", default="gpt-4o")
LLM_TIMEOUT             = int(cfg("llm", "timeout_seconds", default=10))
LLM_MAX_TOKENS          = int(cfg("llm", "max_tokens", default=500))
LLM_TEMPERATURE         = float(cfg("llm", "temperature", default=0.7))
LLM_FALLBACK_MODEL      = cfg("llm", "fallback_model", default="gpt-5-mini")
MEMORY_MODEL            = cfg("llm", "memory_model", default="gpt-4o-mini")
MEMORY_MAX_TOKENS       = int(cfg("llm", "memory_max_tokens", default=300))
MEMORY_UPDATE_EVERY     = int(cfg("llm", "memory_update_every", default=10))

STT_MODEL               = cfg("stt", "model", default="nova-2")
STT_LANGUAGE            = cfg("stt", "language", default="en-US")
STT_TIMEOUT             = int(cfg("stt", "timeout_seconds", default=8))

TTS_MODEL_ID            = cfg("tts", "model_id", default="eleven_turbo_v2_5")
TTS_VOICE_ID            = os.environ.get("ELEVENLABS_VOICE_ID") or cfg("tts", "voice_id", default="JBFqnCBsd6RMkjVDRZzb")
TTS_OUTPUT_FORMAT       = cfg("tts", "output_format", default="mp3_44100_128")
TTS_STABILITY           = float(cfg("tts", "stability", default=0.5))
TTS_SIMILARITY_BOOST    = float(cfg("tts", "similarity_boost", default=0.75))
TTS_STYLE               = float(cfg("tts", "style", default=0.0))
TTS_SPEAKER_BOOST       = bool(cfg("tts", "use_speaker_boost", default=True))

# ─── OpenAI Realtime Pipeline ────────────────────────────────────────
# A third, independent pipeline - speech-to-speech via OpenAI's Realtime
# API. Always uses plain OPENAI_API_KEY (never Azure). When active, calls
# bypass Deepgram, llm_service, and ElevenLabs/OpenAI TTS entirely - audio
# is bridged directly to/from the Realtime model. This is just the
# config.yaml default - admin_config's "realtime_model" key (Providers tab)
# overrides it live, same as "voice_pipeline"/"realtime_voice".
REALTIME_MODEL = cfg("realtime_pipeline", "model", default="gpt-realtime")

WS_MAX_USERS            = int(cfg("websocket", "max_concurrent_users", default=50))

SENTIMENT_MODEL         = cfg("sentiment", "model",                default="j-hartmann/emotion-english-distilroberta-base")
SENTIMENT_TIMEOUT       = int(cfg("sentiment", "timeout_seconds",   default=35))
SENTIMENT_MAX_RETRIES   = int(cfg("sentiment", "max_retries",       default=3))
SENTIMENT_MAX_CONCURRENT= int(cfg("sentiment", "max_concurrent_calls", default=3))
SENTIMENT_MAX_CHARS     = int(cfg("sentiment", "max_text_chars",    default=2000))

RAG_TOP_K               = int(cfg("rag", "top_k", default=3))
RAG_EMBEDDING_MODEL     = cfg("rag", "embedding_model", default="text-embedding-3-small")

# Flat per-minute estimate used to compute Call Analytics' cost_usd - not a
# real billed amount from Twilio/OpenAI/ElevenLabs, just a configurable rate.
CALL_COST_PER_MINUTE_USD = float(cfg("call_analytics", "cost_per_minute_usd", default=0.0))
