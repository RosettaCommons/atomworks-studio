"""Audit the pinned Patinae vendor artifact against its patched, locked source.

Run with a checkout at UPSTREAM.toml's revision with vendor/patinae/patches applied
and `npm ci --ignore-scripts` completed in web/. Does not rebuild or replace WASM.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import tarfile
import tempfile
import tomllib
from pathlib import Path

from wasm_notices import ROOT, digest, inventory


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    source = args.source.resolve()
    vendor = ROOT / "vendor/patinae"
    pin = tomllib.loads((vendor / "UPSTREAM.toml").read_text())
    patches = sorted((vendor / "patches").glob("*.patch"))
    # Verify content, not patch-application commit dates or the auditor's identity.
    revision = subprocess.check_output(["git", "rev-parse", f"HEAD~{len(patches)}"], cwd=source, text=True).strip()
    if revision != pin["revision"]:
        raise ValueError("Expected the pinned Patinae source plus the Studio patch series")
    subprocess.run(["git", "diff", "--exit-code", "HEAD"], cwd=source, check=True)
    tree = subprocess.check_output(["git", "rev-parse", "HEAD^{tree}"], cwd=source, text=True).strip()
    with tempfile.TemporaryDirectory() as temporary:
        env = os.environ | {"GIT_INDEX_FILE": str(Path(temporary) / "index")}
        subprocess.run(["git", "read-tree", pin["revision"]], cwd=source, env=env, check=True)
        subprocess.run(["git", "apply", "--cached", *map(str, patches)], cwd=source, env=env, check=True)
        expected = subprocess.check_output(["git", "write-tree"], cwd=source, env=env, text=True).strip()
        if tree != expected:
            raise ValueError("Patinae source differs from the exact reviewed patch series")
    notices, packages = inventory(source / "web", "patinae-web", source)
    npm_paths = subprocess.check_output(
        ["npm", "ls", "--omit=dev", "--all", "--parseable"], cwd=source / "web", text=True
    ).splitlines()
    npm = []
    for value in sorted(set(npm_paths)):
        directory = Path(value)
        package = json.loads((directory / "package.json").read_text())
        files = sorted(
            p
            for p in directory.iterdir()
            if p.is_file() and p.name.lower().startswith(("license", "copying", "notice"))
        )
        if not package.get("license") or not files:
            raise ValueError(f"Missing complete npm license: {package['name']}")
        notices += f"\n{'=' * 72}\n{package['name']}@{package['version']} | {package['license']}\n"
        for file in files:
            notices += f"\n--- {file.name} ---\n{file.read_text().strip()}\n"
        npm.append(
            {
                "name": package["name"],
                "version": package["version"],
                "license": package["license"],
                "notices": {p.name: digest(p) for p in files},
            }
        )
    artifact = ROOT / f"packages/web/vendor/patinae-viewer-{pin['version']}.tgz"
    if digest(artifact) != pin["artifact_sha256"]:
        raise ValueError("Patinae artifact differs from the reviewed vendor pin")
    with tarfile.open(artifact) as archive:
        wasm = archive.extractfile("package/dist/patinae_web_bg.wasm").read()
    # Strip trailing whitespace in copied texts without changing their wording.
    notices = "\n".join(line.rstrip() for line in notices.splitlines()) + "\n"
    (vendor / "THIRD_PARTY_NOTICES.txt").write_text(notices)
    provenance = {
        "method": "locked source inventory for the checksum-verified vendor artifact; not a rebuild claim",
        "repository": pin["repository"],
        "source_revision": pin["revision"],
        "source_tree": tree,
        "patches": {p.name: digest(p) for p in patches},
        "artifact_sha256": digest(artifact),
        "wasm_sha256": hashlib.sha256(wasm).hexdigest(),
        "cargo_lock_sha256": digest(source / "web/Cargo.lock"),
        "npm_lock_sha256": digest(source / "web/package-lock.json"),
        "notices_sha256": digest(vendor / "THIRD_PARTY_NOTICES.txt"),
        "target": "wasm32-unknown-unknown",
        "packages": packages,
        "npm_packages": npm,
        "license_supplements": {
            "profiling@1.0.17": {
                "repository": "https://github.com/aclysma/profiling",
                "revision": "740d74c82212f1f0584cfa5c6d884c5ab5367101",
                "reason": "Crate archive omits workspace licenses; revision is from .cargo_vcs_info.json",
            }
        },
    }
    (vendor / "WASM_PROVENANCE.json").write_text(json.dumps(provenance, indent=2) + "\n")
    print(f"Patinae notices: {len(packages)} Rust and {len(npm)} npm packages")


if __name__ == "__main__":
    main()
