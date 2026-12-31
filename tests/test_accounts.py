from datetime import timedelta
from typing import Any

import httpx
import jwt
import pytest
from fastapi import FastAPI

from cinewave_core.db import now
from cinewave_core.deps import Context
from cinewave_core.main import create_app
from cinewave_core.security import sha256
from conftest import PASSWORD, SignIn, make_settings

NEW = {"email": "Ann@Example.com", "name": "Ann", "password": PASSWORD}


async def register(api: httpx.AsyncClient) -> dict[str, Any]:
    response = await api.post("/v1/auth/register", json=NEW)
    assert response.status_code == 201
    return response.json()


def bearer(tokens: dict[str, Any]) -> dict[str, str]:
    return {"Authorization": f"Bearer {tokens['access_token']}"}


async def test_register_sign_in_and_read_profile(api: httpx.AsyncClient) -> None:
    created = await register(api)
    assert created["user"]["email"] == "ann@example.com"
    assert created["user"]["expires_at"] is not None
    assert "password" not in str(created["user"])

    login = await api.post(
        "/v1/auth/login", json={"email": "ANN@example.com", "password": PASSWORD}
    )
    me = await api.get("/v1/me", headers=bearer(login.json()))
    assert me.json()["name"] == "Ann"


async def test_email_is_unique_whatever_its_case(api: httpx.AsyncClient) -> None:
    await register(api)
    again = await api.post("/v1/auth/register", json={**NEW, "email": "ann@EXAMPLE.com"})
    assert (again.status_code, again.json()["code"]) == (409, "email_taken")


async def test_sign_in_errors_dont_reveal_accounts(api: httpx.AsyncClient) -> None:
    await register(api)
    wrong = await api.post("/v1/auth/login", json={"email": NEW["email"], "password": "x" * 12})
    unknown = await api.post("/v1/auth/login", json={"email": "no@example.com", "password": "x"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


async def test_short_password_is_refused_and_not_echoed(api: httpx.AsyncClient) -> None:
    response = await api.post("/v1/auth/register", json={**NEW, "password": "short-pw"})
    assert response.status_code == 422
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["errors"][0]["field"] == "password"
    assert "short-pw" not in response.text


async def test_other_services_can_verify_tokens_from_the_jwks(api: httpx.AsyncClient) -> None:
    tokens = await register(api)
    key = jwt.PyJWK((await api.get("/.well-known/jwks.json")).json()["keys"][0])
    claims = jwt.decode(
        tokens["access_token"], key, ["EdDSA"], audience="cinewave", issuer="cinewave-core-api"
    )
    assert claims["sub"] == tokens["user"]["id"]
    assert claims["exp"] - claims["iat"] == 900
    assert "email" not in claims


@pytest.mark.parametrize("token", ["nonsense", "a.b.c", ""])
async def test_bad_tokens_are_refused(api: httpx.AsyncClient, token: str) -> None:
    response = await api.get("/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


async def test_unsigned_token_is_refused(api: httpx.AsyncClient) -> None:
    tokens = await register(api)
    claims = jwt.decode(tokens["access_token"], options={"verify_signature": False})
    forged = jwt.encode({**claims, "role": "admin"}, "", algorithm="none")
    response = await api.get("/v1/me", headers={"Authorization": f"Bearer {forged}"})
    assert response.status_code == 401


async def refresh(api: httpx.AsyncClient, token: str) -> httpx.Response:
    return await api.post("/v1/auth/refresh", json={"refresh_token": token})


async def test_refresh_token_is_replaced_on_use(api: httpx.AsyncClient, ctx: Context) -> None:
    first = await register(api)
    second = await refresh(api, first["refresh_token"])
    assert second.status_code == 200
    assert second.json()["refresh_token"] != first["refresh_token"]
    stored = await ctx.db.refresh_tokens.find().to_list()
    assert first["refresh_token"] not in str(stored)


async def test_reusing_a_refresh_token_ends_the_session(
    api: httpx.AsyncClient, ctx: Context
) -> None:
    first = await register(api)
    second = (await refresh(api, first["refresh_token"])).json()
    await ctx.db.refresh_tokens.update_one(
        {"token_hash": sha256(first["refresh_token"])},
        {"$set": {"used_at": now() - timedelta(minutes=1)}},
    )
    assert (await refresh(api, first["refresh_token"])).status_code == 401
    assert (await refresh(api, second["refresh_token"])).status_code == 401


async def test_two_tabs_refreshing_together_both_stay_signed_in(api: httpx.AsyncClient) -> None:
    first = await register(api)
    assert (await refresh(api, first["refresh_token"])).status_code == 200
    assert (await refresh(api, first["refresh_token"])).status_code == 200


async def test_logout_ends_the_session(api: httpx.AsyncClient) -> None:
    tokens = await register(api)
    body = {"refresh_token": tokens["refresh_token"]}
    assert (await api.post("/v1/auth/logout", json=body)).status_code == 204
    assert (await refresh(api, tokens["refresh_token"])).status_code == 401


async def test_changing_the_password_signs_out_everywhere(api: httpx.AsyncClient) -> None:
    tokens = await register(api)
    new = "another long password"
    wrong = {"current_password": "not this one", "new_password": new}
    right = {"current_password": PASSWORD, "new_password": new}
    assert (await api.patch("/v1/me", json=wrong, headers=bearer(tokens))).status_code == 403
    assert (await api.patch("/v1/me", json=right, headers=bearer(tokens))).status_code == 200
    assert (await refresh(api, tokens["refresh_token"])).status_code == 401
    login = await api.post("/v1/auth/login", json={"email": NEW["email"], "password": new})
    assert login.status_code == 200


async def test_deleting_the_account_removes_the_person(
    sign_in: SignIn, ctx: Context, showtime: dict[str, Any]
) -> None:
    client = await sign_in()
    await client.post("/v1/bookings", json={"showtime_id": showtime["id"], "seats": ["A1"]})
    assert (await client.delete("/v1/me")).status_code == 204
    assert (await client.get("/v1/me")).status_code == 401
    booking = await ctx.db.bookings.find_one()
    assert booking is not None
    assert booking["user_id"] is None
    assert await ctx.db.users.count_documents({}) == 0
    assert await ctx.db.refresh_tokens.count_documents({}) == 0


async def test_demo_account_cant_be_changed(sign_in: SignIn) -> None:
    client = await sign_in(demo=True)
    for response in (
        await client.patch("/v1/me", json={"name": "Mine now"}),
        await client.delete("/v1/me"),
    ):
        assert (response.status_code, response.json()["code"]) == (403, "demo_account")


@pytest.fixture
async def limited(app: FastAPI) -> Any:
    settings = make_settings(rate_limits_enabled=True, proxy_secret="portal")
    limited_app = create_app(settings)
    async with limited_app.router.lifespan_context(limited_app):
        transport = httpx.ASGITransport(limited_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client


async def test_sign_in_is_limited_per_email(limited: httpx.AsyncClient) -> None:
    body = {"email": "x@example.com", "password": "wrong"}
    codes = [(await limited.post("/v1/auth/login", json=body)).status_code for _ in range(11)]
    assert codes == [401] * 10 + [429]
    last = await limited.post("/v1/auth/login", json=body)
    assert int(last.headers["retry-after"]) > 0


async def test_only_the_portal_can_name_the_visitor(limited: httpx.AsyncClient) -> None:
    async def attempt(n: int, secret: str) -> int:
        response = await limited.post(
            "/v1/auth/refresh",
            json={"refresh_token": "x"},
            headers={"X-CineWave-Client-IP": f"10.0.0.{n}", "X-CineWave-Proxy-Secret": secret},
        )
        return response.status_code

    await attempt(1, "portal")
    await attempt(2, "portal")
    await attempt(3, "guess")
    await attempt(4, "guess")
    db = limited._transport.app.state.context.db  # type: ignore[attr-defined]
    counts = sorted(r["count"] for r in await db.rate_limits.find().to_list())
    assert counts == [1, 1, 2]
