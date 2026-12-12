# Deep Review & Remediation Summary (2026-12-11)

This record captures the cross-repository usability, performance, bug, and maintainability review and remediation across `zimru`, `zimru-xapian`, and `kiwix-tauri` conducted against:

- `zimru`: `cbafcb41da64c390c7889b122c677f23bcde8dc5` → `e63528cd537fb189bb279661a393cc0823572b21` (`main`)
- `zimru-xapian`: `da3221d79734dab7e7e3415af1bb3454f8608250` → `6c67c67e211dc8ef75c538e71220625b087b61d3` (`main`)
- `kiwix-tauri`: base `bf65105383691ae57d616bc26a3e43b560424316` (`main`)

## Owner-Confirmed Architectural Decisions

- **Local / LAN self-hosted HTTP & HTTPS servers:** Preserved intentionally across `DownloadManager`, `catalog`, `torrent`, `maps`, and `sharing`.
- **Pure-Rust archive & search codecs:** Kept `zimru` and `zimfile-xapian` pure-Rust (`#![forbid(unsafe_code)]` outside `zimru::cffi`), recovering read/write throughput through zero-copy cluster payloads, direct uncompressed reads, deterministic pivot-page pre-pinning, and bounded streaming.

## Completed Milestones & Independent Adversarial Review

Each cohesive milestone was reviewed independently by a dedicated adversarial reviewer with the complete diff, affected producer/consumer contracts, and exercised verification before advancing:

1. **Milestone 1 — `zimru` (`cbafcb41` → `e63528cd`, Round 2 sign-off, 0 open findings):**
   - Wrapped all `extern "C"` FFI entry points in `catch_unwind` and poison-safe locks; added `zimru_archive_open_with_limits` and safe default cluster / concurrent decode budgets; fixed `set_cluster_cache_max_bytes(0)` final-entry eviction; bounded `zimwriterfs -x/--inflateHtml` gzip expansion.
   - Switched `Creator` / `Streamer` to sibling temp-file write + `sync_all()` + atomic rename with `chksum-hash-sha2-256` key dedup and `BufWriter`-backed `Streamer::finalize`; kept `build.rs` header generation inside `OUT_DIR`.
   - Switched `Cluster` to zero-copy `Arc<Vec<u8>>`, fast-pathed uncompressed `get_bytes`/`Item::get_data`, pre-pinned top binary-search pivot pages, added `MultiPartInput` `.zimaa`/`.zimab` support, enforced strict CLI numeric flag validation and `zimcheck -W` worker bounds, and failed closed when `xapianbuilder` fails.
2. **Milestone 2 — `zimru-xapian` (`da3221d7` → `6c67c67e`, Round 3 sign-off, 0 open findings):**
   - Enforced Glass B-tree multi-component key/step/`LAST` invariants with cooperative cancellation polling; increased block-0 version reads to 2,048 bytes; fixed minified HTML5 closing-quote advance; added supplementary Han Extensions C–J to `is_unbroken`.
   - Added forward `ValueStream` chunk cursor in `Index::suggest_page`, fixed `PostList::skip_to_checked` inter-chunk rewind, skipped continuation chunks in `Db::visit_terms`, replaced full `Blocks` cache wipes with bounded eviction, and cached index metadata/stopwords.
   - Upgraded `SnippetQuery` for CJK, stemmed terms, stopwords, NFD accents, and Greek `Final_Sigma` raw-offset mapping; updated `xapianbuilder` `--jobs` (`NonZeroUsize`) and `EINTR`-safe bounded stdin reads.
3. **Milestone 3 — `kiwix-tauri` Frontend, Reader Bridge & Accessibility (Round 2 sign-off, 0 open findings):**
   - Intercepted `area[href]` clicks and previews in `src/reader-bridge.js`; moved `PrivateReadingSync` foreground gating from `document.hasFocus()`/`blur` to `document.visibilityState`; deduplicated initial OPDS mount fetches and respected `prefers-reduced-motion` in `Catalog.tsx`; fixed `camera.html`/`camera.ts` BCP-47 `lang`, theme boot, and WCAG dark-mode contrast (`8.74:1`).
   - Added viewport-prioritized dark/paper theming and private-closure cached `textIndex()` in `src/reader-bridge.js`, snapshot-deduplicated polling in `LocalSwarmControls.tsx`, roving `tabIndex` on `#reader-tabs` in `App.tsx`, focus-preserving toggles in `SharingControls.tsx`, edge-swipe guards in `SwipeRow.tsx`, capture-phase modal `Tab` trapping in `public/boot-guard.js`, and accurate iOS Inbox copy messaging in `IncomingArchiveDialog.tsx`.
4. **Milestone 4 — `kiwix-tauri` Rust Backend Concurrency, Streaming, Search & Recovery (Round 3 sign-off, 0 open findings):**
   - Replaced 2 ms sleep-polling `Archive.read_lock` with `Condvar`-backed `ReaderGate` (with cancellation baton forwarding) and single-lock/direct-offset HTTP media streaming (`StreamSource::Direct` / `StreamSource::Blob`).
   - Switched multi-archive search (`dispatch.rs`, `sharing_reader.rs`, `search.rs`) to 4-worker `run_lazy`, immediately dropping zero-hit `Archive` handles; moved `"save_session"` persistence onto `blocking(...)` with scroll-only coalescing.
   - Added non-blocking `SpellingManager::signal_retire_installation` (plus Windows `edition_discard_original` lease join), eviction-resistant per-client `/32` and IPv6 `/64` PIN rate limiting, owner-only `0o600`/`O_NOFOLLOW` diagnostics log & report, whole-word `user_error` internal-term matching, captive-portal OPDS HTML detection, `KokoroManager::synth_gate` ONNX serialization, stop-safe `AgentConnector` visible-text cache, and depth-aware root JSON policy scanning + explicit boot-guard `quarantine_corrupt_profile` recovery.
5. **Milestone 5 — `kiwix-tauri` Search UX, Test Wiring & Path Deduplication (Round 2 sign-off, 0 open findings):**
   - Connected `UnifiedSearch` (`Cmd/Ctrl+K`) to live installed-archive `"Library articles"` suggestions (UTF-8 512-byte code-point-safe, privacy-retired) and full-text handoff; defaulted `Library` suggestions to all available archives when no subset is selected and added a quick `"Search inside your archives"` header/actions entry point; added a 1-click `"Archive editions"` deep-link from `Catalog` to `AdvancedSettings`.
   - Wired `npm test` (`node --test "scripts/test-*.mjs"`) and `npm run check` in `package.json`, and deduplicated 115 lines of Win32/UNC/NFD path-key normalization in `acquisition.rs` via `store::acquisition_path_key`.

## Verification Boundaries

- Exercised on ARM64 macOS:
  - `zimru`: `cargo test --all-features`, `cargo test --no-default-features`, `cargo clippy --all-targets --all-features -- -D warnings`, C/C++ FFI smoke suites, and CLI E2E pipeline (`zimwriterfs` → `zimcheck -A -W 2` → `zimrecreate` → `zimru readall`).
  - `zimru-xapian`: `cargo test --workspace` (65 passed / 0 failed) and `cargo clippy --workspace --all-targets -- -D warnings` (0 warnings).
  - `kiwix-tauri`: full `cargo test --lib` (1,587 passed / 0 failed / 28 ignored on M5 before bumping upstream pins), followed after pinning `zimru` `e63528cd` and `zimfile-xapian` `6c67c67e` by `cargo test --lib -- archive:: search:: server::tests::multi_megabyte_media_stream_acquires_reader_lock_only_once` (49 passed / 0 failed / 1 ignored), `cargo clippy --lib --tests -- -D warnings` (0 warnings), `npm run check`, `npm run build`, and `npm test` (549 passed / 0 failed / 31 skipped without `KIWIX_TEST_CHROME` across all 66 `scripts/test-*.mjs` suites).
- These host checks and zero-findings reviews do not substitute for Chromium Puppeteer surface suites (`KIWIX_TEST_CHROME`), Windows/Linux native CI, or physical iOS/Android device and live screen-reader release certification.
