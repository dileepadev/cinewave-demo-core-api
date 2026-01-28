from fastapi import APIRouter, Request, Depends
from pymongo.database import Database
from models.hall_model import Hall
from services.hall_service import get_halls_service


def get_db(request: Request):
    return request.app.state.db


router = APIRouter()


@router.get("/halls", response_model=list[Hall])
async def get_halls(db: Database = Depends(get_db)):
    return await get_halls_service(db)
