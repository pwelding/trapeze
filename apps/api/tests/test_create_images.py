import io
import json

import pikepdf
import pytest
from PIL import Image, ImageOps

from tests.conftest import make_image
from tests.pdfcheck import assert_valid_pdf

URL = "/api/v1/pdf/create/from-images"


def _post(client, files, **form):
    multipart = [("files", (name, data, "application/octet-stream")) for name, data in files]
    return client.post(URL, files=multipart, data=form)


def _images(data: bytes) -> list[pikepdf.Stream]:
    with pikepdf.open(io.BytesIO(data)) as pdf:
        out = []
        for page in pdf.pages:
            for _, xobj in page.get_images().items():
                out.append((xobj.get("/Filter"), xobj.read_raw_bytes(), "/SMask" in xobj))
        return out


def _quadrant_colours(img: Image.Image) -> list[str]:
    """Classify the four quadrant centres as r(ed) / b(lue) / w(hite)."""
    w, h = img.size
    out = []
    for fx, fy in ((0.25, 0.25), (0.75, 0.25), (0.25, 0.75), (0.75, 0.75)):
        r, g, b = img.convert("RGB").getpixel((int(w * fx), int(h * fy)))
        out.append("r" if r > 150 and b < 120 else "b" if b > 150 and r < 120 else "w")
    return out


def test_jpeg_is_embedded_without_reencoding(client) -> None:
    jpg = make_image("JPEG", quality=80)
    prog = make_image("JPEG", progressive=True)
    gray = make_image("JPEG", mode="L")
    res = _post(client, [("a.jpg", jpg), ("b.jpg", prog), ("c.jpg", gray)])
    assert res.status_code == 200, res.text
    assert_valid_pdf(res.content, pages=3)
    embedded = _images(res.content)
    assert [e[0] for e in embedded] == ["/DCTDecode"] * 3
    assert [e[1] for e in embedded] == [jpg, prog, gray]


def test_page_matches_image_by_default(client) -> None:
    res = _post(client, [("a.png", make_image("PNG", size=(300, 150), dpi=(150, 150)))])
    with pikepdf.open(io.BytesIO(res.content)) as pdf:
        box = [float(v) for v in pdf.pages[0].mediabox]
    assert box == [0, 0, 144, 72]  # 300 px at 150 dpi = 2 in


def test_png_alpha_kept_as_soft_mask(client) -> None:
    im = Image.new("RGBA", (40, 40), (255, 0, 0, 0))
    im.paste((0, 0, 255, 255), (0, 0, 20, 40))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    res = _post(client, [("t.png", buf.getvalue())])
    pages = assert_valid_pdf(res.content, pages=1)
    assert _images(res.content)[0][2] is True
    page = pages[0].convert("RGB")
    assert page.getpixel((2, 10))[2] > 200  # opaque blue half
    assert page.getpixel((page.width - 3, 10)) == (255, 255, 255)  # transparent half shows paper


def test_multipage_tiff(client) -> None:
    frames = [Image.new("RGB", (50, 70), c) for c in ((255, 0, 0), (0, 255, 0), (0, 0, 255))]
    buf = io.BytesIO()
    frames[0].save(buf, "TIFF", save_all=True, append_images=frames[1:], compression="tiff_lzw")
    res = _post(client, [("scan.tif", buf.getvalue()), ("x.jpg", make_image("JPEG"))])
    pages = assert_valid_pdf(res.content, pages=4)
    assert pages[1].convert("RGB").getpixel((5, 5))[1] > 200


@pytest.mark.parametrize("orientation", range(1, 9))
def test_exif_orientation_matches_pillow(client, orientation) -> None:
    upright = Image.open(io.BytesIO(make_image("PNG", size=(120, 80))))
    exif = Image.Exif()
    exif[0x0112] = orientation
    # Store pixels so that applying the EXIF orientation yields the upright image.
    inverse = {2: 2, 3: 3, 4: 4, 5: 5, 6: 8, 7: 7, 8: 6}
    stored = (
        upright
        if orientation == 1
        else ImageOps.exif_transpose(_with_orientation(upright, inverse[orientation]))
    )
    buf = io.BytesIO()
    stored.save(buf, "JPEG", quality=95, exif=exif.tobytes())
    expected = ImageOps.exif_transpose(Image.open(io.BytesIO(buf.getvalue())))
    res = _post(client, [("o.jpg", buf.getvalue())])
    page = assert_valid_pdf(res.content, pages=1)[0]
    assert _images(res.content)[0][1] == buf.getvalue()  # still not re-encoded
    assert abs(page.width / page.height - expected.width / expected.height) < 0.05
    assert _quadrant_colours(page) == _quadrant_colours(expected) == ["r", "b", "b", "b"]


def _with_orientation(im: Image.Image, orientation: int) -> Image.Image:
    exif = Image.Exif()
    exif[0x0112] = orientation
    buf = io.BytesIO()
    im.save(buf, "PNG", exif=exif.tobytes())
    return Image.open(io.BytesIO(buf.getvalue()))


@pytest.mark.parametrize("fit", ["fit", "fill", "original"])
def test_fit_modes_on_a4(client, fit) -> None:
    res = _post(
        client,
        [("w.png", make_image("PNG", size=(400, 100)))],
        fit=fit,
        page_size="A4",
        orientation="portrait",
    )
    page = assert_valid_pdf(res.content, pages=1)[0].convert("RGB")
    w, h = page.size
    top_mid = page.getpixel((w // 2, 3))
    centre_left = page.getpixel((2, h // 2))
    if fit == "fill":
        assert top_mid != (255, 255, 255) and centre_left != (255, 255, 255)
    elif fit == "fit":
        assert top_mid == (255, 255, 255) and centre_left != (255, 255, 255)
    else:
        assert top_mid == (255, 255, 255) and centre_left == (255, 255, 255)


def test_original_larger_than_page_warns(client) -> None:
    res = _post(
        client, [("big.png", make_image("PNG", size=(2000, 200)))], fit="original", page_size="A4"
    )
    assert res.status_code == 200
    assert "cropped" in json.loads(res.headers["x-warnings"])[0]


def test_cmyk_jpeg_reencoded_with_warning(client) -> None:
    res = _post(client, [("c.jpg", make_image("JPEG", mode="CMYK"))])
    assert res.status_code == 200
    assert_valid_pdf(res.content, pages=1)
    assert "CMYK" in json.loads(res.headers["x-warnings"])[0]


def test_wrong_magic_bytes_rejected(client) -> None:
    res = _post(client, [("photo.png", b"this is not an image at all")])
    assert res.status_code == 415
    assert res.json()["error"]["code"] == "unsupported_media_type"


def test_pdf_disguised_as_image_rejected(client) -> None:
    res = _post(client, [("photo.jpg", b"%PDF-1.7\n...")])
    assert res.status_code == 415


def test_truncated_image_rejected(client) -> None:
    data = make_image("PNG", size=(200, 200))[:120]
    res = _post(client, [("t.png", data)])
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "invalid_image"


def test_pixel_bomb_rejected(client, monkeypatch) -> None:
    from pdfstudio.settings import settings

    monkeypatch.setattr(settings, "max_image_pixels", 1000)
    res = _post(client, [("b.png", make_image("PNG", size=(100, 100)))])
    assert res.status_code == 413
    assert res.json()["error"]["code"] == "image_too_large"


def test_custom_page_size_rejected_for_images(client) -> None:
    res = _post(client, [("a.png", make_image("PNG"))], page_size="custom")
    assert res.status_code == 422


def test_no_files_is_client_error(client) -> None:
    res = client.post(URL, data={"fit": "fit"})
    assert res.status_code == 422
