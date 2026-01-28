from fastapi import APIRouter, Request, Depends
from models.root_model import Root
from services.root_service import get_root_service


def get_db(request: Request):
    return request.app.state.db


router = APIRouter()


@router.get("/", response_model=list[Root])
async def get_root():
    return get_root_service()
