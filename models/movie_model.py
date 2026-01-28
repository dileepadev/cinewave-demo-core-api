from typing import Optional
from pydantic import BaseModel, Field, ConfigDict
from datetime import date


class Movie(BaseModel):
    id: Optional[str] = Field(None, alias="_id")
    title: str
    description: str
    release_date: date
    poster: str
    duration: int
    genre: list[str]
    language: str
    rating: str

    model_config = ConfigDict(
        validate_by_name=True,
        validate_by_alias=True,
        from_attributes=True
    )
