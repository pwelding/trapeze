"""FastAPI application entry point."""

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import __version__
from .convert.router import router as convert_router
from .create.router import router as create_router
from .documents import router as documents_router
from .edit.router import router as edit_router
from .errors import install_error_handlers
from .health import router as health_router
from .security_headers import SecurityHeadersMiddleware
from .settings import settings
from .uploads import BodySizeLimitMiddleware

API_BASE = "/api/v1"


def create_app() -> FastAPI:
    app = FastAPI(
        title="PDF Studio API",
        version=__version__,
        openapi_url=f"{API_BASE}/openapi.json",
        docs_url=f"{API_BASE}/docs",
        redoc_url=None,
    )
    install_error_handlers(app)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
        expose_headers=["X-Warnings"],
    )
    app.add_middleware(BodySizeLimitMiddleware)
    # Added last, so it runs outermost and also covers CORS and size-limit responses.
    app.add_middleware(SecurityHeadersMiddleware, docs_path=f"{API_BASE}/docs")
    api = APIRouter(prefix=API_BASE)
    api.include_router(health_router)
    api.include_router(create_router)
    api.include_router(convert_router)
    api.include_router(edit_router)
    api.include_router(documents_router)
    app.include_router(api)
    return app


app = create_app()
