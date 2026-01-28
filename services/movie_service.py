from fastapi import HTTPException
from bson import ObjectId
from models.movie_model import Movie


async def get_movies_service(db):
    movies_cursor = db.movies.find().sort("release_date", 1)
    movies = []
    async for movie in movies_cursor:
        movie["_id"] = str(movie["_id"])
        movies.append(Movie(**movie))
    return movies


async def get_movie_by_id_service(db, movie_id):
    movie = await db.movies.find_one({"_id": ObjectId(movie_id)})
    if not movie:
        raise HTTPException(status_code=404, detail="Movie not found")
    movie["_id"] = str(movie["_id"])
    return Movie(**movie)
