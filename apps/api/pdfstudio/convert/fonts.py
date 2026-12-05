"""Report fonts a document asks for that are not installed, and what replaces them."""

from __future__ import annotations

import functools
import shutil
import subprocess

# LibreOffice's own metric-compatible replacements (VCL.xcu); checked before fontconfig.
_KNOWN_REPLACEMENTS = {
    "Calibri": "Carlito",
    "Cambria": "Caladea",
    "Arial": "Liberation Sans",
    "Helvetica": "Liberation Sans",
    "Times New Roman": "Liberation Serif",
    "Times": "Liberation Serif",
    "Courier New": "Liberation Mono",
    "Courier": "Liberation Mono",
    "Arial Narrow": "Liberation Sans Narrow",
}


@functools.lru_cache(maxsize=1)
def installed_families() -> frozenset[str]:
    fc_list = shutil.which("fc-list")
    if not fc_list:
        return frozenset()
    out = subprocess.run(  # noqa: S603
        [fc_list, ":", "family"], capture_output=True, text=True, timeout=30, check=False
    ).stdout
    families: set[str] = set()
    for line in out.splitlines():
        families.update(part.strip() for part in line.split(",") if part.strip())
    return frozenset(families)


@functools.lru_cache(maxsize=512)
def substitute_for(family: str) -> str | None:
    known = _KNOWN_REPLACEMENTS.get(family)
    if known and known in installed_families():
        return known
    fc_match = shutil.which("fc-match")
    if not fc_match:
        return None
    res = subprocess.run(  # noqa: S603
        [fc_match, "--format=%{family[0]}", family],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    return res.stdout.strip() or None


def substitution_warnings(requested: set[str]) -> list[str]:
    installed = {f.casefold() for f in installed_families()}
    warnings = []
    for family in sorted(requested):
        if family.casefold() in installed:
            continue
        replacement = substitute_for(family)
        if replacement:
            warnings.append(f"Font '{family}' is not installed; '{replacement}' was used instead")
        else:
            warnings.append(f"Font '{family}' is not installed; a default font was used instead")
    return warnings
