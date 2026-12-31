"""Seat holds, payment and cancellation.

A booking is `held` for ten minutes, then `confirmed` by a payment, `cancelled`, or `expired`.
Each seat of an active booking has one row in `seat_reservations`, and a unique index on
(showtime, seat) lets only one booking have it.
"""

import secrets
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from bson import ObjectId
from pymongo import ReturnDocument
from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.errors import DuplicateKeyError

from ..db import Database, Document, now
from ..errors import ApiError, not_found
from ..logging import log
from ..models import Booking, BookingInput, Checkout, Money, Page, Payment
from .catalog import active_reservation, poster_url, seat_ids
from .common import audit, object_id
from .payments import Notification, Order

if TYPE_CHECKING:
    from ..deps import Context

# No 0/O or 1/I, so a reference can be read aloud.
REFERENCE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"


def new_reference() -> str:
    return "CW-" + "".join(secrets.choice(REFERENCE_ALPHABET) for _ in range(8))


def effective_status(booking: Document, at: datetime) -> str:
    """A hold ends at its time, whether or not anything has written that down yet."""
    if booking["status"] == "held" and booking["hold_expires_at"] <= at:
        return "expired"
    return booking["status"]


def payment_out(payment: Document) -> Payment:
    return Payment.of({**payment, "amount": Money(amount=payment["amount"])})


async def bookings_out(ctx: Context, rows: list[Document]) -> list[dict[str, Any]]:
    """The fields of `Booking`, for each row."""
    db, current = ctx.db, now()
    movie_ids = list({r["movie_id"] for r in rows})
    payment_ids = [r["payment_id"] for r in rows if r.get("payment_id")]
    movies = {m["_id"]: m for m in await db.movies.find({"_id": {"$in": movie_ids}}).to_list()}
    payments = {
        p["_id"]: p for p in await db.payments.find({"_id": {"$in": payment_ids}}).to_list()
    }
    result = []
    for row in rows:
        status = effective_status(row, current)
        cutoff = row["starts_at"] - timedelta(hours=ctx.settings.cancel_cutoff_hours)
        payment = payments.get(row.get("payment_id"))
        result.append(
            {
                **row,
                "status": status,
                "hold_expires_at": row["hold_expires_at"] if status == "held" else None,
                "total": Money(amount=row["total"]),
                "cancellable_until": cutoff,
                "can_cancel": status == "held" or (status == "confirmed" and current < cutoff),
                "poster_url": poster_url(movies.get(row["movie_id"], {})),
                "payment": payment_out(payment) if payment else None,
            }
        )
    return result


async def booking_out(ctx: Context, row: Document) -> Booking:
    return Booking.of((await bookings_out(ctx, [row]))[0])


async def _free_expired(
    db: Database, showtime_id: ObjectId, seats: list[str], session: AsyncClientSession
) -> None:
    """MongoDB's own clean-up can be a minute late. Seats must be free on time."""
    await db.seat_reservations.delete_many(
        {"showtime_id": showtime_id, "seat": {"$in": seats}, "expires_at": {"$lte": now()}},
        session=session,
    )


async def hold(ctx: Context, user: dict[str, Any], data: BookingInput) -> Booking:
    db, settings = ctx.db, ctx.settings
    seats = sorted(set(data.seats), key=lambda s: (s[:1], s[1:].zfill(3)))
    if len(seats) != len(data.seats):
        raise ApiError(422, "duplicate_seats", "Each seat can be chosen once.")
    if len(seats) > settings.max_seats_per_booking:
        raise ApiError(
            422,
            "too_many_seats",
            f"A booking can have at most {settings.max_seats_per_booking} seats.",
        )
    showtime_id = object_id(data.showtime_id, "Showtime")

    async def reserve(session: AsyncClientSession) -> Document:
        # These two writes make concurrent requests wait for each other: one user can't pass the
        # limit on holds twice, and staff can't move the showtime while it is being booked.
        await db.users.update_one(
            {"_id": user["_id"]}, {"$inc": {"holds_made": 1}}, session=session
        )
        showtime = await db.showtimes.find_one_and_update(
            {"_id": showtime_id}, {"$inc": {"holds_made": 1}}, session=session
        )
        if showtime is None:
            raise not_found("Showtime")
        current = now()
        if showtime["starts_at"] <= current:
            raise ApiError(409, "showtime_started", "This showtime has already started.")
        hall = await db.halls.find_one({"_id": showtime["hall_id"]}, session=session)
        movie = await db.movies.find_one({"_id": showtime["movie_id"]}, session=session)
        if hall is None or movie is None:
            raise not_found("Showtime")
        if unknown := set(seats) - set(seat_ids(hall)):
            raise ApiError(
                422, "unknown_seats", f"{hall['name']} has no seat {', '.join(sorted(unknown))}."
            )
        limit = settings.max_active_holds_demo if user["is_demo"] else settings.max_active_holds
        active = await db.bookings.count_documents(
            {"user_id": user["_id"], "status": "held", "hold_expires_at": {"$gt": current}},
            session=session,
        )
        if active >= limit:
            raise ApiError(
                409,
                "too_many_holds",
                f"You already have {active} unpaid bookings. Pay for one or cancel it first.",
            )
        await _free_expired(db, showtime_id, seats, session)
        expires_at = current + timedelta(minutes=settings.hold_minutes)
        booking: Document = {
            "_id": ObjectId(),
            "reference": new_reference(),
            "user_id": user["_id"],
            "showtime_id": showtime_id,
            "movie_id": movie["_id"],
            "seats": seats,
            "total": showtime["price"] * len(seats),
            "status": "held",
            "created_at": current,
            "hold_expires_at": expires_at,
            # Copied, so a ticket keeps saying what was sold.
            "starts_at": showtime["starts_at"],
            "movie_title": movie["title"],
            "hall_name": hall["name"],
        }
        await db.seat_reservations.insert_many(
            [
                {
                    "showtime_id": showtime_id,
                    "seat": seat,
                    "booking_id": booking["_id"],
                    "expires_at": expires_at,
                }
                for seat in seats
            ],
            session=session,
        )
        await db.bookings.insert_one(booking, session=session)
        return booking

    try:
        async with db.client.start_session() as session:
            booking = await session.with_transaction(reserve)
    except Exception as exc:
        # insert_many reports a taken seat as a BulkWriteError with code 11000.
        details = getattr(exc, "details", None) or {}
        codes = {e.get("code") for e in details.get("writeErrors", [])} | {details.get("code")}
        if not isinstance(exc, DuplicateKeyError) and 11000 not in codes:
            raise
        taken = await db.seat_reservations.distinct(
            "seat", {"showtime_id": showtime_id, "seat": {"$in": seats}, **active_reservation()}
        )
        raise ApiError(
            409,
            "seats_taken",
            "Someone else just took one of these seats. Choose other seats.",
            seats=sorted(taken),
        ) from exc
    return await booking_out(ctx, booking)


async def get_own(ctx: Context, user: dict[str, Any], booking_id: str) -> Document:
    """Someone else's booking looks the same as one that doesn't exist."""
    booking = await ctx.db.bookings.find_one(
        {"_id": object_id(booking_id, "Booking"), "user_id": user["_id"]}
    )
    if booking is None:
        raise not_found("Booking")
    return booking


async def list_own(ctx: Context, user: dict[str, Any], limit: int, offset: int) -> Page[Booking]:
    query = {"user_id": user["_id"]}
    cursor = ctx.db.bookings.find(query).sort([("created_at", -1), ("_id", -1)])
    rows = await cursor.skip(offset).limit(limit).to_list()
    items = [Booking.of(b) for b in await bookings_out(ctx, rows)]
    total = await ctx.db.bookings.count_documents(query)
    return Page(items=items, total=total, limit=limit, offset=offset)


async def cancel(ctx: Context, user: dict[str, Any], booking_id: str) -> Booking:
    db = ctx.db
    booking = await get_own(ctx, user, booking_id)

    async def release(session: AsyncClientSession) -> Document:
        row = await db.bookings.find_one({"_id": booking["_id"]}, session=session)
        if row is None:
            raise not_found("Booking")
        current = now()
        status = effective_status(row, current)
        if status not in ("held", "confirmed"):
            raise ApiError(409, "not_cancellable", f"This booking is already {status}.")
        cutoff = timedelta(hours=ctx.settings.cancel_cutoff_hours)
        if status == "confirmed" and current >= row["starts_at"] - cutoff:
            raise ApiError(
                409,
                "too_late_to_cancel",
                f"Tickets can be cancelled until {ctx.settings.cancel_cutoff_hours} hours "
                "before the showtime.",
            )
        await db.seat_reservations.delete_many({"booking_id": row["_id"]}, session=session)
        updated = await db.bookings.find_one_and_update(
            {"_id": row["_id"], "status": row["status"]},
            {"$set": {"status": "cancelled", "cancelled_at": current}},
            return_document=ReturnDocument.AFTER,
            session=session,
        )
        assert updated is not None  # noqa: S101 - read in the same transaction
        return updated

    async with db.client.start_session() as session:
        updated = await session.with_transaction(release)
    if updated.get("payment_id"):
        await _refund(ctx, updated["payment_id"], "Cancelled by the customer")
    await audit(db, "booking.cancelled", user["_id"], booking_id=booking["_id"])
    return await booking_out(ctx, updated)


# Payments


async def checkout(ctx: Context, user: dict[str, Any], booking_id: str) -> Checkout:
    db = ctx.db
    booking = await get_own(ctx, user, booking_id)
    status = effective_status(booking, now())
    if status != "held":
        raise ApiError(409, "not_payable", f"This booking is {status}.")
    payment = await db.payments.find_one(
        {"booking_id": booking["_id"], "provider": ctx.payments.name, "status": "pending"}
    )
    if payment is None:
        payment = {
            "booking_id": booking["_id"],
            "user_id": user["_id"],
            "provider": ctx.payments.name,
            "status": "pending",
            "amount": booking["total"],
            "currency": "LKR",
            "created_at": now(),
        }
        payment["_id"] = (await db.payments.insert_one(payment)).inserted_id
        await db.bookings.update_one(
            {"_id": booking["_id"], "status": "held"}, {"$set": {"payment_id": payment["_id"]}}
        )
    action_url, fields = ctx.payments.checkout(
        Order(
            payment_id=str(payment["_id"]),
            amount=payment["amount"],
            currency=payment["currency"],
            description=f"CineWave {booking['reference']}",
            customer_name=user["name"],
            customer_email=user["email"],
            booking_id=str(booking["_id"]),
        )
    )
    return Checkout(
        payment_id=str(payment["_id"]),
        provider=ctx.payments.name,
        action_url=action_url,
        fields=fields,
    )


async def get_payment(ctx: Context, payment_id: str) -> Document:
    payment = await ctx.db.payments.find_one({"_id": object_id(payment_id, "Payment")})
    if payment is None:
        raise not_found("Payment")
    return payment


async def settle(ctx: Context, message: Notification) -> None:
    """Apply a verified notification. Safe to receive twice, late, or out of order."""
    db = ctx.db
    payment = await get_payment(ctx, message.payment_id)
    if (payment["provider"], payment["amount"], payment["currency"]) != (
        ctx.payments.name,
        message.amount,
        message.currency,
    ):
        await audit(db, "payment.mismatch", payment["user_id"], payment_id=payment["_id"])
        raise ApiError(400, "payment_mismatch", "The amount doesn't match the booking.")
    if message.outcome == "pending":
        return
    if message.outcome == "failed":
        await db.payments.update_one(
            {"_id": payment["_id"], "status": "pending"}, {"$set": {"status": "failed"}}
        )
        return

    paid = {"status": "paid", "provider_payment_id": message.provider_payment_id, "paid_at": now()}
    unpaid = {"_id": payment["_id"], "status": {"$in": ["pending", "failed"]}}

    async def confirm(session: AsyncClientSession) -> str:
        if not (
            await db.payments.update_one(unpaid, {"$set": paid}, session=session)
        ).matched_count:
            return "duplicate"
        booking = await db.bookings.find_one({"_id": payment["booking_id"]}, session=session)
        current = now()
        if booking is None or booking["status"] != "held" or booking["starts_at"] <= current:
            return "refund"
        # A payment can arrive after the hold ended. The seats are still sold if nobody took them.
        await _free_expired(db, booking["showtime_id"], booking["seats"], session)
        kept = await db.seat_reservations.distinct(
            "seat", {"booking_id": booking["_id"]}, session=session
        )
        if missing := [s for s in booking["seats"] if s not in kept]:
            taken = await db.seat_reservations.find_one(
                {"showtime_id": booking["showtime_id"], "seat": {"$in": missing}}, session=session
            )
            if taken:
                await db.bookings.update_one(
                    {"_id": booking["_id"]}, {"$set": {"status": "expired"}}, session=session
                )
                return "refund"
            await db.seat_reservations.insert_many(
                [
                    {
                        "showtime_id": booking["showtime_id"],
                        "seat": seat,
                        "booking_id": booking["_id"],
                    }
                    for seat in missing
                ],
                session=session,
            )
        await db.seat_reservations.update_many(
            {"booking_id": booking["_id"]}, {"$unset": {"expires_at": ""}}, session=session
        )
        await db.bookings.update_one(
            {"_id": booking["_id"]},
            {
                "$set": {
                    "status": "confirmed",
                    "confirmed_at": current,
                    "payment_id": payment["_id"],
                }
            },
            session=session,
        )
        return "confirmed"

    async with db.client.start_session() as session:
        result = await session.with_transaction(confirm)
    log.info("payment", extra={"fields": {"payment_id": str(payment["_id"]), "result": result}})
    if result == "refund":
        await _refund(ctx, payment["_id"], "The booking had already ended")


async def _refund(ctx: Context, payment_id: ObjectId, reason: str) -> None:
    """Record that money is owed before asking the provider, so a crash can't lose it."""
    payment = await ctx.db.payments.find_one_and_update(
        {"_id": payment_id, "status": "paid"}, {"$set": {"status": "refund_pending"}}
    )
    if payment and await ctx.payments.refund(payment["provider_payment_id"], reason):
        await ctx.db.payments.update_one(
            {"_id": payment_id, "status": "refund_pending"},
            {"$set": {"status": "refunded", "refunded_at": now()}},
        )
