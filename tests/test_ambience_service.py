"""
Tests for the background ambience feature (app/voice/ambience_service.py):
- AmbienceLoop cursor advances monotonically and wraps across the loop boundary
- mix_pcm16 volume scaling and clipping
- wrap_with_ambience pass-through when disabled, mulaw round-trip, and the
  odd-byte-boundary carry for PCM16 chunks
- build_ambience_loop's defensive handling of disabled/unknown/zero-volume agents
"""
import numpy as np
import pytest

from app.voice import ambience_service as amb

pytestmark = pytest.mark.asyncio


async def _agen(chunks):
    for c in chunks:
        yield c


def _make_loop(base: np.ndarray, volume: int = 50, sample_rate: int = 16000) -> amb.AmbienceLoop:
    """Build an AmbienceLoop against a synthetic base array, bypassing the
    real asset cache - pure unit test of the cursor math."""
    loop = amb.AmbienceLoop.__new__(amb.AmbienceLoop)
    loop.volume = max(0, min(100, volume))
    loop.sample_rate = sample_rate
    loop._base = base
    loop._pos = 0
    loop.enabled = len(base) > 0 and loop.volume > 0
    return loop


def test_preset_registry_assets_exist():
    for filename in amb.AMBIENCE_PRESETS.values():
        path = amb._ASSETS_DIR / filename
        assert path.exists(), f"missing ambience asset: {path}"


def test_loop_cursor_advances_and_wraps():
    base = np.arange(10, dtype=np.int16)
    loop = _make_loop(base)

    first = loop.next_chunk(4)
    assert list(first) == [0, 1, 2, 3]

    second = loop.next_chunk(4)
    assert list(second) == [4, 5, 6, 7]

    # straddles the end of the 10-sample base - should wrap back to 0
    third = loop.next_chunk(4)
    assert list(third) == [8, 9, 0, 1]


def test_loop_cursor_persists_across_many_calls():
    base = np.arange(5, dtype=np.int16)
    loop = _make_loop(base)
    seen = []
    for _ in range(7):
        seen.extend(loop.next_chunk(2))
    # 14 samples pulled 2 at a time from a 5-sample loop, cursor never resets
    assert seen == [(i % 5) for i in range(14)]


def test_mix_pcm16_volume_zero_is_identity():
    voice = np.array([100, -200, 300], dtype=np.int16)
    ambience = np.array([32767, -32768, 1000], dtype=np.int16)
    mixed = amb.mix_pcm16(voice, ambience, volume=0)
    assert list(mixed) == list(voice)


def test_mix_pcm16_volume_scaling():
    voice = np.array([0, 0], dtype=np.int16)
    ambience = np.array([1000, -1000], dtype=np.int16)
    mixed = amb.mix_pcm16(voice, ambience, volume=100)
    expected_gain = 100 * amb._VOLUME_TO_GAIN
    assert mixed[0] == pytest.approx(1000 * expected_gain, abs=1)
    assert mixed[1] == pytest.approx(-1000 * expected_gain, abs=1)


def test_mix_pcm16_clips_without_wraparound():
    voice = np.array([32767, -32768], dtype=np.int16)
    ambience = np.array([32767, -32768], dtype=np.int16)
    mixed = amb.mix_pcm16(voice, ambience, volume=100)
    assert mixed[0] == 32767
    assert mixed[1] == -32768
    assert mixed.dtype == np.int16


async def test_wrap_with_ambience_none_loop_is_passthrough():
    chunks = [b"abcd", b"efgh"]
    out = [c async for c in amb.wrap_with_ambience(_agen(chunks), None)]
    assert out == chunks


async def test_wrap_with_ambience_disabled_loop_is_passthrough():
    loop = _make_loop(np.array([], dtype=np.int16), volume=0)
    assert loop.enabled is False
    chunks = [b"abcd", b"efgh"]
    out = [c async for c in amb.wrap_with_ambience(_agen(chunks), loop)]
    assert out == chunks


async def test_wrap_with_ambience_mulaw_roundtrip():
    from app.telephony.twilio.twilio_call_service import mulaw_decode, mulaw_encode

    pcm = np.array([1000, 2000, -1500, 500], dtype=np.int16).tobytes()
    mulaw_chunk = mulaw_encode(pcm)
    base = np.full(8000, 5000, dtype=np.int16)  # loud ambience so the mix is visible
    loop = _make_loop(base, volume=100, sample_rate=8000)

    out = [c async for c in amb.wrap_with_ambience(_agen([mulaw_chunk]), loop, codec="mulaw")]
    assert len(out) == 1
    mixed_pcm = mulaw_decode(out[0])
    assert len(mixed_pcm) == len(pcm)
    # mu-law is lossy, so just assert the mix moved the signal, not exact values
    assert mixed_pcm != mulaw_decode(mulaw_chunk)


async def test_wrap_with_ambience_handles_odd_byte_boundaries():
    # Intentionally split a PCM16 stream on non-sample boundaries (3 bytes,
    # then 5, etc.) - regression test for the leftover-byte carry.
    pcm = np.arange(20, dtype=np.int16).tobytes()  # 40 bytes
    chunks = [pcm[0:3], pcm[3:8], pcm[8:21], pcm[21:40]]
    assert b"".join(chunks) == pcm

    base = np.zeros(1000, dtype=np.int16)  # silent ambience, isolates the plumbing
    loop = _make_loop(base, volume=50, sample_rate=16000)

    out = b"".join([c async for c in amb.wrap_with_ambience(_agen(chunks), loop)])
    assert len(out) % 2 == 0
    # silent ambience + any leftover byte correctly carried forward means the
    # reassembled signal should round-trip back to the original voice samples
    assert np.frombuffer(out, dtype=np.int16).tolist() == np.frombuffer(pcm, dtype=np.int16).tolist()


def test_build_ambience_loop_disabled_agent_returns_none():
    agent = {"ambience_enabled": False, "ambience_preset": "office", "ambience_volume": 50}
    assert amb.build_ambience_loop(agent, sample_rate=16000) is None


def test_build_ambience_loop_unknown_preset_is_disabled():
    agent = {"ambience_enabled": True, "ambience_preset": "not-a-real-preset", "ambience_volume": 50}
    loop = amb.build_ambience_loop(agent, sample_rate=16000)
    assert loop is not None
    assert loop.enabled is False


def test_build_ambience_loop_zero_volume_is_disabled():
    agent = {"ambience_enabled": True, "ambience_preset": "office", "ambience_volume": 0}
    loop = amb.build_ambience_loop(agent, sample_rate=16000)
    assert loop is not None
    assert loop.enabled is False


def test_build_ambience_loop_enabled_agent_loads_real_asset():
    agent = {"ambience_enabled": True, "ambience_preset": "keyboard_typing", "ambience_volume": 30}
    loop = amb.build_ambience_loop(agent, sample_rate=8000)
    assert loop is not None
    assert loop.enabled is True
    assert loop.sample_rate == 8000


def _make_wav_bytes(samples: np.ndarray, sample_rate: int, n_channels: int = 1) -> bytes:
    import io, wave
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(n_channels)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(samples.tobytes())
    return buf.getvalue()


class TestDecodeUploadedAmbienceWav:
    def test_mono_16k_passes_through_unchanged_in_length(self):
        samples = np.full(16000 * 2, 1000, dtype=np.int16)  # 2 seconds
        wav = _make_wav_bytes(samples, 16000)
        out = amb.decode_uploaded_ambience_wav(wav)
        import io, wave
        with wave.open(io.BytesIO(out), "rb") as wf:
            assert wf.getframerate() == 16000
            assert wf.getnchannels() == 1
            assert wf.getnframes() == len(samples)

    def test_stereo_is_downmixed_to_mono(self):
        left = np.full(16000 * 2, 1000, dtype=np.int16)
        right = np.full(16000 * 2, 3000, dtype=np.int16)
        interleaved = np.empty(len(left) * 2, dtype=np.int16)
        interleaved[0::2] = left
        interleaved[1::2] = right
        wav = _make_wav_bytes(interleaved, 16000, n_channels=2)
        out = amb.decode_uploaded_ambience_wav(wav)
        import io, wave
        with wave.open(io.BytesIO(out), "rb") as wf:
            assert wf.getnchannels() == 1
            pcm = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16)
        assert pcm[0] == pytest.approx(2000, abs=1)

    def test_other_sample_rate_is_resampled_to_16k(self):
        samples = np.full(8000 * 2, 1000, dtype=np.int16)  # 2s @ 8kHz
        wav = _make_wav_bytes(samples, 8000)
        out = amb.decode_uploaded_ambience_wav(wav)
        import io, wave
        with wave.open(io.BytesIO(out), "rb") as wf:
            assert wf.getframerate() == 16000
            assert wf.getnframes() == pytest.approx(16000 * 2, rel=0.01)

    def test_too_short_clip_is_rejected(self):
        samples = np.zeros(int(16000 * 0.5), dtype=np.int16)  # 0.5s
        wav = _make_wav_bytes(samples, 16000)
        with pytest.raises(amb.UnsupportedAmbienceAudio):
            amb.decode_uploaded_ambience_wav(wav)

    def test_too_long_clip_is_rejected(self):
        samples = np.zeros(16000 * (amb.MAX_CUSTOM_AMBIENCE_SECONDS + 5), dtype=np.int16)
        wav = _make_wav_bytes(samples, 16000)
        with pytest.raises(amb.UnsupportedAmbienceAudio):
            amb.decode_uploaded_ambience_wav(wav)

    def test_non_wav_bytes_are_rejected(self):
        with pytest.raises(amb.UnsupportedAmbienceAudio):
            amb.decode_uploaded_ambience_wav(b"not a wav file at all")


class TestBuildAmbienceLoopCustom:
    def test_custom_preset_without_uploaded_path_is_disabled(self):
        agent = {"ambience_enabled": True, "ambience_preset": "custom", "ambience_volume": 50}
        assert amb.build_ambience_loop(agent, sample_rate=16000) is None

    def test_custom_preset_loads_via_get_custom_base_samples(self, mocker):
        mocker.patch.object(amb, "_get_custom_base_samples", return_value=np.full(100, 7, dtype=np.int16))
        agent = {
            "ambience_enabled": True, "ambience_preset": "custom",
            "ambience_volume": 50, "ambience_custom_path": "agent-1/abc.wav",
        }
        loop = amb.build_ambience_loop(agent, sample_rate=16000)
        assert loop is not None
        assert loop.enabled is True

    def test_custom_preset_download_failure_disables_loop(self, mocker):
        mocker.patch.object(amb, "_get_custom_base_samples", return_value=None)
        agent = {
            "ambience_enabled": True, "ambience_preset": "custom",
            "ambience_volume": 50, "ambience_custom_path": "agent-1/abc.wav",
        }
        loop = amb.build_ambience_loop(agent, sample_rate=16000)
        assert loop is not None
        assert loop.enabled is False
