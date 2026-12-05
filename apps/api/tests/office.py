"""Helpers for office conversion tests."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

FIXTURES = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "office"
EXPECTED = json.loads((FIXTURES / "expected.json").read_text())
URL = "/api/v1/pdf/convert/office"


def fill_template(template: str, dest: Path, replacements: dict[str, str]) -> Path:
    """Copy an ODT template, substituting placeholders in its XML parts."""
    with zipfile.ZipFile(FIXTURES / template) as zin, zipfile.ZipFile(dest, "w") as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename.endswith(".xml"):
                text = data.decode()
                for key, value in replacements.items():
                    text = text.replace(key, value)
                data = text.encode()
            zout.writestr(info, data)
    return dest


def post_file(client, name: str, data: bytes):
    return client.post(URL, files=[("file", (name, data, "application/octet-stream"))])
