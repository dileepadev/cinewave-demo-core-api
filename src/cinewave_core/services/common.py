"""Small helpers the services share."""

from typing import Any

from bson import ObjectId
from bson.errors import InvalidId

from ..db import Database, now
from ..errors import not_found
from ..logging import request_id


def object_id(value: str, what: str) -> ObjectId:
    """An ID that can't exist is simply not found."""
    try:
        return ObjectId(value)
    except InvalidId as exc:
        raise not_found(what) from exc


async def audit(db: Database, event: str, user_id: ObjectId | None = None, **target: Any) -> None:
    await db.audit_log.insert_one(
        {
            "at": now(),
            "event": event,
            "user_id": user_id,
            "request_id": request_id.get(),
            "target": target,
        }
    )
