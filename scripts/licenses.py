#!/usr/bin/env python3
"""Generate THIRD_PARTY_LICENSES.md and enforce the license policy.

Run inside the API's environment so installed Python distributions are visible:
    uv run --project apps/api python scripts/licenses.py [--check]

--check: fail if THIRD_PARTY_LICENSES.md is out of date (instead of rewriting it).
Always fails on a policy violation: a forbidden package anywhere, a forbidden license
anywhere, or a runtime dependency whose license is not allowed.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from importlib.metadata import Distribution, PackageNotFoundError, distribution, distributions
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

ROOT = Path(__file__).resolve().parent.parent
POLICY = json.loads((ROOT / "scripts/license_policy.json").read_text())
SYSTEM = json.loads((ROOT / "scripts/system_components.json").read_text())
OUTPUT = ROOT / "THIRD_PARTY_LICENSES.md"
API_DIST = "pdfstudio-api"
WEB_LOCKS = {
    "npm": ROOT / "apps/web/package-lock.json",
    "npm (Word add-in)": ROOT / "apps/word-addin/package-lock.json",
}

CLASSIFIER_MAP = {
    "MIT License": "MIT",
    "BSD License": "BSD-3-Clause",
    "Apache Software License": "Apache-2.0",
    "Mozilla Public License 2.0 (MPL 2.0)": "MPL-2.0",
    "ISC License (ISCL)": "ISC",
    "Python Software Foundation License": "PSF-2.0",
}
TEXT_MAP = {"mit license": "MIT", "mit": "MIT", "bsd": "BSD-3-Clause", "apache 2.0": "Apache-2.0"}


@dataclass
class Dep:
    ecosystem: str
    name: str
    version: str
    license: str
    scope: str  # "runtime" or "dev"
    note: str = ""


def _py_license(dist: Distribution) -> tuple[str, str]:
    name = canonicalize_name(dist.metadata["Name"])
    if name in POLICY["overrides"]:
        o = POLICY["overrides"][name]
        return o["license"], o["note"]
    meta = dist.metadata
    if meta.get("License-Expression"):
        return meta["License-Expression"], ""
    raw = (meta.get("License") or "").strip()
    if raw and len(raw) < 40 and "\n" not in raw:
        return TEXT_MAP.get(raw.lower(), raw), ""
    for c in meta.get_all("Classifier") or []:
        if c.startswith("License :: OSI Approved :: "):
            label = c.rsplit(" :: ", 1)[1]
            if label in CLASSIFIER_MAP:
                return CLASSIFIER_MAP[label], "from classifier"
    return "UNKNOWN", ""


def _runtime_closure(root: str) -> set[str]:
    """Names of distributions reachable from the API's runtime requirements (with extras)."""
    seen: set[str] = set()
    stack: list[tuple[str, frozenset[str]]] = [(root, frozenset())]
    while stack:
        name, extras = stack.pop()
        key = canonicalize_name(name)
        try:
            dist = distribution(key)
        except PackageNotFoundError:
            continue
        seen.add(key)
        for spec in dist.requires or []:
            req = Requirement(spec)
            envs = [{"extra": e} for e in extras] or [{"extra": ""}]
            if req.marker and not any(req.marker.evaluate(env) for env in envs):
                continue
            child = canonicalize_name(req.name)
            if child not in seen or req.extras:
                stack.append((child, frozenset(req.extras)))
    return seen


def python_deps() -> list[Dep]:
    runtime = _runtime_closure(API_DIST)
    deps = []
    for dist in distributions():
        name = canonicalize_name(dist.metadata["Name"])
        if name == API_DIST:
            continue
        lic, note = _py_license(dist)
        scope = "runtime" if name in runtime else "dev"
        deps.append(Dep("Python", name, dist.version, lic, scope, note))
    return deps


def web_deps() -> list[Dep]:
    deps = []
    for ecosystem, lock in WEB_LOCKS.items():
        packages = json.loads(lock.read_text())["packages"]
        for path, info in packages.items():
            if not path:
                continue  # the app itself
            name = path.rsplit("node_modules/", 1)[1]
            scope = "dev" if info.get("dev") or info.get("devOptional") else "runtime"
            lic = info.get("license") or "UNKNOWN"
            deps.append(Dep(ecosystem, name, info.get("version", "?"), lic, scope))
    return deps


def system_deps() -> list[Dep]:
    return [Dep("System", c["name"], "Debian/base image", c["license"], "runtime", c["use"]) for c in SYSTEM]


def _alternatives(expr: str) -> list[list[str]]:
    """Split an SPDX-ish expression into OR-alternatives of AND-terms (no nesting needed here)."""
    expr = expr.replace("(", " ").replace(")", " ")
    return [
        [t.strip() for t in re.split(r"\s+AND\s+", alt) if t.strip()]
        for alt in re.split(r"\s+OR\s+", expr)
    ]


def classify(lic: str) -> str:
    """Return 'allowed', 'pending', 'forbidden' or 'unknown'."""
    allowed, pending = set(POLICY["allowed"]), set(POLICY["allowed_pending_review"])
    forbidden = set(POLICY["forbidden"])
    best = "unknown"
    rank = {"allowed": 3, "pending": 2, "unknown": 1, "forbidden": 0}
    any_forbidden_only = True
    for terms in _alternatives(lic):
        if all(t in allowed for t in terms):
            verdict = "allowed"
        elif all(t in allowed | pending for t in terms):
            verdict = "pending"
        elif any(t in forbidden for t in terms):
            verdict = "forbidden"
        else:
            verdict = "unknown"
        if verdict != "forbidden":
            any_forbidden_only = False
        if rank[verdict] > rank[best]:
            best = verdict
    return "forbidden" if any_forbidden_only else best


def violations(deps: list[Dep]) -> list[str]:
    bad_names = {canonicalize_name(p) for p in POLICY["forbidden_packages"]}
    problems = []
    for d in deps:
        base = canonicalize_name(d.name.split("/")[-1])
        if canonicalize_name(d.name) in bad_names or base in bad_names:
            problems.append(f"forbidden package: {d.ecosystem} {d.name}")
        verdict = classify(d.license)
        if verdict == "forbidden":
            problems.append(f"forbidden license {d.license}: {d.ecosystem} {d.name} ({d.scope})")
        elif d.scope == "runtime" and verdict == "unknown":
            problems.append(f"runtime dependency with unapproved license {d.license}: {d.name}")
    return problems


def render(deps: list[Dep]) -> str:
    lines = [
        "# Third-party licenses",
        "",
        "Generated by `make licenses` (scripts/licenses.py). Do not edit by hand.",
        "",
        "Runtime components ship with the app. Dev components are used only to build, lint and test.",
        "Status: **allowed** = on the spec's allow list; **pending** = permissive license awaiting",
        "sign-off (see DECISIONS.md); **review** = dev-only license outside both lists.",
        "",
    ]
    status_label = {"allowed": "allowed", "pending": "pending", "unknown": "review", "forbidden": "FORBIDDEN"}
    for scope in ("runtime", "dev"):
        lines += [f"## {scope.capitalize()}", "", "| Ecosystem | Package | Version | License | Status | Notes |", "|---|---|---|---|---|---|"]
        rows = sorted((d for d in deps if d.scope == scope), key=lambda d: (d.ecosystem, d.name.lower()))
        for d in rows:
            note = d.note.replace("|", "/")
            lines.append(f"| {d.ecosystem} | {d.name} | {d.version} | {d.license} | {status_label[classify(d.license)]} | {note} |")
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="fail if the file is stale")
    args = ap.parse_args()
    deps = python_deps() + web_deps() + system_deps()
    text = render(deps)
    problems = violations(deps)
    for p in problems:
        print(f"LICENSE POLICY: {p}", file=sys.stderr)
    if args.check:
        current = OUTPUT.read_text() if OUTPUT.exists() else ""
        if current != text:
            print("THIRD_PARTY_LICENSES.md is out of date; run `make licenses`.", file=sys.stderr)
            return 1
    else:
        OUTPUT.write_text(text)
        print(f"Wrote {OUTPUT.relative_to(ROOT)} ({len(deps)} components)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
