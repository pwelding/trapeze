"""Checks for the Word add-in packaging: manifest, icons, compose wiring and the HTTPS certificate."""

from __future__ import annotations

import re
import shutil
import subprocess
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
import yaml
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
ADDIN = ROOT / "apps/word-addin"
NS = {
    "o": "http://schemas.microsoft.com/office/appforoffice/1.1",
    "bt": "http://schemas.microsoft.com/office/officeappbasictypes/1.0",
    "ov": "http://schemas.microsoft.com/office/taskpaneappversionoverrides",
}
ORIGIN = "https://localhost:3443"
CERT_SCRIPT = ADDIN / "docker/40-pdfstudio-cert.sh"


@pytest.fixture(scope="module")
def manifest() -> ET.Element:
    return ET.parse(ADDIN / "manifest.xml").getroot()


def _urls(root: ET.Element) -> list[str]:
    return [el.attrib["DefaultValue"] for el in root.iter() if el.attrib.get("DefaultValue", "").startswith("http")]


def test_manifest_identity(manifest: ET.Element) -> None:
    uuid.UUID(manifest.findtext("o:Id", namespaces=NS))
    assert re.fullmatch(r"\d+\.\d+\.\d+\.\d+", manifest.findtext("o:Version", namespaces=NS) or "")
    assert manifest.find("o:Hosts/o:Host", NS).attrib["Name"] == "Document"
    # Reading the whole file needs ReadAllDocument; nothing more is requested.
    assert manifest.findtext("o:Permissions", namespaces=NS) == "ReadAllDocument"


def test_manifest_urls_use_local_https_origin(manifest: ET.Element) -> None:
    urls = _urls(manifest)
    assert urls
    assert all(u.startswith(f"{ORIGIN}/") for u in urls), urls


def test_manifest_icons_exist_with_declared_sizes(manifest: ET.Element) -> None:
    for img in manifest.iter(f"{{{NS['bt']}}}Image"):
        if "DefaultValue" not in img.attrib:
            continue
        rel = img.attrib["DefaultValue"].removeprefix(f"{ORIGIN}/")
        size = int(re.search(r"icon-(\d+)\.png", rel).group(1))
        with Image.open(ADDIN / "public" / rel) as im:
            assert im.size == (size, size)


def test_manifest_resource_ids_resolve(manifest: ET.Element) -> None:
    defined = {el.attrib["id"] for el in manifest.iter() if "id" in el.attrib and el.tag.startswith(f"{{{NS['bt']}}}")}
    used = {el.attrib["resid"] for el in manifest.iter() if "resid" in el.attrib}
    assert used <= defined, used - defined


def test_taskpane_page_is_built_from_manifest_location(manifest: ET.Element) -> None:
    src = manifest.find("o:DefaultSettings/o:SourceLocation", NS).attrib["DefaultValue"]
    assert (ADDIN / src.removeprefix(f"{ORIGIN}/")).is_file()


def test_compose_publishes_addin_on_loopback_only() -> None:
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    svc = compose["services"]["word-addin"]
    assert svc["profiles"] == ["word"]
    assert svc["ports"] == ["127.0.0.1:3443:443"]


def test_scripts_point_at_same_origin() -> None:
    install = (ROOT / "scripts/word-addin/install.ps1").read_text()
    assert f"$AddinUrl = '{ORIGIN}'" in install
    assert "apps\\word-addin\\manifest.xml" in install


@pytest.mark.skipif(shutil.which("openssl") is None, reason="openssl not installed")
def test_certificate_is_localhost_only_and_root_key_is_destroyed(tmp_path: Path) -> None:
    env = {"PDFSTUDIO_CERT_DIR": str(tmp_path), "PATH": "/usr/bin:/bin"}
    subprocess.run(["sh", str(CERT_SCRIPT)], check=True, env=env, capture_output=True)
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "localhost-chain.crt",
        "localhost.key",
        "pdfstudio-local-ca.crt",
    ]
    ca, chain = tmp_path / "pdfstudio-local-ca.crt", tmp_path / "localhost-chain.crt"
    verify = subprocess.run(
        ["openssl", "verify", "-CAfile", str(ca), "-untrusted", str(chain), str(chain)],
        capture_output=True, text=True,
    )
    assert verify.returncode == 0, verify.stderr
    ca_text = subprocess.run(["openssl", "x509", "-in", str(ca), "-noout", "-text"],
                             capture_output=True, text=True, check=True).stdout
    assert "X509v3 Name Constraints: critical" in ca_text
    assert "DNS:localhost" in ca_text and "IP:127.0.0.1/255.255.255.255" in ca_text
    leaf_text = subprocess.run(["openssl", "x509", "-in", str(chain), "-noout", "-text"],
                               capture_output=True, text=True, check=True).stdout
    assert "DNS:localhost, IP Address:127.0.0.1" in leaf_text
    assert "TLS Web Server Authentication" in leaf_text
    assert oct((tmp_path / "localhost.key").stat().st_mode & 0o777) == "0o600"

    # A second run keeps the existing certificate (no new root to trust).
    before = ca.read_bytes()
    subprocess.run(["sh", str(CERT_SCRIPT)], check=True, env=env, capture_output=True)
    assert ca.read_bytes() == before
