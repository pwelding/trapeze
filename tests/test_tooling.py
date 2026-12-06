"""Tests for the repo tooling in scripts/: license policy and banned-name check."""

import codecs
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


licenses = _load("licenses")
check_names = _load("check_names")


@pytest.mark.parametrize(
    ("expr", "verdict"),
    [
        ("MIT", "allowed"),
        ("MPL-2.0", "allowed"),
        ("Apache-2.0 OR BSD-2-Clause", "allowed"),
        ("BSD-3-Clause AND Apache-2.0", "allowed"),
        ("PSF-2.0", "allowed"),
        ("0BSD", "pending"),
        ("GPL-3.0-only", "forbidden"),
        ("AGPL-3.0", "forbidden"),
        ("GPL-2.0 OR MIT", "allowed"),  # dual-licensed: we take the permissive option
        ("MIT AND GPL-3.0", "forbidden"),
        ("SomethingElse", "unknown"),
    ],
)
def test_classify(expr: str, verdict: str) -> None:
    assert licenses.classify(expr) == verdict


def _dep(name: str, lic: str, scope: str = "runtime"):
    return licenses.Dep("Python", name, "1.0", lic, scope)


def test_forbidden_package_is_flagged_even_as_dev() -> None:
    problems = licenses.violations([_dep("PyMuPDF", "MIT", "dev")])
    assert problems == ["forbidden package: Python PyMuPDF"]


def test_forbidden_license_is_flagged_in_dev() -> None:
    problems = licenses.violations([_dep("somelib", "GPL-3.0", "dev")])
    assert any("forbidden license" in p for p in problems)


def test_unknown_runtime_license_is_flagged_but_dev_is_not() -> None:
    assert licenses.violations([_dep("x", "Weird-1.0", "runtime")])
    assert not licenses.violations([_dep("x", "Weird-1.0", "dev")])


def test_scoped_npm_package_base_name_checked() -> None:
    dep = licenses.Dep("npm", "@someone/pdftk", "1.0", "MIT", "dev")
    assert licenses.violations([dep]) == ["forbidden package: npm @someone/pdftk"]


def test_current_dependency_set_passes_policy() -> None:
    deps = licenses.python_deps() + licenses.web_deps() + licenses.system_deps()
    assert licenses.violations(deps) == []


def test_name_pattern_matches_whole_words_case_insensitively() -> None:
    word = codecs.decode("ernqre", "rot13")
    assert check_names.PATTERN.search(f"a {word.upper()} b")
    assert not check_names.PATTERN.search(f"File{word.capitalize()}")  # browser API name
    two = codecs.decode("perngvir  pybhq", "rot13")
    assert check_names.PATTERN.search(two)


def test_repo_has_no_banned_names() -> None:
    assert check_names.main() == 0


image_audit = _load("image_audit")


@pytest.mark.parametrize(
    ("name", "bad"),
    [
        ("libpoppler126", "poppler"),
        ("poppler-utils", "poppler"),
        ("ghostscript", "ghostscript"),
        ("libgs10", "ghostscript"),
        ("libmupdf-dev", "mupdf"),
        ("pymupdf", "pymupdf"),
        ("pdf2image", "pdf2image"),
        ("xpdf", "xpdf"),
    ],
)
def test_image_audit_flags_forbidden_system_packages(name, bad) -> None:
    assert image_audit.forbidden_matches([name]) == {name: bad}


@pytest.mark.parametrize(
    "name", ["libgssapi-krb5-2", "pikepdf", "pypdfium2", "qpdf", "libqpdf29", "libreoffice-core"]
)
def test_image_audit_passes_allowed_packages(name) -> None:
    assert image_audit.forbidden_matches([name]) == {}


def test_image_audit_reads_dpkg_and_apk_lines(tmp_path) -> None:
    dpkg = tmp_path / "dpkg.tsv"
    dpkg.write_text("qpdf\t11.3.0-1\nlibpoppler134\t24.02.0\n")
    apk = tmp_path / "apk.txt"
    apk.write_text("nginx-1.29.1-r0\nmusl-1.2.5-r9\n")
    assert image_audit.main([str(apk)]) == 0
    assert image_audit.main([str(dpkg)]) == 1


def test_image_audit_allows_only_listed_exceptions(tmp_path) -> None:
    listed = tmp_path / "listed.tsv"
    listed.write_text("libpoppler126\t22.12.0-2\n")
    assert "libpoppler126" in image_audit.POLICY["system_exceptions"]
    assert image_audit.main([str(listed)]) == 0
    other = tmp_path / "other.tsv"
    other.write_text("libpoppler134\t24.02.0\n")
    assert image_audit.main([str(other)]) == 1
