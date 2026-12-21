"""Account-scoped ChatGPT credentials, completely separate from FreeLingo sessions."""

import base64
import hmac
import time
from contextvars import ContextVar
from dataclasses import dataclass
from uuid import uuid4

from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel, ValidationError
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.chatgpt import ChatGPTConnection
from app.models.user import User
from app.services import chatgpt_oauth as oauth
from app.services.chatgpt_oauth import ChatGPTError
from app.utils.db import db_session


@dataclass(frozen=True)
class InferenceOwner:
    user_id: int
    grant_id: str


# An HTTP request (including its SSE and background work) or a voice session
# pins a grant, never a mutable global client, user selection or bearer token.
current_owner: ContextVar[InferenceOwner | None] = ContextVar("chatgpt_owner", default=None)


async def owner_for(db: AsyncSession, user_id: int) -> InferenceOwner | None:
    if settings.LLM_PROVIDER != "chatgpt":
        return None
    grant_id = await db.scalar(
        select(ChatGPTConnection.grant_id).where(
            ChatGPTConnection.user_id == user_id, ChatGPTConnection.problem.is_(None)
        )
    )
    return InferenceOwner(user_id, grant_id) if grant_id else None


class Profiles(BaseModel):
    accounts: list[oauth.Account] = []
    grant: oauth.Grant | None = None
    welcomed: bool = False

    def account(self, account_id: str) -> oauth.Account:
        for account in self.accounts:
            if account.id == account_id:
                return account
        raise ChatGPTError("identity")


def _cipher(user_id: int) -> Fernet:
    # Separate purpose and owner from the FreeLingo JWT signing key.
    key = hmac.digest(
        settings.SECRET_KEY.encode(), f"freelingo:chatgpt:v1:{user_id}".encode(), "sha256"
    )
    return Fernet(base64.urlsafe_b64encode(key))


def _read(row: ChatGPTConnection | None) -> Profiles:
    if not row:
        return Profiles()
    try:
        payload = _cipher(row.user_id).decrypt(row.encrypted_profiles)
        return Profiles.model_validate_json(payload)
    except InvalidToken, ValidationError:
        raise ChatGPTError("storage") from None


def _write(row: ChatGPTConnection, profiles: Profiles) -> None:
    row.encrypted_profiles = (
        _cipher(row.user_id).encrypt(profiles.model_dump_json().encode()).decode()
    )


def _status(row: ChatGPTConnection | None, profiles: Profiles) -> dict:
    grant = profiles.grant
    configured = settings.CHATGPT_MODEL.strip()
    account = profiles.account(grant.account_id) if grant else None
    default = (grant.model if configured == "auto" else configured) if grant else None
    model = (account.model or default) if account else None
    return {
        "accounts": [
            {"id": a.id, "email": a.email, "needs_consent": a.needs_consent}
            for a in profiles.accounts
        ],
        "active": grant.account_id if grant else None,
        "problem": row.problem if row else None,
        "model": model,
        "chosen_model": account.model if account else None,
        "effort": account.effort if account else None,
    }


async def status(db: AsyncSession, user_id: int) -> dict:
    row = await db.get(ChatGPTConnection, user_id)
    return _status(row, _read(row))


async def saved_account(
    db: AsyncSession, user_id: int, account_id: str | None
) -> oauth.Account | None:
    profiles = _read(await db.get(ChatGPTConnection, user_id))
    if profiles.grant:
        raise ChatGPTError("already_connected")
    return profiles.account(account_id) if account_id else None


async def connect(db: AsyncSession, user_id: int, attempt: dict) -> dict:
    saved = await saved_account(db, user_id, attempt["account_id"])
    account, grant = await oauth.exchange(attempt, saved)
    problem = None if grant else "consent"
    if grant and settings.CHATGPT_MODEL.strip() == "auto":
        try:
            grant.model = await oauth.discover_model(grant)
        except ChatGPTError as exc:
            # A temporary outage can be retried on the next inference request.
            if str(exc) != "unavailable":
                problem = str(exc)

    # Lock the parent too, since two first-time callbacks may both see no row.
    await db.scalar(select(User.id).where(User.id == user_id).with_for_update())
    row = await db.get(ChatGPTConnection, user_id, with_for_update=True, populate_existing=True)
    profiles = _read(row)
    if profiles.grant:
        raise ChatGPTError("already_connected")
    if row is None:
        row = ChatGPTConnection(user_id=user_id)
        db.add(row)
    if saved:
        original = profiles.account(account.id)
        original.email = account.email
        original.needs_consent = account.needs_consent
    else:
        profiles.accounts.append(account)
    profiles.grant = grant
    welcome = grant is not None and not problem and not profiles.welcomed
    profiles.welcomed |= welcome
    row.grant_id = str(uuid4()) if grant else None
    row.problem = problem
    _write(row, profiles)
    result = {**_status(row, profiles), "welcome": welcome}
    await db.commit()
    return result


async def disconnect(db: AsyncSession, user_id: int) -> dict:
    row = await db.get(ChatGPTConnection, user_id, with_for_update=True, populate_existing=True)
    profiles = _read(row)
    confirmed = True
    if row and profiles.grant:
        grant = profiles.grant
        confirmed = await oauth.revoke(profiles.account(grant.account_id), grant)
        profiles.grant = None
        row.grant_id = row.problem = None
        _write(row, profiles)
        await db.commit()
    return {**_status(row, profiles), "revoked": confirmed}


async def resume(db: AsyncSession, user_id: int) -> dict:
    row = await db.get(ChatGPTConnection, user_id, with_for_update=True, populate_existing=True)
    if not row or not row.grant_id or row.problem != "limit":
        raise ChatGPTError("expired")
    row.problem = None
    await db.commit()
    return _status(row, _read(row))


async def pause(owner: InferenceOwner, problem: str) -> None:
    async with db_session() as db:
        await db.execute(
            update(ChatGPTConnection)
            .where(
                ChatGPTConnection.user_id == owner.user_id,
                ChatGPTConnection.grant_id == owner.grant_id,
            )
            .values(problem=problem)
        )
        await db.commit()


async def _locked_grant(
    db: AsyncSession, owner: InferenceOwner
) -> tuple[ChatGPTConnection, Profiles, oauth.Grant]:
    row = await db.get(
        ChatGPTConnection, owner.user_id, with_for_update=True, populate_existing=True
    )
    if not row or row.grant_id != owner.grant_id or row.problem:
        raise ChatGPTError("reconnect")
    profiles = _read(row)
    if not profiles.grant:
        raise ChatGPTError("reconnect")
    return row, profiles, profiles.grant


async def models(db: AsyncSession, user_id: int) -> list[dict[str, str]]:
    owner = await owner_for(db, user_id)
    if not owner:
        raise ChatGPTError("reconnect")
    await credentials(owner, settings.CHATGPT_MODEL.strip())  # Renews an expired token.
    _, _, grant = await _locked_grant(db, owner)
    await db.commit()  # Don't hold the row lock while calling the provider.
    return await oauth.list_models(grant)


async def set_preferences(
    db: AsyncSession, user_id: int, model: str | None, effort: str | None
) -> dict:
    """Store the choices with the saved account, so they survive a reconnect."""
    if model and model not in {item["slug"] for item in await models(db, user_id)}:
        raise ChatGPTError("model")
    row = await db.get(ChatGPTConnection, user_id, with_for_update=True, populate_existing=True)
    profiles = _read(row)
    if not row or not profiles.grant:
        raise ChatGPTError("reconnect")
    account = profiles.account(profiles.grant.account_id)
    account.model, account.effort = model, effort
    _write(row, profiles)
    result = _status(row, profiles)
    await db.commit()
    return result


async def credentials(owner: InferenceOwner, model: str) -> tuple[str, str, str | None]:
    # The lock covers just this user's grant, including refresh-token rotation
    # across workers. Release it before the slower inference request.
    async with db_session() as db:
        row, profiles, grant = await _locked_grant(db, owner)
        if grant.expires_at <= time.time() + 60:
            account = profiles.account(grant.account_id)
            try:
                grant = await oauth.refresh(account, grant)
            except ChatGPTError as exc:
                if str(exc) in {"reconnect", "consent"}:
                    profiles.grant = None
                    account.needs_consent = str(exc) == "consent"
                    row.grant_id = None
                    row.problem = str(exc)
                    _write(row, profiles)
                    await db.commit()
                raise
            profiles.grant = grant
            _write(row, profiles)
        account = profiles.account(grant.account_id)
        if model == "auto" and not (account.model or grant.model):
            # Persist any token rotation and release the lock during discovery.
            await db.commit()
            try:
                discovered = await oauth.discover_model(grant)
            except ChatGPTError as exc:
                if str(exc) != "unavailable":
                    await pause(owner, str(exc))
                raise
            # The user could have disconnected or paused this grant in the meantime.
            row, profiles, grant = await _locked_grant(db, owner)
            grant.model = discovered
            _write(row, profiles)
        if db.is_modified(row):
            await db.commit()
        account = profiles.account(grant.account_id)
        default = grant.model if model == "auto" else model
        return grant.access_token, account.model or default, account.effort
