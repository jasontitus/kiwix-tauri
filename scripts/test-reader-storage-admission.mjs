import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import vm from "node:vm";
import ts from "typescript";

const source = await readFile(new URL("../src/reader-storage.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;

function storage(options = {}) {
  const listeners = new Map();
  const origin = "http://shell.localhost:8123";
  const window = {
    addEventListener(name, callback) {
      const callbacks = listeners.get(name) ?? [];
      callbacks.push(callback);
      listeners.set(name, callbacks);
    },
    removeEventListener(name, callback) {
      const callbacks = listeners.get(name);
      if (!callbacks) return;
      const index = callbacks.indexOf(callback);
      if (index >= 0) callbacks.splice(index, 1);
    },
    dispatchEvent(event) {
      for (const callback of listeners.get(event.type) ?? []) callback(event);
    },
    postMessage(data) {
      queueMicrotask(() => {
        for (const callback of listeners.get("message") ?? [])
          callback({ data, origin, source: window });
      });
    },
  };
  const exports = {};
  const context = vm.createContext({
    exports, window, location: { origin }, URL, TextEncoder, crypto,
    AbortController, DOMException, CustomEvent, setTimeout, clearTimeout,
    queueMicrotask,
    require(name) {
      if (name === "./i18n") return { t: (text) => text };
      if (name === "./api") return {
        api: options.api ?? (() => { throw new Error("This admission scenario must not issue a native write"); }),
        registerPendingPreferenceDrain() {},
        registerPendingPreferenceCutoverDrain() {},
      };
      throw new Error(`Unexpected dependency ${name}`);
    },
  });
  vm.runInContext(compiled, context, { filename: "reader-storage.ts" });
  exports.window = window;
  exports.origin = origin;
  return exports;
}

const turn = () => new Promise((resolve) => setImmediate(resolve));

test("navigation waits for genuine in-flight document retirement", async () => {
  const root = storage();
  const retiring = root.retireReaderDocuments();
  assert.equal(root.canNavigateReaderStorage(), false);
  let admitted = false;
  const next = root.waitForReaderStorageNavigation(new AbortController().signal)
    .then(() => { admitted = true; });
  assert.equal(admitted, false);
  await retiring;
  await next;
  assert.equal(admitted, true);
  assert.equal(root.canNavigateReaderStorage(), true);
});

test("a frozen cold shell does not depend on dispatching WebView messages", async () => {
  const root = storage();
  root.window.postMessage = () => assert.fail("there is no producer whose messages need fencing");
  const freeze = root.freezeReaderStorage();
  assert.equal(root.canNavigateReaderStorage(), false);
  const resume = await freeze;
  await root.flushReaderStorage(); // The preference drain joins the same barrier.
  assert.equal(root.canNavigateReaderStorage(), false);
  resume();
  assert.equal(root.canNavigateReaderStorage(), true);
});

test("a disposed pre-ready reader still requires a real message fence", async () => {
  const root = storage();
  const producer = frame();
  const dispose = root.registerReaderStorage(producer.source, binding());
  assert.equal(typeof dispose, "function");
  dispose(); // A ready or pagehide packet may already have been posted.
  const post = root.window.postMessage;
  let deliver;
  root.window.postMessage = (packet) => { deliver = () => post(packet); };
  let finished = false;
  const freeze = root.freezeReaderStorage().then((resume) => { finished = true; return resume; });
  await turn();
  assert.equal(finished, false);
  assert.equal(typeof deliver, "function");
  root.window.postMessage = post;
  deliver();
  (await freeze)();
});

test("overlapping freezes retain admission until the last owner resumes", async () => {
  const root = storage();
  const first = await root.freezeReaderStorage();
  const second = await root.freezeReaderStorage();
  let admitted = false;
  const next = root.waitForReaderStorageNavigation(new AbortController().signal)
    .then(() => { admitted = true; });
  first();
  await turn();
  assert.equal(admitted, false);
  assert.equal(root.canNavigateReaderStorage(), false);
  second();
  await next;
  assert.equal(admitted, true);
});

test("cancelled navigation cannot cancel another owner's checkpoint", async () => {
  const root = storage();
  const resume = await root.freezeReaderStorage();
  const abort = new AbortController();
  const next = root.waitForReaderStorageNavigation(abort.signal);
  abort.abort();
  await assert.rejects(next, { name: "AbortError" });
  assert.equal(root.canNavigateReaderStorage(), false);
  resume();
  await root.waitForReaderStorageNavigation(new AbortController().signal);
});

test("a retired freeze cannot release a replacement generation's freeze", async () => {
  const root = storage();
  const oldResume = await root.freezeReaderStorage();
  const next = root.waitForReaderStorageNavigation(new AbortController().signal);
  root.retireReaderStorageGeneration(1);
  await next;
  const newResume = await root.freezeReaderStorage();
  oldResume();
  assert.equal(root.canNavigateReaderStorage(), false);
  newResume();
  assert.equal(root.canNavigateReaderStorage(), true);
});

test("unproved security detach rejects waiting navigation rather than bypassing storage", async () => {
  const root = storage();
  const producer = { postMessage() {} };
  assert.equal(typeof root.registerReaderStorage(producer, {
    origin: "http://archive.localhost:9000", bookId: "book", privacyGeneration: 0,
    retirementUrl: `http://archive.localhost:9000/.kiwix/${"a".repeat(32)}/retire.html`,
    retirementProof: "b".repeat(32),
  }), "function");
  root.quarantineReaderStorage(producer);
  await assert.rejects(root.waitForReaderStorageNavigation(new AbortController().signal),
    /could not confirm that the article finished saving/);
  root.retireReaderStorageGeneration(1);
  assert.equal(root.canNavigateReaderStorage(), false);
});

const archiveOrigin = "http://archive.localhost:9000";
const retirementUrl = `${archiveOrigin}/.kiwix/${"a".repeat(32)}/retire.html`;
const binding = () => ({
  origin: archiveOrigin, bookId: "book", privacyGeneration: 0,
  retirementUrl, retirementProof: "b".repeat(32),
});
const documentId = (n) => `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`;
const batchId = (n) => `11111111-1111-4111-8111-${String(n).padStart(12, "0")}`;
function frame() {
  const messages = [];
  return { messages, source: { postMessage(data) { messages.push(data); } } };
}
function ready(root, producer, id, sequence = 0) {
  root.window.dispatchEvent({
    type: "message", origin: archiveOrigin, source: producer.source,
    data: { type: "kiwix-storage-ready", documentId: id, sequence, privacyGeneration: 0 },
  });
}
const batchBytes = (batch) => Buffer.byteLength(JSON.stringify(batch));

test("idle static frames spend no shared credit and never block later frames", async () => {
  const root = storage({ api: async () => ({ status: "committed" }) });
  const frames = [];
  // The eager 2 MiB reservation admitted only eight frames from the 16 MiB
  // root budget; an idle frame must now cost nothing.
  for (let index = 0; index < 24; index++) {
    const producer = frame();
    assert.equal(typeof root.registerReaderStorage(producer.source, binding()), "function",
      `static frame ${index} is admitted`);
    frames.push(producer);
  }
  frames.forEach((producer, index) => ready(root, producer, documentId(index)));
  for (const producer of frames) {
    const credit = producer.messages.filter((message) => message.type === "kiwix-storage-credit");
    assert.equal(credit.length, 1);
    assert.equal(credit[0].bytes, 2 * 1024 * 1024);
    assert.equal(producer.messages.some((message) => message.type === "kiwix-storage-failed"), false);
  }
  // The twenty-fourth frame still has its full allowance and can persist.
  const last = frames.at(-1);
  last.messages.length = 0;
  root.window.dispatchEvent({
    type: "message", origin: archiveOrigin, source: last.source,
    data: {
      type: "kiwix-storage-batch", privacyGeneration: 0,
      batch: {
        id: batchId(99), documentId: documentId(23), sequence: 1,
        operations: [{ kind: "local-set", key: "key", value: "value" }],
      },
    },
  });
  await turn();
  await turn();
  assert.ok(last.messages.some((message) => message.type === "kiwix-storage-ack" && message.sequence === 1));
  assert.equal(root.canNavigateReaderStorage(), true);
});

test("root capacity backpressure retries an accepted write instead of losing it", async () => {
  let open = false;
  const waiters = [];
  const root = storage({
    api: () => open
      ? Promise.resolve({ status: "committed" })
      : new Promise((resolve) => waiters.push(resolve)),
  });
  const writers = [];
  for (let index = 0; index < 17; index++) {
    const producer = frame();
    assert.equal(typeof root.registerReaderStorage(producer.source, binding()), "function");
    ready(root, producer, documentId(index));
    writers.push(producer);
  }
  // More than 16 MiB of accepted batches; the excess waits for capacity.
  for (let index = 0; index < writers.length; index++) {
    root.window.dispatchEvent({
      type: "message", origin: archiveOrigin, source: writers[index].source,
      data: {
        type: "kiwix-storage-batch", privacyGeneration: 0,
        batch: {
          id: batchId(index), documentId: documentId(index), sequence: 1,
          operations: [{ kind: "local-set", key: "key", value: "x".repeat(1024 * 1024) }],
        },
      },
    });
  }
  const failed = () => writers.some((producer) =>
    producer.messages.some((message) => message.type === "kiwix-storage-failed"));
  assert.equal(failed(), false, "capacity pressure must not fail an accepted write");
  open = true;
  for (const waiter of waiters) waiter({ status: "committed" });
  for (let attempt = 0; attempt < 50; attempt++) {
    if (writers.every((producer) =>
      producer.messages.some((message) => message.type === "kiwix-storage-ack"))) break;
    await turn();
  }
  writers.forEach((producer, index) => {
    assert.ok(producer.messages.some((message) =>
      message.type === "kiwix-storage-ack" && message.sequence === 1),
    `writer ${index} eventually commits`);
  });
  assert.equal(failed(), false);
});

test("a navigation closes the outgoing document's stream through its successor, not by self-report", async () => {
  let releaseWrite;
  const writeGate = new Promise((resolve) => { releaseWrite = resolve; });
  const root = storage({ api: () => writeGate.then(() => ({ status: "committed" })) });
  const producer = frame();
  const frameNode = {
    isConnected: true, contentWindow: producer.source,
    addEventListener() {}, removeEventListener() {},
  };
  assert.equal(typeof root.registerReaderStorage(producer.source, binding(), frameNode), "function");
  ready(root, producer, documentId(1));
  const batch = {
    id: batchId(1), documentId: documentId(1), sequence: 1,
    operations: [{ kind: "local-set", key: "key", value: "value" }],
  };
  root.window.dispatchEvent({
    type: "message", origin: archiveOrigin, source: producer.source,
    data: { type: "kiwix-storage-batch", privacyGeneration: 0, batch },
  });
  // The stream closes the way a real navigation closes it: the outgoing
  // document's pagehide notice, its same-origin successor's ready, and the
  // root fence that follows. No producer ever announces its own closure.
  root.window.dispatchEvent({
    type: "message", origin: archiveOrigin, source: producer.source,
    data: { type: "kiwix-storage-hiding", documentId: documentId(1), sequence: 1, privacyGeneration: 0 },
  });
  ready(root, producer, documentId(9));
  await turn();
  // A closed stream has no allowance left: a further batch from the hidden
  // document is refused instead of being queued behind the first.
  producer.messages.length = 0;
  root.window.dispatchEvent({
    type: "message", origin: archiveOrigin, source: producer.source,
    data: { type: "kiwix-storage-batch", privacyGeneration: 0, batch: {
      id: batchId(2), documentId: documentId(1), sequence: 2,
      operations: [{ kind: "local-set", key: "late", value: "value" }],
    } },
  });
  assert.ok(producer.messages.some((message) =>
    message.type === "kiwix-storage-failed" && message.documentId === documentId(1)),
    "the navigation closed the outgoing stream");
});

test("a BFCache restore reopens a stream that navigation closed, with its queued batch charged", async () => {
  let releaseWrite;
  const writeGate = new Promise((resolve) => { releaseWrite = resolve; });
  const root = storage({ api: () => writeGate.then(() => ({ status: "committed" })) });
  const producer = frame();
  const frameNode = {
    isConnected: true, contentWindow: producer.source,
    addEventListener() {}, removeEventListener() {},
  };
  assert.equal(typeof root.registerReaderStorage(producer.source, binding(), frameNode), "function");
  ready(root, producer, documentId(1));
  const batch = {
    id: batchId(1), documentId: documentId(1), sequence: 1,
    operations: [{ kind: "local-set", key: "key", value: "value" }],
  };
  root.window.dispatchEvent({
    type: "message", origin: archiveOrigin, source: producer.source,
    data: { type: "kiwix-storage-batch", privacyGeneration: 0, batch },
  });
  root.window.dispatchEvent({
    type: "message", origin: archiveOrigin, source: producer.source,
    data: { type: "kiwix-storage-hiding", documentId: documentId(1), sequence: 1, privacyGeneration: 0 },
  });
  ready(root, producer, documentId(9));
  await turn();
  producer.messages.length = 0;
  // BFCache restore replays ready with the persisted document identity.
  ready(root, producer, documentId(1), 1);
  const credit = producer.messages.find((message) =>
    message.type === "kiwix-storage-credit" && message.documentId === documentId(1));
  assert.ok(credit, "the restored document receives a credit snapshot");
  assert.equal(credit.bytes, 2 * 1024 * 1024 - batchBytes(batch));
  assert.equal(credit.sequence, 0);
  assert.equal(producer.messages.some((message) => message.type === "kiwix-storage-failed"), false);
  releaseWrite();
  await turn();
  await turn();
  const ack = producer.messages.find((message) => message.type === "kiwix-storage-ack");
  assert.ok(ack, "the queued pre-BFCache batch still commits");
  assert.equal(ack.sequence, 1);
});

test("pagehide and BFCache use the producer watermark even behind root backpressure", async () => {
  let release;
  const gate = new Promise((resolve) => { release = resolve; });
  let slow = false;
  const root = storage({ api: async () => {
    if (slow) await gate;
    return { status: "committed" };
  } });
  function writer(index) {
    const producer = frame();
    const node = { isConnected: true, contentWindow: producer.source, addEventListener() {}, removeEventListener() {} };
    root.registerReaderStorage(producer.source, binding(), node);
    const id = documentId(index);
    ready(root, producer, id);
    const post = (data) => root.window.dispatchEvent({ type: "message", source: producer.source,
      origin: archiveOrigin, data: { ...data, privacyGeneration: 0 } });
    return {
      ...producer, id,
      write(sequence, value) {
        const batch = { id: batchId(index * 10 + sequence), sequence, documentId: id,
          operations: [{ kind: "local-set", key: "key", value }] };
        post({ type: "kiwix-storage-batch", batch });
        return batchBytes(batch);
      },
      hide(sequence) { post({ type: "kiwix-storage-hiding", documentId: id, sequence }); },
    };
  }
  const restored = writer(30);
  const outgoing = writer(31);
  restored.write(1, "already committed");
  await turn();
  assert.equal(restored.messages.at(-1).sequence, 1);
  slow = true;
  const large = "x".repeat(1024 * 1024);
  for (let i = 0; i < 16; i++) writer(i).write(1, large);
  const charged = restored.write(2, large) + restored.write(3, "also blocked");
  outgoing.write(1, large);
  restored.hide(3);
  outgoing.hide(1);
  ready(root, restored, documentId(32));
  ready(root, outgoing, documentId(33));
  await turn();
  outgoing.write(2, "after successor");
  assert.ok(outgoing.messages.some((m) => m.type === "kiwix-storage-failed" && m.documentId === outgoing.id),
    "the successor fenced the blocked outgoing writer");
  restored.messages.length = 0;
  ready(root, restored, restored.id, 1);
  assert.deepEqual(restored.messages, [], "a stale ready cannot take back the binding");
  ready(root, restored, restored.id, 3);
  assert.deepEqual(restored.messages.map((m) => [m.type, m.sequence, m.bytes]),
    [["kiwix-storage-credit", 1, 2 * 1024 * 1024 - charged]]);
  release();
  await turn();
  assert.deepEqual(restored.messages.filter((m) => m.type === "kiwix-storage-ack").map((m) => m.sequence), [2, 3]);
  ready(root, restored, restored.id, 3);
  assert.equal(restored.messages.at(-1).bytes, 2 * 1024 * 1024);
  assert.equal(restored.messages.at(-1).sequence, 3);
});

test("a BFCache resume without a close keeps the outstanding batch charged", async () => {
  let releaseWrite;
  const writeGate = new Promise((resolve) => { releaseWrite = resolve; });
  const root = storage({ api: () => writeGate.then(() => ({ status: "committed" })) });
  const producer = frame();
  assert.equal(typeof root.registerReaderStorage(producer.source, binding()), "function");
  ready(root, producer, documentId(2));
  const batch = {
    id: batchId(2), documentId: documentId(2), sequence: 1,
    operations: [{ kind: "local-set", key: "key", value: "value" }],
  };
  root.window.dispatchEvent({
    type: "message", origin: archiveOrigin, source: producer.source,
    data: { type: "kiwix-storage-batch", privacyGeneration: 0, batch },
  });
  producer.messages.length = 0;
  // A plain pagehide is advisory; the same document restores with sequence 1.
  ready(root, producer, documentId(2), 1);
  const credit = producer.messages.find((message) => message.type === "kiwix-storage-credit");
  assert.ok(credit);
  assert.equal(credit.bytes, 2 * 1024 * 1024 - batchBytes(batch));
  assert.equal(credit.sequence, 0);
  assert.equal(producer.messages.some((message) => message.type === "kiwix-storage-failed"), false);
  releaseWrite();
  await turn();
  await turn();
  assert.ok(producer.messages.some((message) => message.type === "kiwix-storage-ack" && message.sequence === 1));
});

test("a removed frame's idle stream is released on registration dispose", async () => {
  let writes = 0;
  const root = storage({ api: async () => { writes += 1; return { status: "committed" }; } });
  const producer = frame();
  const frameNode = {
    isConnected: true,
    contentWindow: producer.source,
    addEventListener() {},
    removeEventListener() {},
  };
  const dispose = root.registerReaderStorage(producer.source, binding(), frameNode);
  assert.equal(typeof dispose, "function");
  ready(root, producer, documentId(3));
  frameNode.isConnected = false;
  dispose();
  await turn();
  root.window.dispatchEvent({
    type: "message", origin: archiveOrigin, source: producer.source,
    data: {
      type: "kiwix-storage-batch", privacyGeneration: 0,
      batch: {
        id: batchId(3), documentId: documentId(3), sequence: 1,
        operations: [{ kind: "local-set", key: "key", value: "value" }],
      },
    },
  });
  await turn();
  assert.equal(writes, 0, "the released stream cannot accept further mutations");
  assert.equal(root.canNavigateReaderStorage(), true);
});

test("generation retirement fails blocked retries instead of committing them", async () => {
  let open = false;
  const waiters = [];
  const root = storage({
    api: () => open
      ? Promise.resolve({ status: "committed" })
      : new Promise((resolve) => waiters.push(resolve)),
  });
  const writers = [];
  for (let index = 0; index < 17; index++) {
    const producer = frame();
    assert.equal(typeof root.registerReaderStorage(producer.source, binding()), "function");
    ready(root, producer, documentId(index));
    writers.push(producer);
  }
  // More than the root budget; at least one accepted batch waits for capacity.
  for (let index = 0; index < writers.length; index++) {
    root.window.dispatchEvent({
      type: "message", origin: archiveOrigin, source: writers[index].source,
      data: {
        type: "kiwix-storage-batch", privacyGeneration: 0,
        batch: {
          id: batchId(index), documentId: documentId(index), sequence: 1,
          operations: [{ kind: "local-set", key: "key", value: "x".repeat(1024 * 1024) }],
        },
      },
    });
  }
  root.retireReaderStorageGeneration(1);
  writers.forEach((producer, index) => {
    assert.ok(producer.messages.some((message) => message.type === "kiwix-storage-failed"),
      `writer ${index} is retired`);
  });
  open = true;
  for (const waiter of waiters) waiter({ status: "committed" });
  for (let attempt = 0; attempt < 20; attempt++) await turn();
  assert.equal(writers.some((producer) =>
    producer.messages.some((message) => message.type === "kiwix-storage-ack")), false,
  "a retired blocked batch must not commit later");
});

test("freeze completes immediately without waiting 5s on a registered pre-ready iframe", async () => {
  const root = storage({ api: async () => ({ status: "committed" }) });
  const first = frame();
  const firstFrame = {
    isConnected: true,
    contentWindow: first.source,
    addEventListener() {},
    removeEventListener() {},
    _src: `${archiveOrigin}/index.html`,
    get src() { return this._src; },
    set src(value) {
      this._src = value;
      const parsed = new URL(value);
      const id = parsed.searchParams.get("retire");
      if (id) {
        queueMicrotask(() => {
          root.window.dispatchEvent({
            type: "message",
            origin: archiveOrigin,
            source: first.source,
            data: { type: "kiwix-storage-retired", id, proof: "b".repeat(32) },
          });
        });
      }
    },
  };
  assert.equal(
    typeof root.registerReaderStorage(
      first.source,
      { ...binding(), currentUrl: firstFrame.src },
      firstFrame,
    ),
    "function",
  );
  const started = Date.now();
  const resume = await root.freezeReaderStorage();
  assert.ok(Date.now() - started < 1000, "pre-ready iframe must not block freeze with a 5s drain timeout");
  assert.equal(
    first.messages.filter((message) => message.type === "kiwix-storage-drain").length,
    0,
  );
  resume();
  assert.equal(root.canNavigateReaderStorage(), true);
});

/** A connected reader frame whose document has reported ready. */
function openArticle(root, installationId = "installation") {
  const producer = frame();
  const element = {
    isConnected: true, contentWindow: producer.source, src: `${archiveOrigin}/book/A/one`,
    addEventListener() {}, removeEventListener() {},
  };
  const calls = { retired: 0, restored: 0 };
  assert.equal(typeof root.registerReaderStorage(producer.source, { ...binding(), installationId }, element,
    () => { calls.retired += 1; }, () => { calls.restored += 1; }), "function");
  ready(root, producer, documentId(1));
  return { producer, element, calls };
}
const settled = (promise) => Promise.race([
  promise.then(() => "retired", (error) => `failed: ${error.message}`),
  new Promise((resolve) => setTimeout(resolve, 1000, "still waiting").unref()),
]);
// What another window can do to the listener of this window's article.
const retirements = {
  "a privacy or read-only change": (root) => root.retireReaderStorageGeneration(1),
  "a removed or replaced archive": (root) => root.retireReaderStorageInstallations(["other"]),
};

for (const [name, retireListener] of Object.entries(retirements)) {
  test(`${name} in another window lets this one close its article`, async () => {
    const root = storage();
    const { producer, element, calls } = openArticle(root);
    const url = element.src;
    retireListener(root);
    assert.equal(await settled(root.retireReaderDocuments({ discardQuarantine: true })), "retired");
    assert.equal(calls.retired, 1, "sensors still stop");
    assert.equal(element.src, url, "nothing is requested from the retired listener");
    assert.equal(root.canNavigateReaderStorage(), true);
    // Its document is not admitted again, and nothing brings it back.
    producer.messages.length = 0;
    ready(root, producer, documentId(2));
    assert.equal(producer.messages.some((message) => message.type === "kiwix-storage-credit"), false);
    assert.equal(calls.restored, 0);
  });

  test(`${name} during the closing handshake ends it`, async () => {
    const root = storage();
    const { element } = openArticle(root);
    const closing = root.retireReaderDocuments();
    assert.match(element.src, /retire\.html\?retire=/);
    retireListener(root);
    assert.equal(await settled(closing), "retired");
    assert.equal(root.canNavigateReaderStorage(), true);
  });
}

test("an article of an installed archive still has to finish its handshake", async () => {
  const root = storage();
  const { producer, element } = openArticle(root);
  root.retireReaderStorageInstallations(["installation", "other"]);
  const closing = root.retireReaderDocuments();
  const id = new URL(element.src).searchParams.get("retire");
  let done = false;
  void closing.then(() => { done = true; });
  await turn();
  await turn();
  assert.equal(done, false);
  root.window.dispatchEvent({ type: "message", origin: archiveOrigin, source: producer.source,
    data: { type: "kiwix-storage-retired", id, proof: "b".repeat(32) } });
  assert.equal(await settled(closing), "retired");
});
