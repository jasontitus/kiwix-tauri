// Archive articles must not reach the network, but Content-Security-Policy
// `connect-src` does not govern WebRTC, and today's engines ignore its `webrtc`
// directive. Kiwix itself never uses peer connections.
(() => {
  for (const name of ["RTCPeerConnection", "webkitRTCPeerConnection", "mozRTCPeerConnection"]) {
    // Removed, not frozen: an archive's own script may assign or declare the
    // name (`window.RTCPeerConnection = window.RTCPeerConnection || ...`), and
    // a read-only property would make that whole script fail.
    if (!(name in window) || (delete window[name] && !(name in window))) continue;
    try {
      Object.defineProperty(window, name, { value: undefined, writable: true });
    } catch {
      // An engine that fixes the property leaves its own settings and the policy.
    }
  }
})();
