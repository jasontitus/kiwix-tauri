# First group of fixes, 2026-12-22

The seven small fixes that the [review](README.md) suggested doing first, plus one defect found on the way. Base: `482b0fa`.

| Finding | What changed for the user | Where |
|---|---|---|
| REL-1 | A stalled map or cover server no longer holds up saving a setting, private mode or anything else. The map list gives up after 60 seconds | `service.rs`, `service/dispatch.rs`, `maps.rs` |
| Covers (new) | Catalog covers load in Discover. They never did: the app left out a value the service requires, and the refusal was hidden. Two load at a time, so slow covers cannot hold up the app | `api.ts`, `components/UI.tsx` |
| REL-4 | Pages that build their content after loading return to the saved position, and a position reached only because the page was still short is not saved over it | `reader-bridge.js`, `components/Reader.tsx` |
| REL-11 | A push to `main` no longer cancels a signed release that is being built | `.github/workflows/build.yml` |
| USE-1 | The check for newer books reads the whole Kiwix catalog. It says so when it finds nothing newer, or when a catalog could not be read completely | `catalog_index.rs`, `components/AdvancedSettings.tsx` |
| USE-2 | Search opens ready for typing | `components/UnifiedSearch.tsx` |
| USE-3 | Discover keeps the catalog's own order ("Catalog order") until the user picks another | `components/Catalog.tsx` |
| USE-5 | Highlights and comments can be searched and are shown in the reading list. Removal warnings mention them | `components/Collections.tsx`, `components/UnifiedSearch.tsx`, `highlight-text.ts` |

## Checked in the running app

Linux, headless service, Chromium. One run per row unless noted. The first two rows were sent straight to the service.

| Check | Before | After |
|---|---|---|
| Save a setting with the map and cover servers stalled | 38.5 s | 0.01 s |
| Another command sent during that save | 38.3 s | under 0.01 s |
| Turn on private mode from the Discover page with 48 covers stalled | covers refused at once | 0.01 s |
| Position 6000 on a page that builds itself late, after two restarts | 0, and 0 saved | 6000 |
| Catalog covers in Discover, live Kiwix catalog | none | every request returned a picture (10 of 10), and all 8 visible cards showed one |
| Newer edition of an August 2026 book, live Kiwix catalog | none found, 10 entries read | October 2026 edition found, 3,706 entries in 8 pages |

## Tests

- `npm test` with Chromium: 598 pass, 0 fail, 2 skipped. An earlier run had two browser timeouts while another copy of the project was rewriting the shared build cache; both files pass alone and in the full repeat.
- Rust library: 1,561 pass, 0 fail, 17 ignored. Clippy reports no warnings.
- `npm run check`, type checking and the production build pass.
- New or extended tests cover every row above except the 60-second map limit, the release workflow and the new texts in Settings. For REL-4 they covered only the position logic, not the page events that drive it; the second group closes that gap.
- Put back to the old code, `service.rs`, `api.ts`, `Reader.tsx`, `UnifiedSearch.tsx`, `Catalog.tsx` and `Collections.tsx` each make their tests fail.

## Independent review

An independent reviewer tried to break the changes in three passes. The first found no regression. The second found one, caused by a fix for the first pass: with covers loading at last, a stalled cover server used up all of the browser's connections in headless mode. Findings and outcomes:

| Finding | Outcome |
|---|---|
| A page still growing after 10 seconds could save its temporary position | Fixed, with a test |
| Catalog covers never load | Fixed, with a test |
| A long page rebuilt by its own script just after opening lost its position (also before this change) | Fixed for two seconds after the position is reached, with a test |
| An archive that replaces the browser's timer function stopped the restore | Fixed |
| A feed that gives its total on one page only could count as completely read | Fixed, with a test |
| The "…" of an English highlight was at the wrong end in Arabic | Fixed |
| The private-mode test would hang instead of failing | Fixed |
| The reading list's search hint does not mention highlights | Left. New wording would replace existing translations with English |
| Scrolling that sends no input event, such as from a screen reader, was pulled back while a page was still growing | Fixed, with a test |
| Stalled covers blocked every command from the page in headless mode | Fixed, with a test. At most two covers load at a time, and covers whose card is gone are skipped |
| The reader's half of the position fix and the highlight search in the Search dialog had no test | Tests added |
| A page that gets shorter after the 10-second wait can still save the top as its position | Left. Rare |
| A script that empties, measures and refills a page in one step can still save the top | Left. Same as before this change |
| Covers being loaded during some session changes stay blank until the card is shown again | Left. Only decoration is affected |

The third pass found no defect in the code and cleared the batch. It tried 300 random sequences against the cover queue and repeated the scrolling and stalled-cover checks in Chromium. The two tests it asked for were added afterwards.

## Known limits

- A custom catalog whose total counts entries without a download link is always reported as not completely checked.
- Two stalled covers delay the other covers until they time out, up to about a minute. The app's own commands are not affected.
- Only Linux was exercised. The code that only compiles for phones was read, not built, and the reader was tested in Chromium, not in the web views of macOS, iOS, Android or Linux.
- The release workflow change follows GitHub's documented rules. No release was run.
- New wording is English in every other language until it is translated.
- The first check for newer books downloads the whole catalog list, about 4.5 MB for Kiwix. On a connection slower than about 10 KB/s it ends as not completely checked. Later checks are much smaller.
- The 60-second map list limit also stops a slow download that is still making progress. Before, only 90 seconds of silence did.
- A page that changes its own address while loading still opens at the top, as before.
- A custom catalog that cannot show it is complete, such as a single file, now gets the "not every catalog could be checked completely" message. A catalog address that rejects unknown parameters fails the check for newer books unless it already contains `count`.
- Covers are fetched in private mode and on metered connections, as the catalog itself already is. Only cards near the screen load theirs.
- `localswarm_inspect` can still hold the same lock while it waits for a nearby device.
- Still open from these findings: undo for reading list removal (USE-5), a starter row in Discover (USE-3), and other dialogs whose first focus may land on Close (USE-2).

# Second group: downloads and a second review, 2026-12-22

Base: `92465c1`. The owner asked for the download fixes, and then for an adversarial review of all changes.

| Finding | What changed for the user | Where |
|---|---|---|
| REL-2 | On a computer, a download whose server cannot be reached waits and continues by itself. It shows "Waiting for the download server" with the reason, and lets other downloads go ahead. It fails only after at least a day of attempts without any progress. On Android it becomes an interrupted download that shows the reason, and the app resumes it when automatic resuming is on. Catalog downloads on iOS still fail as before | `acquisition.rs`, `acquisition/transfer.rs`, `segments.rs`, `http_meta.rs`, `Downloads.tsx`, `download-state.ts` |
| REL-3 | One error page or odd refusal from the server no longer discards what is already downloaded | `acquisition/transfer.rs`, `segments.rs` |
| Progress (new) | The progress bar no longer jumps back every five seconds, the first time to 0% | `acquisition/segments.rs` |

An independent reviewer who had not seen the first group reviewed all of it. No finding loses data compared with before the changes. Findings and outcomes:

| Finding | Outcome |
|---|---|
| Undoing REL-4's connections to page events failed no test | Fixed. `test-reader-scroll-browser.mjs` runs the whole script in Chromium. Removing each of seven pieces makes it fail |
| A window that gets taller while a page is still building lost the saved position | Fixed, with a test |
| "Remove bookmark" in the reader deleted highlights and comments without a warning (also before) | Fixed. It asks when there is a note, tag or highlight to lose, with tests |
| The new deletion warnings replaced translated ones with English | Fixed. The translated sentence stays and the number of highlights is added |
| The Search dialog did not show which highlight matched | Fixed, with a test |
| The cost of the full catalog check and the effect of the map limit on slow connections were not written down | Added to the known limits above |

A second independent reviewer then tried to break the download changes and the fixes above. It found no wrongly published file and no mixing of versions. Findings and outcomes:

| Finding | Outcome |
|---|---|
| One refusal naming another size, such as from an empty file on a mirror, still discarded everything kept | Fixed, with tests. The server must repeat it on every quick retry, for about 80 seconds, and a size too small for an archive never counts. The same now holds for one full reply with an unchanged validator |
| The first version of that fix still believed one such answer when it came right after an outage | Fixed, with a test |
| Waiting hid the reason, also for a wrong address or certificate | Fixed. The reason and the server's name are shown, and are part of the final error |
| On Android the reason was lost | Fixed, with a test of the shared code on Linux |
| The text for phones was wrong for iOS catalog downloads | Corrected. The behaviour is unchanged and still open |
| The progress bar still jumped back while a server stalled | Fixed, with a test |
| Time behind other downloads, and on Windows time asleep, counted towards the day | Fixed. Attempts are counted instead of time |
| Declining the reader's removal question lost the keyboard focus, and an unsaved note was dropped without asking | Fixed, with tests |
| An app update refused during a download said only "Finish or cancel" | "Pause" added |
| A long highlight had no limit in Search | Limited to two lines |

The reviewer checked the fixes twice more and cleared the final code for pushing. This record's test results and one line of the limits below, which the reviewer worded, were added afterwards.

## Tests of the second group

- Rust library: 1,570 pass, 0 fail, 17 ignored. Clippy reports no warnings.
- `npm test` with Chromium: 612 pass, 0 fail, 2 skipped. `npm run check`, type checking and the production build pass.
- In the running app on Linux, with a local server: two downloads outlasted a server that was cut off for about 80 seconds, and a third outlasted error pages sent as the archive. A fourth got one refusal from an "empty" file. All four finished without a click, with one full request each and identical files. A wrong address shows its reason.

## Known limits of the second group

- When a server never answers, the wait before giving up can take up to about three days.
- A wrong address also waits, because the app cannot tell it from being offline. The reason on the row names the server.
- A download that loses its connection still fails at once when its server sends neither `ETag` nor `Last-Modified`.
- A single-stream download starts over when the server answers with the whole archive. A segmented one does so at once when that answer carries another validator, for example from a mirror with a different `ETag`.
- A waiting download delays an app update until it is paused, cancelled or finished.
- If automatic resuming is off, or the app stays open, an interrupted download on Android waits for Resume.
- Android, iOS, macOS and Windows were not run. A full day of waiting and a sleeping laptop were not tried.
