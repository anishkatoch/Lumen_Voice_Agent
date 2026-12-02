"""
Found live on a real phone call (2026-12-02): Breaking Silence's segment.text
came back as a placeholder/status string ("Content is not available.")
instead of an actual transcript, on audio where the caller said nothing
usable - and the LLM then treated that placeholder as real speech, replying
to it as if it were a genuine (confusing) utterance. This covers the guard
added to FrontierStreamingTranscriber.finish() that discards a known-bad
result instead of handing it to the LLM as if the caller had said it.
"""
import pytest

from app.voice.frontier_breaking_silence_service import FrontierStreamingTranscriber, _looks_like_junk

pytestmark = pytest.mark.asyncio


class TestLooksLikeJunk:
    def test_known_bad_placeholders_are_junk(self):
        assert _looks_like_junk("Content is not available.")
        assert _looks_like_junk("content is not available")
        assert _looks_like_junk("short")
        assert _looks_like_junk("Short.")

    def test_real_speech_is_never_junk(self):
        assert not _looks_like_junk("What company does Anish currently work at?")
        assert not _looks_like_junk("book a meeting for Saturday at 3:30")
        assert not _looks_like_junk("short on time today, can we reschedule")


class TestFinishDiscardsJunk:
    """finish() with no live websocket (self._ws is None, as if start()
    never connected) falls straight to the transcript/last_partial check -
    this isolates the guard without needing a real connection."""

    async def test_finish_returns_none_for_a_known_junk_transcript(self):
        t = FrontierStreamingTranscriber()
        t._transcript = "Content is not available."
        result = await t.finish()
        assert result is None

    async def test_finish_returns_none_for_junk_in_last_partial_fallback(self):
        t = FrontierStreamingTranscriber()
        t._last_partial = "short"
        result = await t.finish()
        assert result is None

    async def test_finish_still_returns_real_transcripts(self):
        t = FrontierStreamingTranscriber()
        t._transcript = "What time works for you tomorrow?"
        result = await t.finish()
        assert result == "What time works for you tomorrow?"
