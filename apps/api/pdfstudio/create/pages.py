"""Page size models shared by the create endpoints."""

from __future__ import annotations

from typing import Literal, Self

from pydantic import BaseModel, Field, model_validator
from reportlab.lib.pagesizes import A4, LEGAL, LETTER
from reportlab.lib.units import mm

NAMED_SIZES: dict[str, tuple[float, float]] = {"A4": A4, "Letter": LETTER, "Legal": LEGAL}
# ISO 32000 recommends page dimensions between 3 and 14 400 user units.
MIN_MM, MAX_MM = 10.0, 5000.0

PageSizeName = Literal["A4", "Letter", "Legal", "custom"]
Orientation = Literal["portrait", "landscape"]


class PageSpec(BaseModel):
    page_size: PageSizeName = "A4"
    orientation: Orientation = "portrait"
    width_mm: float | None = Field(default=None, ge=MIN_MM, le=MAX_MM)
    height_mm: float | None = Field(default=None, ge=MIN_MM, le=MAX_MM)

    @model_validator(mode="after")
    def _custom_needs_dims(self) -> Self:
        if self.page_size == "custom" and (self.width_mm is None or self.height_mm is None):
            raise ValueError("custom page_size requires width_mm and height_mm")
        return self

    def size_pt(self) -> tuple[float, float]:
        if self.page_size == "custom":
            w, h = (self.width_mm or 0) * mm, (self.height_mm or 0) * mm
        else:
            w, h = NAMED_SIZES[self.page_size]
        w, h = (min(w, h), max(w, h)) if self.orientation == "portrait" else (max(w, h), min(w, h))
        return w, h
