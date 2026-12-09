"""Generates the placeholder background-ambience loop WAVs under
app/voice/assets/ambience/ - run this once and commit the resulting files.

These are simple numpy-synthesized stand-ins (filtered noise beds, not real
recordings) so the background-ambience feature works end-to-end today. Swap
in real recordings later by replacing these files - no code changes needed,
as long as the replacement is mono PCM16 @ 16000 Hz.

Usage:
    python scripts/generate_ambience_assets.py
"""
import wave
from pathlib import Path

import numpy as np

SAMPLE_RATE = 16000
DURATION_SECONDS = 20
FADE_SECONDS = 0.05
OUT_DIR = Path(__file__).resolve().parent.parent / "app" / "voice" / "assets" / "ambience"


def _fade_edges(samples: np.ndarray) -> np.ndarray:
    """Short fade-in/out so the loop point never clicks or cuts a transient
    (the sparse keyboard clicks especially) in half."""
    n_fade = int(FADE_SECONDS * SAMPLE_RATE)
    window = np.linspace(0.0, 1.0, n_fade, dtype=np.float32)
    out = samples.copy()
    out[:n_fade] *= window
    out[-n_fade:] *= window[::-1]
    return out


def _normalize(samples: np.ndarray, peak: float) -> np.ndarray:
    current_peak = np.max(np.abs(samples)) or 1.0
    return samples * (peak / current_peak)


def generate_office(seed: int = 1) -> np.ndarray:
    """Low filtered brown-noise murmur - a generic office hum."""
    rng = np.random.default_rng(seed)
    n = DURATION_SECONDS * SAMPLE_RATE
    white = rng.standard_normal(n).astype(np.float32)
    brown = np.cumsum(white)
    # remove DC drift with a long moving-average high-pass
    window = SAMPLE_RATE // 4
    kernel = np.ones(window) / window
    trend = np.convolve(brown, kernel, mode="same")
    bed = brown - trend
    bed = _normalize(bed, peak=32767 * 0.08)  # ~-22dBFS, modest
    return _fade_edges(bed).astype(np.int16)


def generate_call_center(seed: int = 2) -> np.ndarray:
    """Same bed as office, with a slow swelling/receding amplitude envelope
    to suggest a crowd murmuring, without needing real voice formants."""
    rng = np.random.default_rng(seed)
    n = DURATION_SECONDS * SAMPLE_RATE
    white = rng.standard_normal(n).astype(np.float32)
    brown = np.cumsum(white)
    window = SAMPLE_RATE // 4
    kernel = np.ones(window) / window
    trend = np.convolve(brown, kernel, mode="same")
    bed = brown - trend

    env_white = rng.standard_normal(n).astype(np.float32)
    env_window = int(SAMPLE_RATE / 0.2)  # ~0.2Hz wander
    env_kernel = np.ones(env_window) / env_window
    envelope = np.convolve(env_white, env_kernel, mode="same")
    envelope = _normalize(envelope, peak=1.0)
    bed = bed * (1.0 + 0.15 * envelope)

    bed = _normalize(bed, peak=32767 * 0.09)
    return _fade_edges(bed).astype(np.int16)


def generate_keyboard_typing(seed: int = 3, n_clicks: int = 22) -> np.ndarray:
    """Near-silent noise floor with sparse randomly-timed click transients."""
    rng = np.random.default_rng(seed)
    n = DURATION_SECONDS * SAMPLE_RATE
    floor = rng.standard_normal(n).astype(np.float32) * (32767 * 0.004)

    click_positions = rng.choice(n - 1000, size=n_clicks, replace=False)
    for pos in sorted(click_positions):
        click_len = rng.integers(int(0.005 * SAMPLE_RATE), int(0.015 * SAMPLE_RATE))
        burst = rng.standard_normal(click_len).astype(np.float32)
        # crude high-pass: first difference emphasizes the sharp attack
        burst = np.diff(burst, prepend=0.0)
        decay = np.exp(-np.arange(click_len) / (click_len / 4))
        burst *= decay
        burst = _normalize(burst, peak=32767 * 0.5)
        floor[pos:pos + click_len] += burst

    return _fade_edges(np.clip(floor, -32767, 32767)).astype(np.int16)


def _write_wav(path: Path, samples: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(samples.tobytes())


def main() -> None:
    presets = {
        "office.wav": generate_office(),
        "call_center.wav": generate_call_center(),
        "keyboard_typing.wav": generate_keyboard_typing(),
    }
    for filename, samples in presets.items():
        path = OUT_DIR / filename
        _write_wav(path, samples)
        print(f"Wrote {path} ({len(samples) / SAMPLE_RATE:.1f}s, {path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
