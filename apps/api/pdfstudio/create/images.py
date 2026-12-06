"""Images (JPEG, PNG, multi-page TIFF) to PDF.

JPEG data is embedded byte-for-byte (DCTDecode, no re-encoding); EXIF orientation is applied
with a page transform instead of rotating pixels. CMYK JPEGs are re-encoded to RGB because
their colour inversion conventions are not portable, and a warning says so. PNG and TIFF
frames are embedded losslessly (Flate), with alpha kept as a soft mask.
"""

from __future__ import annotations

import io
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import pikepdf
from PIL import Image, ImageOps, ImageSequence

from ..errors import ApiError
from ..settings import settings
from ..uploads import sniff
from .pages import NAMED_SIZES, PageSizeName

Fit = Literal["fit", "fill", "original"]
ImagePageSize = Literal["image"] | PageSizeName
ImageOrientation = Literal["auto", "portrait", "landscape"]
MAX_PAGE_PT = 14400.0
_KEEP_MODES = {"L", "RGB", "CMYK"}
_COLORSPACE = {"L": "/DeviceGray", "RGB": "/DeviceRGB", "CMYK": "/DeviceCMYK"}
# EXIF orientation -> (a, b, c, d) of the PDF matrix that displays the stored pixels upright.
ORIENT_MATRIX = {
    1: (1, 0, 0, 1),
    2: (-1, 0, 0, 1),
    3: (-1, 0, 0, -1),
    4: (1, 0, 0, -1),
    5: (0, -1, -1, 0),
    6: (0, -1, 1, 0),
    7: (0, 1, 1, 0),
    8: (0, 1, -1, 0),
}


@dataclass
class Frame:
    """One page worth of image. Either `jpeg` (raw bytes to pass through) or `image` is set."""

    width_px: int  # displayed size (after EXIF orientation)
    height_px: int
    dpi: tuple[float, float]
    label: str
    jpeg: bytes | None = None
    jpeg_mode: str = "RGB"
    stored_size: tuple[int, int] = (0, 0)
    image: Image.Image | None = None
    orientation: int = 1  # EXIF orientation still to apply when drawing (JPEG passthrough only)


def _dpi(im: Image.Image) -> tuple[float, float]:
    dpi = im.info.get("dpi")
    try:
        x, y = float(dpi[0]), float(dpi[1])  # type: ignore[index]
        if 10 <= x <= 10000 and 10 <= y <= 10000:
            # PNG stores pixels per metre, so 150 dpi reads back as 149.9994; snap to integers.
            return tuple(round(v) if abs(v - round(v)) < 0.05 else v for v in (x, y))  # type: ignore[return-value]
    except (TypeError, ValueError, IndexError):
        pass
    return 72.0, 72.0


def _check_pixels(im: Image.Image, label: str) -> None:
    w, h = im.size
    if w * h > settings.max_image_pixels:
        raise ApiError(
            413,
            "image_too_large",
            f"{label} is {w}x{h} pixels; limit is {settings.max_image_pixels}",
        )


def _jpeg_frames(path: Path, label: str, warnings: list[str]) -> list[Frame]:
    raw = path.read_bytes()
    with Image.open(io.BytesIO(raw)) as im:
        _check_pixels(im, label)
        orientation = int(im.getexif().get(0x0112, 1) or 1)
        if orientation not in ORIENT_MATRIX:
            orientation = 1
        dpi = _dpi(im)
        if im.mode == "CMYK":
            warnings.append(f"{label}: CMYK JPEG was converted to RGB (re-encoded)")
            rgb = ImageOps.exif_transpose(im.convert("RGB"))
            out = io.BytesIO()
            rgb.save(out, "JPEG", quality=95)
            return [Frame(rgb.width, rgb.height, dpi, label, out.getvalue(), "RGB", rgb.size)]
        if im.mode not in ("L", "RGB"):
            raise ApiError(422, "invalid_image", f"{label}: unsupported JPEG colour mode {im.mode}")
        im.load()  # full decode once, to reject truncated/corrupt files up front
        stored = im.size
        mode = im.mode
    w, h = (stored[1], stored[0]) if orientation >= 5 else stored
    return [Frame(w, h, dpi, label, raw, mode, stored, orientation=orientation)]


def _normalise(frame: Image.Image, label: str, warnings: list[str]) -> Image.Image:
    if frame.mode in _KEEP_MODES or frame.mode == "RGBA":
        return frame
    if frame.mode == "1":
        return frame.convert("L")
    if frame.mode == "P":
        return frame.convert("RGBA" if "transparency" in frame.info else "RGB")
    if frame.mode == "LA":
        return frame.convert("RGBA")
    warnings.append(f"{label}: {frame.mode} image converted to RGB")
    return frame.convert("RGB")


def _raster_frames(path: Path, label: str, warnings: list[str]) -> list[Frame]:
    frames: list[Frame] = []
    with Image.open(path) as im:
        n = getattr(im, "n_frames", 1)
        if n > settings.max_pages:
            raise ApiError(
                422, "too_many_pages", f"{label} has {n} pages; limit is {settings.max_pages}"
            )
        for i, frame in enumerate(ImageSequence.Iterator(im)):
            _check_pixels(frame, label)
            frame.load()
            img = ImageOps.exif_transpose(_normalise(frame.copy(), label, warnings))
            name = f"{label} page {i + 1}" if n > 1 else label
            frames.append(Frame(img.width, img.height, _dpi(frame), name, image=img))
    return frames


def load_frames(path: Path, label: str, warnings: list[str]) -> list[Frame]:
    with path.open("rb") as fh:
        kind = sniff(fh.read(16))
    if kind not in ("jpeg", "png", "tiff"):
        raise ApiError(415, "unsupported_media_type", f"{label} is not a JPEG, PNG or TIFF image")
    try:
        if kind == "jpeg":
            return _jpeg_frames(path, label, warnings)
        return _raster_frames(path, label, warnings)
    except ApiError:
        raise
    except (Image.DecompressionBombError, OSError, ValueError, SyntaxError) as exc:
        raise ApiError(422, "invalid_image", f"{label} could not be decoded") from exc


def _page_size(
    name: ImagePageSize, orientation: ImageOrientation, natural: tuple[float, float]
) -> tuple[float, float]:
    if name == "image":
        return natural
    if name == "custom":
        raise ApiError(
            422,
            "invalid_request",
            "custom page_size is not supported for images; use a named size or 'image'",
        )
    w, h = NAMED_SIZES[name]
    landscape = natural[0] > natural[1] if orientation == "auto" else orientation == "landscape"
    return (max(w, h), min(w, h)) if landscape else (min(w, h), max(w, h))


def create_from_images(
    paths: list[tuple[Path, str]], fit: Fit, page_size: ImagePageSize, orientation: ImageOrientation
) -> tuple[bytes, list[str]]:
    warnings: list[str] = []
    frames: list[Frame] = []
    for path, label in paths:
        frames.extend(load_frames(path, label, warnings))
        if len(frames) > settings.max_pages:
            raise ApiError(
                422, "too_many_pages", f"Images add up to more than {settings.max_pages} pages"
            )
    if not frames:
        raise ApiError(422, "invalid_request", "No images supplied")

    pdf = pikepdf.new()
    for fr in frames:
        nat_w = fr.width_px * 72.0 / fr.dpi[0]
        nat_h = fr.height_px * 72.0 / fr.dpi[1]
        if page_size == "image" and max(nat_w, nat_h) > MAX_PAGE_PT:
            shrink = MAX_PAGE_PT / max(nat_w, nat_h)
            nat_w, nat_h = nat_w * shrink, nat_h * shrink
            warnings.append(f"{fr.label}: scaled down to fit the maximum PDF page size")
        pw, ph = _page_size(page_size, orientation, (nat_w, nat_h))
        if page_size == "image" or fit == "original":
            box_w, box_h = nat_w, nat_h
        else:
            scale = (min if fit == "fit" else max)(pw / nat_w, ph / nat_h)
            box_w, box_h = nat_w * scale, nat_h * scale
        if fit == "original" and page_size != "image" and (box_w > pw + 0.01 or box_h > ph + 0.01):
            warnings.append(f"{fr.label}: larger than the page at original size; edges are cropped")

        xobj = image_xobject(pdf, fr)
        a, b, c, d = ORIENT_MATRIX[fr.orientation]
        draw_w, draw_h = (box_h, box_w) if fr.orientation >= 5 else (box_w, box_h)
        ops = [
            "q",
            f"0 0 {pw:.4f} {ph:.4f} re W n",
            f"1 0 0 1 {pw / 2:.4f} {ph / 2:.4f} cm",
            f"{a} {b} {c} {d} 0 0 cm",
            f"{draw_w:.4f} 0 0 {draw_h:.4f} {-draw_w / 2:.4f} {-draw_h / 2:.4f} cm",
            "/Im0 Do",
            "Q",
        ]
        page = pdf.add_blank_page(page_size=(pw, ph))
        page.obj.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(Im0=xobj))
        page.obj.Contents = pdf.make_stream("\n".join(ops).encode())
    pdf.docinfo["/Creator"] = "PDF Studio"
    buf = io.BytesIO()
    pdf.save(buf)
    return buf.getvalue(), warnings


def image_xobject(pdf: pikepdf.Pdf, fr: Frame) -> pikepdf.Stream:
    if fr.jpeg is not None:
        w, h = fr.stored_size
        return pikepdf.Stream(
            pdf,
            fr.jpeg,
            Type=pikepdf.Name.XObject,
            Subtype=pikepdf.Name.Image,
            Width=w,
            Height=h,
            ColorSpace=pikepdf.Name(_COLORSPACE[fr.jpeg_mode]),
            BitsPerComponent=8,
            Filter=pikepdf.Name.DCTDecode,
        )
    assert fr.image is not None  # noqa: S101 (invariant of Frame)
    img = fr.image
    smask = None
    if img.mode == "RGBA":
        alpha = img.getchannel("A")
        if alpha.getextrema() != (255, 255):
            smask = _flate_image(pdf, alpha)
        img = img.convert("RGB")
    xobj = _flate_image(pdf, img)
    if smask is not None:
        xobj.SMask = smask
    return xobj


def _flate_image(pdf: pikepdf.Pdf, img: Image.Image) -> pikepdf.Stream:
    return pikepdf.Stream(
        pdf,
        zlib.compress(img.tobytes(), 6),
        Type=pikepdf.Name.XObject,
        Subtype=pikepdf.Name.Image,
        Width=img.width,
        Height=img.height,
        ColorSpace=pikepdf.Name(_COLORSPACE[img.mode]),
        BitsPerComponent=8,
        Filter=pikepdf.Name.FlateDecode,
    )
