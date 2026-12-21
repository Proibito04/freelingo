"""Exercise plan sign-in, user isolation and the installed SDK without a network."""

import asyncio
import base64
import hashlib
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlsplit

import httpx
import httpx2
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import settings
from app.core.deps import get_redis
from app.main import app
from app.models.chatgpt import ChatGPTConnection
from app.services import chatgpt
from app.services import chatgpt_oauth as oauth
from app.services import llm_adapter as llm
from app.utils import db
from tests.exercise_redis import GenerationRedis
from tests.test_openai_responses import (
    MESSAGES,
    TOOL,
    Answer,
    ResponsesHTTP,
    events,
    function_call,
    reasoning,
    save_memory,
)


@pytest.fixture
def provider(monkeypatch, test_engine):
    monkeypatch.setattr(settings, "LLM_PROVIDER", "chatgpt")
    monkeypatch.setattr(settings, "CHATGPT_MODEL", "auto")
    monkeypatch.setattr(
        db, "AsyncSessionLocal", async_sessionmaker(test_engine, expire_on_commit=False)
    )
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
    state = SimpleNamespace(
        claims={},
        scope=oauth.SCOPES,
        calls=[],
        exchange_error=None,
        refresh_error=None,
        catalog_status=200,
        signing_key=key,
        authorization={},
    )

    def handle(request):
        path = request.url.path
        fields = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        state.calls.append((path, fields))
        if path == "/.well-known/jwks.json":
            return httpx.Response(200, json={"keys": [{**jwk, "kid": "test-key"}]})
        if path == "/v1/models":
            assert request.headers["authorization"].startswith("Bearer plan-")
            if state.catalog_status == 429:
                return httpx.Response(
                    429, json={"error": {"code": "subscription_sharing_usage_limit_exceeded"}}
                )
            if state.catalog_status != 200:
                return httpx.Response(state.catalog_status, json={"detail": "unavailable"})
            return httpx.Response(
                200,
                json={
                    "models": [
                        {"visibility": "hide", "slug": "hidden"},
                        {"visibility": "list", "slug": "available"},
                    ]
                },
            )
        if path.endswith("/revoke"):
            assert fields["token_type_hint"] == "refresh_token"
            return httpx.Response(200)
        assert str(request.url) == oauth.TOKEN_URL
        assert fields["resource"] == oauth.RESOURCE and "client_secret" not in fields
        assert fields["client_id"] == "oaiapp_issued"
        refresh = fields["grant_type"] == "refresh_token"
        if refresh:
            assert "scope" not in fields
            assert fields["refresh_token"] == "rotate"
            if state.refresh_error:
                return httpx.Response(400, json={"error": state.refresh_error})
        else:
            assert fields["redirect_uri"] == state.authorization["redirect_uri"]
            digest = hashlib.sha256(fields["code_verifier"].encode()).digest()
            assert (
                base64.urlsafe_b64encode(digest).decode().rstrip("=")
                == state.authorization["code_challenge"]
            )
            if state.exchange_error:
                return httpx.Response(400, json={"error": state.exchange_error})
        claims = {
            "iss": oauth.ISSUER,
            "aud": fields["client_id"],
            "sub": "verified",
            "nonce": state.authorization["nonce"],
            "exp": int(time.time()) + 600,
            "email": "linked@example.com",
            **state.claims,
        }
        token = jwt.encode(
            claims, state.signing_key, algorithm="RS256", headers={"kid": "test-key"}
        )
        return httpx.Response(
            200,
            json={
                "id_token": token,
                "access_token": "plan-rotated" if refresh else "plan-access",
                "refresh_token": "replacement" if refresh else "rotate",
                "expires_in": 3600,
                "scope": state.scope,
                "token_type": "Bearer",
            },
        )

    original = httpx.AsyncClient
    monkeypatch.setattr(
        oauth,
        "httpx",
        SimpleNamespace(
            AsyncClient=lambda **kwargs: original(transport=httpx.MockTransport(handle), **kwargs),
            HTTPError=httpx.HTTPError,
        ),
    )
    return state


async def authorize(client, headers, provider, account_id=None):
    response = await client.post(
        "/api/chatgpt/authorize",
        headers=headers,
        json={
            "origin": "http://localhost:3000",
            "account_id": account_id,
        },
    )
    assert response.status_code == 200
    url = urlsplit(response.json()["url"])
    assert url.netloc == "auth.openai.com"
    provider.authorization = {k: v[0] for k, v in parse_qs(url.query).items()}
    return provider.authorization


async def callback(client, params, **kwargs):
    response = await client.post(
        "/api/chatgpt/callback",
        json={
            "state": params["state"],
            "code": "one-use",
            "client_id": "oaiapp_issued",
            **kwargs,
        },
    )
    assert response.status_code == 200
    location = response.json()["location"]
    assert location.startswith("http://localhost:3000/settings/account#chatgpt=")
    assert "one-use" not in location
    return {"ticket": location.split("=")[-1]}


async def link(client, headers, provider, account_id=None):
    params = await authorize(client, headers, provider, account_id)
    body = await callback(client, params, client_id=None if account_id else "oaiapp_issued")
    return await client.post("/api/chatgpt/complete", headers=headers, json=body)


async def test_disabled_provider_hides_integration(client, test_user):
    assert (await client.get("/api/config")).json()["chatgpt_enabled"] is False
    assert (await client.get("/api/chatgpt", headers=test_user[1])).status_code == 404


async def test_login_binds_user_browser_and_single_use_callback(
    client, provider, test_user, admin_user, db_session
):
    user, headers = test_user
    assert (await client.get("/api/chatgpt")).status_code == 401
    assert (await client.get("/api/config")).json()["chatgpt_enabled"]
    bad = await client.post(
        "/api/chatgpt/authorize", headers=headers, json={"origin": "https://other.invalid"}
    )
    assert bad.status_code == 400
    params = await authorize(client, headers, provider)
    assert params["client_id"] == "dynamic_agent_client"
    assert params["redirect_uri"] == "http://127.0.0.1:3000/api/chatgpt/callback"
    assert params["code_challenge_method"] == "S256"
    assert params["ext_agent_host_id"].startswith("urn:uuid:")
    assert oauth.PLAN_SCOPE in params["scope"].split()
    body = await callback(client, params)
    repeat = await client.post(
        "/api/chatgpt/callback", json={"state": params["state"], "code": "again"}
    )
    assert repeat.status_code == 400
    path = "/api/chatgpt/complete"
    wrong = await client.post(path, headers=admin_user[1], json=body)
    assert wrong.status_code == 400
    wrong = await client.post(
        path, headers={**headers, "Cookie": "chatgpt_attempt=invalid"}, json=body
    )
    assert wrong.status_code == 400
    assert not provider.calls
    proof = client.cookies.get("chatgpt_attempt")
    connected = await client.post(path, headers=headers, json=body)
    assert connected.status_code == 200
    assert connected.json()["welcome"] and connected.json()["model"] == "available"
    assert "plan-access" not in connected.text and "rotate" not in connected.text
    row = await db_session.get(ChatGPTConnection, user.id)
    assert "plan-access" not in row.encrypted_profiles and "linked@" not in row.encrypted_profiles
    replay = await client.post(
        path, headers={**headers, "Cookie": f"chatgpt_attempt={proof}"}, json=body
    )
    assert replay.status_code == 400
    assert not (await client.get("/api/chatgpt", headers=admin_user[1])).json()["accounts"]
    assert (await client.delete("/api/chatgpt", headers=headers)).json()["revoked"]
    assert provider.calls[-1][1]["token"] == "rotate"
    assert await chatgpt.owner_for(db_session, user.id) is None
    again = await link(client, headers, provider, connected.json()["active"])
    assert not again.json()["welcome"]
    assert provider.authorization["client_id"] == "oaiapp_issued"
    assert "agent_name_hint" not in provider.authorization
    assert provider.authorization["ext_agent_host_id"] == params["ext_agent_host_id"]
    assert provider.authorization["state"] != params["state"]


@pytest.mark.parametrize(
    "claims", [{"nonce": "wrong"}, {"iss": "https://other.invalid"}, {"exp": 1}, {"aud": "wrong"}]
)
async def test_invalid_identity_is_not_linked(client, test_user, provider, claims):
    provider.claims = claims
    assert (await link(client, test_user[1], provider)).status_code == 400
    assert not (await client.get("/api/chatgpt", headers=test_user[1])).json()["accounts"]


async def test_bad_signature_is_not_linked(client, test_user, provider):
    provider.signing_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    assert (await link(client, test_user[1], provider)).status_code == 400
    assert not (await client.get("/api/chatgpt", headers=test_user[1])).json()["accounts"]


@pytest.mark.parametrize("fails_again", [False, True])
async def test_expired_initial_code_reuses_issued_id_once(client, test_user, provider, fails_again):
    headers = test_user[1]
    provider.exchange_error = "invalid_grant"
    result = await link(client, headers, provider)
    first = provider.authorization
    assert (
        result.status_code == 200
        and not (await client.get("/api/chatgpt", headers=headers)).json()["accounts"]
    )
    retry = {k: v[0] for k, v in parse_qs(urlsplit(result.json()["url"]).query).items()}
    assert retry["client_id"] == "oaiapp_issued" and "agent_name_hint" not in retry
    assert all(first[key] != retry[key] for key in ("nonce", "state", "code_challenge"))
    assert retry["ext_agent_host_id"] == first["ext_agent_host_id"]
    provider.authorization = retry
    if not fails_again:
        provider.exchange_error = None
    body = await callback(client, retry, client_id=None)
    result = await client.post("/api/chatgpt/complete", headers=headers, json=body)
    if fails_again:
        assert result.status_code == 400 and "url" not in result.json()
    else:
        assert result.json()["active"]


async def test_denial_scope_and_account_mismatch(client, test_user, provider):
    headers = test_user[1]
    params = await authorize(client, headers, provider)
    assert await callback(client, params, error="access_denied") == {"ticket": "denied"}
    assert not provider.calls
    provider.scope = "openid email"
    result = (await link(client, headers, provider)).json()
    assert result["problem"] == "consent" and result["active"] is None
    profile = result["accounts"][0]
    assert profile["needs_consent"]
    params = await authorize(client, headers, provider, profile["id"])
    assert params["prompt"] == "consent"
    body = await callback(client, params, client_id="wrong")
    assert (
        await client.post("/api/chatgpt/complete", headers=headers, json=body)
    ).status_code == 400
    provider.claims = {"sub": "another"}
    provider.scope = oauth.SCOPES
    assert (await link(client, headers, provider, profile["id"])).status_code == 400
    assert not (await client.get("/api/chatgpt", headers=headers)).json()["active"]


@pytest.mark.parametrize("failure", [None, "invalid_grant", "temporarily_unavailable"])
async def test_renewal_and_disconnect(client, provider, test_user, db_session, failure):
    user, headers = test_user
    await link(client, headers, provider)
    owner = await chatgpt.owner_for(db_session, user.id)
    row = await db_session.get(ChatGPTConnection, user.id)
    profiles = chatgpt._read(row)
    profiles.grant.expires_at = time.time()
    chatgpt._write(row, profiles)
    await db_session.commit()
    provider.refresh_error = failure
    if failure:
        with pytest.raises(oauth.ChatGPTError):
            await chatgpt.credentials(owner, "auto")
        db_session.expire(row)
        assert bool((await client.get("/api/chatgpt", headers=headers)).json()["active"]) == (
            failure != "invalid_grant"
        )
    else:
        assert await chatgpt.credentials(owner, "auto") == ("plan-rotated", "available", None)
        assert [path for path, _ in provider.calls].count("/v1/models") == 1
        assert await chatgpt.credentials(owner, "explicit") == ("plan-rotated", "explicit", None)
        assert (await client.delete("/api/chatgpt", headers=headers)).json()["revoked"]
        assert provider.calls[-1][1]["token"] == "replacement"
        with pytest.raises(oauth.ChatGPTError):
            await chatgpt.credentials(owner, "auto")


@pytest.mark.parametrize(
    ("status", "problem"), [(401, "reconnect"), (403, "restricted"), (429, "limit"), (503, None)]
)
async def test_catalog_admission_and_recovery(
    client, provider, test_user, db_session, status, problem
):
    user, headers = test_user
    provider.catalog_status = status
    result = (await link(client, headers, provider)).json()
    assert result["active"] and result["problem"] == problem
    if problem:
        assert await chatgpt.owner_for(db_session, user.id) is None
        assert not result["welcome"]
    if status == 429:
        assert (await client.post("/api/chatgpt/resume", headers=headers)).status_code == 200
    if status in {429, 503}:
        provider.catalog_status = 200
        owner = await chatgpt.owner_for(db_session, user.id)
        assert await chatgpt.credentials(owner, "auto") == ("plan-access", "available", None)


@pytest.mark.parametrize("interrupt", [None, "disconnect", "limit"])
async def test_model_discovery_rechecks_the_current_grant(
    client, provider, test_user, db_session, monkeypatch, interrupt
):
    user, headers = test_user
    monkeypatch.setattr(settings, "CHATGPT_MODEL", "manual")
    assert (await link(client, headers, provider)).json()["model"] == "manual"
    owner = await chatgpt.owner_for(db_session, user.id)
    monkeypatch.setattr(settings, "CHATGPT_MODEL", "auto")

    async def discover(grant):
        if interrupt == "disconnect":
            await client.delete("/api/chatgpt", headers=headers)
        if interrupt == "limit":
            await chatgpt.pause(owner, "limit")
        return "listed"

    monkeypatch.setattr(oauth, "discover_model", discover)
    if interrupt:
        with pytest.raises(oauth.ChatGPTError):
            await chatgpt.credentials(owner, "auto")
    else:
        assert await chatgpt.credentials(owner, "auto") == ("plan-access", "listed", None)
        monkeypatch.setattr(settings, "CHATGPT_MODEL", "override")
        assert (await client.get("/api/chatgpt", headers=headers)).json()["model"] == "override"


async def test_learner_chooses_model_and_effort(
    client, provider, test_user, db_session, monkeypatch
):
    user, headers = test_user
    profile = (await link(client, headers, provider)).json()["active"]
    listed = await client.get("/api/chatgpt/models", headers=headers)
    assert listed.json() == {"models": [{"slug": "available", "name": "available"}]}

    async def save(**body):
        return await client.put("/api/chatgpt/preferences", headers=headers, json=body)

    assert (await save(model="hidden")).json()["detail"] == "model"
    assert (await save(effort="extreme")).status_code == 422
    saved = (await save(model="available", effort="high")).json()
    assert (saved["chosen_model"], saved["effort"]) == ("available", "high")

    await client.delete("/api/chatgpt", headers=headers)
    await link(client, headers, provider, profile)
    owner = await chatgpt.owner_for(db_session, user.id)
    assert await chatgpt.credentials(owner, "auto") == ("plan-access", "available", "high")


async def test_websocket_and_chat_inherit_only_the_authenticated_grant(
    client, provider, test_user_with_plan, voice_runtime, db_session, monkeypatch
):
    user, headers = test_user_with_plan
    await voice_runtime.start()
    voice_runtime.factory.assert_not_called()
    await link(client, headers, provider)
    expected = await chatgpt.owner_for(db_session, user.id)
    assert expected
    observed = []

    async def run(ws):
        observed.append(chatgpt.current_owner.get())

    async def stream():
        observed.append(chatgpt.current_owner.get())
        yield "Hello"

    voice_runtime.pipeline.run.side_effect = run
    await voice_runtime.start()
    monkeypatch.setattr(llm.llm_adapter, "chat", AsyncMock(return_value=stream()))
    response = await client.post("/api/chat", headers=headers, json={"message": "Hi"})
    assert "Hello" in response.text
    assert observed == [expected, expected]
    assert chatgpt.current_owner.get() is None


@pytest.mark.parametrize("feature", ["reading", "listening"])
async def test_background_generation_keeps_owner(
    client, provider, test_user_with_plan, db_session, feature, monkeypatch
):
    user, headers = test_user_with_plan
    await link(client, headers, provider)
    expected = await chatgpt.owner_for(db_session, user.id)
    assert expected
    observed = []

    async def background(*args, **kwargs):
        observed.append(await asyncio.create_task(read_owner()))

    async def read_owner():
        return chatgpt.current_owner.get()

    app.dependency_overrides[get_redis] = lambda: GenerationRedis()
    monkeypatch.setattr(app.state, "tts_service", AsyncMock(), raising=False)
    monkeypatch.setattr(f"app.routers.{feature}._background_generate", background)
    res = await client.post(f"/api/{feature}/generate", headers=headers)
    assert res.status_code == 202
    assert observed == [expected]


@pytest.fixture
async def plan_transport(provider, monkeypatch):
    http = ResponsesHTTP()
    monkeypatch.setenv("OPENAI_BASE_URL", "https://other.invalid/v1")
    monkeypatch.setenv("OPENAI_CUSTOM_HEADERS", "Authorization: Bearer ambient")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-must-never-be-used")
    monkeypatch.setenv("OPENAI_ORG_ID", "unwanted")
    monkeypatch.setattr(llm, "RETRY_DELAY_SECONDS", 0)
    adapter = llm.LLMAdapter()
    adapter.initialize()
    async with llm._CompatibleChatClient(
        api_key="",
        base_url=oauth.RESOURCE,
        max_retries=0,
        _enforce_credentials=False,
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(http.handle)),
    ) as client:
        await adapter.client.close()
        adapter.client = client
        yield adapter, http


async def test_link_to_chat_sse_pause_resume_and_relink(
    client, provider, plan_transport, test_user_with_plan, db_session, monkeypatch
):
    user, headers = test_user_with_plan
    adapter, http = plan_transport
    monkeypatch.setattr("app.routers.chat.llm_adapter", adapter)
    profile = (await link(client, headers, provider)).json()["active"]
    owner = await chatgpt.owner_for(db_session, user.id)

    async def message():
        return await client.post("/api/chat", headers=headers, json={"message": "Hello!"})

    http.stream(events("Good morning"))
    assert "Good morning" in (await message()).text
    assert http.requests[0].headers["Authorization"] == "Bearer plan-access"
    assert http.payloads[0]["model"] == "available"
    http.json(
        {"error": {"code": "subscription_sharing_usage_limit_exceeded", "message": "limit"}}, 429
    )
    assert "unavailable" in (await message()).text
    assert (await client.get("/api/chatgpt", headers=headers)).json()["problem"] == "limit"
    assert "unavailable" in (await message()).text
    assert len(http.requests) == 2
    assert (await client.post("/api/chatgpt/resume", headers=headers)).status_code == 200
    http.stream(events("Welcome back"))
    assert "Welcome back" in (await message()).text
    await client.delete("/api/chatgpt", headers=headers)
    assert (await link(client, headers, provider, profile)).json()["active"] == profile
    with pytest.raises(oauth.ChatGPTError):
        await chatgpt.credentials(owner, "auto")


@pytest.fixture
async def sdk(plan_transport, monkeypatch):
    async def credentials(owner, model):
        await asyncio.sleep(0)
        return f"plan-{owner.user_id}", "available", None

    monkeypatch.setattr(chatgpt, "credentials", credentials)
    with chatgpt.current_owner.set(chatgpt.InferenceOwner(1, "grant")):
        yield plan_transport


async def test_plan_always_streams_even_for_system_only_assessment_and_json_repair(sdk):
    adapter, http = sdk
    http.stream(events("Hello"))
    http.stream(events("not json"))
    http.stream(events('{"answer":"Paris"}'))
    assert await adapter.chat(MESSAGES[:1]) == "Hello"
    result = await adapter.structured_output(
        MESSAGES, Answer, deadline=asyncio.get_running_loop().time() + 5
    )
    assert result.answer == "Paris"
    assert http.payloads[0]["input"] == [{"role": "developer", "content": "Tutor"}]
    assert MESSAGES[0]["role"] == "system"
    for payload, request in zip(http.payloads, http.requests, strict=True):
        assert str(request.url) == "https://api.openai.com/v1/responses"
        assert request.headers["Authorization"] == "Bearer plan-1"
        assert "OpenAI-Organization" not in request.headers
        assert payload["stream"] is True and payload["store"] is False
        assert payload["model"] == "available"
        assert all(m.get("role") != "system" for m in payload["input"])


async def test_plan_isolates_concurrent_users_and_fails_closed(sdk):
    adapter, http = sdk

    async def run(user_id):
        with chatgpt.current_owner.set(chatgpt.InferenceOwner(user_id, "grant")):
            return await adapter.chat([{"role": "user", "content": str(user_id)}])

    http.stream(events())
    http.stream(events())
    await asyncio.gather(run(1), run(2))
    for payload, request in zip(http.payloads, http.requests, strict=True):
        assert request.headers["Authorization"] == "Bearer plan-" + payload["input"][0]["content"]
    with chatgpt.current_owner.set(None), pytest.raises(llm.ChatGPTPlanError):
        await adapter.chat(MESSAGES)
    assert len(http.requests) == 2


async def test_plan_memory_tool_namespace_and_continuation(sdk):
    adapter, http = sdk
    native = [reasoning(), {**function_call(), "namespace": "freelingo"}]
    http.stream(events("", output=native))
    http.stream(events("Saved."))
    executor = AsyncMock(side_effect=save_memory)
    stream = await adapter.chat(MESSAGES, stream=True, tools=[TOOL], tool_executor=executor)
    parts = [part async for part in stream]
    assert parts[-1] == "Saved." and stream.total_tokens == 26
    executor.assert_awaited_once()
    assert http.payloads[0]["tools"][0]["type"] == "namespace"
    assert http.payloads[0]["tools"][0]["tools"][0]["name"] == TOOL.name
    assert http.payloads[1]["input"][2:4] == native
    assert http.payloads[1]["input"][-1]["call_id"] == "call_1"


async def test_unsupported_tool_retries_only_without_tools(sdk):
    adapter, http = sdk
    http.json(
        {
            "error": {
                "code": "subscription_sharing_unsupported_capability",
                "param": "tools[0]",
                "message": "unsupported",
            }
        },
        400,
    )
    http.stream(events("Hello"))
    stream = await adapter.chat(MESSAGES, stream=True, tools=[TOOL], tool_executor=save_memory)
    assert [part async for part in stream] == ["Hello"]
    assert stream.tools_unsupported and len(http.requests) == 2
    assert "tools" not in http.payloads[1]


@pytest.mark.parametrize("phase", ["open", "stream", "continuation", "repair"])
async def test_plan_limit_never_replays_turn(sdk, monkeypatch, phase):
    adapter, http = sdk
    pause = AsyncMock()
    monkeypatch.setattr(chatgpt, "pause", pause)
    error = {"code": "subscription_sharing_usage_limit_exceeded", "message": "limit"}
    if phase == "open":
        http.json({"error": error}, 429)
    else:
        if phase == "continuation":
            http.stream(events("", output=[function_call()]))
        elif phase == "repair":
            http.stream(events("invalid"))
        http.stream(events("", status="failed", error=error))
    with pytest.raises(llm.ChatGPTPlanError):
        if phase == "repair":
            await adapter.structured_output(MESSAGES, Answer)
        else:
            stream = await adapter.chat(
                MESSAGES, stream=True, tools=[TOOL], tool_executor=save_memory
            )
            _ = [p async for p in stream]
    assert len(http.requests) == (2 if phase in {"repair", "continuation"} else 1)
    pause.assert_awaited_once_with(chatgpt.current_owner.get(), "limit")


async def test_valid_json_in_incomplete_stream_is_rejected(sdk):
    adapter, http = sdk
    source = http.stream(events('{"answer":"Paris"}', status="incomplete"))
    with pytest.raises(llm.LLMResponseError):
        await adapter.structured_output(
            MESSAGES, Answer, deadline=asyncio.get_running_loop().time() + 5
        )
    assert source.closed
