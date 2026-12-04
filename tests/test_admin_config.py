"""
Tests for admin-portal exposure of model/deployment names and call retry
settings that previously lived only in env vars / config.yaml, invisible to
and unchangeable from the admin portal (app/admin/admin_config_service.py,
app/routers/admin.py). Also covers the specific bug this was fixing: Azure's
chat deployment (the real primary model when Azure OpenAI is configured,
per this repo's Azure-first convention) was read straight from the
AZURE_OPENAI_DEPLOYMENT env var in app/voice/llm_service.py, so changing
"Model name" in the Providers tab silently had no effect on production calls.
"""
import pytest
from unittest.mock import AsyncMock, MagicMock

pytestmark = pytest.mark.asyncio

from tests.conftest import make_token

ADMIN_EMAIL = "katochaneesh@gmail.com"

NEW_MODEL_KEYS = [
    "azure_openai_deployment", "azure_openai_embedding_deployment", "azure_openai_transcribe_deployment",
    "stt_model", "tts_elevenlabs_model_id", "azure_speech_voice", "realtime_model",
]
NEW_RETRY_KEYS = ["call_retry_interval_minutes", "call_retry_max_attempts"]
TURN_HEURISTIC_KEY = "turn_heuristic_enabled"


def admin_token() -> str:
    import time, jwt, os
    secret = os.environ["SUPABASE_JWT_SECRET"]
    now = int(time.time())
    payload = {"sub": "admin-user-id", "email": ADMIN_EMAIL, "role": "authenticated", "iat": now, "exp": now + 3600}
    return jwt.encode(payload, secret, algorithm="HS256")


def _admin_auth():
    return {"Authorization": f"Bearer {admin_token()}"}


def _user_auth():
    return {"Authorization": f"Bearer {make_token()}"}


@pytest.fixture
async def client():
    from httpx import AsyncClient, ASGITransport
    from app.main import app
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac


# ── admin_config_service: DEFAULTS / get / save ─────────────────────────────

class TestAdminConfigDefaults:
    def test_new_model_keys_default_to_empty_string(self):
        """Empty = "use the env/config.yaml default", same convention as the
        pre-existing tts_elevenlabs_voice_id key - nothing changes in
        production until an admin explicitly sets one of these."""
        from app.admin.admin_config_service import DEFAULTS
        for key in NEW_MODEL_KEYS:
            assert DEFAULTS[key] == ""

    def test_new_retry_keys_default_to_3_and_5(self):
        from app.admin.admin_config_service import DEFAULTS
        assert DEFAULTS["call_retry_interval_minutes"] == "3"
        assert DEFAULTS["call_retry_max_attempts"] == "5"

    def test_turn_heuristic_enabled_defaults_to_true(self):
        """Nothing changes in production for an existing deployment until an
        admin explicitly turns it off - matches today's hardcoded-True
        behavior (app/core/config.py's TURN_HEURISTIC_ENABLED)."""
        from app.admin.admin_config_service import DEFAULTS
        assert DEFAULTS[TURN_HEURISTIC_KEY] == "true"

    def test_get_all_falls_back_to_defaults_on_db_error(self, mocker):
        mocker.patch("app.admin.admin_config_service.get_supabase", side_effect=RuntimeError("db down"))
        import app.admin.admin_config_service as acs
        acs._cache = {}
        acs._cache_time = 0.0
        cfg = acs.get_all()
        for key in NEW_MODEL_KEYS + NEW_RETRY_KEYS:
            assert key in cfg

    def test_save_updates_cache_immediately(self, mocker):
        mock_db = MagicMock()
        mocker.patch("app.admin.admin_config_service.get_supabase", return_value=mock_db)
        import app.admin.admin_config_service as acs
        acs._cache = dict(acs.DEFAULTS)
        acs._cache_time = __import__("time").monotonic()

        acs.save({"azure_openai_deployment": "gpt-4.1"})

        assert acs.get("azure_openai_deployment") == "gpt-4.1"


# ── PUT /api/admin/config whitelist ─────────────────────────────────────────

class TestAdminConfigRoute:
    async def test_put_accepts_new_model_and_retry_keys(self, client, mocker):
        mock_save = mocker.patch("app.admin.admin_config_service.save")
        mocker.patch("app.admin.admin_config_service.get_all", return_value={"ok": True})
        body = {k: "custom-value" for k in NEW_MODEL_KEYS}
        body.update({"call_retry_interval_minutes": "7", "call_retry_max_attempts": "3"})

        resp = await client.put("/api/admin/config", headers=_admin_auth(), json=body)

        assert resp.status_code == 200
        saved = mock_save.call_args.args[0]
        for key in NEW_MODEL_KEYS + NEW_RETRY_KEYS:
            assert key in saved

    async def test_put_rejects_unknown_key(self, client, mocker):
        mocker.patch("app.admin.admin_config_service.save")
        mocker.patch("app.admin.admin_config_service.get_all", return_value={})

        resp = await client.put("/api/admin/config", headers=_admin_auth(), json={"not_a_real_key": "x"})

        assert resp.status_code == 400

    async def test_put_requires_admin(self, client):
        resp = await client.put("/api/admin/config", headers=_user_auth(), json={"llm_model": "gpt-4o"})
        assert resp.status_code == 403

    async def test_put_accepts_turn_heuristic_enabled(self, client, mocker):
        mock_save = mocker.patch("app.admin.admin_config_service.save")
        mocker.patch("app.admin.admin_config_service.get_all", return_value={"ok": True})

        resp = await client.put("/api/admin/config", headers=_admin_auth(),
                                 json={TURN_HEURISTIC_KEY: "false"})

        assert resp.status_code == 200
        assert mock_save.call_args.args[0][TURN_HEURISTIC_KEY] == "false"


# ── GET/PUT /api/admin/turn-heuristics ──────────────────────────────────────

class TestTurnHeuristicsRoute:
    """The admin panel's display of what the phone-call turn-taking heuristic
    actually looks for (app/voice/turn_heuristics.py) - the built-in
    defaults unless an admin has saved an override - and the PUT that lets
    an admin add to or edit those lists without a redeploy."""

    def _no_real_db(self, mocker):
        # Keeps these tests from making a real Supabase call with the fake
        # creds conftest sets - get_all() catches the error and falls back
        # to DEFAULTS, same as production would on a transient DB hiccup.
        mocker.patch("app.admin.admin_config_service.get_supabase", side_effect=RuntimeError("no db in tests"))
        import app.admin.admin_config_service as acs
        acs._cache = {}
        acs._cache_time = 0.0
        return acs

    async def test_returns_the_real_word_lists(self, client, mocker):
        self._no_real_db(mocker)
        from app.voice.turn_heuristics import FILLER_WORDS, CONNECTOR_PHRASES, NUMBER_WORDS

        resp = await client.get("/api/admin/turn-heuristics", headers=_admin_auth())

        assert resp.status_code == 200
        body = resp.json()
        assert set(body["filler_words"]) == FILLER_WORDS
        assert set(body["connector_phrases"]) == set(CONNECTOR_PHRASES)
        assert set(body["number_words"]) == NUMBER_WORDS
        assert body["filler_words"] == sorted(body["filler_words"])

    async def test_requires_admin(self, client):
        resp = await client.get("/api/admin/turn-heuristics", headers=_user_auth())
        assert resp.status_code == 403

    async def test_put_saves_admin_override_and_returns_it(self, client, mocker):
        acs = self._no_real_db(mocker)
        mock_save = mocker.patch("app.admin.admin_config_service.save",
                                  side_effect=lambda updates: acs._cache.update(updates))

        resp = await client.put("/api/admin/turn-heuristics", headers=_admin_auth(),
                                 json={"filler_words": ["um", "Uh", "er", ""]})

        assert resp.status_code == 200
        assert mock_save.call_args.args[0] == {"turn_heuristic_filler_words": "um,uh,er"}
        assert resp.json()["filler_words"] == ["er", "uh", "um"]

    async def test_put_only_touches_the_fields_given(self, client, mocker):
        acs = self._no_real_db(mocker)
        mock_save = mocker.patch("app.admin.admin_config_service.save",
                                  side_effect=lambda updates: acs._cache.update(updates))

        await client.put("/api/admin/turn-heuristics", headers=_admin_auth(),
                          json={"connector_phrases": ["one moment"]})

        assert list(mock_save.call_args.args[0].keys()) == ["turn_heuristic_connector_phrases"]

    async def test_put_rejects_non_list_field(self, client):
        resp = await client.put("/api/admin/turn-heuristics", headers=_admin_auth(),
                                 json={"filler_words": "um"})
        assert resp.status_code == 400

    async def test_put_rejects_empty_body(self, client):
        resp = await client.put("/api/admin/turn-heuristics", headers=_admin_auth(), json={})
        assert resp.status_code == 400

    async def test_put_requires_admin(self, client):
        resp = await client.put("/api/admin/turn-heuristics", headers=_user_auth(), json={"filler_words": ["um"]})
        assert resp.status_code == 403


# ── The actual bug: Azure deployment override must reach llm_service ───────

class TestAzureDeploymentOverride:
    def test_augment_with_azure_uses_admin_override_over_env_default(self, mocker):
        from app.voice import llm_service

        mock_azure_client = MagicMock()
        mocker.patch.object(llm_service, "_get_azure_openai", return_value=mock_azure_client)
        mocker.patch(
            "app.admin.admin_config_service.get",
            side_effect=lambda k: "gpt-4.1-admin-override" if k == "azure_openai_deployment" else "",
        )

        chain = llm_service._augment_with_azure(MagicMock(), "openai", "gpt-4o-mini")

        azure_entry = next(c for c in chain if c[1] == "azure_openai")
        assert azure_entry[2] == "gpt-4.1-admin-override"

    def test_augment_with_azure_falls_back_to_env_default_when_unset(self, mocker):
        from app.voice import llm_service

        mock_azure_client = MagicMock()
        mocker.patch.object(llm_service, "_get_azure_openai", return_value=mock_azure_client)
        mocker.patch("app.admin.admin_config_service.get", return_value="")

        chain = llm_service._augment_with_azure(MagicMock(), "openai", "gpt-4o-mini")

        azure_entry = next(c for c in chain if c[1] == "azure_openai")
        assert azure_entry[2] == llm_service.AZURE_OPENAI_DEPLOYMENT

    def test_augment_with_azure_untouched_for_non_openai_providers(self, mocker):
        """groq/anthropic/ollama bypass Azure entirely - no admin_config
        lookup should even happen for them."""
        from app.voice import llm_service

        mock_get_config = mocker.patch("app.admin.admin_config_service.get")
        client = MagicMock()

        chain = llm_service._augment_with_azure(client, "groq", "llama-3.1-70b")

        assert chain == [(client, "groq", "llama-3.1-70b")]
        mock_get_config.assert_not_called()


# ── vad_provider: admin-selectable VAD backend (Silero vs. TEN VAD) ────────

class TestVadProviderConfig:
    def test_defaults_to_silero(self):
        from app.admin.admin_config_service import DEFAULTS
        assert DEFAULTS["vad_provider"] == "silero"

    async def test_put_accepts_vad_provider(self, client, mocker):
        mock_save = mocker.patch("app.admin.admin_config_service.save")
        mocker.patch("app.admin.admin_config_service.get_all", return_value={"ok": True})

        resp = await client.put("/api/admin/config", headers=_admin_auth(), json={"vad_provider": "ten"})

        assert resp.status_code == 200
        assert mock_save.call_args.args[0]["vad_provider"] == "ten"

    async def test_status_reports_active_vad_provider(self, client, mocker):
        mocker.patch("app.admin.admin_config_service.get_all", return_value={
            "voice_pipeline": "cascade", "stt_provider": "deepgram", "tts_provider": "elevenlabs",
            "llm_provider": "openai", "llm_model": "gpt-4o-mini", "vad_provider": "ten",
        })

        resp = await client.get("/api/admin/status", headers=_admin_auth())

        assert resp.status_code == 200
        assert resp.json()["active_pipeline"]["vad"] == "ten"
