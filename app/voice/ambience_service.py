"""Per-agent background ambience - mixes a faint looping ambient sound (office
chatter, call-center hum, keyboard typing) under the agent's own TTS voice.

Only active while the agent is actually speaking (wraps the TTS chunk
generator at the same chokepoint every reply/greeting/filler/ack already
flows through), never during silence or the caller's turn - Twilio, Plivo,
and the browser widget only, not the Realtime bridge (which never calls
_speak() and so never touches this module).

Assets are one canonical 16 kHz mono PCM16 WAV per preset under
app/voice/assets/ambience/ - the 8 kHz telephony variant is derived once at
runtime via the existing twilio_call_service resampler and cached, so
swapping in a real recording later means replacing exactly one file.
"""
import threading
from pathlib import Path

import numpy as np

AMBIENCE_PRESETS: dict[str, str] = {
    "office": "office.wav",
    "call_center": "call_center.wav",
    "keyboard_typing": "keyboard_typing.wav",
}

_ASSETS_DIR = Path(__file__).parent / "assets" / "ambience"
_SOURCE_SAMPLE_RATE = 16000

# volume=100 -> gain 0.4, so ambience always stays clearly secondary to the voice
_VOLUME_TO_GAIN = 0.004

# A looping ambience track only needs to be a few seconds - long enough not
# to feel like it's visibly repeating, short enough to keep uploads cheap.
MIN_CUSTOM_AMBIENCE_SECONDS = 1
MAX_CUSTOM_AMBIENCE_SECONDS = 60

_lock = threading.Lock()
_base_16k: dict[str, np.ndarray] = {}
_base_8k: dict[str, np.ndarray] = {}

# Custom per-agent uploads, keyed by storage path rather than agent_id - a
# path is unique per upload and never reused (upload_custom_ambience always
# mints a fresh uuid), so a re-upload can never collide with a stale cached
# decode of the file it's replacing.
_custom_base_16k: dict[str, np.ndarray] = {}
_custom_base_8k: dict[str, np.ndarray] = {}


class UnsupportedAmbienceAudio(ValueError):
    """Raised by decode_uploaded_ambience_wav when an uploaded file can't be
    used as a looping ambience track - the message is written to be shown
    to the user as-is (see the ambience-upload route)."""


def _load_base_16k(preset: str) -> np.ndarray:
    import wave

    path = _ASSETS_DIR / AMBIENCE_PRESETS[preset]
    with wave.open(str(path), "rb") as wf:
        pcm = wf.readframes(wf.getnframes())
    return np.frombuffer(pcm, dtype=np.int16).copy()


def _get_base_samples(preset: str, sample_rate: int) -> np.ndarray | None:
    """Lazily decode and cache a preset's loop at both sample rates. The
    cached arrays are never mutated after creation (next_chunk() only reads
    from them), so concurrent calls - even sharing the same preset - can
    safely share one copy in memory."""
    if preset not in AMBIENCE_PRESETS:
        return None
    with _lock:
        if preset not in _base_16k:
            _base_16k[preset] = _load_base_16k(preset)
            from app.telephony.twilio.twilio_call_service import resample_16k_to_8k
            _base_8k[preset] = np.frombuffer(
                resample_16k_to_8k(_base_16k[preset].tobytes()), dtype=np.int16
            )
    return _base_16k[preset] if sample_rate == _SOURCE_SAMPLE_RATE else _base_8k[preset]


def _download_custom_wav(storage_path: str) -> bytes | None:
    from app.core.database import get_supabase
    from app.core.config import AMBIENCE_STORAGE_BUCKET
    try:
        return get_supabase().storage.from_(AMBIENCE_STORAGE_BUCKET).download(storage_path)
    except Exception as e:
        print(f"[Ambience] Failed to download custom sound {storage_path}: {e}")
        return None


def _get_custom_base_samples(storage_path: str, sample_rate: int) -> np.ndarray | None:
    """Same lazy-decode-and-cache role as _get_base_samples above, but for a
    specific agent's uploaded file instead of a bundled preset. A failed
    download is never cached, so a transient Storage hiccup gets retried on
    the next call instead of permanently disabling the agent's ambience."""
    with _lock:
        if storage_path not in _custom_base_16k:
            raw = _download_custom_wav(storage_path)
            if not raw:
                return None
            import io, wave
            with wave.open(io.BytesIO(raw), "rb") as wf:
                pcm = wf.readframes(wf.getnframes())
            base = np.frombuffer(pcm, dtype=np.int16).copy()
            _custom_base_16k[storage_path] = base
            from app.telephony.twilio.twilio_call_service import resample_16k_to_8k
            _custom_base_8k[storage_path] = np.frombuffer(
                resample_16k_to_8k(base.tobytes()), dtype=np.int16
            )
    return _custom_base_16k[storage_path] if sample_rate == _SOURCE_SAMPLE_RATE else _custom_base_8k[storage_path]


class AmbienceLoop:
    """One per call. Holds a continuously-advancing read cursor over the
    cached base loop, so the sound never restarts or stutters across the
    many separate _speak() calls (one per sentence/filler/ack) within a
    single call - it just keeps playing from wherever it left off,
    including across a barge-in that cuts a sentence short."""

    def __init__(self, preset: str, volume: int, sample_rate: int):
        self.volume = max(0, min(100, volume))
        self.sample_rate = sample_rate
        self._base = _get_base_samples(preset, sample_rate)
        self._pos = 0
        self.enabled = self._base is not None and len(self._base) > 0 and self.volume > 0

    @classmethod
    def for_custom(cls, storage_path: str, volume: int, sample_rate: int) -> "AmbienceLoop":
        """Same shape as __init__ above, but loads a specific agent's
        uploaded file (_get_custom_base_samples) instead of a bundled
        preset - see build_ambience_loop's dispatch on ambience_preset."""
        self = cls.__new__(cls)
        self.volume = max(0, min(100, volume))
        self.sample_rate = sample_rate
        self._base = _get_custom_base_samples(storage_path, sample_rate)
        self._pos = 0
        self.enabled = self._base is not None and len(self._base) > 0 and self.volume > 0
        return self

    def next_chunk(self, n_samples: int) -> np.ndarray:
        base = self._base
        idx = (self._pos + np.arange(n_samples)) % len(base)
        self._pos = (self._pos + n_samples) % len(base)
        return base[idx]


def mix_pcm16(voice: np.ndarray, ambience: np.ndarray, volume: int) -> np.ndarray:
    """Add volume-scaled ambience under the voice. Adds in int32 and clips to
    the int16 range before casting back - adding directly in int16 would
    silently wrap around instead of clipping on loud peaks."""
    gain = max(0, min(100, volume)) * _VOLUME_TO_GAIN
    mixed = voice.astype(np.int32) + (ambience.astype(np.int32) * gain).astype(np.int32)
    return np.clip(mixed, -32768, 32767).astype(np.int16)


async def wrap_with_ambience(chunk_gen, ambience_loop: "AmbienceLoop | None", codec: str = "pcm16"):
    """Wraps a TTS chunk async-generator, mixing in the ambience loop under
    each chunk. codec="mulaw" for Twilio/Plivo (each chunk is G.711 mu-law
    8kHz), codec="pcm16" for the browser widget (raw PCM16 16kHz). Passes
    chunks through completely unchanged when there's no active loop, so a
    disabled agent's call path is untouched."""
    if ambience_loop is None or not ambience_loop.enabled:
        async for chunk in chunk_gen:
            yield chunk
        return

    from app.telephony.twilio.twilio_call_service import mulaw_decode, mulaw_encode

    leftover = b""
    async for chunk in chunk_gen:
        if codec == "mulaw":
            raw = mulaw_decode(chunk)  # 1 byte -> 1 sample, always aligned
        else:
            raw = leftover + chunk
            if len(raw) % 2:
                # PCM16 chunks come straight off a network stream and aren't
                # guaranteed to end on a 2-byte sample boundary - carry the
                # odd trailing byte forward instead of letting np.frombuffer
                # raise on it.
                leftover, raw = raw[-1:], raw[:-1]
            else:
                leftover = b""
        voice = np.frombuffer(raw, dtype=np.int16)
        if len(voice) == 0:
            continue
        mixed = mix_pcm16(voice, ambience_loop.next_chunk(len(voice)), ambience_loop.volume)
        out = mixed.tobytes()
        yield mulaw_encode(out) if codec == "mulaw" else out


def build_ambience_loop(agent: dict, sample_rate: int) -> "AmbienceLoop | None":
    """None when the agent has ambience off - callers can pass this straight
    into wrap_with_ambience() without an extra branch."""
    if not agent.get("ambience_enabled"):
        return None
    preset = agent.get("ambience_preset") or "office"
    volume = agent.get("ambience_volume", 20)
    if preset == "custom":
        storage_path = agent.get("ambience_custom_path")
        if not storage_path:
            # Selected but nothing uploaded yet (or it was removed) -
            # disabled rather than falling back to a bundled preset the
            # agent never actually chose.
            return None
        return AmbienceLoop.for_custom(storage_path, volume, sample_rate)
    return AmbienceLoop(preset, volume, sample_rate)


def decode_uploaded_ambience_wav(file_bytes: bytes) -> bytes:
    """Validates an uploaded WAV file and converts it into the same
    canonical format the bundled presets ship as - 16 kHz mono PCM16 - so it
    can be cached and looped by _get_custom_base_samples exactly like a
    bundled preset. Raises UnsupportedAmbienceAudio (message meant to be
    shown to the user as-is) on anything that can't be used.

    Only PCM16 WAV is accepted - mp3/m4a/float WAV etc. need converting to
    WAV first. Decoding arbitrary codecs would pull in a whole new audio
    backend (ffmpeg/pydub) for what's meant to stay a faint background
    loop, not a quality-critical asset."""
    import io, wave
    try:
        with wave.open(io.BytesIO(file_bytes), "rb") as wf:
            n_channels = wf.getnchannels()
            sample_rate = wf.getframerate()
            sample_width = wf.getsampwidth()
            raw = wf.readframes(wf.getnframes())
    except Exception:
        raise UnsupportedAmbienceAudio(
            "Couldn't read that as a WAV file. Export it as a 16-bit PCM WAV and try again."
        )

    if sample_width != 2:
        raise UnsupportedAmbienceAudio("Only 16-bit PCM WAV files are supported.")
    if n_channels not in (1, 2):
        raise UnsupportedAmbienceAudio("Only mono or stereo WAV files are supported.")
    if not sample_rate:
        raise UnsupportedAmbienceAudio("Couldn't read that WAV file's sample rate.")

    samples = np.frombuffer(raw, dtype=np.int16)
    if n_channels == 2:
        samples = samples.reshape(-1, 2).mean(axis=1).astype(np.int16)

    duration_s = len(samples) / sample_rate
    if duration_s < MIN_CUSTOM_AMBIENCE_SECONDS:
        raise UnsupportedAmbienceAudio(
            f"That clip is too short to loop - use at least {MIN_CUSTOM_AMBIENCE_SECONDS} second."
        )
    if duration_s > MAX_CUSTOM_AMBIENCE_SECONDS:
        raise UnsupportedAmbienceAudio(
            f"That clip is too long - keep it under {MAX_CUSTOM_AMBIENCE_SECONDS} seconds "
            f"(it loops continuously, so it doesn't need to be long)."
        )

    if sample_rate != _SOURCE_SAMPLE_RATE:
        from app.voice.realtime_service import resample_pcm16
        samples = np.frombuffer(
            resample_pcm16(samples.tobytes(), sample_rate, _SOURCE_SAMPLE_RATE), dtype=np.int16
        )

    buf = io.BytesIO()
    with wave.open(buf, "wb") as out_wf:
        out_wf.setnchannels(1)
        out_wf.setsampwidth(2)
        out_wf.setframerate(_SOURCE_SAMPLE_RATE)
        out_wf.writeframes(samples.tobytes())
    return buf.getvalue()


def upload_custom_ambience(agent_id: str, wav_bytes: bytes) -> str:
    """Stores an already-validated/converted WAV (decode_uploaded_ambience_wav)
    under a fresh, never-reused path, so a stale cached decode of the file
    it's replacing can never be served. Returns the storage object path to
    save as the agent's ambience_custom_path."""
    import uuid
    from app.core.database import get_supabase
    from app.core.config import AMBIENCE_STORAGE_BUCKET
    db = get_supabase()
    try:
        db.storage.create_bucket(AMBIENCE_STORAGE_BUCKET, options={"public": False})
    except Exception:
        pass  # already exists
    path = f"{agent_id}/{uuid.uuid4().hex}.wav"
    db.storage.from_(AMBIENCE_STORAGE_BUCKET).upload(
        path, wav_bytes, file_options={"content-type": "audio/wav"}
    )
    return path


def delete_custom_ambience(storage_path: str) -> None:
    """Best-effort cleanup when an agent replaces or removes its custom
    sound - never raises. A leaked storage object is harmless (wasted
    space); failing the agent update over it would not be."""
    from app.core.database import get_supabase
    from app.core.config import AMBIENCE_STORAGE_BUCKET
    try:
        get_supabase().storage.from_(AMBIENCE_STORAGE_BUCKET).remove([storage_path])
    except Exception as e:
        print(f"[Ambience] Failed to delete custom sound {storage_path}: {e}")
    _custom_base_16k.pop(storage_path, None)
    _custom_base_8k.pop(storage_path, None)


def get_preset_preview_wav(preset: str) -> bytes | None:
    """Raw WAV bytes for a bundled preset, straight off disk - backs the
    ambience-preview route so the browser plays exactly what a call would
    use, with no decode/re-encode round trip."""
    if preset not in AMBIENCE_PRESETS:
        return None
    path = _ASSETS_DIR / AMBIENCE_PRESETS[preset]
    if not path.exists():
        return None
    return path.read_bytes()


def get_custom_preview_wav(storage_path: str) -> bytes | None:
    """Raw WAV bytes for an agent's uploaded custom sound - backs the
    ambience-preview route, same role as get_preset_preview_wav above."""
    return _download_custom_wav(storage_path)
