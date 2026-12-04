"""
VAD service - uses TEN VAD (TEN-framework/ten-vad) as an alternative to Silero.
Same detect_speech(audio_bytes, sensitivity) -> bool contract as vad_service.py
so app.voice.vad_service can dispatch to either backend transparently.

TEN VAD is a genuinely streaming model: its internal noise-floor tracking
takes several frames to settle. A fresh handler's very first frame sits at
~0.25-0.45 probability even on pure silence or quiet background noise -
confirmed empirically - already above a typical sensitivity threshold. So a
single persistent handler is kept per call (keyed by its asyncio Task, found
via asyncio.current_task() - stable for every detect_speech() call made from
within one phone call's or websocket session's own handler coroutine, and
distinct across concurrent calls) rather than one shared globally or a fresh
one per invocation. A global handler would mix different concurrent calls'
internal state together; a fresh one every call never lets that settling
happen at all, so every window looks like speech, forever - this was an
actual bug caught live: every call logged speech=True continuously, even on
silence. The handler is dropped via the task's add_done_callback once that
call ends, so nothing leaks across calls.
"""
import asyncio
import numpy as np
from app.core.config import VAD_TEN_MIN, VAD_TEN_MAX

HOP_SIZE = 256  # 16ms at 16kHz - one of TEN VAD's two optimized frame sizes

_session_handlers: dict = {}


def _get_or_create_handler(task):
    """Must be called from the event loop thread (not the executor) - the
    dict is only ever touched here, so no lock is needed: asyncio.Task
    scheduling is single-threaded even though detect_speech's actual audio
    processing later runs in a worker thread."""
    handler = _session_handlers.get(task)
    if handler is not None:
        return handler
    from ten_vad import TenVad
    handler = TenVad(hop_size=HOP_SIZE, threshold=0.5)
    _session_handlers[task] = handler
    if task is not None:
        task.add_done_callback(lambda t: _session_handlers.pop(t, None))
    return handler


def _detect_speech_sync(audio_bytes: bytes, sensitivity: float, handler) -> bool:
    """
    TEN VAD on raw PCM bytes (int16, mono, 16kHz).
    sensitivity 0.0-1.0: higher = easier to trigger.
    `handler` is this call's persistent TenVad instance (or None if it could
    not be created, e.g. libc++1 missing) - see _get_or_create_handler.
    Falls back to RMS if the native library is unavailable or errors.
    """
    if len(audio_bytes) % 2 != 0:
        audio_bytes = audio_bytes[:-1]
    if not audio_bytes:
        return False

    audio_array = np.frombuffer(audio_bytes, dtype=np.int16)

    try:
        if handler is None:
            raise RuntimeError("TEN VAD handler unavailable")

        # sensitivity → TEN VAD probability threshold (inverse), same mapping
        # shape as Silero's in vad_service.py. The handler's own constructor
        # threshold is irrelevant here - it only affects its internal flag,
        # which this function never reads, always comparing the raw
        # probability against this call's own threshold instead.
        ten_threshold = VAD_TEN_MIN + (1.0 - sensitivity) * (VAD_TEN_MAX - VAD_TEN_MIN)

        padded = audio_array
        if len(padded) < HOP_SIZE:
            padded = np.pad(padded, (0, HOP_SIZE - len(padded)))

        probs = []
        for i in range(0, len(padded) - HOP_SIZE + 1, HOP_SIZE):
            prob, _flag = handler.process(padded[i:i + HOP_SIZE])
            probs.append(prob)

        max_prob = max(probs) if probs else 0.0
        is_speech = max_prob > ten_threshold
        if is_speech:
            print(f"[VAD-TEN] max_prob={max_prob:.3f} threshold={ten_threshold:.2f} speech={is_speech}")
        return is_speech

    except Exception as e:
        print(f"[VAD-TEN] TEN VAD error ({e}), using RMS fallback")
        rms = float(np.sqrt(np.mean((audio_array.astype(np.float32) / 32768.0) ** 2)))
        rms_threshold = 0.005 + (1.0 - sensitivity) * 0.095
        is_speech = rms > rms_threshold
        print(f"[VAD-TEN] rms={rms:.4f} threshold={rms_threshold:.4f} speech={is_speech}")
        return is_speech


async def detect_speech(audio_bytes: bytes, sensitivity: float = 0.5) -> bool:
    """Async wrapper - runs the actual processing in a threadpool so it never
    blocks the event loop, but resolves this call's persistent handler here
    on the event loop thread first (see _get_or_create_handler)."""
    task = asyncio.current_task()
    try:
        handler = _get_or_create_handler(task)
    except Exception:
        handler = None  # e.g. libc++1 missing - _detect_speech_sync falls back to RMS
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _detect_speech_sync, audio_bytes, sensitivity, handler)
