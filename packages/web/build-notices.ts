import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { existsSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import type { Plugin } from "vite";

const sha256 = (value: string | Uint8Array) => createHash("sha256").update(value).digest("hex");

/** Use the emitted module graph, including lazy chunks, instead of the npm install tree. */
export function frontendNotices(): Plugin {
  let outputDirectory: string;
  return {
    name: "frontend-notices",
    apply: "build",
    configResolved(config) {
      outputDirectory = resolve(config.root, config.build.outDir);
    },
    generateBundle(_options, bundle) {
      const packages = new Map<string, { directory: string; name: string; version: string; license: unknown }>();
      for (const output of Object.values(bundle)) {
        if (output.type !== "chunk") continue;
        for (const id of Object.keys(output.modules)) {
          if (!id.includes("node_modules/")) continue;
          let directory = dirname(id.split("?")[0]);
          while (directory.includes("node_modules")) {
            const manifest = join(directory, "package.json");
            if (existsSync(manifest)) {
              const pkg = JSON.parse(readFileSync(manifest, "utf8"));
              if (pkg.name && pkg.version) {
                packages.set(`${pkg.name}@${pkg.version}`, { directory, ...pkg });
                break;
              }
            }
            directory = dirname(directory);
          }
        }
      }
      if (!packages.size) throw new Error("No bundled npm packages found");
      let notices = "AtomWorks Studio browser application\n\n" + readFileSync(resolve("../../LICENSE.md"), "utf8");
      const inventory = [];
      const embeddedWasm = [];
      const additionalArtifacts: Record<string, string> = {};
      for (const [key, pkg] of [...packages].sort(([a], [b]) => a.localeCompare(b))) {
        const files = readdirSync(pkg.directory, { withFileTypes: true })
          .filter(file => file.isFile() && /^(licen[cs]e|copying|notice|copyright)([._-]|$)/i.test(file.name))
          .map(file => file.name).sort();
        if (!pkg.license || !files.length) throw new Error(`Missing complete bundled license: ${key}`);
        notices += `\n${"=".repeat(72)}\n${key} | ${JSON.stringify(pkg.license)}\n`;
        const hashes: Record<string, string> = {};
        for (const file of files) {
          const text = readFileSync(join(pkg.directory, file), "utf8");
          notices += `\n--- ${file} ---\n${text}\n`;
          hashes[file] = sha256(text);
        }
        inventory.push({ name: pkg.name, version: pkg.version, license: pkg.license, notices: hashes });
        if (pkg.name === "h264-mp4-encoder") {
          const vendor = resolve("../../vendor/h264-mp4-encoder");
          const native = JSON.parse(readFileSync(join(vendor, "WASM_PROVENANCE.json"), "utf8"));
          const nativeNotices = readFileSync(join(vendor, "THIRD_PARTY_NOTICES.txt"), "utf8");
          const source = readFileSync(join(vendor, "MPL_SOURCE.tar.gz"));
          if (pkg.version !== native.version || sha256(readFileSync(join(pkg.directory, native.module_path))) !== native.module_sha256
            || sha256(nativeNotices) !== native.notices_sha256 || sha256(source) !== native.source_archive_sha256) {
            throw new Error("Stale MP4 WebAssembly notices or source archive; rerun scripts/h264_notices.py");
          }
          notices += `\n${nativeNotices}`;
          embeddedWasm.push(native);
          this.emitFile({ type: "asset", fileName: native.source_archive, source });
          additionalArtifacts[native.source_archive] = native.source_archive_sha256;
        }
      }
      notices = notices.split(/\r?\n/).map(line => line.trimEnd()).join("\n").trimEnd() + "\n";
      const artifacts: Record<string, string> = { ...additionalArtifacts };
      for (const output of Object.values(bundle)) {
        artifacts[output.fileName] = sha256(output.type === "chunk" ? output.code : output.source);
      }
      const provenance = {
        source_revision: execFileSync("git", ["rev-parse", "HEAD"], { encoding: "utf8" }).trim(),
        pnpm_lock_sha256: sha256(readFileSync(resolve("../../pnpm-lock.yaml"))),
        notices_sha256: sha256(notices), packages: inventory, artifacts, embedded_wasm: embeddedWasm,
        additional_inventories: ["CIF_WASM_PROVENANCE.json", "PATINAE_WASM_PROVENANCE.json"],
      };
      this.emitFile({ type: "asset", fileName: "assets/FRONTEND_NOTICES.txt", source: notices });
      this.emitFile({ type: "asset", fileName: "assets/FRONTEND_PROVENANCE.json", source: JSON.stringify(provenance, null, 2) + "\n" });
    },
    closeBundle: {
      order: "post",
      sequential: true,
      handler() {
        // Vite can transform chunks after generateBundle. Record the bytes users receive.
        const path = join(outputDirectory, "assets/FRONTEND_PROVENANCE.json");
        const provenance = JSON.parse(readFileSync(path, "utf8"));
        for (const name of Object.keys(provenance.artifacts)) {
          provenance.artifacts[name] = sha256(readFileSync(join(outputDirectory, name)));
        }
        writeFileSync(path, JSON.stringify(provenance, null, 2) + "\n");
      },
    },
  };
}
