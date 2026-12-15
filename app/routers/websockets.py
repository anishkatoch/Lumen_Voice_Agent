"""General (non-telephony) voice websocket pipelines - moved verbatim from
the pre-refactor app/main.py, same reasoning as the telephony websockets."""
import asyncio
import json
import time
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.auth.dependencies import decode_supabase_token
from app.core.config import (
    VAD_SENSITIVITY, VAD_BARGE_IN_SENSITIVITY, VAD_SILENCE_LIMIT, VAD_MIN_SPEECH,
    MEMORY_UPDATE_EVERY, TURN_HEURISTIC_ENABLED, TURN_DETECTION_METHOD,
)
from app.telephony.shared import log_task_exception
from app.voice.turn_heuristics import check_turn_unfinished

# Phone pipelines (telephony_twilio.py / telephony_plivo.py) already grant a
# short extension instead of cutting a caller off mid-thought - see
# app/voice/turn_heuristics.py. Same idea here, expressed in VAD_SILENCE_LIMIT
# units since browser audio chunk duration isn't a fixed 20ms like Twilio's.
TURN_HEURISTIC_MAX_EXTENSIONS = 1

router = APIRouter(tags=["voice:websocket"])

# Speak a filler if an actual knowledge-base lookup hasn't produced anything
# by then. Matches telephony_twilio.py / telephony_plivo.py.
RETRIEVAL_FILLER_DELAY_SECONDS = 1.2


@router.websocket("/ws/{token}")
async def websocket_endpoint(websocket: WebSocket, token: str):
    from app.core.websocket_manager import manager, UserSession, AgentState
    from app.conversations.conversation_repo import create_conversation, set_call_status, set_call_duration_and_cost
    from app.conversations.message_repo import save_message, get_session_messages
    from app.voice.deepgram_service import StreamingTranscriber, get_streaming_transcriber, transcribe_audio_smart
    from app.conversations.memory_repo import get_user_memory, upsert_user_memory
    from app.voice.elevenlabs_service import text_to_speech_stream
    from app.agents.rag_service import retrieve_context, format_rag_context
    from app.voice.llm_service import generate_response, generate_response_stream, generate_memory_summary
    from app.voice.vad_service import detect_speech, build_wav_bytes

    try:
        payload = await decode_supabase_token(token)
        user_id = payload["sub"]
    except Exception as e:
        import traceback; traceback.print_exc()
        print(f"[WS AUTH FAILED] {type(e).__name__}: {e}")
        await websocket.close(code=4001, reason="Unauthorized")
        return

    if manager.is_full():
        await websocket.close(code=1008, reason="Server at capacity")
        return

    await websocket.accept()

    conversation = await asyncio.to_thread(create_conversation, user_id)
    conversation_id = conversation["id"]

    session = UserSession(
        user_id=user_id,
        websocket=websocket,
        conversation_id=conversation_id,
        sensitivity=VAD_SENSITIVITY,
    )
    manager.add_session(session)

    # Pre-load memory into local cache - avoids DB hit on every turn
    try:
        _initial_memory = await asyncio.to_thread(get_user_memory, user_id)
    except Exception as e:
        print(f"[WS] Failed to load memory: {e}")
        _initial_memory = None
    _memory_cache: dict = {"summary": _initial_memory}

    await manager.send_json(websocket, {"type": "ready", "conversation_id": conversation_id})

    async def speak_greeting(text: str):
        from app.voice.elevenlabs_service import text_to_speech_stream
        session.state = AgentState.SPEAKING
        await manager.send_json(websocket, {"type": "state", "state": "SPEAKING"})
        await manager.send_json(websocket, {"type": "reply", "text": text})
        try:
            async for chunk in text_to_speech_stream(text):
                if session.state != AgentState.SPEAKING:
                    break
                await manager.send_bytes(websocket, chunk)
            await manager.send_json(websocket, {"type": "sentence_end"})
            await manager.send_json(websocket, {"type": "audio_end"})
        except Exception as e:
            print(f"[Greeting] TTS error: {e}")
        session.state = AgentState.LISTENING
        await manager.send_json(websocket, {"type": "state", "state": "LISTENING"})

    import random
    _greetings = [
        "Hey! How can I help you today?",
        "Hi there! What can I do for you?",
        "Hello! I'm here and listening. How can I assist you?",
        "Hey, good to have you here! What's on your mind?",
    ]
    _greeting_task = asyncio.create_task(speak_greeting(random.choice(_greetings)))
    _greeting_task.add_done_callback(lambda t: log_task_exception(t, "Browser greeting"))

    async def run_pipeline(pcm_bytes: bytes, sr: int = 16000, transcript_override: str | None = None, dg_stream=None):
        try:
            t0 = time.time()

            if transcript_override:
                transcript = transcript_override
                print(f"[Pipeline] Text input: {repr(transcript)}")
            elif dg_stream:
                # Streaming path: transcript was built in real-time - just finalize
                transcript = await dg_stream.finish()
                print(f"[Timing] STT (streaming): {time.time()-t0:.2f}s - {repr(transcript)}")
            else:
                # Fallback: send full audio to prerecorded API
                print(f"[Pipeline] Starting - audio={len(pcm_bytes)}B @ {sr}Hz")
                wav_bytes = build_wav_bytes(pcm_bytes, sample_rate=sr)
                transcript = await transcribe_audio_smart(wav_bytes)
                print(f"[Timing] STT (prerecorded): {time.time()-t0:.2f}s - {repr(transcript)}")

            if not transcript:
                await manager.send_json(websocket, {"type": "state", "state": "LISTENING"})
                session.state = AgentState.LISTENING
                return

            if not transcript_override:
                await manager.send_json(websocket, {"type": "transcript", "text": transcript})

            t1 = time.time()
            rag_chunks, session_history = await asyncio.gather(
                retrieve_context(transcript),
                asyncio.to_thread(get_session_messages, conversation_id),
            )
            async def _save_user_msg():
                try:
                    await asyncio.to_thread(save_message, conversation_id, user_id, "user", transcript)
                except Exception as e:
                    print(f"[WS] Failed to save user message: {e}")
            _save_user_task = asyncio.create_task(_save_user_msg())
            _save_user_task.add_done_callback(lambda t: log_task_exception(t, "Browser"))
            rag_context = format_rag_context(rag_chunks)
            long_term_memory = _memory_cache["summary"]  # use cached memory - no DB hit
            print(f"[Timing] RAG+History fetch: {time.time()-t1:.2f}s")

            # Stream LLM sentence by sentence → pipe each sentence to TTS immediately
            t2 = time.time()
            full_reply_parts: list[str] = []
            first_sentence = True

            session.state = AgentState.SPEAKING
            session.speaking_started_at = time.time()
            session.barge_in_armed = False  # only armed after frontend confirms playback started
            await manager.send_json(websocket, {"type": "state", "state": "SPEAKING"})

            try:
                async for sentence in generate_response_stream(
                    user_message=transcript,
                    session_history=session_history,
                    rag_context=rag_context,
                    long_term_memory=long_term_memory,
                ):
                    if session.state != AgentState.SPEAKING:
                        break  # barge-in happened

                    if first_sentence:
                        print(f"[Timing] LLM first sentence: {time.time()-t2:.2f}s - '{sentence}'")
                        first_sentence = False

                    full_reply_parts.append(sentence)

                    # Stream this sentence's TTS chunks immediately
                    t_tts = time.time()
                    chunk_count = 0
                    async for chunk in text_to_speech_stream(sentence):
                        if session.state != AgentState.SPEAKING:
                            break
                        if chunk_count == 0:
                            print(f"[Timing] TTS first chunk for sentence: {time.time()-t_tts:.2f}s")
                        chunk_count += 1
                        await manager.send_bytes(websocket, chunk)

                    # Tell frontend this sentence is complete - play it now
                    if session.state == AgentState.SPEAKING:
                        await manager.send_json(websocket, {"type": "sentence_end"})

            except asyncio.CancelledError:
                session.state = AgentState.LISTENING
                raise

            full_reply = " ".join(full_reply_parts)
            if full_reply:
                await manager.send_json(websocket, {"type": "reply", "text": full_reply})
                async def _save_assistant_msg(reply=full_reply):
                    try:
                        await asyncio.to_thread(save_message, conversation_id, user_id, "assistant", reply)
                    except Exception as e:
                        print(f"[WS] Failed to save assistant message: {e}")
                _save_assistant_task = asyncio.create_task(_save_assistant_msg())
                _save_assistant_task.add_done_callback(lambda t: log_task_exception(t, "Browser"))
            session.message_count += 1
            print(f"[Timing] Total LLM+TTS: {time.time()-t2:.2f}s")

            if session.state == AgentState.SPEAKING:
                await manager.send_json(websocket, {"type": "audio_end"})
                # Back to LISTENING on the normal success path - without this
                # the session state stays SPEAKING forever (nothing else ever
                # resets it here), so every later text_input is silently
                # dropped (it requires state == LISTENING) and real mic audio
                # is never processed into a new turn either. Only the
                # exception handler below used to do this, so the very first
                # successful reply of a session already broke every turn
                # after it (found live 2026-11-27).
                session.state = AgentState.LISTENING
                await manager.send_json(websocket, {"type": "state", "state": "LISTENING"})
            else:
                await manager.send_json(websocket, {"type": "stop_audio"})

            if session.message_count % MEMORY_UPDATE_EVERY == 0:
                _memory_task = asyncio.create_task(update_memory(user_id, conversation_id))
                _memory_task.add_done_callback(lambda t: log_task_exception(t, "Browser"))

        except Exception as e:
            print(f"[WS] Pipeline error: {e}")
            import traceback; traceback.print_exc()
            session.state = AgentState.LISTENING
            await manager.send_json(websocket, {"type": "state", "state": "LISTENING"})

    async def _analyze_session_sentiment(conv_id: str):
        """Background task - runs after session ends, never blocks the pipeline."""
        try:
            from app.voice.sentiment_service import analyze_sentiment
            from app.conversations.message_repo import get_session_messages
            from app.conversations.conversation_repo import update_conversation_sentiment

            messages = await asyncio.to_thread(get_session_messages, conv_id)
            if not messages:
                return

            # Build plain transcript: "User: ... Assistant: ..."
            lines = []
            for m in messages:
                role = "User" if m.get("role") == "user" else "Assistant"
                lines.append(f"{role}: {m.get('content', '')}")
            transcript = "\n".join(lines)

            result = await analyze_sentiment(transcript)
            await asyncio.to_thread(update_conversation_sentiment, conv_id, result)
        except Exception as e:
            print(f"[Sentiment] Task failed for {conv_id}: {e}")

    async def update_memory(uid: str, conv_id: str):
        try:
            old_summary = _memory_cache["summary"]
            messages = await asyncio.to_thread(get_session_messages, conv_id)
            new_summary = await generate_memory_summary(old_summary, messages)
            await asyncio.to_thread(upsert_user_memory, uid, new_summary)
            _memory_cache["summary"] = new_summary
        except Exception as e:
            print(f"[WS] Failed to update memory: {e}")

    speech_buffer: list[bytes] = []
    silence_chunks = 0
    speech_chunks = 0
    _turn_extensions_used = 0  # how many times the heuristic has already extended this utterance's wait
    sample_rate = 16000
    _dg_stream: StreamingTranscriber | None = None
    _ws_failure_reason: str | None = None  # set on genuine errors, surfaced in Call Analytics

    try:
        while True:
            data = await websocket.receive()

            if "bytes" in data and data["bytes"]:
                audio_bytes = data["bytes"]

                if session.state == AgentState.SPEAKING:
                    # Only check barge-in AFTER frontend confirms playback has started.
                    # Before that, ambient mic noise / echo of the user's last utterance
                    # would trigger barge-in before a single LLM sentence is generated.
                    if not session.barge_in_armed:
                        continue
                    has_speech = await detect_speech(audio_bytes, session.barge_in_sensitivity)
                    if has_speech:
                        print("[BARGE-IN] Triggered!")
                        session.state = AgentState.LISTENING
                        session.barge_in_armed = False
                        await manager.send_json(websocket, {"type": "stop_audio"})
                        await manager.send_json(websocket, {"type": "state", "state": "LISTENING"})
                        speech_buffer.clear()
                        speech_buffer.append(audio_bytes)
                        silence_chunks = 0
                        speech_chunks = 1
                        _turn_extensions_used = 0
                    continue

                if session.state == AgentState.PROCESSING:
                    continue

                if session.state == AgentState.LISTENING:
                    has_speech = await detect_speech(audio_bytes, session.sensitivity)
                    print(f"[VAD] chunk={len(audio_bytes)}B speech={has_speech} speech_chunks={speech_chunks} silence={silence_chunks}")

                    if has_speech:
                        speech_buffer.append(audio_bytes)
                        speech_chunks += 1
                        silence_chunks = 0
                        if speech_chunks == 1:
                            print("[VAD] Speech started - opening STT stream")
                            await manager.send_json(websocket, {"type": "state", "state": "PROCESSING"})
                            _dg_stream = get_streaming_transcriber()
                            try:
                                await _dg_stream.start()
                                # Send all buffered chunks (in case buffer had earlier chunks)
                                await _dg_stream.send(audio_bytes)
                            except Exception as e:
                                print(f"[Deepgram Stream] Failed to start: {e}")
                                _dg_stream = None
                        elif _dg_stream:
                            await _dg_stream.send(audio_bytes)
                    else:
                        if speech_chunks > 0:
                            silence_chunks += 1
                            speech_buffer.append(audio_bytes)
                            if _dg_stream:
                                await _dg_stream.send(audio_bytes)

                            # Silence alone doesn't know if the user finished a thought
                            # or just paused mid-sentence - each used extension pushes
                            # the required silence further out instead of cutting them
                            # off. Same heuristic already used by telephony_twilio.py /
                            # telephony_plivo.py, see app/voice/turn_heuristics.py.
                            required_silence = VAD_SILENCE_LIMIT * (1 + _turn_extensions_used)
                            if silence_chunks >= required_silence:
                                if (TURN_HEURISTIC_ENABLED
                                        and _turn_extensions_used < TURN_HEURISTIC_MAX_EXTENSIONS
                                        and _dg_stream and await check_turn_unfinished(_dg_stream.get_last_partial(), TURN_DETECTION_METHOD)):
                                    _turn_extensions_used += 1
                                    continue

                                print(f"[VAD] Utterance end - speech={speech_chunks} chunks")
                                if speech_chunks >= VAD_MIN_SPEECH:
                                    trimmed = speech_buffer[:speech_chunks + 1]
                                    full_audio = b"".join(trimmed)
                                    print(f"[VAD] Trimmed audio: {len(full_audio)}B")
                                    session.state = AgentState.PROCESSING
                                    _pipeline_task = asyncio.create_task(run_pipeline(full_audio, sample_rate, dg_stream=_dg_stream))
                                    _pipeline_task.add_done_callback(lambda t: log_task_exception(t, "Browser"))
                                    _dg_stream = None
                                else:
                                    print("[VAD] Too short, discarding")
                                    if _dg_stream:
                                        _finish_task = asyncio.create_task(_dg_stream.finish())
                                        _finish_task.add_done_callback(lambda t: log_task_exception(t, "Browser"))
                                        _dg_stream = None
                                    session.state = AgentState.LISTENING
                                    await manager.send_json(websocket, {"type": "state", "state": "LISTENING"})
                                speech_buffer.clear()
                                silence_chunks = 0
                                speech_chunks = 0
                                _turn_extensions_used = 0

            elif "text" in data and data["text"]:
                try:
                    msg = json.loads(data["text"])
                    if msg.get("type") == "set_sensitivity":
                        session.sensitivity = float(msg.get("value", 0.5))
                    elif msg.get("type") == "sample_rate":
                        sample_rate = int(msg.get("value", 16000))
                        print(f"[WS] Client sample rate: {sample_rate}Hz")
                    elif msg.get("type") == "playback_started":
                        print("[WS] Frontend playback started - arming barge-in")
                        session.barge_in_armed = True
                    elif msg.get("type") == "playback_ended":
                        print("[WS] Frontend playback ended")
                        session.barge_in_armed = False
                        if session.state == AgentState.SPEAKING:
                            session.state = AgentState.LISTENING
                            await manager.send_json(websocket, {"type": "state", "state": "LISTENING"})
                    elif msg.get("type") == "text_input":
                        text = msg.get("text", "").strip()
                        if text and session.state == AgentState.LISTENING:
                            print(f"[WS] Text input: {repr(text)}")
                            session.state = AgentState.PROCESSING
                            await manager.send_json(websocket, {"type": "state", "state": "PROCESSING"})
                            await manager.send_json(websocket, {"type": "transcript", "text": text})
                            _text_pipeline_task = asyncio.create_task(run_pipeline(b"", sample_rate, transcript_override=text))
                            _text_pipeline_task.add_done_callback(lambda t: log_task_exception(t, "Browser"))
                except json.JSONDecodeError:
                    pass

    except (WebSocketDisconnect, ConnectionResetError):
        pass
    except RuntimeError as e:
        if "disconnect message" not in str(e):
            print(f"[WS] Unexpected error: {e}")
            import traceback; traceback.print_exc()
            _ws_failure_reason = str(e)[:500]
    except Exception as e:
        print(f"[WS] Unexpected error: {e}")
        import traceback; traceback.print_exc()
        _ws_failure_reason = str(e)[:500]
    finally:
        manager.remove_session(session)
        loop = asyncio.get_event_loop()
        if loop.is_running():
            loop.create_task(update_memory(user_id, conversation_id))
            loop.create_task(_analyze_session_sentiment(conversation_id))
            loop.create_task(asyncio.to_thread(
                set_call_status, conversation_id,
                "failed" if _ws_failure_reason else "completed", _ws_failure_reason,
            ))
            loop.create_task(asyncio.to_thread(set_call_duration_and_cost, conversation_id))

async def _run_realtime_agent_session(
    websocket, manager, session, agent: dict, agent_id: str, user_id: str,
    conversation_id: str, doc_ids: list[str], tool_functions: list[dict],
) -> str | None:
    """Browser equivalent of app.telephony.shared.run_realtime_telephony_bridge -
    bridges the mic/speaker websocket directly to OpenAI's Realtime API, no
    VAD/Deepgram/llm_service/TTS involved. Audio here is raw pcm16 at the
    client's own sample rate (set via the "sample_rate" control message,
    default 16000 - see agent_websocket_endpoint), so each chunk is resampled
    to/from the Realtime API's fixed 24 kHz pcm16; telephony doesn't need
    this since its native g711_ulaw already matches what the API expects.

    Note: the live "set_rag_scope" toggle (personal/global/both) that the
    cascaded pipeline supports mid-call isn't wired up here - this always
    searches both scopes via the search_knowledge_base tool.

    The search_knowledge_base tool itself is only offered when the agent has
    eligible KB docs (get_eligible_kb_documents - gated by kb_instructions
    actually naming them, same as the phone Realtime bridge,
    app.telephony.shared.run_realtime_telephony_bridge), via tool_functions
    passed in from agent_websocket_endpoint, which already adds it there -
    so this function must not also add a second, ungated copy of it."""
    import base64
    import json
    from fastapi import WebSocketDisconnect
    from app.core.websocket_manager import AgentState
    from app.voice.realtime_service import RealtimeSession, build_realtime_tool, resample_pcm16
    from app.conversations.message_repo import save_message
    from app.agents.agent_rag_service import retrieve_agent_context, format_agent_context
    from app.kb.user_kb_rag import retrieve_user_kb_context, format_user_kb_context
    from app.admin.admin_config_service import get as get_admin_config
    from app.telephony.shared import (
        get_eligible_kb_documents, resolve_kb_search_doc_ids,
        schedule_end_call, END_CALL_GRACE_SECONDS,
    )

    voice = await asyncio.to_thread(get_admin_config, "realtime_voice")
    _kb_documents = await get_eligible_kb_documents(agent, user_id)
    hr = (agent.get("hr_instructions") or "").strip()
    # Folded in unconditionally, same as the cascade path above and
    # app.telephony.shared.build_phone_system_prompt for phone calls -
    # without this the model is never told it has a KB worth checking
    # before the search_knowledge_base tool is even offered a chance.
    kb = (agent.get("kb_instructions") or "").strip() if _kb_documents else ""
    name = (agent.get("name") or "").strip()
    # Meeting tools arrive via tool_functions (added by the endpoint's setup,
    # same as the KB tool) - detect them by kind to fold in the booking
    # prompt block without re-querying the integration.
    from app.integrations.meeting_tools import build_meeting_system_context
    _has_meeting_tools = any(f.get("kind") == "internal_book_meeting" for f in tool_functions)
    from app.telephony.shared import SMART_RESPONSE_INSTRUCTIONS
    instructions = (
        "Always respond in English unless the caller explicitly asks you to switch languages.\n\n"
        + (SMART_RESPONSE_INSTRUCTIONS if agent.get("smart_response_enabled", True) else "")
        + (f"Your name is {name}. If asked your name, say {name}.\n\n" if name else "")
        + (agent.get("system_prompt") or "")
        + (f"\n\n--- HR INSTRUCTIONS ---\n{hr}" if hr else "")
        + (f"\n\n--- KNOWLEDGE BASE INSTRUCTIONS ---\n{kb}" if kb else "")
        + (build_meeting_system_context(agent) if _has_meeting_tools else "")
    )

    tools = [build_realtime_tool(f) for f in tool_functions]

    rt_session = RealtimeSession(instructions=instructions, tools=tools, audio_format="pcm16", voice=voice)
    await rt_session.connect()

    sample_rate = 16000
    _failure_reason: str | None = None
    _active_item_id: str | None = None
    _bytes_out_for_item: dict[str, int] = {}
    _end_call_requested = False  # flips True once the end_call tool's grace period elapses uninterrupted
    _end_call_task: "asyncio.Task | None" = None  # pending grace-period timer for the above, cancelled if the caller speaks again first

    async def _execute_tool(fn_name: str, args: dict) -> str:
        nonlocal _end_call_task
        if fn_name == "end_call":
            print(f"[Agent Realtime] end_call tool invoked (reason={(args.get('reason') or '')!r}) - "
                  f"ending session in {END_CALL_GRACE_SECONDS}s unless the caller speaks again")
            if _end_call_task and not _end_call_task.done():
                _end_call_task.cancel()

            def _mark_end_call():
                nonlocal _end_call_requested
                _end_call_requested = True
            _end_call_task = schedule_end_call(_mark_end_call)
            return json.dumps({"ending": True})
        if fn_name == "search_knowledge_base":
            query = args.get("query", "")
            restrict_ids = resolve_kb_search_doc_ids(args, _kb_documents)
            parts = []
            if agent.get("selected_kb_doc_ids"):
                rag_chunks = await asyncio.to_thread(
                    retrieve_agent_context, query, agent_id, user_id, ["personal", "global"]
                )
                agent_ctx = format_agent_context(rag_chunks)
                if agent_ctx:
                    parts.append(agent_ctx)
            kb_chunks = await asyncio.to_thread(retrieve_user_kb_context, query, restrict_ids or doc_ids)
            kb_ctx = format_user_kb_context(kb_chunks) if kb_chunks else ""
            if kb_ctx:
                parts.append(kb_ctx)
            return "\n\n".join(parts) or "No relevant information found."
        fn = next((f for f in tool_functions if f["name"] == fn_name), None)
        from app.integrations.meeting_tools import MEETING_KINDS, execute_meeting_tool
        if fn and fn.get("kind") in MEETING_KINDS:
            return await execute_meeting_tool(fn, args, agent, user_id, conversation_id)
        if not fn:
            return json.dumps({"error": "function not found"})
        import httpx
        method = (fn.get("method") or "POST").upper()
        url = fn["url"]
        headers = fn.get("headers") or {}
        timeout_s = (fn.get("timeout_ms") or 30000) / 1000
        try:
            async with httpx.AsyncClient(timeout=timeout_s) as hclient:
                if method == "GET":
                    resp = await hclient.get(url, params=args, headers=headers)
                elif method == "DELETE":
                    resp = await hclient.delete(url, params=args, headers=headers)
                else:
                    resp = await hclient.request(method, url, json=args, headers=headers)
            try:
                return json.dumps(resp.json())
            except Exception:
                return json.dumps({"response": resp.text, "status": resp.status_code})
        except Exception as e:
            return json.dumps({"error": str(e)})

    async def _drain_realtime_events():
        nonlocal _active_item_id, _failure_reason, _end_call_task
        try:
            async for event in rt_session.events():
                etype = event.get("type")

                if etype == "response.audio.delta":
                    item_id = event.get("item_id")
                    raw_24k = base64.b64decode(event.get("delta") or "")
                    _active_item_id = item_id
                    _bytes_out_for_item[item_id] = _bytes_out_for_item.get(item_id, 0) + len(raw_24k)
                    if session.state != AgentState.SPEAKING:
                        session.state = AgentState.SPEAKING
                        await manager.send_json(websocket, {"type": "state", "state": "SPEAKING"})
                    await manager.send_bytes(websocket, resample_pcm16(raw_24k, from_rate=24000, to_rate=sample_rate))

                elif etype == "input_audio_buffer.speech_started":
                    if _end_call_task and not _end_call_task.done():
                        print("[Agent Realtime] Caller started speaking - cancelling pending end_call hangup")
                        _end_call_task.cancel()
                        _end_call_task = None
                    if _active_item_id:
                        await rt_session.cancel_response()
                        elapsed_ms = int(_bytes_out_for_item.get(_active_item_id, 0) / rt_session.bytes_per_ms)
                        await rt_session.truncate(_active_item_id, elapsed_ms)
                        _active_item_id = None
                        await manager.send_json(websocket, {"type": "stop_audio"})
                        session.state = AgentState.LISTENING
                        await manager.send_json(websocket, {"type": "state", "state": "LISTENING"})

                elif etype == "conversation.item.input_audio_transcription.completed":
                    transcript = (event.get("transcript") or "").strip()
                    if transcript:
                        await manager.send_json(websocket, {"type": "transcript", "text": transcript})
                        await asyncio.to_thread(save_message, conversation_id, user_id, "user", transcript)

                elif etype == "response.audio_transcript.done":
                    transcript = (event.get("transcript") or "").strip()
                    if transcript:
                        await manager.send_json(websocket, {"type": "reply", "text": transcript})
                        await asyncio.to_thread(save_message, conversation_id, user_id, "assistant", transcript)

                elif etype == "response.function_call_arguments.done":
                    call_id = event.get("call_id")
                    fn_name = event.get("name")
                    try:
                        args = json.loads(event.get("arguments") or "{}")
                    except Exception:
                        args = {}
                    print(f"[Agent Realtime] tool call: {fn_name}({args})")
                    result = await _execute_tool(fn_name, args)
                    # end_call already said its goodbye as the preceding
                    # text in this same model turn - asking the model to
                    # react to the tool result would just prompt a
                    # redundant follow-up reply right as the session is
                    # ending, so skip create_response for it alone (mirrors
                    # app.telephony.shared.run_realtime_telephony_bridge).
                    await rt_session.send_tool_result(call_id, result, create_response=(fn_name != "end_call"))

                elif etype == "response.done":
                    if _active_item_id:
                        await manager.send_json(websocket, {"type": "audio_end"})
                    _active_item_id = None
                    session.state = AgentState.LISTENING
                    await manager.send_json(websocket, {"type": "state", "state": "LISTENING"})

                elif etype == "error":
                    print(f"[Browser Realtime] error: {event.get('error')}")
        except Exception as e:
            _failure_reason = str(e)[:500]

    drain_task = asyncio.create_task(_drain_realtime_events())

    if agent.get("first_message_enabled", True):
        greeting = agent.get("first_message") or f"Hey! I'm {agent.get('name', 'your assistant')}. How can I help you today?"
        await rt_session.say(greeting)
        await asyncio.to_thread(save_message, conversation_id, user_id, "assistant", greeting)

    try:
        while True:
            data = await websocket.receive()
            # Only honor a pending end_call once the model isn't mid-item -
            # belt-and-suspenders alongside the speech_started cancellation
            # above, in case the grace period elapsed in the same instant
            # the caller started a new turn.
            if _end_call_requested and not _active_item_id:
                print("[Agent Realtime] Ending session - end_call tool requested hangup")
                break
            if "bytes" in data and data["bytes"]:
                await rt_session.append_audio(resample_pcm16(data["bytes"], from_rate=sample_rate, to_rate=24000))
            elif "text" in data and data["text"]:
                try:
                    msg = json.loads(data["text"])
                except json.JSONDecodeError:
                    continue
                if msg.get("type") == "sample_rate":
                    sample_rate = int(msg.get("value", 16000))
    except (WebSocketDisconnect, ConnectionResetError):
        pass
    except RuntimeError as e:
        if "disconnect message" not in str(e):
            _failure_reason = str(e)[:500]
    except Exception as e:
        _failure_reason = str(e)[:500]
    finally:
        if _end_call_task and not _end_call_task.done():
            _end_call_task.cancel()
        drain_task.cancel()
        await rt_session.close()

    return _failure_reason


@router.websocket("/ws/agent/{agent_id}/{token}")
async def agent_websocket_endpoint(websocket: WebSocket, agent_id: str, token: str, docs: str = ""):
    """Voice session tied to a specific agent - uses agent system prompt + RAG over agent docs."""
    from app.core.websocket_manager import manager, UserSession, AgentState
    from app.conversations.conversation_repo import create_conversation, set_call_status, set_call_duration_and_cost
    from app.conversations.message_repo import save_message, get_session_messages
    from app.voice.deepgram_service import StreamingTranscriber, get_streaming_transcriber, transcribe_audio_smart
    from app.conversations.memory_repo import get_user_memory, upsert_user_memory
    from app.voice.elevenlabs_service import text_to_speech_stream
    from app.agents.agent_rag_service import retrieve_agent_context, format_agent_context
    from app.agents.agent_repo import get_agent
    from app.voice.llm_service import generate_response_stream, generate_memory_summary
    from app.voice.vad_service import detect_speech, build_wav_bytes
    from app.kb.user_kb_rag import retrieve_user_kb_context, format_user_kb_context

    # Auth
    try:
        payload = await decode_supabase_token(token)
        user_id = payload["sub"]
    except Exception:
        await websocket.close(code=4001, reason="Unauthorized")
        return

    # Load agent + ownership check
    agent = await asyncio.to_thread(get_agent, agent_id)
    if not agent or agent["user_id"] != user_id:
        await websocket.close(code=4003, reason="Agent not found")
        return

    agent_sensitivity = float(agent.get("barge_in_sensitivity", VAD_BARGE_IN_SENSITIVITY))
    doc_ids = [d.strip() for d in docs.split(",") if d.strip()] if docs else []

    from app.voice.ambience_service import build_ambience_loop, wrap_with_ambience
    ambience_loop = build_ambience_loop(agent, sample_rate=16000)

    # Load active tool functions for this agent
    from app.agents.agent_repo import get_agent_functions
    _all_fns = await asyncio.to_thread(get_agent_functions, agent_id)
    _tool_functions = [f for f in _all_fns if f.get("url") and f.get("trigger_type") == "llm_tool_call"]

    # Same on-demand KB tool phone calls get (app/telephony/shared.py) -
    # only offered when kb_instructions actually names eligible documents,
    # so a test session behaves like a real call instead of always eagerly
    # pulling the agent's own KB regardless of whether it's actually
    # relevant (see run_agent_pipeline below, which used to call
    # retrieve_agent_context unconditionally every turn). Computed before
    # agent_system_prompt below, since kb_instructions needs to be folded in
    # unconditionally when this is non-empty (see _kb below).
    from app.telephony.shared import get_eligible_kb_documents, build_kb_search_tool
    _kb_documents = await get_eligible_kb_documents(agent, user_id)
    if _kb_documents:
        _tool_functions = _tool_functions + [build_kb_search_tool(_kb_documents)]

    # Meeting booking tools - gated like the KB tool above (setting on AND
    # the owner's Google Calendar connected), so a browser test session
    # books exactly like a real phone call. Mirrors
    # app/routers/telephony_twilio.py and app/routers/telephony_plivo.py.
    from app.integrations.meeting_tools import get_meeting_tool_functions, build_meeting_system_context
    _meeting_tools = await get_meeting_tool_functions(agent, user_id)
    if _meeting_tools:
        _tool_functions = _tool_functions + _meeting_tools

    # Offered by default, same gating as the phone routers (admin-wide kill
    # switch AND this agent's own toggle) - see
    # app.telephony.shared.build_end_call_tool. Without this, a browser test
    # session never matches real call behavior: the model says goodbye but
    # has no way to actually end the session (found live 2026-12-04).
    from app.admin.admin_config_service import get as get_admin_config
    _end_call_allowed = (await asyncio.to_thread(get_admin_config, "end_call_tool_enabled")) != "false" \
        and agent.get("end_call_tool_enabled", True) is not False
    if _end_call_allowed:
        from app.telephony.shared import build_end_call_tool
        _tool_functions = _tool_functions + [build_end_call_tool()]

    _hr = (agent.get("hr_instructions") or "").strip()
    # Folded in unconditionally (like app.telephony.shared.build_phone_system_prompt
    # does for phone calls) rather than left to build_system_prompt's
    # rag_context/has_kb gating below - that gating assumes rag_context is
    # either eager-fetched content or genuinely "nothing found", neither of
    # which is true here before the model has even decided to call the
    # search_knowledge_base tool. Passing has_kb=True with an empty
    # rag_context there would prepend "No relevant documents found", which
    # discourages the model from ever calling the tool in the first place
    # (found live 2026-11-12: the model just answered "I don't have access"
    # without searching, because the prompt had already told it nothing
    # would be found).
    _kb = (agent.get("kb_instructions") or "").strip() if _kb_documents else ""
    _name = (agent.get("name") or "").strip()
    from app.telephony.shared import SMART_RESPONSE_INSTRUCTIONS
    agent_system_prompt = (
        (SMART_RESPONSE_INSTRUCTIONS if agent.get("smart_response_enabled", True) else "")
        + (f"Your name is {_name}. If asked your name, say {_name}.\n\n" if _name else "")
        + (agent.get("system_prompt") or "")
        + (f"\n\n--- HR INSTRUCTIONS ---\n{_hr}" if _hr else "")
        + (f"\n\n--- KNOWLEDGE BASE INSTRUCTIONS ---\n{_kb}" if _kb else "")
        + (build_meeting_system_context(agent) if _meeting_tools else "")
    ) or None
    agent_kb_instructions = agent.get("kb_instructions") or None

    from app.admin.admin_config_service import get as get_admin_config
    _realtime_active = await asyncio.to_thread(get_admin_config, "voice_pipeline") == "realtime"
    FILLER_PHRASES_ENABLED = (await asyncio.to_thread(get_admin_config, "filler_phrases_enabled")) != "false"
    DYNAMIC_ACK_ENABLED = (await asyncio.to_thread(get_admin_config, "dynamic_ack_enabled")) == "true"
    FAST_REPLY_ENABLED = (await asyncio.to_thread(get_admin_config, "fast_reply_enabled")) != "false"
    # Re-read live (like the two above) so the admin's existing phone-call
    # kill switch also takes effect here without a redeploy - same flag,
    # see app/routers/telephony_twilio.py and app/voice/turn_heuristics.py.
    TURN_HEURISTIC_ENABLED = (await asyncio.to_thread(get_admin_config, "turn_heuristic_enabled")) != "false"
    TURN_DETECTION_METHOD = await asyncio.to_thread(get_admin_config, "turn_detection_method")

    async def _execute_webhook(fn: dict, args: dict) -> str:
        """Call the configured webhook and return its response as a JSON string.
        Uses the shared pooled client, but keeps the browser's uncapped
        per-function timeout (phone calls cap at PHONE_WEBHOOK_MAX_TIMEOUT_S
        because a caller is waiting on a live line; a browser session isn't)."""
        from app.telephony.shared import get_webhook_http_client
        method = (fn.get("method") or "POST").upper()
        url = fn["url"]
        headers = fn.get("headers") or {}
        timeout_s = (fn.get("timeout_ms") or 30000) / 1000
        try:
            hclient = get_webhook_http_client()
            if method == "GET":
                resp = await hclient.get(url, params=args, headers=headers, timeout=timeout_s)
            elif method == "DELETE":
                resp = await hclient.delete(url, params=args, headers=headers, timeout=timeout_s)
            else:
                resp = await hclient.request(method, url, json=args, headers=headers, timeout=timeout_s)
            try:
                return json.dumps(resp.json())
            except Exception:
                return json.dumps({"response": resp.text, "status": resp.status_code})
        except Exception as e:
            print(f"[Webhook] {fn['name']} error: {e}")
            return json.dumps({"error": str(e)})

    async def _execute_kb_search(args: dict, fallback_query: str) -> str:
        """Backs the search_knowledge_base tool (built by
        app.telephony.shared.build_kb_search_tool) - mirrors
        app/routers/telephony_twilio.py's _execute_kb_search (via
        app.telephony.shared.retrieve_phone_rag_context) so a browser test
        session searches the agent's KB exactly like a real call does: only
        on turns the model decides need it, scoped to whichever eligible
        document it named (resolve_kb_search_doc_ids), and only when the
        agent actually has KB docs selected. Builds its own version instead
        of calling retrieve_phone_rag_context directly so the mid-session
        "set_rag_scope" toggle (_rag_scopes - personal/global/both, browser-only,
        no phone equivalent) keeps working, rather than being silently
        ignored by that function's hardcoded ["personal", "global"]."""
        from app.telephony.shared import resolve_kb_search_doc_ids
        query = args.get("query") or fallback_query
        restrict_ids = resolve_kb_search_doc_ids(args, _kb_documents)
        parts = []
        if agent.get("selected_kb_doc_ids"):
            raw = await asyncio.to_thread(retrieve_agent_context, query, agent_id, user_id, _rag_scopes)
            agent_ctx = format_agent_context(raw)
            if agent_ctx:
                parts.append(agent_ctx)
        kb_chunks = await asyncio.to_thread(retrieve_user_kb_context, query, restrict_ids)
        kb_ctx = format_user_kb_context(kb_chunks) if kb_chunks else ""
        if kb_ctx:
            parts.append(kb_ctx)
        return "\n\n".join(parts) or "No relevant information found in the knowledge base."

    if manager.is_full():
        await websocket.close(code=1008, reason="Server at capacity")
        return

    await websocket.accept()

    # Create conversation linked to this agent
    from app.core.database import get_supabase
    db_sync = get_supabase()
    def _create_agent_conv():
        result = db_sync.table("conversations").insert({
            "user_id": user_id,
            "title": f"{agent['name']} session",
            "agent_id": agent_id,
        }).execute()
        return result.data[0]
    conversation = await asyncio.to_thread(_create_agent_conv)
    conversation_id = conversation["id"]

    session = UserSession(
        user_id=user_id,
        websocket=websocket,
        conversation_id=conversation_id,
        sensitivity=VAD_SENSITIVITY,
    )
    session.barge_in_sensitivity = agent_sensitivity
    manager.add_session(session)

    try:
        _initial_memory = await asyncio.to_thread(get_user_memory, user_id)
    except Exception:
        _initial_memory = None
    _memory_cache: dict = {"summary": _initial_memory}

    # RAG scope - frontend can update mid-session via set_rag_scope message
    _rag_scopes: list[str] = ["personal", "global"]  # default = both

    # Last filler phrase actually spoken, so the next one can avoid repeating
    # it back-to-back - see pick_filler_phrase in app/voice/llm_service.py.
    _last_filler: str | None = None
    # Same anti-repeat purpose, for the fast no-LLM goodbye/thanks/greeting
    # replies - see pick_fast_reply in app/voice/fast_reply_service.py.
    _last_fast_reply: str | None = None

    # end_call tool state - same pattern as app/routers/telephony_twilio.py.
    _end_call_requested = False  # flips True once the end_call tool's grace period elapses uninterrupted
    _end_call_task: asyncio.Task | None = None  # pending grace-period timer for the above, cancelled if the caller speaks again first

    await manager.send_json(websocket, {
        "type": "ready",
        "conversation_id": conversation_id,
        "agent_id": agent_id,
        "agent_name": agent["name"],
    })

    async def speak_agent_greeting(text: str):
        from app.voice.elevenlabs_service import text_to_speech_stream
        session.state = AgentState.SPEAKING
        await manager.send_json(websocket, {"type": "state", "state": "SPEAKING"})
        await manager.send_json(websocket, {"type": "reply", "text": text})
        try:
            async for chunk in wrap_with_ambience(text_to_speech_stream(text), ambience_loop):
                if session.state != AgentState.SPEAKING:
                    break
                await manager.send_bytes(websocket, chunk)
            await manager.send_json(websocket, {"type": "sentence_end"})
            await manager.send_json(websocket, {"type": "audio_end"})
        except Exception as e:
            print(f"[Agent Greeting] TTS error: {e}")
        session.state = AgentState.LISTENING
        await manager.send_json(websocket, {"type": "state", "state": "LISTENING"})

    import random
    # Respect the agent's own "Agent speaks first"/"Opening message" settings,
    # same as the phone-call paths (telephony_plivo.py/telephony_twilio.py) -
    # this previously always spoke one of these hardcoded templates regardless
    # of first_message_enabled or whatever text was configured in first_message.
    # Skipped when the Realtime pipeline is active - it speaks its own
    # greeting (see _run_realtime_agent_session below).
    if agent.get("first_message_enabled", True) and not _realtime_active:
        _agent_greetings = [
            f"Hey! I'm {agent['name']}. How can I help you today?",
            f"Hi there! {agent['name']} here. What can I do for you?",
            f"Hello! I'm {agent['name']} and I'm ready to assist. What's on your mind?",
            f"Hey, good to have you here! I'm {agent['name']}. How can I assist you?",
        ]
        greeting_text = agent.get("first_message") or random.choice(_agent_greetings)
        _agent_greeting_task = asyncio.create_task(speak_agent_greeting(greeting_text))
        _agent_greeting_task.add_done_callback(lambda t: log_task_exception(t, "Browser agent"))

    async def run_agent_pipeline(pcm_bytes: bytes, sr: int = 16000,
                                 transcript_override: str | None = None, dg_stream=None):
        _retrieval_filler_task: asyncio.Task | None = None
        _dynamic_ack_task: asyncio.Task | None = None
        try:
            t0 = time.time()
            if transcript_override:
                transcript = transcript_override
            elif dg_stream:
                transcript = await dg_stream.finish()
                print(f"[Agent Pipeline] STT: {time.time()-t0:.2f}s - {repr(transcript)}")
            else:
                wav_bytes = build_wav_bytes(pcm_bytes, sample_rate=sr)
                transcript = await transcribe_audio_smart(wav_bytes)

            if not transcript:
                await manager.send_json(websocket, {"type": "state", "state": "LISTENING"})
                session.state = AgentState.LISTENING
                return

            if not transcript_override:
                await manager.send_json(websocket, {"type": "transcript", "text": transcript})

            # Text-chat turns (agent test dock "chat" mode) never play audio -
            # the frontend receives and silently discards it (see
            # useVoiceAgent.ts). Synthesizing it anyway was pure wasted
            # latency: every sentence paid a real ElevenLabs round trip, and
            # the chat input stayed disabled until that unheard audio
            # finished. Skip the TTS network calls entirely for these turns;
            # the audio_end/state handshake below still fires normally so
            # turn-taking stays correct.
            is_text_only = transcript_override is not None

            from app.voice.llm_service import (
                build_system_prompt, build_openai_tool,
                detect_tool_call_stream, stream_tool_result_response,
                pick_filler_phrase, classify_filler_category, generate_dynamic_ack,
            )

            full_reply_parts: list[str] = []

            async def _speak_filler_audio(text: str):
                session.state = AgentState.SPEAKING
                session.speaking_started_at = time.time()
                session.barge_in_armed = False
                await manager.send_json(websocket, {"type": "state", "state": "SPEAKING"})
                if not is_text_only:
                    async for chunk in wrap_with_ambience(text_to_speech_stream(text), ambience_loop):
                        if session.state != AgentState.SPEAKING:
                            break
                        await manager.send_bytes(websocket, chunk)
                if session.state == AgentState.SPEAKING:
                    await manager.send_json(websocket, {"type": "sentence_end"})

            async def _cover_retrieval_delay():
                nonlocal _last_filler
                # Only ever started around an actual knowledge-base lookup
                # (see _dispatch_tool's internal_kb_search branch below) - a
                # filler like "let me check that for you" only makes sense
                # while the agent is genuinely consulting the KB, not while
                # it's just thinking or running an unrelated tool.
                await asyncio.sleep(RETRIEVAL_FILLER_DELAY_SECONDS)
                category = classify_filler_category(transcript)
                filler = pick_filler_phrase(agent, category, last_used=_last_filler)
                _last_filler = filler
                full_reply_parts.append(filler)
                await _speak_filler_audio(filler)

            async def _cover_turn_start_with_ack():
                # Started the instant the turn is accepted as over (see
                # below) - not scoped to KB lookups like
                # _cover_retrieval_delay above, so it covers the dead air on
                # every turn, tool-calling or not. Generated fresh from the
                # caller's own words (generate_dynamic_ack), never a canned
                # phrase, so there is no fallback on failure - skip silently.
                ack = await generate_dynamic_ack(transcript)
                if not ack:
                    return
                full_reply_parts.append(ack)
                await _speak_filler_audio(ack)

            def _cancel_retrieval_filler():
                if _retrieval_filler_task and not _retrieval_filler_task.done():
                    _retrieval_filler_task.cancel()
                if _dynamic_ack_task and not _dynamic_ack_task.done():
                    _dynamic_ack_task.cancel()

            if FAST_REPLY_ENABLED:
                nonlocal _last_fast_reply, _end_call_task
                from app.voice.fast_reply_service import classify_fast_intent, pick_fast_reply
                fast_category = classify_fast_intent(transcript)
                if fast_category:
                    # Unambiguous turn (bare goodbye/thanks/greeting) - skip
                    # the RAG+LLM round trip entirely and answer instantly.
                    reply_text = pick_fast_reply(fast_category, last_used=_last_fast_reply)
                    _last_fast_reply = reply_text
                    print(f"[Agent Pipeline] Fast reply ({fast_category}): {reply_text!r}")
                    _save_fast_user_task = asyncio.create_task(
                        asyncio.to_thread(save_message, conversation_id, user_id, "user", transcript)
                    )
                    await _speak_filler_audio(reply_text)
                    await manager.send_json(websocket, {"type": "reply", "text": reply_text})
                    # Wait for the user save before the assistant save so the
                    # two can never land out of order.
                    try:
                        await _save_fast_user_task
                    except Exception:
                        pass
                    await asyncio.to_thread(save_message, conversation_id, user_id, "assistant", reply_text)
                    if fast_category == "goodbye" and _end_call_allowed:
                        from app.telephony.shared import schedule_end_call, END_CALL_GRACE_SECONDS
                        print(f"[Agent Pipeline] Fast goodbye - ending session in {END_CALL_GRACE_SECONDS}s "
                              f"unless the caller speaks again")
                        if _end_call_task and not _end_call_task.done():
                            _end_call_task.cancel()

                        def _mark_end_call():
                            nonlocal _end_call_requested
                            _end_call_requested = True
                        _end_call_task = schedule_end_call(_mark_end_call)
                    session.state = AgentState.LISTENING
                    await manager.send_json(websocket, {"type": "state", "state": "LISTENING"})
                    return

            if DYNAMIC_ACK_ENABLED and not is_text_only:
                _dynamic_ack_task = asyncio.create_task(_cover_turn_start_with_ack())

            t1 = time.time()
            # No eager agent-KB fetch here - when the agent has eligible KB
            # docs, _tool_functions (built in agent_websocket_endpoint)
            # includes a search_knowledge_base tool so the model can pull
            # that content only on turns it decides actually need it,
            # exactly like the phone pipelines (see _execute_kb_search).
            # doc_ids (ad hoc "test with these documents" docs attached to
            # just this browser session, no phone equivalent) still fetch
            # eagerly - a tester explicitly attached them for this session.
            # Same rule as the agent's own KB tool though (get_eligible_kb_
            # documents): attaching documents alone isn't enough - kb_
            # instructions must actually say when to use them, otherwise this
            # was injecting KB content into every single turn (including
            # meeting-booking turns with nothing to do with any document)
            # just because a document happened to be attached (found live
            # 2026-12-04).
            has_eager_kb = bool(doc_ids) and bool((agent_kb_instructions or "").strip())
            gather_tasks = [asyncio.to_thread(get_session_messages, conversation_id)]
            if has_eager_kb:
                gather_tasks.append(asyncio.to_thread(retrieve_user_kb_context, transcript, doc_ids))
            gather_results = await asyncio.gather(*gather_tasks)
            session_history = gather_results[0]
            user_kb_chunks = gather_results[1] if has_eager_kb else []
            _save_user_task = asyncio.create_task(asyncio.to_thread(save_message, conversation_id, user_id, "user", transcript))
            _save_user_task.add_done_callback(lambda t: log_task_exception(t, "Browser agent"))

            rag_context = format_user_kb_context(user_kb_chunks)
            long_term_memory = _memory_cache["summary"]
            print(f"[Agent Pipeline] History: {time.time()-t1:.2f}s, kb_tool={bool(_kb_documents)}, doc_ids={len(doc_ids)}, eager_kb={has_eager_kb}")

            session.state = AgentState.SPEAKING
            session.speaking_started_at = time.time()
            session.barge_in_armed = False
            await manager.send_json(websocket, {"type": "state", "state": "SPEAKING"})

            system_str = build_system_prompt(
                agent_system_prompt, long_term_memory, rag_context, agent_kb_instructions,
                # Only the ad hoc per-session test docs (doc_ids) go through
                # this eager rag_context/has_kb path - the agent's own
                # eligible KB docs are handled by the unconditional fold into
                # agent_system_prompt above (kb_instructions) plus the
                # on-demand search_knowledge_base tool, not here.
                has_kb=has_eager_kb,
            )
            conv_messages = list(session_history) + [{"role": "user", "content": transcript}]

            async def _tts_stream_sentences(sentence_gen):
                """Stream sentences through TTS, appending to full_reply_parts."""
                first = True
                t2 = time.time()
                try:
                    async for sentence in sentence_gen:
                        if session.state != AgentState.SPEAKING:
                            break
                        if first:
                            print(f"[Agent Pipeline] LLM first sentence: {time.time()-t2:.2f}s")
                            _cancel_retrieval_filler()
                            first = False
                        full_reply_parts.append(sentence)
                        if not is_text_only:
                            t_tts = time.time()
                            n = 0
                            async for chunk in wrap_with_ambience(text_to_speech_stream(sentence), ambience_loop):
                                if session.state != AgentState.SPEAKING:
                                    break
                                if n == 0:
                                    print(f"[Agent Pipeline] TTS first chunk: {time.time()-t_tts:.2f}s")
                                n += 1
                                await manager.send_bytes(websocket, chunk)
                        if session.state == AgentState.SPEAKING:
                            await manager.send_json(websocket, {"type": "sentence_end"})
                except asyncio.CancelledError:
                    session.state = AgentState.LISTENING
                    raise

            try:
                if _tool_functions:
                    # ── Tool-call path ──────────────────────────────────────────
                    tools = [build_openai_tool(f) for f in _tool_functions]

                    async def _consume_detect(msgs) -> tuple[str | None, dict, str | None, bool]:
                        """Stream one tool-aware LLM call: plain reply text is
                        spoken sentence by sentence AS IT STREAMS (the old
                        detect_tool_call waited for the whole completion before
                        the first word could be spoken). Returns
                        (tool_name, tool_args, call_id, spoke_text)."""
                        t_name, t_args, t_id = None, {}, None
                        spoke = False

                        async def _sentences():
                            nonlocal t_name, t_args, t_id, spoke
                            async for kind, payload in detect_tool_call_stream(msgs, system_str, tools):
                                if kind == "text":
                                    spoke = True
                                    yield payload
                                else:
                                    t_name, t_args, t_id = payload

                        await _tts_stream_sentences(_sentences())
                        return t_name, t_args, t_id, spoke

                    tool_name, tool_args, call_id, _ = await _consume_detect(conv_messages)
                    if tool_name and call_id:
                        from app.integrations.meeting_tools import MEETING_KINDS, execute_meeting_tool
                        from app.voice.llm_service import tool_steps_to_messages
                        from app.telephony.shared import schedule_end_call, END_CALL_GRACE_SECONDS

                        async def _dispatch_tool(fn: dict | None, args: dict) -> str:
                            nonlocal _retrieval_filler_task, _end_call_task
                            if fn and fn.get("kind") == "internal_end_call":
                                # end_call already said its goodbye as the
                                # spoken text preceding this tool call in the
                                # same turn - just arm the (cancellable)
                                # hangup timer, same as the phone pipelines.
                                _cancel_retrieval_filler()
                                print(f"[Agent Pipeline] end_call tool invoked (reason={(args.get('reason') or '')!r}) - "
                                      f"ending session in {END_CALL_GRACE_SECONDS}s unless the caller speaks again")
                                if _end_call_task and not _end_call_task.done():
                                    _end_call_task.cancel()

                                def _mark_end_call():
                                    nonlocal _end_call_requested
                                    _end_call_requested = True
                                _end_call_task = schedule_end_call(_mark_end_call)
                                return json.dumps({"ending": True})
                            if fn and fn.get("kind") == "internal_kb_search":
                                # Only here does a filler ("let me check that
                                # for you") make sense - started right around
                                # the actual KB lookup, not for meeting/webhook
                                # calls or while the LLM is just thinking.
                                # Cancel any still-running dynamic ack first so
                                # the two never both speak back to back for
                                # one wait.
                                if _dynamic_ack_task and not _dynamic_ack_task.done():
                                    _dynamic_ack_task.cancel()
                                if FILLER_PHRASES_ENABLED:
                                    _retrieval_filler_task = asyncio.create_task(_cover_retrieval_delay())
                                try:
                                    result = await _execute_kb_search(args, transcript)
                                finally:
                                    _cancel_retrieval_filler()
                                print(f"[Agent Pipeline] KB search result: {result[:120]}")
                                return result
                            if fn and fn.get("kind") in MEETING_KINDS:
                                return await execute_meeting_tool(fn, args, agent, user_id, conversation_id)
                            if fn:
                                result = await _execute_webhook(fn, args)
                                print(f"[Agent Pipeline] Webhook result: {result[:120]}")
                                return result
                            return json.dumps({"error": "function not found"})

                        # Up to 3 chained tool calls per user turn - mirrors
                        # app/routers/telephony_twilio.py (see the comment there).
                        executed: list[tuple] = []
                        spoke_after_tools = False
                        while tool_name and len(executed) < 3:
                            print(f"[Agent Pipeline] Tool call: {tool_name}({tool_args})")
                            fn = next((f for f in _tool_functions if f["name"] == tool_name), None)
                            tool_result = await _dispatch_tool(fn, tool_args)
                            executed.append((tool_name, call_id, tool_args, tool_result))
                            tool_name, tool_args, call_id, spoke_after_tools = await _consume_detect(
                                conv_messages + tool_steps_to_messages(executed)
                            )
                        if tool_name or not spoke_after_tools:
                            # Step cap reached or the follow-up detect produced
                            # nothing to say - speak from the last tool result
                            # the proven way.
                            last_name, last_id, last_args, last_result = executed[-1]
                            await _tts_stream_sentences(
                                stream_tool_result_response(
                                    conv_messages + tool_steps_to_messages(executed[:-1]),
                                    system_str, last_name, last_id, last_args, last_result
                                )
                            )
                    # else: the LLM answered directly without calling a tool -
                    # _consume_detect already streamed that reply through TTS.
                else:
                    # ── Normal streaming path (no tools configured) ─────────────
                    await _tts_stream_sentences(
                        generate_response_stream(
                            user_message=transcript,
                            session_history=session_history,
                            rag_context=rag_context,
                            long_term_memory=long_term_memory,
                            system_prompt_override=agent_system_prompt,
                            kb_instructions=agent_kb_instructions,
                        )
                    )
            except asyncio.CancelledError:
                session.state = AgentState.LISTENING
                raise
            finally:
                _cancel_retrieval_filler()

            full_reply = " ".join(full_reply_parts).strip()
            if full_reply:
                await manager.send_json(websocket, {"type": "reply", "text": full_reply})
                _save_assistant_task = asyncio.create_task(asyncio.to_thread(save_message, conversation_id, user_id, "assistant", full_reply))
                _save_assistant_task.add_done_callback(lambda t: log_task_exception(t, "Browser agent"))
            session.message_count += 1

            if session.state == AgentState.SPEAKING:
                await manager.send_json(websocket, {"type": "audio_end"})
                # Back to LISTENING on the normal success path - without this
                # the session state stays SPEAKING forever (nothing else ever
                # resets it here), so every later text_input is silently
                # dropped (it requires state == LISTENING) and real mic audio
                # is never processed into a new turn either. Only the
                # exception handler below used to do this, so the very first
                # successful reply of a session already broke every turn
                # after it (found live 2026-11-27).
                session.state = AgentState.LISTENING
                await manager.send_json(websocket, {"type": "state", "state": "LISTENING"})
            else:
                await manager.send_json(websocket, {"type": "stop_audio"})

            if session.message_count % MEMORY_UPDATE_EVERY == 0:
                _memory_task = asyncio.create_task(_update_agent_memory(user_id, conversation_id))
                _memory_task.add_done_callback(lambda t: log_task_exception(t, "Browser agent"))

        except Exception as e:
            if _retrieval_filler_task and not _retrieval_filler_task.done():
                _retrieval_filler_task.cancel()
            if _dynamic_ack_task and not _dynamic_ack_task.done():
                _dynamic_ack_task.cancel()
            print(f"[Agent WS] Pipeline error: {e}")
            import traceback; traceback.print_exc()
            session.state = AgentState.LISTENING
            await manager.send_json(websocket, {"type": "state", "state": "LISTENING"})

    async def _update_agent_memory(uid: str, conv_id: str):
        try:
            messages = await asyncio.to_thread(get_session_messages, conv_id)
            new_summary = await generate_memory_summary(_memory_cache["summary"], messages)
            await asyncio.to_thread(upsert_user_memory, uid, new_summary)
            _memory_cache["summary"] = new_summary
        except Exception as e:
            print(f"[Agent WS] Memory update failed: {e}")

    async def _analyze_agent_session_sentiment(conv_id: str):
        try:
            from app.voice.sentiment_service import analyze_sentiment
            from app.conversations.conversation_repo import update_conversation_sentiment
            messages = await asyncio.to_thread(get_session_messages, conv_id)
            if not messages:
                return
            lines = []
            for m in messages:
                role = "User" if m.get("role") == "user" else "Assistant"
                lines.append(f"{role}: {m.get('content', '')}")
            result = await analyze_sentiment("\n".join(lines))
            await asyncio.to_thread(update_conversation_sentiment, conv_id, result)
        except Exception as e:
            print(f"[Agent Sentiment] Failed for {conv_id}: {e}")

    if _realtime_active:
        _ws_failure_reason = await _run_realtime_agent_session(
            websocket, manager, session, agent, agent_id, user_id,
            conversation_id, doc_ids, _tool_functions,
        )
        manager.remove_session(session)
        loop = asyncio.get_event_loop()
        if loop.is_running():
            loop.create_task(_update_agent_memory(user_id, conversation_id))
            loop.create_task(_analyze_agent_session_sentiment(conversation_id))
            loop.create_task(asyncio.to_thread(
                set_call_status, conversation_id,
                "failed" if _ws_failure_reason else "completed", _ws_failure_reason,
            ))
            loop.create_task(asyncio.to_thread(set_call_duration_and_cost, conversation_id))
        return

    speech_buffer: list[bytes] = []
    silence_chunks = 0
    speech_chunks = 0
    _turn_extensions_used = 0  # how many times the heuristic has already extended this utterance's wait
    sample_rate = 16000
    _dg_stream: StreamingTranscriber | None = None
    _ws_failure_reason: str | None = None  # set on genuine errors, surfaced in Call Analytics

    try:
        while True:
            data = await websocket.receive()

            # Only honor a pending end_call while idle (mirrors
            # app/routers/telephony_twilio.py) - belt-and-suspenders
            # alongside the speech-started cancellation below, in case the
            # grace period elapsed in the same instant a new turn started.
            if _end_call_requested and session.state == AgentState.LISTENING:
                print("[Agent WS] Ending session - end_call tool requested hangup")
                break

            if "bytes" in data and data["bytes"]:
                audio_bytes = data["bytes"]

                if session.state == AgentState.SPEAKING:
                    if not session.barge_in_armed:
                        continue
                    has_speech = await detect_speech(audio_bytes, session.barge_in_sensitivity)
                    if has_speech:
                        session.state = AgentState.LISTENING
                        session.barge_in_armed = False
                        await manager.send_json(websocket, {"type": "stop_audio"})
                        await manager.send_json(websocket, {"type": "state", "state": "LISTENING"})
                        speech_buffer.clear()
                        speech_buffer.append(audio_bytes)
                        silence_chunks = 0
                        speech_chunks = 1
                        _turn_extensions_used = 0
                    continue

                if session.state == AgentState.PROCESSING:
                    continue

                if session.state == AgentState.LISTENING:
                    has_speech = await detect_speech(audio_bytes, session.sensitivity)
                    if has_speech:
                        speech_buffer.append(audio_bytes)
                        speech_chunks += 1
                        silence_chunks = 0
                        if speech_chunks == 1:
                            if _end_call_task and not _end_call_task.done():
                                # Real speech just started - clear proof the
                                # session isn't actually over, so cancel the
                                # pending end_call hangup outright rather
                                # than let it fire underneath this new turn.
                                print("[Agent WS] Caller started speaking - cancelling pending end_call hangup")
                                _end_call_task.cancel()
                                _end_call_task = None
                            await manager.send_json(websocket, {"type": "state", "state": "PROCESSING"})
                            _dg_stream = get_streaming_transcriber()
                            try:
                                await _dg_stream.start()
                                await _dg_stream.send(audio_bytes)
                            except Exception as e:
                                print(f"[Agent Deepgram] Stream failed: {e}")
                                _dg_stream = None
                        elif _dg_stream:
                            await _dg_stream.send(audio_bytes)
                    else:
                        if speech_chunks > 0:
                            silence_chunks += 1
                            speech_buffer.append(audio_bytes)
                            if _dg_stream:
                                await _dg_stream.send(audio_bytes)
                            # See the matching comment in websocket_endpoint above -
                            # same extension heuristic, same telephony parity goal.
                            required_silence = VAD_SILENCE_LIMIT * (1 + _turn_extensions_used)
                            if silence_chunks >= required_silence:
                                if (TURN_HEURISTIC_ENABLED
                                        and _turn_extensions_used < TURN_HEURISTIC_MAX_EXTENSIONS
                                        and _dg_stream and await check_turn_unfinished(_dg_stream.get_last_partial(), TURN_DETECTION_METHOD)):
                                    _turn_extensions_used += 1
                                    continue

                                if speech_chunks >= VAD_MIN_SPEECH:
                                    trimmed = speech_buffer[:speech_chunks + 1]
                                    full_audio = b"".join(trimmed)
                                    session.state = AgentState.PROCESSING
                                    _pipeline_task = asyncio.create_task(run_agent_pipeline(full_audio, sample_rate, dg_stream=_dg_stream))
                                    _pipeline_task.add_done_callback(lambda t: log_task_exception(t, "Browser agent"))
                                    _dg_stream = None
                                else:
                                    if _dg_stream:
                                        _finish_task = asyncio.create_task(_dg_stream.finish())
                                        _finish_task.add_done_callback(lambda t: log_task_exception(t, "Browser agent"))
                                        _dg_stream = None
                                    session.state = AgentState.LISTENING
                                    await manager.send_json(websocket, {"type": "state", "state": "LISTENING"})
                                speech_buffer.clear()
                                silence_chunks = 0
                                speech_chunks = 0
                                _turn_extensions_used = 0

            elif "text" in data and data["text"]:
                try:
                    msg = json.loads(data["text"])
                    msg_type = msg.get("type")
                    if msg_type == "set_sensitivity":
                        session.sensitivity = float(msg.get("value", 0.5))
                    elif msg_type == "set_barge_in_sensitivity":
                        session.barge_in_sensitivity = float(msg.get("value", agent_sensitivity))
                    elif msg_type == "set_rag_scope":
                        scope = msg.get("scope", "both")
                        if scope == "both":
                            _rag_scopes[:] = ["personal", "global"]
                        elif scope in ("personal", "global"):
                            _rag_scopes[:] = [scope]
                        print(f"[Agent WS] RAG scope updated: {_rag_scopes}")
                    elif msg_type == "sample_rate":
                        sample_rate = int(msg.get("value", 16000))
                    elif msg_type == "playback_started":
                        session.barge_in_armed = True
                    elif msg_type == "playback_ended":
                        session.barge_in_armed = False
                        if session.state == AgentState.SPEAKING:
                            session.state = AgentState.LISTENING
                            await manager.send_json(websocket, {"type": "state", "state": "LISTENING"})
                    elif msg_type == "text_input":
                        text = msg.get("text", "").strip()
                        if text and session.state == AgentState.LISTENING:
                            session.state = AgentState.PROCESSING
                            await manager.send_json(websocket, {"type": "state", "state": "PROCESSING"})
                            await manager.send_json(websocket, {"type": "transcript", "text": text})
                            _text_pipeline_task = asyncio.create_task(run_agent_pipeline(b"", sample_rate, transcript_override=text))
                            _text_pipeline_task.add_done_callback(lambda t: log_task_exception(t, "Browser agent"))
                except json.JSONDecodeError:
                    pass

    except (WebSocketDisconnect, ConnectionResetError):
        pass
    except RuntimeError as e:
        if "disconnect message" not in str(e):
            print(f"[Agent WS] Error: {e}")
            import traceback; traceback.print_exc()
            _ws_failure_reason = str(e)[:500]
    except Exception as e:
        print(f"[Agent WS] Error: {e}")
        import traceback; traceback.print_exc()
        _ws_failure_reason = str(e)[:500]
    finally:
        if _end_call_task and not _end_call_task.done():
            _end_call_task.cancel()
        manager.remove_session(session)
        loop = asyncio.get_event_loop()
        if loop.is_running():
            loop.create_task(_update_agent_memory(user_id, conversation_id))
            loop.create_task(_analyze_agent_session_sentiment(conversation_id))
            loop.create_task(asyncio.to_thread(
                set_call_status, conversation_id,
                "failed" if _ws_failure_reason else "completed", _ws_failure_reason,
            ))
            loop.create_task(asyncio.to_thread(set_call_duration_and_cost, conversation_id))
