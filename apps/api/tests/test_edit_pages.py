"""Page operations: rotate, delete, reorder, insert, extract, merge, split."""

from __future__ import annotations

import io
import zipfile

from tests.editkit import apply, error, fixture, inspect, ok_pdf, open_pdf, page_texts, warnings
from tests.pdfcheck import assert_valid_pdf


def _titles(texts: list[str]) -> list[str]:
    return [t.split("\r\n")[0] for t in texts]


def _bookmarks(data: bytes) -> list[tuple[str, int]]:
    with open_pdf(data) as pdf:
        index = {p.obj.objgen: i + 1 for i, p in enumerate(pdf.pages)}
        with pdf.open_outline() as outline:
            return [(item.title, index[item.destination[0].objgen]) for item in outline.root]


def test_rotate_keeps_structure(client):
    r = apply(client, "multipage.pdf", [{"op": "rotate_pages", "pages": [1, 3], "degrees": 90}])
    data = ok_pdf(r)
    assert_valid_pdf(data, pages=5)
    with open_pdf(data) as pdf:
        assert [int(p.obj.get("/Rotate", 0)) for p in pdf.pages] == [90, 0, 90, 0, 0]
        assert str(pdf.docinfo["/Author"]) == "Fixture Author"
    info = inspect(client, data).json()
    assert info["bookmarks"] == 5
    links = [a for p in info["pages"] for a in p["annotations"] if a["subtype"] == "Link"]
    assert len(links) == 2
    assert warnings(r) == []


def test_rotate_accumulates(client):
    ops = [{"op": "rotate_pages", "pages": [2], "degrees": 270}] * 2
    with open_pdf(ok_pdf(apply(client, "multipage.pdf", ops))) as pdf:
        assert int(pdf.pages[1].obj.Rotate) == 180


def test_delete_prunes_bookmarks_and_links(client):
    r = apply(client, "multipage.pdf", [{"op": "delete_pages", "pages": [3]}])
    data = ok_pdf(r)
    assert_valid_pdf(data, pages=4)
    assert _titles(page_texts(data)) == ["Page 1", "Page 2", "Page 4", "Page 5"]
    assert _bookmarks(data) == [
        ("Chapter 1", 1),
        ("Chapter 2", 2),
        ("Chapter 4", 3),
        ("Chapter 5", 4),
    ]
    info = inspect(client, data).json()
    links = [a for p in info["pages"] for a in p["annotations"]]
    assert [a.get("uri") for a in links] == ["https://example.org/"]  # page-3 link removed
    w = warnings(r)
    assert any("1 bookmark" in x for x in w) and any("1 link" in x for x in w)


def test_delete_all_pages_rejected(client):
    ops = [{"op": "delete_pages", "pages": [1, 2, 3, 4, 5]}]
    body = error(apply(client, "multipage.pdf", ops), 422, "invalid_operation")
    assert body["details"] == {"operation_index": 0, "op": "delete_pages"}


def test_reorder(client):
    data = ok_pdf(
        apply(client, "multipage.pdf", [{"op": "reorder_pages", "order": [5, 4, 3, 2, 1]}])
    )
    assert_valid_pdf(data, pages=5)
    assert _titles(page_texts(data)) == ["Page 5", "Page 4", "Page 3", "Page 2", "Page 1"]
    # Bookmarks follow their pages.
    assert _bookmarks(data)[0] == ("Chapter 1", 5)


def test_reorder_must_be_permutation(client):
    error(
        apply(client, "multipage.pdf", [{"op": "reorder_pages", "order": [1, 2]}]),
        422,
        "invalid_operation",
    )


def test_insert_blank_and_from_file(client):
    ops = [
        {"op": "insert_pages", "at": 2, "source": "blank"},
        {"op": "insert_pages", "at": 7, "source": 0},
    ]
    r = apply(client, "multipage.pdf", ops, attachments=[("s.pdf", fixture("simple.pdf"))])
    data = ok_pdf(r)
    assert_valid_pdf(data, pages=7)
    texts = page_texts(data)
    assert texts[1] == ""
    assert texts[6].startswith("Hello PDF Studio")
    with open_pdf(data) as pdf:
        assert [round(float(v)) for v in pdf.pages[1].mediabox] == [0, 0, 595, 842]
        assert [round(float(v)) for v in pdf.pages[6].mediabox] == [0, 0, 612, 792]


def test_insert_selected_pages_and_errors(client):
    att = [("m.pdf", fixture("multipage.pdf"))]
    ops = [{"op": "insert_pages", "at": 1, "source": 0, "pages": [4, 2]}]
    data = ok_pdf(apply(client, "simple.pdf", ops, attachments=att))
    assert _titles(page_texts(data))[:2] == ["Page 4", "Page 2"]
    bad = [
        {"op": "rotate_pages", "pages": [1], "degrees": 90},
        {"op": "insert_pages", "at": 9, "source": "blank"},
    ]
    body = error(apply(client, "simple.pdf", bad), 422, "page_out_of_range")
    assert body["details"]["operation_index"] == 1
    error(
        apply(client, "simple.pdf", [{"op": "insert_pages", "at": 1, "source": 3}]),
        422,
        "missing_attachment",
    )
    error(
        apply(client, "simple.pdf", ops, attachments=[("x.pdf", b"not a pdf")]),
        415,
        "unsupported_media_type",
    )


def test_extract(client):
    r = apply(client, "multipage.pdf", [{"op": "extract_pages", "pages": [4, 2]}])
    data = ok_pdf(r)
    assert_valid_pdf(data, pages=2)
    assert _titles(page_texts(data)) == ["Page 4", "Page 2"]
    assert sorted(_bookmarks(data)) == [("Chapter 2", 2), ("Chapter 4", 1)]


def test_merge_with_order(client):
    att = [("s.pdf", fixture("simple.pdf")), ("i.pdf", fixture("image.pdf"))]
    ops = [{"op": "merge", "files": [0, 1], "order": [2, 0, 1]}]
    r = apply(client, "multipage.pdf", ops, attachments=att)
    data = ok_pdf(r)
    assert_valid_pdf(data, pages=7)
    texts = page_texts(data)
    assert texts[0].startswith("Caption under the image")
    assert texts[1].startswith("Page 1")
    assert texts[6].startswith("Hello PDF Studio")
    assert inspect(client, data).json()["bookmarks"] == 5


def test_merge_warns_about_foreign_bookmarks(client):
    att = [("m.pdf", fixture("multipage.pdf"))]
    r = apply(client, "simple.pdf", [{"op": "merge", "files": [0]}], attachments=att)
    ok_pdf(r)
    assert any("Bookmarks in attachment 0" in w for w in warnings(r))
    error(
        apply(client, "simple.pdf", [{"op": "merge", "files": [0], "order": [0]}], attachments=att),
        422,
        "invalid_operation",
    )


def test_split_returns_zip(client):
    ops = [
        {"op": "rotate_pages", "pages": [1], "degrees": 90},
        {"op": "split", "ranges": ["1-2", "3", "4-5"]},
    ]
    r = apply(client, "multipage.pdf", ops)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        names = zf.namelist()
        assert names == ["part-001.pdf", "part-002.pdf", "part-003.pdf"]
        parts = [zf.read(n) for n in names]
    for part, n in zip(parts, (2, 1, 2), strict=True):
        assert_valid_pdf(part, pages=n)
    assert _titles(page_texts(parts[1])) == ["Page 3"]
    with open_pdf(parts[0]) as pdf:
        assert int(pdf.pages[0].obj.Rotate) == 90


def test_split_rules(client):
    ops = [{"op": "split", "ranges": ["1"]}, {"op": "rotate_pages", "pages": [1], "degrees": 90}]
    error(apply(client, "multipage.pdf", ops), 422, "invalid_operation")
    error(
        apply(client, "multipage.pdf", [{"op": "split", "ranges": ["4-9"]}]),
        422,
        "page_out_of_range",
    )
    error(
        apply(client, "multipage.pdf", [{"op": "split", "ranges": ["a-b"]}]),
        422,
        "invalid_operation",
    )


def test_invalid_operations(client):
    body = error(
        apply(client, "simple.pdf", [{"op": "rotate_pages", "pages": [1], "degrees": 45}]),
        422,
        "invalid_operation",
    )
    assert body["details"]["operation_index"] == 0
    assert body["details"]["op"] == "rotate_pages"
    error(apply(client, "simple.pdf", [{"op": "explode"}]), 422, "invalid_operation")
    r = client.post(
        "/api/v1/pdf/edit/apply",
        files=[("file", ("a.pdf", fixture("simple.pdf"), "application/pdf"))],
        data={"operations": "{not json"},
    )
    error(r, 422, "invalid_operation")
    error(apply(client, "simple.pdf", []), 422, "invalid_operation")


def test_original_upload_untouched(client):
    before = fixture("multipage.pdf")
    out = ok_pdf(apply(client, before, [{"op": "delete_pages", "pages": [1]}]))
    assert out != before
    assert fixture("multipage.pdf") == before
