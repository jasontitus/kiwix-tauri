import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import vm from "node:vm";
import ts from "typescript";

// Runs the shipped cover loader against a service whose answers the test controls.
const source = await readFile(new URL("../src/components/UI.tsx", import.meta.url), "utf8");
const start = source.indexOf("type CoverRequest =");
const end = source.indexOf("const coverLoads =");
assert.ok(start > 0 && end > start);
const { outputText } = ts.transpileModule(source.slice(start, end),
  { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.None } });

function loader() {
  const sent = [];
  const context = vm.createContext({
    capturePrivacyContext: () => ({ generation: context.generation }), generation: 1,
    diagnostics: { record() {} }, ERROR_SITES: {},
    api: (command, args) => new Promise((resolve, reject) => sent.push({ command, ...args, resolve, reject })),
  });
  vm.runInContext(outputText, context);
  return { context, sent, cover: (id) => context.coverRequest({ id, thumbnailUrl: `https://covers.invalid/${id}` }) };
}
const settle = () => new Promise((resolve) => setImmediate(resolve));

test("a cover server that never answers leaves connections for the app's own commands", async () => {
  const { context, sent, cover } = loader();
  for (let n = 0; n < 48; n++) cover(`book-${n}`);
  await settle();
  assert.equal(sent.length, 2);
  context.coverRequest({ id: "installed" });
  assert.equal(sent.at(-1).command, "book_illustration", "covers from the device do not wait for the network");
});

test("every cover is loaded in turn, also after failures", async () => {
  const { sent, cover } = loader();
  const covers = Array.from({ length: 7 }, (_, n) => cover(`book-${n}`));
  for (let n = 0; n < 7; n++) {
    await settle();
    assert.ok(sent.length <= n + 2);
    if (n % 3 === 0) sent[n].reject(new Error("no cover")); else sent[n].resolve(`image-${n}`);
  }
  assert.deepEqual(await Promise.all(covers.map(({ image }) => image)),
    [null, "image-1", "image-2", null, "image-4", "image-5", null]);
  cover("later-1"); cover("later-2"); cover("later-3");
  await settle();
  assert.equal(sent.length, 9, "finished covers give their places back");
});

test("a queued cover is skipped once no card shows it, and can be asked for again", async () => {
  const { sent, cover } = loader();
  cover("a"); cover("b");
  const gone = cover("gone"), shared = cover("shared");
  assert.equal(cover("shared"), shared);
  gone.cards--; shared.cards--;
  await settle();
  sent[0].resolve("a"); sent[1].resolve("b");
  await settle();
  assert.equal(await gone.image, null);
  assert.deepEqual(sent.slice(2).map(({ url }) => url), ["https://covers.invalid/shared"]);
  cover("gone");
  await settle();
  assert.equal(sent.at(-1).url, "https://covers.invalid/gone");
});

test("a cover refused by a privacy change is not shared with cards shown after it", async () => {
  const { context, sent, cover } = loader();
  const before = cover("book");
  context.generation = 2;
  assert.notEqual(cover("book"), before);
  await settle();
  assert.equal(sent.length, 2);
});
