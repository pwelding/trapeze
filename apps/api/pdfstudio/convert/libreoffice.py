"""Run LibreOffice headless in isolation to convert one document to PDF.

Each job gets a fresh user profile (-env:UserInstallation) inside its own temp dir, so
concurrent conversions never share state. The profile disables macros, link updates,
external content and update checks. The process runs in its own session; on timeout the
whole process group (oosplash and soffice.bin) is killed. Arguments are passed as a list;
nothing goes through a shell. Network isolation is provided by the container (see
docker-compose.yml), since LibreOffice has no single switch to turn networking off.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import signal
import subprocess
from dataclasses import dataclass
from pathlib import Path

from ..errors import ApiError
from ..settings import settings
from .detect import FAMILY, Kind

_EXPORT_FILTER = {
    "text": "writer_pdf_Export",
    "spreadsheet": "calc_pdf_Export",
    "presentation": "impress_pdf_Export",
}
# Embed every font, including the 14 standard ones, so output never depends on viewer fonts.
_EXPORT_OPTIONS = {"EmbedStandardFonts": {"type": "boolean", "value": "true"}}

# (config path, property, value). Writer link modes follow com.sun.star.document.LinkUpdateModes
# (0 = never); Calc uses its own enum (0 = always, 1 = never, 2 = on request).
_PROFILE_SETTINGS: tuple[tuple[str, str, str], ...] = (
    ("org.openoffice.Office.Common/Security/Scripting", "MacroSecurityLevel", "3"),
    ("org.openoffice.Office.Common/Security/Scripting", "DisableMacrosExecution", "true"),
    ("org.openoffice.Office.Common/Security/Scripting", "BlockUntrustedRefererLinks", "true"),
    ("org.openoffice.Office.Writer/Content/Update", "Link", "0"),
    ("org.openoffice.Office.Writer/Content/Update", "Field", "false"),
    ("org.openoffice.Office.Calc/Content/Update", "Link", "1"),
    (
        "org.openoffice.Office.Jobs/Jobs/org.openoffice.Office.Jobs:Job['UpdateCheck']/Arguments",
        "AutoCheckEnabled",
        "false",
    ),
    ("org.openoffice.Office.Common/Misc", "FirstRun", "false"),
    ("org.openoffice.Office.Common/Misc", "UseLocking", "false"),
)


def profile_xcu() -> str:
    items = "\n".join(
        f'<item oor:path="/{path}"><prop oor:name="{prop}" oor:op="fuse">'
        f"<value>{value}</value></prop></item>"
        for path, prop, value in _PROFILE_SETTINGS
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<oor:items xmlns:oor="http://openoffice.org/2001/registry" '
        'xmlns:xs="http://www.w3.org/2001/XMLSchema" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">\n'
        f"{items}\n</oor:items>\n"
    )


@dataclass
class ConversionResult:
    pdf: bytes
    log: str


def write_profile(profile: Path) -> None:
    user = profile / "user"
    user.mkdir(parents=True, exist_ok=True)
    (user / "registrymodifications.xcu").write_text(profile_xcu(), encoding="utf-8")


def build_command(soffice: str, profile: Path, src: Path, outdir: Path, kind: Kind) -> list[str]:
    filt = _EXPORT_FILTER[FAMILY[kind]]
    cmd = [
        soffice,
        "--headless",
        "--invisible",
        "--norestore",
        "--nologo",
        "--nodefault",
        "--nolockcheck",
        "--nofirststartwizard",
        f"-env:UserInstallation={profile.as_uri()}",
    ]
    if kind == "txt":
        cmd.append("--infilter=Text (encoded):UTF8,LF,,,")
    cmd += [
        "--convert-to",
        f"pdf:{filt}:{json.dumps(_EXPORT_OPTIONS)}",
        "--outdir",
        str(outdir),
        str(src),
    ]
    return cmd


def _kill_group(proc: subprocess.Popen[bytes]) -> None:
    with contextlib.suppress(ProcessLookupError):
        os.killpg(proc.pid, signal.SIGKILL)
    proc.wait()


def convert(src: Path, kind: Kind, work: Path) -> ConversionResult:
    soffice = shutil.which(settings.soffice_path) or (
        settings.soffice_path if Path(settings.soffice_path).is_file() else None
    )
    if soffice is None:
        raise ApiError(500, "converter_unavailable", "LibreOffice is not installed on the server")
    profile = work / "profile"
    outdir = work / "out"
    home = work / "home"
    tmp = work / "tmp"
    for d in (outdir, home, tmp):
        d.mkdir(parents=True, exist_ok=True)
    write_profile(profile)
    env = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": str(home),
        "TMPDIR": str(tmp),
        "LANG": "C.UTF-8",
        "SAL_USE_VCLPLUGIN": "svp",
    }
    proc = subprocess.Popen(  # noqa: S603 (argv list, no shell)
        build_command(soffice, profile, src, outdir, kind),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        env=env,
        cwd=str(work),
        start_new_session=True,
    )
    try:
        out, _ = proc.communicate(timeout=settings.convert_timeout_s)
    except subprocess.TimeoutExpired:
        _kill_group(proc)
        raise ApiError(
            422,
            "conversion_timeout",
            f"Conversion took longer than {settings.convert_timeout_s} s and was stopped",
        ) from None
    finally:
        # soffice can leave helpers behind even after a normal exit; clear the whole group.
        if proc.returncode is None:
            _kill_group(proc)
        else:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(proc.pid, signal.SIGKILL)
    log = out.decode("utf-8", "replace") if out else ""
    pdfs = list(outdir.glob("*.pdf"))
    if proc.returncode != 0 or not pdfs:
        raise ApiError(
            422, "conversion_failed", "The document could not be converted; it may be damaged"
        )
    return ConversionResult(pdfs[0].read_bytes(), log)
