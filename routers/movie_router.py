from fastapi import APIRouter, Request, Depends
from pymongo.database import Database
from models.movie_model import Movie
from services.movie_service import get_movies_service, get_movie_by_id_service


def get_db(request: Request):
    return request.app.state.db


router = APIRouter()


@router.get("/movies", response_model=list[Movie])
async def get_movies(db: Database = Depends(get_db)):
    return await get_movies_service(db)


@router.get("/movies/{movie_id}", response_model=Movie)
async def get_movie_by_id(movie_id: str, db: Database = Depends(get_db)):
    return await get_movie_by_id_service(db, movie_id)
