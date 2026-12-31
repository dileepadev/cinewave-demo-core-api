import os
from dotenv import load_dotenv
from fastapi import FastAPI
from pymongo import AsyncMongoClient
from fastapi.middleware.cors import CORSMiddleware

from routers.root_router import router as root_router
from routers.movie_router import router as movie_router
from routers.hall_router import router as hall_router
from routers.showtime_router import router as showtime_router
from routers.booking_router import router as booking_router

load_dotenv()

ENVIRONMENT = os.getenv("ENVIRONMENT", "development")
MONGODB_URI = os.getenv("MONGODB_URI", "mongodb://localhost:27017")
DB_NAME = os.getenv("MONGODB_DBNAME", "dev")
ORIGINS_STR = os.getenv("ALLOW_ORIGINS", "")
ORIGINS = [origin.strip()
           for origin in ORIGINS_STR.split(",") if origin.strip()]

app = FastAPI(
    title="CineWave Core API",
    description="CineWave Core API provides endpoints for managing movies, halls, showtimes, and bookings for the CineWave cinema platform.",
    version="0.1.0-beta.1",
    contact={
        "name": "Dileepa Bandara",
        "email": "contact@dileepa.dev",
        "url": "https://dileepa.dev"
    },
    license_info={
        "name": "MIT License",
        "url": "https://github.com/dileepadev/cinewave-demo-core-api/blob/main/LICENSE"
    }
)


print(f"🚀 Starting CineWave Core API in {ENVIRONMENT} mode...")

# Add CORS middleware to allow requests from the frontend application. Only use this in development.
if ENVIRONMENT == "development":
    app.add_middleware(
        CORSMiddleware,
        allow_origins=ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

app.state.db = AsyncMongoClient(MONGODB_URI)[DB_NAME]

app.include_router(root_router, tags=["Root"], prefix="/v1")
app.include_router(movie_router, tags=["Movies"], prefix="/v1")
app.include_router(hall_router, tags=["Halls"], prefix="/v1")
app.include_router(showtime_router, tags=["Showtimes"], prefix="/v1")
app.include_router(booking_router, tags=["Bookings"], prefix="/v1")
