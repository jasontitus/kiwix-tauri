package org.kiwix.mobile

/** Integer screen-layout geometry shared by the public WebView drawing path. */
internal fun nativePdfPageHeight(width: Int): Int = ((width * 76989L + 52328 - 1) / 52328).toInt()
internal fun nativePdfTileHeight(viewport: Int, pageHeight: Int, pageOffset: Int, documentHeight: Int, top: Int): Int =
    minOf(viewport, pageHeight - pageOffset, documentHeight - top)

/** Moves document row [top] to the start of its tile. View.draw does not undo
 * the scroll position: it paints a visible row at its place in the document, so
 * this also holds when Android stops the last scroll short of [top]. */
internal fun nativePdfTileTranslation(top: Int): Int = -top
