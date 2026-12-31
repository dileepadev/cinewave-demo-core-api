import asyncio
from datetime import timedelta
from typing import Any

import httpx
import pytest
from bson import ObjectId

from cinewave_core.db import now
from cinewave_core.deps import Context
from conftest import SignIn

type Show = dict[str, Any]


async def hold(client: httpx.AsyncClient, show: Show, *seats: str) -> httpx.Response:
    return await client.post("/v1/bookings", json={"showtime_id": show["id"], "seats": list(seats)})


async def pay(
    client: httpx.AsyncClient, booking: dict[str, Any], outcome: str = "paid"
) -> httpx.Response:
    checkout = (await client.post(f"/v1/bookings/{booking['id']}/checkout")).json()
    return await client.post(
        "/v1/payments/simulated/complete", json={**checkout["fields"], "outcome": outcome}
    )


async def seat_state(client: httpx.AsyncClient, show: Show, seat: str) -> str:
    rows = (await client.get(f"/v1/showtimes/{show['id']}/seats")).json()["rows"]
    return next(s["state"] for row in rows for s in row["seats"] if s["id"] == seat)


async def end_hold(ctx: Context, booking: dict[str, Any], keep_rows: bool = True) -> None:
    past = {"$set": {"hold_expires_at": now() - timedelta(seconds=1)}}
    booking_id = ObjectId(booking["id"])
    await ctx.db.bookings.update_one({"_id": booking_id}, past)
    if keep_rows:
        expired = {"$set": {"expires_at": now() - timedelta(seconds=1)}}
        await ctx.db.seat_reservations.update_many({"booking_id": booking_id}, expired)
    else:
        await ctx.db.seat_reservations.delete_many({"booking_id": booking_id})


async def test_hold_pay_and_cancel(sign_in: SignIn, showtime: Show) -> None:
    client = await sign_in()
    held = await hold(client, showtime, "B2", "A10"[:2])
    assert held.status_code == 201
    booking = held.json()
    assert booking["status"] == "held"
    assert booking["seats"] == ["A1", "B2"]
    assert booking["total"] == {"amount": 300000, "currency": "LKR"}
    assert await seat_state(client, showtime, "A1") == "held"

    assert (await pay(client, booking)).status_code == 204
    booking = (await client.get(f"/v1/bookings/{booking['id']}")).json()
    assert (booking["status"], booking["payment"]["status"]) == ("confirmed", "paid")
    assert await seat_state(client, showtime, "A1") == "booked"

    cancelled = (await client.post(f"/v1/bookings/{booking['id']}/cancel")).json()
    assert (cancelled["status"], cancelled["payment"]["status"]) == ("cancelled", "refunded")
    assert await seat_state(client, showtime, "A1") == "available"


async def test_only_one_of_many_simultaneous_holds_wins(sign_in: SignIn, showtime: Show) -> None:
    clients = await asyncio.gather(*(sign_in() for _ in range(12)))
    results = await asyncio.gather(*(hold(c, showtime, "A3", "A4") for c in clients))
    codes = sorted(r.status_code for r in results)
    assert codes == [201] + [409] * 11
    refused = next(r.json() for r in results if r.status_code == 409)
    assert refused["code"] == "seats_taken"
    assert refused["seats"] == ["A3", "A4"]


async def test_partly_taken_seats_reserve_nothing(sign_in: SignIn, showtime: Show) -> None:
    first, second = await sign_in(), await sign_in()
    await hold(first, showtime, "A2")
    assert (await hold(second, showtime, "A1", "A2")).status_code == 409
    assert await seat_state(second, showtime, "A1") == "available"


async def test_limit_on_holds_survives_simultaneous_requests(
    sign_in: SignIn, showtime: Show
) -> None:
    client = await sign_in()
    results = await asyncio.gather(*(hold(client, showtime, f"B{n}") for n in range(1, 7)))
    assert sorted(r.status_code for r in results) == [201] * 2 + [409] * 4


@pytest.mark.parametrize(
    ("seats", "code"),
    [
        (["Z9"], "unknown_seats"),
        (["A1", "A1"], "duplicate_seats"),
        ([f"A{n}" for n in range(1, 8)], "too_many_seats"),
        ([], "invalid_request"),
    ],
)
async def test_invalid_seats(sign_in: SignIn, showtime: Show, seats: list[str], code: str) -> None:
    response = await hold(await sign_in(), showtime, *seats)
    assert (response.status_code, response.json()["code"]) == (422, code)


async def test_no_booking_after_the_start(sign_in: SignIn, showtime: Show, ctx: Context) -> None:
    started = {"$set": {"starts_at": now() - timedelta(minutes=1)}}
    await ctx.db.showtimes.update_one({"_id": showtime["_id"]}, started)
    response = await hold(await sign_in(), showtime, "A1")
    assert response.json()["code"] == "showtime_started"


async def test_expired_hold_frees_its_seats_at_once(
    sign_in: SignIn, showtime: Show, ctx: Context
) -> None:
    first, second = await sign_in(), await sign_in()
    booking = (await hold(first, showtime, "A5")).json()
    await end_hold(ctx, booking)
    assert await seat_state(second, showtime, "A5") == "available"
    assert (await first.get(f"/v1/bookings/{booking['id']}")).json()["status"] == "expired"
    assert (await first.post(f"/v1/bookings/{booking['id']}/checkout")).status_code == 409
    assert (await hold(second, showtime, "A5")).status_code == 201


async def test_nobody_else_can_see_or_touch_a_booking(sign_in: SignIn, showtime: Show) -> None:
    owner, stranger = await sign_in(), await sign_in()
    booking = (await hold(owner, showtime, "A1")).json()
    checkout = (await owner.post(f"/v1/bookings/{booking['id']}/checkout")).json()
    url = f"/v1/bookings/{booking['id']}"
    for response in (
        await stranger.get(url),
        await stranger.post(f"{url}/cancel"),
        await stranger.post(f"{url}/checkout"),
        await stranger.post(
            "/v1/payments/simulated/complete", json={**checkout["fields"], "outcome": "paid"}
        ),
    ):
        assert response.status_code == 404
    assert (await stranger.get("/v1/bookings")).json() == {
        "items": [],
        "total": 0,
        "limit": 50,
        "offset": 0,
    }


async def test_booking_needs_sign_in(api: httpx.AsyncClient, showtime: Show) -> None:
    assert (await hold(api, showtime, "A1")).status_code == 401
    assert (await api.get("/v1/bookings")).status_code == 401


async def test_no_cancelling_close_to_the_start(
    sign_in: SignIn, showtime: Show, ctx: Context
) -> None:
    client = await sign_in()
    booking = (await hold(client, showtime, "A1")).json()
    await pay(client, booking)
    soon = {"$set": {"starts_at": now() + timedelta(minutes=119)}}
    await ctx.db.bookings.update_one({"_id": ObjectId(booking["id"])}, soon)
    assert (await client.get(f"/v1/bookings/{booking['id']}")).json()["can_cancel"] is False
    response = await client.post(f"/v1/bookings/{booking['id']}/cancel")
    assert response.json()["code"] == "too_late_to_cancel"


async def test_failed_payment_can_be_tried_again(sign_in: SignIn, showtime: Show) -> None:
    client = await sign_in()
    booking = (await hold(client, showtime, "A1")).json()
    await pay(client, booking, "failed")
    failed = (await client.get(f"/v1/bookings/{booking['id']}")).json()
    assert (failed["status"], failed["payment"]["status"]) == ("held", "failed")
    await pay(client, booking)
    assert (await client.get(f"/v1/bookings/{booking['id']}")).json()["status"] == "confirmed"


async def test_tampered_completion_is_refused(sign_in: SignIn, showtime: Show) -> None:
    client = await sign_in()
    booking = (await hold(client, showtime, "A1")).json()
    checkout = (await client.post(f"/v1/bookings/{booking['id']}/checkout")).json()
    body = {**checkout["fields"], "signature": "0" * 64, "outcome": "paid"}
    response = await client.post("/v1/payments/simulated/complete", json=body)
    assert response.json()["code"] == "bad_signature"
    assert (await client.get(f"/v1/bookings/{booking['id']}")).json()["status"] == "held"


@pytest.mark.parametrize("keep_rows", [True, False])
async def test_late_payment_still_gets_free_seats(
    sign_in: SignIn, showtime: Show, ctx: Context, keep_rows: bool
) -> None:
    client = await sign_in()
    booking = (await hold(client, showtime, "A1", "A2")).json()
    checkout = (await client.post(f"/v1/bookings/{booking['id']}/checkout")).json()
    await end_hold(ctx, booking, keep_rows)
    body = {**checkout["fields"], "outcome": "paid"}
    await client.post("/v1/payments/simulated/complete", json=body)
    assert (await client.get(f"/v1/bookings/{booking['id']}")).json()["status"] == "confirmed"
    assert await seat_state(client, showtime, "A2") == "booked"


async def test_late_payment_for_resold_seats_is_refunded(
    sign_in: SignIn, showtime: Show, ctx: Context
) -> None:
    late, quick = await sign_in(), await sign_in()
    booking = (await hold(late, showtime, "A1", "A2")).json()
    checkout = (await late.post(f"/v1/bookings/{booking['id']}/checkout")).json()
    await end_hold(ctx, booking)
    resold = (await hold(quick, showtime, "A2")).json()
    body = {**checkout["fields"], "outcome": "paid"}
    assert (await late.post("/v1/payments/simulated/complete", json=body)).status_code == 204
    lost = (await late.get(f"/v1/bookings/{booking['id']}")).json()
    assert (lost["status"], lost["payment"]["status"]) == ("expired", "refunded")
    await pay(quick, resold)
    assert (await quick.get(f"/v1/bookings/{resold['id']}")).json()["status"] == "confirmed"


async def test_payment_after_cancelling_is_refunded(sign_in: SignIn, showtime: Show) -> None:
    client = await sign_in()
    booking = (await hold(client, showtime, "A1")).json()
    checkout = (await client.post(f"/v1/bookings/{booking['id']}/checkout")).json()
    await client.post(f"/v1/bookings/{booking['id']}/cancel")
    body = {**checkout["fields"], "outcome": "paid"}
    await client.post("/v1/payments/simulated/complete", json=body)
    after = (await client.get(f"/v1/bookings/{booking['id']}")).json()
    assert (after["status"], after["payment"]["status"]) == ("cancelled", "refunded")
