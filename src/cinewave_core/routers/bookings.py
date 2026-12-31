from fastapi import APIRouter, Request

from ..deps import Ctx, CurrentUser
from ..errors import ApiError, not_found
from ..models import Booking, BookingInput, Checkout, Page, SimulatedCompletion
from ..services import bookings
from .catalog import Limit, Offset

router = APIRouter(prefix="/v1", tags=["Bookings"])


@router.post("/bookings", status_code=201)
async def hold(ctx: Ctx, user: CurrentUser, data: BookingInput) -> Booking:
    """Hold seats for ten minutes."""
    return await bookings.hold(ctx, user, data)


@router.get("/bookings")
async def list_own(
    ctx: Ctx, user: CurrentUser, limit: Limit = 50, offset: Offset = 0
) -> Page[Booking]:
    return await bookings.list_own(ctx, user, limit, offset)


@router.get("/bookings/{booking_id}")
async def get_own(ctx: Ctx, user: CurrentUser, booking_id: str) -> Booking:
    return await bookings.booking_out(ctx, await bookings.get_own(ctx, user, booking_id))


@router.post("/bookings/{booking_id}/cancel")
async def cancel(ctx: Ctx, user: CurrentUser, booking_id: str) -> Booking:
    return await bookings.cancel(ctx, user, booking_id)


@router.post("/bookings/{booking_id}/checkout", tags=["Payments"])
async def checkout(ctx: Ctx, user: CurrentUser, booking_id: str) -> Checkout:
    return await bookings.checkout(ctx, user, booking_id)


@router.post("/payments/simulated/complete", status_code=204, tags=["Payments"])
async def complete_simulated(ctx: Ctx, user: CurrentUser, data: SimulatedCompletion) -> None:
    """Plays the payment provider. Only there when PAYMENT_PROVIDER is `simulated`."""
    if ctx.payments.name != "simulated":
        raise ApiError(404, "not_found", "Not found.")
    payment = await bookings.get_payment(ctx, data.payment_id)
    if payment["user_id"] != user["_id"]:
        raise not_found("Payment")
    message = ctx.payments.verify(
        {
            **data.model_dump(),
            "amount": str(payment["amount"]),
            "currency": payment["currency"],
        }
    )
    await bookings.settle(ctx, message)


@router.post("/payments/payhere/notify", tags=["Payments"])
async def payhere_notify(ctx: Ctx, request: Request) -> dict[str, str]:
    """Called by PayHere's servers. The signature is the only proof of who is calling."""
    if ctx.payments.name != "payhere":
        raise ApiError(404, "not_found", "Not found.")
    form = await request.form(max_files=0, max_fields=50)
    await bookings.settle(ctx, ctx.payments.verify({k: str(v) for k, v in form.items()}))
    return {"status": "ok"}
