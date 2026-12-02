// SPDX-License-Identifier: GPL-3.0-or-later
// Build-glue and documentation drift checks: no orphaned native Rust glue, no
// documentation claiming the app links libzim, and the unreleased location
// providers stay type-checked in CI without entering default builds.
// checks.yml re-includes this file and docs/FORKS.md in its path filter; an
// edit to any other Markdown file alone is checked by the next run that is not
// documentation-only.
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (base, relative) => readFileSync(path.join(base, relative), "utf8");

/** `src-tauri/native/*.rs` files that neither build.rs nor src/lib.rs names. */
export function unreferencedNativeSources(base) {
  const native = path.join(base, "src-tauri/native");
  const consumers = read(base, "src-tauri/build.rs") + "\n" + read(base, "src-tauri/src/lib.rs");
  return readdirSync(native)
    .filter((name) => name.endsWith(".rs"))
    .filter((name) => !consumers.includes(`native/${name}`))
    .sort();
}

// Historical records keep what was true when they were written.
const historical = (relative) =>
  relative.startsWith("docs/reviews/") ||
  /^CHANGELOG/i.test(path.basename(relative));
const skippedDirectories = new Set([".git", ".native", "node_modules", "target", "vendor", "dist"]);
const libzimLinkClaims = [
  /\bthe app links (?:a pinned )?libzim\b/i,
  /\bbuild\.rs link directives for libzim\b/i,
  /\bnative libzim call\b/i,
  /\blibzim\/Xapian SDK\b[^.\n]*\bmandatory\b/i,
  /\brebuilt libzim\b/i,
  /\bretained-descriptor\/libzim path\b/i,
  /\barchive-relative libzim key\b/i,
  /\blibzim\/retained-byte\b/i,
  /\brebuild libzim\b/i,
  /\blibzim integrity gate\b/i,
  /\blibzim cancellation\b/i,
  /^\s*-\s+\*\*libzim SDK:\*\*/m,
];

function markdownFiles(base, directory = base) {
  const found = [];
  for (const entry of readdirSync(directory, { withFileTypes: true })) {
    const file = path.join(directory, entry.name);
    if (entry.isDirectory()) {
      if (!skippedDirectories.has(entry.name)) found.push(...markdownFiles(base, file));
    } else if (entry.isFile() && entry.name.endsWith(".md")) {
      found.push(path.relative(base, file).split(path.sep).join("/"));
    }
  }
  return found;
}

/** Current (non-historical) Markdown files that claim libzim linkage or SDK dependence. */
export function staleLibzimClaims(base) {
  return markdownFiles(base)
    .filter((relative) => !historical(relative))
    .filter((relative) => libzimLinkClaims.some((claim) => claim.test(read(base, relative))))
    .sort();
}

/** The workflow job body that starts at `  <name>:` and ends before the next job. */
function job(workflow, name) {
  const lines = workflow.split("\n");
  const start = lines.indexOf(`  ${name}:`);
  assert.notEqual(start, -1, `missing job ${name}`);
  const end = lines.findIndex((line, index) => index > start && /^ {2}[A-Za-z0-9_-]+:\s*$/.test(line));
  return lines.slice(start, end === -1 ? undefined : end).join("\n");
}

test("every native Rust source is consumed by the build script or the crate", () => {
  assert.deepEqual(unreferencedNativeSources(root), []);
});

test("current documentation does not claim the app links libzim", () => {
  assert.deepEqual(staleLibzimClaims(root), []);
});

test("the checks detect an orphaned native source and a stale libzim claim", () => {
  const base = mkdtempSync(path.join(tmpdir(), "kiwix-build-hygiene-"));
  try {
    mkdirSync(path.join(base, "src-tauri/native"), { recursive: true });
    mkdirSync(path.join(base, "src-tauri/src"), { recursive: true });
    mkdirSync(path.join(base, "docs/reviews/old"), { recursive: true });
    writeFileSync(path.join(base, "src-tauri/build.rs"), 'cc::Build::new().file("native/used.rs");\n');
    writeFileSync(path.join(base, "src-tauri/src/lib.rs"), '#[path = "../native/also_used.rs"]\nmod also_used;\n');
    for (const name of ["used.rs", "also_used.rs", "orphan.rs"]) {
      writeFileSync(path.join(base, "src-tauri/native", name), "\n");
    }
    const claims = [
      "The app links a pinned libzim 9.8.2 built with five patches.\n",
      "A src/bin target would inherit build.rs link directives for libzim.\n",
      "The permit is held until the native libzim call returns.\n",
      "The matched schema-2 libzim/Xapian SDK is mandatory.\n",
      "The Windows agent rebuilt libzim 9.8.2 and passed 1009 lib tests.\n",
      "The retained-descriptor/libzim path stays open until the call returns.\n",
      "Each archive-relative libzim key is resolved by the reader.\n",
      "The libzim/retained-byte boundary is not crossed.\n",
      "A future release could rebuild libzim with the same patch set.\n",
      "The existing libzim integrity gate verifies the archive.\n",
      "Integrity is not authenticity or immediate libzim cancellation.\n",
      "  - **libzim SDK:** built for ARM64.\n",
    ];
    const current = [];
    for (const [index, claim] of claims.entries()) {
      const relative = `docs/CURRENT-${index}.md`;
      current.push(relative);
      writeFileSync(path.join(base, relative), claim);
    }
    mkdirSync(path.join(base, ".native"), { recursive: true });
    writeFileSync(path.join(base, ".native/old.md"), claims[0]);
    writeFileSync(path.join(base, "docs/FORKS.md"), claims[0]);
    current.push("docs/FORKS.md");
    writeFileSync(path.join(base, "docs/reviews/old/FINDING.md"), claims[0]);
    writeFileSync(path.join(base, "CHANGELOG.md"), claims[0]);
    writeFileSync(path.join(base, "docs/OK.md"), "The app does not link libzim; it no longer links libzim.\n");
    assert.deepEqual(unreferencedNativeSources(base), ["orphan.rs"]);
    assert.deepEqual(staleLibzimClaims(base), current.sort());
  } finally {
    rmSync(base, { recursive: true, force: true });
  }
});

test("zbus stays optional and out of default Linux builds", () => {
  const manifest = read(root, "src-tauri/Cargo.toml");
  const zbus = manifest.split("\n").filter((line) => /^zbus\s*=/.test(line));
  assert.equal(zbus.length, 1, "one zbus declaration");
  assert.match(zbus[0], /optional\s*=\s*true/);
  assert.match(manifest, /^experimental-location\s*=\s*\["dep:zbus"\]/m);
  const build = read(root, "src-tauri/build.rs");
  assert.match(build, /cargo:rerun-if-env-changed=KIWIX_EXPERIMENTAL_LOCATION/);
  assert.match(build, /CARGO_FEATURE_EXPERIMENTAL_LOCATION/);
});

test("CI type-checks the unreleased Linux and Android location providers", () => {
  const workflow = read(root, ".github/workflows/checks.yml");
  for (const name of ["linux-typecheck", "android-typecheck"]) {
    const body = job(workflow, name);
    assert.match(body, /KIWIX_EXPERIMENTAL_LOCATION: '1'/, name);
    assert.match(body, /--features [^\n]*experimental-location/, name);
    // The shipping cfg (no provider) must keep its own clippy run.
    assert.ok((body.match(/cargo clippy/g) ?? []).length >= 2, `${name}: needs a default and an opt-in clippy run`);
    const features = body.split("\n").filter((line) => /--features /.test(line));
    assert.ok(features.some((line) => !line.includes("experimental-location")),
      `${name}: one clippy run must use the shipping feature set`);
  }
});

test("the existing frontend check fails closed on an unsuccessful prerequisite", () => {
  const body = job(read(root, ".github/workflows/checks.yml"), "frontend");
  assert.match(body, /name: Frontend build and tests\n/);
  assert.match(body, /needs: frontend-build\n    if: always\(\) && \(github\.event_name != 'pull_request' \|\| github\.event\.pull_request\.draft != true\)\n/);
  assert.match(body, /    steps:\n      - name: [^\n]+\n        if: needs\.frontend-build\.result != 'success'\n        run: exit 1\n/);
});

test("the trusted Windows job verifies speech build inputs and test DLLs before use", () => {
  const body = job(read(root, ".github/workflows/build.yml"), "windows");
  const commands = [
    "Test-Path -LiteralPath $env:CARGO_TARGET_DIR",
    "node scripts/windows-bundle-resources.mjs --prepare $sdk",
    '"SHERPA_ONNX_LIB_DIR=$lib" >> $env:GITHUB_ENV',
    "cargo @app --no-run",
    "node scripts/windows-bundle-resources.mjs --stage-tests $debug",
    '$env:PATH = "$debug;$env:PATH"',
    "cargo @app\n",
    "$overlay = node scripts/windows-bundle-resources.mjs\n",
  ];
  let last = -1;
  for (const command of commands) {
    const position = body.indexOf(command);
    assert.ok(position > last, `missing or out of order: ${command}`);
    last = position;
  }
  for (const mode of ["--prepare \\$sdk", "--stage-tests \\$debug"]) {
    assert.match(body, new RegExp(`${mode}\\n +if \\(\\$LASTEXITCODE -ne 0\\) \\{ throw `));
  }
});
