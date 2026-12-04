"""
VAD service - uses TEN VAD (TEN-framework/ten-vad) as an alternative to Silero.
Same detect_speech(audio_bytes, sensitivity) -> bool contract as vad_service.py
so app.voice.vad_service can dispatch to either backend transparently.

A fresh TenVad handler is created per call rather than reused across calls.
The native handler keeps streaming filter state between process() calls, and
detect_speech here is invoked once per buffered audio window from whichever
session happens to be running on that executor thread - sharing one handler
across concurrent calls (different phone calls at the same time) would mix
their internal state together and corrupt results for both. Silero avoids
this by calling model.reset_states() on every call; TEN VAD exposes no reset,
so a new handler per call is the equivalent.
"""
import asyncio
import numpy as np
from app.core.config import VAD_TEN_MIN, VAD_TEN_MAX

HOP_SIZE = 256  # 16ms at 16kHz - one of TEN VAD's two optimized frame sizes


def _detect_speech_sync(audio_bytes: bytes, sensitivity: float = 0.5) -> bool:
    """
    TEN VAD on raw PCM bytes (int16, mono, 16kHz).
    sensitivity 0.0-1.0: higher = easier to trigger.
    Falls back to RMS if the native library call fails (e.g. libc++1 missing).
    """
    if len(audio_bytes) % 2 != 0:
        audio_bytes = audio_bytes[:-1]
    if not audio_bytes:
        return False

    audio_array = np.frombuffer(audio_bytes, dtype=np.int16)

    try:
        from ten_vad import TenVad

        # sensitivity → TEN VAD probability threshold (inverse), same mapping
        # shape as Silero's in vad_service.py.
        ten_threshold = VAD_TEN_MIN + (1.0 - sensitivity) * (VAD_TEN_MAX - VAD_TEN_MIN)

        padded = audio_array
        if len(padded) < HOP_SIZE:
            padded = np.pad(padded, (0, HOP_SIZE - len(padded)))

        vad = TenVad(hop_size=HOP_SIZE, threshold=ten_threshold)
        probs = []
        for i in range(0, len(padded) - HOP_SIZE + 1, HOP_SIZE):
            prob, _flag = vad.process(padded[i:i + HOP_SIZE])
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
    """Async wrapper - runs in threadpool so it never blocks the event loop."""
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _detect_speech_sync, audio_bytes, sensitivity)
