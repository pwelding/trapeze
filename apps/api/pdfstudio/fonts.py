"""Open-font registry for PDF creation.

Only open fonts are used (Noto, Liberation, DejaVu). Fonts are found on disk under
settings.font_dirs, registered with ReportLab as TrueType (always embedded, subset),
and chained for per-character fallback so Latin, Greek, Cyrillic and CJK text all render.

Noto Sans CJK ships with PostScript (CFF) outlines, which ReportLab cannot embed. It is
converted once to TrueType outlines with fontTools and cached (see build_cjk_cache).
"""

from __future__ import annotations

import argparse
import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path

from reportlab.lib.fonts import addMapping
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

from .settings import settings

log = logging.getLogger(__name__)

STYLES = ("regular", "bold", "italic", "bolditalic")

# Public family name -> file name per style. Order of FAMILIES is the order shown to users.
FAMILIES: dict[str, dict[str, str]] = {
    "Noto Sans": {
        s: f"NotoSans-{n}.ttf"
        for s, n in zip(STYLES, ("Regular", "Bold", "Italic", "BoldItalic"), strict=True)
    },
    "Noto Serif": {
        s: f"NotoSerif-{n}.ttf"
        for s, n in zip(STYLES, ("Regular", "Bold", "Italic", "BoldItalic"), strict=True)
    },
    "Liberation Sans": {
        s: f"LiberationSans-{n}.ttf"
        for s, n in zip(STYLES, ("Regular", "Bold", "Italic", "BoldItalic"), strict=True)
    },
    "Liberation Serif": {
        s: f"LiberationSerif-{n}.ttf"
        for s, n in zip(STYLES, ("Regular", "Bold", "Italic", "BoldItalic"), strict=True)
    },
    "Liberation Mono": {
        s: f"LiberationMono-{n}.ttf"
        for s, n in zip(STYLES, ("Regular", "Bold", "Italic", "BoldItalic"), strict=True)
    },
}
DEFAULT_FAMILY = "Noto Sans"
MONO_FAMILY = "Liberation Mono"
# Fallback families, tried in order after the requested family.
FALLBACK_FAMILIES = ("Noto Sans", "Noto Sans CJK", "DejaVu Sans")
_DEJAVU = {
    s: f"DejaVuSans{n}.ttf"
    for s, n in zip(STYLES, ("", "-Bold", "-Oblique", "-BoldOblique"), strict=True)
}
CJK_SOURCE = "NotoSansCJK-Regular.ttc"
CJK_SUBFONT = "Noto Sans CJK SC"
CJK_CACHE_NAME = "NotoSansCJKsc-Regular-glyf.ttf"


class FontUnavailableError(RuntimeError):
    pass


def _find(filename: str) -> Path | None:
    for root in settings.font_dirs:
        if root.is_dir():
            for hit in root.rglob(filename):
                return hit
    return None


def _rl_name(family: str, style: str) -> str:
    return f"{family.replace(' ', '')}-{style}"


@dataclass
class Family:
    name: str
    faces: dict[str, str] = field(default_factory=dict)  # style -> reportlab font name
    cmap: frozenset[int] = frozenset()

    @property
    def regular(self) -> str:
        return self.faces["regular"]

    def has(self, ch: str) -> bool:
        return ord(ch) in self.cmap


_lock = threading.Lock()
_registered: dict[str, Family] = {}


def _register(name: str, files: dict[str, Path]) -> Family:
    fam = Family(name)
    for style in STYLES:
        path = files.get(style) or files["regular"]
        rl = _rl_name(name, style)
        if rl not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(rl, str(path)))
        fam.faces[style] = rl
    for style, (bold, italic) in zip(STYLES, ((0, 0), (1, 0), (0, 1), (1, 1)), strict=True):
        addMapping(fam.regular, bold, italic, fam.faces[style])
    face = pdfmetrics.getFont(fam.regular).face
    fam.cmap = frozenset(face.charToGlyph.keys())
    return fam


def _files_for(name: str) -> dict[str, Path]:
    if name == "Noto Sans CJK":
        return {"regular": build_cjk_cache()}
    spec = _DEJAVU if name == "DejaVu Sans" else FAMILIES[name]
    files = {s: p for s, fn in spec.items() if (p := _find(fn))}
    if "regular" not in files:
        raise FontUnavailableError(f"Font '{name}' is not installed")
    return files


def get_family(name: str) -> Family:
    with _lock:
        if name not in _registered:
            _registered[name] = _register(name, _files_for(name))
        return _registered[name]


def available_families() -> dict[str, bool]:
    return {name: _find(spec["regular"]) is not None for name, spec in FAMILIES.items()}


def fallback_chain(primary: str) -> list[Family]:
    """Requested family first, then fallbacks that are installed."""
    chain = [get_family(primary)]
    for name in FALLBACK_FAMILIES:
        if name == primary:
            continue
        try:
            chain.append(get_family(name))
        except FontUnavailableError:
            log.warning("fallback font %s unavailable", name)
    return chain


def build_cjk_cache() -> Path:
    """Return a TrueType-outline copy of Noto Sans CJK SC, creating it if needed (~30 s once)."""
    target = settings.font_cache_dir / CJK_CACHE_NAME
    if target.exists():
        return target
    source = _find(CJK_SOURCE)
    if source is None:
        raise FontUnavailableError("Noto Sans CJK is not installed")
    from fontTools.pens.cu2quPen import Cu2QuPen
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    from fontTools.ttLib import TTCollection, newTable

    collection = TTCollection(str(source))
    font = next(f for f in collection.fonts if f["name"].getDebugName(4) == CJK_SUBFONT)
    order = font.getGlyphOrder()
    glyphset = font.getGlyphSet()
    glyf = newTable("glyf")
    glyf.glyphOrder = order
    glyf.glyphs = {}
    for gname in order:
        pen = TTGlyphPen(glyphset)
        glyphset[gname].draw(Cu2QuPen(pen, 1.0, reverse_direction=True))
        glyf[gname] = pen.glyph()
    font["glyf"] = glyf
    font["loca"] = newTable("loca")
    for tag in ("CFF ", "VORG"):
        if tag in font:
            del font[tag]
    maxp = newTable("maxp")
    maxp.tableVersion = 0x00010000
    for attr in (
        "maxZones",
        "maxTwilightPoints",
        "maxStorage",
        "maxFunctionDefs",
        "maxInstructionDefs",
        "maxStackElements",
        "maxSizeOfInstructions",
        "maxComponentElements",
    ):
        setattr(maxp, attr, 0)
    maxp.maxZones = 1
    maxp.numGlyphs = len(order)
    font["maxp"] = maxp
    font["head"].glyphDataFormat = 0
    font["post"].formatType = 3.0
    font.sfntVersion = "\x00\x01\x00\x00"
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    font.save(str(tmp))
    tmp.replace(target)
    return target


def main() -> None:
    ap = argparse.ArgumentParser(description="Prepare font caches")
    ap.add_argument("--build-cache", action="store_true")
    args = ap.parse_args()
    if args.build_cache:
        print(build_cjk_cache())


if __name__ == "__main__":
    main()
