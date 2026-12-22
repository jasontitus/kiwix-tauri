# Usability, accessibility and localization review, 2026-12-22

Reviewed commit: `cdfbf18`. One reviewer used the real app in Chromium at desktop and phone sizes, with real Wikipedia books and the live Kiwix catalog. The integration owner then opened the code behind the main findings and re-tested USE-1 against the live catalog. See [README](README.md) for method, coverage and priorities.

## Verdict

**The parts are well made.** Contrast is clean in light and dark apart from one button, the Arabic layout mirrors correctly, keyboard order is logical, and Nearby is explained in plain words.

**A first-time user will still struggle,** because the first things they do go wrong: choosing a first book, searching, and working without a connection. Two functions are broken outright. The check for newer books reads 10 of 3,706 catalog entries and then reports "0 edition choices" (USE-1), and the search box opens with the keyboard on its Close button (USE-2).

USE-1 to USE-5 should come first. USE-1, USE-2 and the sort change in USE-3 are each under half a day.

## Summary

| ID | Problem | Severity | Evidence | Effort |
|---|---|---|---|---|
| USE-1 | Check for newer books reads only 10 of 3,706 catalog entries | High | Reproduced (live) | S |
| USE-2 | Search opens with focus on Close; typing is lost | High | Reproduced | S |
| USE-3 | Discover re-sorts results alphabetically and hides popular books | High | Reproduced (live) | S to M |
| USE-4 | Being offline shows developer errors; Maps states something untrue | High | Reproduced | M |
| USE-5 | Highlights and comments cannot be found, and removal does not mention them | High | Reproduced; loss traced | S to M |
| USE-6 | Main search finds titles only; typos lead nowhere | Medium | Reproduced | M |
| USE-7 | New profiles start in English whatever the device language | Medium | Reproduced | S |
| USE-8 | Phone navigation is seven unlabelled icons; large text shrinks targets | Medium | Measured | S / M |
| USE-9 | Device sync can be paired with nothing selected | Medium | Reproduced; transfer traced | S |
| USE-10 | Welcome screen points beginners at the wrong button | Medium | Reproduced | S |
| USE-11 | Book cards show two equal download buttons and jargon | Medium | Reproduced (live) | S |
| USE-12 | Escape silently discards an edited note | Medium | Reproduced | S |
| USE-13 | Download greyed out without a reason in private or read-only mode | Medium | Reproduced; read-only traced | S |
| USE-14 | Downloads fail on Linux without a configured Downloads folder | Medium | Reproduced | S |
| USE-15 | Results show an alias instead of the article title | Medium | Reproduced | S to M |
| USE-16 | Desktop cannot enlarge the app's own text | Medium | Traced | M |
| USE-17 | Settings is one very long page | Medium | Measured | L; S for two moves |
| USE-18 | Nearby and device sync are largely untranslated | Medium | Reproduced; measured | M |
| USE-19 | Download cards and errors use file names and system wording | Low | Reproduced | S to M |
| USE-20 | Discover's page buttons overflow on phones | Low | Measured | S |
| USE-21 | Find in article waits for Enter and shows no count | Low | Reproduced | M |
| USE-22 | Table of contents entries are centred | Low | Reproduced | S |

**Evidence.** *Reproduced*: seen in the running app. *Measured*: numbers taken. *Traced*: read in source. *Inferred*: depends on a platform that could not be checked. **Effort.** S: under half a day. M: one to two days. L: more.

## Findings

### USE-1. "Find newer archive editions" checks only the first 10 books, then reports the catalog as fully checked
**High. REPRODUCED against the live default catalog. All platforms.**

- **What the user sees.** The reviewer installed the August 2026 Ray Charles book. The live catalog has the October edition, and Discover shows it. Settings > Archive editions > Find newer archive editions answered "0 edition choices" and "All linked pages were traversed" ([updates-zero-edition-choices](shots/updates-zero-edition-choices.png)). The person concludes their books are current. The README lists this as a headline feature (line 70).
- **Cause.** The check requests the bare catalog address (`src-tauri/src/edition_service.rs:5-11`, `src-tauri/src/catalog_index.rs:120-135`). For that address the live server returned 10 entries, no total and no next link. The app builds a next page only when the feed states a total (`src-tauri/src/catalog.rs:936-960`). Traversal therefore stops after page one and is marked complete (`catalog_index.rs:183`, `:188`). With `?count=48` the same server reports 3,706 entries and the app does get a next page. Discover works because it adds that parameter itself (`src/components/Catalog.tsx:64`).
- **Confirmation.** With the catalog address narrowed to `?count=48&q=ray+charles`, the same check found exactly one newer edition. The matching logic is fine; only the paging is wrong. With `?count=500` the check read all 3,706 entries in 8 pages, took about 6 seconds, and again found the edition.
- **Fix.**
  1. In `CatalogIndex::refresh`, request a copy of the root with `count=500` when no `count` is present. Keep `source_id` computed from the original address so saved associations survive. Do not use 48: 3,706 / 48 is 78 pages, over `MAX_PAGES` = 64 (`catalog_index.rs:15`).
  2. Mark the result `traversed` only if the feed gave a total and that many entries were seen, or gave an explicit next chain that ended. Otherwise mark it `partial`.
  3. Replace "0 edition choices" with "Your books are up to date. Checked {count} books in the catalog." or, when partial, "Could not check the whole catalog. Newer books may exist."
- **Risk.** Step 2 would always report a complete one-page custom feed without a total as partial; that is the safer mistake. A larger page uses more memory at once. The existing 16 MiB page limit and 32 MiB total limit still apply, and the live catalog fitted inside both. Another catalog server might ignore `count`; step 2 covers that.
- **Effort.** S. **Test.** A loopback feed that returns 10 entries and no total without `count`, with the newer edition at position 11. Assert it is found, and that a feed with no total is never reported as complete.

### USE-2. The Search box opens with focus on Close: typing is lost and a space closes it
**High. REPRODUCED by mouse, Ctrl+K and phone layout, in Chromium. All platforms by the same code.**

- **What the user sees.** Click Search or press Ctrl/Cmd+K, then type. Nothing appears in the box, because the X button has focus ([search-dialog-focus-on-close](shots/search-dialog-focus-on-close.png)). Typing "sodium chlor" closed the dialog at the space. On a phone the on-screen keyboard would not open by itself (INFERRED). Screen-reader users land on "Close". Before anything is typed, the dialog already says "0 results. No matching tabs or articles."
- **Cause.** `src/components/UnifiedSearch.tsx:250` relies on React's `autoFocus`, which runs when the input mounts. The shared `Modal` then calls `showModal()` (`src/components/UI.tsx:465`), which moves focus to the first focusable element, the Close button. `Modal` has an `initialFocus` prop for this (`UI.tsx:466`), but this dialog does not pass it.
- **Fix.**
  ```tsx
  const input = useRef<HTMLInputElement>(null);
  <Modal title={t("Search")} onClose={onClose} initialFocus={input}>
    <input ref={input} type="search" ... />   // remove autoFocus
  ```
  Hide the count and the empty message while the query is empty. Check the other `Modal` children that use `autoFocus`: `ShareBookDialog.tsx:208`, `Settings.tsx:1252`, `CrashReport.tsx:357`, `App.tsx:4200`. There the intended button also loses focus to Close, which does less harm.
- **Risk.** None known. **Effort.** S. **Test.** Browser test: open by click and by shortcut, type "a b", assert the input holds "a b" and the dialog is open. Repeat on WKWebView and WebView2.

### USE-3. Discover re-sorts the server's results alphabetically, so Wikipedia is card 42 when you search "wikipedia"
**High. REPRODUCED against the live catalog. All platforms.**

- **What the user sees.** For "wikipedia", the server puts "Wikipedia 100", "Football by Wikipedia" and "Wikipedia" in its first six results. The app shows Astronomy, Astronomy, Baseball, Baseball, Basketball ([live-wikipedia-sorted-alphabetically](shots/live-wikipedia-sorted-alphabetically.png)). By title order, "Wikipedia" lands at about card 42 of 48. For "medicine", the server's first result moves down and "Borden Institute" comes first. With no search, a new user's first screen is ArchWiki, Bitcoin Wiki (twice), Elder Scrolls, Finiki and a Starbound mod guide ([live-discover](shots/live-discover.png), [live-phone-discover](shots/live-phone-discover.png)).
- **Cause.** `src/components/Catalog.tsx:310` defaults the sort to `title`, and lines 457-465 sort each 48-item page. Page 2 starts again at A, so the order is not alphabetical overall either.
- **Fix.** Add a default sort, "Recommended", that keeps the server's order:
  ```tsx
  const [sort, setSort] = useState("server");
  const entries = useMemo(() => sort === "server" ? page?.entries ?? [] : [...], ...);
  ```
  Hide the direction button for it. With no search text, show a short "Good first books" row above the results: Wikipedia, Simple English Wikipedia, Wikivoyage, MedlinePlus, in the user's language, each found by catalog `name`.
- **Risk.** The starter row needs an owner to keep its names valid; hide any name the catalog does not return. **Effort.** S for the sort, M with the starter row. **Test.** Fixture feed in non-alphabetical order; assert card order equals feed order.

### USE-4. Being offline shows a developer error, twice, and Maps states something untrue
**High. REPRODUCED. All platforms.**

- **What the user sees.** This app is for people without a connection, so this is a normal state.
  - Discover: "Fetching OPDS catalog: error sending request for url (https://library.kiwix.org/...)" in two places with two Try again buttons ([offline-discover-raw-error](shots/offline-discover-raw-error.png)).
  - Maps: "StreetZim request failed: error sending request for url (...)", then "The map registry did not return any areas", which is false because no request got through. It offers both Try again and Retry ([offline-maps-two-retries](shots/offline-maps-two-retries.png)).
  - A failed download shows the same kind of text ([live-dl](shots/live-dl.png)). In that run the mirror was blocked by the test network, so only the wording counts.
- **Cause.** `src-tauri/src/catalog_cache.rs:508`, `src-tauri/src/maps/compose.rs:108` and `src-tauri/src/acquisition.rs:1728` put the library error into the message. `src-tauri/src/user_error.rs` filters internal terms but has no rule for connection failures. Duplicates come from `Catalog.tsx:704-714` with `:726-730`, and `Maps.tsx:1083-1099`.
- **Fix.** Add one helper next to `user_error::plain` and use it at the three sites:
  ```rust
  pub fn network(e: &reqwest::Error) -> &'static str {
      if e.is_timeout() { "The server took too long to answer. Try again." }
      else if e.is_connect() || e.is_request() {
          "Kiwix could not reach this server. Check your connection, or try again later. Your downloaded books still work." }
      else { "The server sent an unexpected answer. Try again later." }
  }
  ```
  The wording says "this server" on purpose: a security error or one dead server gives the same error type as no connection. When Discover has a cached page it shows that with a notice, and the notice (`CatalogCacheNotice` in `Catalog.tsx`) prints the raw error too, so it needs the same helper. Log the original error. Add these sentences to the translated strings, because backend text is currently shown in English in every language. Show the filter error only when the list itself loaded. In Maps, show the empty state only when there is no error.
- **Risk.** `src-tauri/src/acquisition/transfer.rs:321` matches the prefix "Requesting download:", so retry logic must use a typed error before that text changes. **Effort.** M. **Test.** Run with networking off; assert one message, one button and no "url", "OPDS" or "StreetZim".

### USE-5. Highlights and comments cannot be found from the reading list, and removal does not say they will be lost
**High. REPRODUCED for the list, search and warning; the loss itself is TRACED. All platforms.**

- **What the user sees.** The reader promises "Highlights and comments stay with your reading list." The reading list shows only title, note and tags ([reading-list-real](shots/reading-list-real.png)). Searching it for a word from a passage comment gave "No matching saved articles". Removing the article warns "Its note and tags will also be removed" and says nothing about highlights or comments ([reading-remove-confirm](shots/reading-remove-confirm.png)). No undo was found.
- **Cause.** `src/components/Collections.tsx:70-79` (search), the card at about `:425-485`, and the messages at `:116` and `:155`. Global search leaves them out too (`UnifiedSearch.tsx`, `bookmarkIndex`).
- **Fix.** Add highlight text and comments to both search strings. On the card show "3 highlights" with the first one or two passages. Change the warning to "Remove “{title}” from your reading list? This also deletes your note, tags, {count} highlights and their comments." Better still, remove at once and show "Removed. Undo" for 10 seconds, restoring the original record. `save_bookmark` cannot do this: it would create a new ID and date and drop the original book details.
- **Risk.** Undo must respect a privacy change in between, and its effect on device sync needs checking. **Effort.** S for text and search, M with undo. **Test.** Save a highlight with a comment, search for a word in it, assert the card appears and the warning states the count.

### USE-6. Search finds titles only, and neither search helps with a typing mistake
**Medium. REPRODUCED. All platforms.**

- **What the user sees.** In the main Search, "salt melting point" gave "0 results. No matching tabs or articles." The same words under "Search inside your archives" gave about 478 results. "sodum chloride" gave zero in both places, with only "No matching articles found." Enter runs the deeper search only when there are no title results. The Library's own full search is a collapsed line below all the books.
- **Cause.** `UnifiedSearch.tsx:253-265` (Enter needs `count === 0`) and `:461`. Spelling is off by default (`src-tauri/src/store.rs:565`), and turning it on still needs an index built per book. The empty message at `src/components/Library.tsx:1594` mentions neither.
- **Fix.** Always show a last result row, "Search inside all books for “{query}”", and let Enter open it when no result is selected. When titles give nothing, run the full search automatically. On an empty full search say "Nothing found for “{query}”. Check the spelling or try fewer words." with a button "Suggest spellings" that turns the setting on and builds the index.
- **Risk.** Full search over large libraries costs time; keep it cancellable. **Effort.** M. **Test.** The two queries above.

### USE-7. The app starts in English whatever the device language
**Medium. REPRODUCED (German browser locale, new profile). All platforms by the same default.**

- **What the user sees.** A German user gets an English interface although German exists and "Follow system" is in the list. Discover does read the device language and filters books by it, so the app behaves inconsistently.
- **Cause.** `src-tauri/src/store.rs:540` defaults `locale` to `"en"`. The code for `"system"` already exists (`src/i18n.tsx:132-142`).
- **Fix.** Default new profiles to `"system"`. Existing profiles keep their saved value. If English was chosen on purpose because translations are about 72% complete and unreviewed, no record of it was found. In that case ask once on the welcome screen: "Deutsch verwenden? / Keep English".
- **Risk.** Fourteen languages are under 5% translated; resolve `"system"` to English below a threshold such as 50%. That would also affect people who chose "Follow system" themselves. **Effort.** S. **Test.** New profile with de-DE, ar and an under-5% language.

### USE-8. Phone navigation is seven unlabelled icons, and larger text makes the targets smaller
**Medium. REPRODUCED and MEASURED in Chromium phone layout. iOS and Android.**

- **What the user sees.** Seven icons with no words ([live-phone-discover](shots/live-phone-discover.png)). A globe, a compass and radio waves do not say Maps, Discover and Nearby. With iOS text at 200%, each target shrinks to 35 x 48 px, the row bunches to the left, and there are still no labels ([phone-200pct-text-tabbar](shots/phone-200pct-text-tabbar.png)). People who enlarge text get the hardest navigation.
- **Cause.** `src/styles.css:2398-2404` hides labels under 540 px. The comment calls this deliberate, since seven labels do not fit, but it leaves the main navigation unexplained. The large-text rules at `src/platform.css:1175-1193` style those labels to wrap, but the earlier `display: none` still applies, and `flex: 0 0 auto` removes the equal widths.
- **Fix.** Use five labelled items: Library, Discover, Downloads, Reading list, More. More opens a sheet with Maps, Nearby, Recently read and Settings. As a stopgap, in the large-text block set `display: block` on the spans and `min-width: 64px` on the buttons. Seven such buttons need 448 px, so some would sit off screen; the bar already scrolls sideways at large text sizes, but nothing shows that it does.
- **Risk.** Maps and Nearby become two taps; keep a Nearby shortcut in Library actions. **Effort.** S for the stopgap, M for the redesign. **Test.** At 320, 360 and 390 px and 100/200% text, assert labels are visible and targets at least 44 x 44.

### USE-9. Device sync can be switched on and paired while set to sync nothing
**Medium. REPRODUCED for the settings; the missing transfer is TRACED. All platforms.**

- **What the user sees.** Turning on "Enable private device sync" leaves "Bookmarks, notes and highlights" and "Reading positions" unticked ([sync-enabled-nothing-selected](shots/sync-enabled-nothing-selected.png)). Pairing is offered anyway. Both people can finish, see a success message, and nothing will transfer.
- **Cause.** `Categories` defaults to false for both (`src-tauri/src/reading_data.rs:43-48`). `src/components/PrivateReadingSync.tsx:302` sends them unchanged. A sync uses only what both sides ticked (`src-tauri/src/private_sync_service.rs:652`).
- **Fix.** Leave both boxes unticked. `docs/FEATURES.md:372` and `docs/ARCHITECTURE.md:150` record that each category needs explicit consent, so they must not be ticked for the user. Instead, disable Create invitation and Join until one is ticked, with "Choose at least one thing to sync" beside the boxes. When a pairing completes and the two devices have nothing in common, say so instead of showing success. Also:
  - `:327` formats a five-minute expiry as a date only. Say "This invitation works for 5 minutes."
  - The same network message appeared twice in the test run, from `error` and `statusError` (`:293-294`). Show it once.
- **Risk.** None known; it keeps the recorded consent rule. **Effort.** S. **Test.** Enable on a new profile and assert that pairing is blocked until a box is ticked. Pair two devices with different choices and assert the message.

### USE-10. The welcome screen points beginners at the wrong button
**Medium. REPRODUCED. All platforms.**

- **What the user sees.** "Open a ZIM archive from this device, or fetch one from the catalog", with **Open file** as the main button and Browse catalog secondary ([real-empty-desk-library](shots/real-empty-desk-library.png)). A newcomer has no such file and does not know the word.
- **Cause.** `src/components/Library.tsx:1258-1274`.
- **Fix.** Keep the title. Text "Read Wikipedia and other books without the internet. Download a book once and it stays on this device." Main button "Find a book to download"; secondary "I already have a book file (.zim)". Then use one noun in the interface. Today the same thing is an archive (Library), a book (Discover, Nearby), a file (Add files) and an edition (Settings). Suggested: "book", with ".zim" only where a file is chosen.
- **Risk.** Changed strings lose their translations until redone. **Effort.** S here; M for the wording pass. **Test.** Five-second test with people new to Kiwix.

### USE-11. Book cards offer two equal Download buttons and technical labels
**Medium. REPRODUCED against the live catalog. All platforms.**

- **What the user sees.** Each card has two identical blue buttons, "Download" and "BitTorrent" ([live-discover](shots/live-discover.png)). Above the list are "Catalog filter choices refreshed.", "This catalog page was refreshed." and a note on seeding. Badges say "maxi" and "nopic", some languages show as "fra,eng", the filter count reads "1 active filters", and details show "2026-10-21T00:00:00Z" and a server address ([live-phone-detail](shots/live-phone-detail.png)).
- **Cause.** `Catalog.tsx:810-824` (second primary button), `:215-222` (notices shown on success), `:740-742`, `:629`; `src/components/UI.tsx:893-901` (raw flavour) and `:741` (raw date).
- **Fix.** Keep one Download button; move BitTorrent into details as "Other ways to download". Show cache notices only when stale or failed. Drop the flavour badge, since "With pictures" and "Full articles" already say it. Split language codes on commas and name each. Format the date. Use the plural form for the filter count.
- **Risk.** Frequent BitTorrent users need one more tap. **Effort.** S. **Test.** Snapshot of a card with a torrent, flavour and two languages.

### USE-12. Closing "Edit saved article" silently throws away what you typed
**Medium. REPRODUCED with Escape; backdrop click TRACED. All platforms.**

- **What the user sees.** A note was typed and Escape pressed. The dialog closed with no question and the note was gone. A stray click outside the dialog takes the same path.
- **Cause.** `src/components/UI.tsx:485-491` sends Escape and backdrop clicks to `onClose`; `src/components/Collections.tsx:546` clears the draft.
- **Fix.** In the `onClose` there, compare the draft with the saved item. If it differs, ask "Discard your changes?" with "Keep editing" and "Discard". Give `Modal` a `dismissOnBackdrop` prop and turn it off for forms.
- **Risk.** None known. **Effort.** S. **Test.** Edit, press Escape, assert the question; unchanged, assert it just closes.

### USE-13. In private or read-only mode, Download is greyed out with no reason
**Medium. REPRODUCED in private mode; read-only TRACED. All platforms.**

- **What the user sees.** Discover looks normal but Download cannot be pressed. There is no text or tooltip ([private-discover](shots/private-discover.png)); the notices nearby only mention "temporary" results.
- **Cause.** `Catalog.tsx:803`, `:816`, `:948`, `:960`.
- **Fix.** Above the results show "Downloads are off in private reading mode." with a button "Open privacy settings". Use the matching sentence for read-only. Tie it to the buttons with `aria-describedby`.
- **Risk.** None. **Effort.** S. **Test.** Assert the message in both modes.

### USE-14. On Linux without a configured Downloads folder, every download fails with a system error
**Medium. REPRODUCED. Linux desktops without an XDG user-directories file.**

- **What the user sees.** "Resolving download directory: No such file or directory (os error 2)" on every attempt ([download-folder-missing-error](shots/download-folder-missing-error.png)). Nothing points to the setting that fixes it.
- **Cause.** `src-tauri/src/store.rs:550-552` saves an empty path when the system names no download folder; `src-tauri/src/acquisition/manager.rs:786` then fails on it.
- **Fix.** Fall back to `home_dir().join("Downloads")`; existing code creates it when needed. If the path is still empty, say "Choose where to save books" with a button that opens the folder picker.
- **Risk.** Existing profiles have the empty value saved, so apply the fallback when reading as well. **Effort.** S. **Test.** Start with an empty HOME and download a small file from localhost.

### USE-15. Search results name articles by an alias instead of their title
**Medium. REPRODUCED with a real book (Chemistry by Wikipedia). All platforms.**

- **What the user sees.** Searching "water", the article *Water* is listed as "WATER", *Ice* as "Water (solid)" and *Water vapor* as "Water (gas)". After opening, the page title does not match what was clicked.
- **Cause.** `src-tauri/src/archive_search.rs:368` reads the title before following the redirect on the next line. Duplicates are then removed by path (`src-tauri/src/search.rs:417-418`), so whichever alias ranks first names the article.
- **Fix.** Take the title after `resolve`. If the alias differs, return it separately and show "Ice", with "also called Water (solid)" beneath.
- **Risk.** Sharing and the assistant connector may read the same field; check them. **Effort.** S to M. **Test.** Fixture with an article and two redirects; assert the real title.

### USE-16. Desktop has no way to enlarge the app's own text
**Medium. TRACED; whether Windows text size reaches the app is INFERRED. Windows, macOS, Linux.**

- **What the user sees.** Menus, cards and settings stay at 12 to 14 px. "Font size", "Page zoom" and Ctrl/Cmd + plus change only the article.
- **Cause.** `src/App.tsx:931-933` applies system text size only on iOS and Android. The variable `--system-text-scale` is already used throughout the desktop styles.
- **Fix.** Add "App text size" (100, 115, 130, 150, 200%) under Appearance that sets the variable, and let the large-text layout rules in `platform.css` apply on desktop.
- **Risk.** Fixed-height toolbars need checking at 200%. **Effort.** M. **Test.** Screens at 200% and 1280 x 800. Set Windows text size to 150% to settle the inferred part.

### USE-17. Settings is one very long page, with private reading and updates near the bottom
**Medium. MEASURED (localhost stub, all sections open). All platforms.**

- **What the user sees.** 62 controls on a page about 4,900 px tall at 1280 wide with every section open, six screens, and 6,705 px on a phone in German ([settings-all-open-en-desk](shots/settings-all-open-en-desk.png)). Private reading mode is about 3,500 px down in that state, under "Privacy, transfer & advanced preferences", though there is a "Privacy & reading" section near the top. Checking for newer books sits between "Import library XML" and "Troubleshooting". Nothing in a book's details mentions newer editions.
- **Cause.** Order in `src/components/Settings.tsx`, and `src/components/AdvancedSettings.tsx:345-353` and `:516`. Jargon includes "Additional OPDS catalog sources" and "0 means unlimited; otherwise use at least 16384 bytes/s".
- **Fix.** Split into General, Reading, Privacy, Storage and downloads, Sharing, Advanced: a list on phones, side tabs on desktop. Move both modes to Privacy. Move the update check to Library actions as "Check for newer books". Use a speed choice in MB/s.
- **Risk.** Deep links such as Connect my devices must still land correctly. **Effort.** L; moving the two items alone is S. **Test.** Ask people to turn on private reading and to update a book; time both.

### USE-18. Nearby and device sync are largely English in other languages
**Medium. REPRODUCED in German; coverage MEASURED. All platforms.**

- **What the user sees.** The German Nearby page has a German title over English instructions ([w320-de-nearby](shots/w320-de-nearby.png)). This is where two people follow steps together. The Arabic reader menu also mixes in "Open in restricted mode" and "Start reading aloud" ([ar-phone-overflow](shots/ar-phone-overflow.png)).
- **Cause.** The fall to about 72% coverage is recorded in the 2026-11-27 remediation notes. What is not recorded is where it falls. German, Arabic, French, Spanish and Japanese each lack every string in `PrivateReadingSync.tsx`, 77 of 110 in `LocalSwarmControls.tsx` and 42 of 123 in `Downloads.tsx` (counted from literal `t("…")` calls).
- **Fix.** Translate by screen, in this order: Nearby, Downloads, sync. Have the localization check fail when a main screen drops under 95% for the ten largest languages, and get a native speaker to check safety and deletion wording. "Forward" in Arabic is currently a word for forwarding a message.
- **Effort.** M. **Test.** Per-screen coverage report in CI.

### USE-19. Download cards and errors use file names and system wording
**Low. REPRODUCED. All platforms.**

- **What the user sees.** Cards are titled "big_history.zim", not "Big History". Cancelling asks "Cancel the download of “big_history.zim”?" with the buttons "Close" and "Cancel big_history.zim", and does not say what happens to the part already downloaded ([dl-cancelled](shots/dl-cancelled.png)). Typing "wikipedia" in the link box gives "Invalid URL: relative URL without a base" ([dl-badurl](shots/dl-badurl.png)).
- **Cause.** `src/components/Downloads.tsx:1361`, `:1756-1781`; `src-tauri/src/catalog.rs:162`; `src-tauri/src/acquisition/manager.rs:829`.
- **Fix.** Pass the catalog title to `start_download` and show it, with the file name in details. Buttons: "Keep downloading" and "Stop download". Link box: "That is not a web address. To find a book by name, use Discover." Same-file message: "This book is already in Downloads."
- **Effort.** S to M. **Test.** Assert the title on the card and each sentence.

### USE-20. The page buttons under Discover do not fit on phones
**Low. MEASURED. iOS and Android.**

- **What the user sees.** "Previous" is cut off on one side and "Back to top" on the other ([discover-pagination-360en](shots/discover-pagination-360en.png)). Overflow is 11 px at 390 wide, 26 px at 360, 53 px at 360 in French and 70 px at 320 in German.
- **Cause.** `src/styles.css:1424-1430` is a single centred row that cannot wrap.
- **Fix.** Add `flex-wrap: wrap`, and under 540 px hide "Back to top" here.
- **Effort.** S. **Test.** Assert no horizontal overflow at 320 px in German.

### USE-21. Find in article waits for Enter and never says how many matches there are
**Low. REPRODUCED. All platforms.**

- **What the user sees.** Typing gives no reaction ([rd-find-hit](shots/rd-find-hit.png)). After Enter it says only "Match found".
- **Cause.** `src/components/Reader.tsx:6221-6260`, `:5222-5234`.
- **Fix.** Search 200 ms after typing stops. Return a count from the reader bridge and show "3 of 17".
- **Risk.** Counting on huge pages; cap it at "1000+". **Effort.** M. **Test.** Known page with a known count.

### USE-22. Table of contents entries are centred, which hides the outline
**Low. REPRODUCED, left-to-right and Arabic. All platforms.**

- **What the user sees.** Headings float in the middle of the panel, so sub-sections do not line up under sections ([rd-toc](shots/rd-toc.png), [ar-desk-toc](shots/ar-desk-toc.png)).
- **Cause.** `src/components/reader.css:422-431` sets `text-align: start`, but every button is a flex box centred by `src/styles.css:96-99`.
- **Fix.** Add `justify-content: flex-start` to `.rw-toc > button`.
- **Effort.** S. **Test.** Assert that a level 2 entry starts further in than a level 1 entry.

## Checked and found sound

- **Contrast.** axe-core found no contrast failure on Library, Discover, Downloads, Nearby, Reading list, Settings or the reader, light and dark, with one exception: a button inside the red error band measured 4.37:1 in dark iOS, just under the 4.5:1 minimum.
- **axe-core in general.** What remained was minor: the count beside Library and Reading list is not matched exactly in the accessible name. axe did not look inside article frames.
- **Keyboard.** Skip link, sensible order and visible focus on Library. Escape closes reader panels and returns focus to the button that opened them. The external-link and permission dialogs behave.
- **Right to left.** Sidebar, tabs, arrows and panels mirror correctly, with real Arabic articles in light and dark.
- **Dark theme.** Real Wikipedia articles are readable in dark.
- **Download flow.** Starting moves you to Downloads at once; progress, speed and time left show; pause works; a finished book has a large Open button; cancelling asks first. A 404 is reported, and a web page served instead of a book is rejected.
- **Nearby.** Clear steps, sharing off until asked, obvious Stop. One device only.
- **Removing a book.** States that the file stays, and desktop deletion uses the trash by default.
- **Missing pages.** A dead link explains itself and Back still works.
- **Back to top (c3d4b1a).** On a phone it appears after scrolling and is not in the way.

## Not checked

- **No phone, Mac or Windows machine.** Phone results are Chromium at phone sizes. Native pickers (including e11bebf), swipes, share sheets, on-screen keyboards, VoiceOver, TalkBack and NVDA were not exercised.
- **Not exercised:** a completed two-device sync or Nearby transfer (no local network here), a map download, replacing or rolling back an edition, read-aloud, printing, the sepia ("Paper") theme, 1920 x 1080 beyond one empty screen, and reduced motion beyond reading the CSS.
- **Hebrew** was not viewed. German and French were checked for fit, not for language quality.
- **Stubbed data.** The settings size, 200% text, 320 px and most axe results used the built interface with stand-in data. The download tests used a stand-in catalog with real downloads from localhost. The rest used the real app.
