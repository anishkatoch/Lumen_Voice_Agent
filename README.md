---
title: Lumen Voice Agent
emoji: 🎙️
colorFrom: blue
colorTo: purple
sdk: docker
sdk_version: latest
app_port: 8004
pinned: false
---

Check out the configuration reference at https://huggingface.co/docs/hub/spaces-config-reference

# Lumen Voice Agent

A multi-agent voice AI platform. Create any number of custom agents (support, sales, HR screening, meeting scheduling, or any voice workflow) and talk to them over the browser, or connect a real phone number via Twilio or Plivo for inbound and outbound calls. Each agent gets its own prompt, knowledge base, tools (knowledge-base search, meeting booking, HR interview questions, call-ending), voice, and pipeline settings. An admin panel controls the LLM/STT/TTS/VAD providers, turn-taking behavior, and per-deployment defaults live, with no redeploy.

---

## Architecture — end to end

```
Caller
  │
  ├── Browser  ───────── WebSocket  /ws/{token}  (raw PCM, 16 kHz mono int16)
  ├── Twilio   ───────── Media Streams WebSocket  /twilio/stream
  └── Plivo    ───────── Media Streams WebSocket  /plivo/stream
       │
       ▼
  VAD  (Silero neural VAD, or TEN VAD — admin-selectable)
       │
  "is this turn actually over?"  — silence timing, plus an admin-selectable
  turn-detection method: keyword heuristic (default), semantic (LLM-based),
  or the LiveKit turn-detector model
       │
       ▼
  STT  — Deepgram streaming (default), or Inventiv Frontier "Breaking Silence"
       │
       ▼
  search_knowledge_base tool (RAG)  — on-demand pgvector lookup, only when the
  agent's own kb_instructions say to use it, not run on every turn
       │
       ▼
  LLM  — Azure OpenAI first, plain OpenAI fallback (also selectable: Groq,
  Anthropic, Ollama, or a custom key/base_url); tool-calling is streamed
  sentence-by-sentence so TTS can start before the full reply is ready
       │
       ▼
  TTS  — ElevenLabs (default), OpenAI TTS, or Azure AI Speech — plus an
  optional per-agent background ambience track mixed under the voice
       │
       ▼
  Audio streamed back to the caller over the same channel it came in on
```

A separate **OpenAI Realtime** pipeline (`app/voice/realtime_service.py`) bridges the browser/Twilio/Plivo audio directly to OpenAI's Realtime API instead of running the cascade above — selectable per deployment from the admin panel alongside "Cascade" and "OpenAI Classic".

### Barge-in
While an agent is speaking, incoming audio is still monitored by VAD. On sustained real speech (debounced — a single spurious spike won't trigger it) the in-flight TTS/LLM task is cancelled, any already-buffered audio is flushed on the client side, and the triggering speech becomes the start of the new turn instead of being discarded.

### Turn-taking
Silence timing is the baseline signal. On top of it, one of three admin-selectable methods decides whether a pause is a real end-of-turn or the caller trailing off mid-thought: a keyword/connector-word heuristic (the default, with admin-editable word lists), an LLM-based semantic check, or the LiveKit open-source turn-detector model running in-process.

### Multi-agent
Agents are rows in a table, not code. Each has its own system prompt, first message, selected knowledge-base documents + `kb_instructions`, tools (knowledge base search, meeting booking/cancel/reschedule, HR interview/campaign questions, `end_call`), filler-phrase list, voice/ambience settings, and smart-response behavior. Built-in starter agents (a general assistant, an HR screening agent, a meeting-scheduling assistant) are seeded for every user and are fully editable/duplicable.

### Telephony (Twilio / Plivo)
Either provider can be connected per user from the console (account SID/auth token, or Plivo equivalent), with webhooks auto-configured on save. Supports inbound calls to a purchased number, scheduled outbound HR interviews and call campaigns, and SMS-based email capture. A background reconciliation sweep resolves any call stuck mid-state if the provider's own status callback never arrives.

### Knowledge base (RAG)
Documents (Markdown, PDF, DOCX, more via `docling`) are uploaded per agent or per user, chunked, embedded (OpenAI or Azure OpenAI embeddings), and stored in Supabase with a pgvector column. `match_documents()` does cosine-similarity search at query time, called on demand through the `search_knowledge_base` tool rather than on every turn.

### Meeting booking
An agent with Google Calendar connected (OAuth, per user) can check real availability, book, reschedule, or cancel meetings on the owner's calendar through `check_availability` / `book_meeting` / `reschedule_meeting` / `cancel_meeting` tools — never inventing times, and confirming email addresses by spelling them back slowly.

### HR recruiting
Candidates, interview questions, and scheduled/retried outbound calls, plus call campaigns that dial a list of candidates with a configurable concurrency slot. Call Analytics records duration, outcome, cost estimate, and per-question answers for every call.

### Long-term memory
Every few messages, a cheap LLM call summarizes the conversation and upserts a `user_memory` row per user, injected into future system prompts — browser-side only; phone calls never load the account owner's personal memory, to avoid leaking it to callers.

### Admin panel
Lets an admin pick the active LLM/STT/TTS/VAD/turn-detection providers and models, manage ElevenLabs voices, tune VAD and turn-taking sensitivity, toggle filler phrases / dynamic acknowledgments / fast replies, set the Deepgram recognition language, and review user-submitted feedback — all live, without a redeploy.

---

## Known issues & fixes

Every real bug found and fixed in this codebase — problem, root cause, and fix — is logged as it happens:

- [`problems/backend_problems.md`](problems/backend_problems.md)
- [`problems/frontend_problems.md`](problems/frontend_problems.md)

Check these before re-investigating something that looks familiar, and add an entry here for any new bug found and fixed, not just new features.

---

## Tech stack

| Layer | Service / Library |
|---|---|
| API framework | FastAPI + uvicorn |
| Auth | Supabase Auth (JWT HS256 / ES256), plus guest and social auth |
| Database | Supabase (PostgreSQL + pgvector) |
| Telephony | Twilio, Plivo (Media Streams, raw TwiML/XML + REST, no SDK) |
| STT | Deepgram (streaming), Inventiv Frontier "Breaking Silence" |
| LLM | Azure OpenAI (primary) / OpenAI (fallback), Groq, Anthropic, Ollama, or custom |
| TTS | ElevenLabs, OpenAI TTS, Azure AI Speech |
| Realtime | OpenAI Realtime API (bridged alternate pipeline) |
| VAD | Silero neural VAD (torch hub), TEN VAD |
| Turn detection | Keyword heuristic, LLM-based semantic check, LiveKit turn-detector model |
| Embeddings | OpenAI / Azure OpenAI `text-embedding-3-small` |
| Calendar | Google Calendar API (OAuth per user) |
| Doc parsing | `pymupdf`, `python-docx`, `docling` |
| Package manager | uv |
| DB migrations | Alembic |
| Frontend | Next.js (static export, served by FastAPI) |

---

## Project structure

```
lumen_agent_backend/
├── app/
│   ├── main.py                 # FastAPI app factory, startup prewarm, router registration, static frontend
│   ├── core/                   # config.py (.env + config.yaml), database.py (Supabase client), embeddings.py
│   ├── auth/                   # signup/signin/OTP/guest/social-auth logic
│   ├── agents/                 # agent CRUD, default seeded agents, RAG retrieval, document repo
│   ├── conversations/          # conversation + message repos, sentiment, long-term memory
│   ├── kb/, user_kb/           # knowledge-base access/permission logic
│   ├── telephony/              # shared call-setup logic; twilio/ and plivo/ provider subpackages
│   ├── voice/                  # STT/TTS/LLM/VAD services, turn heuristics, realtime bridge, ambience
│   ├── integrations/           # Google Calendar + meeting-booking tools
│   ├── hr_campaigns/           # HR interviews, call campaigns, scheduler, reconciliation sweep
│   ├── admin/                  # admin_config_service.py — live-editable config with DEFAULTS fallback
│   ├── feedback/                # user-submitted issue reports
│   └── routers/                 # one APIRouter per domain, included from main.py
├── migrations/versions/        # Alembic migrations (schema source of truth)
├── frontend/app/                # Next.js pages: agents console, admin, auth, signin/signup, forgot-password, privacy/terms
├── tests/                       # pytest suite (unit + WebSocket/webhook integration tests)
├── scripts/                     # one-off/manual scripts (call simulation, asset generation, model download)
├── problems/                    # backend_problems.md / frontend_problems.md — bug + fix log
├── config.yaml                  # non-secret tunables (VAD, LLM, STT, TTS, CORS, sessions...)
├── .env / .env.example          # secrets — .env is gitignored, .env.example documents every var
└── Dockerfile                   # multi-stage: builds the Next.js frontend, then the FastAPI image
```

---

## Configuration

### What goes in `.env` (secrets)

| Variable | Required? | Where to find it |
|---|---|---|
| `DATABASE_URL` | Yes | Supabase → Project Settings → Database → URI (session/direct connection, for Alembic) |
| `SUPABASE_URL` | Yes | Supabase → Project Settings → API → Project URL |
| `SUPABASE_ANON_KEY` | Yes | Supabase → Project Settings → API → anon key |
| `SUPABASE_SERVICE_ROLE_KEY` | Yes | Supabase → Project Settings → API → service_role key |
| `SUPABASE_JWT_SECRET` | Yes | Supabase → Project Settings → API → JWT Secret |
| `OPENAI_API_KEY` | Yes (fallback) | platform.openai.com → API keys |
| `AZURE_OPENAI_API_KEY` / `_ENDPOINT` / `_DEPLOYMENT` / `_EMBEDDING_DEPLOYMENT` / `_TRANSCRIBE_DEPLOYMENT` | Optional | Azure Portal → your Azure OpenAI resource → Keys and Endpoint (primary LLM/embeddings path; falls back to plain OpenAI if unset) |
| `AZURE_SPEECH_KEY` / `AZURE_SPEECH_REGION` / `AZURE_SPEECH_VOICE` | Optional | A **different** Azure resource (Cognitive Services Speech) — TTS for the "OpenAI Classic" pipeline |
| `DEEPGRAM_API_KEY` | Yes | console.deepgram.com → API keys |
| `ELEVENLABS_API_KEY` / `ELEVENLABS_VOICE_ID` | Yes / Optional | elevenlabs.io → Profile → API key |
| `FRONTIER_API_KEY` | Optional | Inventiv Frontier — alternate STT/TTS provider pair, selectable in the admin panel |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` / `GOOGLE_OAUTH_REDIRECT_URI` / `INTEGRATION_TOKEN_KEY` | Optional | Google Cloud Console OAuth client — enables meeting booking; leave blank to disable |
| `WEBHOOK_SECRET` | Optional | Any string — shared secret for the Supabase document-ingestion webhook |

Twilio and Plivo credentials are **not** environment variables — they're saved per user from the console's Integrations settings and stored in the database, since each user connects their own account/number.

### What goes in `config.yaml` (tunables, safe to commit)

Non-secret defaults: VAD sensitivity and thresholds (Silero and TEN VAD), LLM model/timeout/fallback, STT model/language, TTS model, CORS origins, storage bucket name, RAG top-k. Most of these are also overridable live from the admin panel; `config.yaml` sets the fallback when no admin override is saved.

---

## Local setup (one-time)

**Requirements:** Python 3.11+, [uv](https://docs.astral.sh/uv/getting-started/installation/), Node.js 18+ (for the frontend)

```bash
# 1. Clone
git clone <repo-url>
cd lumen_agent_backend

# 2. Copy and fill secrets
cp .env.example .env
# Open .env and fill in at least: DATABASE_URL, SUPABASE_*, OPENAI_API_KEY, DEEPGRAM_API_KEY, ELEVENLABS_API_KEY

# 3. Run database migrations
uv run alembic upgrade head

# 4. Build the frontend (served by FastAPI as static files)
cd frontend && npm install && npm run build && cd ..

# 5. Run the backend
uv run uvicorn app.main:app --host 0.0.0.0 --port 8004 --reload
```

`uv run` creates a virtual environment and installs dependencies from `uv.lock` automatically. Always open the app as `http://localhost:8004` in the browser, not `http://0.0.0.0:8004` — the microphone API requires a secure or localhost origin.

---

## Deploying

The `Dockerfile` is multi-stage: it builds the Next.js frontend (`output: "export"`) in a Node stage, then copies the static export into the Python/FastAPI runtime image, which serves both the API and the frontend from one container on port 8004. A GitHub Actions workflow (`.github/workflows/publish.yml`) runs the test suite and then syncs `main` to the project's Hugging Face Space, pushing any binary assets (e.g. ambience `.wav` files) through Git LFS since Spaces rejects raw binary blobs.

```bash
docker build -t lumen-agent-backend .
docker run -d -p 8004:8004 --env-file .env lumen-agent-backend
```

Secrets must be present on whatever actually runs the container (Docker `--env-file`/`-e`, ECS task definition env vars, or Hugging Face Space secrets) — `.env` is gitignored and never baked into the image.

---

## Database migrations (Alembic)

`DATABASE_URL` must point directly at PostgreSQL (not the Supabase REST API).

```bash
# Apply all pending migrations (run this on every deploy)
uv run alembic upgrade head

# Create a new migration after editing a model
uv run alembic revision --autogenerate -m "describe your change"
uv run alembic upgrade head

# Roll back one migration
uv run alembic downgrade -1

# See migration history / current state
uv run alembic history
uv run alembic current
```

---

## API reference

The full, always-current list of routes is in FastAPI's generated docs at `/docs` (Swagger UI) once the server is running. Routes are grouped by domain router, each tagged accordingly:

| Tag | Router file | Covers |
|---|---|---|
| `auth` | `app/routers/auth.py` | `/auth/signup`, `/auth/signin`, `/auth/guest`, `/auth/refresh`, `/auth/signout`, OTP signup/forgot-password, `/api/me` |
| `agents` | `app/routers/agents.py` | `/api/agents` CRUD, duplicate, documents, custom functions, ambience upload/preview |
| `conversations` | `app/routers/conversations.py` | `/api/conversations`, messages, Q&A |
| `kb`, `kb:user` | `app/routers/kb.py`, `user_kb.py` | Knowledge-base permission/access, per-user documents |
| `telephony:twilio`, `telephony:plivo` | `app/routers/telephony_twilio.py`, `telephony_plivo.py` | Voice webhooks, Media Streams WebSocket, number/settings management |
| `hr` | `app/routers/hr_campaigns.py` | Candidates, interviews, call campaigns, call analytics |
| `integrations` | `app/routers/integrations.py` | Google Calendar connect/callback/status |
| `admin` | `app/routers/admin.py` | Live provider/VAD/turn-detection config, voices, turn-heuristic word lists, feedback review |
| `feedback` | `app/routers/feedback.py` | `/api/feedback`, `/api/feedback/mine` |
| `ingest` | `app/routers/ingest.py` | `/api/ingest-all`, `/api/ingest-all-dev` (no auth, dev only), Supabase Storage webhook |
| `health` | `app/routers/health.py` | `/api/health`, `/api/status` |
| `voice:websocket` | `app/routers/websockets.py` | `/ws/{token}` — the browser voice/chat pipeline |

### WebSocket — browser pipeline

```
ws://host:8004/ws/{supabase_jwt_token}
```

**Client → Server (binary):** raw PCM audio, 16 kHz, mono, int16, 100ms chunks

**Client → Server (JSON):**
```json
{ "type": "sample_rate", "value": 16000 }
{ "type": "set_sensitivity", "value": 0.3 }
{ "type": "playback_started" }
{ "type": "playback_ended" }
{ "type": "text_input", "text": "typed message from the test dock's chat mode" }
```

**Server → Client (JSON):**
```json
{ "type": "ready", "conversation_id": "uuid" }
{ "type": "state", "state": "LISTENING" | "PROCESSING" | "SPEAKING" }
{ "type": "transcript", "text": "what the user said" }
{ "type": "reply", "text": "what the agent replied" }
{ "type": "sentence_end" }
{ "type": "audio_end" }
{ "type": "stop_audio" }
```

**Server → Client (binary):** PCM 16 kHz audio chunks, streamed per-sentence as they're synthesized

Twilio and Plivo calls use each provider's own Media Streams WebSocket contract (`/twilio/stream`, `/plivo/stream`) instead of this one — see `app/telephony/shared.py` and the provider-specific routers for that protocol.

---

## Running the tests

```bash
uv run pytest
cd frontend && npm test
```

CI (`.github/workflows/publish.yml`) runs both suites on every push before syncing to the Hugging Face Space.
