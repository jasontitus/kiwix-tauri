# Reliability review, 2026-12-22

Reviewed commit: `cdfbf18`. Two reviewers covered this area: one took storage, library, transfers and app lifecycle; the other took networking, sharing, maps, the reader server, mobile code, frontend state and CI. The integration owner opened the cited code for every finding and confirmed the cause, but did not rerun the experiments. See [README](README.md) for method, coverage and priorities.

## Verdict

**The storage core is strong.** In 40 random `kill -9`s during profile saves no acknowledged change was lost. In 50 random kills during downloads every archive ended complete with the right SHA-256. A full disk never damaged a file, and about 520 damaged archives caused no panic, hang or crash. Tabs, session restore and the reader server also held up under heavy abuse.

**The weak spots are slow or failing networks.** One stalled server can freeze the whole app when a setting is saved (REL-1). A short outage stops a desktop download until the user presses Retry (REL-2), and one wrong server reply can discard everything downloaded so far (REL-3). These cost users time, bandwidth and trust, most of all on the very large books this app exists for.

**One finding loses saved data:** REL-4, a regression from 2026-12-12, overwrites the saved reading position in books whose pages are built by script.

## Summary

| ID | Problem | Severity | Evidence | Effort |
|---|---|---|---|---|
| REL-1 | Saving a setting freezes the app while a cover or the map list is stuck loading | High | Reproduced | S |
| REL-2 | A short outage fails a desktop download until the user presses Retry | High | Reproduced | M |
| REL-3 | One wrong server reply discards all downloaded data | Medium | Reproduced | S to M |
| REL-4 | Saved reading position erased on script-built pages (regression) | Medium | Reproduced | S |
| REL-5 | Quitting during verification blocks Downloads at next launch | Medium | Reproduced | S to M |
| REL-6 | Retry never leaves a dead mirror once data is kept | Medium | Reproduced | M |
| REL-7 | Pausing a redirected download can lose all progress | Medium | Reproduced | S to M |
| REL-8 | Web-seeded torrent stays at 0 B/s after an outage | Medium | Reproduced | S / M |
| REL-9 | Cannot browse a nearby library while downloading from it | Medium | Reproduced | S |
| REL-10 | Android system timeout is stored as a manual pause | Medium | Traced | S |
| REL-11 | A push to `main` cancels a running signed release | Medium | Traced | S |
| REL-12 | Speech library in Linux/macOS packages has no checksum | Medium | Traced | S |
| REL-13 | No workflow compiles or tests Android and iOS code | Medium | Traced | S / M |
| REL-14 | Damaged `state.json` stops the desktop app; no backup | Low | Reproduced | M |
| REL-15 | Monitored folders ignore a good file and re-add a removed one | Low | Reproduced | S / M |
| REL-16 | Temporary profile copies from crashes are never deleted | Low | Reproduced | S |
| REL-17 | Malformed content type crashes a sharing request | Low | Reproduced | S |
| REL-18 | Some links work in the app but not over sharing | Low | Reproduced / traced | S |
| REL-19 | Release inputs can change without a code change | Low | Traced | S |

**Evidence.** *Reproduced*: seen while running the app. *Measured*: numbers with method. *Traced*: full causal path read in source. *Inferred*: depends on something that could not be checked here. **Effort.** S: under half a day. M: one to two days. L: more.

## Findings

Reproductions used a Linux debug build in headless mode against fault servers on 127.0.0.1. Waits come from network limits and backoff, not CPU speed. Sample sizes are small, often one or two runs, and are stated where they matter.

### REL-1. Saving a setting, or turning on private mode, freezes the whole app while a cover image or the map list is loading from a stalled server
**High. REPRODUCED and MEASURED (one run per row). All platforms.**

**What the user sees.** Discover or Maps is open and the server has stopped answering (weak Wi-Fi, captive portal, overloaded mirror). The user changes a setting. From then on search, opening an article and every other ordinary command hang until the network request gives up. Private mode does not take effect until then either.

| Request that was hanging | Setting saved | Save took | `snapshot` sent during the save | Search sent during the save |
|---|---|---|---|---|
| map list, 1 request | allow metered downloads | 18.5 s | 18.2 s | 18.2 s |
| cover images, 8 requests | allow metered downloads | 38.5 s | 38.2 s | 38.2 s |
| cover images, 4 requests | private mode on | 18.5 s | 18.2 s | not measured |

**Correction, found while fixing this:** only the map list reached this from the app itself. The cover rows were measured with requests sent straight to the service. The app's own cover requests left out the privacy generation and were refused before any network wait, so catalog covers never loaded at all. [FIXES.md](FIXES.md) covers both.

Before the save, `snapshot` took 5 ms with the map request already hanging, so the save triggers the freeze. Method: a headless instance whose HTTPS proxy accepts connections and never answers.

**Cause.**
- Ordinary commands hold a shared lock (`privacy_gate.read()`) until they finish: `src-tauri/src/service.rs:3467`.
- Saving a non-cosmetic setting needs the exclusive side of that lock: `service.rs:3441-3444`. Tokio's lock is fair, so once a writer is waiting every later reader waits too.
- Commands that wait on the network are supposed to be exempt; the list is at `service.rs:3464`. `catalog_thumbnail` (`src-tauri/src/service/dispatch.rs:1613-1627`) and `map_catalog` (`dispatch.rs:2585-2591`) are missing from it. The UI calls them at `src/components/UI.tsx:628` and `src/components/Maps.tsx:258`.
- This breaks the rule in `docs/STATE_MACHINES.md:76` that a network wait "cannot hold up a privacy writer".
- The measured waits ended at the 20 s connect limit. A server that connects and then stalls can hold a cover for 60 s (`src-tauri/src/catalog.rs:534`), with four at a time (`catalog.rs:463`), so longer queues multiply that. The map client allows 90 s per read and has no overall limit (`src-tauri/src/maps.rs:671-672`). These upper bounds are TRACED.

**Fix.** Take both off the long lease. Three lists need the two names:
```rust
// service.rs:3464  add to the no-lease list
| "catalog_thumbnail" | "map_catalog"
// service.rs:3545  so the caller's generation is re-checked under a short lease afterwards
matches!(command, "catalog" | "catalog_facets" | "catalog_torrent" | "catalog_thumbnail" | "map_catalog")
// service.rs:3605  same two names in the _diagnostic_guard list
```
Both dispatch arms also need a short read lease around their window, generation and settings checks, as the `catalog` arm has (`dispatch.rs:1583-1588`). Without it a request could start during a switch to private mode. Update `docs/STATE_MACHINES.md:76` in the same change. Also put an overall `tokio::time::timeout` (about 60 s) around `maps::fetch_catalog`, and drop in-flight cover fetches when the privacy generation changes. `localswarm_inspect` (`dispatch.rs:2225`) also awaits a peer under the lease; check it in the same change (TRACED, not timed).

**Risk.** Without the lease, a reply can arrive after private mode turns on; the generation re-check must discard it. **Effort:** S. **Test:** start a listener that never replies, call each command, then assert that `save_settings` and `snapshot` both return within one second. Better, make the test iterate over every command that performs network I/O.

### REL-2. A short network outage fails a download until the user presses Retry; auto-resume never restarts it

**Severity:** High. **Evidence:** REPRODUCED. **Platforms:** desktop. Mobile has a separate network-policy path that was not exercised.

**What the user sees.** Wi-Fi drops, the router reboots, or the laptop moves between networks. The download turns to "failed" and stays there after the network returns. With "auto-resume downloads" on, restarting the app does not help either. Pressing Retry does continue it. An overnight 100 GB download stops at the first outage longer than about 80 seconds, or about 7 seconds if it runs as a single stream.

| Transfer | Time from outage to `failed` | 25 s after the server returned | After app restart, auto-resume on | Manual Retry |
|---|---|---|---|---|
| Segmented (60 MB) | 79.1 s | failed, 0 requests | not tested with auto-resume on | completes |
| Single stream (12 MB) | 7.0 s | failed, 0 requests | failed, 0 requests | completes |

n = 2 each: the segmented runs failed at 79 s, the single-stream runs at 7.0 s. The times follow from the fixed backoff.

**Cause.**
- `src-tauri/src/acquisition.rs:1402` allows 8 retries per segment, and `src-tauri/src/acquisition/transfer.rs:7` allows 3 for a single stream. The backoff is 1, 2, 4, 8, 16 s, then 16 s each.
- When retries run out, the error is fatal: `src-tauri/src/acquisition/segments.rs:258-263` and `:450-453`, `src-tauri/src/acquisition/transfer.rs:330` and `:682-683`. The row becomes `failed` with `interrupted = false`.
- `resume_interrupted` selects only `paused && interrupted` rows (`src-tauri/src/acquisition/manager.rs:1198`), so a failed row is never picked up.

**Fix.** Separate "cannot reach the server" from "this download is wrong".
1. Add a retryable class to the transfer error: connect errors, timeouts, broken bodies, 429 and 5xx.
2. When quick retries run out on that class, keep the worker and wait: 30 s, 60 s, 2 min, then every 5 min, with jitter. Show "Waiting for the network".
3. Release the download slot while waiting, so three stuck jobs do not block a fourth.
4. If the app quits meanwhile, store `paused` + `interrupted`, so auto-resume applies.

```rust
enum TransferError { Transient(String), Fatal(String) }
// in the worker, when quick retries are used up
Err(TransferError::Transient(reason)) => {
    inner.update(id, |s| { s.job.status = "queued".into(); s.job.error = Some(waiting(&reason)); })?;
    drop(permit);
    if !sleep_or_signal(backoff.next(), signal).await? { return Ok(Outcome::Interrupted); }
    continue;   // re-acquires a slot, resumes under If-Range
}
```

**Trade-offs.** A server that is gone for good would be polled every 5 minutes. Cap it, for example at 24 hours, then fail. This is shared code: on Android, store `paused` + `interrupted` instead of waiting, because a long wait would use up the foreground-service allowance described in REL-10. Keep 4xx, size mismatch and checksum failure fatal. **Effort:** M.

**Test.** Stop the fixture server for longer than the quick-retry budget, restart it, and assert the job completes with no user action. Quit during the outage with auto-resume on, relaunch, and assert the same.

### REL-3. One wrong server answer throws away everything downloaded so far

**Severity:** Medium: a large loss, from an uncommon trigger. **Evidence:** REPRODUCED. **Platforms:** all (shared Rust code; run on Linux).

**What the user sees.** Progress jumps from, say, 60 GB back to zero. The trigger is a single bad reply: an error page sent with status 200 by a mirror, cache or HTTPS-inspecting proxy, or a mirror answering 416. An ordinary Wi-Fi sign-in page cannot do this, because downloads require HTTPS.

| Download | Bad reply | Kept before | Kept after |
|---|---|---|---|
| Segmented, 60 MB | 200 with a 27-byte HTML page, no ETag | 29.9 MB | 0 |
| Segmented, 60 MB | bare 416 | 30.1 MB | 0 |
| Single stream, 12 MB | 200 with a 27-byte HTML page | 6.0 MB | 27 bytes, then `failed` |

Only one of the four parallel requests got the bad reply. The other three were being served correctly. How often real mirrors do this is unknown.

**Cause.**
- `src-tauri/src/acquisition/segments.rs:285-298` turns any 200 or any 416 into a restart without looking at length, type or validator.
- `src-tauri/src/acquisition/transfer.rs:248-256` and `:513-520` then run `file.set_len(0)`.
- The single-stream path compares the size only when `expected_size` is known (guard at `:406`), then truncates at `:440`. A plain `.zim` URL has no `expected_size`. The total learned from the first response is in `job.total` but is not compared.

**Fix.** Never truncate until the reply has shown that it is an archive.
1. On a 200 reply, read the first 80 bytes into memory and check the ZIM magic number before anything from the reply is saved, including the total, and before `set_len(0)`. Use this rule in both the segmented and single-stream paths. The single-stream path saves the total first (`src-tauri/src/acquisition/transfer.rs:417-432`), so a late check would keep the bytes but record a total of 27, and the next good reply would fail. When the reply is accepted there, write those 80 bytes first. If nothing has been kept yet, fail at once as today. Every direct download must already start with this marker (`transfer.rs:749`), so the rule excludes nothing valid.
2. On a 416 reply, restart only if `Content-Range: bytes */N` gives a different total.
3. Anything else is a retryable failure that keeps the bytes.

```rust
StatusCode::OK if starts_with_zim_magic(&first_bytes) => restart(..),
StatusCode::RANGE_NOT_SATISFIABLE if unsatisfied_total(h).is_some_and(|n| n != plan.total) => restart(..),
StatusCode::OK | StatusCode::RANGE_NOT_SATISFIABLE => { retries += 1; /* back off, continue */ }
```

A weaker version was prototyped for the segmented path ([rel-3-rel-5.patch](prototypes/rel-3-rel-5.patch)). It accepts any 200 that has a validator and at least 80 bytes, so an ordinary error page with an `ETag` would still discard everything. It kept all 29.7 MB in both segmented cases above (one run each), and no acquisition test failed because of it. The magic-number check is not prototyped.

**Trade-offs.** A mirror that answers a bare 416 because its file changed now fails after retries instead of restarting. Offer "Start over" for that case. **Effort:** S to M.

**Test.** Add the three rows above to `acquisition_tests.rs`, asserting that `downloaded` never falls.

### REL-4. The saved reading position is erased on pages that build their content after loading
**Medium. REPRODUCED with a synthetic book. All platforms.**

**What the user sees.** In a book whose pages are drawn by JavaScript after load, the user reads far down, closes the app and returns to the top of the page. The stored position is overwritten with 0, so it is permanently lost.

**This is a recent regression.** Commit `c3d4b1a` (2026-12-12) added the line that reports the clamped position back. Before it, a page that was still short when it opened left the saved value alone.

Saved position before and after a restart, one run per page type: ordinary long page 6000 -> 6000; page with late images 4000 -> 4000; script-built page 6000 -> **0 on screen and 0 in storage**, still 0 after another restart, although the page had grown to 12,510 px.

**Cause.** The app asks for the scroll once, when the page is ready (`src/components/Reader.tsx:4152-4155`). The page is still short, so the browser clamps it to 0. Since commit `c3d4b1a` the bridge reports the clamped value back (`src/reader-bridge.js:3943-3951`), and the reader stores it as if the user had scrolled (`Reader.tsx:4167-4181`). In-page back/forward uses the same single attempt (`reader-bridge.js:1913`; TRACED).

**Fix.** Keep the target and retry while the page grows:
```js
let pendingY = null, watcher;
const settle = () => {
  window.scrollTo(0, pendingY);
  if (Math.abs(readingScrollY() - pendingY) <= 2) stopPending();
};
// on "scroll": pendingY = targetY; watcher = new ResizeObserver(settle);
// watcher.observe(document.documentElement); settle();
// stopPending() on wheel, touchstart, keydown, pointerdown, or after ~5 s
```
While a target is pending, do not post scroll positions. When the wait ends without user input, report the real position for display only, so the back-to-top button is right, and **do not save it**. Otherwise a page that is still short after 5 s would be saved as 0 again. Also cancel the wait on contents jumps, find, history moves and read-aloud. **Risk:** the page must not move after the user has touched it, so cancel on any input. **Effort:** S. **Test:** a page whose script adds its content one second after load: save a position of 6000, reopen, assert the same position on screen and in storage.

### REL-5. Quitting while a book is being verified freezes Downloads on the next launch

**Severity:** Medium. **Evidence:** REPRODUCED, with a slowed disk. **Platforms:** desktop. The startup code is shared with mobile, which was not run.

**What the user sees.** A large download reaches 100% and shows "verifying". The user quits. Quit takes 30 seconds. On the next launch, Downloads shows nothing until the whole file has been read again. Quitting during that wait hangs too, with no time limit.

Read speed was limited with an `LD_PRELOAD` shim on a 60 MB file:

| Case | Disk speed | Result |
|---|---|---|
| Normal quit while verifying | 1 MB/s | Quit took 30.3 s; row saved as `verifying`; next first Downloads list took **60.9 s** |
| `kill -9` while verifying | 4 MB/s | first Downloads list took 15.5 s |
| Same, then Quit 3 s into the wait | 4 MB/s | Quit took 12.6 s, until hashing ended |
| Normal quit while verifying | 4 MB/s | Quit took 14.0 s (hash finished inside the 30 s window) |

n = 1 each. The delay is file size divided by read speed: about 11 minutes for 100 GB at 150 MB/s (calculated, not measured). `snapshot` still answered at once, so the library itself is usable. That holds only until a setting is saved: the waiting Downloads command holds the same shared lock as in REL-1, so a save would then freeze every command (TRACED, not run).

**Cause.**
- `src-tauri/src/acquisition/manager.rs:206-207` runs the whole checksum inside `DownloadManager::new`.
- `src-tauri/src/service.rs:1577` calls that constructor inside `get_or_try_init`, so every download command waits on it.
- Quit waits for the privacy write lease (`src-tauri/src/service.rs:4250`), which the waiting command holds for reading.
- On the quit side, `src-tauri/src/acquisition/finalize.rs:118` ignores an interrupt while hashing. `manager.rs:1012` waits up to 30 s per job, one job after another (`:1286`), then drops the work already done. With three jobs verifying that could reach 90 s (traced).

**Fix.**
1. Remove the startup loop and let the recovery sweep do it. Drop the initial `ticker.tick().await` at `finalize.rs:455` so the sweep starts at once. Keep the instant path for a matching saved receipt.
2. Move the auto-resume call out of the initializer too (`src-tauri/src/service.rs:1581-1589`): publish the manager first, then spawn it. `resume_interrupted` begins with `recover_durable_local` (`src-tauri/src/acquisition/manager.rs:1181-1190`), which hashes the same file, so with auto-resume on step 1 alone changes nothing. Let the sweep do the hashing. The spawned task must then take a short privacy lease and check private mode, read-only mode, the auto-resume setting and the network again before it resumes anything: today it inherits the lease and the write check from the command that starts it, and `queue_resume` checks only the network (`src-tauri/src/acquisition/manager.rs:1082-1084`). It must not hold that lease while a file is being hashed.
3. Add a "process is quitting" flag that `worker_stop_action` and `local_stop_action` honour, so hashing stops within one chunk. Backgrounding on mobile should keep today's behaviour.

Prototype of step 1 ([rel-3-rel-5.patch](prototypes/rel-3-rel-5.patch)): with auto-resume off (the default) the first Downloads list answered in 0.0 s instead of 15.5 s, showing `verifying`. With auto-resume on, the independent reviewer ran the same prototype and it still took 15.4 s. Steps 2 and 3 were not prototyped.

**Trade-offs.** Five tests assert that rows are finished when the constructor returns, and must wait for the sweep instead. The other 117 acquisition tests passed. The five are:
- `a_changed_part_identity_forces_a_fresh_hash_pass`
- `a_durable_row_whose_bytes_disagree_with_their_zim_header_is_not_published_on_load`
- `a_fully_durable_segmented_row_is_finalized_on_load`
- `a_matching_verification_receipt_skips_the_hash_pass_on_load`
- `a_persisted_verifying_row_finishes_on_load`

**Effort:** S for steps 1 and 2, S to M for step 3.

**Test.** Use the existing `hash_delay` hook: construct a manager over a `verifying` row and assert `list()` returns immediately, with auto-resume both off and on. Turn on private mode straight after launch and assert that no request is sent. Quit mid-hash and assert it finishes within a second.

### REL-6. If a mirror goes away mid-download, Retry never tries the others

**Severity:** Medium. **Evidence:** REPRODUCED. **Platforms:** all. **Recorded as by design on 2026-11-27 (ACQ-6); that decision should change.**

**What the user sees.** A catalog download is part done when its mirror goes down. Every Retry goes back to the dead mirror. The only way out is Cancel, which deletes the partial file.

With a two-mirror Metalink, mirror 1 was stopped after 12 MB. The job failed at 79 s. A Retry sent 0 requests to the healthy mirror 2 and did not fetch the Metalink again.

**Cause.** `src-tauri/src/acquisition/transfer.rs:76` re-resolves the mirror only when `downloaded == 0`. The 2026-11-27 remediation (ACQ-6) accepts this because there is "no cross-server validator".

**Why it should change.** There is one. A real Kiwix Metalink, fetched on 2026-12-22, lists 4 mirrors, the exact size, a SHA-256 and a SHA-1 for every 4 MiB piece. `parse_metalink` (`src-tauri/src/acquisition/http_meta.rs:177-251`) reads the size and SHA-256 and ignores the pieces.

**Fix.** Parse `<pieces>`. When a job with kept bytes fails on a transient error, or on Retry, check the kept pieces, drop bad ones, move to the next mirror and take that mirror's validator. The final SHA-256 still guards publication. Without piece hashes, keep today's behaviour.

**Trade-offs.** Progress is recorded as one contiguous run per segment, so a bad piece in the middle means cutting that segment back to the piece before it. Checking kept pieces reads the partial file once. SHA-1 is adequate here because SHA-256 still decides. **Effort:** M.

**Test.** Two fixture mirrors with different ETags. Stop the first mid-transfer. Assert completion from the second with kept bytes not requested again, and that a corrupted kept piece is fetched again.

### REL-7. Pausing a download from a redirecting link can lose all progress

**Severity:** Medium. **Evidence:** REPRODUCED with mirrors that send different ETags. Whether real Kiwix mirrors do is INFERRED. **Platforms:** all.

**What the user sees.** The user pastes a plain `.zim` link that redirects to a mirror. Each pause and resume starts from zero. Without any pause, the segmented download also restarts and falls back to a single stream.

With two alternating mirrors, four pauses at 21.1, 25.6, 25.3 and 24.9 MB all went to 0 after resume. An unpaused run made two full restarts first. Catalog downloads use a Metalink and are not affected.

**Cause.** `src-tauri/src/acquisition/transfer.rs:106` saves the original link as `transfer_url`, not the mirror it led to. Each later request may reach another mirror, whose ETag does not match, so it sends the full file.

**Fix.** After the first good response, save the final URL as `transfer_url`. If that URL later gives 403, 404 or 410, or cannot be reached, go back to the original link, because some redirects are signed and expire, and a pinned mirror can go down. Do this only after the quick retries are used up and the original link answers. Otherwise a brief Wi-Fi drop could move the download to another mirror and discard everything, which is this same bug. For Kiwix hosts, trying `<url>.meta4` first would also give a checksum.

**Trade-offs.** The saved URL must pass the same redirect and HTTPS checks again on use. A signed redirect address would be stored in the download journal, so keep it out of logs and reports. **Effort:** S to M.

**Test.** An alternating redirector with per-mirror ETags: pause, resume, and assert `downloaded` does not fall. A second test expires the mirror URL.

### REL-8. A torrent fed by a web mirror stays at 0 B/s after a short outage

**Severity:** Medium. **Evidence:** REPRODUCED. **Platforms:** all that use torrents (run on Linux). **Partly recorded:** `docs/WEB-SEEDS.md` says a peerless torrent can remain without progress. It does not say a mirror that comes back is never tried again.

**What the user sees.** The row says "downloading" at 0 B/s with no error. Pause then Resume restarts it.

The test ran a torrent with one web mirror and no peers, in a loopback-only network. The mirror was away for 30 s and then healthy for 60 s. The job stayed at 17.3 MB of 60.1 MB, speed 0, with 0 requests to the mirror. After a manual Pause and Resume it completed within 20 s.

**Cause.** The mirror stage ends after 5 stalled passes, about 15 s (`src-tauri/src/torrent/web_seed.rs:29`, `:597-602`). `src-tauri/src/torrent/manager.rs:2031-2035` logs "continuing with peers", and nothing enters the mirror stage again.

**Fix.** In the engine loop that follows, if no bytes arrive for 60 s and mirrors exist, pause the engine handle, run the mirror stage again and re-add the torrent, backing off to every 5 minutes. As a first step, show "Waiting for peers or the mirror" with a Retry button.

**Trade-offs.** The engine and the mirror stage must not write the same files at once, so the handover is the hard part. **Effort:** S for the message, M for re-entry.

**Test.** The scenario above as a test with shortened intervals.

### REL-9. While downloading from a nearby device you cannot browse its library, and the error blames the sender
**Medium. REPRODUCED. Seen on the Linux/Quinn path. The client limit covers the Quinn paths, including joined routes. The native Apple path does not use it (TRACED).**

**What the user sees.** A large book is downloading from a friend's device. The user opens that device again to choose a second book. After 30 s: "Shared library did not respond". Every retry does the same until the download is nearly finished.

- Two instances on one machine, real 138 MB chemistry book, limited to 1 MB/s: browsing took 26 ms when idle; during the download it failed after 30.0 s, twice (at 30 MB and 60 MB).
- After killing the sender mid-transfer, the receiver still showed "downloading" with no error 40 s later. After the sender restarted, browsing failed twice (30 s each) and worked about 71 s after the first try.

**Cause.** The client allows two requests per device address (`src-tauri/src/localswarm/library_transport.rs:10`, `15-38`). A download is split into four ranges (`src-tauri/src/acquisition.rs:1396`), each a quarter of the file, and two of them hold both slots for their full length. Browsing waits for a slot (`library_transport.rs:174`, `197`) inside a 30 s limit whose message assumes the sender is silent (`src-tauri/src/shared_library.rs:151-156`). The sender enforces the same two (`library_transport.rs:353`). Broken connections keep their slot for up to 45 s (`src-tauri/src/localswarm/network.rs:17`).

**Fix.** Keep one of the two slots for browsing: let downloads from a device use only one. The queue is on the receiving side (`library_transport.rs:10-38`), so this needs no change on the sender and works with older versions. Apply the limit above the transport, shared by all downloads from one device, so that it also covers an iPhone or Mac downloading from another platform. Then start the 30 s limit only once a slot is held, and show "Waiting for the current download" until then.

**Trade-off.** Downloads from one device drop from two connections to one, so measure the speed over Wi-Fi first. The alternative is to split ranges into smaller pieces and release the slot between them. That keeps two connections, but the slots are first come, first served and two ranges are already queued, so a browse would wait for about two pieces: about two minutes for 32 MiB pieces at 1 MB/s. **Effort:** S for the reserved slot. This fix has not been built or run. **Test:** two instances, a download limited to 1 MB/s, and a browse during it that must succeed.

### REL-10. Android: when the system's time limit stops a long download, it is stored as a manual pause and never resumes by itself
**Medium. TRACED; confirm on an Android 15+ device. Android only.**

**What the user sees.** Android 15 and later limit `dataSync` foreground services to about six hours per day; the app targets SDK 37 (`src-tauri/gen/android/app/build.gradle.kts:33`). A very large book hits the limit. The user returns, "resume automatically" is on, and the download stays paused with no explanation.

**Cause.** `onTimeout` sends `transfers-timeout` (`KiwixTransferService.kt:325-333`), which is handled like a tap on Pause: `src-tauri/src/mobile_service.rs:2010-2016` calls `mobile_pause_transfers` (`2314`), which calls `manager.pause` (`2331`). That records `interrupted = false` (`src-tauri/src/acquisition.rs:1824-1826`). Automatic resume only considers jobs with `interrupted` set (`mobile_service.rs:2046-2047`). Only `transfers-error` produces a message (`2024`).

**Fix.** If a batch holds only `transfers-timeout` events, stop jobs with `Signal::Interrupt` and post a notice such as "Android paused this download. It continues when you open the app." when automatic resume is on, or "Open Kiwix and press Resume to continue." when it is off, which is the default. Keep the Pause behaviour for `transfers-pause`. Longer term, use Android's user-initiated data transfer jobs. **Effort:** S. **Test:** unit-test the event-to-signal mapping; on a device, shorten the limit with `adb shell device_config put activity_manager data_sync_fgs_timeout_duration 60000`.

### REL-11. A push to main cancels a signed release that is still building
**Medium. TRACED.**

`.github/workflows/build.yml:34-36` puts every run on a branch in one group with `cancel-in-progress: true`. Releases run from `main` (lines 44, 156, 294, 399), and pushes to `main` that touch code start the same workflow (27-29). Merging anything during the long macOS and Windows builds stops the release. The draft is created only in the last job, so the result is wasted time, not a broken public release.

**Fix.** `group: native-packages-${{ inputs.release_version || github.ref }}` and `cancel-in-progress: ${{ inputs.release_version == '' }}`. **Effort:** S. **Test:** dispatch a trial release, push a commit, confirm both runs continue.

### REL-12. The prebuilt speech library in Linux and macOS packages is downloaded without a checksum
**Medium. TRACED. Linux and macOS packages; phone builds use the same crate.**

Windows verifies this library against pinned hashes (`scripts/windows-bundle-resources.mjs:11-20`, called at `build.yml:310-317`). Linux and macOS have no such step: the build script of `sherpa-onnx-sys` 2.0.1 downloads an archive and unpacks it with no hash check. `Cargo.lock` covers the crate, not that archive. A replaced or damaged release file would be linked into signed packages.

**Fix.** Reuse the Windows approach: fetch the archive, compare with a pinned SHA-256, and set `SHERPA_ONNX_ARCHIVE_DIR`, which the crate already supports (this review built that way). This also fixes builds behind a company proxy, where the crate's downloader rejects the proxy's certificate. **Effort:** S. **Test:** alter one byte and confirm the job fails before compiling.

### REL-13. No workflow compiles or tests the Android and iOS code
**Medium. TRACED. A documented decision that looks wrong for Android.**

`docs/SANITIZERS-AND-FUZZING.md:67` and `docs/reviews/2026-11-27/PROJECT-REVIEW-REMEDIATION.md:651` record that these tests run only locally. A Kotlin compile error can therefore reach `main` unnoticed. For Android the cost is low: the reviewer compiled the plugin and ran all 14 of its test classes on Linux without a device (**80 tests, all pass**). They were run with JUnit directly: Gradle compiled everything, but its own test task could not finish because Maven Central refused one last download (HTTP 429).

**Fix.** Add a Linux job that writes a minimal `settings.gradle` and runs `:plugin:testDebugUnitTest`, with Gradle caching. For Swift, a syntax check plus the crash-redaction cases also work on Linux; the rest needs a macOS runner, so run it before releases. **Effort:** S for Android, M for iOS. **Test:** a deliberate Kotlin error must fail the job.

### REL-14. A damaged `state.json` stops the desktop app, and it keeps no backup

**Severity:** Low. **Evidence:** REPRODUCED headless. The windowed dialog is TRACED. **Platforms:** desktop. Mobile sets a damaged file aside.

**What the user sees.** "Kiwix could not start", with a parse error. Truncated, empty and zero-filled files all gave exit code 1 on every launch. One message says "restore a known-good backup" (`src-tauri/src/store.rs:2501`), but the app never makes one. The library, bookmarks and notes are out of reach until someone repairs the file by hand.

Normal crashes do not cause this, as the "Checked and found sound" section shows. It needs a disk fault, a sync tool or an outside edit. Refusing to start is a sensible choice, since the file holds the read-only and private settings. Having no copy to go back to is the gap.

**Fix.** After each successful load, copy the file to `state.previous.json`, at most once a day, with the same permissions and atomic write. In the failure dialog offer "Use the copy from <date>", keeping the damaged file beside it.

**Trade-offs.** The copy can hold history the user has since cleared, so clearing history and entering private mode must delete it. An older copy can also bring back old private, read-only or sharing settings, so ask before turning either mode off when restoring. **Effort:** M.

**Test.** Damage the file, start, choose the copy, and check the books and settings return. Clear history and assert the copy is gone.

### REL-15. Monitored folders ignore a good file, and bring back a book the user removed

**Severity:** Low. **Evidence:** REPRODUCED. **Platforms:** desktop.

**Two symptoms.**
1. A second copy of a book is placed in a monitored folder and refused as a duplicate. The user then removes the first copy. The monitored copy is never added: still missing after 50 s, then added within 20 s once its modification time was changed. A restart should also clear it, because the list is held in memory (traced).
2. The user removes a monitored book but keeps the file. It was back in the library 25 s later.

**Cause.** `src-tauri/src/service.rs:2248-2251` remembers every failure except cancellation as if the file were damaged. `should_skip` (`src-tauri/src/watch.rs:152-157`) then ignores the file until its size or time changes. For the second symptom, removal leaves no record that the user chose it. Neither is mentioned in `docs/FEATURES.md` or `docs/STATE_MACHINES.md`.

**Fix.** Return a typed import error and record only damaged-file errors. Clear the log when a book is removed. For the second symptom, save the path and fingerprint as "removed by the user" and skip it until the user adds it again. Or say in the removal dialog that the folder will add it back.

**Trade-offs.** Saved exclusions need a size cap and a way to undo them. **Effort:** S for the first, M for the second.

**Test.** Both sequences above against `reconcile_watched_directory`.

### REL-16. Temporary files from crashes are never cleaned up

**Severity:** Low. **Evidence:** REPRODUCED. **Platforms:** all.

After 40 `kill -9`s during saves, `.state-<uuid>.tmp` files of 0 to 19 KB remained after a normal start, and after a clean quit and another start. They are full copies of the profile, so they hold reading history the user may later clear. That matters more than the space.

**Cause.** `src-tauri/src/store.rs:3992` picks a new random name for each save, and only a failed save removes its file. `src-tauri/src/store.rs:4069` and `src-tauri/src/acquisition.rs:1570` follow the same pattern (traced).

**Fix.** At startup, once the profile lock is held and the profile is writable, delete regular files matching these exact name patterns. **Risks:** match the full UUID pattern and do not follow links. **Effort:** S.

**Test.** Place one matching file and one near-miss, start, and check only the first is gone.

### REL-17. The sharing server crashes the request when a book contains a malformed content type
**Low. REPRODUCED. All platforms that share.**

Two such entries gave the LAN reader a dropped connection and logged `panicked at src/sharing.rs:3770:10 ... InvalidHeaderValue`. The app and other requests carry on. The in-app reader shows the same entries.

**Cause.** `src-tauri/src/sharing.rs:3749-3754` puts the book's text straight into a header and line 3770 unwraps the result. The reader already guards against this (`src-tauri/src/server.rs:1937-1941`). **Fix:** move that guard into a shared helper and use it in both places. **Effort:** S. **Test:** share a book with an entry whose content type holds a control character, and assert a normal response.

### REL-18. Some links that work in the app are "not found" for people reading over sharing
**Low. REPRODUCED for trailing slashes; TRACED for error codes.**

`/dir/Sub/` redirects to the page in the app but returns 404 when shared. The sharing server looks up exact names only (`sharing.rs:3663`); the reader also tries the other slash form (`server.rs:848`, `src-tauri/src/archive.rs:775-796`). The sharing server also reports every read error, including a damaged file or unplugged drive, as 404 (`sharing.rs:3672-3676`). In 450 linked resources sampled from three real books, reader and sharing agreed on every one, so this is uncommon.

**Fix.** Use `EntryLookup::ExactOrTrailingSlash` with the reader's redirect, and return 404 only for "entry not found", otherwise 503. **Effort:** S. **Test:** run one path list against both servers and compare.

### REL-19. Release inputs can change without a code change
**Low. TRACED. Partly recorded: `docs/DEPENDENCIES.md:112-117` already lists the toolchain and action pins as open work (BUILD-11). The Gradle checksum and the missing link to Checks are new.**

- Eight jobs use `dtolnay/rust-toolchain@stable` with no `rust-toolchain` file, and clippy runs with `-D warnings` (`build.yml:81`, `198`; `checks.yml:143`). A new Rust release can break the build or change the compiler used for a release.
- All actions are pinned by tag, not commit, including in jobs that handle signing secrets.
- `src-tauri/gen/android/gradle/wrapper/gradle-wrapper.properties` has no `distributionSha256Sum`.
- The release job needs only the three package jobs (`build.yml:400`); it does not require the Checks workflow to have passed on that commit.

**Fix.** Add `rust-toolchain.toml` with a fixed version, pin actions by commit SHA, following the steps in `docs/DEPENDENCIES.md`; add the Gradle checksum from Gradle's site, and have the release job query the Checks result for `$GITHUB_SHA`. **Effort:** S.

### Two unreliable tests

Neither points to a product fault, but both can fail a build at random.

- `service::tests::restored_completed_maps_reconcile_in_library_but_replacement_requires_a_fresh_explicit_choice` failed 2 of 7 runs inside a larger group and 0 of 15 alone. One `snapshot` call both queues and commits the import, so a quick verification has already passed `Ready` when `wait_for_import` (`src-tauri/src/service_tests.rs:1905`) looks (traced). Fix: accept the committed state, or hold the verifier at a gate.
- `crash::tests::every_redaction_step_is_linear_in_its_input` failed 1 of 4 group runs and 0 of 15 alone. It compares timings on a busy machine. Fix: count work done instead of time.

## Checked and found sound

| Area | What was done | Result |
|---|---|---|
| Rust suite | 1,575 tests in three concurrent parts | 1,558 run and passing, 17 ignored. One PDF test first failed only because the reviewer's copy lacked `node_modules` |
| Browser suites normally skipped | 29 run with Chromium | All pass. The other 2 of the 31 skipped tests were not identified |
| Kotlin plugin | Compiled; 14 test classes, 80 tests, run with JUnit directly | All pass |
| Swift plugin | 26 files parsed; crash redaction compiled on Linux | Parses; all 269 shared redaction cases match |
| Profile saves | 40 `kill -9`s during constant writes | File always valid; no acknowledged entry lost |
| Downloads | 28 rounds, 50 `kill -9`s, segmented and single | All complete with the right SHA-256; no stray files |
| Disk full | Small volumes filled during downloads and saves | Clear refusal, old data intact, recovers when space returns |
| Damaged archives | 370 altered ZIMs through the app, plus 150 through import and integrity check | No panic, crash or hang |
| Fuzzing | 266,159 ZIM and 854,522 index inputs, release build | No panic, none slower than 2 s |
| Tabs and sessions | 30 to 36 tabs, up to 150 rapid switches, backend killed and restarted | No lost tab, no page error from the app, no leak |
| Reader server | Bad ranges, hosts, tokens, headers, traversal and API bodies; 450 real linked resources | Correct refusals, no panic. One path with a NUL byte returns 500 |
| Sharing server | 300 slow connections, malformed requests | Capped and timed out; app stayed at 8 ms |

Read without finding a defect: library file deletion and recovery, import publication, update installation, voice installation, integrity checking, the MCP connector, private sync, nearby discovery, the map manager, sandbox bookmarks, the agent connector and permissions. All vendored patches in `docs/FORKS.md` are still carried.

## Not checked

- **No Windows, macOS, Android or iOS runtime.** Everything ran on Linux. REL-10 needs an Android 15 or later device.
- **Real power loss.** `kill -9` tests process death, not lost disk caches.
- **Real mirrors' ETags** (REL-7). Comparing one file's `ETag` on two Kiwix mirrors would settle it.
- **Large downloads.** The largest download used for fault injection was 60 MB, and 138 MB between two devices.
- **Real Wi-Fi.** Sharing was tested between two instances on one machine.
- **Swift types.** Apart from the crash-redaction file, Swift was parsed but not type-checked.
- **Workflows** were read, not run.
- **Only partly read or not read:** `library_root.rs`, `migration.rs`, `portable.rs`, `spelling.rs`, `exports.rs`, `pdf_export.rs`, `native_pdf.rs`, `kokoro.rs`, `crash.rs`, `reading_data.rs`, `torrent/storage.rs`, `torrent/publication.rs`, edition replace and rollback; Kotlin `NearbyRoutes`, `NativeSpeech`, `ReaderLocation`, `OwnedDocuments`, `DeviceZimScan` and parts of `KiwixMobilePlugin`; Swift `NearbyBluetooth`, `NativeSpeech`, `KiwixMobilePlugin`, `DocumentStorage`, `MobilePolicy`; platform location code. The Rust suite covers the Rust files; no faults were injected there.
