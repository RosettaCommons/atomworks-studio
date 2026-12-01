"""Check dependency pins that define a reproducible Studio distribution."""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    web = json.loads((ROOT / "packages/web/package.json").read_text())
    manifest = tomllib.loads((ROOT / "dependencies.toml").read_text())
    molstar_version = manifest["molstar"]["version"]
    assert re.fullmatch(r"\d+\.\d+\.\d+", molstar_version), "Mol* must be exact-pinned"
    assert web["dependencies"]["molstar"] == molstar_version
    patinae = tomllib.loads((ROOT / "vendor/patinae/UPSTREAM.toml").read_text())
    assert re.fullmatch(r"[0-9a-f]{40}", patinae["revision"])
    launcher = tomllib.loads((ROOT / "packages/patinae-plugin/Cargo.toml").read_text())
    assert launcher["dependencies"]["patinae-plugin"]["rev"] == patinae["revision"]
    assert web["dependencies"][patinae["package"]] == f"file:vendor/patinae-viewer-{patinae['version']}.tgz"

    patches = sorted((ROOT / "vendor/patinae/patches").glob("*.patch"))
    assert patches, "Patinae patch series is empty"
    provenance = json.loads((ROOT / "vendor/patinae/WASM_PROVENANCE.json").read_text())
    assert provenance["repository"] == patinae["repository"]
    assert provenance["source_revision"] == patinae["revision"], "Regenerate Patinae notices for the pinned source"
    assert provenance["artifact_sha256"] == patinae["artifact_sha256"]
    assert provenance["patches"] == {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in patches}
    notices = ROOT / "vendor/patinae/THIRD_PARTY_NOTICES.txt"
    assert hashlib.sha256(notices.read_bytes()).hexdigest() == provenance["notices_sha256"]

    atomworks_requirement = f"atomworks[ml]=={manifest['atomworks']['version']}"
    dependencies = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["dependencies"]
    assert atomworks_requirement in dependencies, "pyproject.toml must require the reviewed public AtomWorks release"
    assert all("../../../" not in item for item in dependencies)

    rfd4 = manifest["rfd4"]
    assert re.fullmatch(r"[0-9a-f]{40}", rfd4["revision"]), "RFD4 revision must be a 40-hex commit"
    definitions = ROOT / "providers/rfd4"
    upstream = tomllib.loads((definitions / "UPSTREAM.toml").read_text())
    assert rfd4["revision"] == upstream["revision"]
    assert rfd4["repository"] == upstream["repository"]
    for name, expected in upstream["files"].items():
        path = definitions / "atomworks_studio_rfd4/_upstream" / name
        assert hashlib.sha256(path.read_bytes()).hexdigest() == expected, f"Changed RFD4 definition: {name}"

    print(
        json.dumps(
            {
                "atomworks": atomworks_requirement,
                "molstar": web["dependencies"]["molstar"],
                "patinae_revision": patinae["revision"],
                "patinae_patches": len(patches),
                "rfd4_revision": rfd4["revision"],
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
