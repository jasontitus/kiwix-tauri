package org.kiwix.workbench.qa012.test;

import android.content.pm.ApplicationInfo;
import android.content.res.AssetFileDescriptor;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.os.CancellationSignal;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.ParcelFileDescriptor;
import android.os.Process;
import android.os.ProxyFileDescriptorCallback;
import android.os.storage.StorageManager;
import android.provider.DocumentsContract.Document;
import android.provider.DocumentsContract.Root;
import android.provider.DocumentsProvider;
import android.system.ErrnoException;
import android.system.Os;
import android.system.OsConstants;
import java.io.FileNotFoundException;
import java.io.IOException;
import java.io.InterruptedIOException;

/** A single SAF fixture in the separately installed TEST package. No activities or custom IPC. */
public final class FixtureDocumentsProvider extends DocumentsProvider {
    static final String PACKAGE = "org.kiwix.workbench.qa012.test";
    static final String AUTHORITY = PACKAGE + ".fixture";
    static final String TITLE = "Kiwix QA fixtures";
    private static final String ROOT = "fixtures";
    private static final long SIZE = 333429922L;
    private static final String MIME = "application/x-zim";
    private static final String[] ROOT_COLUMNS = {Root.COLUMN_ROOT_ID, Root.COLUMN_DOCUMENT_ID,
        Root.COLUMN_TITLE, Root.COLUMN_SUMMARY, Root.COLUMN_FLAGS, Root.COLUMN_ICON, Root.COLUMN_MIME_TYPES};
    private static final String[] DOC_COLUMNS = {Document.COLUMN_DOCUMENT_ID, Document.COLUMN_DISPLAY_NAME,
        Document.COLUMN_MIME_TYPE, Document.COLUMN_FLAGS, Document.COLUMN_SIZE, Document.COLUMN_LAST_MODIFIED};
    private Tree tree;

    @Override public boolean onCreate() {
        if (!PACKAGE.equals(getContext().getPackageName()) || getContext().getApplicationInfo().uid != Process.myUid() ||
                (getContext().getApplicationInfo().flags & (ApplicationInfo.FLAG_DEBUGGABLE | ApplicationInfo.FLAG_TEST_ONLY))
                        != (ApplicationInfo.FLAG_DEBUGGABLE | ApplicationInfo.FLAG_TEST_ONLY))
            throw new SecurityException("wrong fixture provider owner");
        try { tree = new Tree(FixtureMarker.load(getContext().getFilesDir().toPath())); }
        catch (IOException e) { throw new IllegalStateException("fixture marker unavailable"); }
        return true;
    }

    private static FileNotFoundException unavailable() { return new FileNotFoundException("fixture unavailable"); }

    /** Document IDs are names in this finite tree, never treated as paths supplied by a caller. */
    static final class Tree {
        // Distinguishes our marker row in Files without reading foreign root titles.
        final String leaf, folder, nonce;
        Tree(String marker) {
            if (!FixtureMarker.valid(marker)) throw new IllegalStateException("invalid qualification parameters");
            nonce = marker;
            folder = "000-KiwixQA-" + nonce;
            leaf = "WikipediaQA-" + nonce + ".zim";
        }
        String child(String parent) throws FileNotFoundException {
            if (ROOT.equals(parent)) return folder;
            if (folder.equals(parent)) return leaf;
            throw unavailable();
        }
        Object rootColumn(String column) {
            switch (column) {
                case Root.COLUMN_ROOT_ID: case Root.COLUMN_DOCUMENT_ID: return ROOT;
                case Root.COLUMN_TITLE: return TITLE;
                case Root.COLUMN_SUMMARY: return AUTHORITY + " " + nonce;
                case Root.COLUMN_FLAGS: return Root.FLAG_LOCAL_ONLY;
                case Root.COLUMN_ICON: return android.R.drawable.ic_menu_agenda;
                case Root.COLUMN_MIME_TYPES: return MIME;
                default: return null;
            }
        }
        Object documentColumn(String id, String column) throws FileNotFoundException {
            boolean file = leaf.equals(id);
            if (!file && !folder.equals(id) && !ROOT.equals(id)) throw unavailable();
            switch (column) {
                case Document.COLUMN_DOCUMENT_ID: return id;
                case Document.COLUMN_DISPLAY_NAME: return ROOT.equals(id) ? TITLE : id;
                case Document.COLUMN_MIME_TYPE: return file ? MIME : Document.MIME_TYPE_DIR;
                case Document.COLUMN_FLAGS: return file ? 0 : Document.FLAG_DIR_BLOCKS_OPEN_DOCUMENT_TREE;
                case Document.COLUMN_SIZE: return file ? SIZE : null;
                case Document.COLUMN_LAST_MODIFIED: return file ? 946684800000L : null; // signed ZIP entry, 2000-01-01
                default: return null; // Never project DATA, a private path, or non-SAF metadata.
            }
        }
    }

    /** Bounds a positional read to the signed asset, not the signing block or adjacent APK members. */
    static int readCount(long offset, int requested, int capacity) {
        if (offset < 0 || requested < 0 || requested > capacity) return -1;
        return offset >= SIZE ? 0 : (int)Math.min((long)requested, SIZE - offset);
    }

    @Override public Cursor queryRoots(String[] projection) {
        String[] cols = projection == null ? ROOT_COLUMNS : projection;
        MatrixCursor result = new MatrixCursor(cols, 1);
        MatrixCursor.RowBuilder row = result.newRow();
        for (String col : cols) row.add(tree.rootColumn(col));
        return result;
    }
    private static Cursor document(Tree tree, String id, String[] projection) throws FileNotFoundException {
        // Check the ID even for a caller requesting zero columns.
        tree.documentColumn(id, Document.COLUMN_DOCUMENT_ID);
        String[] cols = projection == null ? DOC_COLUMNS : projection;
        MatrixCursor result = new MatrixCursor(cols, 1);
        MatrixCursor.RowBuilder row = result.newRow();
        for (String col : cols) row.add(tree.documentColumn(id, col));
        return result;
    }
    @Override public Cursor queryDocument(String id, String[] projection) throws FileNotFoundException {
        return document(tree, id, projection);
    }
    @Override public Cursor queryChildDocuments(String parent, String[] projection, String sortOrder) throws FileNotFoundException {
        return document(tree, tree.child(parent), projection);
    }
    @Override public ParcelFileDescriptor openDocument(String id, String mode, CancellationSignal signal) throws FileNotFoundException {
        if (!"r".equals(mode) || !tree.leaf.equals(id)) throw unavailable();
        if (signal != null) signal.throwIfCanceled();
        final AssetFileDescriptor asset;
        try { asset = getContext().getAssets().openFd("fixture.zim"); }
        catch (IOException e) { throw unavailable(); }
        HandlerThread worker = new HandlerThread("Kiwix fixture reader");
        boolean handedOff = false;
        try {
            final long start = asset.getStartOffset();
            if (asset.getDeclaredLength() != SIZE || start < 0 || start > Long.MAX_VALUE - SIZE) throw unavailable();
            worker.start();
            ProxyFileDescriptorCallback reader = new ProxyFileDescriptorCallback() {
                @Override public long onGetSize() { return SIZE; }
                @Override public int onRead(long offset, int size, byte[] buffer) throws ErrnoException {
                    int count = readCount(offset, size, buffer.length);
                    if (count < 0) throw new ErrnoException("read", OsConstants.EINVAL);
                    if (count == 0) return 0;
                    try {
                        int n = Os.pread(asset.getFileDescriptor(), buffer, 0, count, start + offset);
                        if (n == 0) throw new ErrnoException("read", OsConstants.EIO);
                        return n;
                    } catch (InterruptedIOException e) { throw new ErrnoException("read", OsConstants.EINTR); }
                }
                @Override public void onRelease() { release(asset, worker); }
            };
            if (signal != null) signal.throwIfCanceled();
            ParcelFileDescriptor proxy = getContext().getSystemService(StorageManager.class).openProxyFileDescriptor(
                    ParcelFileDescriptor.MODE_READ_ONLY, reader, new Handler(worker.getLooper()));
            handedOff = true;
            return proxy;
        } catch (IOException e) { throw unavailable(); }
        finally { if (!handedOff) release(asset, worker); }
    }
    private static void release(AssetFileDescriptor asset, HandlerThread worker) {
        try { asset.close(); } catch (IOException ignored) {}
        finally { worker.quitSafely(); }
    }
}
