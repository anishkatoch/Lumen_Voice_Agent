"""
Tests for app/voice/livekit_turn_detector_service.py.

Mocks the model/runner boundary rather than downloading the real ~400MB
LiveKit model or hitting the network - CI has no cached copy of it. The
real end-to-end path (actual ONNX inference against the downloaded
model) was verified manually; these tests cover the wiring this module
owns: the empty-input guard, threshold comparison, conservative fallback
on any error, and the cold-start timeout/reuse behavior around
_get_model_within_budget.
"""
import asyncio
import pytest

import app.voice.livekit_turn_detector_service as svc

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _reset_module_state():
    """Each test gets a clean lazy-singleton, since the real module keeps
    the loaded model/task across calls on purpose (see the module
    docstring) - that's exactly the state these tests need to control."""
    svc._model = None
    svc._load_task = None
    svc._warned_load_failure = False
    yield
    svc._model = None
    svc._load_task = None
    svc._warned_load_failure = False


class _FakeModel:
    def __init__(self, probability: float, threshold: float = 0.5):
        self._probability = probability
        self._threshold = threshold

    async def unlikely_threshold(self, language):
        return self._threshold

    async def predict_end_of_turn(self, chat_ctx, *, timeout=None):
        return self._probability


class TestEmptyInput:
    async def test_none_and_empty_text_skip_the_model_entirely(self, mocker):
        get_model = mocker.patch.object(svc, "_get_model_within_budget")
        assert await svc.sounds_unfinished(None) is False
        assert await svc.sounds_unfinished("") is False
        assert await svc.sounds_unfinished("   ") is False
        get_model.assert_not_called()


class TestThresholdComparison:
    async def test_probability_below_threshold_is_unfinished(self, mocker):
        mocker.patch.object(svc, "_get_model_within_budget", return_value=_FakeModel(probability=0.1, threshold=0.5))
        assert await svc.sounds_unfinished("I was wondering if we could") is True

    async def test_probability_at_or_above_threshold_is_finished(self, mocker):
        mocker.patch.object(svc, "_get_model_within_budget", return_value=_FakeModel(probability=0.9, threshold=0.5))
        assert await svc.sounds_unfinished("what time does the store close") is False


class TestConservativeFallback:
    """Same contract as sounds_unfinished() in turn_heuristics.py and
    semantic_turn_detection.py - any failure can only extend the wait,
    never shorten it, so it must resolve to False, not raise."""

    async def test_model_load_failure_returns_false(self, mocker):
        async def _raise(timeout):
            raise RuntimeError("model files not cached and no network")
        mocker.patch.object(svc, "_get_model_within_budget", side_effect=_raise)
        assert await svc.sounds_unfinished("some partial transcript") is False

    async def test_prediction_timeout_returns_false(self, mocker):
        class _SlowModel:
            async def unlikely_threshold(self, language):
                return 0.5
            async def predict_end_of_turn(self, chat_ctx, *, timeout=None):
                raise asyncio.TimeoutError()
        mocker.patch.object(svc, "_get_model_within_budget", return_value=_SlowModel())
        assert await svc.sounds_unfinished("some partial transcript") is False


class TestColdStartSafety:
    """_get_model_within_budget must give up within `timeout` even if the
    background load takes far longer - this is the behavior that keeps a
    cold first call from stalling a live call's silence timer."""

    async def test_slow_load_times_out_without_waiting_for_the_full_load(self, mocker):
        async def _slow_load():
            await asyncio.sleep(5)
            return _FakeModel(probability=0.1)
        mocker.patch.object(svc, "_load_model", side_effect=_slow_load)

        with pytest.raises(asyncio.TimeoutError):
            await svc._get_model_within_budget(timeout=0.05)
        assert svc._model is None
        assert svc._load_task is not None  # still running in the background

    async def test_a_later_call_reuses_the_same_background_load_once_finished(self, mocker):
        async def _fast_load():
            await asyncio.sleep(0.01)
            return _FakeModel(probability=0.1)
        mocker.patch.object(svc, "_load_model", side_effect=_fast_load)

        with pytest.raises(asyncio.TimeoutError):
            await svc._get_model_within_budget(timeout=0.001)

        model = await svc._get_model_within_budget(timeout=1.0)
        assert isinstance(model, _FakeModel)
        assert svc._model is model

        # A third call must not trigger another load - same singleton.
        again = await svc._get_model_within_budget(timeout=1.0)
        assert again is model


class TestStuckLoadFailureWarning:
    """A persistent load failure (model never downloaded, no network)
    caches the failed task - see _get_model_within_budget - so every
    call keeps hitting the same exception. That must surface as one real
    warning, not stay silent at debug level forever."""

    async def test_warns_once_not_on_every_call(self, mocker, caplog):
        async def _fail():
            raise RuntimeError("model files not cached and no network")
        mocker.patch.object(svc, "_load_model", side_effect=_fail)

        with caplog.at_level("WARNING", logger="app.voice.livekit_turn_detector_service"):
            assert await svc.sounds_unfinished("first call") is False
            assert await svc.sounds_unfinished("second call") is False
            assert await svc.sounds_unfinished("third call") is False

        warnings = [r for r in caplog.records if r.levelname == "WARNING"]
        assert len(warnings) == 1
        assert "download_livekit_turn_detector_model.py" in warnings[0].message
