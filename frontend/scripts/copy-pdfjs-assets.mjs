// The PDF reader loads PDF.js's character maps, standard fonts and image
// decoders over HTTP, so they have to be served from public/. Copied from the
// installed package (not committed) to stay in step with its version.
import { cpSync, rmSync } from "node:fs"
import { createRequire } from "node:module"
import path from "node:path"
import { fileURLToPath } from "node:url"

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..")
const source = path.dirname(createRequire(import.meta.url).resolve("pdfjs-dist/package.json"))
const target = path.join(root, "public", "pdfjs")

rmSync(target, { recursive: true, force: true })
for (const folder of ["cmaps", "standard_fonts", "wasm"]) {
  cpSync(path.join(source, folder), path.join(target, folder), { recursive: true })
}
