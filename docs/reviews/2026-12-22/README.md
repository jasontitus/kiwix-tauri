# Repository review, 2026-12-22

A review of kiwix-tauri for reliability, usability and performance, with proposed fixes. Reviewed commit: `cdfbf18` (`main`, 2026-12-12), clean tree. No application code was changed.

| Document | Findings | High | Medium | Low |
|---|---|---|---|---|
| [Reliability](RELIABILITY.md) | 19 | 2 | 11 | 6 |
| [Usability](USABILITY.md) | 22 | 5 | 13 | 4 |
| [Performance](PERFORMANCE.md) | 6 | 2 | 1 | 3 |

**Update:** the seven small fixes in the first group below are done, and so is the downloads group (REL-2, REL-3, REL-5, REL-6 and REL-7). [FIXES.md](FIXES.md) records them. The three review documents still describe `cdfbf18`, before the fixes.

## In short

The foundations are strong. Saved data survived random kills and full disks, about 520 damaged archives caused no crash, and the storage, search and server layers are fast.

The problems are around the edges of that core:

1. **Bad networks.** A stalled server can freeze the app, a short outage stops a desktop download until someone presses Retry, and one wrong server reply can discard everything downloaded so far.
2. **First steps.** The search box ignores typing, Discover buries Wikipedia, being offline shows developer errors, and the check for newer books reads 10 of 3,706 entries.
3. **Waiting on the app's own work.** Large articles stay blank for seconds on a phone-like CPU although the page is ready, and adding a large book decompresses all of it after its checksum has already matched.

## Suggested order

**First: small fixes with a large effect.** Each is under half a day unless noted.

| Fix | Why first |
|---|---|
| [REL-1](RELIABILITY.md) app freeze | Two names missing from three lists, a short admission lease and a timeout |
| [REL-4](RELIABILITY.md) reading position erased | Recent regression that loses saved data |
| [USE-1](USABILITY.md) newer books check | A README feature that finds nothing and reports the whole catalog as checked |
| [USE-2](USABILITY.md) search focus | The main search loses what people type |
| [USE-3](USABILITY.md) Discover order | The sort change alone; the starter row is later work |
| [USE-5](USABILITY.md) highlights | Search and the removal warning; undo is later work |
| [REL-11](RELIABILITY.md) cancelled releases | Two workflow lines |

**Second: downloads, as one piece of work.** [REL-2, REL-3, REL-5, REL-6 and REL-7](RELIABILITY.md) all touch the transfer code. Start with a typed error that separates "cannot reach the server" from "this download is wrong". REL-2 and [USE-4](USABILITY.md) both need it, and USE-4's new wording would otherwise break the existing retry check, which matches on message text.

**Third: speed.** Start with [PERF-3](PERFORMANCE.md) steps 1 and 2, which carry the least risk. PERF-1 and PERF-2 gain the most, but each needs a decision first (below). Do REL-4 before PERF-1, because both change how a saved position is restored.

**Then:** the remaining Medium findings, starting with the small ones (USE-7, USE-9, USE-10, USE-12, USE-13, USE-14, REL-10, REL-12).

## Decisions for the owner

These proposals reverse or question a choice already recorded in the repository.

| Decision | Recorded choice | Recommendation |
|---|---|---|
| REL-6 (approved and done, 2026-12-22) | Kept bytes stay with their mirror (ACQ-6, 2026-11-27) | Change it. Kiwix Metalinks publish a hash for every 4 MiB piece |
| REL-13 | Android and iOS tests run locally only | Change it for Android. The plugin tests ran on Linux without a device |
| PERF-1 | The article frame stays non-interactive until its `ready` message | Allow an earlier reveal, but only with an admission tied to the new document. The prototype's shortcut could hand `reader-init` to the outgoing page |
| PERF-2 | Imports decode every cluster | Skip it for downloads whose published SHA-256 matched. Keep it for maps built on the device, edition replacement and the user-requested check |
| USE-8 | Phone navigation hides its labels | Use five labelled items |
| USE-7 | New profiles start in English (no reason found on record) | Follow the device language where the translation is good enough |

## Method

- **Reviewers.** Four independent reviewers worked in parallel from the same brief: two on reliability, one on usability, one on performance. They read the earlier reviews first and were told to drop anything already fixed or guarded.
- **Real use.** They ran the headless app, drove its real interface in Chromium, killed it at random moments, filled its disk and fed it faulty servers and damaged archives.
- **Real data.** Six Wikipedia books from 3 MB to 2.83 GB, each matched against Kiwix's published SHA-256, and the live Kiwix catalog. Synthetic data is marked where used.
- **Second check.** The integration owner opened the cited code for every reliability and performance finding and for most usability findings, including all five rated High, and re-tested USE-1 against the live catalog.
- **Independent review.** As `AGENTS.md` requires, a fifth reviewer who had not written any of this tried to disprove it. The causes held, but seven statements or proposed fixes were wrong or harmful, and others were incomplete. These were corrected; the main changes are in REL-1, REL-3, REL-4, REL-5, REL-9, USE-9, PERF-1 and PERF-2. The corrections were then checked again; that second pass found three more errors in the revised fixes, which were also corrected.
- **Baseline.** `npm run build` succeeds. `npm test`: 549 pass, 0 fail, 31 skipped. Rust: 1,558 run and passing, 17 ignored. Two Rust tests are unreliable under load; see [Reliability](RELIABILITY.md#two-unreliable-tests).

## Limits

- **One platform.** Everything ran in a Linux container. No Mac, Windows PC, iPhone or physical Android device was used, and no screen reader. Phone results are Chromium at phone sizes with a slowed CPU.
- **Small samples.** Many reproductions are one or two runs. The documents give counts where they were recorded.
- **Prototypes are evidence, not patches to merge.** The files in [prototypes](prototypes/) apply to `cdfbf18`, but some break existing tests, the ones for REL-3, REL-5, PERF-1 and PERF-2 have known flaws described in the findings, and none have had the review that `AGENTS.md` requires. `perf-2-perf-5-rust.patch` is switched by the environment variable `KIWIX_PERF_PROTO` and also holds discarded experiments.
- **Not a certification.** Areas not covered are listed at the end of each document.
