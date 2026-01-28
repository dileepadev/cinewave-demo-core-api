from fastapi import APIRouter, Request, Depends
from pymongo.database import Database
from models.showtime_model import ShowTime
from services.showtime_service import (
    get_showtimes_service,
    get_available_seats_service,
    get_booked_seats_service
)


def get_db(request: Request):
    return request.app.state.db


router = APIRouter()


@router.get("/showtimes", response_model=list[ShowTime])
async def get_showtimes(db: Database = Depends(get_db)):
    return await get_showtimes_service(db)


@router.get("/showtimes/{showtime_id}/available-seats")
async def get_available_seats(showtime_id: str, db: Database = Depends(get_db)):
    return await get_available_seats_service(db, showtime_id)


@router.get("/showtimes/{showtime_id}/booked-seats")
async def get_booked_seats(showtime_id: str, db: Database = Depends(get_db)):
    return await get_booked_seats_service(db, showtime_id)
