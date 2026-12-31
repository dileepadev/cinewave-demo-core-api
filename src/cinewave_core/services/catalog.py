"""Movies, halls, showtimes, seat maps and posters."""

from datetime import UTC, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from bson import ObjectId
from gridfs import NoFile
from gridfs.asynchronous import AsyncGridFSBucket
from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.errors import DuplicateKeyError

from ..config import Settings
from ..db import Database, Document, now
from ..errors import ApiError, not_found
from ..models import (
    Hall,
    HallInput,
    Money,
    Movie,
    MovieInput,
    MovieStatus,
    Page,
    Seat,
    SeatMap,
    SeatMapRow,
    Showtime,
    ShowtimeInput,
)
from .common import object_id

COLOMBO = ZoneInfo("Asia/Colombo")
MAX_POSTER_BYTES = 2 * 1024 * 1024
# Known by their first bytes, not by what the upload claims to be. SVG can carry scripts.
IMAGE_TYPES = {b"\x89PNG\r\n\x1a\n": "image/png", b"\xff\xd8\xff": "image/jpeg"}


def poster_url(movie: Document) -> str | None:
    return f"/v1/posters/{movie['poster_id']}" if movie.get("poster_id") else None


def movie_out(movie: Document) -> Movie:
    released = movie["release_date"].date()
    return Movie.of({**movie, "release_date": released}, poster_url=poster_url(movie))


def seat_ids(hall: Document) -> list[str]:
    return [f"{row['label']}{n}" for row in hall["rows"] for n in range(1, row["seats"] + 1)]


def hall_out(hall: Document) -> Hall:
    return Hall.of(hall, seat_count=len(seat_ids(hall)))


# Movies


async def list_movies(
    db: Database, status: MovieStatus | None, limit: int, offset: int, staff: bool = False
) -> Page[Movie]:
    query: dict[str, Any] = {} if staff else {"status": {"$ne": "archived"}}
    if status:
        query = {"$and": [query, {"status": status}]}
    cursor = db.movies.find(query).sort([("release_date", -1), ("_id", 1)])
    rows = await cursor.skip(offset).limit(limit).to_list()
    total = await db.movies.count_documents(query)
    return Page(items=[movie_out(m) for m in rows], total=total, limit=limit, offset=offset)


async def get_movie(db: Database, movie_id: str) -> Document:
    movie = await db.movies.find_one({"_id": object_id(movie_id, "Movie")})
    if movie is None:
        raise not_found("Movie")
    return movie


def _movie_document(data: MovieInput) -> Document:
    # MongoDB has no date type, so the day is stored as its midnight in UTC.
    return {
        **data.model_dump(),
        "release_date": datetime.combine(data.release_date, time(), UTC),
    }


async def create_movie(db: Database, data: MovieInput) -> Movie:
    movie = _movie_document(data)
    movie["_id"] = (await db.movies.insert_one(movie)).inserted_id
    return movie_out(movie)


async def update_movie(db: Database, movie_id: str, data: MovieInput) -> Movie:
    movie = await get_movie(db, movie_id)
    changes = _movie_document(data)
    await db.movies.update_one({"_id": movie["_id"]}, {"$set": changes})
    return movie_out({**movie, **changes})


async def delete_movie(db: Database, movie_id: str) -> None:
    movie = await get_movie(db, movie_id)
    if await db.showtimes.find_one({"movie_id": movie["_id"]}):
        raise ApiError(409, "in_use", "This movie has showtimes. Archive it instead.")
    await db.movies.delete_one({"_id": movie["_id"]})
    if movie.get("poster_id"):
        await AsyncGridFSBucket(db, "posters").delete(movie["poster_id"])


# Posters


def image_type(content: bytes) -> str | None:
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "image/webp"
    return next((t for magic, t in IMAGE_TYPES.items() if content.startswith(magic)), None)


async def set_poster(db: Database, movie_id: str, content: bytes) -> Movie:
    movie = await get_movie(db, movie_id)
    if len(content) > MAX_POSTER_BYTES:
        raise ApiError(413, "poster_too_large", "The poster can be at most 2 MB.")
    content_type = image_type(content)
    if content_type is None:
        raise ApiError(415, "unsupported_image", "The poster must be a PNG, JPEG or WebP image.")
    bucket = AsyncGridFSBucket(db, "posters")
    poster_id = await bucket.upload_from_stream(
        str(movie["_id"]), content, metadata={"content_type": content_type}
    )
    await db.movies.update_one({"_id": movie["_id"]}, {"$set": {"poster_id": poster_id}})
    if movie.get("poster_id"):
        await bucket.delete(movie["poster_id"])
    return movie_out({**movie, "poster_id": poster_id})


async def read_poster(db: Database, poster_id: str) -> tuple[bytes, str]:
    try:
        stream = await AsyncGridFSBucket(db, "posters").open_download_stream(
            object_id(poster_id, "Poster")
        )
    except NoFile as exc:
        raise not_found("Poster") from exc
    return await stream.read(), (stream.metadata or {})["content_type"]


# Halls


async def list_halls(db: Database) -> list[Hall]:
    return [hall_out(h) for h in await db.halls.find().sort("name", 1).to_list()]


async def get_hall(db: Database, hall_id: str) -> Document:
    hall = await db.halls.find_one({"_id": object_id(hall_id, "Hall")})
    if hall is None:
        raise not_found("Hall")
    return hall


async def create_hall(db: Database, data: HallInput) -> Hall:
    hall = data.model_dump()
    try:
        hall["_id"] = (await db.halls.insert_one(hall)).inserted_id
    except DuplicateKeyError as exc:
        raise ApiError(409, "name_taken", "Another hall has this name.") from exc
    return hall_out(hall)


async def update_hall(db: Database, hall_id: str, data: HallInput) -> Hall:
    hall = await get_hall(db, hall_id)
    changes = data.model_dump()
    if changes["rows"] != hall["rows"] and await db.showtimes.find_one(
        {"hall_id": hall["_id"], "ends_at": {"$gt": now()}}
    ):
        raise ApiError(409, "in_use", "The seats can't change while showtimes are scheduled.")
    try:
        await db.halls.update_one({"_id": hall["_id"]}, {"$set": changes})
    except DuplicateKeyError as exc:
        raise ApiError(409, "name_taken", "Another hall has this name.") from exc
    return hall_out({**hall, **changes})


async def delete_hall(db: Database, hall_id: str) -> None:
    hall = await get_hall(db, hall_id)
    if await db.showtimes.find_one({"hall_id": hall["_id"]}):
        raise ApiError(409, "in_use", "This hall has showtimes.")
    await db.halls.delete_one({"_id": hall["_id"]})


# Showtimes


def active_reservation() -> dict[str, Any]:
    """Confirmed seats have no expiry. MongoDB removes expired holds up to a minute late."""
    return {"$or": [{"expires_at": None}, {"expires_at": {"$gt": now()}}]}


async def _showtimes_out(db: Database, rows: list[Document]) -> list[Showtime]:
    async def by_id(collection: str, key: str) -> dict[ObjectId, Document]:
        ids = list({row[key] for row in rows})
        return {d["_id"]: d for d in await db[collection].find({"_id": {"$in": ids}}).to_list()}

    movies, halls = await by_id("movies", "movie_id"), await by_id("halls", "hall_id")
    taken_cursor = await db.seat_reservations.aggregate(
        [
            {"$match": {"showtime_id": {"$in": [r["_id"] for r in rows]}, **active_reservation()}},
            {"$group": {"_id": "$showtime_id", "count": {"$sum": 1}}},
        ]
    )
    taken = {t["_id"]: t["count"] for t in await taken_cursor.to_list()}
    result = []
    for row in rows:
        hall = halls[row["hall_id"]]
        total = len(seat_ids(hall))
        result.append(
            Showtime.of(
                {**row, "price": Money(amount=row["price"])},
                movie_title=movies[row["movie_id"]]["title"],
                hall_name=hall["name"],
                seats_total=total,
                seats_available=total - taken.get(row["_id"], 0),
            )
        )
    return result


def day_range(day: Any) -> dict[str, datetime]:
    """A calendar day at the cinema, which is in Sri Lanka."""
    start = datetime.combine(day, time(), COLOMBO)
    return {"$gte": start, "$lt": start + timedelta(days=1)}


async def list_showtimes(
    db: Database, movie_id: str | None, day: Any, limit: int, offset: int, staff: bool = False
) -> Page[Showtime]:
    query: dict[str, Any] = {} if staff else {"starts_at": {"$gt": now()}}
    if movie_id:
        query["movie_id"] = object_id(movie_id, "Movie")
    if day:
        query = {"$and": [query, {"starts_at": day_range(day)}]}
    cursor = db.showtimes.find(query).sort([("starts_at", 1), ("_id", 1)])
    rows = await cursor.skip(offset).limit(limit).to_list()
    total = await db.showtimes.count_documents(query)
    items = await _showtimes_out(db, rows)
    return Page(items=items, total=total, limit=limit, offset=offset)


async def get_showtime(db: Database, showtime_id: str) -> Document:
    showtime = await db.showtimes.find_one({"_id": object_id(showtime_id, "Showtime")})
    if showtime is None:
        raise not_found("Showtime")
    return showtime


async def seat_map(db: Database, showtime_id: str) -> SeatMap:
    showtime = await get_showtime(db, showtime_id)
    hall = await db.halls.find_one({"_id": showtime["hall_id"]})
    assert hall is not None  # noqa: S101 - halls with showtimes can't be deleted
    reservations = await db.seat_reservations.find(
        {"showtime_id": showtime["_id"], **active_reservation()}
    ).to_list()
    states = {r["seat"]: "held" if r.get("expires_at") else "booked" for r in reservations}
    rows = [
        SeatMapRow(
            label=row["label"],
            seats=[
                Seat(
                    id=(seat := f"{row['label']}{n}"),
                    number=n,
                    accessible=n in row["accessible"],
                    state=states.get(seat, "available"),  # type: ignore[arg-type]
                )
                for n in range(1, row["seats"] + 1)
            ],
        )
        for row in hall["rows"]
    ]
    return SeatMap(showtime=(await _showtimes_out(db, [showtime]))[0], rows=rows)


async def save_showtime(
    db: Database, settings: Settings, data: ShowtimeInput, showtime_id: str | None = None
) -> Showtime:
    """Create or change a showtime, unless it overlaps another one in the hall."""
    movie, hall = await get_movie(db, data.movie_id), await get_hall(db, data.hall_id)
    if movie["status"] == "archived":
        raise ApiError(409, "movie_archived", "This movie is archived.")
    if data.starts_at <= now():
        raise ApiError(422, "in_the_past", "The showtime must start in the future.")
    existing = await get_showtime(db, showtime_id) if showtime_id else None
    starts_at = data.starts_at.astimezone(UTC)
    document = {
        "movie_id": movie["_id"],
        "hall_id": hall["_id"],
        "starts_at": starts_at,
        # The hall is free again after the movie and the cleaning.
        "ends_at": starts_at
        + timedelta(minutes=movie["duration_minutes"] + settings.cleaning_minutes),
        "price": data.price,
    }

    async def save(session: AsyncClientSession) -> ObjectId:
        # Writing to the hall makes two overlapping requests wait for each other.
        await db.halls.update_one(
            {"_id": hall["_id"]}, {"$inc": {"schedule_version": 1}}, session=session
        )
        clash = await db.showtimes.find_one(
            {
                "_id": {"$ne": existing["_id"] if existing else None},
                "hall_id": hall["_id"],
                "starts_at": {"$lt": document["ends_at"]},
                "ends_at": {"$gt": starts_at},
            },
            session=session,
        )
        if clash:
            raise ApiError(
                409,
                "overlap",
                "The hall is busy at that time.",
                busy_from=clash["starts_at"],
                busy_until=clash["ends_at"],
            )
        if existing is None:
            return (await db.showtimes.insert_one(document, session=session)).inserted_id
        if await db.bookings.find_one({"showtime_id": existing["_id"]}, session=session):
            raise ApiError(409, "in_use", "This showtime already has bookings.")
        # Bookings write to the showtime too, so one can't slip in during this change.
        await db.showtimes.update_one({"_id": existing["_id"]}, {"$set": document}, session=session)
        return existing["_id"]

    async with db.client.start_session() as session:
        saved_id = await session.with_transaction(save)
    return (await _showtimes_out(db, [{**document, "_id": saved_id}]))[0]


async def delete_showtime(db: Database, showtime_id: str) -> None:
    showtime = await get_showtime(db, showtime_id)

    async def delete(session: AsyncClientSession) -> None:
        if await db.bookings.find_one({"showtime_id": showtime["_id"]}, session=session):
            raise ApiError(409, "in_use", "This showtime already has bookings.")
        await db.showtimes.delete_one({"_id": showtime["_id"]}, session=session)

    async with db.client.start_session() as session:
        await session.with_transaction(delete)
