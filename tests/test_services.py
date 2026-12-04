"""
Unit tests for LLM, RAG, STT, TTS, VAD, and doc processor services.
All external API calls are mocked.
"""
import pytest
from unittest.mock import AsyncMock, MagicMock

pytestmark = pytest.mark.asyncio

from tests.conftest import TEST_USER_ID, TEST_CONV_ID


# ── llm_service ───────────────────────────────────────────────────────

async def test_generate_response(mocker):
    mock_response = MagicMock()
    mock_response.choices[0].message.content = "  Hello back.  "
    mock_client = AsyncMock()
    mock_client.chat.completions.create = AsyncMock(return_value=mock_response)
    mocker.patch("app.voice.llm_service._get_openai", return_value=mock_client)

    from app.voice.llm_service import generate_response
    reply = await generate_response("Hi", [], "Some context.", "User prefers short answers.")
    assert reply == "Hello back."


async def test_generate_response_timeout(mocker):
    import asyncio
    mock_client = AsyncMock()
    mock_client.chat.completions.create = AsyncMock(side_effect=asyncio.TimeoutError)
    mocker.patch("app.voice.llm_service._get_openai", return_value=mock_client)

    from app.voice.llm_service import generate_response
    reply = await generate_response("Hi", [], "", None)
    assert "too long" in reply.lower()


async def test_generate_response_no_rag_injects_fallback(mocker):
    mock_response = MagicMock()
    mock_response.choices[0].message.content = "No docs reply."
    mock_client = AsyncMock()
    mock_client.chat.completions.create = AsyncMock(return_value=mock_response)
    mocker.patch("app.voice.llm_service._get_openai", return_value=mock_client)

    from app.voice.llm_service import generate_response
    await generate_response("What is X?", [], "", None)

    system_msg = mock_client.chat.completions.create.call_args.kwargs["messages"][0]["content"]
    assert "No relevant documents" in system_msg


async def test_generate_response_with_memory(mocker):
    mock_response = MagicMock()
    mock_response.choices[0].message.content = "Reply."
    mock_client = AsyncMock()
    mock_client.chat.completions.create = AsyncMock(return_value=mock_response)
    mocker.patch("app.voice.llm_service._get_openai", return_value=mock_client)

    from app.voice.llm_service import generate_response
    await generate_response("Hi", [], "", "User is called Alice.")

    system_msg = mock_client.chat.completions.create.call_args.kwargs["messages"][0]["content"]
    assert "Alice" in system_msg


async def test_generate_memory_summary(mocker):
    mock_response = MagicMock()
    mock_response.choices[0].message.content = "Summary of user."
    mock_client = AsyncMock()
    mock_client.chat.completions.create = AsyncMock(return_value=mock_response)
    mocker.patch("app.voice.llm_service._get_llm_client", return_value=(mock_client, "openai", "gpt-4o-mini"))
    mocker.patch("app.voice.llm_service._get_azure_openai", return_value=None)

    from app.voice.llm_service import generate_memory_summary
    result = await generate_memory_summary("Old summary.", [{"role": "user", "content": "I like Python."}])
    assert result == "Summary of user."


async def test_generate_memory_summary_error_returns_old(mocker):
    mock_client = AsyncMock()
    mock_client.chat.completions.create = AsyncMock(side_effect=Exception("API down"))
    mocker.patch("app.voice.llm_service._get_llm_client", return_value=(mock_client, "openai", "gpt-4o-mini"))
    mocker.patch("app.voice.llm_service._get_azure_openai", return_value=None)

    from app.voice.llm_service import generate_memory_summary
    result = await generate_memory_summary("Previous summary.", [])
    assert result == "Previous summary."


async def test_generate_memory_summary_no_old_summary_returns_empty(mocker):
    mock_client = AsyncMock()
    mock_client.chat.completions.create = AsyncMock(side_effect=Exception("API down"))
    mocker.patch("app.voice.llm_service._get_llm_client", return_value=(mock_client, "openai", "gpt-4o-mini"))
    mocker.patch("app.voice.llm_service._get_azure_openai", return_value=None)

    from app.voice.llm_service import generate_memory_summary
    result = await generate_memory_summary(None, [])
    assert result == ""


# ── generate_response_stream ──────────────────────────────────────────

async def test_generate_response_stream_yields_sentences(mocker):
    """Streaming splits full response into sentences and yields each."""
    async def fake_stream(*args, **kwargs):
        class FakeChunk:
            def __init__(self, text):
                self.choices = [MagicMock(delta=MagicMock(content=text))]
        # Simulate OpenAI streaming token by token
        for token in ["Hello world. ", "How are ", "you? ", "I am fine."]:
            yield FakeChunk(token)

    mock_client = AsyncMock()
    mock_client.chat.completions.create = AsyncMock(return_value=fake_stream())
    mocker.patch("app.voice.llm_service._get_llm_client", return_value=(mock_client, "openai", "gpt-4o-mini"))
    mocker.patch("app.voice.llm_service._get_azure_openai", return_value=None)

    from app.voice.llm_service import generate_response_stream
    sentences = []
    async for sentence in generate_response_stream("Hi", [], "", None):
        sentences.append(sentence)

    assert len(sentences) >= 2
    full = " ".join(sentences)
    assert "Hello world" in full
    assert "fine" in full


async def test_generate_response_stream_timeout(mocker):
    """Stream yields timeout message on TimeoutError."""
    import asyncio
    mock_client = AsyncMock()
    mock_client.chat.completions.create = AsyncMock(side_effect=asyncio.TimeoutError)
    mocker.patch("app.voice.llm_service._get_llm_client", return_value=(mock_client, "openai", "gpt-4o-mini"))
    mocker.patch("app.voice.llm_service._get_azure_openai", return_value=None)

    from app.voice.llm_service import generate_response_stream
    sentences = []
    async for sentence in generate_response_stream("Hi", [], "", None):
        sentences.append(sentence)

    assert len(sentences) == 1
    assert "too long" in sentences[0].lower()


async def test_generate_response_stream_with_memory(mocker):
    """Memory context is included in system message."""
    async def fake_stream(*args, **kwargs):
        class FakeChunk:
            def __init__(self):
                self.choices = [MagicMock(delta=MagicMock(content="Reply."))]
        yield FakeChunk()

    mock_client = AsyncMock()
    mock_client.chat.completions.create = AsyncMock(return_value=fake_stream())
    mocker.patch("app.voice.llm_service._get_llm_client", return_value=(mock_client, "openai", "gpt-4o-mini"))
    mocker.patch("app.voice.llm_service._get_azure_openai", return_value=None)

    from app.voice.llm_service import generate_response_stream
    async for _ in generate_response_stream("Hi", [], "", "User likes Python."):
        pass

    system_msg = mock_client.chat.completions.create.call_args.kwargs["messages"][0]["content"]
    assert "Python" in system_msg


async def test_generate_response_stream_no_rag(mocker):
    """No RAG context injects fallback message."""
    async def fake_stream(*args, **kwargs):
        class FakeChunk:
            def __init__(self):
                self.choices = [MagicMock(delta=MagicMock(content="Answer."))]
        yield FakeChunk()

    mock_client = AsyncMock()
    mock_client.chat.completions.create = AsyncMock(return_value=fake_stream())
    mocker.patch("app.voice.llm_service._get_llm_client", return_value=(mock_client, "openai", "gpt-4o-mini"))
    mocker.patch("app.voice.llm_service._get_azure_openai", return_value=None)

    from app.voice.llm_service import generate_response_stream
    async for _ in generate_response_stream("What is X?", [], "", None):
        pass

    system_msg = mock_client.chat.completions.create.call_args.kwargs["messages"][0]["content"]
    assert "No relevant documents" in system_msg


# ── rag_service ───────────────────────────────────────────────────────

async def test_embed_text(mocker):
    mock_response = MagicMock()
    mock_response.data = [MagicMock(embedding=[0.1] * 1536)]
    mock_client = MagicMock()
    mock_client.embeddings.create.return_value = mock_response
    mocker.patch("app.core.embeddings._openai", mock_client)
    mocker.patch("app.core.embeddings._azure_openai", None)

    from app.agents.rag_service import embed_text
    result = await embed_text("test query")
    assert len(result) == 1536


async def test_retrieve_context(mocker):
    mocker.patch("app.agents.rag_service.embed_text", return_value=[0.1] * 1536)
    mocker.patch("app.agents.rag_service.vector_search", return_value=[
        {"section_title": "FAQ", "chunk_text": "Answer here.", "similarity": 0.9}
    ])

    from app.agents.rag_service import retrieve_context
    results = await retrieve_context("What is X?")
    assert len(results) == 1
    assert results[0]["section_title"] == "FAQ"


async def test_retrieve_context_returns_empty_on_error(mocker):
    mocker.patch("app.agents.rag_service.embed_text", side_effect=Exception("OpenAI down"))

    from app.agents.rag_service import retrieve_context
    results = await retrieve_context("What is X?")
    assert results == []


def test_format_rag_context_empty():
    from app.agents.rag_service import format_rag_context
    assert format_rag_context([]) == ""


def test_format_rag_context_with_chunks():
    from app.agents.rag_service import format_rag_context
    chunks = [
        {"section_title": "Intro", "chunk_text": "Welcome."},
        {"section_title": "FAQ", "chunk_text": "Answers here."},
    ]
    result = format_rag_context(chunks)
    assert "Relevant knowledge base context:" in result
    assert "[1] Intro" in result
    assert "[2] FAQ" in result


# ── deepgram_service ──────────────────────────────────────────────────

async def test_transcribe_audio_success(mocker):
    mock_alt = MagicMock()
    mock_alt.transcript = "  hello world  "
    mock_response = MagicMock()
    mock_response.results.channels[0].alternatives = [mock_alt]
    mocker.patch("asyncio.wait_for", return_value=mock_response)

    from app.voice.deepgram_service import transcribe_audio
    result = await transcribe_audio(b"fake-wav-data")
    assert result == "hello world"


async def test_transcribe_audio_empty_transcript(mocker):
    mock_alt = MagicMock()
    mock_alt.transcript = "   "
    mock_response = MagicMock()
    mock_response.results.channels[0].alternatives = [mock_alt]
    mocker.patch("asyncio.wait_for", return_value=mock_response)

    from app.voice.deepgram_service import transcribe_audio
    result = await transcribe_audio(b"silence")
    assert result is None


async def test_transcribe_audio_timeout(mocker):
    import asyncio
    mocker.patch("asyncio.wait_for", side_effect=asyncio.TimeoutError)

    from app.voice.deepgram_service import transcribe_audio
    result = await transcribe_audio(b"slow-audio")
    assert result is None


# ── vad_service ───────────────────────────────────────────────────────

def test_build_wav_bytes_valid():
    from app.voice.vad_service import build_wav_bytes
    pcm = b"\x00\x00" * 16000   # 1 second silence at 16kHz mono int16
    wav = build_wav_bytes(pcm, sample_rate=16000)
    assert wav[:4] == b"RIFF"
    assert wav[8:12] == b"WAVE"


def test_build_wav_bytes_odd_length():
    from app.voice.vad_service import build_wav_bytes
    pcm = b"\x00" * 101   # odd → trimmed to 100 bytes
    wav = build_wav_bytes(pcm)
    assert wav[:4] == b"RIFF"


async def test_detect_speech_dispatches_to_silero_by_default(mocker):
    mocker.patch("app.admin.admin_config_service.get", return_value="silero")
    mock_silero = mocker.patch("app.voice.vad_service._detect_speech_sync", return_value=True)

    from app.voice.vad_service import detect_speech
    result = await detect_speech(b"\x00\x00" * 512, 0.5)

    assert result is True
    mock_silero.assert_called_once()


async def test_detect_speech_dispatches_to_ten_when_configured(mocker):
    mocker.patch("app.admin.admin_config_service.get", return_value="ten")
    mock_ten_detect = mocker.patch(
        "app.voice.ten_vad_service.detect_speech", new=AsyncMock(return_value=True)
    )
    mock_silero = mocker.patch("app.voice.vad_service._detect_speech_sync")

    from app.voice.vad_service import detect_speech
    result = await detect_speech(b"\x00\x00" * 512, 0.7)

    assert result is True
    mock_ten_detect.assert_awaited_once_with(b"\x00\x00" * 512, 0.7)
    mock_silero.assert_not_called()


# ── ten_vad_service ──────────────────────────────────────────────────────
#
# _detect_speech_sync takes an already-resolved `handler` (or None) rather
# than constructing a TenVad itself - see _get_or_create_handler below for
# why: a fresh handler every call never let TEN VAD's internal noise-floor
# tracking settle, so every window looked like speech (an actual bug caught
# live - continuous speech=True even on silence).

def test_ten_vad_detects_speech_above_threshold():
    mock_handler = MagicMock()
    mock_handler.process.return_value = (0.9, 1)

    from app.voice.ten_vad_service import _detect_speech_sync
    result = _detect_speech_sync(b"\x00\x01" * 512, sensitivity=0.5, handler=mock_handler)

    assert result is True


def test_ten_vad_no_speech_below_threshold():
    mock_handler = MagicMock()
    mock_handler.process.return_value = (0.1, 0)

    from app.voice.ten_vad_service import _detect_speech_sync
    result = _detect_speech_sync(b"\x00\x00" * 512, sensitivity=0.5, handler=mock_handler)

    assert result is False


def test_ten_vad_higher_sensitivity_lowers_threshold():
    """Same inverse mapping as Silero's in vad_service.py: sensitivity=1.0
    must use a lower threshold than sensitivity=0.0 for the same probability.
    0.75 is a realistic mid-range probability - measured live on real call
    audio with the persistent per-call handler, settled silence sat at
    ~0.47-0.63 and real speech at ~0.57-0.94 (see config.yaml's
    ten_threshold_min/max comment), so this falls on the speech side of a
    high-sensitivity threshold and the silence side of a low-sensitivity
    one."""
    mock_handler = MagicMock()
    mock_handler.process.return_value = (0.75, 1)

    from app.voice.ten_vad_service import _detect_speech_sync
    easiest = _detect_speech_sync(b"\x00\x01" * 512, sensitivity=1.0, handler=mock_handler)
    hardest = _detect_speech_sync(b"\x00\x01" * 512, sensitivity=0.0, handler=mock_handler)

    assert easiest is True
    assert hardest is False


def test_ten_vad_falls_back_to_rms_when_handler_unavailable():
    """handler=None (set when _get_or_create_handler could not construct one,
    e.g. libc++1 missing) must degrade to RMS energy detection instead of
    raising - same resilience contract as Silero's fallback in vad_service.py,
    so a broken host never breaks calls."""
    from app.voice.ten_vad_service import _detect_speech_sync
    loud = b"\x00\x7f" * 512   # large amplitude samples
    quiet = b"\x00\x00" * 512

    assert _detect_speech_sync(loud, sensitivity=0.5, handler=None) is True
    assert _detect_speech_sync(quiet, sensitivity=0.5, handler=None) is False


def test_ten_vad_falls_back_to_rms_on_handler_process_error():
    mock_handler = MagicMock()
    mock_handler.process.side_effect = OSError("native call failed")

    from app.voice.ten_vad_service import _detect_speech_sync
    loud = b"\x00\x7f" * 512

    assert _detect_speech_sync(loud, sensitivity=0.5, handler=mock_handler) is True


def test_ten_vad_pads_short_audio_instead_of_skipping():
    """Mirrors Silero's handling of a buffer shorter than one model window -
    pad up to HOP_SIZE rather than silently skipping the model call (which
    would always yield prob=0.0)."""
    mock_handler = MagicMock()
    mock_handler.process.return_value = (0.9, 1)

    from app.voice.ten_vad_service import _detect_speech_sync, HOP_SIZE
    short_audio = b"\x00\x01" * 10   # far fewer than HOP_SIZE samples

    result = _detect_speech_sync(short_audio, sensitivity=0.5, handler=mock_handler)

    assert result is True
    call_arg = mock_handler.process.call_args.args[0]
    assert len(call_arg) == HOP_SIZE


# ── ten_vad_service: one persistent handler per call ────────────────────

def test_get_or_create_handler_reuses_same_task(mocker):
    mocker.patch("ten_vad.TenVad", return_value=MagicMock())
    from app.voice.ten_vad_service import _get_or_create_handler, _session_handlers
    _session_handlers.clear()

    class FakeTask:
        def add_done_callback(self, cb):
            pass

    task = FakeTask()
    h1 = _get_or_create_handler(task)
    h2 = _get_or_create_handler(task)

    assert h1 is h2


def test_get_or_create_handler_isolates_different_tasks(mocker):
    """Two concurrent calls (different asyncio Tasks) must never share a
    handler - TEN VAD's internal state is per-stream, so sharing it between
    two different phone calls would mix their audio together."""
    mocker.patch("ten_vad.TenVad", side_effect=lambda **kw: MagicMock())
    from app.voice.ten_vad_service import _get_or_create_handler, _session_handlers
    _session_handlers.clear()

    class FakeTask:
        def add_done_callback(self, cb):
            pass

    h1 = _get_or_create_handler(FakeTask())
    h2 = _get_or_create_handler(FakeTask())

    assert h1 is not h2


def test_get_or_create_handler_cleans_up_when_task_done(mocker):
    mocker.patch("ten_vad.TenVad", return_value=MagicMock())
    from app.voice.ten_vad_service import _get_or_create_handler, _session_handlers
    _session_handlers.clear()

    callbacks = {}

    class FakeTask:
        def add_done_callback(self, cb):
            callbacks["cb"] = cb

    task = FakeTask()
    _get_or_create_handler(task)
    assert task in _session_handlers

    callbacks["cb"](task)   # simulate the call's task finishing

    assert task not in _session_handlers


async def test_detect_speech_reuses_handler_across_calls_in_same_task(mocker):
    """The actual bug: a fresh handler every call never let TEN VAD's
    noise-floor tracking settle, so it always reported speech=True. Two
    detect_speech() calls made sequentially from the same test coroutine (one
    asyncio Task, like one phone call's media loop) must construct TenVad
    only once and reuse it."""
    mock_instance = MagicMock()
    mock_instance.process.return_value = (0.1, 0)
    mock_ten_vad_cls = mocker.patch("ten_vad.TenVad", return_value=mock_instance)
    from app.voice.ten_vad_service import detect_speech, _session_handlers
    _session_handlers.clear()

    await detect_speech(b"\x00\x00" * 512, 0.5)
    await detect_speech(b"\x00\x00" * 512, 0.5)

    mock_ten_vad_cls.assert_called_once()


async def test_ten_vad_async_wrapper_runs_without_blocking(mocker):
    mocker.patch("app.voice.ten_vad_service._get_or_create_handler", return_value=None)
    mocker.patch("app.voice.ten_vad_service._detect_speech_sync", return_value=True)

    from app.voice.ten_vad_service import detect_speech
    result = await detect_speech(b"\x00\x00" * 512, 0.5)

    assert result is True


# ── md_extractor ──────────────────────────────────────────────────────

def test_extract_chunks_with_headings():
    from app.agents.md_extractor import extract_chunks
    md = "# Section One\nSome text here.\n## Section Two\nMore text."
    chunks = extract_chunks(md)
    assert len(chunks) >= 1
    assert any("Section" in c["section_title"] for c in chunks)


def test_extract_chunks_empty_doc():
    from app.agents.md_extractor import extract_chunks
    assert extract_chunks("") == []


def test_extract_chunks_no_headings():
    from app.agents.md_extractor import extract_chunks
    chunks = extract_chunks("Just a paragraph with no headings at all.")
    assert len(chunks) == 1
    assert chunks[0]["section_title"] == "Introduction"


# ── doc_processor ─────────────────────────────────────────────────────

async def test_ingest_document(mock_supabase, mocker):
    mock_supabase.storage.from_.return_value.download.return_value = b"# Guide\nHelpful content."
    mocker.patch("app.agents.doc_processor.embed_text", return_value=[0.1] * 1536)

    from app.agents.doc_processor import ingest_document
    count = await ingest_document("guide.md")
    assert count >= 1


async def test_ingest_document_file_not_found(mock_supabase):
    mock_supabase.storage.from_.return_value.download.return_value = None

    from app.agents.doc_processor import ingest_document
    with pytest.raises(ValueError, match="File not found"):
        await ingest_document("missing.md")


async def test_ingest_document_empty_file(mock_supabase, mocker):
    # Non-empty bytes (truthy) but markdown with no extractable text
    mock_supabase.storage.from_.return_value.download.return_value = b"   \n   "
    mocker.patch("app.agents.doc_processor.embed_text", return_value=[0.1] * 1536)

    from app.agents.doc_processor import ingest_document
    with pytest.raises(ValueError, match="No content extracted"):
        await ingest_document("empty.md")
