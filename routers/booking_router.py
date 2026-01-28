from fastapi import APIRouter, Request, Depends
from pymongo.database import Database
from models.booking_model import Booking
from services.booking_service import (
    create_booking_service,
    get_bookings_for_user_service,
    delete_booking_service,
)


def get_db(request: Request):
    return request.app.state.db


router = APIRouter()


@router.post("/bookings", response_model=Booking)
async def create_booking(booking: Booking, db: Database = Depends(get_db)):
    return await create_booking_service(db, booking)


@router.get("/bookings/user/{user_id}", response_model=list[Booking])
async def get_bookings_for_user(user_id: str, db: Database = Depends(get_db)):
    return await get_bookings_for_user_service(db, user_id)


@router.delete("/bookings/{booking_id}")
async def delete_booking(booking_id: str, db: Database = Depends(get_db)):
    return await delete_booking_service(db, booking_id)
