"""Identify office uploads by content, and reject unsafe, encrypted or corrupt ones early."""

from __future__ import annotations

import html
import re
import struct
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import olefile

from ..errors import ApiError
from ..settings import settings
from ..uploads import sniff

Kind = Literal["docx", "doc", "odt", "rtf", "txt", "xlsx", "ods", "pptx", "odp"]
SUPPORTED: tuple[Kind, ...] = ("docx", "doc", "odt", "rtf", "txt", "xlsx", "ods", "pptx", "odp")
FAMILY: dict[Kind, Literal["text", "spreadsheet", "presentation"]] = {
    "docx": "text",
    "doc": "text",
    "odt": "text",
    "rtf": "text",
    "txt": "text",
    "xlsx": "spreadsheet",
    "ods": "spreadsheet",
    "pptx": "presentation",
    "odp": "presentation",
}
_ODF_MIMETYPES: dict[str, Kind] = {
    "application/vnd.oasis.opendocument.text": "odt",
    "application/vnd.oasis.opendocument.spreadsheet": "ods",
    "application/vnd.oasis.opendocument.presentation": "odp",
}
_OOXML_MAIN: dict[str, Kind] = {
    "word/document.xml": "docx",
    "xl/workbook.xml": "xlsx",
    "ppt/presentation.xml": "pptx",
}


@dataclass
class Detected:
    kind: Kind
    warnings: list[str] = field(default_factory=list)
    zip_names: list[str] = field(default_factory=list)


def _bad(code: str, message: str, status: int = 422) -> ApiError:
    return ApiError(status, code, message)


def extension_of(filename: str | None) -> str:
    """Lower-case extension without the dot. The name is only compared, never used as a path."""
    if not filename:
        return ""
    name = filename.replace("\\", "/").rsplit("/", 1)[-1]
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def _check_zip(z: zipfile.ZipFile) -> list[str]:
    infos = z.infolist()
    if len(infos) > settings.max_zip_entries:
        raise _bad("unsafe_file", "The document contains too many parts")
    total = sum(i.file_size for i in infos)
    if total > settings.max_zip_uncompressed_mb * 1024 * 1024:
        raise _bad("unsafe_file", "The document expands to an unsafe size")
    for i in infos:
        if (
            i.compress_size
            and i.file_size / i.compress_size > 1000
            and i.file_size > 10 * 1024 * 1024
        ):
            raise _bad(
                "unsafe_file", "The document contains a part with an unsafe compression ratio"
            )
    bad = z.testzip()  # CRC-checks every member, so truncated or damaged files fail here
    if bad is not None:
        raise _bad("corrupt_file", "The document is damaged and cannot be read")
    return [i.filename for i in infos]


def _detect_zip(path: Path) -> Detected:
    try:
        with zipfile.ZipFile(path) as z:
            names = _check_zip(z)
            if "mimetype" in names:
                mimetype = z.read("mimetype").decode("ascii", "replace").strip()
                kind = _ODF_MIMETYPES.get(mimetype)
                if kind is None:
                    raise _bad("unsupported_media_type", "Unsupported OpenDocument type", 415)
                manifest = (
                    z.read("META-INF/manifest.xml") if "META-INF/manifest.xml" in names else b""
                )
                if b"encryption-data" in manifest:
                    raise _bad("password_protected", "The document is password-protected")
                det = Detected(kind, zip_names=names)
                if any(n.startswith(("Basic/", "Scripts/")) for n in names):
                    det.warnings.append("The document contains macros; they were not run")
                return det
            for main, kind in _OOXML_MAIN.items():
                if main in names and "[Content_Types].xml" in names:
                    det = Detected(kind, zip_names=names)
                    if any(n.endswith("vbaProject.bin") for n in names):
                        det.warnings.append("The document contains macros; they were not run")
                    return det
    except zipfile.BadZipFile as exc:
        raise _bad("corrupt_file", "The document is damaged and cannot be read") from exc
    except (KeyError, OSError, EOFError) as exc:
        raise _bad("corrupt_file", "The document is damaged and cannot be read") from exc
    raise _bad("unsupported_media_type", "The zip file is not a supported office document", 415)


def _detect_ole(path: Path) -> Detected:
    try:
        with olefile.OleFileIO(str(path)) as ole:
            if ole.exists("EncryptionInfo") and ole.exists("EncryptedPackage"):
                raise _bad("password_protected", "The document is password-protected")
            if ole.exists("WordDocument"):
                with ole.openstream("WordDocument") as fib:
                    head = fib.read(12)
                if len(head) < 12:
                    raise _bad("corrupt_file", "The document is damaged and cannot be read")
                (flags,) = struct.unpack_from("<H", head, 0x0A)
                if flags & 0x0100:  # FIB fEncrypted
                    raise _bad("password_protected", "The document is password-protected")
                det = Detected("doc")
                if ole.exists("Macros") or ole.exists("_VBA_PROJECT_CUR"):
                    det.warnings.append("The document contains macros; they were not run")
                return det
    except ApiError:
        raise
    except Exception as exc:  # olefile raises plain OSError/struct errors on damage
        raise _bad("corrupt_file", "The document is damaged and cannot be read") from exc
    raise _bad("unsupported_media_type", "Only .doc is supported among legacy binary formats", 415)


def _detect_text(path: Path) -> Detected:
    data = path.read_bytes()
    if b"\x00" in data:
        raise _bad("unsupported_media_type", "The file is not plain text", 415)
    try:
        data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise _bad("unsupported_media_type", "Plain text files must be UTF-8 encoded", 415) from exc
    return Detected("txt")


def detect(path: Path, filename: str | None) -> Detected:
    ext = extension_of(filename)
    with path.open("rb") as fh:
        head = fh.read(16)
    magic = sniff(head)
    if magic == "zip":
        det = _detect_zip(path)
    elif magic == "ole":
        det = _detect_ole(path)
    elif magic == "rtf":
        det = Detected("rtf")
    elif ext == "txt":
        det = _detect_text(path)
    else:
        raise _bad("unsupported_media_type", "The file is not a supported office document", 415)
    if ext and ext != det.kind:
        raise _bad(
            "unsupported_media_type",
            f"The file content is {det.kind.upper()} but its name ends in .{ext}",
            415,
        )
    return det


_DOCX_FONT = re.compile(rb'<w:rFonts\b[^>]*?\bw:(?:ascii|hAnsi)="([^"]+)"')
_DOCX_THEME_REF = re.compile(rb'w:(?:ascii|hAnsi)Theme="(major|minor)')
_THEME_FONT = re.compile(rb"<a:(major|minor)Font>\s*<a:latin\b[^>]*?\btypeface=\"([^\"]+)\"")
_DRAWING_FONT = re.compile(rb'<a:latin\b[^>]*?\btypeface="([^"]+)"')
_XLSX_FONT = re.compile(rb'<(?:x:)?name\b[^>]*?\bval="([^"]+)"')
_ODF_DECL = re.compile(
    rb'<style:font-face\b[^>]*?\bstyle:name="([^"]+)"[^>]*?\bsvg:font-family="([^"]+)"'
)
_ODF_USE = re.compile(rb'\bstyle:font-name="([^"]+)"')
_RTF_ENTRY = re.compile(r"\\f(\d+)\b(.*?);", re.S)
_RTF_CONTROL = re.compile(r"\\[a-z]+-?\d* ?|\{[^{}]*\}|[{}]")


def _clean(name: str) -> str:
    return html.unescape(name).strip().strip("'\"").strip()


def _rtf_fonts(text: str) -> set[str]:
    start = text.find("{\\fonttbl")
    if start < 0:
        return set()
    depth, end = 0, start
    for end in range(start, min(len(text), start + 200_000)):
        depth += {"{": 1, "}": -1}.get(text[end], 0)
        if depth == 0:
            break
    table, body = text[start:end], text[end:]
    names = {num: _clean(_RTF_CONTROL.sub("", raw)) for num, raw in _RTF_ENTRY.findall(table)}
    used = set(re.findall(r"\\f(\d+)\b", body))
    return {names[n] for n in used if names.get(n)}


def requested_fonts(path: Path, det: Detected) -> set[str]:
    """Font families a document actually uses (best effort; .doc and .txt are not inspected).

    Uses regular expressions over the raw XML/RTF bytes rather than an XML parser, so no
    entity expansion or external references are ever processed."""
    if det.kind == "rtf":
        return _rtf_fonts(path.read_bytes()[: 4 * 1024 * 1024].decode("latin-1"))
    if not det.zip_names:
        return set()

    def read(z: zipfile.ZipFile, prefixes: tuple[str, ...]) -> bytes:
        parts = [
            z.read(n)
            for n in det.zip_names[:2000]
            if n.endswith(".xml")
            and n.startswith(prefixes)
            and z.getinfo(n).file_size <= 20 * 1024 * 1024
        ]
        return b"\n".join(parts)

    found: set[bytes] = set()
    with zipfile.ZipFile(path) as z:
        if det.kind == "docx":
            body = read(z, ("word/document.xml", "word/styles.xml", "word/header", "word/footer"))
            found |= set(_DOCX_FONT.findall(body))
            refs = set(_DOCX_THEME_REF.findall(body))
            theme = dict(_THEME_FONT.findall(read(z, ("word/theme/",))))
            found |= {theme[r] for r in refs if r in theme}
        elif det.kind == "pptx":
            found |= set(
                _DRAWING_FONT.findall(
                    read(z, ("ppt/slides/", "ppt/slideMasters/", "ppt/slideLayouts/"))
                )
            )
            found |= {f for _, f in _THEME_FONT.findall(read(z, ("ppt/theme/",)))}
        elif det.kind == "xlsx":
            found |= set(_XLSX_FONT.findall(read(z, ("xl/styles.xml",))))
        else:  # ODF: map font-name references to their declared families
            xml = read(z, ("content.xml", "styles.xml"))
            decls = dict(_ODF_DECL.findall(xml))
            found |= {decls[u] for u in set(_ODF_USE.findall(xml)) if u in decls}
    names = {_clean(f.decode("utf-8", "replace")) for f in found}
    return {n for n in names if n and not n.startswith("+") and len(n) < 100}
