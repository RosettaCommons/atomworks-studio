"""Retain the pinned MP4 codec's native licenses and MPL source beside its binary.

Pass the npm release's git checkout (with submodules) and installed npm directory.
This audits the published binary against its declared recipe, not a binary rebuild.
"""

import argparse
import base64
import gzip
import hashlib
import json
import re
import subprocess
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
REVISION = "6d177fd043157606224cef4702e134dd31f6adfa"
EMSCRIPTEN = "7ef236c385c94598836356664446c750d64bffa1"
COMPONENTS = {
    "libmp4v2": ("d49b4466ed76fc23b59e31a5f7f10f34b30ad7c4", "MPL-1.1", "COPYING"),
    "minih264": ("25f441086ac8f2eef1c883476c095f9397843ac8", "CC0-1.0", "LICENSE"),
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("package", type=Path)
    args = parser.parse_args()
    for directory, revision in [(args.source, REVISION)] + [
        (args.source / name, values[0]) for name, values in COMPONENTS.items()
    ]:
        actual = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=directory, text=True).strip()
        if actual != revision:
            raise ValueError(f"Wrong source revision: {directory}")
        subprocess.run(["git", "diff", "--exit-code", "HEAD"], cwd=directory, check=True)
    package = json.loads((args.package / "package.json").read_text())
    if (package["name"], package["version"]) != ("h264-mp4-encoder", "1.0.12"):
        raise ValueError("Expected h264-mp4-encoder 1.0.12")
    module = (args.package / package["main"]).read_bytes()
    payloads = re.findall(rb"data:application/octet-stream;base64,([A-Za-z0-9+/=]+)", module)
    if len(payloads) != 1:
        raise ValueError("Expected one embedded MP4 WebAssembly payload")
    notices = (
        "Native code inside h264-mp4-encoder 1.0.12 (the npm wrapper is MIT).\n"
        "The complete MPL-covered libmp4v2 source is supplied in assets/H264_MP4V2_SOURCE.tar.gz.\n"
        "Its Emscripten changes are the upstream fork's; Studio does not modify that source.\n"
        "This product includes software developed by the NetBSD Foundation, Inc. and its contributors.\n"
        "The declared compiler/runtime recipe is Emscripten 1.39.15.\n"
        "dlmalloc 2.8.6: Doug Lea, public domain/CC0 (see the CC0 text below).\n"
    )
    inventory = []
    for name, (revision, license_id, filename) in COMPONENTS.items():
        repository = f"https://github.com/TrevorSundberg/{name}"
        text = (args.source / name / filename).read_text()
        notices += f"\n{'=' * 72}\n{name} | {license_id}\nSource: {repository}/tree/{revision}\n\n{text}"
        inventory.append({"name": name, "license": license_id, "repository": repository, "revision": revision})
    # This compiled source has additional ISC and BSD attribution beyond the MPL root license.
    option = (args.source / "libmp4v2/libplatform/prog/option.cpp").read_text().split("#include", 1)[0]
    notices += f"\n{'=' * 72}\nlibmp4v2/libplatform/prog/option.cpp | ISC and BSD notices\n{option}"
    runtime_licenses = {}
    for filename in (
        "LICENSE",
        "system/lib/libc/musl/COPYRIGHT",
        "system/lib/libcxx/LICENSE.TXT",
        "system/lib/libcxxabi/LICENSE.TXT",
        "system/lib/compiler-rt/LICENSE.TXT",
        "system/lib/libunwind/LICENSE.TXT",
    ):
        url = f"https://raw.githubusercontent.com/emscripten-core/emscripten/{EMSCRIPTEN}/{filename}"
        with urlopen(url, timeout=30) as response:
            data = response.read()
        runtime_licenses[filename] = digest(data)
        notices += f"\n{'=' * 72}\nEmscripten 1.39.15: {filename}\nSource: {url}\n\n{data.decode()}"
    notices = "\n".join(line.rstrip() for line in notices.splitlines()).rstrip() + "\n"
    source = subprocess.check_output(
        ["git", "archive", "--format=tar", "--prefix=libmp4v2/", COMPONENTS["libmp4v2"][0]],
        cwd=args.source / "libmp4v2",
    )
    archive = gzip.compress(source, mtime=0)
    vendor = ROOT / "vendor/h264-mp4-encoder"
    vendor.mkdir(parents=True, exist_ok=True)
    (vendor / "THIRD_PARTY_NOTICES.txt").write_text(notices)
    (vendor / "MPL_SOURCE.tar.gz").write_bytes(archive)
    provenance = {
        "name": package["name"],
        "version": package["version"],
        "method": "published npm binary and declared upstream build recipe; not a rebuild claim",
        "repository": "https://github.com/TrevorSundberg/h264-mp4-encoder",
        "source_revision": REVISION,
        "module_path": package["main"],
        "module_sha256": digest(module),
        "wasm_sha256": digest(base64.b64decode(payloads[0])),
        "notices_sha256": digest(notices.encode()),
        "source_archive": "assets/H264_MP4V2_SOURCE.tar.gz",
        "source_archive_sha256": digest(archive),
        "components": inventory,
        "runtime": {
            "name": "Emscripten",
            "version": "1.39.15",
            "revision": EMSCRIPTEN,
            "license_files": runtime_licenses,
        },
    }
    (vendor / "WASM_PROVENANCE.json").write_text(json.dumps(provenance, indent=2) + "\n")
    print(f"MP4 native notices and {len(archive)}-byte MPL source archive written")


if __name__ == "__main__":
    main()
