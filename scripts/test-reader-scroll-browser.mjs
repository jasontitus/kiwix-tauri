import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { createServer } from "node:http";
import test from "node:test";
import puppeteer from "puppeteer-core";

// Runs the whole shipped bridge in a real page: its command switch and event
// listeners, which test-reader-scroll-restore.mjs leaves out. The article is
// 2400 pixels tall in an 800 pixel frame until the test lets it grow.
const skip = !process.env.KIWIX_TEST_CHROME && "set KIWIX_TEST_CHROME to a Chromium executable";
const rows = (count) => '<p style="height:80px;margin:0">Row</p>'.repeat(count);
const SHORT_END = 1600;
const SAVED = 6000;

test("saved positions on a page that grows after loading", { skip, timeout: 120000 }, async (t) => {
  const bridge = await readFile(new URL("../src/reader-bridge.js", import.meta.url), "utf8");
  const origins = {};
  const serve = async (name, body) => {
    const server = createServer((_, response) => {
      response.setHeader("Content-Type", "text/html; charset=utf-8");
      response.end(body());
    });
    await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
    t.after(() => server.close());
    origins[name] = `http://127.0.0.1:${server.address().port}`;
  };
  await serve("article", () => `<!doctype html><title>Article</title><style>body{margin:0}</style>
    <script data-parent-origin="${origins.shell}">${bridge.replaceAll("</script", "<\\/script")}</script>
    <main>${rows(29)}<h2 id="end" style="height:80px;margin:0">End</h2></main>`);
  await serve("shell", () => `<!doctype html><style>body{margin:0}iframe{border:0;width:1000px;height:800px}</style><iframe></iframe><script>
    const frame = document.querySelector("iframe");
    window.posts = [];
    window.send = (message) => frame.contentWindow.postMessage({ channel: "kiwix-reader", version: 1, sessionId: "session", ...message }, "*");
    addEventListener("message", ({ data }) => {
      if (data.type === "reading-gesture-hello") send({ type: "reader-init" });
      window.posts.push(data);
    });
  </script>`);
  const browser = await puppeteer.launch({ executablePath: process.env.KIWIX_TEST_CHROME, headless: true });
  t.after(() => browser.close());

  async function open(hash = "") {
    const page = await browser.newPage();
    page.setDefaultTimeout(20000);
    await page.setViewport({ width: 1000, height: 1000 });
    await page.goto(origins.shell);
    await page.evaluate((url) => { document.querySelector("iframe").src = url; }, `${origins.article}/page${hash}`);
    await page.waitForFunction(() => window.posts.some((post) => post.type === "ready"));
    const frame = page.frames().find((item) => item.url().startsWith(origins.article));
    const command = (name, value = {}) => page.evaluate((message) => window.send(message), { type: "reader-command", command: name, ...value });
    const at = (y) => frame.waitForFunction((value) => Math.abs(scrollY - value) <= 2, {}, y);
    // Two frames deliver a pending scroll event and the bridge's answer to it.
    const settle = (ms = 0) => frame.evaluate((delay) => new Promise((resolve) =>
      setTimeout(() => requestAnimationFrame(() => requestAnimationFrame(resolve)), delay)), ms);
    return {
      page, frame, command, at, settle,
      grow: () => frame.evaluate((more) => document.querySelector("main").insertAdjacentHTML("beforeend", more), rows(120)),
      saved: () => page.evaluate(() => window.posts.filter((post) => post.type === "scroll" && !post.unsettled).map((post) => post.y)),
      // Longer than several 100 ms attempts to move the page.
      async stays(y) { await settle(500); assert.ok(Math.abs(await frame.evaluate(() => scrollY) - y) <= 2, `moved from ${y}`); },
      async restoring() { await command("scroll", { x: 0, y: SAVED }); await at(SHORT_END); await settle(); },
    };
  }

  await t.test("reaches the position and never offers the temporary one for saving", async () => {
    const reader = await open();
    await reader.restoring();
    await reader.settle(250);
    assert.deepEqual(await reader.saved(), []);
    await reader.grow();
    await reader.at(SAVED);
    await reader.settle(200);
    assert.deepEqual(await reader.saved(), []);
    await reader.page.close();
  });

  await t.test("a taller window is not taken for scrolling", async () => {
    const reader = await open();
    await reader.restoring();
    await reader.page.evaluate(() => { document.querySelector("iframe").style.height = "900px"; });
    await reader.at(SHORT_END - 100);
    await reader.settle(250);
    assert.deepEqual(await reader.saved(), []);
    await reader.grow();
    await reader.at(SAVED);
    assert.deepEqual(await reader.saved(), []);
    await reader.page.close();
  });

  await t.test("Back restores a position the page is still too short for", async () => {
    const reader = await open();
    await reader.command("toc", { id: "end" });
    await reader.at(SHORT_END);
    await reader.settle(100);
    await reader.command("history-traverse", {
      requestId: "00000000-0000-4000-8000-000000000001", direction: "back", y: SAVED,
      url: `${origins.article}/page#end`, destinations: [`${origins.article}/page`],
    });
    await reader.frame.waitForFunction(() => location.hash === "");
    await reader.settle(250);
    await reader.grow();
    await reader.at(SAVED);
    await reader.page.close();
  });

  await t.test("the page is left alone once the person or the reader has gone elsewhere", async (tt) => {
    const cases = {
      "a key press": async ({ page }) => { await page.mouse.click(500, 400); await page.keyboard.press("Shift"); },
      "a jump from the contents": ({ command }) => command("toc", { id: "end" }),
      "a new page from the archive's own script": ({ frame }) => frame.evaluate(() => { history.pushState({}, "", "/other"); }),
    };
    for (const [name, act] of Object.entries(cases)) await tt.test(name, async () => {
      // The address already names the heading, so the jump changes nothing else.
      const reader = await open("#end");
      await reader.restoring();
      await act(reader);
      await reader.settle();
      await reader.grow();
      await reader.stays(SHORT_END);
      await reader.page.close();
    });
    await tt.test("the mouse wheel, which is saved", async () => {
      const reader = await open();
      await reader.restoring();
      await reader.page.mouse.move(500, 400);
      await reader.page.mouse.wheel({ deltaY: -400 });
      await reader.at(SHORT_END - 400);
      await reader.settle(100);
      await reader.grow();
      await reader.stays(SHORT_END - 400);
      assert.equal((await reader.saved()).at(-1), SHORT_END - 400);
      await reader.page.close();
    });
  });
});
