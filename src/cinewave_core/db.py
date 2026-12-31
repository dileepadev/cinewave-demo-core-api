"""MongoDB: the connection, the indexes, and a guard against using someone else's database."""

from datetime import UTC, datetime
from typing import Any

from pymongo import ASCENDING, DESCENDING, AsyncMongoClient, IndexModel
from pymongo.asynchronous.database import AsyncDatabase

from .config import Settings

type Document = dict[str, Any]
type Database = AsyncDatabase[Document]

MARKER = {"_id": "cinewave", "schema": 1}

INDEXES: dict[str, list[IndexModel]] = {
    "users": [
        IndexModel("email", unique=True),
        IndexModel("expires_at", expireAfterSeconds=0),
    ],
    "refresh_tokens": [
        IndexModel("token_hash", unique=True),
        IndexModel("family_id"),
        IndexModel("user_id"),
        IndexModel("expires_at", expireAfterSeconds=0),
    ],
    "rate_limits": [IndexModel("expires_at", expireAfterSeconds=0)],
    "audit_log": [IndexModel("at", expireAfterSeconds=90 * 24 * 3600)],
    "movies": [IndexModel([("status", ASCENDING), ("release_date", DESCENDING)])],
    "halls": [IndexModel("name", unique=True)],
    "showtimes": [
        IndexModel([("hall_id", ASCENDING), ("starts_at", ASCENDING)]),
        IndexModel([("movie_id", ASCENDING), ("starts_at", ASCENDING)]),
        IndexModel("starts_at"),
    ],
    # This index is what makes a double booking impossible.
    "seat_reservations": [
        IndexModel([("showtime_id", ASCENDING), ("seat", ASCENDING)], unique=True),
        IndexModel("booking_id"),
        IndexModel("expires_at", expireAfterSeconds=0),
    ],
    "bookings": [
        IndexModel("reference", unique=True),
        IndexModel([("user_id", ASCENDING), ("created_at", DESCENDING)]),
        IndexModel([("showtime_id", ASCENDING), ("status", ASCENDING)]),
        IndexModel([("created_at", DESCENDING)]),
    ],
    "payments": [
        IndexModel("booking_id"),
        IndexModel([("status", ASCENDING), ("created_at", DESCENDING)]),
        IndexModel(
            [("provider", ASCENDING), ("provider_payment_id", ASCENDING)],
            unique=True,
            partialFilterExpression={"provider_payment_id": {"$type": "string"}},
        ),
    ],
}


def now() -> datetime:
    """The current time in UTC, at the millisecond precision MongoDB stores."""
    value = datetime.now(UTC)
    return value.replace(microsecond=value.microsecond // 1000 * 1000)


def connect(settings: Settings) -> AsyncMongoClient[Document]:
    return AsyncMongoClient(
        settings.mongodb_uri.get_secret_value(), tz_aware=True, serverSelectionTimeoutMS=5000
    )


async def prepare(db: Database) -> None:
    """Create the indexes, after checking that this database is ours."""
    if await db.meta.find_one({"_id": MARKER["_id"]}) is None:
        if existing := await db.list_collection_names():
            raise RuntimeError(
                f"The database '{db.name}' already holds collections this API didn't create "
                f"({', '.join(sorted(existing)[:5])}). Set MONGODB_DBNAME to a new name."
            )
        await db.meta.insert_one(dict(MARKER))
    for collection, indexes in INDEXES.items():
        await db[collection].create_indexes(indexes)
