"""
LiveKit's open-source multilingual turn-detector model as a third
alternative to the keyword heuristic (turn_heuristics.py) and the
OpenAI-based "semantic" method (semantic_turn_detection.py). Opt-in via
admin `turn_detection_method = "livekit"`.

LiveKit's model license only permits using these models "together with
the LiveKit Agents framework", not standalone with raw onnxruntime - see
https://huggingface.co/livekit/turn-detector/blob/main/LICENSE. This
backend has no LiveKit server, room, or job anywhere, so there's no
LiveKit "job context" to hand the model its inference_executor the way
their own AgentSession would. To stay inside that license while still
running in-process, this module:
  - uses livekit-plugins-turn-detector's own runner class
    (_EUORunnerMultilingual) to do the actual tokenization + ONNX
    inference - the same code LiveKit's AgentSession calls, not a
    reimplementation of it;
  - subclasses EOUModelBase (also theirs) only because MultilingualModel
    itself hardcodes no inference_executor param and always reaches for
    get_job_context(), which would raise outside a real LiveKit job. The
    subclass below is the officially-supported extension point - it just
    supplies the executor MultilingualModel doesn't let a caller pass.

First use downloads the ~400MB multilingual model from Hugging Face Hub
(https://huggingface.co/livekit/turn-detector) - a plain public-repo file
download via huggingface_hub, no Hugging Face subscription needed. It's
cached under HF_HOME (~/.cache/huggingface by default) after that.
"""

import asyncio
import logging

logger = logging.getLogger(__name__)

# Same hot-path constraint as semantic_turn_detection.py - this must come
# back well inside the silence-timer window, not just "eventually". Loading
# the ONNX session + tokenizer the first time takes ~20s (measured), which
# this budget deliberately does NOT cover - see _get_model_within_budget().
PREDICT_TIMEOUT_S = 2.0

_model = None
_load_task: asyncio.Task | None = None
_warned_load_failure = False


class _InProcessExecutor:
    """Satisfies livekit.agents.ipc.inference_executor.InferenceExecutor
    (an async do_inference(method, data) -> bytes) by calling the plugin's
    own runner directly in a thread, instead of LiveKit's normal
    job-bound subprocess pool - there's no LiveKit job here to pool from."""

    def __init__(self, runner):
        self._runner = runner

    async def do_inference(self, method: str, data: bytes) -> bytes | None:
        return await asyncio.to_thread(self._runner.run, data)


async def _load_model():
    from livekit.plugins.turn_detector.base import EOUModelBase
    from livekit.plugins.turn_detector.multilingual import _EUORunnerMultilingual

    runner = _EUORunnerMultilingual()
    await asyncio.to_thread(runner.initialize)

    class _InProcessMultilingualModel(EOUModelBase):
        """MultilingualModel (the public class) never lets a caller pass
        inference_executor - it always calls get_job_context(), which
        only works inside a real LiveKit agent job. This talks to the
        same base class and the same runner directly instead."""

        def _inference_method(self) -> str:
            return _EUORunnerMultilingual.INFERENCE_METHOD

    return _InProcessMultilingualModel(
        model_type="multilingual",
        inference_executor=_InProcessExecutor(runner),
    )


async def _get_model_within_budget(timeout: float):
    """Loading the ONNX session + tokenizer the first time takes ~20s
    (measured) - far too long to block a live call's silence timer on.
    Kicks off the load once in the background and keeps reusing that same
    task; a call that lands before it finishes waits only `timeout` and
    gives up (shielded, so its own giving-up doesn't cancel the load for
    the next call) - whichever call happens to land after it completes
    gets the real model, same lazy-singleton as llm_service._get_openai()
    otherwise.

    In practice the asyncio timeout itself lands late on a cold call -
    measured ~4s wall clock against a 2s `timeout`, not 2s - because
    onnxruntime/tokenizer loading is CPU-bound C code running in a worker
    thread that doesn't yield the GIL often enough for the event loop's
    own timer to fire on schedule. Still bounded (never the full ~20s),
    just not to the second - only the first one or two calls on a freshly
    started process are affected."""
    global _model, _load_task
    if _model is not None:
        return _model

    if _load_task is None:
        _load_task = asyncio.ensure_future(_load_model())

    _model = await asyncio.wait_for(asyncio.shield(_load_task), timeout=timeout)
    return _model


async def sounds_unfinished(text: str | None) -> bool:
    """Best-effort guess that `text` is a mid-thought fragment, using
    LiveKit's open-source multilingual end-of-turn model instead of
    keyword matching or an OpenAI call. Conservative like the other two
    methods: any error, timeout, or download failure returns False ("let
    the turn end"), so this can only ever extend the wait, never shorten
    it - and a model that failed to load can't break a live call."""
    if not text or not text.strip():
        return False

    try:
        from livekit.agents import ChatContext

        model = await _get_model_within_budget(PREDICT_TIMEOUT_S)
        chat_ctx = ChatContext()
        chat_ctx.add_message(role="user", content=text.strip())

        language = "en"
        threshold = await model.unlikely_threshold(language) or 0.5
        probability = await model.predict_end_of_turn(chat_ctx, timeout=PREDICT_TIMEOUT_S)
        return probability < threshold
    except Exception:
        global _warned_load_failure
        # A load failure caches the failed task (see _get_model_within_budget)
        # and every later call hits the same exception immediately - fine
        # for the call (still just falls back to "turn complete"), but
        # worth one real log line so a misconfigured deployment (model not
        # pre-downloaded, no network) isn't silently stuck at debug level.
        if not _warned_load_failure and _load_task is not None and _load_task.done() and _load_task.exception():
            _warned_load_failure = True
            logger.warning(
                "LiveKit turn-detector model failed to load - every call will fall back to "
                "'turn complete' until this is fixed. Run "
                "scripts/download_livekit_turn_detector_model.py to pre-download it.",
                exc_info=_load_task.exception(),
            )
        else:
            logger.debug("LiveKit turn detection failed, treating turn as complete", exc_info=True)
        return False
