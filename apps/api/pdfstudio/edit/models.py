"""edit.apply operations (spec edit_operations). Pages are 1-based; file refs are 0-based
indexes into the request's `attachments` list."""

from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator

from ..create.text import FontName

Page = Annotated[int, Field(ge=1)]
FileRef = Annotated[int, Field(ge=0, description="Index into `attachments` (0-based)")]
Coord = Annotated[float, Field(ge=-14400, le=14400)]  # ISO 32000 page size limit is 14 400 pt
Length = Annotated[float, Field(gt=0, le=14400)]
_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
MAX_TEXT = 10_000
MAX_OPERATIONS = 500


def _color(v: str | None) -> str | None:
    if v is not None and not _COLOR_RE.match(v):
        raise ValueError("colour must look like #RRGGBB")
    return v


def _unique(v: list[int]) -> list[int]:
    if len(set(v)) != len(v):
        raise ValueError("page numbers must not repeat")
    return v


class _Op(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RotatePages(_Op):
    op: Literal["rotate_pages"]
    pages: Annotated[list[Page], Field(min_length=1)]
    degrees: Literal[90, 180, 270]

    _u = field_validator("pages")(_unique)


class DeletePages(_Op):
    op: Literal["delete_pages"]
    pages: Annotated[list[Page], Field(min_length=1)]

    _u = field_validator("pages")(_unique)


class ReorderPages(_Op):
    op: Literal["reorder_pages"]
    order: Annotated[list[Page], Field(min_length=1)]

    _u = field_validator("order")(_unique)


class InsertPages(_Op):
    op: Literal["insert_pages"]
    at: Page = Field(description="Position the first new page takes; page count + 1 appends")
    source: Literal["blank"] | FileRef
    pages: Annotated[list[Page], Field(min_length=1)] | None = Field(
        None, description="Pages of the source file to insert (default all); for blank, how many"
    )


class ExtractPages(_Op):
    op: Literal["extract_pages"]
    pages: Annotated[list[Page], Field(min_length=1)]

    _u = field_validator("pages")(_unique)


class Merge(_Op):
    op: Literal["merge"]
    files: Annotated[list[FileRef], Field(min_length=1)]
    order: list[int] | None = Field(
        None,
        description="Order of the parts: 0 is the document being edited, 1..n are `files`",
    )


class Split(_Op):
    op: Literal["split"]
    ranges: Annotated[
        list[Annotated[str, Field(pattern=r"^\s*\d+\s*(-\s*\d+\s*)?$")]],
        Field(min_length=1, max_length=500),
    ]


class AddText(_Op):
    op: Literal["add_text"]
    page: Page
    x: Coord
    y: Coord
    text: Annotated[str, Field(min_length=1, max_length=MAX_TEXT)]
    font: FontName = "Noto Sans"
    size: Annotated[float, Field(gt=0, le=1000)] = 12
    color: str = "#000000"
    rotation: float | None = None

    _c = field_validator("color")(_color)


class AddImage(_Op):
    op: Literal["add_image"]
    page: Page
    x: Coord
    y: Coord
    width: Length
    height: Length
    image: FileRef


class AddShape(_Op):
    op: Literal["add_shape"]
    page: Page
    kind: Literal["rect", "ellipse", "line"]
    x: Coord
    y: Coord
    w: Annotated[float, Field(ge=-14400, le=14400)]
    h: Annotated[float, Field(ge=-14400, le=14400)]
    stroke: str | None = None
    fill: str | None = None
    width: Annotated[float, Field(ge=0, le=200)] | None = None

    _c = field_validator("stroke", "fill")(_color)


class AddHighlight(_Op):
    op: Literal["add_highlight"]
    page: Page
    quads: Annotated[
        list[Annotated[list[Coord], Field(min_length=8, max_length=8)]],
        Field(min_length=1, max_length=1000),
    ]
    color: str = "#ffeb3b"

    _c = field_validator("color")(_color)


class AddNote(_Op):
    op: Literal["add_note"]
    page: Page
    x: Coord
    y: Coord
    text: Annotated[str, Field(max_length=MAX_TEXT)]


class ReplaceText(_Op):
    op: Literal["replace_text"]
    page: Page
    object_id: str
    new_text: Annotated[str, Field(max_length=MAX_TEXT)]
    font: FontName | None = Field(None, description="Draw the new text in this open font")
    size: Annotated[float, Field(gt=0, le=1000)] | None = None


class DeleteObject(_Op):
    op: Literal["delete_object"]
    page: Page
    object_id: str


class MoveObject(_Op):
    op: Literal["move_object"]
    page: Page
    object_id: str
    dx: Coord
    dy: Coord


class SetMetadata(_Op):
    op: Literal["set_metadata"]
    title: Annotated[str, Field(max_length=MAX_TEXT)] | None = None
    author: Annotated[str, Field(max_length=MAX_TEXT)] | None = None
    subject: Annotated[str, Field(max_length=MAX_TEXT)] | None = None
    keywords: Annotated[str, Field(max_length=MAX_TEXT)] | None = None


class Watermark(_Op):
    op: Literal["watermark"]
    text: Annotated[str, Field(min_length=1, max_length=200)]
    opacity: Annotated[float, Field(ge=0, le=1)] = 0.2
    rotation: float = 45
    pages: Annotated[list[Page], Field(min_length=1)] | None = None


PERMISSIONS = (
    "print",
    "print_high_quality",
    "modify",
    "copy",
    "annotate",
    "fill_forms",
    "accessibility",
    "assemble",
)


class SetPassword(_Op):
    op: Literal["set_password"]
    user: Annotated[str, Field(max_length=127)] | None = None
    owner: Annotated[str, Field(max_length=127)] | None = None
    permissions: list[Literal[PERMISSIONS]] | None = Field(  # type: ignore[valid-type]
        None, description="What someone with only the user password may do; default all"
    )


Operation = Annotated[
    RotatePages
    | DeletePages
    | ReorderPages
    | InsertPages
    | ExtractPages
    | Merge
    | Split
    | AddText
    | AddImage
    | AddShape
    | AddHighlight
    | AddNote
    | ReplaceText
    | DeleteObject
    | MoveObject
    | SetMetadata
    | Watermark
    | SetPassword,
    Field(discriminator="op"),
]

operations_adapter: TypeAdapter[list[Operation]] = TypeAdapter(
    Annotated[list[Operation], Field(min_length=1, max_length=MAX_OPERATIONS)]
)
