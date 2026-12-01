"""Reject release refs and artifact directories that could publish the wrong build."""

import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("distribution_assets", ROOT / "scripts/check_distribution_assets.py")
assets = importlib.util.module_from_spec(spec)
spec.loader.exec_module(assets)


@pytest.mark.parametrize("tag", ["main", "vscode-latest", "v9.9.9", "0.1.0"])
def test_rejects_nonrelease_or_mismatched_tags(tag):
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/verify_distribution.py"), "--tag", tag],
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "release tag" in result.stderr


def test_accepts_matching_release_tag():
    tag = "v" + (ROOT / "VERSION").read_text().strip()
    subprocess.run([sys.executable, str(ROOT / "scripts/verify_distribution.py"), "--tag", tag], check=True)


@pytest.fixture
def distribution(tmp_path):
    root = tmp_path / "source"
    root.mkdir()
    (root / "pyproject.toml").write_text('[project]\nname = "atomworks-studio"\nversion = "0.1.0"\n')
    dist = tmp_path / "dist"
    dist.mkdir()
    for name in ("atomworks_studio-0.1.0-py3-none-any.whl", "atomworks_studio-0.1.0.tar.gz"):
        (dist / name).touch()
    return root, dist


def test_accepts_complete_manifest(distribution):
    root, dist = distribution
    (dist / ".gitignore").write_text("*\n")
    assets.check_manifest(dist, root)


def test_rejects_missing_source_archive(distribution):
    root, dist = distribution
    (dist / "atomworks_studio-0.1.0.tar.gz").unlink()
    with pytest.raises(AssertionError, match=r"missing=.*tar\.gz"):
        assets.check_manifest(dist, root)


def test_rejects_stale_distribution(distribution):
    root, dist = distribution
    (dist / "atomworks_annotation_studio-0.1.0-py3-none-any.whl").touch()
    with pytest.raises(AssertionError, match=r"unexpected=.*atomworks_annotation_studio"):
        assets.check_manifest(dist, root)


def test_normalizes_prerelease_wheel_versions(distribution):
    root, dist = distribution
    (root / "pyproject.toml").write_text('[project]\nname = "atomworks-studio"\nversion = "0.1.0-rc.1"\n')
    for path in dist.iterdir():
        path.rename(path.with_name(path.name.replace("0.1.0", "0.1.0rc1")))
    assets.check_manifest(dist, root)


@pytest.fixture
def wasm_assets():
    wasm, notices = b"wasm-build", b"full license texts"
    provenance = {
        "wasm_sha256": hashlib.sha256(wasm).hexdigest(),
        "notices_sha256": hashlib.sha256(notices).hexdigest(),
        "packages": [{"name": name} for name in ("wasm-bindgen", "serde-wasm-bindgen")],
    }
    return {
        "assets/annotation_studio_core_bg-build.wasm": wasm,
        "assets/CIF_WASM_NOTICES.txt": notices,
        "assets/CIF_WASM_PROVENANCE.json": json.dumps(provenance).encode(),
    }


def test_cif_wasm_provenance_accepts_matching_artifacts(wasm_assets):
    assets.check_cif_wasm(wasm_assets, "", "test wheel")


@pytest.mark.parametrize("name", ["annotation_studio_core_bg-build.wasm", "CIF_WASM_NOTICES.txt"])
def test_cif_wasm_provenance_rejects_stale_artifacts(wasm_assets, name):
    wasm_assets["assets/" + name] += b"changed"
    with pytest.raises(AssertionError, match=r"differ.*provenance"):
        assets.check_cif_wasm(wasm_assets, "", "test wheel")


def test_cif_wasm_provenance_rejects_missing_binding_licenses(wasm_assets):
    key = "assets/CIF_WASM_PROVENANCE.json"
    provenance = json.loads(wasm_assets[key])
    provenance["packages"] = [{"name": "wasm-bindgen"}]
    wasm_assets[key] = json.dumps(provenance).encode()
    with pytest.raises(AssertionError):
        assets.check_cif_wasm(wasm_assets, "", "test wheel")


@pytest.fixture
def frontend_assets():
    notices = b"complete frontend notices"
    javascript, wasm = b"built javascript", b"Patinae wasm"
    base = {"notices_sha256": hashlib.sha256(notices).hexdigest(), "packages": [{"name": "dependency"}]}
    frontend = base | {"artifacts": {"assets/app.js": hashlib.sha256(javascript).hexdigest()}}
    patinae = base | {"wasm_sha256": hashlib.sha256(wasm).hexdigest()}
    return {
        "assets/FRONTEND_NOTICES.txt": notices,
        "assets/PATINAE_WASM_NOTICES.txt": notices,
        "assets/FRONTEND_PROVENANCE.json": json.dumps(frontend).encode(),
        "assets/PATINAE_WASM_PROVENANCE.json": json.dumps(patinae).encode(),
        "assets/app.js": javascript,
        "assets/patinae_web_bg.wasm": wasm,
    }


def test_accepts_matching_frontend_notices(frontend_assets):
    assets.check_frontend_notices(frontend_assets, "", "test wheel")


@pytest.mark.parametrize("name", ["app.js", "patinae_web_bg.wasm", "PATINAE_WASM_NOTICES.txt", "FRONTEND_NOTICES.txt"])
def test_rejects_stale_frontend_notices_or_artifacts(frontend_assets, name):
    frontend_assets["assets/" + name] += b"modified"
    with pytest.raises(AssertionError, match="stale"):
        assets.check_frontend_notices(frontend_assets, "", "test wheel")


def test_mp4_binary_requires_native_notices_and_source(frontend_assets):
    key = "assets/FRONTEND_PROVENANCE.json"
    provenance = json.loads(frontend_assets[key])
    provenance["packages"].append({"name": "h264-mp4-encoder"})
    frontend_assets[key] = json.dumps(provenance).encode()
    with pytest.raises(KeyError, match="embedded_wasm"):
        assets.check_frontend_notices(frontend_assets, "", "test wheel")

    source_path = "assets/H264_MP4V2_SOURCE.tar.gz"
    source = b"pinned MPL source archive"
    source_hash = hashlib.sha256(source).hexdigest()
    provenance["embedded_wasm"] = [
        {
            "name": "h264-mp4-encoder",
            "source_archive": source_path,
            "source_archive_sha256": source_hash,
            "components": [{"name": "libmp4v2", "license": "MPL-1.1"}, {"name": "minih264", "license": "CC0-1.0"}],
        }
    ]
    provenance["artifacts"][source_path] = source_hash
    frontend_assets[key] = json.dumps(provenance).encode()
    with pytest.raises(KeyError, match="H264_MP4V2_SOURCE"):
        assets.check_frontend_notices(frontend_assets, "", "test wheel")
    frontend_assets[source_path] = source
    assets.check_frontend_notices(frontend_assets, "", "test wheel")
    frontend_assets[source_path] += b"tampered"
    with pytest.raises(AssertionError, match="stale"):
        assets.check_frontend_notices(frontend_assets, "", "test wheel")
