"""Demo data. Every movie here is made up, and so are its posters."""

import random
from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta
from importlib.resources import files
from typing import Any

from .config import Settings
from .db import Database, now
from .models import HallInput, MovieInput, SeatRow
from .services import accounts, catalog
from .services.bookings import new_reference
from .services.catalog import COLOMBO, seat_ids

DEMO_EMAIL, DEMO_PASSWORD = "demo@cinewave.example", "cinewave-demo"
STAFF_EMAIL, STAFF_PASSWORD = "staff@cinewave.example", "cinewave-staff"
DAYS = 14
SLOTS = (time(10, 30), time(13, 45), time(17, 0), time(20, 15))

type Row = tuple[str, str, int, int, list[str], str, str]

# Poster, title, minutes, days since release, genres, language, rating
MOVIES: list[tuple[Row, str]] = [
    (
        ("last-tide", "The Last Tide", 118, 12, ["Drama", "Thriller"], "English", "PG-13"),
        "The keeper of a lighthouse due to be switched off gets one more storm, and one more ship "
        "that shouldn't be there.",
    ),
    (
        ("monsoon-letters", "Monsoon Letters", 126, 20, ["Romance", "Drama"], "Sinhala", "PG"),
        "A postman in Galle finds a sack of letters lost in the 1978 rains, and sets out to "
        "deliver every one of them.",
    ),
    (
        ("neon-district", "Neon District", 134, 6, ["Science Fiction", "Crime"], "English", "R"),
        "In a city where every face is filed, a detective is hired to find the one woman no camera "
        "has ever seen.",
    ),
    (
        ("kitchen-of-ghosts", "Kitchen of Ghosts", 102, 27, ["Comedy", "Horror"], "Tamil", "PG-13"),
        "A failing restaurant in Jaffna gets its first good review, for a dish that nobody on the "
        "staff cooked.",
    ),
    (
        ("orbit-nine", "Orbit Nine", 141, 3, ["Science Fiction", "Adventure"], "English", "PG-13"),
        "Nine people live on a station with a lifeboat for eight. Then the lifeboat's launch "
        "countdown starts by itself.",
    ),
    (
        ("paper-elephants", "Paper Elephants", 94, 9, ["Animation", "Family"], "English", "G"),
        "Two origami elephants blow out of a classroom window and have to cross Colombo before it "
        "rains.",
    ),
    (
        ("second-innings", "Second Innings", 121, -16, ["Sport", "Comedy"], "Sinhala", "PG"),
        "A retired umpire talks his old village team into one last match, forty years after the "
        "decision that split them.",
    ),
    (
        ("quiet-frequency", "Quiet Frequency", 109, -30, ["Mystery", "Thriller"], "English", "PG"),
        "A radio operator on a night shift logs a signal that answers her questions a minute "
        "before she asks them.",
    ),
]


def _rows(labels: str, seats: int, accessible: Iterable[int]) -> list[SeatRow]:
    """The front row has the accessible seats."""
    return [
        SeatRow(label=label, seats=seats, accessible=list(accessible) if i == 0 else [])
        for i, label in enumerate(labels)
    ]


HALLS = [
    HallInput(
        name="Aurora",
        features=["4K laser", "Dolby Atmos"],
        rows=_rows("ABCDEFGH", 12, (1, 2, 11, 12)),
    ),
    HallInput(name="Lagoon", features=["4K laser", "Recliners"], rows=_rows("ABCDEF", 10, (1, 10))),
    HallInput(name="Studio", features=["Small hall"], rows=_rows("ABCD", 8, (1, 8))),
]
# Cents per seat
PRICES = {"Aurora": 1800_00, "Lagoon": 1500_00, "Studio": 1200_00}


async def clear(db: Database) -> None:
    """Empty every collection. The caller has already checked that the database is ours."""
    for name in await db.list_collection_names():
        if name != "meta" and not name.startswith("system."):
            await db[name].delete_many({})


async def _account(
    db: Database, email: str, name: str, password: str, role: str, demo: bool
) -> None:
    if await db.users.find_one({"email": email.lower()}) is None:
        password_hash = await accounts.hash_password(password)
        await db.users.insert_one(accounts.new_user(email, name, password_hash, role, demo))


async def _movies(db: Database, today: date) -> None:
    posters = files("cinewave_core") / "posters"
    for (poster, title, minutes, age, genres, language, rating), text in MOVIES:
        movie = await catalog.create_movie(
            db,
            MovieInput(
                title=title,
                description=text,
                release_date=today - timedelta(days=age),
                duration_minutes=minutes,
                genres=genres,
                language=language,
                rating=rating,
                status="now_showing" if age >= 0 else "coming_soon",
            ),
        )
        await catalog.set_poster(db, movie.id, (posters / f"{poster}.webp").read_bytes())


async def _showtimes(db: Database, settings: Settings, today: date) -> int:
    """Fill the free slots of the next two weeks."""
    movies = await db.movies.find({"status": "now_showing"}).sort("_id", 1).to_list()
    halls = await db.halls.find({"name": {"$in": list(PRICES)}}).sort("name", 1).to_list()
    current, added = now(), 0
    for day in range(DAYS):
        for h, hall in enumerate(halls):
            for s, slot in enumerate(SLOTS):
                movie = movies[(day + h * 2 + s) % len(movies)]
                start = datetime.combine(today + timedelta(days=day), slot, COLOMBO).astimezone(UTC)
                minutes = movie["duration_minutes"] + settings.cleaning_minutes
                end = start + timedelta(minutes=minutes)
                busy = {
                    "hall_id": hall["_id"],
                    "starts_at": {"$lt": end},
                    "ends_at": {"$gt": start},
                }
                if start <= current or await db.showtimes.find_one(busy):
                    continue
                await db.showtimes.insert_one(
                    {
                        "movie_id": movie["_id"],
                        "hall_id": hall["_id"],
                        "starts_at": start,
                        "ends_at": end,
                        "price": PRICES[hall["name"]],
                    }
                )
                added += 1
    return added


async def _sales(db: Database) -> None:
    """Past sales to nobody in particular, so the dashboard and seat maps aren't empty."""
    rng = random.Random(2026)  # noqa: S311 - sample data
    current = now()
    halls = {h["_id"]: h for h in await db.halls.find().to_list()}
    movies = {m["_id"]: m for m in await db.movies.find().to_list()}
    for showtime in await db.showtimes.find().sort("starts_at", 1).limit(60).to_list():
        hall = halls[showtime["hall_id"]]
        free = seat_ids(hall)
        for _ in range(rng.randint(1, 7)):
            size = rng.randint(1, 5)
            start = rng.randrange(len(free) - size)
            seats, free = free[start : start + size], free[:start] + free[start + size :]
            sold_at = current - timedelta(minutes=rng.randint(5, 7 * 24 * 60))
            booking: dict[str, Any] = {
                "reference": new_reference(),
                "user_id": None,
                "showtime_id": showtime["_id"],
                "movie_id": showtime["movie_id"],
                "seats": seats,
                "total": showtime["price"] * len(seats),
                "status": "confirmed",
                "created_at": sold_at,
                "confirmed_at": sold_at,
                "hold_expires_at": sold_at + timedelta(minutes=10),
                "starts_at": showtime["starts_at"],
                "movie_title": movies[showtime["movie_id"]]["title"],
                "hall_name": hall["name"],
            }
            booking["_id"] = (await db.bookings.insert_one(booking)).inserted_id
            await db.seat_reservations.insert_many(
                [
                    {"showtime_id": showtime["_id"], "seat": s, "booking_id": booking["_id"]}
                    for s in seats
                ]
            )


async def seed(db: Database, settings: Settings) -> list[str]:
    """Add what is missing. Running it again only adds the newest days."""
    today = now().astimezone(COLOMBO).date()
    await _account(db, DEMO_EMAIL, "Demo Customer", DEMO_PASSWORD, "customer", demo=True)
    await _account(db, STAFF_EMAIL, "Demo Staff", STAFF_PASSWORD, "admin_viewer", demo=True)
    report = [
        f"Demo customer: {DEMO_EMAIL} / {DEMO_PASSWORD}",
        f"Demo staff (read-only): {STAFF_EMAIL} / {STAFF_PASSWORD}",
    ]
    if settings.owner_password and (password := settings.owner_password.get_secret_value()):
        await _account(db, settings.owner_email, "Owner", password, "admin", demo=False)
        report.append(f"Owner: {settings.owner_email}")
    empty = await db.movies.find_one() is None
    if empty:
        for hall in HALLS:
            await catalog.create_hall(db, hall)
        await _movies(db, today)
    report.append(f"Showtimes added: {await _showtimes(db, settings, today)}")
    if empty:
        await _sales(db)
    return report
