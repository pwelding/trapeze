import base64
import io
import json

import pikepdf
import pypdfium2 as pdfium
import pytest

from tests.conftest import make_image
from tests.pdfcheck import assert_valid_pdf, save_debug

URL = "/api/v1/pdf/create/from-text"
PNG_URI = "data:image/png;base64," + base64.b64encode(make_image("PNG", size=(200, 100))).decode()

MARKDOWN = f"""# Report title

Intro with **bold**, *italic*, `inline code` and a [link](https://example.org).

## Lists

- first item
- second item
  - nested item
1. one
2. two

## Code

```python
def hello(name):
    return f"hi {{name}}"  # a very long line that has to wrap because it does not fit on the page at all, really
```

## Table

| Name | Value |
|------|-------|
| alpha | 1 |
| beta | 2 |

## Image

![chart]({PNG_URI})

> A quoted line.

---

Ελληνικά, Русский текст, 中文测试，日本語のテキスト, 한국어.
"""


def _post(client, **body):
    return client.post(URL, json=body)


def _text(data: bytes) -> str:
    pdf = pdfium.PdfDocument(data)
    return "\n".join(pdf[i].get_textpage().get_text_range() for i in range(len(pdf)))


def _font_names(data: bytes) -> set[str]:
    names = set()
    with pikepdf.open(io.BytesIO(data)) as pdf:
        for page in pdf.pages:
            for _, f in page.obj.Resources.get("/Font", {}).items():
                names.add(str(f.BaseFont).split("+")[-1])
    return names


def _outline(data: bytes) -> list[str]:
    with pikepdf.open(io.BytesIO(data)) as pdf, pdf.open_outline() as outline:
        out = []

        def walk(items, depth):
            for it in items:
                out.append("  " * depth + it.title)
                walk(it.children, depth + 1)

        walk(outline.root, 0)
        return out


def test_markdown_full_feature_set(client) -> None:
    res = _post(client, format="markdown", content=MARKDOWN, title="Report")
    assert res.status_code == 200, res.text
    save_debug(res.content, "markdown.pdf")
    assert "x-warnings" not in res.headers, res.headers.get("x-warnings")
    assert_valid_pdf(res.content)
    text = _text(res.content)
    for needle in (
        "Report title",
        "second item",
        "nested item",
        "def hello",
        "alpha",
        "beta",
        "Ελληνικά",
        "Русский",
        "中文测试",
        "日本語",
        "한국어",
        "A quoted line",
    ):
        assert needle in text, needle
    fonts = _font_names(res.content)
    assert {"NotoSans-Regular", "NotoSans-Bold", "LiberationMono", "NotoSansCJKsc-Regular"} <= fonts
    assert not any(f.startswith(("Helvetica", "Times", "Courier")) for f in fonts)
    with pikepdf.open(io.BytesIO(res.content)) as pdf:
        assert len(list(pdf.pages[0].get_images())) or len(pdf.pages) > 1
        assert str(pdf.docinfo["/Title"]) == "Report"
    assert _outline(res.content)[:2] == ["Report title", "  Lists"]


def test_automatic_page_breaks(client) -> None:
    content = "\n\n".join(f"Paragraph {i} " + "lorem ipsum " * 40 for i in range(120))
    res = _post(client, format="plain", content=content, page_size="Letter")
    pages = assert_valid_pdf(res.content)
    assert len(pages) > 5
    assert "Paragraph 119" in _text(res.content)


def test_plain_text_keeps_line_breaks_and_form_feed(client) -> None:
    res = _post(client, format="plain", content="line one\nline two\n  indented\fpage two")
    pages = assert_valid_pdf(res.content, pages=2)
    text = _text(res.content)
    assert "line one" in text and "line two" in text and "page two" in text
    assert len(pages) == 2


def test_markup_is_not_interpreted_in_plain_text(client) -> None:
    res = _post(client, format="plain", content="<b>not bold</b> & <script>x</script>")
    assert_valid_pdf(res.content, pages=1)
    assert "<b>not bold</b> & <script>x</script>" in _text(res.content)


def test_raw_html_in_markdown_is_escaped(client) -> None:
    res = _post(client, format="markdown", content="hi <script>alert(1)</script>")
    assert_valid_pdf(res.content, pages=1)
    assert "<script>alert(1)</script>" in _text(res.content)


def test_html_subset_and_sanitising(client) -> None:
    html = f"""
    <h1 onclick="x()">Title</h1>
    <script>document.write('evil')</script>
    <style>p {{ color: red }}</style>
    <p>Para <strong>bold</strong> <em>it</em> <marquee>legacy</marquee></p>
    <ul><li>a</li><li>b<ol><li>b1</li></ol></li></ul>
    <table><tr><th>H1</th><th>H2</th></tr><tr><td>c1</td><td>c2</td></tr></table>
    <img src="{PNG_URI}" alt="inline">
    <img src="https://example.org/remote.png" alt="remote pic">
    <a href="javascript:alert(1)">bad link</a>
    """
    res = _post(client, format="html", content=html)
    assert res.status_code == 200
    assert_valid_pdf(res.content)
    text = _text(res.content)
    assert "Title" in text and "bold" in text and "legacy" in text and "c2" in text and "b1" in text
    assert "evil" not in text and "color: red" not in text
    warnings = json.loads(res.headers["x-warnings"])
    joined = " ".join(warnings)
    for fragment in (
        "<script>",
        "<style>",
        "<marquee>",
        "event-handler",
        "data: URIs",
        "URL schemes",
    ):
        assert fragment in joined, fragment


@pytest.mark.parametrize(
    "font", ["Noto Serif", "Liberation Sans", "Liberation Serif", "Liberation Mono"]
)
def test_fonts_selectable_and_embedded(client, font) -> None:
    res = _post(
        client, format="markdown", content="# Head\n\nBody **bold** *it* Привет 漢字", font=font
    )
    assert res.status_code == 200
    assert_valid_pdf(res.content, pages=1)
    assert any(n.startswith(font.replace(" ", "")) for n in _font_names(res.content))


def test_missing_glyph_reported(client) -> None:
    res = _post(client, format="plain", content="private use \ue000 here")
    assert res.status_code == 200
    assert "no glyph" in json.loads(res.headers["x-warnings"])[0]


def test_page_limit_enforced(client, monkeypatch) -> None:
    from pdfstudio.settings import settings

    monkeypatch.setattr(settings, "max_pages", 2)
    res = _post(client, format="plain", content="\f".join(["page"] * 5))
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "too_many_pages"


def test_margins_and_sizes(client) -> None:
    res = _post(
        client,
        format="plain",
        content="x",
        page_size="custom",
        width_mm=80,
        height_mm=80,
        margins_mm=5,
    )
    assert_valid_pdf(res.content, pages=1)
    bad = _post(
        client,
        format="plain",
        content="x",
        page_size="custom",
        width_mm=40,
        height_mm=40,
        margins_mm=20,
    )
    assert bad.status_code == 422


def test_unknown_font_rejected(client) -> None:
    assert _post(client, content="x", font="Comic Sans").status_code == 422


def test_heading_levels_may_skip(client) -> None:
    res = _post(client, format="html", content="<h3>Deep first</h3><h1>Top</h1><h4>Skip</h4>")
    assert res.status_code == 200
    assert _outline(res.content) == ["Deep first", "Top", "  Skip"]
