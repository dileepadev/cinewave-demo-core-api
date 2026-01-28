from fastapi import HTTPException
from bson import ObjectId
from models.showtime_model import ShowTime


async def get_showtimes_service(db):
    showtimes_cursor = db.showtimes.find().sort("start_time", 1)
    showtimes = []
    async for showtime in showtimes_cursor:
        showtime["_id"] = str(showtime["_id"])
        showtime["movie_id"] = str(showtime["movie_id"])
        showtime["hall_id"] = str(showtime["hall_id"])
        showtimes.append(ShowTime(**showtime))
    return showtimes


async def get_available_seats_service(db, showtime_id: str):
    showtime = await db.showtimes.find_one({"_id": ObjectId(showtime_id)})
    if not showtime:
        raise HTTPException(status_code=404, detail="Showtime not found.")
    hall = await db.halls.find_one({"_id": showtime["hall_id"]})
    if not hall:
        raise HTTPException(status_code=404, detail="Hall not found.")
    all_seats = set(hall["seats"])
    booked_seats_cursor = db.bookings.find({
        "showtime_id": ObjectId(showtime_id),
        "status": "booked"
    })
    booked_seats = set()
    async for b in booked_seats_cursor:
        booked_seats.update(b["seats"])
    available_seats = sorted(all_seats - booked_seats)
    return {"showtime_id": showtime_id, "available_seats": available_seats}


async def get_booked_seats_service(db, showtime_id: str):
    showtime = await db.showtimes.find_one({"_id": ObjectId(showtime_id)})
    if not showtime:
        raise HTTPException(status_code=404, detail="Showtime not found.")
    hall = await db.halls.find_one({"_id": showtime["hall_id"]})
    if not hall:
        raise HTTPException(status_code=404, detail="Hall not found.")
    booked_seats_cursor = db.bookings.find({
        "showtime_id": ObjectId(showtime_id),
        "status": "booked"
    })
    booked_seats = set()
    async for b in booked_seats_cursor:
        booked_seats.update(b["seats"])
    booked_seats = sorted(booked_seats)
    return {"showtime_id": showtime_id, "booked_seats": booked_seats}
