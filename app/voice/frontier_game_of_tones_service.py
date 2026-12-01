"""
Inventiv Frontier "Game of Tones" TTS - drop-in for elevenlabs_service when
tts_provider = "frontier_game_of_tones".

Single-shot REST call (no server-side streaming is exposed by this API):
POST https://frontier-api.rhombee.com/ext/api/a/game-of-tones/speak with
header X-API-Key: <key> and JSON body {"input": text, "model": model},
returns Content-Type: audio/wav bytes. Verified: mono 16-bit PCM at 24000 Hz,
so it is resampled to 16 kHz to match the frontend's existing player path
(same as openai_tts_service.py's 24k -> 16k resample).
"""
import io
import wave
from typing import AsyncGenerator
import httpx
import numpy as np
from app.core.config import FRONTIER_API_KEY

_SPEAK_URL = "https://frontier-api.rhombee.com/ext/api/a/game-of-tones/speak"


async def text_to_speech_frontier(
    text: str,
    model: str = "kokoro-82m-int8",
) -> AsyncGenerator[bytes, None]:
    """Yields raw PCM chunks (16 kHz, 16-bit signed, mono).

    Fetches the full WAV response, resamples it, and yields it in chunks -
    this API has no streaming response, so there's nothing to gain by
    yielding before the full response has arrived."""
    print(f"[Frontier TTS] model={model} text={text[:60]}")
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                _SPEAK_URL,
                headers={"X-API-Key": FRONTIER_API_KEY},
                json={"input": text, "model": model},
            )
            resp.raise_for_status()
            wav_bytes = resp.content

        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            channels = wf.getnchannels()
            sample_rate = wf.getframerate()
            sample_width = wf.getsampwidth()
            pcm = wf.readframes(wf.getnframes())

        if sample_width != 2:
            print(f"[Frontier TTS] Unexpected sample width {sample_width} bytes - expected 16-bit PCM")
            return
        if channels != 1:
            # Collapse to mono by taking every Nth frame's first channel -
            # the API has only ever returned mono in testing, this is just
            # a safety net so an unexpected multi-channel response doesn't
            # play back at the wrong speed/pitch.
            samples = np.frombuffer(pcm, dtype=np.int16).reshape(-1, channels)
            pcm = samples[:, 0].tobytes()

        out = _resample(pcm, from_rate=sample_rate, to_rate=16000)
        if not out:
            return

        count = 0
        chunk_size = 4096
        for i in range(0, len(out), chunk_size):
            count += 1
            yield out[i:i + chunk_size]
        print(f"[Frontier TTS] Done - {count} chunks, source {sample_rate}Hz -> 16000Hz")
    except Exception as e:
        import traceback
        print(f"[Frontier TTS] Error: {type(e).__name__}: {e}")
        traceback.print_exc()


def _resample(pcm_bytes: bytes, from_rate: int, to_rate: int) -> bytes:
    """Resample int16 PCM via linear interpolation."""
    if from_rate == to_rate or not pcm_bytes:
        return pcm_bytes
    samples = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32)
    n_out = int(len(samples) * to_rate / from_rate)
    indices = np.linspace(0, len(samples) - 1, n_out)
    resampled = np.interp(indices, np.arange(len(samples)), samples).astype(np.int16)
    return resampled.tobytes()
