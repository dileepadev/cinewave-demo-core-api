"""What routes ask for: the database, the settings, the signed-in user."""

import secrets
from dataclasses import dataclass
from typing import Annotated, Any

from bson import ObjectId
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import Settings
from .db import Database
from .errors import ApiError
from .security import TokenSigner, unauthorized
from .services.payments import PaymentProvider


@dataclass(frozen=True)
class Context:
    """Everything the services need. One per app, so tests can build their own."""

    db: Database
    settings: Settings
    signer: TokenSigner
    payments: PaymentProvider


def get_context(request: Request) -> Context:
    return request.app.state.context


type Ctx = Annotated[Context, Depends(get_context)]

bearer = HTTPBearer(auto_error=False)


async def current_user(
    ctx: Ctx, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]
) -> dict[str, Any]:
    if credentials is None:
        raise unauthorized()
    claims = ctx.signer.verify(credentials.credentials)
    user = await ctx.db.users.find_one({"_id": ObjectId(claims["sub"])})
    if user is None:
        raise unauthorized()
    return user


type CurrentUser = Annotated[dict[str, Any], Depends(current_user)]


async def admin_reader(user: CurrentUser) -> dict[str, Any]:
    if user["role"] not in ("admin", "admin_viewer"):
        raise ApiError(403, "forbidden", "This is for staff only.")
    return user


async def admin_writer(user: Annotated[dict[str, Any], Depends(admin_reader)]) -> dict[str, Any]:
    if user["role"] != "admin":
        raise ApiError(403, "read_only", "The demo admin is read-only.")
    return user


type AdminWriter = Annotated[dict[str, Any], Depends(admin_writer)]


def client_ip(request: Request, ctx: Ctx) -> str:
    """The visitor's address. The portal calls on their behalf, and proves it is the portal."""
    secret = ctx.settings.proxy_secret
    sent = request.headers.get("x-cinewave-proxy-secret", "")
    forwarded = request.headers.get("x-cinewave-client-ip")
    if (
        secret
        and forwarded
        and secrets.compare_digest(sent.encode(), secret.get_secret_value().encode())
    ):
        return forwarded[:64]
    return request.client.host if request.client else "unknown"


type ClientIp = Annotated[str, Depends(client_ip)]
