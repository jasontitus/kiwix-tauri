import type { Bookmark } from "./types";

/** Highlighted passages and their comments, for the reading-list searches. */
export function highlightText(bookmark: Pick<Bookmark, "highlights">): string {
  return bookmark.highlights.map((item) => `${item.exact} ${item.comment}`).join(" ");
}

/**
 * The passages a reading-list card shows. A search that matched a passage or
 * its comment shows that passage, so the reason for the match is visible.
 */
export function highlightPreview(bookmark: Pick<Bookmark, "highlights">, needle: string, limit = 2) {
  const matches = needle
    ? bookmark.highlights.filter((item) => `${item.exact} ${item.comment}`.toLocaleLowerCase().includes(needle))
    : [];
  return (matches.length ? matches : bookmark.highlights).slice(0, limit);
}
