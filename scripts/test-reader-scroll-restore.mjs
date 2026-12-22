import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import vm from "node:vm";
import ts from "typescript";

// Runs the shipped restore functions against a page whose height the test controls.
const source = await readFile(new URL("../src/reader-bridge.js", import.meta.url), "utf8");
const tree = ts.createSourceFile("reader-bridge.js", source, ts.ScriptTarget.Latest, true, ts.ScriptKind.JS);
const names = ["pageHeight", "settleScrollRestore", "endScrollRestore", "beginScrollRestore", "restoringScroll"];
const found = new Map();
const limits = [];
(function visit(node) {
  if (ts.isFunctionDeclaration(node) && names.includes(node.name?.text)) found.set(node.name.text, node.getText(tree));
  if (ts.isVariableStatement(node) && node.getText(tree).startsWith("const scrollRestore")) limits.push(node.getText(tree));
  ts.forEachChild(node, visit);
})(tree);
assert.equal(found.size, names.length);
assert.equal(limits.length, 2);

function page({ height, viewport = 800 }) {
  const state = { height, y: 0, posts: [], timers: new Map() };
  const clamp = (y) => Math.max(0, Math.min(y, state.height - viewport));
  const context = vm.createContext({
    location: { href: "http://book/article" }, window: { scrollX: 0 },
    document: { documentElement: { get scrollHeight() { return state.height; } }, body: null },
    readingScrollY: () => state.y,
    scrollReadingTo: ({ top }) => { state.y = clamp(top); },
    startReadingTimer: (work) => { const id = state.timers.size + 1; state.timers.set(id, work); return id; },
    stopReadingTimer: (id) => state.timers.delete(id),
    post: (type, value) => state.posts.push({ type, ...value }),
  });
  vm.runInContext(`${limits.join("\n")}\nlet scrollRestore = null;\nlet unsettledScroll = null;\n${[...found.values()].join("\n")}`, context);
  // What the page's own scroll listener does, one frame after the page moved.
  const scrolled = () => { if (!context.restoringScroll()) state.posts.push({ type: "scroll", x: 0, y: state.y }); };
  // A page that shrinks is clamped by the browser, which also sends a scroll event.
  const resize = (next) => { state.height = next; const y = clamp(state.y); if (y !== state.y) { state.y = y; scrolled(); } };
  return { state, context, scrolled, resize, tick(times = 1) { for (let n = 0; n < times; n++) for (const work of [...state.timers.values()]) work(); } };
}

test("a page that grows after loading reaches its saved position without reporting the clamped one", () => {
  const { state, context, tick } = page({ height: 800 });
  context.beginScrollRestore(0, 6000);
  assert.equal(state.y, 0);
  assert.equal(context.restoringScroll(), true, "the clamped position must not be saved");
  state.height = 3000; tick();
  assert.equal(state.y, 2200);
  state.height = 12510; tick();
  assert.equal(state.y, 6000);
  tick(30);
  assert.equal(state.timers.size, 0, "the wait ends soon after the position is reached");
  assert.deepEqual(state.posts, []);
});

test("an already long page is restored at once", () => {
  const { state, context, scrolled, tick } = page({ height: 12510 });
  context.beginScrollRestore(0, 6000);
  assert.equal(state.y, 6000);
  state.y = 6300; scrolled(); // Reading on straight away is saved, and never undone.
  tick(30);
  assert.equal(state.y, 6300);
  assert.equal(state.timers.size, 0);
  assert.deepEqual(state.posts, [{ type: "scroll", x: 0, y: 6300 }]);
});

test("a page that stays short stops waiting and reports a position that is not to be saved", () => {
  const { state, context, tick } = page({ height: 900 });
  context.beginScrollRestore(0, 6000);
  tick(200);
  assert.equal(state.timers.size, 0);
  assert.deepEqual(state.posts, [{ type: "scroll", x: 0, y: 100, unsettled: true }]);
});

test("the last attempt's own scroll event is not saved on a page that keeps growing", () => {
  const { state, context, scrolled, tick } = page({ height: 900 });
  context.beginScrollRestore(0, 6000);
  while (state.timers.size) { state.height += 20; tick(); }
  const clamped = state.y;
  scrolled();
  assert.deepEqual(state.posts, [{ type: "scroll", x: 0, y: clamped, unsettled: true }]);
  state.y = clamped - 300; scrolled();
  state.y = clamped; scrolled();
  assert.deepEqual(state.posts.slice(1).map(({ y }) => y), [clamped - 300, clamped], "the person's own scrolling is saved");
});

test("a long page that is rebuilt right after it was restored gets its position back", () => {
  const { state, context, resize, tick } = page({ height: 12510 });
  context.beginScrollRestore(0, 6000);
  tick(7); resize(800); tick(3);
  assert.equal(state.y, 0);
  resize(12510); tick();
  assert.equal(state.y, 6000);
  tick(30);
  assert.equal(state.timers.size, 0);
  assert.deepEqual(state.posts, []);
});

test("content growing above a restored position is not undone", () => {
  const { state, context, scrolled, tick } = page({ height: 12510 });
  context.beginScrollRestore(0, 6000);
  state.height = 12810; state.y = 6300; // The browser keeps the text in place.
  tick(); scrolled(); tick(30);
  assert.equal(state.y, 6300);
  assert.equal(state.timers.size, 0);
});

test("scrolling by the person ends the wait and is reported normally", () => {
  const { state, context, tick } = page({ height: 3000 });
  context.beginScrollRestore(0, 6000);
  state.y = 500; // Assistive technology can scroll without any input event.
  assert.equal(context.restoringScroll(), false);
  state.height = 12510; tick(5);
  assert.equal(state.y, 500, "the page must not move once the person has moved it");
});

test("scrolling up without an input event is never undone while the page grows", () => {
  const { state, context, scrolled, tick } = page({ height: 3000 });
  context.beginScrollRestore(0, 6000);
  const from = state.y;
  for (let step = 1; step <= 5; step++) { state.height += 40; state.y -= 60; scrolled(); tick(); }
  assert.equal(state.y, from - 300);
  assert.equal(state.timers.size, 0);
});

test("a timer that runs before the scroll event does not undo the person's scrolling", () => {
  const { state, context, tick } = page({ height: 3000 });
  context.beginScrollRestore(0, 6000);
  state.y = 500; tick();
  assert.equal(state.y, 500);
  assert.equal(state.timers.size, 0);
});

test("the reader does not save a position the page reports as unsettled", async () => {
  const reader = await readFile(new URL("../src/components/Reader.tsx", import.meta.url), "utf8");
  const readerTree = ts.createSourceFile("Reader.tsx", reader, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const handlers = [];
  (function visit(node) {
    if (ts.isIfStatement(node) && node.expression.getText(readerTree) === 'data.type === "scroll"') handlers.push(node.thenStatement);
    ts.forEachChild(node, visit);
  })(readerTree);
  assert.equal(handlers.length, 1);
  const { outputText } = ts.transpileModule(`function receive(data) ${handlers[0].getText(readerTree)}`,
    { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.None } });
  const seen = { scrolledDown: [], saved: [], visits: 0, timers: 0 };
  const context = vm.createContext({
    setScrolledDown: (value) => seen.scrolledDown.push(value), publishScroll: (y) => seen.saved.push(y),
    tabRef: { current: {} }, currentLocation: () => ({}), session: { privacyGeneration: 1 },
    rememberVisit: () => { seen.visits++; }, scrollTimer: { current: 0 },
    clearTimeout() {}, setTimeout: () => ++seen.timers, persistVisit() {},
  });
  vm.runInContext(outputText, context);
  context.receive({ type: "scroll", x: 0, y: 3290, unsettled: true });
  context.receive({ type: "scroll", x: 0, y: 100, unsettled: true });
  assert.deepEqual(seen, { scrolledDown: [true, false], saved: [], visits: 0, timers: 0 });
  context.receive({ type: "scroll", x: 0, y: 6000 });
  assert.deepEqual([seen.saved, seen.visits, seen.timers], [[6000], 1, 1]);
});
