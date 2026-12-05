from __future__ import annotations

import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from pdfstudio.main import app


@pytest.fixture(scope="session")
def client() -> TestClient:
    return TestClient(app)


def make_image(fmt: str, size: tuple[int, int] = (120, 80), mode: str = "RGB", **save) -> bytes:
    """Asymmetric test image: red top-left quadrant, blue elsewhere (for orientation checks)."""
    w, h = size
    im = Image.new("RGB", size, (30, 60, 200))
    im.paste((220, 30, 30), (0, 0, w // 2, h // 2))
    if mode != "RGB":
        im = im.convert(mode)
    buf = io.BytesIO()
    im.save(buf, fmt, **save)
    return buf.getvalue()
