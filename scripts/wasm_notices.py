"""Record the locked CIF WebAssembly build dependencies and their complete notices.

Includes normal and build dependencies (including procedural macros), not test-only
crates or the separate Patinae renderer. Run after wasm-pack builds the CIF core.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "packages/web/src/wasm"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(*args: str) -> str:
    return subprocess.check_output(args, cwd=ROOT, text=True).strip()


def main() -> None:
    metadata = json.loads(
        run("cargo", "metadata", "--format-version", "1", "--locked", "--filter-platform", "wasm32-unknown-unknown")
    )
    tree = run(
        "cargo",
        "tree",
        "--locked",
        "-p",
        "annotation-studio-core",
        "--target",
        "wasm32-unknown-unknown",
        "--edges",
        "normal,build",
        "--prefix",
        "none",
        "--format",
        "{p}",
    )
    selected = set(re.findall(r"^([\w-]+) v([^\s]+)", tree, re.MULTILINE))
    packages = {(p["name"], p["version"]): p for p in metadata["packages"]}
    if not selected or not selected <= packages.keys():
        raise RuntimeError("CIF core dependency tree does not match Cargo metadata")

    notices = [
        "AtomWorks Studio CIF WebAssembly core\n"
        "Locked normal/build dependencies for wasm32-unknown-unknown.\n"
        "Includes build tools and macros; excludes test-only crates and the Patinae renderer.\n"
    ]
    inventory = []
    for key in sorted(selected):
        package = packages[key]
        directory = Path(package["manifest_path"]).parent
        files = {
            p
            for p in directory.iterdir()
            if p.is_file() and re.match(r"^(licen[cs]e|copying|notice|copyright)([._-]|$)", p.name, re.I)
        }
        if package.get("license_file"):
            files.add(directory / package["license_file"])
        if package["name"] == "annotation-studio-core":
            files.add(ROOT / "LICENSE.md")
        if not package.get("license") or not files or any(not p.is_file() for p in files):
            raise RuntimeError(f"Missing license declaration or full notice text: {key}")
        notices.append(f"\n{'=' * 72}\n{key[0]} {key[1]} | {package['license']}\n")
        for path in sorted(files):
            notices.append(f"\n--- {path.name} ---\n{path.read_text().strip()}\n")
        inventory.append(
            {
                "name": key[0],
                "version": key[1],
                "license": package["license"],
                "source": package["source"],
                "notices": {p.name: digest(p) for p in sorted(files)},
            }
        )

    notice_path = OUTPUT / "CIF_WASM_NOTICES.txt"
    notice_path.write_text("".join(notices))
    artifact = OUTPUT / "annotation_studio_core_bg.wasm"
    provenance = {
        "component": "annotation-studio-core",
        "studio_version": (ROOT / "VERSION").read_text().strip(),
        "repository": "https://github.com/RosettaCommons/atomworks-studio",
        "source_revision": run("git", "rev-parse", "HEAD"),
        "source_dirty": bool(run("git", "status", "--porcelain", "--untracked-files=no")),
        "target": "wasm32-unknown-unknown",
        "cargo_lock_sha256": digest(ROOT / "Cargo.lock"),
        "wasm_sha256": digest(artifact),
        "notices_sha256": digest(notice_path),
        "tools": {name: run(name, "--version") for name in ("rustc", "cargo", "wasm-pack")},
        "packages": inventory,
    }
    (OUTPUT / "CIF_WASM_PROVENANCE.json").write_text(json.dumps(provenance, indent=2) + "\n")
    print(f"CIF WebAssembly: complete notices for {len(inventory)} locked packages")


if __name__ == "__main__":
    main()
