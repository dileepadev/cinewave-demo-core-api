from fastapi import APIRouter

from ..deps import ClientIp, Ctx, CurrentUser
from ..models import Credentials, ProfileUpdate, RefreshRequest, Registration, TokenPair, User
from ..services import accounts

router = APIRouter(prefix="/v1", tags=["Accounts"])


@router.post("/auth/register", status_code=201)
async def register(ctx: Ctx, ip: ClientIp, data: Registration) -> TokenPair:
    return await accounts.register(ctx, data, ip)


@router.post("/auth/login")
async def login(ctx: Ctx, ip: ClientIp, data: Credentials) -> TokenPair:
    return await accounts.login(ctx, data, ip)


@router.post("/auth/refresh")
async def refresh(ctx: Ctx, ip: ClientIp, data: RefreshRequest) -> TokenPair:
    """Trade a refresh token for a new pair. Each refresh token works once."""
    return await accounts.refresh(ctx, data.refresh_token, ip)


@router.post("/auth/logout", status_code=204)
async def logout(ctx: Ctx, data: RefreshRequest) -> None:
    await accounts.logout(ctx, data.refresh_token)


@router.get("/me")
async def me(user: CurrentUser) -> User:
    return User.of(user)


@router.patch("/me")
async def update_me(ctx: Ctx, user: CurrentUser, data: ProfileUpdate) -> User:
    """Changing the password signs the account out everywhere."""
    return await accounts.update_profile(ctx, user, data)


@router.delete("/me", status_code=204)
async def delete_me(ctx: Ctx, user: CurrentUser) -> None:
    """Deletes the account. Its bookings stay in the sales history without a name."""
    await accounts.delete_account(ctx, user)
