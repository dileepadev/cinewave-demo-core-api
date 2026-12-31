import asyncio
from datetime import timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from cinewave_core.db import connect, now
from cinewave_core.deps import Context
from cinewave_core.main import create_app
from cinewave_core.seed import DEMO_EMAIL, DEMO_PASSWORD, clear, seed
from conftest import DATABASE, SignIn, make_settings

MOVIE = {
    "title": "New",
    "description": "Something new.",
    "release_date": "2026-12-01",
    "duration_minutes": 100,
    "genres": ["Drama"],
    "language": "English",
    "rating": "PG",
}
HALL = {"name": "Hall 2", "rows": [{"label": "A", "seats": 5}]}
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 100


@pytest.mark.parametrize("bad_id", ["nonsense", "0" * 24, "%00"])
async def test_unknown_ids_are_404_never_500(api: httpx.AsyncClient, bad_id: str) -> None:
    for path in ("movies/{}", "showtimes/{}/seats", "posters/{}", "showtimes?movie_id={}"):
        response = await api.get(f"/v1/{path.format(bad_id)}")
        if "?" in path and bad_id == "0" * 24:
            assert response.json()["items"] == []
        else:
            assert response.status_code == 404


async def test_times_have_an_offset(api: httpx.AsyncClient, showtime: dict[str, Any]) -> None:
    item = (await api.get("/v1/showtimes")).json()["items"][0]
    assert item["starts_at"].endswith("Z")
    assert item["price"] == {"amount": 150000, "currency": "LKR"}
    assert (item["seats_total"], item["seats_available"]) == (16, 16)


async def test_only_admins_can_write(api: httpx.AsyncClient, sign_in: SignIn, app: FastAPI) -> None:
    customer, viewer = await sign_in(), await sign_in("admin_viewer", demo=True)
    paths = app.openapi()["paths"]
    checked = 0
    for path, methods in paths.items():
        if not path.startswith("/v1/admin"):
            continue
        for method in methods:
            url = path.replace("{", "").replace("}", "")
            assert (await api.request(method, url)).status_code == 401
            assert (await customer.request(method, url)).status_code == 403
            response = await viewer.request(method, url)
            if method == "get":
                assert response.status_code == 200
            else:
                assert (response.status_code, response.json()["code"]) == (403, "read_only")
            checked += 1
    assert checked >= 14


async def test_admin_schedules_a_movie(sign_in: SignIn, api: httpx.AsyncClient) -> None:
    admin = await sign_in("admin")
    movie = (await admin.post("/v1/admin/movies", json=MOVIE)).json()
    hall = (await admin.post("/v1/admin/halls", json=HALL)).json()
    poster = await admin.put(
        f"/v1/admin/movies/{movie['id']}/poster", files={"file": ("p.png", PNG, "text/html")}
    )
    image = await api.get(poster.json()["poster_url"])
    assert (image.content, image.headers["content-type"]) == (PNG, "image/png")
    assert "immutable" in image.headers["cache-control"]

    start = now() + timedelta(days=2)

    async def schedule(minutes: int) -> httpx.Response:
        body = {
            "movie_id": movie["id"],
            "hall_id": hall["id"],
            "starts_at": (start + timedelta(minutes=minutes)).isoformat(),
            "price": 100000,
        }
        return await admin.post("/v1/admin/showtimes", json=body)

    assert (await schedule(0)).status_code == 201
    # 100 minutes of movie and 20 of cleaning
    overlap = await schedule(119)
    assert overlap.json()["code"] == "overlap"
    assert "busy_until" in overlap.json()
    assert (await schedule(120)).status_code == 201
    together = await asyncio.gather(*(schedule(400 + n) for n in range(5)))
    assert sorted(r.status_code for r in together) == [201] + [409] * 4

    assert (await admin.delete(f"/v1/admin/movies/{movie['id']}")).json()["code"] == "in_use"
    assert (await admin.delete(f"/v1/admin/halls/{hall['id']}")).json()["code"] == "in_use"
    bigger = {**HALL, "rows": [{"label": "A", "seats": 9}]}
    resized = await admin.put(f"/v1/admin/halls/{hall['id']}", json=bigger)
    assert resized.json()["code"] == "in_use"

    archived = {**MOVIE, "status": "archived"}
    await admin.put(f"/v1/admin/movies/{movie['id']}", json=archived)
    assert (await api.get(f"/v1/movies/{movie['id']}")).status_code == 404
    assert (await api.get("/v1/movies")).json()["total"] == 0
    assert (await admin.get("/v1/admin/movies")).json()["total"] == 1


@pytest.mark.parametrize(
    ("content", "status"),
    [(b"<svg onload='alert(1)'/>", 415), (PNG + b"0" * 2 * 1024 * 1024, 413)],
)
async def test_poster_checks(
    sign_in: SignIn, showtime: dict[str, Any], content: bytes, status: int
) -> None:
    admin = await sign_in("admin")
    url = f"/v1/admin/movies/{showtime['movie_id']}/poster"
    response = await admin.put(url, files={"file": ("p.png", content, "image/png")})
    assert response.status_code == status


async def test_booked_showtime_cant_be_moved(sign_in: SignIn, showtime: dict[str, Any]) -> None:
    customer, admin = await sign_in(), await sign_in("admin")
    await customer.post("/v1/bookings", json={"showtime_id": showtime["id"], "seats": ["A1"]})
    url = f"/v1/admin/showtimes/{showtime['id']}"
    body = {
        "movie_id": str(showtime["movie_id"]),
        "hall_id": str(showtime["hall_id"]),
        "starts_at": (now() + timedelta(days=5)).isoformat(),
        "price": 1,
    }
    assert (await admin.put(url, json=body)).json()["code"] == "in_use"
    assert (await admin.delete(url)).json()["code"] == "in_use"


async def test_admin_finds_bookings(sign_in: SignIn, showtime: dict[str, Any]) -> None:
    customer, admin = await sign_in(), await sign_in("admin")
    body = {"showtime_id": showtime["id"], "seats": ["A1"]}
    booking = (await customer.post("/v1/bookings", json=body)).json()
    email = customer.headers["X-Test-Email"]
    for params, total in (
        ({"search": booking["reference"].lower()}, 1),
        ({"search": email}, 1),
        ({"search": ".*"}, 0),
        ({"status": "held"}, 1),
        ({"status": "expired"}, 0),
    ):
        found = (await admin.get("/v1/admin/bookings", params=params)).json()
        assert found["total"] == total, params
    assert (await admin.get("/v1/admin/bookings")).json()["items"][0]["customer_email"] == email


async def test_seed_fills_an_empty_database_and_can_repeat(
    ctx: Context, api: httpx.AsyncClient, sign_in: SignIn
) -> None:
    await seed(ctx.db, ctx.settings)
    counts = {c: await ctx.db[c].count_documents({}) for c in ("movies", "halls", "showtimes")}
    assert (counts["movies"], counts["halls"]) == (8, 3)
    assert counts["showtimes"] >= 13 * 12
    await seed(ctx.db, ctx.settings)
    assert counts == {c: await ctx.db[c].count_documents({}) for c in counts}

    body = {"email": DEMO_EMAIL, "password": DEMO_PASSWORD}
    assert (await api.post("/v1/auth/login", json=body)).json()["user"]["is_demo"] is True
    summary = (await (await sign_in("admin_viewer")).get("/v1/admin/summary")).json()
    assert summary["tickets"] == sum(r["tickets"] for r in summary["by_day"]) > 50

    await clear(ctx.db)
    assert await ctx.db.users.count_documents({}) == 0


async def test_refuses_a_database_it_didnt_create() -> None:
    settings = make_settings(mongodb_dbname=f"{DATABASE}_other")
    client = connect(settings)
    db = client[settings.mongodb_dbname]
    await db.movies.insert_one({"title": "Somebody else's"})
    app = create_app(settings)
    try:
        with pytest.raises(RuntimeError, match="already holds collections"):
            async with app.router.lifespan_context(app):
                pass
        assert await db.list_collection_names() == ["movies"]
    finally:
        await client.drop_database(db.name)
        await client.close()


def test_production_needs_secrets() -> None:
    with pytest.raises(ValueError, match="JWT_PRIVATE_KEY"):
        make_settings(environment="production")


async def test_health(api: httpx.AsyncClient) -> None:
    assert (await api.get("/health")).json()["status"] == "ok"
    ready = await api.get("/ready")
    assert ready.json() == {"status": "ok"}
    assert len(ready.headers["x-request-id"]) == 32
