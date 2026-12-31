"""Fixed-window counters in MongoDB, so limits hold across restarts and instances."""

from datetime import timedelta

from pymongo import ReturnDocument

from ..db import Database, now
from ..errors import ApiError
from ..security import sha256


async def hit(db: Database, action: str, subject: str, limit: int, window: timedelta) -> None:
    current = now()
    seconds = int(window.total_seconds())
    bucket = int(current.timestamp()) // seconds
    # Hashed, so no address or email is stored.
    key = f"{action}:{sha256(subject)[:32]}:{bucket}"
    row = await db.rate_limits.find_one_and_update(
        {"_id": key},
        {"$inc": {"count": 1}, "$setOnInsert": {"expires_at": current + window}},
        upsert=True,
        return_document=ReturnDocument.AFTER,
    )
    assert row is not None  # noqa: S101 - an upsert returns the document
    if row["count"] > limit:
        retry = seconds - int(current.timestamp()) % seconds
        raise ApiError(
            429,
            "too_many_attempts",
            "Too many attempts. Try again later.",
            headers={"Retry-After": str(retry)},
        )
