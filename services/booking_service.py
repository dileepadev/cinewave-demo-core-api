from fastapi import HTTPException
from bson import ObjectId
from bson.errors import InvalidId
from datetime import datetime, timezone
from models.booking_model import Booking

SHOWTIME_NOT_FOUND_MSG = "Showtime not found."
HALL_NOT_FOUND_MSG = "Hall not found."
USER_ID_INVALID_MSG = "Invalid user_id: must be a 12-byte input or a 24-character hex string."
SHOWTIME_ID_INVALID_MSG = "Invalid showtime_id: must be a 12-byte input or a 24-character hex string."


def _validate_object_id(id_value, error_msg):
    try:
        return ObjectId(id_value)
    except InvalidId:
        raise HTTPException(status_code=400, detail=error_msg)


def _validate_seats(hall, requested_seats):
    valid_seats = set(hall["seats"])
    invalid_seats = requested_seats - valid_seats
    if invalid_seats:
        raise HTTPException(
            status_code=400,
            detail=f"The following seat numbers are invalid for this hall: {sorted(invalid_seats)}"
        )


def _check_user_conflict(user_booked_cursor, requested_seats):
    async def gather():
        user_booked_seats = set()
        async for b in user_booked_cursor:
            user_booked_seats.update(b["seats"])
        return user_booked_seats
    return gather, requested_seats


def _check_seat_conflict(booked_seats_cursor, requested_seats):
    async def gather():
        booked_seats = set()
        async for b in booked_seats_cursor:
            booked_seats.update(b["seats"])
        return booked_seats
    return gather, requested_seats


def _check_existing_booking(db, showtime_oid, user_oid, booking):
    async def check():
        existing = await db.bookings.find_one({
            "showtime_id": showtime_oid,
            "user_id": user_oid,
            "seats": booking.seats,
            "status": "booked"
        })
        if existing:
            raise HTTPException(
                status_code=409, detail="Booking already exists for these seats and user.")
    return check


async def create_booking_service(db, booking: Booking):
    showtime_oid = _validate_object_id(
        booking.showtime_id, SHOWTIME_ID_INVALID_MSG)
    user_oid = _validate_object_id(booking.user_id, USER_ID_INVALID_MSG)
    showtime = await db.showtimes.find_one({"_id": showtime_oid})
    if not showtime:
        raise HTTPException(status_code=404, detail=SHOWTIME_NOT_FOUND_MSG)
    try:
        hall = await db.halls.find_one({"_id": showtime["hall_id"]})
    except InvalidId:
        raise HTTPException(
            status_code=400, detail="Invalid hall_id in showtime record.")
    if not hall:
        raise HTTPException(status_code=404, detail=HALL_NOT_FOUND_MSG)

    requested_seats = set(booking.seats)
    _validate_seats(hall, requested_seats)

    user_booked_cursor = db.bookings.find({
        "showtime_id": showtime_oid,
        "user_id": user_oid,
        "status": "booked"
    })
    gather_user_booked, req_seats = _check_user_conflict(
        user_booked_cursor, requested_seats)
    user_booked_seats = await gather_user_booked()
    user_conflict_seats = req_seats & user_booked_seats
    if user_conflict_seats:
        raise HTTPException(
            status_code=409,
            detail=f"You have already booked the following seats for this showtime: {sorted(user_conflict_seats)}"
        )

    booked_seats_cursor = db.bookings.find({
        "showtime_id": showtime_oid,
        "status": "booked"
    })
    gather_booked, req_seats = _check_seat_conflict(
        booked_seats_cursor, requested_seats)
    booked_seats = await gather_booked()
    conflict_seats = req_seats & booked_seats
    if conflict_seats:
        raise HTTPException(
            status_code=409,
            detail=f"The following seats are already booked for this showtime: {sorted(conflict_seats)}"
        )

    check_existing = _check_existing_booking(
        db, showtime_oid, user_oid, booking)
    await check_existing()

    booking_dict = booking.dict(by_alias=True, exclude={"id", "booking_time"})
    booking_dict["showtime_id"] = showtime_oid
    booking_dict["user_id"] = user_oid
    booking_dict["booking_time"] = datetime.now(timezone.utc)
    result = await db.bookings.insert_one(booking_dict)
    if not result.inserted_id:
        raise HTTPException(
            status_code=500, detail="Booking could not be created.")
    booking_dict["_id"] = str(result.inserted_id)
    booking_dict["showtime_id"] = str(booking_dict["showtime_id"])
    booking_dict["user_id"] = str(booking_dict["user_id"])
    return Booking(**booking_dict)


async def get_bookings_for_user_service(db, user_id: str):
    try:
        user_oid = ObjectId(user_id)
    except InvalidId:
        raise HTTPException(status_code=400, detail=USER_ID_INVALID_MSG)
    cursor = db.bookings.find({"user_id": user_oid})
    bookings = []
    async for booking in cursor:
        booking["_id"] = str(booking["_id"])
        booking["showtime_id"] = str(booking["showtime_id"])
        booking["user_id"] = str(booking["user_id"])
        if isinstance(booking.get("seats"), list):
            booking["seats"] = [str(seat) for seat in booking["seats"]]
        bookings.append(Booking(**booking))
    if not bookings:
        raise HTTPException(
            status_code=404, detail="No bookings found for this user.")
    return bookings


async def delete_booking_service(db, booking_id: str):
    try:
        booking_oid = ObjectId(booking_id)
    except InvalidId:
        raise HTTPException(
            status_code=400, detail="Invalid booking_id: must be a 12-byte input or a 24-character hex string.")
    result = await db.bookings.delete_one({"_id": booking_oid})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Booking not found.")
    return {"message": "Booking deleted successfully."}
