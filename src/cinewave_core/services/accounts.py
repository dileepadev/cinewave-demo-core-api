"""Accounts, sign-in and sessions."""

import asyncio
import hashlib
import secrets
from datetime import timedelta
from typing import TYPE_CHECKING, Any

import httpx
from bson import ObjectId
from pymongo.errors import DuplicateKeyError

from ..db import Database, now
from ..errors import ApiError
from ..logging import log
from ..models import Credentials, ProfileUpdate, Registration, TokenPair, User
from ..security import DUMMY_HASH, passwords, sha256
from .common import audit
from .rate_limits import hit

if TYPE_CHECKING:
    from ..deps import Context

# Two tabs can refresh at the same moment. Within this time, that isn't treated as theft.
REUSE_GRACE = timedelta(seconds=10)


async def hash_password(password: str) -> str:
    # Argon2 is slow on purpose, so it runs beside the event loop.
    return await asyncio.to_thread(passwords.hash, password)


def new_user(email: str, name: str, password_hash: str, role: str, demo: bool) -> dict[str, Any]:
    return {
        "email": email.lower(),
        "name": name,
        "password_hash": password_hash,
        "role": role,
        "is_demo": demo,
        "created_at": now(),
    }


async def _limit(ctx: Context, action: str, ip: str, per_ip: int, email: str | None = None) -> None:
    if not ctx.settings.rate_limits_enabled:
        return
    window = timedelta(minutes=15)
    await hit(ctx.db, f"{action}-ip", ip, per_ip, window)
    if email:
        await hit(ctx.db, f"{action}-email", email.lower(), 10, window)


async def _refuse_leaked(ctx: Context, password: str) -> None:
    """Have I Been Pwned's range check: only the first 5 characters of the hash are sent."""
    if not ctx.settings.hibp_enabled:
        return
    digest = hashlib.sha1(password.encode(), usedforsecurity=False).hexdigest().upper()
    try:
        async with httpx.AsyncClient(timeout=2) as client:
            response = await client.get(
                f"https://api.pwnedpasswords.com/range/{digest[:5]}",
                headers={"Add-Padding": "true"},
            )
            response.raise_for_status()
    except httpx.HTTPError:
        log.warning("The leaked-password check was unreachable, so it was skipped")
        return
    for line in response.text.splitlines():
        suffix, _, count = line.partition(":")
        if suffix == digest[5:] and count.strip() != "0":
            raise ApiError(
                422,
                "leaked_password",
                "This password has appeared in a data breach. Choose another one.",
            )


async def _issue(ctx: Context, user: dict[str, Any], family_id: str) -> TokenPair:
    refresh_token = secrets.token_urlsafe(48)
    await ctx.db.refresh_tokens.insert_one(
        {
            "token_hash": sha256(refresh_token),
            "family_id": family_id,
            "user_id": user["_id"],
            "expires_at": now() + timedelta(days=ctx.settings.refresh_token_days),
            "used_at": None,
        }
    )
    return TokenPair(
        access_token=ctx.signer.sign(user, family_id),
        refresh_token=refresh_token,
        expires_in=ctx.settings.access_token_minutes * 60,
        user=User.of(user),
    )


async def register(ctx: Context, data: Registration, ip: str) -> TokenPair:
    await _limit(ctx, "register", ip, 10)
    await _refuse_leaked(ctx, data.password)
    user = new_user(data.email, data.name, await hash_password(data.password), "customer", False)
    user["expires_at"] = now() + timedelta(days=ctx.settings.visitor_account_days)
    try:
        user["_id"] = (await ctx.db.users.insert_one(user)).inserted_id
    except DuplicateKeyError as exc:
        raise ApiError(409, "email_taken", "An account with this email already exists.") from exc
    await audit(ctx.db, "account.registered", user["_id"])
    return await _issue(ctx, user, secrets.token_hex(16))


async def login(ctx: Context, data: Credentials, ip: str) -> TokenPair:
    user = await ctx.db.users.find_one({"email": data.email.lower()})
    # The demo accounts are shared, so one visitor can't lock the others out.
    limited_email = None if user and user["is_demo"] else data.email
    await _limit(ctx, "login", ip, 30, limited_email)
    password_hash = user["password_hash"] if user else DUMMY_HASH
    valid = await asyncio.to_thread(passwords.verify, data.password, password_hash)
    if user is None or not valid:
        await audit(ctx.db, "login.failed", user["_id"] if user else None)
        raise ApiError(401, "wrong_credentials", "The email or password is wrong.")
    await audit(ctx.db, "login.succeeded", user["_id"])
    return await _issue(ctx, user, secrets.token_hex(16))


async def refresh(ctx: Context, token: str, ip: str) -> TokenPair:
    await _limit(ctx, "refresh", ip, 300)
    expired = ApiError(401, "session_expired", "Your session has ended. Sign in again.")
    current = now()
    tokens = ctx.db.refresh_tokens
    # Marking the token used and reading it is one step, so only one caller can win.
    row = await tokens.find_one_and_update(
        {"token_hash": sha256(token), "used_at": None, "expires_at": {"$gt": current}},
        {"$set": {"used_at": current}},
    )
    if row is None:
        used = await tokens.find_one({"token_hash": sha256(token), "used_at": {"$ne": None}})
        if used is None:
            raise expired
        if used["used_at"] < current - REUSE_GRACE:
            await tokens.delete_many({"family_id": used["family_id"]})
            await audit(ctx.db, "session.reuse_detected", used["user_id"])
            raise expired
        row = used
    user = await ctx.db.users.find_one({"_id": row["user_id"]})
    if user is None:
        raise expired
    return await _issue(ctx, user, row["family_id"])


async def logout(ctx: Context, token: str) -> None:
    row = await ctx.db.refresh_tokens.find_one({"token_hash": sha256(token)})
    if row:
        await ctx.db.refresh_tokens.delete_many({"family_id": row["family_id"]})
        await audit(ctx.db, "logout", row["user_id"])


def _refuse_demo(user: dict[str, Any]) -> None:
    if user["is_demo"]:
        raise ApiError(403, "demo_account", "The demo accounts are shared and can't be changed.")


async def update_profile(ctx: Context, user: dict[str, Any], data: ProfileUpdate) -> User:
    _refuse_demo(user)
    changes: dict[str, Any] = {}
    if data.name:
        changes["name"] = data.name
    if data.new_password and data.current_password:
        await _limit(ctx, "password", str(user["_id"]), 10)
        if not await asyncio.to_thread(
            passwords.verify, data.current_password, user["password_hash"]
        ):
            raise ApiError(403, "wrong_password", "The current password is wrong.")
        await _refuse_leaked(ctx, data.new_password)
        changes["password_hash"] = await hash_password(data.new_password)
    if changes:
        await ctx.db.users.update_one({"_id": user["_id"]}, {"$set": changes})
    if "password_hash" in changes:
        # Whoever knew the old password is signed out everywhere.
        await ctx.db.refresh_tokens.delete_many({"user_id": user["_id"]})
        await audit(ctx.db, "password.changed", user["_id"])
    return User.of({**user, **changes})


async def delete_account(ctx: Context, user: dict[str, Any]) -> None:
    """Remove the person. Their bookings stay for the sales history, linked to nobody."""
    _refuse_demo(user)
    await remove_user(ctx.db, user["_id"])
    await audit(ctx.db, "account.deleted")


async def remove_user(db: Database, user_id: ObjectId) -> None:
    await db.refresh_tokens.delete_many({"user_id": user_id})
    await db.bookings.update_many({"user_id": user_id}, {"$set": {"user_id": None}})
    await db.payments.update_many({"user_id": user_id}, {"$set": {"user_id": None}})
    await db.audit_log.update_many({"user_id": user_id}, {"$set": {"user_id": None}})
    await db.users.delete_one({"_id": user_id})
