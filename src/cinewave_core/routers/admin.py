from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, File, Query, UploadFile

from ..deps import AdminWriter, Ctx, admin_reader
from ..models import (
    AdminBooking,
    BookingStatus,
    Hall,
    HallInput,
    Movie,
    MovieInput,
    MovieStatus,
    Page,
    Payment,
    Showtime,
    ShowtimeInput,
    Summary,
)
from ..services import admin, catalog
from ..services.common import audit
from .catalog import Limit, Offset

# Every route needs staff. Routes that change something also ask for an AdminWriter.
router = APIRouter(prefix="/v1/admin", tags=["Admin"], dependencies=[Depends(admin_reader)])


@router.get("/summary")
async def summary(ctx: Ctx, days: Annotated[int, Query(ge=1, le=90)] = 14) -> Summary:
    return await admin.summary(ctx, days)


@router.get("/bookings")
async def bookings(
    ctx: Ctx,
    search: Annotated[str | None, Query(max_length=100)] = None,
    status: BookingStatus | None = None,
    refund_pending: bool = False,
    limit: Limit = 50,
    offset: Offset = 0,
) -> Page[AdminBooking]:
    return await admin.list_bookings(ctx, search, status, refund_pending, limit, offset)


@router.post("/payments/{payment_id}/refunded")
async def refunded(ctx: Ctx, user: AdminWriter, payment_id: str) -> Payment:
    return await admin.mark_refunded(ctx, user, payment_id)


@router.get("/movies")
async def movies(
    ctx: Ctx, status: MovieStatus | None = None, limit: Limit = 50, offset: Offset = 0
) -> Page[Movie]:
    return await catalog.list_movies(ctx.db, status, limit, offset, staff=True)


@router.post("/movies", status_code=201)
async def create_movie(ctx: Ctx, user: AdminWriter, data: MovieInput) -> Movie:
    movie = await catalog.create_movie(ctx.db, data)
    await audit(ctx.db, "movie.created", user["_id"], movie_id=movie.id)
    return movie


@router.put("/movies/{movie_id}")
async def update_movie(ctx: Ctx, user: AdminWriter, movie_id: str, data: MovieInput) -> Movie:
    """A new duration applies to showtimes created from now on."""
    movie = await catalog.update_movie(ctx.db, movie_id, data)
    await audit(ctx.db, "movie.updated", user["_id"], movie_id=movie_id)
    return movie


@router.delete("/movies/{movie_id}", status_code=204)
async def delete_movie(ctx: Ctx, user: AdminWriter, movie_id: str) -> None:
    await catalog.delete_movie(ctx.db, movie_id)
    await audit(ctx.db, "movie.deleted", user["_id"], movie_id=movie_id)


@router.put("/movies/{movie_id}/poster")
async def set_poster(
    ctx: Ctx, user: AdminWriter, movie_id: str, file: Annotated[UploadFile, File()]
) -> Movie:
    # One byte over the limit is enough to know that it's too large.
    content = await file.read(catalog.MAX_POSTER_BYTES + 1)
    movie = await catalog.set_poster(ctx.db, movie_id, content)
    await audit(ctx.db, "movie.poster_changed", user["_id"], movie_id=movie_id)
    return movie


@router.post("/halls", status_code=201)
async def create_hall(ctx: Ctx, user: AdminWriter, data: HallInput) -> Hall:
    hall = await catalog.create_hall(ctx.db, data)
    await audit(ctx.db, "hall.created", user["_id"], hall_id=hall.id)
    return hall


@router.put("/halls/{hall_id}")
async def update_hall(ctx: Ctx, user: AdminWriter, hall_id: str, data: HallInput) -> Hall:
    hall = await catalog.update_hall(ctx.db, hall_id, data)
    await audit(ctx.db, "hall.updated", user["_id"], hall_id=hall_id)
    return hall


@router.delete("/halls/{hall_id}", status_code=204)
async def delete_hall(ctx: Ctx, user: AdminWriter, hall_id: str) -> None:
    await catalog.delete_hall(ctx.db, hall_id)
    await audit(ctx.db, "hall.deleted", user["_id"], hall_id=hall_id)


@router.get("/showtimes")
async def showtimes(
    ctx: Ctx,
    movie_id: str | None = None,
    date: date | None = None,
    limit: Limit = 100,
    offset: Offset = 0,
) -> Page[Showtime]:
    """Like the public list, with past showtimes too."""
    return await catalog.list_showtimes(ctx.db, movie_id, date, limit, offset, staff=True)


@router.post("/showtimes", status_code=201)
async def create_showtime(ctx: Ctx, user: AdminWriter, data: ShowtimeInput) -> Showtime:
    showtime = await catalog.save_showtime(ctx.db, ctx.settings, data)
    await audit(ctx.db, "showtime.created", user["_id"], showtime_id=showtime.id)
    return showtime


@router.put("/showtimes/{showtime_id}")
async def update_showtime(
    ctx: Ctx, user: AdminWriter, showtime_id: str, data: ShowtimeInput
) -> Showtime:
    showtime = await catalog.save_showtime(ctx.db, ctx.settings, data, showtime_id)
    await audit(ctx.db, "showtime.updated", user["_id"], showtime_id=showtime_id)
    return showtime


@router.delete("/showtimes/{showtime_id}", status_code=204)
async def delete_showtime(ctx: Ctx, user: AdminWriter, showtime_id: str) -> None:
    await catalog.delete_showtime(ctx.db, showtime_id)
    await audit(ctx.db, "showtime.deleted", user["_id"], showtime_id=showtime_id)
