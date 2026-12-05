#!/usr/bin/env python3
"""Fail if any tracked file uses a vendor name banned by spec.yaml constraints.ip_guardrails.

The banned words are stored ROT13-encoded so this script does not itself contain them.
spec.yaml and CLAUDE.md are exempt because they define the rule (see DECISIONS.md D1).
"""

from __future__ import annotations

import codecs
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENCODED = ["nqbor", "npebong", "ernqre", "perngvir pybhq"]
BANNED = [codecs.decode(w, "rot13") for w in ENCODED]
PATTERN = re.compile(r"\b(" + "|".join(re.escape(w).replace(r"\ ", r"\s+") for w in BANNED) + r")\b", re.I)
EXEMPT = {"spec.yaml", "CLAUDE.md"}


def tracked_files() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT, check=True, capture_output=True,
    ).stdout
    return [p for p in out.decode().split("\0") if p]


def main() -> int:
    hits = []
    for rel in tracked_files():
        if rel in EXEMPT:
            continue
        hits += [f"{rel}: path"] if PATTERN.search(rel) else []
        path = ROOT / rel
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, FileNotFoundError, IsADirectoryError):
            continue
        for n, line in enumerate(text.splitlines(), 1):
            if PATTERN.search(line):
                hits.append(f"{rel}:{n}")
    for h in hits:
        print(f"banned name: {h}", file=sys.stderr)
    print(f"Name check: {len(hits)} hit(s) in tracked files.")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
