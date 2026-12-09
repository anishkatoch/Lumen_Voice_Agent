"""Tests for sounds_unfinished (app/voice/turn_heuristics.py)."""
import pytest
from app.voice.turn_heuristics import sounds_unfinished, check_turn_unfinished


class TestExistingSignals:
    def test_empty_or_none_is_finished(self):
        assert sounds_unfinished(None) is False
        assert sounds_unfinished("") is False
        assert sounds_unfinished("   ") is False

    def test_trailing_filler_is_unfinished(self):
        assert sounds_unfinished("what time works for you um") is True
        assert sounds_unfinished("I was thinking uh") is True

    def test_trailing_connector_phrase_is_unfinished(self):
        assert sounds_unfinished("book it for tomorrow, you know") is True
        assert sounds_unfinished("let's see, i mean") is True

    def test_trailing_punctuation_is_unfinished(self):
        assert sounds_unfinished("book it for tomorrow,") is True
        assert sounds_unfinished("book it for tomorrow -") is True

    def test_complete_question_is_finished(self):
        assert sounds_unfinished("what is your leave policy?") is False
        assert sounds_unfinished("book me for tomorrow at noon") is False


class TestTrailingNumbers:
    """A caller's turn ending on a bare number (word or digit) is usually
    mid-number - a quarter-past time like "nine ... fifteen" being the
    motivating case."""

    def test_trailing_number_word_is_unfinished(self):
        assert sounds_unfinished("book it for nine") is True
        assert sounds_unfinished("my number is four two") is True

    def test_trailing_digit_is_unfinished(self):
        assert sounds_unfinished("book it for 9") is True
        assert sounds_unfinished("nine 15") is True

    def test_formatted_time_with_trailing_digit_is_unfinished(self):
        # Deliberately conservative: a smart-formatted "9:15" also ends in
        # a digit and gets the same small extension - costs only latency,
        # never correctness, on an utterance that really was complete.
        assert sounds_unfinished("book it for 9:15") is True

    def test_non_number_word_is_finished(self):
        assert sounds_unfinished("book it for noon") is False
        assert sounds_unfinished("that works for me") is False


class TestCheckTurnUnfinishedDispatch:
    """check_turn_unfinished() is the single switch point every call site
    (Twilio, Plivo, both websocket handlers) goes through instead of
    calling a specific method's sounds_unfinished() directly - these
    confirm each admin `turn_detection_method` value reaches its own
    implementation, and that an unrecognized value is treated the same
    as the default rather than erroring on a live call."""

    @pytest.mark.asyncio
    async def test_default_and_heuristic_use_the_keyword_heuristic(self):
        assert await check_turn_unfinished("book it for tomorrow,") is True
        assert await check_turn_unfinished("book it for tomorrow,", "heuristic") is True
        assert await check_turn_unfinished("what is your leave policy?") is False

    @pytest.mark.asyncio
    async def test_semantic_delegates_to_semantic_turn_detection(self, mocker):
        mocked = mocker.patch(
            "app.voice.semantic_turn_detection.sounds_unfinished",
            return_value=True,
        )
        assert await check_turn_unfinished("some partial transcript", "semantic") is True
        mocked.assert_called_once_with("some partial transcript")

    @pytest.mark.asyncio
    async def test_livekit_delegates_to_livekit_turn_detector_service(self, mocker):
        mocked = mocker.patch(
            "app.voice.livekit_turn_detector_service.sounds_unfinished",
            return_value=True,
        )
        assert await check_turn_unfinished("some partial transcript", "livekit") is True
        mocked.assert_called_once_with("some partial transcript")

    @pytest.mark.asyncio
    async def test_unknown_method_falls_back_to_the_keyword_heuristic(self):
        assert await check_turn_unfinished("book it for tomorrow,", "not-a-real-method") is True
