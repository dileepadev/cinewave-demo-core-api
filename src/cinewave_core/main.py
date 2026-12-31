"""The app. Run it with `uvicorn cinewave_core.main:create_app --factory`."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Response
from pymongo.errors import PyMongoError

from . import __version__
from .config import Settings, get_settings
from .db import connect, prepare
from .deps import Context, Ctx
from .errors import ApiError, install_error_handlers
from .logging import RequestLogMiddleware, log, setup_logging
from .routers import admin, auth, bookings, catalog
from .security import TokenSigner
from .services.payments import make_provider


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    setup_logging()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        client = connect(settings)
        try:
            db = client[settings.mongodb_dbname]
            await prepare(db)
            if settings.jwt_private_key is None:
                log.warning("JWT_PRIVATE_KEY is not set: a restart signs everyone out")
            app.state.context = Context(
                db, settings, TokenSigner(settings), make_provider(settings)
            )
            yield
        finally:
            await client.close()

    app = FastAPI(
        title="CineWave Core API",
        description="Accounts, movies, seat holds, payments and administration for CineWave, "
        "a demo cinema. Test payments only: no real money moves.",
        version=__version__,
        contact={"name": "Dileepa Bandara", "url": "https://dileepa.dev"},
        license_info={
            "name": "MIT License",
            "url": "https://github.com/dileepadev/cinewave-demo-core-api/blob/main/LICENSE",
        },
        lifespan=lifespan,
    )
    install_error_handlers(app)
    app.add_middleware(RequestLogMiddleware)
    for module in (auth, catalog, bookings, admin):
        app.include_router(module.router)

    @app.get("/health", tags=["Service"])
    async def health() -> dict[str, str]:
        """The process is up."""
        return {"status": "ok", "version": __version__}

    @app.get("/ready", tags=["Service"])
    async def ready(ctx: Ctx) -> dict[str, str]:
        """The database answers too."""
        try:
            await ctx.db.command("ping")
        except PyMongoError as exc:
            raise ApiError(503, "database_unavailable", "The database doesn't answer.") from exc
        return {"status": "ok"}

    @app.get("/.well-known/jwks.json", tags=["Service"])
    async def jwks(ctx: Ctx, response: Response) -> dict[str, Any]:
        """The public key that verifies access tokens."""
        response.headers["Cache-Control"] = "public, max-age=300"
        return ctx.signer.jwks

    return app
