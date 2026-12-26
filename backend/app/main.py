from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

import logging
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi.responses import JSONResponse

from app.api.hotel import router as hotel_router
from app.api.agent import router as agent_router
from app.api.booking import router as booking_router
from app.core.body_limit import BodyLimitMiddleware
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import RequestContextMiddleware
from app.core.security import check_startup_security
from app.db.session import check_database, verify_database

load_dotenv()
configure_logging()


logger = logging.getLogger("staymate.health")


@asynccontextmanager
async def lifespan(app: FastAPI):
    check_startup_security(app.state.settings)
    verify_database()
    yield


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    docs = not settings.is_production

    app = FastAPI(
        title="StayMate AI",
        description="AI-powered voice receptionist for hotels and resorts",
        version="1.0.0",
        lifespan=lifespan,
        docs_url="/docs" if docs else None,
        redoc_url="/redoc" if docs else None,
        openapi_url="/openapi.json" if docs else None,
    )

    app.state.settings = settings

    register_exception_handlers(app)

    # The last middleware added is the outermost, so CORS headers also reach 500s.
    app.add_middleware(BodyLimitMiddleware, max_bytes=settings.max_body_bytes)
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["content-type", "x-staymate-token"],
        expose_headers=["x-request-id"],
    )

    app.include_router(hotel_router)
    app.include_router(agent_router)
    app.include_router(booking_router)

    @app.get("/")
    async def root():
        return {
            "message": "Welcome to StayMate AI",
            "status": "running",
            "service": "Hotel Voice Receptionist"
        }

    @app.get("/health")
    async def health_check():
        return {"status": "healthy"}

    # Plain `def`: the database check blocks, so it runs in the thread pool.
    @app.get("/health/ready")
    def readiness_check():
        try:
            check_database()
        except Exception:
            logger.warning("Readiness check failed", exc_info=True)
            return JSONResponse(status_code=503, content={"status": "not_ready"})

        return {"status": "ready"}

    return app


app = create_app()
