import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import vm from "node:vm";
import ts from "typescript";

// "Open in restricted mode", "Leave restricted mode" and "Reload article" must
// end in a genuinely new document. Assigning a live frame the fragment address
// it already shows fetches nothing (a same-document navigation), so these
// actions retire the document and reopen it in a new browsing context. The
// tests execute the production handlers; the browser primitive itself (a new
// frame element always requests its document) is an engine fact, not emulated.
const source = await readFile(new URL("../src/components/Reader.tsx", import.meta.url), "utf8");
const tree = ts.createSourceFile("Reader.tsx", source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
const declarations = new Map();
let reload;
function visit(node) {
  if (ts.isVariableDeclaration(node) &&
      ["reopenFreshDocument", "resumePendingFreshReopen", "toggleRestricted"].includes(node.name.getText(tree)))
    declarations.set(node.name.getText(tree), node.initializer);
  if (ts.isJsxElement(node) && node.openingElement.tagName.getText(tree) === "button" &&
      node.children.some((child) => child.getText(tree).includes('t("Reload article")')))
    reload = node.openingElement.attributes.properties
      .find((attribute) => attribute.name?.getText(tree) === "onClick")?.initializer.expression;
  ts.forEachChild(node, visit);
}
visit(tree);
assert.ok(declarations.size === 3 && reload, "exercise the production restricted-mode, resume and reload handlers");
const compiled = ts.transpileModule(`
  ${[...declarations].map(([name, value]) => `globalThis.${name} = ${value.getText(tree)};`).join("\n")}
  globalThis.reloadArticle = ${reload.getText(tree)};
`, { compilerOptions: { target: ts.ScriptTarget.ES2022 } }).outputText;

const ref = (current) => ({ current });
const turn = () => new Promise((resolve) => setImmediate(resolve));

function reader({ registered = true } = {}) {
  const events = [];
  const errors = [];
  const sourceWindow = {};
  // A document whose address carries a fragment: the case that used to be
  // "reloaded" by a same-document navigation.
  const tab = { id: "tab-1", bookId: "book", path: "A#History", title: "A", scroll: 0, back: [], forward: [] };
  const session = { sessionId: "session-1", frameId: "frame-1", privacyGeneration: 7,
    location: { path: tab.path, restricted: false, url: "http://archive.localhost:8123/book/A#History" } };
  let finish;
  let fail;
  const retirement = new Promise((resolve, reject) => { finish = resolve; fail = reject; });
  const context = vm.createContext({
    tabRef: ref(tab), latest: ref({ privacyGeneration: 7, interactive: true }), alive: ref(true),
    frameRef: ref({ contentWindow: sourceWindow }), resolvedKey: ref("resolved"),
    freshOrigin: ref(false), pendingFreshReopen: ref(false), activeFrame: ref(session), openSequence: ref(0),
    frame: session, restricted: false, restrictedBusy: false,
    t: (text) => text,
    deactivateFrame() {
      events.push("deactivate");
      context.openSequence.current++;
      context.activeFrame.current = null;
      return Promise.resolve();
    },
    leaveDocument() { events.push("leave"); void context.deactivateFrame(); },
    discardQuarantinedReaderStorage() { events.push("discard-quarantine"); },
    retireReaderDocuments(options) {
      events.push(["retire", { ...options }]);
      // Retirement synchronously deactivates every frame that registered storage.
      if (registered) void context.deactivateFrame();
      return retirement;
    },
    quarantineReaderStorage(target) { events.push(["quarantine", target === sourceWindow]); },
    async setReaderRestricted(bookId, next) { events.push(["native-restricted", bookId, next]); return next; },
    publishTab(next) { events.push(["tab-restricted", next.restricted]); context.tabRef.current = next; },
    report(error) { errors.push(error); },
    setFrame(value) { events.push(["frame", value]); if (value === null) context.frame = null; },
    setReload(update) { events.push(["reload", update(0)]); },
    setFrameReady(value) { events.push(["ready", value]); },
    setLoading(value) { events.push(["loading", value]); },
    setError(value) { events.push(["error", value]); },
    setSpeaking() {},
    setRestrictedBusy(value) { context.restrictedBusy = value; },
  });
  vm.runInContext(compiled, context, { filename: "Reader-fresh-document.tsx" });
  const names = () => events.map((event) => (Array.isArray(event) ? event[0] : event));
  return { context, events, errors, names, finish, fail, session };
}

test("toggling restricted mode retires the document and reopens it in a new frame", async () => {
  for (const turningOn of [true, false]) {
    const r = reader();
    r.context.restricted = !turningOn;
    const done = r.context.toggleRestricted();
    await turn();
    assert.deepEqual(r.events.slice(0, 2), [["native-restricted", "book", turningOn], ["tab-restricted", turningOn]]);
    assert.deepEqual(r.events.find((event) => event[0] === "retire"), ["retire", { restoreOnFailure: false }],
      "the outgoing document leaves through its real pagehide and storage handoff, and is never restored");
    assert.equal(r.context.resolvedKey.current, "", "an interrupted reopen cannot settle on the old document");
    assert.deepEqual(r.events.find((event) => event[0] === "ready"), ["ready", false]);
    assert.equal(r.names().includes("reload"), false, "nothing reopens before the old document is gone");
    assert.equal(r.context.frame, r.session, "the frame keeps its own served policy until it is replaced");
    assert.equal(r.context.restrictedBusy, true);
    r.finish(); await done;
    const names = r.names();
    assert.deepEqual(names.slice(-2), ["frame", "reload"]);
    assert.deepEqual(r.events.at(-2), ["frame", null], "the browsing context is dropped, so the reopen is a new document");
    assert.equal(names.includes("quarantine"), false);
    assert.deepEqual(r.errors, []);
    assert.equal(r.context.restrictedBusy, false);
  }
});

test("a restriction change while a shell path is pending applies to the displayed document and keeps the destination", async () => {
  const r = reader();
  r.context.tabRef.current = { ...r.context.tabRef.current, path: "B" };
  const done = r.context.toggleRestricted();
  await turn();
  assert.deepEqual(r.events.slice(0, 2), [["native-restricted", "book", true], ["tab-restricted", true]],
    "the displayed document starts the native write and the tab carries the new policy");
  assert.equal(r.context.tabRef.current.path, "B", "the pending destination is preserved");
  assert.equal(r.context.frame, r.session, "the frame keeps the policy it was served under until replaced");
  assert.equal(r.context.resolvedKey.current, "");
  assert.deepEqual(r.events.find((event) => event[0] === "retire"), ["retire", { restoreOnFailure: false }]);
  r.finish(); await done;
  assert.deepEqual(r.events.slice(-2), [["frame", null], ["reload", 1]]);
  assert.deepEqual(r.errors, []);
});

test("a delayed policy write has no authority over a replacement reader", async () => {
  for (const overtake of [
    (ctx) => { ctx.alive.current = false; },
    (ctx) => { ctx.latest.current.privacyGeneration++; },
    (ctx) => { ctx.tabRef.current = { ...ctx.tabRef.current, id: "replacement-tab" }; },
    (ctx) => { ctx.activeFrame.current = null; },
    (ctx) => { ctx.activeFrame.current = { ...ctx.activeFrame.current, sessionId: "replacement" }; },
    (ctx) => { ctx.frameRef.current = { contentWindow: {} }; },
  ]) {
    const r = reader();
    let complete;
    r.context.setReaderRestricted = () => new Promise((resolve) => { complete = resolve; });
    const done = r.context.toggleRestricted();
    assert.equal(typeof complete, "function", "the initiating document started the native write");
    overtake(r.context);
    complete(true);
    r.finish();
    await done;
    assert.deepEqual(r.events, [], "neither the tab nor the window-wide storage registry was touched");
    assert.deepEqual(r.errors, []);
  }
});

test("a delayed policy write follows the retained document through suspension or interactivity loss", async () => {
  for (const overtake of [
    (ctx) => { ctx.latest.current.suspended = true; ctx.openSequence.current++; },
    (ctx) => { ctx.latest.current.interactive = false; },
  ]) {
    const r = reader();
    let complete;
    r.context.setReaderRestricted = (bookId, next) => {
      r.events.push(["native-restricted", bookId, next]);
      return new Promise((resolve) => { complete = resolve; });
    };
    const done = r.context.toggleRestricted();
    assert.equal(typeof complete, "function", "the initiating document started the native write");
    overtake(r.context);
    complete(true);
    await done;
    assert.deepEqual(r.events.slice(0, 2), [["native-restricted", "book", true], ["tab-restricted", true]]);
    assert.equal(r.context.tabRef.current.restricted, true, "the policy follows the retained tab");
    assert.equal(r.context.resolvedKey.current, "", "the retained document reopens instead of restoring its old CSP");
    assert.equal(r.context.freshOrigin.current, true, "the reopen must not reuse the old document's origin state");
    assert.equal(r.context.pendingFreshReopen.current, true,
      "retirement waits until the reader is foregrounded and interactive");
    assert.deepEqual(r.events.find((event) => event[0] === "retire"), undefined,
      "a suspended or non-interactive reader does not retire its storage host");
    assert.equal(r.context.resumePendingFreshReopen(), true,
      "the open effect stays blocked while retirement cannot start");
    assert.equal(r.context.pendingFreshReopen.current, true);
    r.context.latest.current.suspended = false;
    r.context.latest.current.interactive = true;
    assert.equal(r.context.resumePendingFreshReopen(), true);
    await turn();
    r.finish();
    await turn();
    assert.deepEqual(r.events.find((event) => event[0] === "retire"), ["retire", { restoreOnFailure: false }],
      "the retained document is retired before the deferred fresh open can drop its frame");
    assert.deepEqual(r.events.filter((event) => event[0] === "frame"), [["frame", null]]);
    assert.deepEqual(r.events.filter((event) => event[0] === "reload"), [["reload", 1]]);
    assert.deepEqual(r.errors, []);
    assert.equal(r.context.restrictedBusy, false);
  }
});

test("a delayed policy write keeps a pending destination when the document is retained", async () => {
  const r = reader();
  let complete;
  r.context.setReaderRestricted = (bookId, next) => {
    r.events.push(["native-restricted", bookId, next]);
    return new Promise((resolve) => { complete = resolve; });
  };
  const done = r.context.toggleRestricted();
  assert.equal(typeof complete, "function", "the initiating document started the native write");
  r.context.tabRef.current = { ...r.context.tabRef.current, path: "B" };
  r.context.latest.current.suspended = true;
  r.context.openSequence.current++;
  complete(true);
  await done;
  assert.deepEqual(r.events.slice(0, 2), [["native-restricted", "book", true], ["tab-restricted", true]]);
  assert.equal(r.context.tabRef.current.path, "B", "the pending destination survives the retained-document write");
  assert.equal(r.context.tabRef.current.restricted, true);
  assert.equal(r.context.resolvedKey.current, "", "the retained document reopens instead of restoring its old CSP");
  assert.equal(r.context.freshOrigin.current, true);
  assert.equal(r.context.pendingFreshReopen.current, true);
  assert.deepEqual(r.events.find((event) => event[0] === "retire"), undefined);
  assert.equal(r.context.resumePendingFreshReopen(), true,
    "the open effect stays blocked while retirement cannot start");
  assert.equal(r.context.pendingFreshReopen.current, true);
  r.context.latest.current.suspended = false;
  r.context.latest.current.interactive = true;
  assert.equal(r.context.resumePendingFreshReopen(), true);
  await turn();
  r.finish();
  await turn();
  assert.deepEqual(r.events.find((event) => event[0] === "retire"), ["retire", { restoreOnFailure: false }],
    "the retained document is retired even when the pending destination replaces its frame");
  assert.deepEqual(r.events.filter((event) => event[0] === "frame"), [["frame", null]],
    "the retired document is removed; the pending destination opens on resume");
  assert.deepEqual(r.events.filter((event) => event[0] === "reload"), [["reload", 1]],
    "the pending destination opens through the reload path");
  assert.deepEqual(r.errors, []);
});

test("a delayed policy reply after resume forces a fresh open", async () => {
  const r = reader();
  let complete;
  r.context.setReaderRestricted = (bookId, next) => {
    r.events.push(["native-restricted", bookId, next]);
    return new Promise((resolve) => { complete = resolve; });
  };
  const done = r.context.toggleRestricted();
  assert.equal(typeof complete, "function");
  r.context.latest.current.suspended = true;
  r.context.openSequence.current++;
  // The resume effect already passed its resolvedKey check and restored the
  // retained document before the native write settles.
  r.context.latest.current.suspended = false;
  complete(true);
  r.finish();
  await done;
  assert.deepEqual(r.events, [
    ["native-restricted", "book", true],
    ["tab-restricted", true],
    "deactivate",
    ["ready", false],
    ["loading", true],
    ["retire", { restoreOnFailure: false }],
    "deactivate",
    ["frame", null],
    ["reload", 1],
  ]);
  assert.equal(r.context.resolvedKey.current, "");
  assert.equal(r.context.freshOrigin.current, true);
  assert.equal(r.context.restrictedBusy, false);
});

test("a delayed policy rejection while the document is retained is reported", async () => {
  const r = reader();
  let fail;
  r.context.setReaderRestricted = (bookId, next) => {
    r.events.push(["native-restricted", bookId, next]);
    return new Promise((_, reject) => { fail = reject; });
  };
  const done = r.context.toggleRestricted();
  assert.equal(typeof fail, "function");
  r.context.latest.current.suspended = true;
  const error = new Error("policy write failed");
  fail(error);
  await done;
  assert.deepEqual(r.errors, [error]);
  assert.deepEqual(r.events, [["native-restricted", "book", true]]);
  assert.equal(r.context.restrictedBusy, false);
});

test("Reload article retires the document and reopens it in a new frame", async () => {
  for (const registered of [true, false]) {
    const r = reader({ registered });
    r.context.reloadArticle();
    assert.deepEqual(r.names().slice(0, 3), ["discard-quarantine", "leave", "deactivate"]);
    assert.ok(r.names().includes("retire"));
    assert.equal(r.context.activeFrame.current, null, "the session is deactivated even without registered storage");
    assert.equal(r.names().includes("reload"), false);
    r.finish(); await turn();
    assert.deepEqual(r.events.slice(-2), [["frame", null], ["reload", 1]]);
    assert.deepEqual(r.errors, []);
  }
});

test("an unconfirmed retirement removes the frame instead of presenting the old document as reloaded", async () => {
  for (const action of ["toggleRestricted", "reloadArticle"]) {
    const r = reader();
    const done = r.context[action]();
    await turn();
    r.fail(new Error("The archive could not finish closing its document."));
    await done; await turn();
    const names = r.names();
    assert.equal(names.includes("reload"), false, `${action} does not reopen over an unretired document`);
    assert.deepEqual(r.events.find((event) => event[0] === "quarantine"), ["quarantine", true]);
    assert.ok(names.indexOf("quarantine") < names.lastIndexOf("frame"), "storage is quarantined before the frame is removed");
    assert.deepEqual(r.events.filter((event) => event[0] === "frame"), [["frame", null]]);
    assert.equal(r.context.frame, null, "no frame is left to carry a restricted banner or a stale page");
    assert.deepEqual(r.events.filter((event) => event[0] === "loading").at(-1), ["loading", false]);
    const shown = r.events.find((event) => event[0] === "error")[1];
    assert.match(shown, /could not confirm that this page finished saving/);
    assert.match(shown, /Choose Reload article to open it again/, "the advice matches the button beside it");
    assert.doesNotMatch(shown, /Close and reopen this window/);
    assert.match(shown, /may be lost\.$/, "the writes may in fact have been saved");
    assert.equal(r.errors.length, 1);
    assert.match(r.errors[0].cause.message, /could not finish closing/);
  }
});

test("a reopen that was overtaken does not replace the newer document", async () => {
  for (const overtake of [
    (r) => { r.context.tabRef.current = { ...r.context.tabRef.current, path: "B" }; },
    (r) => { r.context.tabRef.current = { ...r.context.tabRef.current, bookId: "other" }; },
    (r) => { r.context.latest.current.privacyGeneration++; },
    (r) => { r.context.openSequence.current++; },
    (r) => { r.context.activeFrame.current = { sessionId: "newer" }; },
    (r) => { r.context.alive.current = false; },
  ]) {
    const r = reader();
    r.context.reloadArticle();
    overtake(r);
    r.finish(); await turn();
    assert.equal(r.names().includes("reload"), false);
    assert.equal(r.names().includes("frame"), false);
  }
});
