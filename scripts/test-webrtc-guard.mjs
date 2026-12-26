import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import vm from "node:vm";

const read = (path) => readFile(new URL(`../${path}`, import.meta.url), "utf8");
const guard = await read("src/webrtc-guard.js");

test("an archive script finds no peer connection and cannot bring it back", () => {
  class RTCPeerConnection {}
  const window = { RTCPeerConnection, webkitRTCPeerConnection: RTCPeerConnection };
  window.window = window;
  const context = vm.createContext(window);
  vm.runInContext(guard, context);
  for (const name of ["RTCPeerConnection", "webkitRTCPeerConnection", "mozRTCPeerConnection"]) {
    assert.equal(vm.runInContext(`typeof ${name}`, context), "undefined");
    vm.runInContext(`try { window.${name} = function () {}; } catch {}`, context);
    vm.runInContext(`try { delete window.${name}; } catch {}`, context);
    assert.throws(() => vm.runInContext(`Object.defineProperty(window, "${name}", { value: 1 })`, context), /redefine/);
    assert.equal(vm.runInContext(`typeof window.${name}`, context), "undefined");
  }
  // The bridge and the web view's own injection may both run it.
  vm.runInContext(guard, context);
});

test("an engine that fixes the property does not break the page", () => {
  const window = {};
  Object.defineProperty(window, "RTCPeerConnection", { value: 1, configurable: false });
  window.window = window;
  vm.runInContext(guard, vm.createContext(window));
});

// Configuration windows, further desktop windows and both Android builders.
// The builders need a real web view, so only their source is checked here.
test("every web view installs the guard in all frames", async () => {
  for (const [path, count] of [["src-tauri/src/lib.rs", 1], ["src-tauri/src/windows.rs", 1], ["src-tauri/src/mobile.rs", 2]]) {
    const source = await read(path);
    const builders = source.match(/WebviewWindowBuilder::(?:new|from_config)\(/g).length;
    assert.equal(builders, count, path);
    assert.equal(source.match(/initialization_script_for_all_frames\((?:crate::)?server::WEBRTC_GUARD\)/g)?.length, count, path);
  }
});
