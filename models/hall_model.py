from typing import Optional
from pydantic import BaseModel, Field, ConfigDict


class Hall(BaseModel):
    id: Optional[str] = Field(None, alias="_id")
    name: str
    seats: list[str]

    model_config = ConfigDict(
        validate_by_name=True,
        validate_by_alias=True,
        from_attributes=True
    )
