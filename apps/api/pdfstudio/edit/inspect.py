"""edit.inspect: what is on each page, for the editor and for object ids."""

from __future__ import annotations

import io
from typing import Any

import pikepdf
import pypdfium2 as pdfium

from ..pdfium_lock import pdfium_lock
from .objects import list_objects
from .source import Source

# Pages with huge vector drawings (maps, charts) can hold tens of thousands of paths.
MAX_OTHER_OBJECTS = 2000
_META_KEYS = ("Title", "Author", "Subject", "Keywords", "Creator", "Producer")


def _num(x: Any) -> float:
    return round(float(x), 2)


def _rect(arr: Any) -> list[float]:
    return [_num(v) for v in arr]


def _annotations(page: pikepdf.Page) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    annots = page.obj.get("/Annots")
    if not isinstance(annots, pikepdf.Array):
        return out
    for annot in annots:
        if not isinstance(annot, pikepdf.Dictionary):
            continue
        item: dict[str, Any] = {
            "subtype": str(annot.get("/Subtype", "/Unknown"))[1:],
            "rect": _rect(annot.get("/Rect", [0, 0, 0, 0])),
        }
        if "/Contents" in annot:
            item["contents"] = str(annot.Contents)
        action = annot.get("/A")
        if isinstance(action, pikepdf.Dictionary) and action.get("/S") == "/URI":
            item["uri"] = str(action.get("/URI", ""))
        out.append(item)
    return out


def _fields(pdf: pikepdf.Pdf) -> list[dict[str, Any]]:
    acro = pdf.Root.get("/AcroForm")
    if not isinstance(acro, pikepdf.Dictionary):
        return []
    page_of = {p.obj.objgen: i + 1 for i, p in enumerate(pdf.pages)}
    out: list[dict[str, Any]] = []
    seen: set[tuple[int, int]] = set()

    def walk(field: pikepdf.Object, prefix: str, inherited_ft: str) -> None:
        if not isinstance(field, pikepdf.Dictionary):
            return
        if field.is_indirect:
            if field.objgen in seen:
                return
            seen.add(field.objgen)
        part = str(field.get("/T", ""))
        name = f"{prefix}.{part}" if prefix and part else (part or prefix)
        ft = str(field.get("/FT", inherited_ft))
        kids = field.get("/Kids")
        named_kids = isinstance(kids, pikepdf.Array) and any(
            isinstance(k, pikepdf.Dictionary) and "/T" in k for k in kids
        )
        if named_kids and isinstance(kids, pikepdf.Array):
            for k in kids:
                walk(k, name, ft)
            return
        widget = kids[0] if isinstance(kids, pikepdf.Array) and len(kids) else field
        page_ref = widget.get("/P") if isinstance(widget, pikepdf.Dictionary) else None
        value = field.get("/V")
        out.append(
            {
                "name": name,
                "type": {"/Tx": "text", "/Btn": "button", "/Ch": "choice", "/Sig": "signature"}.get(
                    ft, "unknown"
                ),
                "value": None if value is None else str(value),
                "page": page_of.get(page_ref.objgen) if page_ref is not None else None,
            }
        )

    for f in acro.get("/Fields", pikepdf.Array()):
        walk(f, "", "")
    return out


def _metadata(pdf: pikepdf.Pdf) -> dict[str, str]:
    info = pdf.docinfo
    return {k.lower(): str(info[f"/{k}"]) for k in _META_KEYS if f"/{k}" in info}


def _bookmark_count(pdf: pikepdf.Pdf) -> int:
    with pdf.open_outline() as outline:
        stack = list(outline.root)
        n = 0
        while stack:
            item = stack.pop()
            n += 1
            stack.extend(item.children)
        return n


def inspect_source(src: Source) -> dict[str, Any]:
    with pikepdf.open(io.BytesIO(src.data)) as pdf:
        pages: list[dict[str, Any]] = []
        for i, page in enumerate(pdf.pages):
            mb = [float(v) for v in page.mediabox]
            pages.append(
                {
                    "number": i + 1,
                    "width": _num(mb[2] - mb[0]),
                    "height": _num(mb[3] - mb[1]),
                    "mediabox": _rect(mb),
                    "rotation": int(page.obj.get("/Rotate", 0)) % 360,
                    "annotations": _annotations(page),
                }
            )
        result: dict[str, Any] = {
            "page_count": len(pdf.pages),
            "encryption": src.encryption,
            "editable": src.may_modify,
            "metadata": _metadata(pdf),
            "bookmarks": _bookmark_count(pdf),
            "form_fields": _fields(pdf),
        }
    with pdfium_lock:
        doc = pdfium.PdfDocument(src.data)
        try:
            for i, info in enumerate(pages):
                page = doc[i]
                textpage = page.get_textpage()
                texts: list[dict[str, Any]] = []
                images: list[dict[str, Any]] = []
                others: list[dict[str, Any]] = []
                for o in list_objects(page, textpage):
                    oid = o.object_id(i + 1)
                    if o.kind == "text":
                        texts.append(
                            {
                                "id": oid,
                                "text": o.text,
                                "bbox": list(o.bbox),
                                "font": o.font,
                                "font_embedded": o.font_embedded,
                                "size": o.size,
                                "color": o.color,
                            }
                        )
                    elif o.kind == "image":
                        images.append(
                            {
                                "id": oid,
                                "bbox": list(o.bbox),
                                "pixel_width": o.pixel_size[0],
                                "pixel_height": o.pixel_size[1],
                            }
                        )
                    elif len(others) < MAX_OTHER_OBJECTS:
                        others.append({"id": oid, "type": o.kind, "bbox": list(o.bbox)})
                    else:
                        info["other_objects_truncated"] = True
                info["text_runs"] = texts
                info["images"] = images
                info["other_objects"] = others
                textpage.close()
                page.close()
        finally:
            doc.close()
    result["pages"] = pages
    result["warnings"] = src.warnings
    return result
