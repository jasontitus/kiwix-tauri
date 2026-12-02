package org.kiwix.workbench.qa012.test;

import android.provider.DocumentsContract.Document;
import android.provider.DocumentsContract.Root;
import java.io.FileNotFoundException;
import java.util.Objects;

/** Host JVM: exercise the real install-bound projection, finite tree, and immutable slice bounds. */
final class FixtureDocumentsProviderTest {
    private static void eq(Object expected, Object actual) {
        if (!Objects.equals(expected, actual)) throw new AssertionError("unexpected fixture projection");
    }
    private interface Probe { void run() throws FileNotFoundException; }
    private static void absent(Probe probe) throws Exception {
        try { probe.run(); } catch (FileNotFoundException expected) { return; }
        throw new AssertionError("accepted unknown fixture document");
    }
    public static void main(String[] args) throws Exception {
        // Only this host-test class accepts a scratch directory; FixtureMarker.main accepts no input.
        if (args.length == 1) { System.out.println(FixtureMarker.load(java.nio.file.Paths.get(args[0]))); return; }
        String nonce = "0000000000000000000004d2", leaf = "WikipediaQA-" + nonce + ".zim";
        String folder = "000-KiwixQA-" + nonce;
        for (String bad : new String[]{null, "", nonce + "a", "a", nonce.toUpperCase(java.util.Locale.ROOT),
                                       nonce.substring(0, 23) + "/", nonce.substring(0, 23) + "\n"})
            try { new FixtureDocumentsProvider.Tree(bad); throw new AssertionError("accepted malformed marker"); }
            catch (IllegalStateException expected) {}

        long bytes = 333429922L;
        eq(-1, FixtureDocumentsProvider.readCount(-1, 1, 1));
        eq(-1, FixtureDocumentsProvider.readCount(0, -1, 1));
        eq(-1, FixtureDocumentsProvider.readCount(0, 2, 1));
        eq(0, FixtureDocumentsProvider.readCount(1, 0, 0));
        eq(2, FixtureDocumentsProvider.readCount(100, 2, 2));
        eq(1, FixtureDocumentsProvider.readCount(bytes - 1, 1024, 1024));
        eq(0, FixtureDocumentsProvider.readCount(bytes, 1, 1));
        eq(0, FixtureDocumentsProvider.readCount(Long.MAX_VALUE, 1, 1));

        FixtureDocumentsProvider.Tree tree = new FixtureDocumentsProvider.Tree(nonce);
        eq(nonce, tree.nonce);
        eq(false, tree.nonce.equals(new FixtureDocumentsProvider.Tree("ffffffffffffffffffffffff").nonce));
        String root = (String)tree.rootColumn(Root.COLUMN_DOCUMENT_ID);
        eq("Kiwix QA fixtures", tree.rootColumn(Root.COLUMN_TITLE));
        eq("org.kiwix.workbench.qa012.test.fixture " + nonce, tree.rootColumn(Root.COLUMN_SUMMARY));
        eq(Root.FLAG_LOCAL_ONLY, tree.rootColumn(Root.COLUMN_FLAGS));
        eq("application/x-zim", tree.rootColumn(Root.COLUMN_MIME_TYPES));
        eq(null, tree.rootColumn("_data"));
        eq(folder, tree.child(root)); eq(leaf, tree.child(folder)); absent(() -> tree.child(leaf));
        for (String id : new String[]{root, folder, leaf}) {
            boolean file = leaf.equals(id);
            eq(id, tree.documentColumn(id, Document.COLUMN_DOCUMENT_ID));
            eq(root.equals(id) ? "Kiwix QA fixtures" : id, tree.documentColumn(id, Document.COLUMN_DISPLAY_NAME));
            eq(file ? "application/x-zim" : Document.MIME_TYPE_DIR, tree.documentColumn(id, Document.COLUMN_MIME_TYPE));
            eq(file ? 0 : Document.FLAG_DIR_BLOCKS_OPEN_DOCUMENT_TREE, tree.documentColumn(id, Document.COLUMN_FLAGS));
            eq(file ? bytes : null, tree.documentColumn(id, Document.COLUMN_SIZE));
            eq(file ? 946684800000L : null, tree.documentColumn(id, Document.COLUMN_LAST_MODIFIED));
            eq(null, tree.documentColumn(id, "_data"));
        }
        for (String bad : new String[]{"", "..", "/", "fixtures/" + folder, leaf + "/..", "WikipediaQA-" + nonce + "1.zim"}) {
            absent(() -> tree.child(bad)); absent(() -> tree.documentColumn(bad, Document.COLUMN_DOCUMENT_ID));
        }
        System.out.println("PASS immutable fixture slice bounds, install-bound projection, and foreign ID refusals");
    }
}
