import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import vm from "node:vm";

const read = (path) => readFile(new URL(`../${path}`, import.meta.url), "utf8");
const guard = await read("src/webrtc-guard.js");

const NAMES = ["RTCPeerConnection", "webkitRTCPeerConnection", "mozRTCPeerConnection"];
const guarded = () => {
  class RTCPeerConnection {}
  const window = { RTCPeerConnection, webkitRTCPeerConnection: RTCPeerConnection };
  window.window = window;
  const context = vm.createContext(window);
  vm.runInContext(guard, context);
  return context;
};

test("an archive script finds no peer connection", () => {
  const context = guarded();
  for (const name of NAMES) {
    assert.equal(vm.runInContext(`typeof ${name}`, context), "undefined");
    vm.runInContext(`delete window.${name}`, context);
    assert.equal(vm.runInContext(`typeof window.${name}`, context), "undefined");
  }
  // The bridge and the web view's own injection may both run it.
  vm.runInContext(guard, context);
});

test("scripts that assign or declare the names keep running", () => {
  const context = guarded();
  for (const name of NAMES) {
    vm.runInContext(`"use strict"; window.${name} = window.${name} || null;`, context);
    assert.equal(vm.runInContext(`window.${name}`, context), null);
  }
  const fresh = guarded();
  for (const name of NAMES) vm.runInContext(`const ${name} = window.${name} || null;`, fresh);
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

// User scripts do not run in the initial document of a loading frame in WebKit,
// so the Apple web views also turn peer connections off natively. That needs an
// Apple device to exercise; only the source is checked here.
test("Apple web views turn peer connections off", async () => {
  const source = await read("src-tauri/vendor/wry-0.57.1/src/wkwebview/mod.rs");
  assert.match(source, /setValue_forKey\(\s*Some\(&NSNumber::numberWithBool\(false\)\),\s*ns_string!\("peerConnectionEnabled"\)/);
});
