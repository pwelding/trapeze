"""Content operations: text, images, shapes, annotations, object edits, metadata, passwords."""

from __future__ import annotations

import io

import pikepdf
import pypdfium2 as pdfium
import pytest

from tests.conftest import make_image
from tests.editkit import (
    OWNER_PASSWORD,
    USER_PASSWORD,
    apply,
    error,
    inspect,
    ok_pdf,
    open_pdf,
    page_texts,
    run_of,
    warnings,
)
from tests.pdfcheck import assert_valid_pdf, qpdf_check


def _pixel(data: bytes, x: float, y: float, page: int = 0, scale: float = 1.0) -> tuple[int, ...]:
    """Colour at PDF point (x, y) of an unrotated page."""
    doc = pdfium.PdfDocument(data)
    pg = doc[page]
    h = pg.get_height()
    im = pg.render(scale=scale).to_pil().convert("RGB")
    return im.getpixel((int(x * scale), int((h - y) * scale)))


def _close(a: tuple[int, ...], b: tuple[int, ...], tol: int = 40) -> bool:
    return all(abs(x - y) <= tol for x, y in zip(a, b, strict=True))


# ---- add_text / add_shape / add_image / watermark ------------------------------------------


def test_add_text(client):
    ops = [
        {
            "op": "add_text",
            "page": 1,
            "x": 72,
            "y": 400,
            "text": "Added text",
            "size": 30,
            "color": "#cc0000",
        },
        {
            "op": "add_text",
            "page": 1,
            "x": 72,
            "y": 300,
            "text": "Mixed 中文 Ωμέγα\nSecond line",
            "font": "Liberation Serif",
            "size": 14,
            "rotation": 10,
        },
    ]
    r = apply(client, "simple.pdf", ops)
    data = ok_pdf(r)
    assert_valid_pdf(data, pages=1)
    text = page_texts(data)[0]
    assert "Added text" in text and "中文" in text and "Ωμέγα" in text and "Second line" in text
    assert warnings(r) == []
    # Red ink where the first text was drawn (inside the "A" stem area).
    doc = pdfium.PdfDocument(data)
    im = doc[0].render(scale=1).to_pil().convert("RGB").crop((72, 792 - 425, 240, 792 - 395))
    assert any(_close(px, (204, 0, 0)) for px in im.get_flattened_data())


def test_add_text_missing_glyph_warns(client):
    r = apply(client, "simple.pdf", [{"op": "add_text", "page": 1, "x": 72, "y": 72, "text": "x"}])
    ok_pdf(r)
    assert any("no glyph" in w for w in warnings(r))


def test_add_shape(client):
    ops = [
        {
            "op": "add_shape",
            "page": 1,
            "kind": "rect",
            "x": 300,
            "y": 100,
            "w": 100,
            "h": 80,
            "fill": "#00aa00",
            "stroke": "#000000",
            "width": 2,
        },
        {
            "op": "add_shape",
            "page": 1,
            "kind": "ellipse",
            "x": 420,
            "y": 100,
            "w": 100,
            "h": 80,
            "fill": "#0000ff",
        },
        {
            "op": "add_shape",
            "page": 1,
            "kind": "line",
            "x": 72,
            "y": 50,
            "w": 400,
            "h": 0,
            "stroke": "#ff0000",
            "width": 6,
        },
    ]
    data = ok_pdf(apply(client, "simple.pdf", ops))
    assert_valid_pdf(data)
    assert _close(_pixel(data, 350, 140), (0, 170, 0))
    assert _close(_pixel(data, 470, 140), (0, 0, 255))
    assert _close(_pixel(data, 420 + 3, 100 + 3), (255, 255, 255))  # outside the ellipse
    assert _close(_pixel(data, 200, 50), (255, 0, 0))


def test_add_image_png_and_jpeg(client):
    png = make_image("PNG", (100, 50))
    jpeg = make_image("JPEG", (100, 50), quality=90)
    ops = [
        {"op": "add_image", "page": 1, "x": 300, "y": 300, "width": 200, "height": 100, "image": 0},
        {"op": "add_image", "page": 1, "x": 300, "y": 150, "width": 100, "height": 50, "image": 1},
    ]
    data = ok_pdf(apply(client, "simple.pdf", ops, attachments=[("a.png", png), ("b.jpg", jpeg)]))
    assert_valid_pdf(data)
    images = inspect(client, data).json()["pages"][0]["images"]
    boxes = sorted(tuple(round(v) for v in i["bbox"]) for i in images)
    assert boxes == [(300, 150, 400, 200), (300, 300, 500, 400)]
    # Red quadrant is top-left of the image.
    assert _close(_pixel(data, 320, 380), (220, 30, 30))
    assert _close(_pixel(data, 480, 320), (30, 60, 200))
    with open_pdf(data) as pdf:
        filters = [
            str(x.get("/Filter"))
            for x in pdf.pages[0].resources.XObject.values()
            if x.get("/Subtype") == "/Image"
        ]
    assert "/DCTDecode" in filters  # JPEG passed through, not re-encoded


def test_add_image_rejects_non_image(client):
    ops = [{"op": "add_image", "page": 1, "x": 0, "y": 0, "width": 10, "height": 10, "image": 0}]
    body = error(
        apply(client, "simple.pdf", ops, attachments=[("x.png", b"%PDF-1.4 nope")]),
        415,
        "unsupported_media_type",
    )
    assert body["details"]["operation_index"] == 0


def test_watermark_selected_pages(client):
    ops = [
        {
            "op": "watermark",
            "text": "CONFIDENTIAL",
            "opacity": 0.25,
            "rotation": 45,
            "pages": [1, 3],
        }
    ]
    data = ok_pdf(apply(client, "multipage.pdf", ops))
    assert_valid_pdf(data, pages=5)
    texts = page_texts(data)
    assert ["CONFIDENTIAL" in t for t in texts] == [True, False, True, False, False]
    # Translucent: the page centre is light grey, not mid grey.
    doc = pdfium.PdfDocument(data)
    im = doc[0].render(scale=1).to_pil().convert("L")
    darkest = im.crop((150, 300, 450, 550)).getextrema()[0]
    assert 150 < darkest < 245
    # Untouched pages keep their links and bookmarks.
    info = inspect(client, data).json()
    assert info["bookmarks"] == 5
    assert len(info["pages"][1]["annotations"]) == 1


# ---- annotations ----------------------------------------------------------------------------


def test_highlight_and_note(client):
    info = inspect(client, "simple.pdf").json()
    x0, y0, x1, y1 = run_of(info, 1, "Second line of text.")["bbox"]
    ops = [
        {
            "op": "add_highlight",
            "page": 1,
            "quads": [[x0, y1, x1 + 40, y1, x0, y0, x1 + 40, y0]],
            "color": "#ffff00",
        },
        {"op": "add_note", "page": 1, "x": 500, "y": 700, "text": "Check this number"},
    ]
    data = ok_pdf(apply(client, "simple.pdf", ops))
    assert_valid_pdf(data)
    annots = inspect(client, data).json()["pages"][0]["annotations"]
    assert [a["subtype"] for a in annots] == ["Highlight", "Text"]
    assert annots[1]["contents"] == "Check this number"
    with open_pdf(data) as pdf:
        for a in pdf.pages[0].Annots:
            assert "/N" in a.AP
        assert len(pdf.pages[0].Annots[0].QuadPoints) == 8
    # Yellow (multiplied) where there is no ink.
    px = _pixel(data, x1 + 20, (y0 + y1) / 2)
    assert px[2] < 100 and px[0] > 200 and px[1] > 200


# ---- object edits ---------------------------------------------------------------------------


def test_replace_text_keeps_embedded_font(client):
    info = inspect(client, "simple.pdf").json()
    run = run_of(info, 1, "Hello PDF Studio")
    r = apply(
        client,
        "simple.pdf",
        [
            {
                "op": "replace_text",
                "page": 1,
                "object_id": run["id"],
                "new_text": "Hello again, world",
            }
        ],
    )
    data = ok_pdf(r)
    assert_valid_pdf(data)
    assert warnings(r) == []
    after = inspect(client, data).json()
    new = run_of(after, 1, "Hello again, world")
    assert new["font"] == "LiberationSans" and new["size"] == 24.0
    assert abs(new["bbox"][0] - run["bbox"][0]) < 1 and abs(new["bbox"][3] - run["bbox"][3]) < 1
    with open_pdf(data) as pdf:
        assert len(pdf.pages[0].resources.Font) == 1  # no new font added


def test_replace_text_falls_back_when_glyphs_missing(client):
    info = inspect(client, "simple.pdf").json()
    run = run_of(info, 1, "Quarterly total: 1234")
    r = apply(
        client,
        "simple.pdf",
        [
            {
                "op": "replace_text",
                "page": 1,
                "object_id": run["id"],
                "new_text": "Total: 1 234 € — café",
            }
        ],
    )
    data = ok_pdf(r)
    assert_valid_pdf(data)
    assert any(
        "LiberationSans lacks some of the characters" in w and "Liberation Sans" in w
        for w in warnings(r)
    )
    text = page_texts(data)[0]
    assert "Total: 1 234 € — café" in text
    assert "Quarterly" not in text


def test_replace_text_not_embedded_font(client):
    info = inspect(client, "no-embedded-fonts.pdf").json()
    run = info["pages"][0]["text_runs"][0]
    r = apply(
        client,
        "no-embedded-fonts.pdf",
        [
            {
                "op": "replace_text",
                "page": 1,
                "object_id": run["id"],
                "new_text": "Now embedded",
                "size": 20,
            }
        ],
    )
    data = ok_pdf(r)
    qpdf_check(data)
    assert any("Helvetica is not embedded" in w for w in warnings(r))
    assert "Now embedded" in page_texts(data)[0]


def test_replace_text_with_chosen_font(client):
    info = inspect(client, "simple.pdf").json()
    run = run_of(info, 1, "Second line of text.")
    r = apply(
        client,
        "simple.pdf",
        [
            {
                "op": "replace_text",
                "page": 1,
                "object_id": run["id"],
                "new_text": "Serif now",
                "font": "Noto Serif",
                "size": 16,
            }
        ],
    )
    data = ok_pdf(r)
    assert_valid_pdf(data)
    assert warnings(r) == []
    with open_pdf(data) as pdf:
        names = set()
        for xo in pdf.pages[0].resources.get("/XObject", {}).values():
            for f in xo.get("/Resources", {}).get("/Font", {}).values():
                names.add(str(f.BaseFont))
    assert any("NotoSerif" in n for n in names)


def test_replace_text_errors(client):
    info = inspect(client, "simple.pdf").json()
    path_id = info["pages"][0]["other_objects"][0]["id"]
    run_id = info["pages"][0]["text_runs"][0]["id"]
    error(
        apply(
            client,
            "simple.pdf",
            [{"op": "replace_text", "page": 1, "object_id": path_id, "new_text": "x"}],
        ),
        422,
        "not_text",
    )
    error(
        apply(
            client,
            "simple.pdf",
            [{"op": "replace_text", "page": 1, "object_id": "nonsense", "new_text": "x"}],
        ),
        422,
        "invalid_object_id",
    )
    error(
        apply(
            client,
            "simple.pdf",
            [
                {"op": "delete_object", "page": 1, "object_id": run_id},
                {"op": "delete_object", "page": 1, "object_id": run_id},
            ],
        ),
        409,
        "stale_object_id",
    )


def test_ids_survive_earlier_edits_on_the_page(client):
    info = inspect(client, "simple.pdf").json()
    first = run_of(info, 1, "Hello PDF Studio")["id"]
    last = run_of(info, 1, "Quarterly total: 1234")["id"]
    ops = [
        {"op": "delete_object", "page": 1, "object_id": first},
        {"op": "replace_text", "page": 1, "object_id": last, "new_text": "Quarterly total: 999"},
    ]
    data = ok_pdf(apply(client, "simple.pdf", ops))
    text = page_texts(data)[0]
    assert "Hello PDF Studio" not in text and "Quarterly total: 999" in text


def test_delete_and_move_objects(client):
    info = inspect(client, "image.pdf").json()
    image_id = info["pages"][0]["images"][0]["id"]
    caption = run_of(info, 1, "Caption under the image")["id"]
    ops = [
        {"op": "move_object", "page": 1, "object_id": image_id, "dx": 100, "dy": -200},
        {"op": "delete_object", "page": 1, "object_id": caption},
    ]
    data = ok_pdf(apply(client, "image.pdf", ops))
    assert_valid_pdf(data)
    after = inspect(client, data).json()["pages"][0]
    assert after["text_runs"] == []
    assert [round(v) for v in after["images"][0]["bbox"]] == [172, 300, 372, 400]


def test_added_content_can_be_moved_later(client):
    first = ok_pdf(
        apply(
            client,
            "simple.pdf",
            [{"op": "add_text", "page": 1, "x": 72, "y": 300, "text": "Movable", "size": 20}],
        )
    )
    added = [
        o for o in inspect(client, first).json()["pages"][0]["other_objects"] if o["type"] == "form"
    ]
    assert len(added) == 1
    second = ok_pdf(
        apply(
            client,
            first,
            [{"op": "move_object", "page": 1, "object_id": added[0]["id"], "dx": 0, "dy": 100}],
        )
    )
    moved = [
        o
        for o in inspect(client, second).json()["pages"][0]["other_objects"]
        if o["type"] == "form"
    ]
    assert round(moved[0]["bbox"][1] - added[0]["bbox"][1]) == 100


# ---- metadata and passwords -----------------------------------------------------------------


def test_set_metadata(client):
    ops = [
        {
            "op": "set_metadata",
            "title": "Quarterly report",
            "author": "Ana",
            "subject": "Q3",
            "keywords": "finance, q3",
        }
    ]
    data = ok_pdf(apply(client, "multipage.pdf", ops))
    assert_valid_pdf(data)
    meta = inspect(client, data).json()["metadata"]
    assert (meta["title"], meta["author"], meta["subject"], meta["keywords"]) == (
        "Quarterly report",
        "Ana",
        "Q3",
        "finance, q3",
    )
    with open_pdf(data) as pdf, pdf.open_metadata() as xmp:
        assert xmp["dc:title"] == "Quarterly report"


def test_set_password_and_permissions(client):
    ops = [{"op": "set_password", "user": "open-me", "owner": "admin", "permissions": ["print"]}]
    data = ok_pdf(apply(client, "simple.pdf", ops))
    with pytest.raises(pikepdf.PasswordError):
        pikepdf.open(io.BytesIO(data))
    with open_pdf(data, "open-me") as pdf:
        assert pdf.is_encrypted and pdf.encryption.R == 6
        assert pdf.allow.print_lowres and not pdf.allow.modify_other and not pdf.allow.extract
    with open_pdf(data, "admin") as pdf:
        assert pdf.owner_password_matched
    assert page_texts(data, "open-me")[0].startswith("Hello PDF Studio")
    error(
        apply(client, "simple.pdf", [{"op": "set_password", "user": "x", "permissions": []}]),
        422,
        "invalid_operation",
    )
    error(apply(client, "simple.pdf", [{"op": "set_password"}]), 422, "invalid_operation")


def test_encrypted_input_round_trip(client):
    r = apply(
        client,
        "encrypted.pdf",
        [{"op": "rotate_pages", "pages": [1], "degrees": 180}],
        password=USER_PASSWORD,
    )
    data = ok_pdf(r)
    assert any("not" in w and "set_password" in w for w in warnings(r))
    with open_pdf(data) as pdf:
        assert not pdf.is_encrypted
    r = apply(
        client,
        "encrypted.pdf",
        [{"op": "set_password", "user": USER_PASSWORD, "owner": OWNER_PASSWORD}],
        password=USER_PASSWORD,
    )
    with open_pdf(ok_pdf(r), USER_PASSWORD) as pdf:
        assert pdf.is_encrypted
    assert warnings(r) == []


def test_malformed_input_edits(client):
    r = apply(client, "malformed.pdf", [{"op": "set_metadata", "title": "Fixed"}])
    data = ok_pdf(r)
    assert_valid_pdf(data)
    assert any("repaired" in w for w in warnings(r))


def test_form_fields_survive_edits(client):
    data = ok_pdf(
        apply(
            client,
            "form.pdf",
            [{"op": "watermark", "text": "COPY", "opacity": 0.2, "rotation": 30}],
        )
    )
    fields = inspect(client, data).json()["form_fields"]
    assert fields == [{"name": "full_name", "type": "text", "value": "Ada", "page": 1}]


def test_additions_use_user_space_on_rotated_pages(client):
    """Coordinates are user space even when the page has /Rotate (the editor relies on it)."""
    ops = [
        {"op": "rotate_pages", "pages": [1], "degrees": 90},
        {
            "op": "add_shape",
            "page": 1,
            "kind": "rect",
            "x": 100,
            "y": 200,
            "w": 50,
            "h": 30,
            "fill": "#ff0000",
        },
        {
            "op": "add_text",
            "page": 1,
            "x": 300,
            "y": 300,
            "text": "Turned",
            "size": 20,
            "rotation": 90,
        },
    ]
    data = ok_pdf(apply(client, "simple.pdf", ops))
    assert_valid_pdf(data)
    forms = [
        o for o in inspect(client, data).json()["pages"][0]["other_objects"] if o["type"] == "form"
    ]
    boxes = sorted([round(v) for v in f["bbox"]] for f in forms)
    assert [100, 200, 150, 230] in boxes
    text_box = next(b for b in boxes if b != [100, 200, 150, 230])
    # Rotated 90° counter-clockwise about (300, 300): extends up from the baseline point, left of it.
    assert text_box[2] <= 302 and text_box[1] >= 298 and text_box[3] > 340
