from typing import Optional
from pydantic import BaseModel, Field, ConfigDict
from datetime import datetime, timezone


class Booking(BaseModel):
    id: Optional[str] = Field(None, alias="_id")
    showtime_id: str
    user_id: str
    seats: list[str]
    status: str
    booking_time: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc))

    model_config = ConfigDict(
        validate_by_name=True,
        validate_by_alias=True,
        serialize_by_alias=True
    )
