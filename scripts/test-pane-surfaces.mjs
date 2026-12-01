import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import puppeteer from "puppeteer-core";
import { createServer } from "vite";

// Real-DOM checks of the Library, Discover, Maps and Downloads panes, run
// against the development bundle so React StrictMode replays every effect.
// Same harness as test-frontend-surfaces.mjs: a disposable browser profile and
// a service fixture; nothing leaves the test origin.
const skip = !process.env.KIWIX_TEST_CHROME && !process.env.CI && "set KIWIX_TEST_CHROME to a Chromium executable";

// Installed before any page script. Tests change `window.results`,
// `window.failures` and `window.delays` to steer the service.
function fixture() {
  if (window !== top) return;
  const filters = { languages: [], categories: [], content: [] };
  const metadata = {
    id: "fixture-archive", title: "Example archive", description: "An offline archive", language: "eng",
    creator: "Fixture", publisher: "Fixture", date: "2026-01-01", name: "example_eng",
    tags: ["_category:wikipedia", "Reference"],
    size: 1024, articleCount: 1, mediaCount: 0, hasFulltextIndex: true, hasTitleIndex: true, mainPath: "Example",
  };
  const installed = { ...metadata, id: "installed", title: "Installed archive", name: "installed_eng",
    installationId: "fixture-installation", path: "/fixture/installed.zim", addedAt: "2026-01-01",
    available: true, managed: true };
  const snapshot = {
    activeSurface: "library", activeTab: null, books: [installed],
    bookmarks: [], history: [], recentSearches: [], tabs: [], launchLocations: [], referenceTransitions: [],
    privacyGeneration: 1, privacyPolicyGeneration: 1, referenceRevision: 0,
    notifications: { available: false }, sharing: { running: false, books: [], bookIds: [] },
    settings: {
      restoreSession: true, locale: "en", theme: "system", privateMode: false, readOnly: false,
      catalogUrl: "https://catalog.fixture.invalid/entries", opdsSources: [], catalogFiltersCustomized: true,
      catalogFilters: filters, libraryFilters: filters, monitorDirectories: [], pinnedBookIds: [], bookZoom: {},
      sharingName: "", sharingBookIds: [], speechPreferences: {}, readerTheme: "original", fontSize: 18, zoom: 1,
      downloadDirectory: "/fixture/downloads", trashDeletedFiles: false, showSearchSnippets: true,
    },
  };
  // Enough cards that the last one is far below the top of the scrolled page.
  const entries = Array.from({ length: 40 }, (_, index) => ({
    ...metadata, id: `entry-${index}`, title: `Entry ${index}`, name: `entry_${index}`,
    url: `https://archive.fixture.invalid/entry_${index}.zim`, thumbnailUrl: null,
  }));
  const regions = Array.from({ length: 40 }, (_, index) => ({
    id: `area-${String(index).padStart(2, "0")}`, title: `Area ${String(index).padStart(2, "0")}`,
    base: { file: "base", size: 10, download: "" },
    menu: [{ lang: "en", label: "English", name: `map_${index}`, recipe: "map", size: 20, downloadBytes: 10, md5: "fixture" }],
  }));
  window.results = {
    snapshot,
    catalog: { entries, next: null, total: entries.length },
    catalog_facets: { languages: [], categories: [] },
    map_catalog: { format: "fixture", regions },
    map_status: null, downloads: [],
    integrity_status: { job: { running: false, phase: "idle", bookId: null, completed: 0, total: 0,
      bytesChecked: 0, totalBytes: 0, targets: [], results: [] }, books: [] }, edition_status: { intents: [], transactions: [] },
    search_session: { sessionId: "fixture-session" }, search_owner: { ownerId: "fixture-owner" },
    suggest: { suggestions: [], hasMore: false, nextToken: null, errors: [] },
    search: { hits: [], total: 0, hasMore: false, errors: [], spellingStatus: [],
      corrections: [{ originalQuery: "animl", correctedQuery: "animal" }] },
  };
  window.failures = {};
  window.delays = {};
  window.calls = [];
  const original = window.fetch.bind(window);
  window.fetch = async (url, options) => {
    const target = new URL(url, location.href);
    if (target.origin !== location.origin) throw new Error("Unexpected external request");
    if (target.pathname !== "/api") return original(url, options);
    const { command, args } = JSON.parse(options.body);
    window.calls.push({ command, args });
    if (window.delays[command]) await new Promise((resolve) => setTimeout(resolve, window.delays[command]));
    if (window.failures[command]) return Response.json({ error: window.failures[command] }, { status: 400 });
    const result = window.results[command];
    return Response.json({ result: typeof result === "function" ? await result(args) : result ?? null });
  };
}

async function open(t, { article = false } = {}) {
  assert.ok(process.env.KIWIX_TEST_CHROME, "CI must set KIWIX_TEST_CHROME to a Chromium executable; this browser test may not be skipped");
  const server = await createServer({ server: { host: "127.0.0.1", port: 0, strictPort: true }, logLevel: "silent" });
  await server.listen();
  t.after(() => server.close());
  const browser = await puppeteer.launch({ executablePath: process.env.KIWIX_TEST_CHROME, headless: true });
  t.after(() => browser.close());
  const page = await browser.newPage();
  const origin = `http://127.0.0.1:${server.httpServer.address().port}`;
  // A distinct origin on the same loopback host; every fixture response below
  // is intercepted, never sent to an external archive or a live service.
  const archive = `http://127.0.0.1:${server.httpServer.address().port === 18123 ? 18124 : 18123}`;
  const resources = new Map();
  let servedRestricted = false;
  if (article) {
    await page.exposeFunction("fixtureServeRestricted", (restricted) => { servedRestricted = restricted; });
    for (const file of ["storage-bridge.js", "reader-bridge.js"])
      resources.set("/" + file, await readFile(new URL("../src/" + file, import.meta.url), "utf8"));
    resources.set("/book/Example", `<!doctype html><meta charset="utf-8"><title>Example</title>
      <script nonce="trusted-bridge">window.__kiwixStorageBootstrap={parentOrigin:${JSON.stringify(origin)},privacyGeneration:1}</script>
      <script nonce="trusted-bridge" src="/storage-bridge.js"></script><script nonce="trusted-bridge" src="/reader-bridge.js" data-parent-origin="${origin}"></script>
      <script>document.documentElement.dataset.archiveScript="ran"</script>
      <h1>Example</h1><a href="#section">Jump to section</a><p style="height:1500px">First part.</p>
      <h2 id="section">Section</h2><p style="height:3500px">Second part.</p>`);
    resources.set(`/.kiwix/${"a".repeat(32)}/retire.html`, `<!doctype html><script>
      parent.postMessage({type:"kiwix-storage-retired",id:new URLSearchParams(location.search).get("retire"),
        proof:"${"b".repeat(32)}"},${JSON.stringify(origin)})</script>`);
  }
  await page.setViewport({ width: 1280, height: 900 });
  await page.setRequestInterception(true);
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (url.origin === origin || url.protocol === "data:") void request.continue();
    else if (url.origin === archive && resources.has(url.pathname)) void request.respond({
      contentType: url.pathname.endsWith(".js") ? "application/javascript" : "text/html",
      headers: servedRestricted && url.pathname === "/book/Example"
        ? { "Content-Security-Policy": "script-src 'nonce-trusted-bridge'" } : {},
      body: resources.get(url.pathname),
    });
    else void request.abort();
  });
  const pageErrors = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  await page.evaluateOnNewDocument(fixture);
  page.setDefaultTimeout(45000);
  await page.goto(origin + "/#token=fixture", { waitUntil: "domcontentloaded", timeout: 120000 });
  await page.waitForFunction(() => window.__KIWIX_BOOT_STATE__?.ready, { timeout: 120000 });
  // Every wait is on a condition; the limit only bounds a real defect.
  const until = (check, ...args) => page.waitForFunction(check, { timeout: 45000 }, ...args);
  const button = async (scope, text) => {
    const handle = await until((sel, value) => [...document.querySelectorAll(`${sel} button`)]
      .find((node) => !node.disabled && node.getClientRects().length && node.textContent.trim() === value), scope, text);
    await handle.asElement().click();
    await handle.dispose();
  };
  const pane = async (label, title) => {
    await page.click(`aside.sidebar button[aria-label^="${label}"]`);
    await until((value) => document.querySelector("main h1")?.textContent.includes(value), title);
  };
  const calls = (command) => page.evaluate((name) => window.calls.filter((call) => call.command === name), command);
  return { page, pageErrors, until, button, pane, calls, archive };
}

// How many painted surfaces carry this text, and whether a top-layer alert does.
const painted = (text) => ({
  copies: [...document.querySelectorAll("[role=alert], [role=alertdialog], .global-error")]
    .filter((node) => node.getClientRects().length && node.textContent.includes(text) &&
      !node.parentElement?.closest("[role=alert], [role=alertdialog], .global-error")).length,
  alertDialog: !!document.querySelector("dialog[role=alertdialog][open]"),
});
// The band holds the text and is inside the viewport.
const bandVisible = (text) => {
  const band = document.querySelector(".global-error");
  if (!band || !band.textContent.includes(text)) return false;
  const rect = band.getBoundingClientRect();
  return rect.bottom > 0 && rect.top < window.innerHeight && rect.height > 0;
};

test("a card failure far down Discover or Maps is shown where it can be seen", { skip, timeout: 240000 }, async (t) => {
  const { page, pageErrors, until, button, pane, calls } = await open(t);
  await page.evaluate(() => {
    window.failures.start_download = "Fixture download rejected";
    window.failures.map_prepare = "Fixture preparation rejected";
  });
  await pane("Discover", "Discover");
  await until(() => document.querySelectorAll(".catalog-card").length === 40);
  await page.evaluate(() => document.getElementById("main-content").scrollTo(0, 1e6));
  await until(() => document.getElementById("main-content").scrollTop > 500);
  await page.click('button[aria-label="Download Entry 39"]');
  await until(bandVisible, "Fixture download rejected");
  assert.equal((await calls("start_download")).length, 1);
  assert.deepEqual(await page.evaluate(painted, "Fixture download rejected"), { copies: 1, alertDialog: false });
  assert.ok(await page.evaluate(() => document.getElementById("main-content").scrollTop > 500), "the page was not scrolled for it");
  await page.click('.global-error button[aria-label="Dismiss error"]');
  await until(() => !document.querySelector(".global-error"));

  await pane("Maps", "Maps");
  await until(() => document.querySelectorAll(".map-card").length === 40);
  await page.evaluate(() => document.getElementById("main-content").scrollTo(0, 1e6));
  await until(() => document.getElementById("main-content").scrollTop > 500);
  const last = await until(() => [...document.querySelectorAll(".map-card")].at(-1)
    ?.querySelector(".map-card-controls button:not(.map-language-button):not(:disabled)"));
  await last.asElement().click();
  await until(bandVisible, "Fixture preparation rejected");
  assert.deepEqual(await page.evaluate(painted, "Fixture preparation rejected"), { copies: 1, alertDialog: false });
  await page.click('.global-error button[aria-label="Dismiss error"]');
  await until(() => !document.querySelector(".global-error"));
  // A card's failure that arrives while another area's dialog is open is not
  // painted as that area's: it goes to the alert above the dialog.
  await page.evaluate(() => {
    delete window.failures.map_prepare;
    window.results.map_prepare = (args) => ({ regionId: args.regionId, language: args.language,
      name: "map_39", md5: "fixture", installed: null, token: "decision" });
    window.failures.map_start = "Fixture area 39 rejected";
    window.delays.map_start = 1500;
  });
  await last.asElement().click();
  await until(() => window.calls.some((call) => call.command === "map_start"));
  await page.evaluate(() => [...document.querySelectorAll(".map-card h3 button")].find((node) => node.textContent === "Area 00").click());
  await until(() => document.querySelector("dialog[open]")?.textContent.includes("Map language"));
  await until(() => document.querySelector("dialog[role=alertdialog][open]")?.textContent.includes("Fixture area 39 rejected"));
  assert.deepEqual(await page.evaluate(painted, "Fixture area 39 rejected"), { copies: 1, alertDialog: true });
  await button("dialog[role=alertdialog][open]", "Dismiss");
  await until(() => !document.querySelector("dialog[role=alertdialog][open]"));
  await page.keyboard.press("Escape");
  await until(() => !document.querySelector("dialog[open]"));
  await page.evaluate(() => { window.delays.map_start = 0; });

  // Delete can keep a file it cannot prove is its own: the job stays listed.
  const job = {
    id: "map-job", regionId: "area-00", language: "en", status: "paused", written: 5, total: 20,
    incoming: 0, incomingTotal: 0, speed: 0, resumable: true, canRemoveFromList: false, error: null, path: null,
  };
  const kept = "/fixture/maps/.streetzim-map.part";
  await page.evaluate((value) => { window.results.map_status = value; }, job);
  await pane("Library", "Library");
  await pane("Maps", "Maps");
  await until(() => document.querySelector(".map-job"));
  await page.evaluate((value, path) => {
    window.results.map_delete_download = () => {
      window.results.map_status = { ...value, status: "cancelled", resumable: false, recoveryPaths: [path],
        error: "Some earlier map downloads could not be cleaned up. The files were kept here: " + path };
      return null;
    };
  }, job, kept);
  const remove = await until(() => [...document.querySelectorAll(".map-job button")]
    .find((node) => node.textContent.trim() === "Delete download" && !node.disabled));
  await remove.asElement().click();
  await until(() => document.querySelector("dialog[open] .download-cleanup-actions"));
  // A trusted click: the dialog ignores synthetic activation.
  await button("dialog[open] .download-cleanup-actions", "Delete download and files");
  await until(() => !document.querySelector("dialog[open]"));
  const dismiss = await until(() => [...document.querySelectorAll(".map-job .map-recovery button")]
    .find((node) => node.textContent.trim() === "Dismiss (keeps the file)" && !node.disabled));
  assert.equal(await dismiss.evaluate((node) => node.getAttribute("aria-describedby")
    .split(" ").map((id) => document.getElementById(id).textContent).join(" ").includes(".streetzim-map.part")), true);
  assert.equal((await calls("map_delete_download")).length, 1);
  await page.evaluate(() => { window.results.map_status = { ...window.results.map_status, recoveryPaths: undefined }; });
  await dismiss.asElement().click();
  await until(() => !document.querySelector(".map-recovery"));
  assert.deepEqual((await calls("map_forget_recovery")).map((call) => call.args), [{ path: kept, privacyGeneration: 1 }]);
  assert.deepEqual(pageErrors, []);
});

test("Library removal, search and spelling suggestions each have one visible outcome", { skip, timeout: 240000 }, async (t) => {
  const { page, pageErrors, until, button, calls } = await open(t);
  await until(() => document.querySelector(".book-card"));
  await page.evaluate(() => { window.failures.remove_book = "Fixture removal refused"; });
  await page.click('button[aria-label="Details and actions for Installed archive"]');
  await button("dialog[open] .archive-detail-actions", "Remove from library");
  await until(() => document.querySelector("dialog[open] .archive-removal-actions"));
  await button("dialog[open] .archive-removal-actions", "Remove from library");
  await until((text) => document.querySelector("dialog[open]")?.textContent.includes(text), "Fixture removal refused");
  // A second owner would be painted in the same commit as the inline copy.
  assert.deepEqual(await page.evaluate(painted, "Fixture removal refused"), { copies: 1, alertDialog: false });
  await button("dialog[open] .archive-removal-actions", "Cancel");
  await until(() => document.querySelector("dialog[open]")?.textContent.includes("Read archive"));
  await page.keyboard.press("Escape");
  await until(() => !document.querySelector("dialog[open]"));

  // Enter right after typing: the suggestion debounce must not cancel the search.
  await page.evaluate(() => { window.delays.search = 600; });
  await page.click(".search-archives > summary");
  await until(() => document.querySelector('input[aria-label="Include Installed archive in search"]'));
  await page.click('input[aria-label="Include Installed archive in search"]');
  await page.click('input[aria-label="Search articles"]');
  await page.keyboard.type("animl");
  await page.keyboard.press("Enter");
  await until(() => [...document.querySelectorAll(".search-archives p")].some((node) => node.textContent === "No matching articles found."));
  const afterSearch = await page.evaluate(() => {
    const first = window.calls.findIndex((call) => call.command === "search");
    return window.calls.slice(first + 1).map((call) => call.command).filter((command) => ["suggest", "cancel_search"].includes(command));
  });
  assert.deepEqual(afterSearch, []);
  assert.equal(await page.evaluate(() => document.querySelector(".global-error, dialog[role=alertdialog][open]")?.textContent ?? null), null);
  assert.equal((await calls("search"))[0].args.query, "animl");
  // A spelling correction for a search with no results.
  await button(".search-archives", "Search instead for “animal”");
  await until(() => window.calls.filter((call) => call.command === "search").length === 2);
  assert.equal((await calls("search"))[1].args.query, "animal");
  assert.equal(await page.$eval('input[aria-label="Search articles"]', (node) => node.value), "animal");
  // The pressed correction is replaced by the new results; focus stays on the query.
  assert.equal(await page.evaluate(() => document.activeElement?.getAttribute("aria-label")), "Search articles");
  assert.deepEqual(pageErrors, []);
});

test("reader submission consumes the typing timer and Cancel does not restart it", { skip }, async (t) => {
  const { page, pageErrors, until, button, calls } = await open(t);
  await page.evaluate(() => { window.delays.search = 650; });
  await page.click(".new-tab");
  const input = ".rw-search-form input";
  await page.waitForSelector(input);
  await page.type(input, "first");
  await page.keyboard.press("Enter");
  await until(() => document.querySelector(".rw-search-content [role=status]")?.textContent === "No results");
  assert.deepEqual((await calls("search")).map((call) => call.args.query), ["first"]);
  assert.equal((await calls("cancel_search")).length, 0);
  await page.click(input, { count: 3 });
  await page.keyboard.type("second");
  assert.equal(await page.$eval(input, (node) => node.value), "second");
  await page.keyboard.press("Enter");
  await until(() => window.calls.some((call) => call.command === "search" && call.args.query === "second"));
  await button(".rw-search-form", "Cancel");
  // Wait beyond both the cancelled request and debounce; neither may restart
  // the query or paint results. Subsequent typing still works without Enter.
  await new Promise((resolve) => setTimeout(resolve, 700));
  const searches = await calls("search");
  assert.deepEqual(searches.map((call) => call.args.query), ["first", "second"]);
  assert.deepEqual((await calls("cancel_search")).map((call) => call.args.requestId), [searches[1].args.requestId]);
  assert.equal(await page.$eval(".rw-search-form button[type=submit]", (node) => node.textContent), "Search");
  await page.type(input, "s");
  await until(() => window.calls.some((call) => call.command === "search" && call.args.query === "seconds"));
  assert.deepEqual(pageErrors, []);
});

async function openReader(t) {
  const { page, pageErrors, until, archive } = await open(t, { article: true });
  await page.evaluate((origin) => {
    let policy = false;
    window.results.open_article = async ({ bookId, path = "Example", restricted }) => {
      if (restricted !== undefined) policy = restricted;
      await window.fixtureServeRestricted(policy);
      return { bookId, title: "Example", path, origin, baseUrl: origin + "/book/",
        url: origin + "/book/" + path, mime: "text/html", restricted: policy,
        retirementUrl: `${origin}/.kiwix/${"a".repeat(32)}/retire.html`, retirementProof: "b".repeat(32) };
    };
    window.results.sensor_activate = { camera: "notAsked", location: "notAsked", nativeLocation: false };
    window.results.set_reader_restricted = async ({ restricted }) => {
      if (window.holdPolicy) await new Promise((resolve) => { window.finishPolicy = resolve; });
      policy = restricted;
      return { restricted };
    };
  }, archive);
  const openBook = async () => {
    await page.click(".new-tab");
    await page.waitForSelector(".rw-book-card");
    await page.click(".rw-book-card");
    await page.waitForSelector(".rw-archive-frame:not(.is-pending)");
    return (await page.$(".rw-archive-frame")).contentFrame();
  };
  const holdLeave = async () => {
    await page.evaluate(() => { window.holdPolicy = true; });
    await page.click(".rw-restricted button");
    await until(() => typeof window.finishPolicy === "function");
  };
  return { page, pageErrors, until, openBook, holdLeave };
}

test("reader restriction restores published scroll and cannot retire a replacement tab", { skip }, async (t) => {
  const { page, pageErrors, until, openBook, holdLeave } = await openReader(t);
  const first = await openBook();
  await first.evaluate(() => scrollTo(0, 640));
  await until(() => window.calls.some(({ command, args }) =>
    command === "save_session" && args.tabs.some((tab) => tab.scroll === 640)));
  await page.click('button[aria-label="Open in restricted mode"]');
  await page.waitForSelector(".rw-restricted");
  await page.waitForSelector(".rw-archive-frame:not(.is-pending)");
  const fresh = await (await page.$(".rw-archive-frame")).contentFrame();
  assert.notEqual(fresh, first);
  await fresh.waitForFunction(() => scrollY === 640);

  await holdLeave();
  const replacement = await openBook();
  let retirements = 0;
  page.on("request", (request) => { if (new URL(request.url()).pathname.endsWith("/retire.html")) retirements++; });
  await page.evaluate(async () => {
    window.finishPolicy();
    await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  });
  assert.equal(retirements, 0);
  assert.equal(await replacement.$eval("h1", (node) => node.textContent), "Example");
  assert.deepEqual(pageErrors, []);
});

test("leaving restricted mode after a fragment jump reopens the visible section unrestricted", { skip }, async (t) => {
  const { page, pageErrors, until, openBook, holdLeave } = await openReader(t);
  await openBook();
  await page.click('button[aria-label="Open in restricted mode"]');
  await page.waitForSelector(".rw-restricted");
  await page.waitForSelector(".rw-archive-frame:not(.is-pending)");
  const restricted = await (await page.$(".rw-archive-frame")).contentFrame();
  assert.equal(await restricted.evaluate(() => document.documentElement.dataset.archiveScript), undefined);
  await holdLeave();
  await restricted.click('a[href="#section"]');
  await until(() => window.calls.some(({ command, args }) => command === "save_session" &&
    args.tabs.some((tab) => tab.path === "Example#section" && tab.restricted)));
  assert.equal(await (await page.$(".rw-archive-frame")).contentFrame(), restricted, "the fragment did not replace the document");
  await page.evaluate(() => window.finishPolicy());
  await until(() => !document.querySelector(".rw-restricted") &&
    !!document.querySelector('button[aria-label="Open in restricted mode"]:not(:disabled)'));
  const fresh = await (await page.$(".rw-archive-frame")).contentFrame();
  assert.notEqual(fresh, restricted);
  assert.equal(await fresh.evaluate(() => document.documentElement.dataset.archiveScript), "ran");
  await fresh.waitForFunction(() => {
    const heading = document.querySelector(":target");
    return location.hash === "#section" && heading?.id === "section" &&
      heading.getBoundingClientRect().bottom > 0 && heading.getBoundingClientRect().top < innerHeight;
  });
  assert.deepEqual(pageErrors, []);
});

test("Downloads shows kept progress, retained originals and one owner per failure", { skip, timeout: 240000 }, async (t) => {
  const { page, pageErrors, until, button, pane, calls } = await open(t);
  const original = { id: "original", title: "Old edition", name: "old_eng", installationId: "old-installation",
    path: "/fixture/old_eng_2025-01.zimaa", date: "2025-01-01", tags: [], sourceReference: null };
  const transaction = { id: "transaction-1", intentId: "intent", original, revision: 1,
    replacement: { id: "installed", installationId: "fixture-installation", title: "Installed archive", date: "2026-01-01" },
    rolledBackInstallationId: null, rollbackBook: null, originalDiscarded: false };
  await page.evaluate((value) => {
    window.results.downloads = [{
      id: "interrupted", fileName: "big.zim", status: "paused", transport: "http", downloaded: 32e6,
      total: 40e6, error: "Download interrupted by application shutdown; resume when ready",
      destination: "/fixture/downloads/big.zim", createdAt: "2026-01-01T00:00:00Z",
    }];
    window.results.map_status = {
      id: "map-job", regionId: "area-00", language: "en", status: "cancelled", written: 5, total: 20,
      incoming: 0, incomingTotal: 0, speed: 0, resumable: false, canRemoveFromList: false, error: null, path: null,
    };
    window.results.edition_status = { intents: [], transactions: [value] };
    window.failures.map_delete_download = "Kiwix could not remove a partial map download, so it was kept at /fixture/maps/x.part. Fixture reason";
  }, transaction);
  await pane("Downloads", "Downloads");
  // A paused row with an error still says how much Resume continues from.
  await until(() => [...document.querySelectorAll('.download-card[aria-label="big.zim"] .download-live-bytes')]
    .some((node) => /32.*of.*40/.test(node.textContent)));
  assert.equal(await page.$eval('.download-card[aria-label="big.zim"] progress', (node) => node.value / node.max), 0.8);

  // A failing Delete inside the cleanup dialog is painted there only.
  await button(".map-job .section-heading", "Delete download");
  await until(() => document.querySelector("dialog[open] .download-cleanup-actions"));
  // A trusted click: the dialog ignores synthetic activation.
  await button("dialog[open] .download-cleanup-actions", "Delete download and files");
  await until((text) => document.querySelector("dialog[open] [role=alert]")?.textContent.includes(text), "Fixture reason");
  assert.deepEqual(await page.evaluate(painted, "Fixture reason"), { copies: 1, alertDialog: false });
  await button("dialog[open]", "Cancel");
  await until(() => !document.querySelector("dialog[open]"));

  // A failed rollback is shown in its own card, once, where the button was.
  await page.evaluate(() => { window.failures.edition_rollback = "Fixture rollback refused"; });
  await button('section[aria-label="Retained original editions"]', "Roll back to original edition");
  await button("dialog.modal-confirmation[open]", "Roll back edition");
  await until(() => document.querySelector("#edition-original-transaction-1[role=alert]")?.textContent === "Fixture rollback refused");
  assert.deepEqual(await page.evaluate(painted, "Fixture rollback refused"), { copies: 1, alertDialog: false });
  // The button disabled itself while working, so focus is kept on the outcome.
  assert.equal(await page.evaluate(() => document.activeElement?.id), "edition-original-transaction-1");

  // Deleting a retained original asks first, names the file and closes rollback.
  await page.evaluate((value) => {
    window.results.edition_discard_original = () => {
      const discarded = { ...value, originalDiscarded: true, revision: 2 };
      window.results.edition_status = { intents: [], transactions: [discarded] };
      return { transaction: discarded, originalFile: "deleted" };
    };
  }, transaction);
  await button('section[aria-label="Retained original editions"]', "Delete retained original");
  await until(() => document.querySelector("dialog.modal-confirmation[open]"));
  assert.match(await page.$eval("dialog.modal-confirmation[open]", (node) => node.textContent),
    /Permanently delete the retained original “Old edition” \(.*old_eng_2025-01\.zimaa\)[^]*every part of it is removed/);
  await page.keyboard.press("Escape");
  await until(() => !document.querySelector("dialog[open]"));
  assert.equal((await calls("edition_discard_original")).length, 0);
  await button('section[aria-label="Retained original editions"]', "Delete retained original");
  await button("dialog.modal-confirmation[open]", "Delete retained original");
  await until(() => document.activeElement?.id === "edition-original-transaction-1");
  assert.deepEqual((await calls("edition_discard_original")).map((call) => call.args),
    [{ transactionId: "transaction-1", privacyGeneration: 1 }]);
  const panel = await page.$eval('section[aria-label="Retained original editions"]', (node) => ({
    text: node.textContent, buttons: [...node.querySelectorAll("button")].map((button) => button.textContent.trim()),
    status: node.querySelector("[role=status]")?.textContent,
  }));
  assert.deepEqual(panel.buttons, []);
  assert.equal(panel.status, "The retained original was deleted. This edition can no longer be rolled back.");
  assert.match(panel.text, /no longer kept, so this edition cannot be rolled back/);
  assert.deepEqual(pageErrors, []);
});
