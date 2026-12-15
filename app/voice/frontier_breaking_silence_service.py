"""
Inventiv Frontier "Breaking Silence" STT - drop-in for deepgram_service when
stt_provider = "frontier_breaking_silence".

Same public interface as deepgram_service.StreamingTranscriber (start/send/
finish/abort/get_last_partial), so get_streaming_transcriber() can hand this
out interchangeably. Protocol (empirically verified, see handoff notes):

- wss://frontier-api.rhombee.com/ext/api/a/breaking-silence/stream?language=en
  with header X-API-Key: <key> and Origin equal to that host.
- Audio sent is raw PCM16LE mono 16kHz binary frames - identical to what this
  codebase already sends to Deepgram, no conversion needed.
- JSON text frames come back with a "type" field. The ones that matter here:
    session.started       - session opened, nothing to do
    transcript.partial     - data.segment.text / segment.text is the running
                              partial transcript for the in-progress utterance
    transcript.final        - segment.text is the resolved final transcript
    queued / ready          - server is at capacity; wait for "ready" before
                              treating the connection as usable
    error (idle_timeout)    - server closes with code 4408 if no audio arrives
                              for a while; we must close the socket ourselves
                              on finish()/abort() rather than ever idling.
"""
import asyncio
import json
import re
from app.core.config import FRONTIER_API_KEY
from app.telephony.shared import log_task_exception

_STREAM_URL = "wss://frontier-api.rhombee.com/ext/api/a/breaking-silence/stream"
_ORIGIN = "https://frontier-api.rhombee.com"
_READY_TIMEOUT = 10.0   # bounded wait for a free slot if the server is busy
_FINAL_TIMEOUT = 2.0    # mirrors Deepgram's finalize-flush cap

# Found live on real phone calls (2026-12-02): on some turns the server's
# segment.text comes back as a placeholder/status string instead of an
# actual transcript - e.g. "Content is not available." where no real speech
# was ever said. Mirrors the openai_whisper_service.py prompt-echo guard -
# treat a known-bad result as no-speech rather than handing it to the LLM
# as if the caller had actually said it.
_JUNK_TRANSCRIPTS = {
    "content is not available",
    "content not available",
    "no content available",
    "short",
    "audio too short",
    "no speech detected",
    "no audio detected",
}
_PUNCT_RE = re.compile(r"[^\w\s]")


def _looks_like_junk(text: str) -> bool:
    normalized = _PUNCT_RE.sub("", text.strip().lower())
    return normalized in _JUNK_TRANSCRIPTS


class FrontierStreamingTranscriber:
    """
    Opens a Breaking Silence live connection when speech starts, streams
    chunks as they arrive, and returns the final transcript when speech ends.
    """

    def __init__(self):
        self._ws = None
        self._connected = False
        self._transcript = ""
        self._last_partial = ""
        self._final_event = asyncio.Event()
        self._reader_task = None

    async def start(self):
        try:
            from websockets.asyncio.client import connect
            url = f"{_STREAM_URL}?language=en"
            self._ws = await connect(
                url,
                additional_headers={"X-API-Key": FRONTIER_API_KEY},
                origin=_ORIGIN,
                open_timeout=10,
            )
            # The server may queue us behind other live sessions before any
            # session.started/engine event - wait (bounded) for a free slot.
            ready = await self._wait_for_ready()
            if not ready:
                print("[Frontier STT] Did not reach a ready state in time - closing")
                await self._ws.close()
                self._ws = None
                return
            self._connected = True
            self._reader_task = asyncio.get_running_loop().create_task(self._read_loop())
            print("[Frontier STT] Live stream connected - using Breaking Silence for this utterance")
        except Exception as e:
            print(f"[Frontier STT] Connection failed to open: {type(e).__name__}: {e} - check FRONTIER_API_KEY and network to frontier-api.rhombee.com")
            self._ws = None

    async def _wait_for_ready(self) -> bool:
        """Consume frames until we see session.started (immediately usable)
        or ready (a queued slot just opened up). Returns False on error/close
        or if nothing resolves within _READY_TIMEOUT."""
        try:
            async def _wait():
                async for raw in self._ws:
                    try:
                        msg = json.loads(raw)
                    except (TypeError, ValueError):
                        continue
                    t = msg.get("type")
                    if t in ("session.started", "ready"):
                        return True
                    if t == "queued":
                        data = msg.get("data", {})
                        print(f"[Frontier STT] Queued - position={data.get('position')} eta_s={data.get('eta_s')}")
                        continue
                    if t == "error":
                        print(f"[Frontier STT] Error while waiting for ready: {msg.get('data')}")
                        return False
                return False
            return await asyncio.wait_for(_wait(), timeout=_READY_TIMEOUT)
        except asyncio.TimeoutError:
            return False
        except Exception as e:
            print(f"[Frontier STT] Error waiting for ready: {e}")
            return False

    async def _read_loop(self):
        try:
            async for raw in self._ws:
                try:
                    msg = json.loads(raw)
                except (TypeError, ValueError):
                    continue
                t = msg.get("type")
                segment = msg.get("segment") or {}
                text = segment.get("text")
                if t == "transcript.partial" and text:
                    self._last_partial = text
                elif t == "transcript.final":
                    if text:
                        self._last_partial = text
                        self._transcript = text
                    self._final_event.set()
                elif t == "error":
                    print(f"[Frontier STT] Server error: {msg.get('data')}")
        except Exception as e:
            print(f"[Frontier STT] Read loop ended: {type(e).__name__}: {e}")

    async def send(self, pcm_bytes: bytes):
        if self._ws and self._connected:
            try:
                await self._ws.send(pcm_bytes)
            except Exception as e:
                print(f"[Frontier STT] Send error (non-fatal): {e}")

    async def _close_connection(self, ws) -> None:
        """Tear the websocket down off the critical path - mirrors
        deepgram_service._close_connection. The server has no documented
        'flush now' message, so finish() already waited for transcript.final
        above; nothing after that needs the connection open, and leaving it
        idle risks the server's own idle_timeout close (code 4408)."""
        try:
            await ws.close()
        except Exception as e:
            print(f"[Frontier STT] Background close error (non-fatal): {e}")

    def abort(self) -> None:
        """Discard this utterance: close the connection in the background
        without waiting for any transcript."""
        ws = self._ws
        self._ws = None
        self._connected = False
        if self._reader_task:
            self._reader_task.cancel()
            self._reader_task = None
        if ws:
            try:
                asyncio.get_running_loop().create_task(self._close_connection(ws))
            except RuntimeError:
                pass

    async def finish(self) -> str | None:
        ws = self._ws
        self._ws = None
        if ws:
            if self._connected:
                try:
                    # The server runs its own VAD/turn-detection and emits
                    # transcript.final on its own once trailing silence is
                    # seen (empirically ~500ms) - there is no client-side
                    # flush message to send, so we just wait for it, bounded.
                    await asyncio.wait_for(self._final_event.wait(), timeout=_FINAL_TIMEOUT)
                except asyncio.TimeoutError:
                    print("[Frontier STT] Final transcript timed out - using partial so far")
                except Exception as e:
                    print(f"[Frontier STT] Wait for final failed (non-fatal): {e}")
            if self._reader_task:
                self._reader_task.cancel()
                self._reader_task = None
            _close_task = asyncio.create_task(self._close_connection(ws))
            _close_task.add_done_callback(lambda t: log_task_exception(t, "Frontier STT"))
        result = (self._transcript or self._last_partial or "").strip()
        if result and not _looks_like_junk(result):
            print(f"[Frontier STT] Live transcript: {result}")
            return result
        if result:
            print(f"[Frontier STT] Discarded junk-looking transcript: {result!r}")
        return None

    def get_last_partial(self) -> str | None:
        """Most recent transcript text seen for the in-progress utterance
        (interim or final), without waiting for finish()."""
        return self._last_partial or None

    def has_speech_final(self) -> bool:
        """No native end-of-turn signal from this provider - always False."""
        return False


async def transcribe_wav_frontier(wav_bytes: bytes) -> str | None:
    """Batch-transcribe a full WAV buffer - used by transcribe_audio_smart()
    for the non-streaming fallback path (there is no separate prerecorded
    REST endpoint for Breaking Silence, it's websocket-stream only, so this
    opens a connection, streams the whole buffer at once plus a little
    trailing silence to let the server's own VAD close the utterance, and
    waits for transcript.final via the same class used for live calls)."""
    import wave
    import io
    try:
        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            pcm = wf.readframes(wf.getnframes())
    except Exception as e:
        print(f"[Frontier STT] Could not read WAV buffer: {e}")
        return None

    transcriber = FrontierStreamingTranscriber()
    await transcriber.start()
    chunk_size = 3200  # 100ms at 16kHz/16-bit mono
    for i in range(0, len(pcm), chunk_size):
        await transcriber.send(pcm[i:i + chunk_size])
    await transcriber.send(b"\x00" * chunk_size * 10)  # ~1s trailing silence
    return await transcriber.finish()
