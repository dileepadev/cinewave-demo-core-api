"""What staff see: every booking, refunds to make, and sales."""

import re
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from ..db import now
from ..errors import ApiError
from ..models import (
    AdminBooking,
    BookingStatus,
    Money,
    Page,
    Payment,
    SalesRow,
    ShowtimeOccupancy,
    Summary,
)
from .bookings import bookings_out, get_payment, payment_out
from .catalog import seat_ids
from .common import audit

if TYPE_CHECKING:
    from ..deps import Context


async def list_bookings(
    ctx: Context,
    search: str | None,
    status: BookingStatus | None,
    refund_pending: bool,
    limit: int,
    offset: int,
) -> Page[AdminBooking]:
    db, current = ctx.db, now()
    clauses: list[dict[str, Any]] = []
    if search:
        pattern = {"$regex": re.escape(search.strip()), "$options": "i"}
        people = await db.users.distinct("_id", {"$or": [{"email": pattern}, {"name": pattern}]})
        clauses.append({"$or": [{"reference": pattern}, {"user_id": {"$in": people}}]})
    if status == "expired":
        ended = {"status": "held", "hold_expires_at": {"$lte": current}}
        clauses.append({"$or": [{"status": "expired"}, ended]})
    elif status == "held":
        clauses.append({"status": "held", "hold_expires_at": {"$gt": current}})
    elif status:
        clauses.append({"status": status})
    if refund_pending:
        owed = await db.payments.distinct("booking_id", {"status": "refund_pending"})
        clauses.append({"_id": {"$in": owed}})
    query = {"$and": clauses} if clauses else {}
    cursor = db.bookings.find(query).sort([("created_at", -1), ("_id", -1)])
    rows = await cursor.skip(offset).limit(limit).to_list()
    ids = list({r["user_id"] for r in rows if r["user_id"]})
    users = {u["_id"]: u for u in await db.users.find({"_id": {"$in": ids}}).to_list()}
    items = []
    for row in await bookings_out(ctx, rows):
        customer = users.get(row["user_id"], {})
        items.append(
            AdminBooking.of(
                row, customer_name=customer.get("name"), customer_email=customer.get("email")
            )
        )
    total = await db.bookings.count_documents(query)
    return Page(items=items, total=total, limit=limit, offset=offset)


async def mark_refunded(ctx: Context, admin: dict[str, Any], payment_id: str) -> Payment:
    """For refunds a person made in the provider's own console."""
    payment = await get_payment(ctx, payment_id)
    result = await ctx.db.payments.update_one(
        {"_id": payment["_id"], "status": "refund_pending"},
        {"$set": {"status": "refunded", "refunded_at": now()}},
    )
    if not result.matched_count:
        raise ApiError(409, "not_refundable", "This payment isn't waiting for a refund.")
    await audit(ctx.db, "payment.refunded", admin["_id"], payment_id=payment["_id"])
    return payment_out({**payment, "status": "refunded"})


async def summary(ctx: Context, days: int) -> Summary:
    """Tickets sold in the last `days` days, and how full the next showtimes are."""
    db, current = ctx.db, now()
    sold = {"status": "confirmed", "confirmed_at": {"$gt": current - timedelta(days=days)}}

    async def sales(key: Any, label: Any) -> list[SalesRow]:
        cursor = await db.bookings.aggregate(
            [
                {"$match": sold},
                {
                    "$group": {
                        "_id": key,
                        "label": {"$last": label},
                        "tickets": {"$sum": {"$size": "$seats"}},
                        "revenue": {"$sum": "$total"},
                    }
                },
            ]
        )
        return [
            SalesRow(
                key=str(r["_id"]),
                label=r["label"],
                tickets=r["tickets"],
                revenue=Money(amount=r["revenue"]),
            )
            for r in await cursor.to_list()
        ]

    day = {
        "$dateToString": {
            "date": "$confirmed_at",
            "format": "%Y-%m-%d",
            "timezone": "Asia/Colombo",
        }
    }
    by_day = sorted(await sales(day, day), key=lambda r: r.key)
    by_movie = sorted(
        await sales("$movie_id", "$movie_title"), key=lambda r: (-r.revenue.amount, r.label)
    )

    upcoming = (
        await db.showtimes.find({"starts_at": {"$gt": current}})
        .sort("starts_at", 1)
        .limit(12)
        .to_list()
    )
    halls = {h["_id"]: h for h in await db.halls.find().to_list()}
    cursor = await db.bookings.aggregate(
        [
            {
                "$match": {
                    "status": "confirmed",
                    "showtime_id": {"$in": [s["_id"] for s in upcoming]},
                }
            },
            {
                "$group": {
                    "_id": "$showtime_id",
                    "tickets": {"$sum": {"$size": "$seats"}},
                    "revenue": {"$sum": "$total"},
                }
            },
        ]
    )
    sold_for = {r["_id"]: r for r in await cursor.to_list()}
    titles = {
        m["_id"]: m["title"]
        for m in await db.movies.find({"_id": {"$in": [s["movie_id"] for s in upcoming]}}).to_list()
    }
    by_showtime = [
        ShowtimeOccupancy(
            key=str(s["_id"]),
            label=titles[s["movie_id"]],
            tickets=sold_for.get(s["_id"], {}).get("tickets", 0),
            revenue=Money(amount=sold_for.get(s["_id"], {}).get("revenue", 0)),
            starts_at=s["starts_at"],
            hall_name=halls[s["hall_id"]]["name"],
            seats_total=len(seat_ids(halls[s["hall_id"]])),
        )
        for s in upcoming
    ]
    return Summary(
        revenue=Money(amount=sum(r.revenue.amount for r in by_movie)),
        tickets=sum(r.tickets for r in by_movie),
        refunds_pending=await db.payments.count_documents({"status": "refund_pending"}),
        by_day=by_day,
        by_movie=by_movie,
        by_showtime=by_showtime,
    )
