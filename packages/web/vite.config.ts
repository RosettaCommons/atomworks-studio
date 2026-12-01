import { createRequire } from "node:module";
import { defineConfig } from "vite";
import type { Plugin } from "vite";
import { copyFileSync, existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { createHash } from "node:crypto";
import { frontendNotices } from "./build-notices";

function cifWasmNotices(): Plugin {
  return {
    name: "cif-wasm-notices",
    generateBundle() {
      for (const name of ["CIF_WASM_NOTICES.txt", "CIF_WASM_PROVENANCE.json"]) {
        this.emitFile({ type: "asset", fileName: `assets/${name}`, source: readFileSync(resolve("src/wasm", name)) });
      }
    },
  };
}

function patinaeWasmAsset(): Plugin {
  return {
    name: "patinae-wasm-asset",
    enforce: "pre",
    transform(code) {
      if (!code.includes("patinae_web_bg.wasm")) return null;
      return {
        code: code.replace(
          /new\s+URL\(\s*["']patinae_web_bg\.wasm["']\s*,\s*import\.meta\.url\s*\)/g,
          "new URL('patinae_web_bg.wasm', (value => value)(import.meta.url))",
        ),
        map: null,
      };
    },
    closeBundle() {
      const vendor = resolve("../../vendor/patinae");
      const provenance = JSON.parse(readFileSync(resolve(vendor, "WASM_PROVENANCE.json"), "utf8"));
      const digest = (file: string) => createHash("sha256").update(readFileSync(file)).digest("hex");
      if (digest(resolve("node_modules/@baker-laboratory/patinae-viewer/dist/patinae_web_bg.wasm")) !== provenance.wasm_sha256
          || digest(resolve(vendor, "THIRD_PARTY_NOTICES.txt")) !== provenance.notices_sha256) {
        throw new Error("Patinae WASM or notices differ from the audited vendor artifact");
      }
      mkdirSync(resolve("dist/assets"), { recursive: true });
      copyFileSync(
        resolve("node_modules/@baker-laboratory/patinae-viewer/dist/patinae_web_bg.wasm"),
        resolve("dist/assets/patinae_web_bg.wasm"),
      );
      copyFileSync(resolve(vendor, "THIRD_PARTY_NOTICES.txt"), resolve("dist/assets/PATINAE_WASM_NOTICES.txt"));
      copyFileSync(resolve(vendor, "WASM_PROVENANCE.json"), resolve("dist/assets/PATINAE_WASM_PROVENANCE.json"));
    },
  };
}

/**
 * Safari before 16.4 cannot parse regex lookbehind. One such literal sits at the top level of a Markdown helper
 * that Mol* pulls in, and a single unparsable literal stops the whole chunk loading — so the renderer never starts
 * and the editor is blank. `findEmail` already checks the preceding character itself (`previous(match, true)`),
 * so dropping the lookbehind keeps the same matches. Throws if the pattern moves, rather than silently shipping a
 * bundle Safari cannot load.
 */
function safariParsableRegex(): Plugin {
  const MODULE = /mdast-util-gfm-autolink-literal[/\\]lib[/\\]index\.js/;
  const LOOKBEHIND = "/(?<=^|\\s|\\p{P}|\\p{S})([-.\\w+]+)@";
  let patched = false;
  return {
    name: "studio-safari-parsable-regex",
    transform(code, id) {
      if (!MODULE.test(id)) return null;
      if (!code.includes(LOOKBEHIND)) {
        throw new Error("studio-safari-parsable-regex: lookbehind not found; recheck Safari 16.3 support");
      }
      patched = true;
      return code.replace(LOOKBEHIND, "/([-.\\w+]+)@");
    },
    closeBundle() {
      if (!patched) throw new Error("studio-safari-parsable-regex: never ran; the Markdown helper moved");
    },
  };
}

function versionServiceWorker(): Plugin {
  const rawVersion =
    process.env.ANNOTATION_STUDIO_REVISION
    ?? process.env.ANNOTATION_STUDIO_VERSION
    ?? `development-${Date.now()}`;
  const version = rawVersion.replace(/[^A-Za-z0-9_.-]/g, "-");
  return {
    name: "version-service-worker",
    closeBundle() {
      const path = resolve("dist/sw.js");
      const source = readFileSync(existsSync(path) ? path : resolve("public/sw.js"), "utf-8");
      if (!source.includes("__BUILD_VERSION__")) {
        throw new Error("service worker build-version placeholder is missing");
      }
      mkdirSync(resolve("dist"), { recursive: true });
      writeFileSync(path, source.replaceAll("__BUILD_VERSION__", version));
    },
  };
}

const { version } = createRequire(import.meta.url)("./package.json") as { version: string };

export default defineConfig({
  // The release an embedder is talking to, read back through window.atomworksStudio.version.
  define: {
    __STUDIO_VERSION__: JSON.stringify(process.env.ANNOTATION_STUDIO_VERSION ?? version),
  },
  plugins: [patinaeWasmAsset(), cifWasmNotices(), safariParsableRegex(), versionServiceWorker(), frontendNotices()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:8000",
    },
  },
  // Reference bundled files relative to the page rather than the server root, so the editor works wherever it is
  // served from: the API serves it at "/", a VS Code webview at its own URL, and an embedder may mount it under a
  // project path (GitHub Pages serves one under "/<repo>/"). With the default "/" every asset request goes to the
  // domain root and misses.
  base: "./",
  build: {
    target: "es2022",
    rollupOptions: {
      // The Refold panel is also a module of its own, at a fixed path, for a host page that is not Studio (the Gradio
      // host mounts it above an iframe of the editor). It shares its code with the main bundle. The Design card is
      // likewise a module of its own (`design-card.js`).
      input: {
        index: resolve("index.html"),
        "refold-panel": resolve("src/refold/standalone.ts"),
        "design-card": resolve("src/design-card/standalone.ts"),
      },
      preserveEntrySignatures: "strict",
      output: {
        entryFileNames: (chunk) => (
          chunk.name === "refold-panel" || chunk.name === "design-card" ? `${chunk.name}.js` : "assets/[name]-[hash].js"
        ),
      },
    },
  },
});
