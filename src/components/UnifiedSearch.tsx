import { useEffect, useMemo, useRef, useState } from "react";
import {
  Bookmark as BookmarkIcon,
  BookOpen,
  Clock,
  PanelsTopLeft,
  Search,
} from "lucide-react";
import {
  capturePrivacyContext,
  createSearchRequest,
  isPrivacyContextCurrent,
  subscribeReaderPreferences,
  type SearchRequest,
} from "../api";
import { diagnostics } from "../diagnostics";
import { ERROR_SITES } from "../error-visibility";
import { t, formatDate } from "../i18n";
import type {
  Book,
  Bookmark,
  HistoryEntry,
  Tab,
  TabLocation,
  TitleSuggestion,
} from "../types";
import { Modal, PagedResults } from "./UI";
import { recentHistoryEntries } from "../recent-history";
import { highlightMatches, highlightText } from "../highlight-text";

const ARTICLE_SUGGEST_DEBOUNCE_MS = 160;
const ARTICLE_SUGGEST_LIMIT = 20;

export interface UnifiedSearchProps {
  books: Book[];
  tabs: Tab[];
  bookmarks: Bookmark[];
  history: HistoryEntry[];
  onSelectTab: (id: string) => void;
  onOpen: (location: TabLocation) => void;
  onFullSearch?: (query: string) => void;
  onClose: () => void;
}
export default function UnifiedSearch({
  books,
  tabs,
  bookmarks,
  history,
  onSelectTab,
  onOpen,
  onFullSearch,
  onClose,
}: UnifiedSearchProps) {
  const [query, setQuery] = useState("");
  const [sections, setSections] = useState({
    articles: true,
    tabs: true,
    bookmarks: true,
    history: true,
  });
  const [matchingArticles, setMatchingArticles] = useState<TitleSuggestion[]>([]);
  const [articlesLoading, setArticlesLoading] = useState(false);
  const searchRequest = useRef<SearchRequest | null>(null);
  const searchField = useRef<HTMLInputElement>(null);
  const articleRequestId = useRef(0);
  const alive = useRef(true);
  const recentHistory = useMemo(() => recentHistoryEntries(history), [history]);
  const bookById = useMemo(
    () => new Map(books.map((book) => [book.id, book])),
    [books],
  );
  const availableScopeKey = useMemo(
    () =>
      books
        .filter((book) => book.available)
        .map((book) => `${book.id}\0${book.installationId}`)
        .join("\n"),
    [books],
  );
  const availableBookIds = useMemo(
    () =>
      availableScopeKey
        ? availableScopeKey.split("\n").map((row) => row.split("\0")[0])
        : [],
    [availableScopeKey],
  );
  useEffect(() => {
    alive.current = true;
    const request = createSearchRequest();
    searchRequest.current = request;
    const unsubscribe = subscribeReaderPreferences(() => {
      articleRequestId.current++;
      setMatchingArticles([]);
      setArticlesLoading(false);
      void request.cancel().catch(() => {});
    });
    return () => {
      alive.current = false;
      articleRequestId.current++;
      if (searchRequest.current === request) searchRequest.current = null;
      unsubscribe();
      void request.dispose().catch(() => {});
    };
  }, []);
  const trimmedQuery = query.trim();
  useEffect(() => {
    const requestId = ++articleRequestId.current;
    if (!sections.articles || trimmedQuery.length < 2 || !availableBookIds.length) {
      setMatchingArticles([]);
      setArticlesLoading(false);
      void searchRequest.current?.cancel().catch(() => {});
      return;
    }
    setArticlesLoading(true);
    const timer = window.setTimeout(() => {
      const request = searchRequest.current;
      const privacy = capturePrivacyContext();
      if (!request || !privacy || requestId !== articleRequestId.current) {
        if (requestId === articleRequestId.current) setArticlesLoading(false);
        return;
      }
      let utf8Bytes = 0;
      let prefixEnd = 0;
      for (const ch of trimmedQuery) {
        const cp = ch.codePointAt(0) ?? 0;
        const bytes = cp <= 0x7f ? 1 : cp <= 0x7ff ? 2 : cp <= 0xffff ? 3 : 4;
        if (utf8Bytes + bytes > 512) break;
        utf8Bytes += bytes;
        prefixEnd += ch.length;
      }
      const boundedPrefix = trimmedQuery.slice(0, prefixEnd).trim();
      if (boundedPrefix.length < 2) {
        setMatchingArticles([]);
        setArticlesLoading(false);
        return;
      }
      void request
        .suggest(
          {
            bookIds: availableBookIds,
            prefix: boundedPrefix,
            limit: ARTICLE_SUGGEST_LIMIT,
          },
          privacy,
        )
        .then((page) => {
          if (!alive.current || requestId !== articleRequestId.current || !isPrivacyContextCurrent(privacy)) {
            return;
          }
          setMatchingArticles(page.suggestions);
        })
        .catch((error) => {
          const code =
            typeof error === "object" && error !== null && "code" in error
              ? (error as { code?: unknown }).code
              : undefined;
          const msg = error instanceof Error ? error.message : String(error);
          const isLifecycleSignal =
            code === "KIWIX_SUSPENDED" ||
            code === "KIWIX_USER_CANCELLED" ||
            msg === "Search cancelled" ||
            msg.includes("Browsing session expired after a privacy transition") ||
            (!alive.current && msg === "This search is no longer available. Start a new search");
          if (!isLifecycleSignal) {
            diagnostics.record(error, ERROR_SITES["library.suggestion-refresh"]);
          }
          if (alive.current && requestId === articleRequestId.current) {
            setMatchingArticles([]);
          }
        })
        .finally(() => {
          if (alive.current && requestId === articleRequestId.current) {
            setArticlesLoading(false);
          }
        });
    }, ARTICLE_SUGGEST_DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [sections.articles, trimmedQuery, availableBookIds]);
  const needle = trimmedQuery.toLocaleLowerCase();
  // Haystacks are rebuilt only when their source lists change, not per keystroke.
  const tabIndex = useMemo(
    () =>
      tabs.map((tab) => ({
        item: tab,
        haystack:
          `${tab.title} ${tab.bookId ? bookById.get(tab.bookId)?.title || "" : ""} ${tab.path}`
            .toLocaleLowerCase(),
      })),
    [tabs, bookById],
  );
  const bookmarkIndex = useMemo(
    () =>
      bookmarks
        .map((bookmark) => ({
          item: bookmark,
          haystack: `${bookmark.title} ${bookmark.bookId ? bookById.get(bookmark.bookId)?.title || "" : ""} ${bookmark.path} ${bookmark.note} ${bookmark.tags.join(" ")} ${highlightText(bookmark)}`
            .toLocaleLowerCase(),
        }))
        .sort((a, b) => a.item.title.localeCompare(b.item.title)),
    [bookmarks, bookById],
  );
  const historyIndex = useMemo(
    () =>
      recentHistory
        .map((entry) => ({
          item: entry,
          haystack: `${entry.title} ${entry.bookId ? bookById.get(entry.bookId)?.title || "" : ""} ${entry.path}`
            .toLocaleLowerCase(),
        }))
        .sort((a, b) => b.item.visitedAt.localeCompare(a.item.visitedAt)),
    [recentHistory, bookById],
  );
  const matchingTabs = useMemo(
    () =>
      sections.tabs
        ? tabIndex.filter((entry) => entry.haystack.includes(needle)).map((entry) => entry.item)
        : [],
    [sections.tabs, tabIndex, needle],
  );
  const matchingBookmarks = useMemo(
    () =>
      sections.bookmarks
        ? bookmarkIndex.filter((entry) => entry.haystack.includes(needle)).map((entry) => entry.item)
        : [],
    [sections.bookmarks, bookmarkIndex, needle],
  );
  const matchingHistory = useMemo(
    () =>
      sections.history
        ? historyIndex.filter((entry) => entry.haystack.includes(needle)).map((entry) => entry.item)
        : [],
    [sections.history, historyIndex, needle],
  );
  const visibleArticles = sections.articles ? matchingArticles : [];
  const count =
    visibleArticles.length +
    matchingTabs.length +
    matchingBookmarks.length +
    matchingHistory.length;
  function open(location: TabLocation) {
    onOpen(location);
    onClose();
  }
  return (
    <Modal title={t("Search")} onClose={onClose} initialFocus={searchField}>
      <div className="unified-search">
        <div className="toolbar compact-toolbar">
          <label className="search-field">
            <Search size={18} />
            <input
              ref={searchField}
              type="search"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              onKeyDown={(event) => {
                if (
                  event.key === "Enter" &&
                  !event.nativeEvent.isComposing &&
                  event.nativeEvent.keyCode !== 229 &&
                  trimmedQuery &&
                  onFullSearch &&
                  availableBookIds.length > 0 &&
                  count === 0
                ) {
                  event.preventDefault();
                  onFullSearch(trimmedQuery);
                }
              }}
              placeholder={t("Find an article, open tab, or bookmark…")}
              aria-label={t("Search local navigation")}
            />
          </label>
          {onFullSearch && trimmedQuery.length > 0 && availableBookIds.length > 0 && (
            <button
              type="button"
              onClick={() => onFullSearch(trimmedQuery)}
            >
              <Search size={15} />
              {t("Search inside your archives")}
            </button>
          )}
          <details className="secondary-controls">
            <summary>
              {t("Search sections")}
              {(!sections.articles || !sections.tabs || !sections.bookmarks || !sections.history) && (
                <> · {[
                  sections.articles && t("Library articles"),
                  sections.tabs && t("Open tabs"),
                  sections.bookmarks && t("Reading list"),
                  sections.history && t("Recently read"),
                ].filter(Boolean).join(", ") || t("No search sections selected")}</>
              )}
            </summary>
            <div className="unified-sections" aria-label={t("Search sections")}>
              {(
                [
                  ["articles", t("Library articles"), BookOpen],
                  ["tabs", t("Open tabs"), PanelsTopLeft],
                  ["bookmarks", t("Reading list"), BookmarkIcon],
                  ["history", t("Recently read"), Clock],
                ] as const
              ).map(([key, label, Icon]) => (
                <button
                  key={key}
                  aria-pressed={sections[key]}
                  className={sections[key] ? "active" : ""}
                  onClick={() =>
                    setSections((previous) => ({
                      ...previous,
                      [key]: !previous[key],
                    }))
                  }
                >
                  <Icon size={15} />
                  {label}
                </button>
              ))}
            </div>
          </details>
        </div>
        <p className="muted" role="status">
          {needle || count ? t("{count} results", { count }) : null}
          {articlesLoading ? <> · {t("Searching…")}</> : null}
        </p>
        <div className="unified-results">
          {!!visibleArticles.length && (
            <section>
              <h3>
                <BookOpen size={16} />
                {t("Library articles")}
              </h3>
              <PagedResults items={visibleArticles} criteria={needle} label={t("Library articles")}>
                {(item) => (
                  <button
                    className="unified-result"
                    key={`${item.bookId}:${item.path}`}
                    onClick={() =>
                      open({
                        bookId: item.bookId,
                        path: item.path,
                        title: item.title,
                        scroll: 0,
                      })
                    }
                  >
                    <strong>{item.title}</strong>
                    <span>
                      {bookById.get(item.bookId)?.title ||
                        t("Archive not in library")}
                    </span>
                    <small>{t("Open article in a new tab")}</small>
                  </button>
                )}
              </PagedResults>
            </section>
          )}
          {!!matchingTabs.length && (
            <section>
              <h3>
                <PanelsTopLeft size={16} />
                {t("Open tabs")}
              </h3>
              <PagedResults items={matchingTabs} criteria={needle} label={t("Open tabs")}>
                {(tab) => (
                  <button
                    className="unified-result"
                    key={tab.id}
                    onClick={() => {
                      onSelectTab(tab.id);
                      onClose();
                    }}
                  >
                    <strong>{tab.title || t("New tab")}</strong>
                    <span>
                      {tab.bookId
                        ? bookById.get(tab.bookId)?.title ||
                          t("Archive not in library")
                        : t("New tab")}
                    </span>
                    <small>{t("Switch to tab")}</small>
                  </button>
                )}
              </PagedResults>
            </section>
          )}
          {!!matchingBookmarks.length && (
            <section>
              <h3>
                <BookmarkIcon size={16} />
                {t("Reading list")}
              </h3>
              <PagedResults items={matchingBookmarks} criteria={needle} label={t("Reading list")}>
                {(item) => (
                  <button
                    className="unified-result"
                    key={item.id}
                    disabled={!bookById.get(item.bookId)?.available}
                    onClick={() =>
                      open({
                        bookId: item.bookId,
                        path: item.path,
                        title: item.title,
                        scroll: 0,
                      })
                    }
                  >
                    <strong>{item.title}</strong>
                    <span>
                      {bookById.get(item.bookId)?.title ||
                        t("Archive not in library")}
                    </span>
                    {item.note && <p>{item.note}</p>}
                    {highlightMatches(item, needle).slice(0, 1).map((highlight) => (
                      <p key={highlight.id} className="unified-highlight" dir="auto">{[highlight.exact, highlight.comment].filter(Boolean).join(" — ")}</p>
                    ))}
                    <small>
                      {bookById.get(item.bookId)?.available
                        ? t("Open article in a new tab")
                        : t("Archive unavailable")}
                    </small>
                  </button>
                )}
              </PagedResults>
            </section>
          )}
          {!!matchingHistory.length && (
            <section>
              <h3>
                <Clock size={16} />
                {t("Recently read")}
              </h3>
              <PagedResults items={matchingHistory} criteria={needle} label={t("Recently read")}>
                {(item) => (
                  <button
                    className="unified-result"
                    key={item.id}
                    disabled={!bookById.get(item.bookId)?.available}
                    onClick={() =>
                      open({
                        bookId: item.bookId,
                        path: item.path,
                        title: item.title,
                        scroll: item.scroll,
                      })
                    }
                  >
                    <strong>{item.title}</strong>
                    <span>
                      {bookById.get(item.bookId)?.title ||
                        t("Archive not in library")}{" "}
                      · {formatDate(item.visitedAt)}
                    </span>
                    <small>
                      {bookById.get(item.bookId)?.available
                        ? t("Open article in a new tab")
                        : t("Archive unavailable")}
                    </small>
                  </button>
                )}
              </PagedResults>
            </section>
          )}
          {!count && !!needle && (
            <p className="unified-empty">
              {t(
                "No matching tabs or articles. Try another search or enable another section.",
              )}
            </p>
          )}
        </div>
      </div>
    </Modal>
  );
}
