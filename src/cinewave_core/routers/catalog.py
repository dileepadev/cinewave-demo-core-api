from datetime import date
from typing import Annotated

from fastapi import APIRouter, Query, Response

from ..deps import Ctx
from ..errors import not_found
from ..models import Hall, Movie, MovieStatus, Page, SeatMap, Showtime
from ..services import catalog

router = APIRouter(prefix="/v1", tags=["Catalog"])

type Limit = Annotated[int, Query(ge=1, le=100)]
type Offset = Annotated[int, Query(ge=0, le=100_000)]


@router.get("/movies")
async def movies(
    ctx: Ctx, status: MovieStatus | None = None, limit: Limit = 50, offset: Offset = 0
) -> Page[Movie]:
    return await catalog.list_movies(ctx.db, status, limit, offset)


@router.get("/movies/{movie_id}")
async def movie(ctx: Ctx, movie_id: str) -> Movie:
    found = await catalog.get_movie(ctx.db, movie_id)
    if found["status"] == "archived":
        raise not_found("Movie")
    return catalog.movie_out(found)


@router.get("/posters/{poster_id}", response_class=Response)
async def poster(ctx: Ctx, poster_id: str) -> Response:
    content, content_type = await catalog.read_poster(ctx.db, poster_id)
    # A new poster gets a new ID, so this one never changes.
    return Response(
        content,
        media_type=content_type,
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@router.get("/halls")
async def halls(ctx: Ctx) -> list[Hall]:
    return await catalog.list_halls(ctx.db)


@router.get("/showtimes")
async def showtimes(
    ctx: Ctx,
    movie_id: str | None = None,
    date: Annotated[date | None, Query(description="A day in Sri Lanka")] = None,
    limit: Limit = 100,
    offset: Offset = 0,
) -> Page[Showtime]:
    """Showtimes that haven't started, soonest first."""
    return await catalog.list_showtimes(ctx.db, movie_id, date, limit, offset)


@router.get("/showtimes/{showtime_id}/seats")
async def seats(ctx: Ctx, showtime_id: str) -> SeatMap:
    return await catalog.seat_map(ctx.db, showtime_id)
