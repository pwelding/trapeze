"""PDF responses with the spec's X-Warnings header."""

import json

from fastapi import Response

from .validate import validate_pdf


def pdf_response(
    data: bytes,
    warnings: list[str],
    filename: str,
    validated: bool = False,
    password: str | None = None,
) -> Response:
    """Validate the PDF, then return it. Every PDF the API produces goes through here."""
    if not validated:
        validate_pdf(data, password)
    headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
    if warnings:
        # Header values must be ASCII; json.dumps escapes non-ASCII by default.
        headers["X-Warnings"] = json.dumps(warnings)
    return Response(content=data, media_type="application/pdf", headers=headers)
