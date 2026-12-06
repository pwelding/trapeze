"""License audit of the built container images: no forbidden package may be installed.

THIRD_PARTY_LICENSES.md covers the Python and npm dependencies from the lock files; this
covers what the Dockerfiles install on top (Debian and Alpine system packages, and the Python
distributions actually present in the API image). CI lists those inside the running
containers and passes the lists here:

    docker compose exec -T api dpkg-query -W -f '${Package}\\t${Version}\\n' > api-dpkg.tsv
    docker compose exec -T api python -c "import importlib.metadata as m; \\
        print('\\n'.join(f'{d.name}\\t{d.version}' for d in m.distributions()))" > api-python.tsv
    docker compose exec -T web apk info -v > web-apk.txt
    python scripts/image_audit.py api-dpkg.tsv api-python.tsv web-apk.txt

Each file holds one package per line; the name is the first field (tab, space or, for
`apk info -v`, the part before the version). A name matches a forbidden package from
scripts/license_policy.json when it contains it as a word part (libpoppler126 matches
poppler; libgs10 matches ghostscript's library). Exits 1 on any match not listed under
"system_exceptions" in the policy, with the reason recorded there.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
POLICY = json.loads((ROOT / "scripts/license_policy.json").read_text())

# Library package names that do not contain the project name.
EXTRA = {"ghostscript": [r"^libgs\d+$", r"^libgs-common$", r"^gsfonts$"]}


def _name(line: str) -> str:
    first = re.split(r"[\t ]", line.strip(), maxsplit=1)[0]
    # apk info -v prints name-version-release, e.g. "nginx-1.29.1-r0".
    m = re.match(r"^(.+?)-\d[^-]*-r\d+$", first)
    return (m.group(1) if m else first).lower()


def forbidden_matches(names: list[str]) -> dict[str, str]:
    """Map each installed name that is forbidden to the forbidden package it matches."""
    hits: dict[str, str] = {}
    for name in names:
        norm = name.replace("_", "-")
        for bad in POLICY["forbidden_packages"]:
            if re.search(rf"(^|[^a-z]|lib){re.escape(bad)}([^a-z]|$)", norm):
                hits[name] = bad
        for bad, patterns in EXTRA.items():
            if any(re.match(p, norm) for p in patterns):
                hits[name] = bad
    return hits


def main(paths: list[str]) -> int:
    if not paths:
        print(__doc__)
        return 2
    exceptions: dict[str, str] = POLICY.get("system_exceptions", {})
    failed = False
    for path in paths:
        lines = [ln for ln in Path(path).read_text().splitlines() if ln.strip()]
        names = sorted({_name(ln) for ln in lines})
        hits = forbidden_matches(names)
        print(f"{path}: {len(names)} packages, {len(hits)} forbidden name match(es)")
        for name, bad in sorted(hits.items()):
            if name in exceptions:
                print(f"  allowed by exception: {name} ({bad}): {exceptions[name]}")
            else:
                print(f"  FORBIDDEN: {name} matches '{bad}'")
                failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
