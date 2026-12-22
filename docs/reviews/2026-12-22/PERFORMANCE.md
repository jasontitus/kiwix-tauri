# Performance review, 2026-12-22

Reviewed commit: `cdfbf18`. One reviewer measured a release build, mostly with real Kiwix books, and built prototypes for the main fixes. The integration owner opened the cited code for every finding and confirmed the cause, but did not repeat the measurements. See [README](README.md) for method, coverage and priorities.

## Verdict

The storage, search and server layers are fast. On real Kiwix books an article's HTML is served in 2 to 4 ms, an image in about 1 ms, and the first full-text search of a 710,000-article book takes about a third of a second.

The time a reader notices is spent in the app's own wrapper around the article. When an article is opened from the library, search, history or a restored tab, it stays invisible until the whole page has parsed and the browser has fired `load`. On a large article with a phone-like CPU that is about 2.2 s, and a small prototype cuts it to about 0.45 s. Choosing a dark, sepia or light reader theme roughly doubles the wait, because of repeated walks up the page tree. The same prototype approach removes most of that.

The other large cost is adding or checking an archive. The app decompresses every cluster after the checksum has already matched, which is 88% of the CPU time on a 2.8 GB book. On phones this runs on one thread, and it will be slow for very large archives.

PERF-1, PERF-2 and PERF-3 matter most; the README suggests an order. The other three are Low.

## Summary

| ID | Problem | Severity | Measured now | With prototype | Effort |
|---|---|---|---|---|---|
| PERF-1 | An opened article stays blank until the whole page has loaded | High | 2,221 ms (1.44 MB article, 4x) | 445 ms | M to L |
| PERF-2 | Adding or checking an archive decompresses all of it after the checksum matched | High on phones, Medium on desktop | 24.6 s; 59.9 s on one thread (2.83 GB) | 7.3 s | S to M |
| PERF-3 | Dark, sepia and light themes roughly double opening time | Medium | 4,818 ms (dark, 4x) | 2,592 ms; 614 ms with PERF-1 and a deferred pass | S to M |
| PERF-4 | Searches reopen archives when there are more than the cache holds | Low | 28 and 37 ms per suggestion | 0.6 and 0.5 ms with the desktop limit | M |
| PERF-5 | A running search blocks articles and images from the same book | Low | 188 and 193 ms | 8.5 and 8.8 ms | M |
| PERF-6 | Each article visit rewrites the profile and reloads the library state | Low | 24 ms and a 2.55 MB reload (10,000 entries) | not built | S / L |

"4x" means the browser's CPU was slowed four times to approximate a phone. **Effort.** S: under half a day. M: one to two days. L: more.

## Method and how to read the numbers

- **Machine.** Shared 4-core Linux container, other reviewers active. Load average was 0.7 to 2.5 for the numbers below unless a line says otherwise. Values are median [minimum to maximum].
- **Binary.** Release build of the headless app in a separate target directory (16 codegen units, no link-time optimisation), so the shipped build may be slightly faster. No figure below comes from a debug build.
- **Browser.** Chromium through Playwright, 400x800, with the CPU throttled 4x ("4x") to approximate a phone. This is not Android WebView or WKWebView, and no device was used. Trust the ratios more than the absolute times.
- **Real books** (checksum-verified Kiwix files): `wikipedia_en_100_2026-08` (318 MB), `wikipedia_en_chemistry_nopic_2026-10` (138 MB, 57,915 articles), `wikipedia_en_football_nopic_2026-10` (2.83 GB, 710,067 articles), `ray-charles_maxi_2026-10`, and an Arabic chemistry book.
- **Synthetic data** was used only where stated: the 302-book library, the large history profiles, the delayed-image page and the many-archive fan-out.
- **Prototypes** were made in scratch copies. The Rust ones are switched by an environment variable inside one binary, so before and after share a build.
- **Installed.** pip, in a private virtual environment: libzim 4.1.0, pillow 13.0.0, numpy 2.5.5. apt: hyperfine, zim-tools, linux-tools-generic (perf). The repository was not changed.

The prototypes are kept as patches in [prototypes](prototypes/). They are evidence, not finished changes. The measuring scripts were not kept.

## Findings

### PERF-1. An opened article stays blank until the whole page has loaded

**Severity:** High. **Evidence:** MEASURED, with a working prototype. **Platforms:** all; worst on phones.

**What the user sees.** They tap a search result or library entry and look at an empty reader while a complete, readable page is already in the browser. Following a link inside an article is not affected, because the previous page stays painted.

Time from setting the frame's address to the article being visible, real books, release, original theme:

| Article | CPU | Now | Prototype | n |
|---|---|---|---|---|
| Lady_Gaga (1.44 MB, 15,824 elements) | 4x | 2,221 ms [1,931-2,736] | 445 ms [395-537] | 5 |
| Lady_Gaga | unthrottled | 514 ms [498-538] | 190 ms [176-241] | 5 |
| Particulate_matter, chemistry (1.51 MB, 15,059 elements) | 4x | 3,321 ms [2,561-4,790] | 605 ms [525-730] | 5 |
| Ray_Charles (423 KB); load 4-6; prototype also has the PERF-3 fix | 4x | 1,563 ms [1,221-1,569] | 516 ms [498-669] | 3 |

Most articles are far smaller (median 0.25 to 50 KB depending on the book) and gain less.

**A slow page can also be reported as broken.** If `load` takes more than 20 s, the reader shows "The archive did not respond to the secure reader connection. Reload the article to try again." This was REPRODUCED once with a synthetic page whose images were delayed by 40 s. The page itself had finished parsing after 52 ms. The prototype showed the same page after 73 ms. The delay was artificial. No real book was seen to reach 20 s.

**Cause.**
1. The frame has the class `is-pending` until it is ready (`src/components/Reader.tsx:7177`), which hides it (`src/components/reader.css:139`).
2. On a first open, only the frame's `load` event starts the handshake: `Reader.tsx:7187` and `7206`, then `admitDocument` at `2023`. The bridge has announced itself much earlier, but nothing acts on that announcement.
3. The bridge then waits for the document to finish parsing before it sends `ready` (`src/reader-bridge.js:4123-4125`).
4. Only `ready` reveals the frame (`Reader.tsx:4111`). The 20 s timer is at `Reader.tsx:5438-5456`.

**Fix** (step 1 is not safe on its own; see Risks) ([perf-1-early-paint.patch](prototypes/perf-1-early-paint.patch), about 10 lines).
1. When navigation starts, mark the session as waiting for its bridge: `pendingInit.current = session.sessionId`. The bridge's own announcement then triggers `reader-init`. Keep `load` as the fallback, and skip it if this frame was already admitted.
2. When the shell accepts `reading-pan-bind` (`Reader.tsx:3742-3765`), the bridge is authenticated and the theme is applied. Reveal the frame there with `setHeldPaint(session.frameId)`, unless a saved scroll position must be restored.

**Risks and trade-offs.**
- **Step 1 is not safe as prototyped.** It accepts an announcement before the new document has committed. Until then the outgoing page is still in the frame, and `Reader.tsx:1021-1026` notes that archive script can forge an announcement. A forged or late one would send `reader-init`, with the session ID and, where offered, the photo secret, to the old page. That page could also bind first, which would disable gestures for the new one. Waiting for `load` prevents this today. Tie the early admission to the new document, for example with a one-time value served only to the frame's own navigation, before using this. The attacker is limited to the same book on the same origin. This is traced, not reproduced.
- Page zoom and "expand sections" are applied only after `ready`, so readers who use them would see the page shift after an early reveal. Serve both with the page, as the theme and font already are.
- The page can be seen and touched before find, read-aloud and similar commands are available. Those must keep waiting for `ready`.
- `reader.css:140` says the frame is kept non-interactive until `ready`, on purpose. The early reveal changes that decision, so the security reviewer should confirm it.
- Articles with a saved position gain only from step 1.
- The final screenshots were identical with and without the prototype.

**Effort:** M to L, mostly the admission design, review and tests.

**Testing.** The existing suites that ran against the prototype passed: frame admission (39), history, document identity, fresh document, live export. The admission harness needed the new ref added. Four `reader-video-capability` tests failed because their extracted-source harness does not define `tabRef`. Add a browser test that delays one image by 25 s and asserts that the text is visible within 1 s and no error appears. Check on Android WebView and iOS.

### PERF-2. Adding or checking an archive decompresses all of it after the checksum has already matched

**Severity:** High for multi-gigabyte archives on phones, Medium on desktop. **Evidence:** MEASURED on Linux; the phone times are INFERRED. **Platforms:** all. Android, iOS, 32-bit systems and machines with fewer than four processors use one thread.

**What the user sees.** A finished download, or a file they add, sits at "Verifying…" for a long time. In the integrity panel the bar reaches 100% and stays there with "Checking archive structure…" for most of the run.

On phones the wait also has to be sat through. Moving the app to the background cancels a manually added archive's check (`src-tauri/src/mobile_service.rs:1904`), and the user is told to add it again (`src-tauri/src/imports.rs:80-81`). This was read in the code (TRACED), not run.

Import time, release, real books:

| Book | Now, 4 threads | One thread (the phone path) | Prototype | n |
|---|---|---|---|---|
| football, 2.83 GB | 24.6 s, 63.6 s CPU | 59.9 s | 7.3 s | 1 each |
| chemistry, 138 MB | 1.29 s [1.16-1.39] | 3.20 s [2.73-3.55] | 0.44 s [0.41-0.44] | 5 |
| en_100, 318 MB | 1.03 s [0.96-1.08] | 1.01 s [0.95-1.08] | 0.77 s [0.76-0.81] | 5 |

In an earlier integrity-panel run on football, under higher load, the checksum took about 6 s of a 37.4 s run. The bar was full for the other 31 s.

**Extrapolation, not a measurement.** Scaling football's decoding by size, a 100 GB text-heavy archive needs roughly 1,900 to 2,000 CPU-seconds: over 30 minutes on one core of this machine, and longer on a phone core. Picture-heavy archives cost less per gigabyte, as en_100 shows.

**Cause.**
1. `check_integrity_cancellable` first hashes the whole file (`src-tauri/src/archive.rs:908-953`), then runs the structure check (`archive.rs:1484`).
2. The structure check ends in `clusters::check` (`src-tauri/src/archive_metadata.rs:371`), which decodes clusters to confirm that each blob number exists (`archive_metadata/clusters.rs:69`). The single-thread rule is at `clusters.rs:21-31`.
3. Both import paths use it: `src-tauri/src/imports.rs:102` and `774`.
4. Progress covers only the hash. For downloads, `verified_bytes` and `verified_total` are published (`imports.rs:791-792`), but the interface never reads them. They appear only in `src/types.ts:401-402`, and `src/components/Downloads.tsx:1444` shows plain "Verifying…".
5. A download is also read once more before import, for its SHA-256 (`src-tauri/src/acquisition/transfer.rs:836`, or `acquisition/finalize.rs:386` after a restart).

**This is a recorded decision, and it looks like the wrong default.** `docs/ARCHITECTURE.md` describes the full check, and the four-thread version was added to win back desktop time. The phone path was left serial. `docs/ANDROID_PERFORMANCE.md:64` already warns that structural checks can be a significant part of the wait, and line 76 asks for progress during checking. Line 70 argues the other way: structural checking "catches a different class of problems, including malformed recipes/archives whose hashes still match", and it hopes to cut repeated work "without dropping validation". An MD5 match shows that the file is intact, not who made it: anyone can recompute it. For a catalog download the published SHA-256 has also matched, so decoding can then only find a fault that the publisher shipped, by mistake or on purpose. A bad blob number is also rejected when it is read (`BadBlobIndex` in zimru's `cluster.rs:249` and `322`).

**Fix.**
1. For a download whose published SHA-256 matched, check the tables, directory entries and cluster offsets, but do not decode. Extend this to files the user adds only after the test below. Keep the full check for maps built on the device and before an edition is replaced, because a bad cluster found later could come after the old edition is gone. The prototype ([perf-2-perf-5-rust.patch](prototypes/perf-2-perf-5-rust.patch), switch `A`) is broader: it skips decoding for every caller, including maps, replacements and the user-requested check, so it shows the time saved, not the finished rule.
2. Keep the full decode for the user-requested integrity check.
3. Give the structure stage its own progress (clusters done out of total), and show the import's existing byte progress in Downloads.
4. Later: compute SHA-256 and MD5 in one pass for downloads, which saves one full read.

**Risks.** A publisher's bad blob reference would show up as an error on one article instead of a refused import. An MD5 match shows the file is intact, not that it is trustworthy. Untrusted files already depend on the bounded reader at read time, and that must stay.

**Effort:** S for step 1, S to M for step 3, M for step 4.

**Testing.** Before adopting this, build altered archives with a recomputed MD5 and read them through the reader, search and sharing. The damaged-archive runs in this review had the full check in place at import, so they do not show that reading is safe without it. Keep the corrupt-checksum, bad-offset and bad-directory import tests. Move the bad-blob test to the explicit check, and add a read-time test for it. Assert that structure progress increases. Time the import on a real phone with a book of at least 2 GB.

### PERF-3. Dark, sepia and light reader themes roughly double article opening time

**Severity:** Medium. **Evidence:** MEASURED, with prototypes. **Platforms:** all; needs a non-default reader theme (the default is "original", `src-tauri/src/store.rs:571`).

**What the user sees.** With the dark reader theme, large articles take about twice as long to appear, and the page is busy for seconds.

Dark theme, real books, release, 4x:

| Article | Variant | Visible | Script time | n |
|---|---|---|---|---|
| Lady_Gaga | now | 4,818 ms [3,959-5,494] | 3,952 ms | 4 |
| Lady_Gaga | theme fix only | 2,592 ms [2,323-3,876] | 1,688 ms | 4 |
| Lady_Gaga | theme fix, deferred pass and PERF-1 | 614 ms [535-639] | 1,434 ms | 4 |
| Particulate_matter | now | 5,667 ms [4,581-6,270] | 4,742 ms | 3 |
| Particulate_matter | theme fix only | 2,761 ms [2,607-3,641] | 2,622 ms | 3 |
| Particulate_matter | theme fix, deferred pass and PERF-1 | 742 ms [477-787] | 2,411 ms | 3 |

For comparison, Lady_Gaga in the original theme becomes visible in 2,221 ms with 789 ms of script. Unthrottled, dark takes 874 ms against 538 ms (n=3).

**Cause.** To avoid recolouring video and canvas wrappers, `insideThemeOpaque` (`src/reader-bridge.js:2597`) climbs from an element to the root. It is called for every element, from four places: `2723`, `2882`, `3024` and `3064`. The cost is elements times depth, several times over, on pages that usually have no video at all. The observer also queues content while the page is parsing (`3059-3078`), and the whole body is queued again when parsing ends (`3127`).

A smaller version of the same problem affects every theme: the media observer runs `querySelectorAll("video")` on each added node (`520-526`, called at `546`). On a synthetic 30,000-element page, measured earlier under heavier load (n=5), this accounted for most of the bridge's 359 ms of script at 4x, against 51 ms with the check below.

**Fix** ([perf-3-theme-walk.patch](prototypes/perf-3-theme-walk.patch)).
1. Keep live `video` and `canvas` collections. While both have been empty for the whole page, skip the ancestor walks and the per-node video search. Make the flag sticky, because a wrapper can outlive its video.
2. In `enqueueThemeSubtree`, walk ancestors once for the root. Descendants need only test themselves.
3. Optional ([perf-3-theme-walk-deferred.patch](prototypes/perf-3-theme-walk-deferred.patch)): while the page is parsing, colour only the visible part, then do one full pass afterwards.

**Risks.** Theme marks matched once the page had settled (192 now, 193 with step 3). With step 3 the pass finishes later, so a fast scroll straight after opening could briefly show uncoloured content. Steps 1 and 2 do not change timing in that way.

**Effort:** S for steps 1 and 2, M with step 3.

**Testing.** With steps 1 and 2, the theme-boot (28), read-aloud (25), sensor (9), preview (12) and storage (16) tests passed. Step 3 breaks reader-video-capability tests 6 to 9, which assume scanning happens during loading, so they need new expectations. Add a test with a video inserted late, and a counter that limits ancestor steps on a deep 10,000-element page.

### PERF-4. With more archives than the open-file cache holds, every search reopens them

**Severity:** Low. **Evidence:** MEASURED; the phone limit was simulated on Linux. **Platforms:** phones with five or more archives, desktops with more than 16.

**What the user sees.** Suggestions and searches across all books lose their warm state on each keystroke.

- **Real books, five archives, cache limited to 4 as on phones, two runs of 15 each:** suggestions took 28 and 37 ms, against 0.6 and 0.5 ms with the desktop limit. Combined search took 227 and 206 ms, against 123 and 159 ms, with wide overlap. Memory was lower with the small cache: 119 to 136 MB against 252 to 260 MB.
- **Synthetic tiny archives, desktop limit of 16, n=5, heavier load:** combined search took 2.7 ms for 16 books, 29.5 ms for 64 and 327 ms for 300.

**Cause.** The limits are 4 and 16 (`src-tauri/src/service.rs:68` and `70`), and the least recently used archive is dropped (`service.rs:1837-1838`). Visiting N+1 books in a fixed order through an N-slot cache misses every time.

**Fix.** Keep the small limit for decoded data, but hold the cheap parts (file handles, header, title index) for more archives, for example 16 on phones. A simpler option is to raise the phone limit and set a memory budget.

**Risks.** Memory and file handles on low-end phones; measure there first. **Effort:** M. **Testing:** count archive opens over two identical searches of five books. The second should open none.

### PERF-5. A running search blocks articles and images from the same archive

**Severity:** Low. **Evidence:** MEASURED, with a prototype. **Platforms:** all.

**What the user sees.** A page or image can stall while a search of the same book is running, for example with two windows or when searching inside a book that is still loading images. The search surfaces cancel searches they have replaced, which limits how often this happens.

Real football book, release, n=12 per run, two runs each:

| | Article alone | Article during a full-text search |
|---|---|---|
| Now | 6.5 and 6.3 ms | 188 ms [68-355] and 193 ms [73-312] |
| Prototype | 5.4 and 5.9 ms | 8.5 ms [3.9-11.6] and 8.8 ms [3.5-17.5] |

The article waits for the whole search. Peak memory was about the same: 136 and 150 MB now, 143 and 153 MB with the prototype.

**Cause.** Search takes the archive's single reader lock for its full duration (`src-tauri/src/archive.rs:1417` and `1426`; the lock is at `1109`). `docs/ARCHITECTURE.md` records the one-at-a-time rule, which limits decompression memory, but not this side effect.

**Fix.** Search already has its own lock (`src-tauri/src/archive_search.rs:462`). Do not hold the reader lock while walking the index. Take it only while decoding text for excerpts.

**Risks.** The prototype (switch `C` in [the same patch](prototypes/perf-2-perf-5-rust.patch)) drops the reader lock from search completely, so a search and an article could decode at the same time and exceed the intended memory limit on phones. The narrower version above avoids that, and has not been built. **Effort:** M. **Testing:** hold a search open in a test and assert that an article read completes.

### PERF-6. Every article visit rewrites the whole profile and reloads the whole library state

**Severity:** Low; noticeable only with a very long history. **Evidence:** MEASURED on synthetic profiles. **Platforms:** all.

**What the user sees.** Nothing with a normal profile. With the maximum 10,000 history entries, 500 bookmarks and 40 tabs, each article open adds background work that can cause a small stutter.

| Step | 1,000 entries | 10,000 entries |
|---|---|---|
| Record the visit (n=20, two runs) | 5.9 and 6.6 ms | 24.3 and 24.0 ms |
| Fetch the full state (n=12; load 6-7) | 18.9 ms | 94.6 ms, 2.55 MB |

In the interface at 4x, one refresh used 207 ms [150-305] of main-thread time with the heavy profile, against 60 ms [41-98] with the five-book profile (n=8). The longest single block was typically 55 ms.

**Cause.** A new visit uses the durable update (`src-tauri/src/service/dispatch.rs:1007`), which writes the entire state file (`src-tauri/src/store.rs:3984`). It then announces a library change (`dispatch.rs:1055`), and the shell reloads everything (`src/App.tsx:2095` and `1027`).

**Fix.** Send a small "history changed" event with the new entry instead of a full refresh. Moving history to its own append-only file would remove the rewrite. Switching the visit to the existing delayed write (`update_browsing`) is simpler but helped less: 12.7 and 20.0 ms at 10,000 entries, against about 24 ms. It could also lose up to 5 s of history in a crash.

**Effort:** S for the event, L for a separate file. **Testing:** assert that opening an article sends no `snapshot` request and that the history list still updates in every window.

## Checked and found sound

All release builds. Real books unless marked. The search and startup figures were taken earlier under heavier load (about 4 to 7), so they are pessimistic.

- **Serving.** `open_article` 1.1 to 1.3 ms. HTML 4.1 ms for Lady_Gaga and 2.1 to 2.2 ms for two others (n=10). 200 images took 43 ms in total with six at a time (n=5).
- **Full-text and title search.** On football, a warm full-text search took 33 to 70 ms, the first one 304 to 364 ms, and suggestions 8 to 72 ms. Replacing a long search took 6.6 ms [3.2-12.2] (n=6).
- **Spelling index.** Built in 0.1 s for en_100, 0.3 s for chemistry and 8.0 s for football (one core, 192,594 words). Process memory stayed at or below 84 MB (n=1 each).
- **Startup at 4x** (n=5). The library was visible after 1,072 ms [830-1,116] with real books, 1,567 ms with 302 synthetic books and 1,402 ms with a 10,000-entry synthetic history.
- **Idle cost.** About 1 ms of CPU per second and 8 wakeups per second, with or without the shell open. The open shell made five API calls in 20 s.
- **Long lists** are paged at 50, so large libraries do not flood the page.
- **Scroll position saves** are already grouped, and the download journal is rate-limited.
- **The integrity check** opens its own archive handle, so it does not block reading.

## Not checked or not verified

- **No phone, Android WebView, WKWebView or WebView2 was measured.** This matters most for PERF-1 (early paint behaviour) and PERF-2 (single-thread time).
- **No archive larger than 2.83 GB was tested.** The 100 GB figure is an extrapolation.
- **Football import times are single runs.** The five-run chemistry result shows the same pattern.
- **Storage here is fast.** SD cards and slow phone storage could make the repeated full reads in PERF-2 matter more than the decoding.
- **Typing latency** in the search box was not measured; the test script could not reach the field, which may be the focus problem in [USE-2](USABILITY.md).
- **Battery use, read-aloud, local sharing, torrents and maps** were not profiled. The desktop session snapshot (`src-tauri/src/service.rs:1219-1247`) writes at most once per second during saves. That code was read but not timed, because headless mode has no windows.
- **The prototypes are evidence, not finished patches.** They have not had the independent review that `AGENTS.md` requires.
