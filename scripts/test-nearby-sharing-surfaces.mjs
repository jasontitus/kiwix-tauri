import assert from "node:assert/strict";
import test from "node:test";
import puppeteer from "puppeteer-core";
import { createServer } from "vite";

// The sharing, Nearby and device-pairing surfaces against the development
// bundle. The browser owns a disposable profile; every service call is answered
// by the fixture below, which the test changes the way the device would.
const skip = !process.env.KIWIX_TEST_CHROME && !process.env.CI && "set KIWIX_TEST_CHROME to a Chromium executable";

async function settings(page) {
  const handle = await page.waitForFunction(() => [...document.querySelectorAll("aside.sidebar button")]
    .find((node) => node.getAttribute("aria-label")?.startsWith("Settings") || node.textContent.trim() === "Settings"));
  await handle.asElement().click();
  await handle.dispose();
}

async function open(t, initial = {}) {
  const server = await createServer({ server: { host: "127.0.0.1", port: 0, strictPort: true }, logLevel: "silent" });
  await server.listen();
  t.after(() => server.close());
  const browser = await puppeteer.launch({ executablePath: process.env.KIWIX_TEST_CHROME, headless: true });
  t.after(() => browser.close());
  const page = await browser.newPage();
  const origin = `http://127.0.0.1:${server.httpServer.address().port}`;
  await page.setViewport({ width: 1280, height: 900 });
  // Device pairing is foreground-only; a headless page is otherwise unfocused.
  const session = await page.createCDPSession();
  await session.send("Emulation.setFocusEmulationEnabled", { enabled: true });
  await page.setRequestInterception(true);
  page.on("request", (request) => {
    if (new URL(request.url()).origin === origin || request.url().startsWith("data:")) void request.continue();
    else void request.abort();
  });
  const pageErrors = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  await page.evaluateOnNewDocument((initial) => {
    const filters = { languages: [], categories: [], content: [] };
    const stopped = { running: false, scope: "selected", url: null, urls: [], port: null, binding: null, bindings: [],
      books: [], token: null, bookIds: [], catalogUrl: null, catalogUrls: [], libraryCount: 0 };
    const privateSync = { identity: "fixture-identity", enabled: true, categories: { bookmarks: true, positions: true },
      session: null, peers: [], conflicts: [], positions: [], pending: 0 };
    // Everything the test changes lives here.
    window.fixture = {
      sharing: initial.sharing ?? stopped,
      localswarm: { admissionGeneration: 7, discovery: false, peers: [], seeds: [], error: null,
        nearby: { supported: false, nativeReady: true, discovery: false, consumer: null, publisher: null, error: null } },
      privateSync,
      browse: null,
    };
    const snapshot = () => ({
      activeSurface: "library", activeTab: null,
      books: [{ id: "installed", title: "Example archive", description: "", language: "eng", creator: "Fixture",
        publisher: "Fixture", date: "2026-01-01", name: "installed_eng", tags: [], size: 1024, articleCount: 1,
        mediaCount: 0, hasFulltextIndex: false, hasTitleIndex: true, mainPath: "Example",
        installationId: "fixture-installation", path: "/fixture/installed.zim", addedAt: "2026-01-01",
        available: true, managed: true }],
      bookmarks: [], history: [], recentSearches: [], tabs: [], launchLocations: [], referenceTransitions: [],
      privacyGeneration: 1, privacyPolicyGeneration: 1, referenceRevision: 0,
      notifications: { available: false }, sharing: window.fixture.sharing,
      settings: {
        restoreSession: true, locale: "en", theme: "system", privateMode: false, readOnly: false,
        catalogUrl: "https://catalog.fixture.invalid/root.xml", opdsSources: [], catalogFiltersCustomized: true,
        catalogFilters: filters, libraryFilters: filters, monitorDirectories: [], pinnedBookIds: [], bookZoom: {},
        sharingName: "", sharingBookIds: [], speechPreferences: {}, readerTheme: "original", fontSize: 18, zoom: 1,
        downloadDirectory: "/fixture/downloads",
      },
    });
    const original = window.fetch.bind(window);
    window.calls = [];
    window.fetch = async (url, options) => {
      const target = new URL(url, location.href);
      if (target.origin !== location.origin) throw new Error("Unexpected external request");
      if (target.pathname !== "/api") return original(url, options);
      const { command, args } = JSON.parse(options.body);
      // Never keep a credential in the fixture's command log.
      const { shareCode, ...publicArgs } = args;
      window.calls.push({ command, args: publicArgs, ...(shareCode !== undefined ? { matchesFixture: shareCode === "ab012345" } : {}) });
      const fixture = window.fixture;
      const handlers = {
        snapshot,
        sharing_status: async () => {
          if (fixture.sharingDelay) await new Promise((resolve) => setTimeout(resolve, fixture.sharingDelay));
          return fixture.sharing;
        },
        sharing_interfaces: () => [],
        localswarm_status: () => fixture.localswarm,
        localswarm_discovery: () => fixture.localswarm,
        localswarm_begin_seed_preparation: async () => {
          if (fixture.delayBegin) await new Promise((resolve) => { fixture.finishBegin = resolve; });
          return `page:${crypto.randomUUID()}`;
        },
        localswarm_renew_seed_preparation: () => fixture.leaseLive !== false,
        localswarm_cancel_seed_preparation: () => {
          if (fixture.acceptedId === args.preparationId) return "alreadyShared";
          fixture.localswarm.seeds = fixture.localswarm.seeds.filter((seed) => seed.id !== args.preparationId);
          return "withdrawn";
        },
        localswarm_stop_accepted_seed_preparation: () => {
          if (fixture.acceptedId !== args.preparationId) return false;
          fixture.acceptedId = null;
          fixture.localswarm.seeds = fixture.localswarm.seeds.filter((seed) => seed.id !== args.preparationId);
          return true;
        },
        localswarm_acknowledge_seed_preparation: () => fixture.localswarm.seeds.some((seed) => seed.id === args.preparationId),
        localswarm_seed: async () => {
          const seed = { id: args.preparationId, bookId: "installed", name: "Example archive", locked: args.protected, uploaded: 0, peerCount: 0 };
          fixture.localswarm.seeds = [seed];
          if (fixture.delaySeed) await new Promise((resolve) => { fixture.finishSeed = resolve; });
          return args.protected ? { ...seed, shareCode: "01234567" } : seed;
        },
        localswarm_inspect: () => ({ supported: true, archiveId: fixture.missingArchive ? undefined : "installed", admissionGeneration: fixture.localswarm.admissionGeneration }),
        localswarm_download: () => fixture.alreadyInstalled ? { existingArchiveId: "installed" } : { id: "localswarm:test" },
        downloads: () => fixture.jobs ?? [],
        edition_status: () => ({ intents: [], transactions: [] }),
        search_session: () => ({ sessionId: "fixture-session" }),
        catalog: () => ({ entries: [], next: null, total: 0 }),
        catalog_facets: () => ({ languages: [], categories: [] }),
        map_status: () => null,
        private_sync_status: () => fixture.privateSync,
        private_sync_pair_start: () => {
          fixture.privateSync = { ...fixture.privateSync, session: { id: `session-${window.calls.length}`,
            invitation: "kiwix-private:fixture-invitation", localConfirmed: false, remoteConfirmed: false,
            expiresAt: new Date(Date.now() + 600000).toISOString(), phase: "waiting" } };
          return fixture.privateSync;
        },
        private_sync_pair_cancel: () => {
          fixture.privateSync = { ...fixture.privateSync, session: null };
          return fixture.privateSync;
        },
        // A Bluetooth sender is joined before its list arrives; the test
        // decides when, if ever, that finishes.
        shared_library_browse: () => new Promise((resolve) => { fixture.browse = resolve; }),
      };
      if (command === "save_settings" && fixture.holdPrivacy)
        await new Promise((resolve) => { fixture.releasePrivacy = resolve; });
      if (command === "localswarm_acknowledge_seed_preparation") {
        if (fixture.holdAck) await new Promise((resolve) => { fixture.releaseAck = resolve; });
        if (fixture.loseAcceptedReply && fixture.localswarm.seeds.some((seed) => seed.id === args.preparationId)) {
          fixture.acceptedId = args.preparationId;
          return Response.json({ error: "Handoff reply lost." });
        }
      }
      if (command === "resume_download" && fixture.resumeWarning) {
        if (args.diskSpaceAcknowledgement === "old-approval")
          return Response.json({ error: "This download confirmation expired. Choose Resume again." });
        if (!args.diskSpaceAcknowledgement) return Response.json({ error: fixture.resumeWarning });
      }
      if (command === "localswarm_acknowledge_seed_preparation" && fixture.rejectHandoff)
        return Response.json({ error: "Sharing service unavailable." });
      if (command === "localswarm_inspect" && fixture.learnLockedOnInspect && !args.explicitOpenChoice) {
        fixture.learnLockedOnInspect = false;
        fixture.localswarm.peers.push({ ...fixture.localswarm.peers[0], id: "new-locked-record", locked: true });
        return Response.json({ error: "This book also has a protected sender. Choose Try without a code to use an open sender." });
      }
      if (command === "localswarm_inspect" && fixture.unavailableRecord === args.discoveryId)
        return Response.json({ error: "The sender is unavailable." });
      if (command === "localswarm_download" && fixture.rejectCode)
        return Response.json({ error: "The share code did not match; check the code and sender." });
      return Response.json({ result: handlers[command] ? await handlers[command]() : null });
    };
  }, initial);
  await page.goto(origin + "/#token=fixture", { waitUntil: "domcontentloaded" });
  await page.waitForFunction(() => window.__KIWIX_BOOT_STATE__?.ready);
  const text = (selector, value) => page.waitForFunction((sel, expected) =>
    [...document.querySelectorAll(sel)].some((node) => node.textContent.includes(expected)), {}, selector, value);
  const absent = async (selector, value) => assert.equal(await page.evaluate((sel, expected) =>
    [...document.querySelectorAll(sel)].some((node) => node.textContent.includes(expected)), selector, value), false,
    `"${value}" must not be shown`);
  const button = async (scope, label) => {
    const handle = await page.waitForFunction((sel, value) => [...document.querySelectorAll(`${sel} button`)]
      .find((node) => !node.disabled && node.textContent.trim() === value), {}, scope, label);
    await handle.asElement().click();
    await handle.dispose();
  };
  const disclose = async (label) => {
    const handle = await page.waitForFunction((value) => [...document.querySelectorAll("details > summary")]
      .find((node) => node.textContent.trim().startsWith(value)), {}, label);
    // Some sections open themselves, for example while sharing is on.
    if (!(await handle.evaluate((node) => node.parentElement.open))) await handle.asElement().click();
    await handle.dispose();
  };
  const calls = (command) => page.evaluate((name) => window.calls.filter((call) => call.command === name), command);
  const called = (command, count = 1) => page.waitForFunction((name, expected) =>
    window.calls.filter((call) => call.command === name).length >= expected, {}, command, count);
  const change = (update) => page.evaluate(`(${update})(window.fixture)`);
  return { page, pageErrors, text, absent, button, disclose, calls, called, change };
}

test("selected nearby share shows the generated code once without printing or saving it", { skip, timeout: 22000 }, async (t) => {
  const { page, button, calls, called, disclose, text, pageErrors } = await open(t);
  page.setDefaultTimeout(4000);
  await page.click('aside.sidebar button[aria-label^="Nearby"]');
  await disclose("Share a book instead");
  await page.select(".localswarm-book-offer select", "installed");
  await button(".localswarm-book-offer", "Share");
  const toggle = "dialog[open] input[type=checkbox]";
  assert.equal(await page.$eval(toggle, (node) => node.checked), false);
  await page.click(toggle);
  await button("dialog[open]", "Share book");
  await text("dialog[open] h2", "Share code");
  assert.ok(await page.$eval(".localswarm-share-code", (node) => node.textContent === "0123 4567"));
  await page.emulateMediaType("print");
  assert.ok(await page.$eval(".localswarm-share-code", (node) => getComputedStyle(node).display === "none"));
  await page.emulateMediaType("screen");
  await button("dialog[open]", "Done");
  await text(".localswarm-seed", "Protected share");
  assert.ok(await page.evaluate(() => !document.body.textContent.includes("0123 4567") &&
    ![localStorage, sessionStorage].some((storage) => /0123 ?4567/.test(JSON.stringify(storage)))));
  const [call] = await calls("localswarm_seed");
  assert.equal(call.args.protected, true);
  assert.equal(call.args.bookId, "installed");
  assert.equal(call.args.installationId, "fixture-installation");
  assert.equal("matchesFixture" in call, false);
  assert.equal((await calls("localswarm_begin_seed_preparation")).length, 1);
  assert.equal((await calls("localswarm_acknowledge_seed_preparation"))[0].args.preparationId, call.args.preparationId);
  assert.equal((await calls("localswarm_cancel_seed_preparation")).length, 0);
  await button(".localswarm-share-card", "Share all");
  await called("localswarm_share_all");
  const [all] = await calls("localswarm_share_all");
  assert.equal("protected" in all.args || "matchesFixture" in all, false);
  assert.equal((await calls("localswarm_seed")).length, 1);
  assert.deepEqual(pageErrors, []);
});

test("selected nearby share from Library requires an explicit choice before publishing", { skip, timeout: 12000 }, async (t) => {
  const { page, button, calls, called, text, pageErrors } = await open(t);
  page.setDefaultTimeout(4000);
  await page.click('aside.sidebar button[aria-label^="Library"]');
  await page.click('button[aria-label="Details and actions for Example archive"]');
  await button("dialog[open]", "Share");
  await text("dialog[open]", "Require a share code");
  assert.equal((await calls("localswarm_seed")).length, 0);
  await button("dialog[open]", "Share book");
  await called("localswarm_seed");
  const [offer] = await calls("localswarm_seed");
  assert.equal(offer.args.protected, false);
  assert.equal("matchesFixture" in offer, false);
  await text(".localswarm-seed", "Example archive");
  assert.equal((await calls("localswarm_acknowledge_seed_preparation"))[0].args.preparationId, offer.args.preparationId);
  assert.equal((await calls("localswarm_cancel_seed_preparation")).length, 0);
  assert.deepEqual(pageErrors, []);
});

test("selected nearby share releases a late reservation and cancels only its pending publication", { skip, timeout: 14000 }, async (t) => {
  const { page, button, calls, called, disclose, change, pageErrors } = await open(t);
  page.setDefaultTimeout(4000);
  await page.click('aside.sidebar button[aria-label^="Nearby"]');
  await disclose("Share a book instead");
  await page.select(".localswarm-book-offer select", "installed");
  const start = async () => {
    await button(".localswarm-book-offer", "Share");
    await page.click("dialog[open] input[type=checkbox]");
    await button("dialog[open]", "Share book");
  };
  await change((fixture) => { fixture.delayBegin = true; });
  await start();
  await called("localswarm_begin_seed_preparation");
  await page.keyboard.press("Escape");
  await page.waitForSelector("dialog[open]", { hidden: true });
  await change((fixture) => { fixture.delayBegin = false; fixture.finishBegin(); });
  await called("localswarm_cancel_seed_preparation");
  assert.equal((await calls("localswarm_seed")).length, 0);
  await change((fixture) => { fixture.delaySeed = true; });
  await start();
  await called("localswarm_seed");
  await button("dialog[open]", "Cancel");
  await page.waitForSelector("dialog[open]", { hidden: true });
  await change((fixture) => { fixture.delaySeed = false; fixture.finishSeed(); });
  const [early, late] = await calls("localswarm_cancel_seed_preparation");
  const [seed] = await calls("localswarm_seed");
  assert.match(early.args.preparationId, /^page:[0-9a-f-]{36}$/);
  assert.notEqual(early.args.preparationId, late.args.preparationId);
  assert.equal(late.args.preparationId, seed.args.preparationId);
  await button(".localswarm-share-card", "Share all");
  await called("localswarm_share_all");
  assert.ok(await page.evaluate(() => !document.querySelector(".localswarm-share-code") && !window.fixture.localswarm.seeds.length));
  for (const command of ["localswarm_acknowledge_seed_preparation", "localswarm_stop", "localswarm_stop_library"])
    assert.equal((await calls(command)).length, 0);
  assert.deepEqual(pageErrors, []);
});

test("selected nearby share discards an expired code and offers retry or cancellation on a rejected handoff", { skip, timeout: 20000 }, async (t) => {
  const { page, button, calls, change, disclose, text, pageErrors } = await open(t);
  page.setDefaultTimeout(4000);
  await page.click('aside.sidebar button[aria-label^="Nearby"]');
  await disclose("Share a book instead");
  await page.select(".localswarm-book-offer select", "installed");
  for (const outcome of ["gone", "cancel", "retry"]) {
    await button(".localswarm-book-offer", "Share");
    await page.click("dialog[open] input[type=checkbox]");
    await button("dialog[open]", "Share book");
    await text("dialog[open] h2", "Share code");
    if (outcome === "gone") await change((fixture) => { fixture.localswarm.seeds = []; });
    else await change((fixture) => { fixture.rejectHandoff = true; });
    await button("dialog[open]", "Done");
    await text("dialog[open] [role=alert]", outcome === "gone" ? "Choose the book again" : "Sharing service unavailable");
    assert.equal(await page.$(".localswarm-share-code"), null);
    assert.ok(await page.evaluate(() => !document.body.textContent.includes("0123 4567")));
    if (outcome === "gone") {
      assert.ok(await page.$eval("dialog[open]", (node) => !node.textContent.includes("Retry")));
      await button("dialog[open]", "Close");
    } else if (outcome === "cancel") {
      await button("dialog[open]", "Cancel");
      const cancelled = await calls("localswarm_cancel_seed_preparation");
      assert.equal(cancelled.length, 1);
      assert.equal(cancelled[0].args.preparationId, (await calls("localswarm_seed"))[1].args.preparationId);
    } else {
      await change((fixture) => { fixture.rejectHandoff = false; });
      await button("dialog[open]", "Retry");
      await text(".localswarm-seed", "Protected share");
    }
    await page.waitForSelector("dialog[open]", { hidden: true });
  }
  assert.equal((await calls("localswarm_acknowledge_seed_preparation")).length, 4);
  assert.equal((await calls("localswarm_seed")).length, 3);
  assert.equal((await calls("localswarm_cancel_seed_preparation")).length, 1);
  assert.deepEqual(pageErrors, []);
});

test("selected nearby share stops only the accepted offer after a lost handoff response", { skip, timeout: 18000 }, async (t) => {
  const { page, button, calls, change, disclose, text, pageErrors } = await open(t);
  page.setDefaultTimeout(4000);
  await change((fixture) => { fixture.loseAcceptedReply = true; });
  await page.click('aside.sidebar button[aria-label^="Nearby"]');
  await disclose("Share a book instead");
  await page.select(".localswarm-book-offer select", "installed");
  for (const disposition of ["stop", "leave"]) {
    await button(".localswarm-book-offer", "Share");
    await page.click("dialog[open] input[type=checkbox]");
    await button("dialog[open]", "Share book");
    await text("dialog[open] h2", "Share code");
    await button("dialog[open]", "Done");
    await text("dialog[open] [role=alert]", "Handoff reply lost");
    await button("dialog[open]", "Cancel");
    await text("dialog[open] [role=status]", "This book was already shared");
    assert.equal(await page.$(".localswarm-share-code"), null);
    const id = (await calls("localswarm_seed")).at(-1).args.preparationId;
    assert.equal((await calls("localswarm_cancel_seed_preparation")).at(-1).args.preparationId, id);
    if (disposition === "stop") {
      assert.equal((await calls("localswarm_stop_accepted_seed_preparation")).length, 0);
      await change((fixture) => { fixture.localswarm.seeds.push({ ...fixture.localswarm.seeds[0], id: "other-offer" }); });
      await button("dialog[open]", "Stop this offer");
      await page.waitForSelector("dialog[open]", { hidden: true });
      assert.equal((await calls("localswarm_stop_accepted_seed_preparation"))[0].args.preparationId, id);
      assert.deepEqual(await page.evaluate(() => window.fixture.localswarm.seeds.map((seed) => seed.id)), ["other-offer"]);
    } else {
      await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent("pagehide", { persisted: true })));
      await page.waitForSelector("dialog[open]", { hidden: true });
      assert.ok(await page.evaluate((id) => window.fixture.localswarm.seeds.some((seed) => seed.id === id), id));
    }
  }
  assert.equal((await calls("localswarm_stop_accepted_seed_preparation")).length, 1);
  for (const command of ["localswarm_stop", "localswarm_stop_seed", "localswarm_stop_library"])
    assert.equal((await calls(command)).length, 0);
  assert.deepEqual(pageErrors, []);
});

test("selected nearby share ignores stale Library navigation when acknowledgement crosses a privacy change", { skip, timeout: 16000 }, async (t) => {
  const { page, button, calls, change, text, pageErrors } = await open(t);
  page.setDefaultTimeout(4000);
  await change((fixture) => { fixture.holdAck = true; fixture.holdPrivacy = true; });
  await page.click('aside.sidebar button[aria-label^="Library"]');
  await page.click('button[aria-label="Details and actions for Example archive"]');
  await button("dialog[open]", "Share");
  await button("dialog[open]", "Share book");
  await page.waitForFunction(() => !!window.fixture.releaseAck);
  await page.evaluate(async () => {
    const { api } = await import("/src/api.ts");
    void api("save_settings", { settings: { privateMode: true } }).catch(() => {});
  });
  await page.waitForFunction(() => !!window.fixture.releasePrivacy);
  await change((fixture) => fixture.releaseAck());
  await page.waitForFunction(() => !document.querySelector(".localswarm-seed-confirm") &&
    !document.body.textContent.includes("Confirming the share"));
  await text("main h1", "Library");
  assert.equal((await calls("localswarm_discovery")).length, 0);
  assert.equal((await calls("localswarm_cancel_seed_preparation")).length, 0);
  assert.equal((await calls("localswarm_stop_accepted_seed_preparation")).length, 0);
  assert.deepEqual(pageErrors, []);
});

test("selected nearby share cancels instead of accepting when the page leaves before Done", { skip, timeout: 14000 }, async (t) => {
  const { page, button, calls, called, disclose, text, pageErrors } = await open(t);
  page.setDefaultTimeout(4000);
  await page.click('aside.sidebar button[aria-label^="Nearby"]');
  await disclose("Share a book instead");
  await page.select(".localswarm-book-offer select", "installed");
  await button(".localswarm-book-offer", "Share");
  await page.click("dialog[open] input[type=checkbox]");
  await button("dialog[open]", "Share book");
  await text("dialog[open] h2", "Share code");
  await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent("pagehide", { persisted: true })));
  await called("localswarm_cancel_seed_preparation");
  await page.waitForSelector("dialog[open]", { hidden: true });
  const [cancel] = await calls("localswarm_cancel_seed_preparation");
  assert.equal(cancel.args.preparationId, (await calls("localswarm_seed"))[0].args.preparationId);
  assert.equal((await calls("localswarm_acknowledge_seed_preparation")).length, 0);
  assert.ok(await page.evaluate(() => !document.body.textContent.includes("0123 4567")));
  assert.deepEqual(pageErrors, []);
});

test("selected nearby share drops the displayed code when its browser preparation lease vanishes", { skip, timeout: 18000 }, async (t) => {
  const { page, button, calls, change, disclose, text, pageErrors } = await open(t);
  page.setDefaultTimeout(4000);
  // Advance the page-owned renewal timer, not the storage/network fixtures.
  await page.evaluate(() => {
    const schedule = window.setTimeout.bind(window);
    window.setTimeout = (fn, ms, ...args) => schedule(fn, ms === 10_000 ? 100 : ms, ...args);
  });
  await page.click('aside.sidebar button[aria-label^="Nearby"]');
  await disclose("Share a book instead");
  await page.select(".localswarm-book-offer select", "installed");
  await button(".localswarm-book-offer", "Share");
  await page.click("dialog[open] input[type=checkbox]");
  await button("dialog[open]", "Share book");
  await text("dialog[open] h2", "Share code");
  await change((fixture) => { fixture.leaseLive = false; });
  await text("dialog[open] [role=alert]", "Choose the book again");
  assert.equal(await page.$(".localswarm-share-code"), null);
  const [seed] = await calls("localswarm_seed");
  assert.equal((await calls("localswarm_renew_seed_preparation")).at(-1).args.preparationId, seed.args.preparationId);
  await button("dialog[open]", "Close");
  assert.equal((await calls("localswarm_acknowledge_seed_preparation")).length, 0);
  assert.equal((await calls("localswarm_cancel_seed_preparation")).length, 0);
  assert.deepEqual(pageErrors, []);
});

test("guarded resume starts over without inheriting a declined or expired disk approval", { skip, timeout: 20000 }, async (t) => {
  const { page, button, calls, called, change, text, pageErrors } = await open(t);
  page.setDefaultTimeout(4000);
  await change((fixture) => {
    const warning = { acknowledgement: "old-approval", directory: "/fixture/downloads", availableBytes: 1024,
      remainingBytes: 512, projectedFreeBytes: 512, thresholdBytes: 2048 };
    fixture.jobs = [{ id: "paused-share", url: "localswarm://test", transport: "localswarm", requiresShareCode: true,
      admissionGeneration: 7, fileName: "example.zim", destination: "/fixture/downloads/example.zim", status: "paused",
      downloaded: 0, total: 512, speed: 0, error: "LOW_DISK_SPACE:" + JSON.stringify(warning) }];
    fixture.resumeWarning = "LOW_DISK_SPACE:" + JSON.stringify({ ...warning, acknowledgement: "fresh-approval" });
  });
  await page.click('aside.sidebar button[aria-label^="Downloads"]');
  await button("main", "Review low storage warning");
  const input = "dialog[open] input[type=password]";
  const modal = "dialog[open] form";
  const warningModal = "dialog[open]:has(.disk-space-message)";
  await page.type(input, "00000000");
  await button(modal, "Resume");
  await button(warningModal, "Cancel");
  assert.equal((await calls("resume_download")).length, 0);
  await page.type(input, "00000000");
  await button(modal, "Resume");
  await button(warningModal, "Continue");
  await text("dialog[open] [role=alert]", "storage confirmation has expired");
  assert.equal((await calls("resume_download")).length, 1);
  await page.type(input, "AB01-2345");
  await button(modal, "Start over and check free space");
  await text(warningModal, "Continue anyway?");
  const [old, fresh] = await calls("resume_download");
  assert.equal(old.args.diskSpaceAcknowledgement, "old-approval");
  assert.equal(old.matchesFixture, false);
  assert.equal("diskSpaceAcknowledgement" in fresh.args, false);
  assert.equal(fresh.matchesFixture, true);
  await button(warningModal, "Continue");
  await called("resume_download", 3);
  const approved = (await calls("resume_download"))[2];
  assert.equal(approved.args.diskSpaceAcknowledgement, "fresh-approval");
  assert.equal(approved.matchesFixture, true);
  assert.deepEqual(pageErrors, []);
});

test("selected nearby share authenticates once and never silently chooses an open sibling", { skip, timeout: 22000 }, async (t) => {
  const { page, button, calls, change, text, absent, pageErrors } = await open(t);
  page.setDefaultTimeout(4000);
  await change((fixture) => {
    const peer = { transport: "quic", swarmId: "test-swarm", peerId: "fixture-peer", host: "127.0.0.1",
      publisherName: "Unverified publisher", name: "Unverified book", totalBytes: 1024 };
    fixture.localswarm.discovery = true;
    fixture.localswarm.peers = [{ ...peer, id: "open-record", locked: false, port: 41000 },
      { ...peer, id: "locked-record", locked: true, port: 41001 }];
    fixture.rejectCode = true;
  });
  await page.click('aside.sidebar button[aria-label^="Nearby"]');
  await text(".localswarm-peer", "Protected share");
  await absent(".localswarm-peer", "Unverified");
  await button(".localswarm-peer", "Choose");
  await text("dialog[open] h2", "Protected share");
  await absent("dialog[open]", "Unverified");
  const input = "dialog[open] input[type=password]";
  const submit = "dialog[open] button[type=submit]";
  assert.ok(await page.$eval(input, (node) => node === document.activeElement && !!node.getAttribute("aria-describedby")));
  for (const invalid of ["", "- --", "abcde", "ab:cdef"]) {
    await page.$eval(input, (node) => node.select());
    await page.keyboard.press("Backspace");
    if (invalid) await page.type(input, invalid);
    assert.ok(await page.$eval(submit, (node) => node.disabled));
  }
  await page.$eval(input, (node) => node.select());
  await page.keyboard.press("Backspace");
  await page.type(input, "AB01-23 45");
  await button("dialog[open]", "Download");
  await text("dialog[open] [role=alert]", "Check the code and the sender");
  const [attempt] = await calls("localswarm_download");
  assert.equal(attempt.matchesFixture, true);
  assert.equal(attempt.args.admissionGeneration, 7);
  assert.equal(attempt.args.explicitOpenChoice, false);
  assert.equal(attempt.args.discoveryId, "locked-record");
  assert.equal((await calls("localswarm_inspect")).length, 0);
  assert.equal((await calls("localswarm_download")).length, 1);
  await button("dialog[open]", "Try without a code");
  await text("dialog[open] h2", "Example archive");
  const [openAttempt] = await calls("localswarm_inspect");
  assert.equal(openAttempt.args.discoveryId, "open-record");
  assert.equal(openAttempt.args.explicitOpenChoice, true);
  assert.equal(openAttempt.args.admissionGeneration, 7);
  assert.equal("matchesFixture" in openAttempt, false);
  assert.equal((await calls("localswarm_download")).length, 1);
  await button("dialog[open]", "Close");
  await change((fixture) => { fixture.rejectCode = false; fixture.alreadyInstalled = true; });
  await button(".localswarm-peer", "Choose");
  await page.type(input, "ab012345");
  await button("dialog[open]", "Download");
  await text("dialog[open] h2", "Example archive");
  assert.equal((await calls("localswarm_inspect")).length, 1);
  assert.equal((await calls("localswarm_download")).length, 2);
  await button("dialog[open]", "Close");
  await change((fixture) => { fixture.alreadyInstalled = false; });
  await button(".localswarm-peer", "Choose");
  await page.type(input, "ab012345");
  await button("dialog[open]", "Download");
  await text("h1", "Downloads");
  assert.equal((await calls("localswarm_inspect")).length, 1);
  assert.equal((await calls("localswarm_download")).length, 3);
  assert.deepEqual(pageErrors, []);
});

test("selected nearby share retires reused records and offers every open session only by explicit choice", { skip, timeout: 14000 }, async (t) => {
  const { page, button, calls, change, text, absent, pageErrors } = await open(t);
  page.setDefaultTimeout(4000);
  await change((fixture) => {
    const peer = { transport: "quic", swarmId: "same-swarm", peerId: "sender", name: "Unverified title", publisherName: "Unverified sender", totalBytes: 100, host: "127.0.0.1" };
    fixture.localswarm.discovery = true;
    fixture.localswarm.peers = [{ ...peer, id: "locked", locked: true, port: 41001 },
      { ...peer, id: "open-a", locked: false, port: 41002 }, { ...peer, id: "open-b", locked: false, port: 41003 }];
    fixture.missingArchive = true;
    fixture.unavailableRecord = "open-a";
  });
  await page.click('aside.sidebar button[aria-label^="Nearby"]');
  await button(".localswarm-peer", "Choose");
  await page.type("dialog[open] input[type=password]", "12345678");
  await change((fixture) => { fixture.localswarm.admissionGeneration++; });
  await text(".localswarm [role=alert]", "Choose the sender again");
  assert.equal(await page.$("dialog[open]"), null);
  assert.equal((await calls("localswarm_download")).length, 0);
  await button(".localswarm-peer", "Choose");
  assert.ok(await page.$eval("dialog[open] input[type=password]", (node) => !node.value));
  await button("dialog[open]", "Try without a code");
  await absent("dialog[open]", "Unverified");
  assert.equal((await calls("localswarm_inspect")).length, 0);
  await button("dialog[open]", "Open session 1");
  await text("dialog[open] [role=alert]", "unavailable");
  await button("dialog[open]", "Open session 2");
  await text("h1", "Downloads");
  const inspections = await calls("localswarm_inspect");
  const downloads = await calls("localswarm_download");
  assert.deepEqual(inspections.map(({ args }) => args.discoveryId), ["open-a", "open-b"]);
  assert.deepEqual(downloads.map(({ args }) => args.discoveryId), ["open-b"]);
  assert.ok([...inspections, ...downloads].every(({ args, matchesFixture }) =>
    args.explicitOpenChoice === true && args.admissionGeneration === 8 && matchesFixture === undefined));
  assert.deepEqual(pageErrors, []);
});

test("selected nearby share never treats an ordinary open selection as consent to a new mixed group", { skip, timeout: 12000 }, async (t) => {
  const { page, button, calls, change, text, pageErrors } = await open(t);
  page.setDefaultTimeout(4000);
  await change((fixture) => {
    fixture.localswarm.discovery = true;
    fixture.localswarm.peers = [{ transport: "quic", swarmId: "mixed-late", peerId: "sender", id: "open-only",
      host: "127.0.0.1", port: 41001, name: "Initially open", locked: false, totalBytes: 100 }];
    fixture.learnLockedOnInspect = true;
  });
  await page.click('aside.sidebar button[aria-label^="Nearby"]');
  await button(".localswarm-peer", "Choose");
  await text(".localswarm-peer", "Protected share");
  assert.equal((await calls("localswarm_inspect"))[0].args.explicitOpenChoice, false);
  assert.equal((await calls("localswarm_download")).length, 0);
  await button(".localswarm-peer", "Choose");
  await text("dialog[open] h2", "Protected share");
  assert.ok(await page.$eval("dialog[open] input[type=password]", (node) => !node.value));
  assert.equal((await calls("localswarm_inspect")).length, 1);
  assert.deepEqual(pageErrors, []);
});

test("web sharing shows the addresses the device has now, not the ones at start", { skip, timeout: 90000 }, async (t) => {
  const sharing = { running: true, scope: "library", sessionId: "session", locked: false,
    url: "http://192.168.1.50:8080/nearby/session", urls: ["http://192.168.1.50:8080/nearby/session"], port: 8080,
    binding: { mode: "interface", address: "192.168.1.50" }, bindings: ["192.168.1.50:8080"], books: [],
    token: "secret", bookIds: [], catalogUrl: "http://192.168.1.50:8080/secret/catalog/v2/root.xml",
    catalogUrls: ["http://192.168.1.50:8080/secret/catalog/v2/root.xml"], libraryCount: 1, addressLost: false };
  const { page, pageErrors, text, absent, disclose, called, change } = await open(t, { sharing });
  const lost = "This device is no longer connected at the address this share uses";
  await settings(page);
  await disclose("Web sharing (browsers and OPDS)");
  await text(".sharing-controls .badge", "Sharing is on");
  await disclose("Manual connection details");
  await text(".sharing-address code", "http://192.168.1.50:8080/nearby/session");
  await called("sharing_status");
  await absent(".sharing-controls [role=alert]", lost);

  // The laptop changes Wi-Fi: the bound address is gone.
  await change((fixture) => { fixture.sharing = { ...fixture.sharing, addressLost: true }; });
  await text(".sharing-controls [role=alert]", lost);
  await text(".sharing-controls [role=alert]", "stop web sharing and enable it again");
  // It comes back (same lease): the warning goes away by itself.
  await change((fixture) => { fixture.sharing = { ...fixture.sharing, addressLost: false }; });
  await page.waitForFunction((value) => ![...document.querySelectorAll(".sharing-controls [role=alert]")]
    .some((node) => node.textContent.includes(value)), {}, lost);

  // A share on all interfaces follows the device's new address.
  await change((fixture) => {
    fixture.sharing = { ...fixture.sharing, binding: { mode: "ipv4All" }, addressLost: undefined,
      url: "http://10.0.0.7:8080/nearby/session", urls: ["http://10.0.0.7:8080/nearby/session", "http://127.0.0.1:8080/nearby/session"],
      catalogUrl: "http://10.0.0.7:8080/secret/catalog/v2/root.xml" };
  });
  await text(".sharing-address code", "http://10.0.0.7:8080/nearby/session");
  await text(".sharing-address code", "http://10.0.0.7:8080/secret/catalog/v2/root.xml");
  await absent(".sharing-address code", "192.168.1.50");
  assert.deepEqual(await page.$$eval(".sharing-qr select option", (nodes) => nodes.map((node) => node.value)),
    ["http://10.0.0.7:8080/nearby/session", "http://127.0.0.1:8080/nearby/session"]);

  // The device loses every network: the share still runs, for this device only.
  const local = "only this device can open the links below";
  await absent(".sharing-controls [role=alert]", local);
  await change((fixture) => {
    fixture.sharing = { ...fixture.sharing, localOnly: true, url: "http://127.0.0.1:8080/nearby/session",
      urls: ["http://127.0.0.1:8080/nearby/session"], catalogUrl: "http://127.0.0.1:8080/secret/catalog/v2/root.xml" };
  });
  await text(".sharing-controls [role=alert]", local);
  await absent(".sharing-controls [role=alert]", lost);
  await change((fixture) => { fixture.sharing = { ...fixture.sharing, localOnly: false }; });
  await page.waitForFunction((value) => ![...document.querySelectorAll(".sharing-controls [role=alert]")]
    .some((node) => node.textContent.includes(value)), {}, local);

  // One poll chain: the page becoming visible while a request is in flight
  // must not start a second chain beside the one that request continues.
  await change((fixture) => { fixture.sharingDelay = 1500; });
  const settled = await page.evaluate(() => window.calls.filter((call) => call.command === "sharing_status").length);
  await called("sharing_status", settled + 1);
  await page.evaluate(() => { for (let n = 0; n < 6; n++) document.dispatchEvent(new Event("visibilitychange")); });
  await new Promise((resolve) => setTimeout(resolve, 400));
  assert.equal(await page.evaluate(() => window.calls.filter((call) => call.command === "sharing_status").length), settled + 1);
  await change((fixture) => { fixture.sharingDelay = 0; });
  assert.deepEqual(pageErrors, []);
});

test("Nearby says when Bluetooth or sharing stopped, and closing a pending join abandons it", { skip, timeout: 90000 }, async (t) => {
  const { page, pageErrors, text, absent, button, calls, called, change } = await open(t);
  const nearby = { supported: true, nativeReady: true, discovery: true,
    consumer: { owner: "finder-owner", peerId: null, phase: "discovering", error: null }, publisher: null, error: null };
  const sender = { id: "bluetooth-sender", peerId: "bluetooth-sender", transport: "quic-library", discovery: "bluetooth",
    publisherName: "Sender phone" };
  await change(`(fixture) => { fixture.localswarm = { discovery: true, peers: [], seeds: [], error: null,
    librarySharing: { running: true, sessionId: "s", publisherName: "This phone", libraryCount: 1, uploaded: 0, peerCount: 0, error: null },
    nearby: { ...${JSON.stringify(nearby)}, discovery: false,
      publisher: { owner: "share-owner", peerId: null, phase: "failed", error: "BLE_POWERED_OFF" }, error: "BLE_POWERED_OFF" } }; }`);
  await page.click('aside.sidebar button[aria-label^="Nearby"]');
  await text("main h1", "Nearby");

  // Bluetooth is off: both halves say so, and say what still works.
  await text(".localswarm-share-card [role=alert]", "Devices on other Wi-Fi networks cannot find this share over Bluetooth");
  await text(".localswarm-share-card [role=alert]", "stop sharing and choose Share all");
  await text(".localswarm-receive [role=alert]", "Finding devices over Bluetooth stopped");
  const before = (await calls("localswarm_discovery")).length;
  await button(".localswarm-receive", "Try Bluetooth again");
  await called("localswarm_discovery", before + 1);
  assert.deepEqual((await calls("localswarm_discovery")).at(-1).args.enabled, true);

  // "Share all" ended by itself: the card says why and what to do.
  const reason = "Nearby sharing stopped because an archive in your library changed or the connection ended. Choose Share all to start again.";
  await change(`(fixture) => { fixture.localswarm = { discovery: true, peers: [${JSON.stringify(sender)}], seeds: [], error: null,
    librarySharing: { running: false, libraryCount: 0, uploaded: 0, peerCount: 0, error: ${JSON.stringify(reason)} },
    nearby: ${JSON.stringify(nearby)} }; }`);
  await text(".localswarm-share-card [role=alert]", reason);
  await text(".localswarm-share-card h2", "Share your library");
  await absent(".localswarm [role=alert]", "over Bluetooth");

  // Choose the Bluetooth sender, then close while it is still being joined.
  await button(".localswarm-peer", "Choose");
  await called("shared_library_browse");
  await text("dialog[open] [role=status]", "Connecting to the sender");
  assert.equal((await calls("nearby_stop")).length, 0);
  const finding = (await calls("localswarm_discovery")).length;
  await button("dialog[open] .modal-actions", "Close");
  await called("nearby_stop");
  assert.deepEqual((await calls("nearby_stop"))[0].args.owner, "finder-owner");
  assert.deepEqual((await calls("nearby_stop"))[0].args.pendingOnly, true);
  // Abandoning the connection must not leave Bluetooth finding off.
  await called("localswarm_discovery", finding + 1);
  assert.deepEqual((await calls("localswarm_discovery")).at(-1).args.enabled, true);
  await page.waitForFunction(() => !document.querySelector("dialog[open]"));

  // A list that loaded keeps its connection when the dialog closes.
  await page.evaluate(() => { window.fixture.browse = null; });
  await button(".localswarm-peer", "Choose");
  await page.waitForFunction(() => typeof window.fixture.browse === "function");
  await page.evaluate(() => window.fixture.browse({ receiptId: "receipt", sessionId: "s", name: "Sender phone",
    books: [{ id: "offered", title: "Offered archive", fileName: "offered.zim", size: 10, downloadIdentity: "kiwix-library://public/s/p/offered" }] }));
  await text("dialog[open]", "Offered archive");
  await button("dialog[open] .modal-actions", "Close");
  await page.waitForFunction(() => !document.querySelector("dialog[open]"));
  await new Promise((resolve) => setTimeout(resolve, 500));
  assert.equal((await calls("nearby_stop")).length, 1);
  assert.deepEqual(pageErrors, []);
});

test("a pairing invitation that ends by itself is explained; cancelling it is not", { skip, timeout: 90000 }, async (t) => {
  const { page, pageErrors, text, absent, button, disclose, called, change } = await open(t);
  const ended = "The invitation is no longer active. Create a new invitation to connect your other device.";
  await settings(page);
  await disclose("Connect my devices");
  await button(".private-reading-sync", "Create private invitation");
  await text(".private-reading-sync [role=status]", "Waiting for your other device");
  await absent(".private-reading-sync [role=alert]", ended);

  // The device retires the session (a phone does when the app is hidden).
  const polled = (await page.evaluate(() => window.calls.filter((call) => call.command === "private_sync_status").length));
  await change((fixture) => { fixture.privateSync = { ...fixture.privateSync, session: null }; });
  await called("private_sync_status", polled + 1);
  await text(".private-reading-sync [role=alert]", ended);
  await text(".private-reading-sync button", "Create private invitation");

  // The person's own Cancel is not an unexplained loss.
  await button(".private-reading-sync", "Create private invitation");
  await text(".private-reading-sync [role=status]", "Waiting for your other device");
  await absent(".private-reading-sync [role=alert]", ended);
  await button(".private-reading-sync", "Cancel connection");
  await text(".private-reading-sync button", "Create private invitation");
  const after = (await page.evaluate(() => window.calls.filter((call) => call.command === "private_sync_status").length));
  await called("private_sync_status", after + 2);
  await absent(".private-reading-sync [role=alert]", ended);
  assert.deepEqual(pageErrors, []);
});
