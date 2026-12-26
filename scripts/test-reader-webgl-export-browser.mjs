import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { createServer } from "node:http";
import test from "node:test";
import puppeteer from "puppeteer-core";

// Only a real browser drops the picture of a WebGL canvas after showing it.
const skip = !process.env.KIWIX_TEST_CHROME && "set KIWIX_TEST_CHROME to a Chromium executable";

// Like a map: draws once with attributes of its own, then stays idle.
const draw = (id, type) => `<canvas id="${id}" width="40" height="30"></canvas><script>{
  const gl = document.getElementById("${id}").getContext("${type}", { antialias: false, preserveDrawingBuffer: false });
  window.${id} = gl;
  gl.clearColor(0, 0.5, 1, 1);
  gl.clear(gl.COLOR_BUFFER_BIT);
}</script>`;

test("a page exports the picture of its WebGL canvases", { skip, timeout: 120000 }, async (t) => {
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
  await serve("article", () => `<!doctype html><title>Map</title>
    <script data-parent-origin="${origins.shell}">${bridge.replaceAll("</script", "<\\/script")}</script>
    ${draw("first", "webgl")}${draw("second", "webgl2")}
    <canvas id="flat" width="40" height="30"></canvas><script>{
      const flat = document.getElementById("flat").getContext("2d", { alpha: false });
      flat.fillStyle = "rgb(200, 0, 0)";
      flat.fillRect(0, 0, 40, 30);
      window.flat = flat;
    }</script>`);
  await serve("shell", () => `<!doctype html><iframe width="800" height="600"></iframe><script>
    const frame = document.querySelector("iframe");
    window.exports = {};
    window.send = (message) => frame.contentWindow.postMessage({ channel: "kiwix-reader", version: 1, sessionId: "session", ...message }, "*");
    addEventListener("message", ({ data }) => {
      if (data.type === "reading-gesture-hello") send({ type: "reader-init" });
      if (data.type === "ready") window.ready = true;
      if (data.type === "export-snapshot") window.exports[data.requestId] = data;
    });
  </script>`);
  const browser = await puppeteer.launch({ executablePath: process.env.KIWIX_TEST_CHROME, headless: true });
  t.after(() => browser.close());
  const page = await browser.newPage();
  page.setDefaultTimeout(20000);
  await page.goto(origins.shell);
  const url = `${origins.article}/page`;
  await page.evaluate((value) => { document.querySelector("iframe").src = value; }, url);
  await page.waitForFunction(() => window.ready);
  const frame = page.frames().find((item) => item.url().startsWith(origins.article));
  if (await frame.evaluate(() => !window.first || !window.second)) return t.skip("this browser has no WebGL");
  assert.deepEqual(await frame.evaluate(() => [first.getContextAttributes().antialias, flat.getContextAttributes().alpha]), [false, false]);

  let requests = 0;
  const capture = async () => {
    const requestId = `00000000-0000-4000-8000-${String(++requests).padStart(12, "0")}`;
    await page.evaluate((message) => window.send(message), { type: "reader-command", command: "export-snapshot", requestId, url });
    await page.waitForFunction((id) => window.exports[id], {}, requestId);
    return page.evaluate((id) => window.exports[id], requestId);
  };
  // Long enough for the canvases to be shown on the screen.
  await new Promise((resolve) => setTimeout(resolve, 500));
  const result = await capture();
  assert.equal(result.error, undefined);
  const pixels = await page.evaluate(async (html) => {
    const seen = [];
    for (const image of new DOMParser().parseFromString(html, "text/html").querySelectorAll("img")) {
      const copy = new Image();
      copy.src = image.getAttribute("src");
      await copy.decode();
      const canvas = document.createElement("canvas");
      const flat = canvas.getContext("2d");
      flat.drawImage(copy, 0, 0);
      seen.push(Array.from(flat.getImageData(20, 15, 1, 1).data));
    }
    return seen;
  }, result.snapshot.html);
  assert.deepEqual(pixels.map(([red, green, blue, alpha]) => [red, Math.abs(green - 128) <= 1, blue, alpha]),
    [[0, true, 255, 255], [0, true, 255, 255], [200, false, 0, 255]]);

  // A picture that is gone is reported, not exported as an empty area.
  await frame.evaluate(() => first.getExtension("WEBGL_lose_context").loseContext());
  assert.match((await capture()).error, /could not be captured/);
});
