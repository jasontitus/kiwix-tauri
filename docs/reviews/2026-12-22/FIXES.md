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
- New or extended tests cover every row above except the 60-second map limit, the release workflow and the new texts in Settings.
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
- A page that changes its own address while loading still opens at the top, as before.
- A custom catalog that cannot show it is complete, such as a single file, now gets the "not every catalog could be checked completely" message. A catalog address that rejects unknown parameters fails the check for newer books unless it already contains `count`.
- Covers are fetched in private mode and on metered connections, as the catalog itself already is. Only cards near the screen load theirs.
- `localswarm_inspect` can still hold the same lock while it waits for a nearby device.
- Still open from these findings: undo for reading list removal (USE-5), a starter row in Discover (USE-3), and other dialogs whose first focus may land on Close (USE-2).
