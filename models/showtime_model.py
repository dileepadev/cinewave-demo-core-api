from typing import Optional
from pydantic import BaseModel, Field, ConfigDict
from datetime import datetime


class ShowTime(BaseModel):
    id: Optional[str] = Field(None, alias="_id")
    movie_id: str
    hall_id: str
    start_time: datetime

    model_config = ConfigDict(
        validate_by_name=True,
        validate_by_alias=True,
        from_attributes=True
    )
