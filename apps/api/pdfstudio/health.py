"""GET /api/v1/health: liveness plus a report of the engines the app relies on."""

import shutil
from importlib.metadata import PackageNotFoundError, version

from fastapi import APIRouter

from . import __version__
from .fonts import available_families
from .settings import settings

router = APIRouter()

_LIBS = ("pikepdf", "pypdfium2", "reportlab", "pillow")


def _lib_version(name: str) -> str | None:
    try:
        return version(name)
    except PackageNotFoundError:
        return None


@router.get("/health")
def health() -> dict[str, object]:
    return {
        "status": "ok",
        "version": __version__,
        "engines": {
            "libraries": {name: _lib_version(name) for name in _LIBS},
            # LibreOffice is only needed for office conversion; absent outside the container.
            "office_converter": shutil.which(settings.soffice_path) is not None,
            "fonts": available_families(),
        },
        "limits": {
            "max_upload_mb": settings.max_upload_mb,
            "max_pages": settings.max_pages,
        },
    }
