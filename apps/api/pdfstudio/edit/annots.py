"""Highlight and note annotations, each with its own appearance stream so every viewer draws
them the same way (ISO 32000-1, 12.5.5)."""

from __future__ import annotations

import pikepdf

PRINT = 4
NO_ZOOM, NO_ROTATE = 8, 16
NOTE_SIZE = 20.0


def _rgb(color: str) -> list[float]:
    return [round(int(color[i : i + 2], 16) / 255, 4) for i in (1, 3, 5)]


def _append(pdf: pikepdf.Pdf, page: pikepdf.Page, annot: pikepdf.Dictionary) -> None:
    ref = pdf.make_indirect(annot)
    if "/Annots" not in page.obj:
        page.obj.Annots = pdf.make_indirect(pikepdf.Array())
    page.obj.Annots.append(ref)


def add_highlight(
    pdf: pikepdf.Pdf, page: pikepdf.Page, quads: list[list[float]], color: str
) -> None:
    xs = [q[i] for q in quads for i in (0, 2, 4, 6)]
    ys = [q[i] for q in quads for i in (1, 3, 5, 7)]
    rect = [min(xs), min(ys), max(xs), max(ys)]
    r, g, b = _rgb(color)
    ops = [f"{r} {g} {b} rg /GS0 gs"]
    for q in quads:
        # QuadPoints order is (x1,y1) (x2,y2) top edge, (x3,y3) (x4,y4) bottom edge.
        ops.append(
            f"{q[0]:.3f} {q[1]:.3f} m {q[2]:.3f} {q[3]:.3f} l {q[6]:.3f} {q[7]:.3f} l "
            f"{q[4]:.3f} {q[5]:.3f} l h f"
        )
    ap = pdf.make_stream(
        "\n".join(ops).encode(),
        Type=pikepdf.Name.XObject,
        Subtype=pikepdf.Name.Form,
        BBox=pikepdf.Array(rect),
        Resources=pikepdf.Dictionary(
            ExtGState=pikepdf.Dictionary(
                GS0=pikepdf.Dictionary(Type=pikepdf.Name.ExtGState, BM=pikepdf.Name.Multiply)
            )
        ),
    )
    _append(
        pdf,
        page,
        pikepdf.Dictionary(
            Type=pikepdf.Name.Annot,
            Subtype=pikepdf.Name.Highlight,
            Rect=pikepdf.Array(rect),
            QuadPoints=pikepdf.Array([v for q in quads for v in q]),
            C=pikepdf.Array([r, g, b]),
            F=PRINT,
            P=page.obj,
            AP=pikepdf.Dictionary(N=ap),
        ),
    )


def add_note(pdf: pikepdf.Pdf, page: pikepdf.Page, x: float, y: float, text: str) -> None:
    """A text (sticky note) annotation; (x, y) is the bottom-left corner of its icon."""
    s = NOTE_SIZE
    rect = [x, y, x + s, y + s]
    icon = (
        "1 0.85 0.2 rg 0.45 0.35 0 RG 1 w\n"
        f"0.5 0.5 {s - 1} {s - 1} re B\n"
        "0.45 0.35 0 RG 1 w\n"
        + "\n".join(f"4 {y_:.1f} m {s - 4} {y_:.1f} l S" for y_ in (s * 0.7, s * 0.5, s * 0.3))
    )
    ap = pdf.make_stream(
        icon.encode(),
        Type=pikepdf.Name.XObject,
        Subtype=pikepdf.Name.Form,
        BBox=pikepdf.Array([0, 0, s, s]),
        Matrix=pikepdf.Array([1, 0, 0, 1, 0, 0]),
    )
    _append(
        pdf,
        page,
        pikepdf.Dictionary(
            Type=pikepdf.Name.Annot,
            Subtype=pikepdf.Name.Text,
            Rect=pikepdf.Array(rect),
            Contents=pikepdf.String(text),
            Name=pikepdf.Name.Note,
            Open=False,
            C=pikepdf.Array([1, 0.85, 0.2]),
            F=PRINT | NO_ZOOM | NO_ROTATE,
            P=page.obj,
            AP=pikepdf.Dictionary(N=ap),
        ),
    )
