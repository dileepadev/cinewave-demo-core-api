import hashlib
from typing import Any

import httpx
import pytest

from cinewave_core.config import Settings
from cinewave_core.deps import Context
from conftest import SignIn, make_settings

SECRET = "sandbox-secret"


def md5(value: str) -> str:
    return hashlib.md5(value.encode()).hexdigest().upper()


@pytest.fixture
def settings() -> Settings:
    return make_settings(
        payment_provider="payhere", payhere_merchant_id="1211149", payhere_merchant_secret=SECRET
    )


def notification(order_id: str, **changes: str) -> dict[str, str]:
    data = {
        "merchant_id": "1211149",
        "order_id": order_id,
        "payment_id": "320025000001",
        "payhere_amount": "3000.00",
        "payhere_currency": "LKR",
        "status_code": "2",
        **changes,
    }
    signed = "".join(
        data[k]
        for k in ("merchant_id", "order_id", "payhere_amount", "payhere_currency", "status_code")
    )
    return {"md5sig": md5(signed + md5(SECRET)), **data}


@pytest.fixture
async def order(sign_in: SignIn, showtime: dict[str, Any]) -> Any:
    client = await sign_in()
    body = {"showtime_id": showtime["id"], "seats": ["A1", "A2"]}
    booking = (await client.post("/v1/bookings", json=body)).json()
    checkout = (await client.post(f"/v1/bookings/{booking['id']}/checkout")).json()

    async def status() -> tuple[str, str]:
        row = (await client.get(f"/v1/bookings/{booking['id']}")).json()
        return row["status"], row["payment"]["status"]

    return checkout, status


async def notify(api: httpx.AsyncClient, data: dict[str, str]) -> int:
    return (await api.post("/v1/payments/payhere/notify", data=data)).status_code


async def test_checkout_is_signed_on_the_server(order: Any) -> None:
    checkout, _ = order
    fields = checkout["fields"]
    assert checkout["action_url"] == "https://sandbox.payhere.lk/pay/checkout"
    assert fields["amount"] == "3000.00"
    assert fields["hash"] == md5(f"1211149{checkout['payment_id']}3000.00LKR{md5(SECRET)}")
    assert SECRET not in str(checkout)


async def test_notification_confirms_once(api: httpx.AsyncClient, order: Any, ctx: Context) -> None:
    checkout, status = order
    data = notification(checkout["payment_id"])
    assert [await notify(api, data) for _ in range(3)] == [200, 200, 200]
    assert await status() == ("confirmed", "paid")
    assert await ctx.db.payments.count_documents({}) == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"md5sig": "0" * 32},
        {"payhere_amount": "1.00"},
        {"payhere_amount": "nonsense"},
        {"payhere_currency": "USD"},
        {"merchant_id": "999"},
    ],
)
async def test_false_notifications_confirm_nothing(
    api: httpx.AsyncClient, order: Any, changes: dict[str, str]
) -> None:
    checkout, status = order
    assert await notify(api, notification(checkout["payment_id"], **changes)) == 400
    assert await status() == ("held", "pending")


async def test_changed_after_signing(api: httpx.AsyncClient, order: Any) -> None:
    checkout, status = order
    failed = notification(checkout["payment_id"], status_code="-2")
    assert await notify(api, {**failed, "status_code": "2"}) == 400
    assert await notify(api, {}) == 400
    assert await status() == ("held", "pending")


@pytest.mark.parametrize(("code", "payment"), [("0", "pending"), ("-1", "failed")])
async def test_other_outcomes(api: httpx.AsyncClient, order: Any, code: str, payment: str) -> None:
    checkout, status = order
    assert await notify(api, notification(checkout["payment_id"], status_code=code)) == 200
    assert await status() == ("held", payment)


async def test_refund_waits_for_staff_without_api_access(
    api: httpx.AsyncClient, order: Any, ctx: Context, sign_in: SignIn
) -> None:
    checkout, status = order
    await notify(api, notification(checkout["payment_id"]))
    booking = await ctx.db.bookings.find_one()
    assert booking is not None
    await ctx.db.bookings.update_one({}, {"$set": {"status": "cancelled"}})
    # A second payment for a booking that has already ended.
    await ctx.db.payments.update_one({}, {"$set": {"status": "pending"}})
    await notify(api, notification(checkout["payment_id"]))
    assert await status() == ("cancelled", "refund_pending")

    admin = await sign_in("admin")
    owed = (await admin.get("/v1/admin/bookings", params={"refund_pending": True})).json()
    assert owed["total"] == 1
    url = f"/v1/admin/payments/{checkout['payment_id']}/refunded"
    assert (await admin.post(url)).json()["status"] == "refunded"
    assert (await admin.post(url)).status_code == 409


async def test_simulated_payments_are_off(sign_in: SignIn) -> None:
    client = await sign_in()
    body = {"payment_id": "0" * 24, "signature": "x", "outcome": "paid"}
    assert (await client.post("/v1/payments/simulated/complete", json=body)).status_code == 404
