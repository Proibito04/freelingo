"""OpenAI's public-client Sign in with ChatGPT flow for local installations."""

import asyncio
import base64
import hashlib
import json
import secrets
import time
from urllib.parse import urlencode
from uuid import uuid4

import httpx
import jwt
from pydantic import BaseModel, Field
from redis.asyncio import Redis

from app.core.config import settings

ISSUER = "https://auth.openai.com"
RESOURCE = "https://api.openai.com/v1"
TOKEN_URL = f"{ISSUER}/api/accounts/oauth/token"
DYNAMIC_CLIENT = "dynamic_agent_client"
PLAN_SCOPE = "chatgpt.tokens.use.direct"
SCOPES = f"openid profile email offline_access resource.invoke {PLAN_SCOPE}"
ATTEMPT_TTL = 600
REVOKED = {
    "invalid_grant",
    "invalid_refresh_token",
    "token_expired",
    "refresh_token_expired",
    "refresh_token_invalidated",
    "refresh_token_reused",
}


class ChatGPTError(Exception):
    """Only application-defined codes may cross the provider boundary."""


def plan_problem(code: str, status: int | None) -> str | None:
    """Admission errors can arrive during catalog lookup or inference."""
    if code == "subscription_sharing_usage_limit_exceeded":
        return "limit"
    if status == 401 or code == "subscription_sharing_invalid_user":
        return "reconnect"
    if status == 403 or code in {
        "subscription_sharing_user_not_eligible",
        "subscription_sharing_route_not_supported",
        "chatpass_v2_scope_not_authorized",
        "chatpass_v2_invalid_authorization_context",
    }:
        return "restricted"
    return None


class Account(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    client_id: str
    subject: str
    email: str
    needs_consent: bool = False
    # The learner's own choices; None keeps the server/provider default.
    model: str | None = None
    effort: str | None = None


class Grant(BaseModel):
    account_id: str
    access_token: str = Field(repr=False)
    refresh_token: str = Field(repr=False)
    scopes: str
    expires_at: float
    model: str | None = None


class TokenResponse(BaseModel):
    id_token: str = Field(default="", repr=False)
    access_token: str = Field(default="", repr=False)
    refresh_token: str = Field(default="", repr=False)
    token_type: str = ""
    scope: str = ""
    expires_in: int = 0

    def grant(self, account_id: str, previous: Grant | None = None) -> Grant:
        scopes = self.scope or (previous.scopes if previous else "")
        if not {PLAN_SCOPE, "resource.invoke", "offline_access"} <= set(scopes.split()):
            raise ChatGPTError("consent")
        if (
            self.token_type.lower() != "bearer"
            or not self.access_token.strip()
            or not self.refresh_token.strip()
            or self.expires_in <= 0
        ):
            raise ChatGPTError("invalid_response")
        return Grant(
            account_id=account_id,
            access_token=self.access_token,
            refresh_token=self.refresh_token,
            expires_at=time.time() + self.expires_in,
            scopes=scopes,
            model=previous.model if previous else None,
        )


def _digest(value: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(value.encode()).digest()).decode().rstrip("=")


async def begin(
    redis: Redis,
    user_id: int,
    origin: str,
    account: Account | None,
    proof: str,
    *,
    retry_client_id: str | None = None,
) -> str:
    port = settings.CHATGPT_CALLBACK_PORT
    allowed = {f"http://localhost:{port}", f"http://127.0.0.1:{port}"}
    if settings.APP_BASE_URL.startswith("https://"):
        allowed.add(settings.APP_BASE_URL.rstrip("/"))
    if origin not in allowed:
        raise ChatGPTError("origin")

    # The persisted Redis volume identifies this installation across workers and restarts.
    await redis.set("chatgpt:host", uuid4().urn, nx=True)
    host_id = await redis.get("chatgpt:host")
    if not host_id:
        raise ChatGPTError("unavailable")
    verifier = secrets.token_urlsafe(64)
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    redirect_uri = f"http://127.0.0.1:{port}/api/chatgpt/callback"
    pending = {
        "user_id": user_id,
        "proof": _digest(proof),
        "origin": origin,
        "account_id": account.id if account else None,
        "retry_client_id": retry_client_id,
        "nonce": nonce,
        "verifier": verifier,
        "redirect_uri": redirect_uri,
    }
    await redis.setex(f"chatgpt:state:{state}", ATTEMPT_TTL, json.dumps(pending))
    params = {
        "response_type": "code",
        "client_id": account.client_id if account else retry_client_id or DYNAMIC_CLIENT,
        "ext_agent_host_id": host_id,
        "scope": SCOPES,
        "resource": RESOURCE,
        "redirect_uri": redirect_uri,
        "state": state,
        "nonce": nonce,
        "code_challenge": _digest(verifier),
        "code_challenge_method": "S256",
    }
    if not account and not retry_client_id:
        params["agent_name_hint"] = "FreeLingo"
    elif account and account.needs_consent:
        params["prompt"] = "consent"
    return f"{ISSUER}/api/accounts/authorize?{urlencode(params)}"


async def stage_callback(
    redis: Redis, state: str, code: str | None, client_id: str | None, error: str | None
) -> str:
    # Loopback and the app can be on different origins. Never exchange from an
    # unauthenticated callback or expose the authorization code to app scripts.
    raw = await redis.getdel(f"chatgpt:state:{state}")
    if not raw:
        raise ChatGPTError("expired")
    attempt = json.loads(raw)
    target = f"{attempt['origin']}/settings/account#chatgpt="
    if error is not None or not code:
        return target + ("denied" if error == "access_denied" else "failed")
    ticket = secrets.token_urlsafe(32)
    attempt.update(code=code, client_id=client_id)
    key = f"chatgpt:ticket:{attempt['user_id']}:{attempt['proof']}:{ticket}"
    await redis.setex(key, 120, json.dumps(attempt))
    return target + ticket


async def take_callback(redis: Redis, user_id: int, proof: str, ticket: str) -> dict:
    key = f"chatgpt:ticket:{user_id}:{_digest(proof)}:{ticket}"
    raw = await redis.getdel(key)
    if not raw:
        raise ChatGPTError("expired")
    return json.loads(raw)


async def _tokens(**fields: str) -> TokenResponse:
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.post(TOKEN_URL, data={**fields, "resource": RESOURCE})
            if response.status_code != 200:
                if response.status_code in {400, 401, 403}:
                    error = response.json().get("error")
                    code = error.get("code") if isinstance(error, dict) else error
                    if code == "invalid_grant" and fields["grant_type"] == "authorization_code":
                        raise ChatGPTError("expired_code")
                    if code in REVOKED:
                        raise ChatGPTError("reconnect")
                raise ChatGPTError("unavailable")
            return TokenResponse.model_validate_json(response.content)
    except httpx.HTTPError, ValueError, AttributeError, TypeError:
        raise ChatGPTError("unavailable") from None


async def _identity(id_token: str, client_id: str, nonce: str) -> dict:
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get(f"{ISSUER}/.well-known/jwks.json")
            response.raise_for_status()
            keys = jwt.PyJWKSet.from_dict(response.json())
        kid = jwt.get_unverified_header(id_token)["kid"]
        claims = jwt.decode(
            id_token,
            keys[kid].key,
            algorithms=["RS256"],
            issuer=ISSUER,
            audience=client_id,
            options={"require": ["exp", "sub", "nonce", "iss", "aud"]},
        )
        if (
            not claims["sub"]
            or claims["nonce"] != nonce
            or claims.get("azp", client_id) != client_id
        ):
            raise ChatGPTError("identity")
        return claims
    except jwt.PyJWTError, ValueError, TypeError, KeyError, httpx.HTTPError:
        raise ChatGPTError("identity") from None


async def exchange(attempt: dict, account: Account | None) -> tuple[Account, Grant | None]:
    client_id = attempt["client_id"]
    expected = account.client_id if account else attempt.get("retry_client_id")
    if expected:
        if client_id is not None and client_id != expected:
            raise ChatGPTError("identity")
        client_id = expected
    if not client_id or client_id == DYNAMIC_CLIENT:
        raise ChatGPTError("identity")
    tokens = await _tokens(
        grant_type="authorization_code",
        client_id=client_id,
        code=attempt["code"],
        code_verifier=attempt["verifier"],
        redirect_uri=attempt["redirect_uri"],
    )
    claims = await _identity(tokens.id_token, client_id, attempt["nonce"])
    if account and account.subject != claims["sub"]:
        raise ChatGPTError("identity")
    if not account:
        account = Account(client_id=client_id, subject=claims["sub"], email="")
    account.email = claims.get("email") or ""
    try:
        grant = tokens.grant(account.id)
    except ChatGPTError as exc:
        if str(exc) != "consent":
            raise
        account.needs_consent = True
        return account, None
    account.needs_consent = False
    return account, grant


async def refresh(account: Account, grant: Grant) -> Grant:
    tokens = await _tokens(
        grant_type="refresh_token",
        client_id=account.client_id,
        refresh_token=grant.refresh_token,
    )
    return tokens.grant(account.id, grant)


async def revoke(account: Account, grant: Grant) -> bool:
    data = {
        "client_id": account.client_id,
        "token": grant.refresh_token,
        "token_type_hint": "refresh_token",
    }
    async with httpx.AsyncClient(timeout=5) as client:
        for attempt in range(2):
            if attempt:
                await asyncio.sleep(0.5)
            try:
                response = await client.post(f"{ISSUER}/api/accounts/oauth/revoke", data=data)
                if response.status_code < 500:
                    return response.status_code == 200
            except httpx.HTTPError:
                continue
    return False


async def list_models(grant: Grant) -> list[dict[str, str]]:
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get(
                f"{RESOURCE}/models", headers={"Authorization": f"Bearer {grant.access_token}"}
            )
            if not response.is_success:
                problem = plan_problem("", response.status_code)
                if not problem and response.status_code == 429:
                    problem = plan_problem(response.json().get("error", {}).get("code"), 429)
                raise ChatGPTError(problem or "unavailable")
            models = [
                {"slug": model["slug"], "name": model.get("display_name") or model["slug"]}
                for model in response.json()["models"]
                if model.get("visibility") == "list" and model.get("slug")
            ]
            if not models:
                raise ChatGPTError("restricted")
            return models
    except httpx.HTTPError, KeyError, AttributeError, TypeError, ValueError:
        pass
    raise ChatGPTError("unavailable")


async def discover_model(grant: Grant) -> str:
    return (await list_models(grant))[0]["slug"]
