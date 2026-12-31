"""Tests run against a real MongoDB replica set: the rules under test live in its transactions."""

import os
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from cinewave_core.config import Settings
from cinewave_core.db import connect, now
from cinewave_core.deps import Context
from cinewave_core.main import create_app
from cinewave_core.seed import clear
from cinewave_core.services import accounts

URI = os.environ.get("TEST_MONGODB_URI", "mongodb://127.0.0.1:27017/?directConnection=true")
# One database per run. Building the indexes for every test would take most of the time.
DATABASE = f"cinewave_test_{uuid.uuid4().hex[:10]}"
PASSWORD = "correct horse battery"

type SignIn = Callable[..., Awaitable[httpx.AsyncClient]]


def make_settings(**changes: Any) -> Settings:
    values: dict[str, Any] = {
        "mongodb_uri": URI,
        "mongodb_dbname": DATABASE,
        "hibp_enabled": False,
        "rate_limits_enabled": False,
        "payment_provider": "simulated",
        "environment": "development",
    }
    return Settings(_env_file=None, **{**values, **changes})  # type: ignore[call-arg]


@pytest.fixture(scope="session", autouse=True)
async def drop_database() -> AsyncIterator[None]:
    yield
    client = connect(make_settings())
    await client.drop_database(DATABASE)
    await client.close()


@pytest.fixture
def settings() -> Settings:
    return make_settings()


@pytest.fixture
async def app(settings: Settings) -> AsyncIterator[FastAPI]:
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        await clear(app.state.context.db)
        yield app


@pytest.fixture
def ctx(app: FastAPI) -> Context:
    return app.state.context


@pytest.fixture
async def new_client(app: FastAPI) -> AsyncIterator[Callable[[], httpx.AsyncClient]]:
    clients: list[httpx.AsyncClient] = []

    def make() -> httpx.AsyncClient:
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test")
        clients.append(client)
        return client

    yield make
    for client in clients:
        await client.aclose()


@pytest.fixture
def api(new_client: Callable[[], httpx.AsyncClient]) -> httpx.AsyncClient:
    return new_client()


@pytest.fixture
def sign_in(ctx: Context, new_client: Callable[[], httpx.AsyncClient]) -> SignIn:
    """A client signed in as a new user."""

    async def make(role: str = "customer", demo: bool = False) -> httpx.AsyncClient:
        email = f"{uuid.uuid4().hex[:8]}@example.com"
        password_hash = await accounts.hash_password(PASSWORD)
        await ctx.db.users.insert_one(
            accounts.new_user(email, "Test Person", password_hash, role, demo)
        )
        client = new_client()
        response = await client.post("/v1/auth/login", json={"email": email, "password": PASSWORD})
        client.headers["Authorization"] = f"Bearer {response.json()['access_token']}"
        client.headers["X-Test-Email"] = email
        return client

    return make


@pytest.fixture
async def showtime(ctx: Context) -> dict[str, Any]:
    """A showtime tomorrow, in a hall with seats A1 to A8 and B1 to B8, at 1,500 rupees."""
    movie = {
        "title": "Test Movie",
        "description": "A movie.",
        "release_date": datetime(2026, 1, 1, tzinfo=UTC),
        "duration_minutes": 100,
        "genres": ["Drama"],
        "language": "English",
        "rating": "PG",
        "status": "now_showing",
    }
    hall = {
        "name": "Hall 1",
        "features": [],
        "rows": [
            {"label": "A", "seats": 8, "accessible": [1]},
            {"label": "B", "seats": 8, "accessible": []},
        ],
    }
    await ctx.db.movies.insert_one(movie)
    await ctx.db.halls.insert_one(hall)
    start = now() + timedelta(days=1)
    row: dict[str, Any] = {
        "movie_id": movie["_id"],  # type: ignore[typeddict-item]
        "hall_id": hall["_id"],
        "starts_at": start,
        "ends_at": start + timedelta(minutes=120),
        "price": 150000,
    }
    await ctx.db.showtimes.insert_one(row)
    return {**row, "id": str(row["_id"])}
