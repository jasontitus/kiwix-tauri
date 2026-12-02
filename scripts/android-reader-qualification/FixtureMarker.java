package org.kiwix.workbench.qa012.test;

import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.nio.channels.FileLock;
import java.nio.file.FileAlreadyExistsException;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.NoSuchFileException;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.nio.file.StandardCopyOption;
import java.nio.file.StandardOpenOption;
import java.nio.file.attribute.BasicFileAttributes;
import java.nio.file.attribute.PosixFilePermissions;
import java.security.SecureRandom;

/** TEST-only marker. No archive, URI, provider call, or host-selected path. */
public final class FixtureMarker {
    private FixtureMarker() {}
    private static final int BYTES = 12;
    private static final String HEX = "0123456789abcdef";

    static boolean valid(String s) {
        if (s == null || s.length() != BYTES * 2) return false;
        for (int i = 0; i < s.length(); i++) if (HEX.indexOf(s.charAt(i)) < 0) return false;
        return true;
    }

    private static String read(Path file) throws IOException {
        BasicFileAttributes attrs = Files.readAttributes(file, BasicFileAttributes.class, LinkOption.NOFOLLOW_LINKS);
        if (!attrs.isRegularFile() || attrs.size() != BYTES) throw new IOException("invalid marker");
        byte[] value = new byte[BYTES];
        try (FileChannel in = FileChannel.open(file, StandardOpenOption.READ, LinkOption.NOFOLLOW_LINKS)) {
            ByteBuffer buffer = ByteBuffer.wrap(value);
            while (buffer.hasRemaining()) if (in.read(buffer) < 1) throw new IOException("invalid marker");
        }
        char[] text = new char[BYTES * 2];
        for (int i = 0; i < BYTES; i++) {
            text[2*i] = HEX.charAt((value[i] & 255) >>> 4);
            text[2*i+1] = HEX.charAt(value[i] & 15);
        }
        return new String(text);
    }

    private static final class Refusal extends IOException {
        final String code;
        Refusal(String code) { super(code); this.code = code; }
    }

    // A permanent lock inode serializes the provider and helper; process death
    // releases its kernel lock. Never replace a marker after it was published.
    static synchronized String load(Path files) throws IOException {
        try { Files.createDirectory(files, PosixFilePermissions.asFileAttribute(PosixFilePermissions.fromString("rwx------"))); }
        catch (FileAlreadyExistsException exists) {
            if (!Files.isDirectory(files, LinkOption.NOFOLLOW_LINKS)) throw new Refusal("marker-directory");
        }
        Path marker = files.resolve(".fixture-marker");
        Path lock = files.resolve(".fixture-marker.lock");
        String phase = "marker-lock";
        try (FileChannel channel = FileChannel.open(lock, StandardOpenOption.CREATE, StandardOpenOption.WRITE,
                                                    LinkOption.NOFOLLOW_LINKS); FileLock held = channel.lock()) {
            phase = "marker-read";
            try { return read(marker); } catch (NoSuchFileException unpublished) { /* first use */ }
            phase = "marker-create";
            Path candidate = Files.createTempFile(files, ".fixture-marker-", ".new",
                    PosixFilePermissions.asFileAttribute(PosixFilePermissions.fromString("rw-------")));
            try {
                byte[] random = new byte[BYTES];
                new SecureRandom().nextBytes(random);
                try (FileChannel out = FileChannel.open(candidate, StandardOpenOption.WRITE, LinkOption.NOFOLLOW_LINKS)) {
                    ByteBuffer buffer = ByteBuffer.wrap(random);
                    while (buffer.hasRemaining()) out.write(buffer);
                    out.force(true);
                }
                phase = "marker-publish";
                Files.move(candidate, marker, StandardCopyOption.ATOMIC_MOVE);
            } finally { Files.deleteIfExists(candidate); }
            phase = "marker-read";
            return read(marker);
        } catch (IOException | RuntimeException refused) { throw new Refusal(phase); }
    }

    /** Invoked only via run-as TEST --user 0 app_process with the installed TEST APK as CLASSPATH. */
    public static void main(String[] args) {
        try {
            Path data = Paths.get("/data/user/0/org.kiwix.workbench.qa012.test");
            if (args.length != 0 || !Files.isSameFile(Paths.get("/proc/self/cwd"), data)) throw new Refusal("marker-context");
            System.out.println(load(data.resolve("files")));
        } catch (Refusal refused) { System.err.println(refused.code); System.exit(1); }
        catch (IOException | RuntimeException refused) { System.err.println("marker-initialization"); System.exit(1); }
    }
}
