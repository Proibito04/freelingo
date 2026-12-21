"""Link a ChatGPT plan to an existing, authenticated FreeLingo account."""

import secrets
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.deps import get_current_user, get_redis
from app.core.limiter import limiter
from app.models.user import User
from app.services import chatgpt, chatgpt_oauth

COOKIE = "chatgpt_attempt"
COOKIE_PATH = "/api/chatgpt/complete"


async def _enabled(response: Response):
    if settings.LLM_PROVIDER != "chatgpt":
        raise HTTPException(404)
    response.headers["Cache-Control"] = "no-store"
    try:
        yield
    except chatgpt.ChatGPTError as exc:
        status = 503 if str(exc) in {"unavailable", "storage"} else 400
        raise HTTPException(status, detail=str(exc)) from None


router = APIRouter(prefix="/api/chatgpt", tags=["chatgpt"], dependencies=[Depends(_enabled)])


class Authorize(BaseModel):
    origin: str = Field(max_length=512)
    account_id: str | None = Field(default=None, max_length=36)


class Callback(BaseModel):
    state: str = Field(pattern=r"^[a-zA-Z0-9_-]{43}$")
    code: str | None = Field(default=None, max_length=4096)
    client_id: str | None = Field(default=None, max_length=512)
    error: str | None = Field(default=None, max_length=256)


class Completion(BaseModel):
    ticket: str = Field(pattern=r"^[a-zA-Z0-9_-]{43}$")


class Preferences(BaseModel):
    model: str | None = Field(default=None, min_length=1, max_length=128)
    effort: Literal["low", "medium", "high"] | None = None


@router.get("")
@limiter.limit("60/minute")
async def status(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await chatgpt.status(db, user.id)


async def _start(
    response: Response,
    redis: Redis,
    user_id: int,
    origin: str,
    account: chatgpt_oauth.Account | None,
    *,
    retry_client_id: str | None = None,
) -> dict:
    proof = secrets.token_urlsafe(32)
    url = await chatgpt_oauth.begin(
        redis, user_id, origin, account, proof, retry_client_id=retry_client_id
    )
    response.set_cookie(
        COOKIE,
        proof,
        max_age=chatgpt_oauth.ATTEMPT_TTL,
        path=COOKIE_PATH,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite="lax",
    )
    return {"url": url}


@router.post("/authorize")
@limiter.limit("10/minute")
async def authorize(
    request: Request,
    response: Response,
    body: Authorize,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    redis: Redis = Depends(get_redis),
) -> dict:
    account = await chatgpt.saved_account(db, user.id, body.account_id)
    return await _start(response, redis, user.id, body.origin, account)


@router.post("/callback")
@limiter.limit("10/minute")
async def callback(request: Request, body: Callback, redis: Redis = Depends(get_redis)) -> dict:
    # Called by the loopback Next.js route. Staging alone cannot connect an account.
    return {"location": await chatgpt_oauth.stage_callback(redis, **body.model_dump())}


@router.post("/complete")
@limiter.limit("10/minute")
async def complete(
    request: Request,
    response: Response,
    body: Completion,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    redis: Redis = Depends(get_redis),
) -> dict:
    proof = request.cookies.get(COOKIE)
    if not proof:
        raise HTTPException(400, detail="expired")
    attempt = await chatgpt_oauth.take_callback(redis, user.id, proof, body.ticket)
    try:
        result = await chatgpt.connect(db, user.id, attempt)
    except chatgpt.ChatGPTError as exc:
        # A first registration already issued an ID. Restart authorization
        # once with that ID, without persisting an unverified identity.
        if str(exc) != "expired_code" or attempt["account_id"] or attempt["retry_client_id"]:
            raise
        return await _start(
            response, redis, user.id, attempt["origin"], None, retry_client_id=attempt["client_id"]
        )
    response.delete_cookie(COOKIE, path=COOKIE_PATH)
    return result


@router.delete("")
@limiter.limit("5/minute")
async def disconnect(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await chatgpt.disconnect(db, user.id)


@router.post("/resume")
@limiter.limit("5/minute")
async def resume(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await chatgpt.resume(db, user.id)


@router.get("/models")
@limiter.limit("30/minute")
async def models(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return {"models": await chatgpt.models(db, user.id)}


@router.put("/preferences")
@limiter.limit("20/minute")
async def preferences(
    request: Request,
    body: Preferences,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await chatgpt.set_preferences(db, user.id, body.model, body.effort)
