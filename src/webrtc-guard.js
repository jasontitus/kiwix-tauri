// Archive articles must not reach the network, but Content-Security-Policy
// `connect-src` does not govern WebRTC, and not every web view knows its
// `webrtc` directive. Kiwix itself never uses peer connections.
(() => {
  for (const name of ["RTCPeerConnection", "webkitRTCPeerConnection", "mozRTCPeerConnection"]) {
    try {
      Object.defineProperty(window, name, { value: undefined, writable: false, configurable: false });
    } catch {
      // An engine that fixes the property leaves the policy as the only guard.
    }
  }
})();
