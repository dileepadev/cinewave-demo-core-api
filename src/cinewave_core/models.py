"""What the API accepts and returns."""

from datetime import date, datetime
from typing import Annotated, Any, Literal, Self

from bson import ObjectId
from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
    model_validator,
)

type Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
type Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
type Password = Annotated[str, Field(min_length=10, max_length=128)]
type Role = Literal["customer", "admin", "admin_viewer"]
type MovieStatus = Literal["now_showing", "coming_soon", "archived"]
type BookingStatus = Literal["held", "confirmed", "cancelled", "expired"]
type PaymentStatus = Literal["pending", "paid", "failed", "refund_pending", "refunded"]
type SeatState = Literal["available", "held", "booked"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Output(BaseModel):
    @classmethod
    def of(cls, document: dict[str, Any], **extra: Any) -> Self:
        """Build from a MongoDB document: `_id` becomes `id`, and ObjectIds become strings."""
        data = {**document, **extra}
        if "_id" in data:
            data["id"] = data.pop("_id")
        return cls.model_validate(
            {k: str(v) if isinstance(v, ObjectId) else v for k, v in data.items()}
        )


class Money(BaseModel):
    """`amount` is in cents: 150000 LKR is 1,500 rupees."""

    amount: int
    currency: Literal["LKR"] = "LKR"


class Page[T](BaseModel):
    items: list[T]
    total: int
    limit: int
    offset: int


# Accounts


class Credentials(Input):
    email: EmailStr
    password: Annotated[str, Field(max_length=128)]


class Registration(Input):
    email: EmailStr
    name: Name
    password: Password


class RefreshRequest(Input):
    refresh_token: Annotated[str, Field(max_length=200)]


class ProfileUpdate(Input):
    name: Name | None = None
    current_password: Annotated[str, Field(max_length=128)] | None = None
    new_password: Password | None = None

    @model_validator(mode="after")
    def check_password_pair(self) -> Self:
        if self.new_password and not self.current_password:
            raise ValueError("current_password is required to set a new password")
        return self


class User(Output):
    id: str
    email: str
    name: str
    role: Role
    is_demo: bool
    created_at: datetime
    expires_at: datetime | None = None


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105
    expires_in: int
    user: User


# Catalog


class MovieInput(Input):
    title: Name
    description: Text
    release_date: date
    duration_minutes: Annotated[int, Field(ge=1, le=600)]
    genres: Annotated[list[Name], Field(min_length=1, max_length=6)]
    language: Name
    rating: Name
    status: MovieStatus = "now_showing"


class Movie(Output):
    id: str
    title: str
    description: str
    release_date: date
    duration_minutes: int
    genres: list[str]
    language: str
    rating: str
    status: MovieStatus
    poster_url: str | None = None


class SeatRow(Input):
    label: Annotated[str, StringConstraints(pattern=r"^[A-Z]$")]
    seats: Annotated[int, Field(ge=1, le=30)]
    accessible: list[int] = []

    @model_validator(mode="after")
    def check_accessible(self) -> Self:
        if any(n < 1 or n > self.seats for n in self.accessible):
            raise ValueError("accessible seats must be numbers of seats in the row")
        return self


class HallInput(Input):
    name: Name
    features: Annotated[list[Name], Field(max_length=8)] = []
    rows: Annotated[list[SeatRow], Field(min_length=1, max_length=26)]

    @model_validator(mode="after")
    def check_labels(self) -> Self:
        if len({row.label for row in self.rows}) != len(self.rows):
            raise ValueError("each row needs its own label")
        return self


class Hall(Output):
    id: str
    name: str
    features: list[str]
    rows: list[SeatRow]
    seat_count: int


class ShowtimeInput(Input):
    movie_id: str
    hall_id: str
    starts_at: AwareDatetime
    price: Annotated[int, Field(ge=0, le=100_000_00, description="Cents (LKR) per seat")]


class Showtime(Output):
    id: str
    movie_id: str
    movie_title: str
    hall_id: str
    hall_name: str
    starts_at: datetime
    ends_at: datetime
    price: Money
    seats_total: int
    seats_available: int


class Seat(BaseModel):
    id: str
    number: int
    accessible: bool
    state: SeatState


class SeatMapRow(BaseModel):
    label: str
    seats: list[Seat]


class SeatMap(BaseModel):
    showtime: Showtime
    rows: list[SeatMapRow]


# Bookings and payments


class BookingInput(Input):
    showtime_id: str
    seats: Annotated[list[str], Field(min_length=1, max_length=30)]


class Payment(Output):
    id: str
    provider: str
    status: PaymentStatus
    amount: Money


class Booking(Output):
    id: str
    reference: str
    status: BookingStatus
    seats: list[str]
    total: Money
    created_at: datetime
    hold_expires_at: datetime | None = None
    cancellable_until: datetime
    can_cancel: bool
    showtime_id: str
    starts_at: datetime
    hall_name: str
    movie_id: str
    movie_title: str
    poster_url: str | None = None
    payment: Payment | None = None


class Checkout(BaseModel):
    """Post `fields` to `action_url` as a form. For `simulated`, the portal shows its own page."""

    payment_id: str
    provider: str
    action_url: str
    fields: dict[str, str]


class SimulatedCompletion(Input):
    payment_id: str
    signature: Annotated[str, Field(max_length=128)]
    outcome: Literal["paid", "failed"]


# Admin


class AdminBooking(Booking):
    customer_name: str | None = None
    customer_email: str | None = None


class SalesRow(BaseModel):
    key: str
    label: str
    tickets: int
    revenue: Money


class ShowtimeOccupancy(SalesRow):
    starts_at: datetime
    hall_name: str
    seats_total: int


class Summary(BaseModel):
    revenue: Money
    tickets: int
    refunds_pending: int
    by_day: list[SalesRow]
    by_movie: list[SalesRow]
    by_showtime: list[ShowtimeOccupancy]
