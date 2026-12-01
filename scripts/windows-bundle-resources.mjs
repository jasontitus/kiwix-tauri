// Prepare the authenticated Windows speech SDK, stage test DLLs, or emit the installer overlay.
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { constants, createReadStream } from "node:fs";
import { copyFile, lstat, mkdir } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = fileURLToPath(new URL("..", import.meta.url));
const target = "x86_64-pc-windows-msvc";
const sdk = "sherpa-onnx-v2.0.1-win-x64-shared-MT-Release-lib";
// GitHub's v2.0.1 release asset digest covers the import libraries as well as the DLLs.
const sdkSha256 = "afa4de3ca4ab0afd53bb4aab40d28ee15608364b549ffc0fe0caf6489bfc39a5";
// sherpa-onnx v2.0.1 win-x64-shared-MT-Release-lib, pinned per shipped DLL.
const speech = {
  "onnxruntime.dll": "7f66f939a881baf4f46a2216496798edf4a1429878b646d12674aa62f27d8a25",
  "onnxruntime_providers_shared.dll": "551d0e1fe4c227d8542314ba718d52f4379e0c7bfe729a37c59833a884e27b4d",
  "sherpa-onnx-c-api.dll": "0965a6e4c0254da2beff489cf7a8aaffaf7dc94f90b43b3e66448b8cab4177ea",
  "sherpa-onnx-cxx-api.dll": "ada772889f966426ad9caba5b5125bffb836163573791fdda99541280d45dafa",
};

async function verifyFile(file, digest) {
  if (!(await lstat(file)).isFile()) throw new Error(`Expected a regular runtime file: ${file}`);
  if (digest !== undefined) {
    const hash = createHash("sha256");
    for await (const chunk of createReadStream(file)) hash.update(chunk);
    if (hash.digest("hex") !== digest) throw new Error(`Windows runtime checksum mismatch: ${path.basename(file)} (${file})`);
  }
}

export async function extractWindowsSpeechSdk(bytes, directory) {
  if (createHash("sha256").update(bytes).digest("hex") !== sdkSha256) {
    throw new Error("Windows speech SDK archive checksum mismatch");
  }
  // Neither unpack unauthenticated input nor overlay a previous extraction.
  await mkdir(directory);
  execFileSync("tar", ["-xjf", "-", "-C", directory], { input: bytes, stdio: ["pipe", "ignore", "inherit"] });
  const lib = path.resolve(directory, sdk, "lib");
  for (const [name, digest] of Object.entries(speech)) await verifyFile(path.join(lib, name), digest);
  return lib;
}

export async function stageTestDll(profile, name, digest) {
  const source = path.join(profile, name);
  const destination = path.join(profile, "deps", name);
  await verifyFile(source, digest);
  // Windows searches the executable's own directory ahead of PATH. Check any
  // existing app-local copy rather than silently accepting or replacing it.
  try {
    await copyFile(source, destination, constants.COPYFILE_EXCL);
  } catch (error) {
    if (error.code !== "EEXIST") throw error;
  }
  await verifyFile(destination, digest);
}

export async function windowsBundleResources(release) {
  const resources = {};
  for (const [name, digest] of [...Object.entries(speech), ["kiwix-mcp.exe"]]) {
    const file = path.join(release, name);
    await verifyFile(file, digest);
    resources[file] = name;
  }
  return { bundle: { resources } };
}

async function main() {
  const [mode, directory, ...rest] = process.argv.slice(2);
  if (mode === "--prepare" && directory && !rest.length) {
    const bytes = execFileSync("curl", ["--fail", "--silent", "--show-error", "--location",
      `https://github.com/k2-fsa/sherpa-onnx/releases/download/v2.0.1/${sdk}.tar.bz2`], { maxBuffer: 8 * 1024 * 1024 });
    console.log(await extractWindowsSpeechSdk(bytes, directory));
    return;
  }
  if (mode === "--stage-tests" && directory && !rest.length) {
    for (const dir of [directory, path.join(directory, "deps")]) {
      if (!(await lstat(dir)).isDirectory()) throw new Error(`Expected a test output directory: ${dir}`);
    }
    for (const [name, digest] of Object.entries(speech)) await stageTestDll(directory, name, digest);
    return;
  }
  if (mode) throw new Error("Use --prepare NEW_DIRECTORY, --stage-tests DEBUG_DIRECTORY, or no arguments for the installer.");
  if (!process.env.SHERPA_ONNX_LIB_DIR) throw new Error("Set SHERPA_ONNX_LIB_DIR from --prepare before building the installer.");
  const metadata = JSON.parse(execFileSync("cargo", [
    "metadata", "--locked", "--format-version", "1", "--no-deps", "--manifest-path", "src-tauri/Cargo.toml",
  ], { cwd: root, encoding: "utf8" }));
  const args = ["build", "--locked", "--release", "--target", target, "--target-dir", metadata.target_directory];
  for (const crate of [["src-tauri/Cargo.toml", "-p", "sherpa-onnx-sys"], ["kiwix-mcp/Cargo.toml"]]) {
    execFileSync("cargo", [...args, "--manifest-path", ...crate], { cwd: root, stdio: ["ignore", 2, 2] });
  }
  const release = path.join(metadata.target_directory, target, "release");
  console.log(JSON.stringify(await windowsBundleResources(release), null, 2));
}

if (process.argv[1] && pathToFileURL(path.resolve(process.argv[1])).href === import.meta.url) {
  main().catch(error => { console.error(error.message); process.exitCode = 1; });
}
