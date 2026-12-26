import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { createServer } from "node:http";
import test from "node:test";
import puppeteer from "puppeteer-core";

// Inherited colours need a real style engine: this runs the shipped bridge in
// a browser and reads the colours a person would see.
const skip = !process.env.KIWIX_TEST_CHROME && "set KIWIX_TEST_CHROME to a Chromium executable";
const TEXT = { dark: "rgb(232, 235, 239)", light: "rgb(41, 41, 32)", sepia: "rgb(41, 41, 32)" };

const article = `<style>body{color:#202122;background:#fff}.night{background:#1a2a4a}</style>
  <p id="plain">Text</p>
  <div id="callout" style="background:#fff3cd"><p id="callout-text">Mind the step.</p>
    <div id="card" style="background:#fff"><span id="card-text">Card</span></div>
    <div class="night"><span id="navy-in-callout">Navy</span></div></div>
  <table><tr><th id="header" style="background:#b0c4de">Year</th><td id="cell">1905</td></tr></table>
  <div id="icon" style="background:#fff url(data:image/gif;base64,R0lGODlhAQABAAAAACw=)">Icon box</div>
  <div style="background:#fff3cd;color:#664d03"><p id="own-colour">Its own colour</p></div>
  <div class="night"><p id="navy">Light on navy</p></div>
  <main style="color:#202122"><div><div id="boxed" style="background:#fff3cd"><p id="boxed-text">Inside a column with a colour</p></div></div></main>
  <main style="color:#eee"><div class="night"><p id="navy-boxed">Light column</p></div></main>`;

test("text stays readable on the coloured boxes of an archive", { skip, timeout: 120000 }, async (t) => {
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
  await serve("article", () => `<!doctype html><title>Article</title>
    <script data-parent-origin="${origins.shell}">${bridge.replaceAll("</script", "<\\/script")}</script>${article}`);
  await serve("shell", () => `<!doctype html><iframe></iframe><script>
    const frame = document.querySelector("iframe");
    window.send = (message) => frame.contentWindow.postMessage({ channel: "kiwix-reader", version: 1, sessionId: "session", ...message }, "*");
    addEventListener("message", ({ data }) => {
      if (data.type === "reading-gesture-hello") send({ type: "reader-init" });
      if (data.type === "ready") window.ready = true;
    });
  </script>`);
  const browser = await puppeteer.launch({ executablePath: process.env.KIWIX_TEST_CHROME, headless: true });
  t.after(() => browser.close());
  const page = await browser.newPage();
  page.setDefaultTimeout(20000);
  await page.goto(origins.shell);
  await page.evaluate((url) => { document.querySelector("iframe").src = url; }, `${origins.article}/page`);
  await page.waitForFunction(() => window.ready);
  const frame = page.frames().find((item) => item.url().startsWith(origins.article));
  const colours = async (theme) => {
    await page.evaluate((message) => window.send(message), { type: "reader-command", command: "appearance", theme });
    await frame.waitForFunction((name) => (document.documentElement.dataset.kiwixTheme ?? "original") === name, {}, theme);
    await new Promise((resolve) => setTimeout(resolve, 300));
    return frame.evaluate(() => Object.fromEntries(Array.from(document.querySelectorAll("[id]"),
      (element) => [element.id, getComputedStyle(element).color])));
  };

  const original = await colours("original");
  const dark = await colours("dark");
  for (const id of ["callout", "callout-text", "header", "icon", "boxed", "boxed-text"]) assert.equal(dark[id], TEXT.light, id);
  for (const id of ["plain", "cell", "card", "card-text", "navy", "navy-in-callout"]) assert.equal(dark[id], TEXT.dark, id);
  assert.equal(dark["own-colour"], original["own-colour"]);

  // A page that changes a class or style has the element looked at again.
  await frame.evaluate(() => { for (const element of document.querySelectorAll("[id]")) element.classList.add("seen"); });
  await new Promise((resolve) => setTimeout(resolve, 300));
  assert.deepEqual(await colours("dark"), dark);

  // A theme with dark text has the same trouble on a dark box.
  for (const theme of ["light", "sepia"]) {
    const seen = await colours(theme);
    for (const id of ["navy", "navy-in-callout", "navy-boxed"]) assert.equal(seen[id], TEXT.dark, `${id} in ${theme}`);
    for (const id of ["plain", "callout-text", "header", "card-text"]) assert.equal(seen[id], TEXT.light, `${id} in ${theme}`);
  }
  assert.deepEqual(await colours("original"), original);
  assert.equal(await frame.evaluate(() => document.querySelector("[data-kiwix-contrast]")), null);
});
