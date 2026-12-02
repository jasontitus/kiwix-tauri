package org.kiwix.workbench.qa012.test;

import android.accessibilityservice.AccessibilityServiceInfo;
import android.app.Activity;
import android.app.UiAutomation;
import android.graphics.Rect;
import android.graphics.Region;
import java.util.Arrays;
import java.util.List;
import android.webkit.WebView;
import android.os.Looper;
import android.os.ParcelFileDescriptor;
import android.os.SystemClock;
import android.util.SparseIntArray;
import android.view.Display;
import android.view.View;
import android.view.accessibility.AccessibilityEvent;
import android.view.accessibility.AccessibilityNodeInfo;
import android.view.accessibility.AccessibilityWindowInfo;
import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;

/** Single-use, driver-thread session. The AX listener only attests package/window ID pairs. */
final class OwnedWindows {
    private static final String QA = "org.kiwix.workbench.qa012", MAIN = "org.kiwix.workbench.MainActivity";
    private static final String AOSP = "com.android.documentsui", GOOGLE = "com.google.android.documentsui";
    private static final int APP = 1, FILES = 2;
    private static final int EVENTS = AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED | AccessibilityEvent.TYPE_WINDOW_CONTENT_CHANGED;
    private static final long LAUNCH_SETTLE_MS = 3000;
    private static OwnedWindows session;

    // Only this private, finite vocabulary may pass through to the external witness.
    private enum Fault {
        SETUP("window monitoring unavailable"), METADATA("window metadata unavailable"),
        EVENTS("window event conflict"), WINDOW("QA admitted AX window changed"), UNKNOWN("focused window role unresolved"), LOCAL("QA local owner mismatch"),
        TASK("QA task mismatch"), ROOT("window root identity mismatch"), COMMAND("activity projection unavailable"),
        INCOMPLETE("activity projection incomplete"), AMBIGUOUS("activity projection ambiguous"),
        MALFORMED("activity projection malformed"), CALLER("picker caller mismatch"),
        SESSION("picker session changed"), FIELDS("picker activity fields missing");
        final String receipt;
        Fault(String receipt) { this.receipt = receipt; }
    }

    // A provisional launch can legitimately move from the splash to a new Java/AX window.
    // Save the last bounded reason for the driver's deadline; a retry never grants a root or input.
    static final class Waiting extends IllegalStateException {
        Waiting(String reason) { super(reason); }
    }
    static void ready(boolean ok, String reason) { if (!ok) throw new Waiting(reason); }
    private String launchWait = "QA launch focus absent";
    static String timeoutReason(String fallback) {
        if(session!=null && session.returning())return session.returnWait;
        return session != null && session.app == null ? session.launchWait : fallback;
    }
    private static final class Refusal extends RuntimeException {
        final Fault fault;
        Refusal(Fault fault) { this.fault = fault; }
    }

    private static IllegalStateException receipt(RuntimeException ex, Fault fallback) {
        if (ex instanceof IllegalStateException && SafeFailure.known(ex.getMessage())) return (IllegalStateException) ex;
        return new IllegalStateException((ex instanceof Refusal ? ((Refusal) ex).fault : fallback).receipt);
    }

    private final UiAutomation ui;
    private final ReaderInstrumentation inst;
    private final String picker;
    private final byte[] appCommand, pickerCommand;
    private final SparseIntArray owners = new SparseIntArray();
    private boolean conflictingEvidence;
    private int appWindow = -1, pickerWindow = -1, pendingWindow = -1;
    private long pendingSince;
    private Activity activity;
    private View decor;
    private WebView admittedWeb;
    private Proof app, files;
    private Proof launchCandidate;
    private int launchWindow = -1;
    private long launchSince;
    private boolean expectingPicker, leafSelected, returnSawQA, pickerFinished;
    private long returnDeadline, returnSince;
    private int returnCandidate = -1;
    private String returnWait = "QA return focus not established";
    private boolean returning(){return leafSelected && !pickerFinished;}

    private OwnedWindows(UiAutomation ui, String picker, ReaderInstrumentation inst) {
        this.ui = ui;
        this.inst = inst;
        this.picker = picker;
        appCommand = command(false);
        pickerCommand = picker == null ? null : command(true);
    }

    static void configure(UiAutomation ui, String approvedPicker, ReaderInstrumentation inst) {
        try {
            require(session == null && ui != null && (inst == null ? approvedPicker == null : AOSP.equals(approvedPicker) || GOOGLE.equals(approvedPicker)), Fault.SETUP);
            OwnedWindows s = new OwnedWindows(ui, approvedPicker, inst);
            AccessibilityServiceInfo service = ui.getServiceInfo();
            service.packageNames = inst == null ? new String[]{QA} : new String[]{QA, approvedPicker};
            service.flags |= AccessibilityServiceInfo.FLAG_REPORT_VIEW_IDS | AccessibilityServiceInfo.FLAG_RETRIEVE_INTERACTIVE_WINDOWS;
            service.eventTypes = EVENTS;
            service.notificationTimeout = 0;
            ui.setServiceInfo(service);
            ui.setOnAccessibilityEventListener(s::observe);
            session = s;
        } catch (RuntimeException ex) { throw receipt(ex, Fault.SETUP); }
    }

    private static void require(boolean ok, Fault fault) {
        if (!ok) throw new Refusal(fault);
    }

    private void observe(AccessibilityEvent event) {
        int type = event.getEventType();
        if (type != AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED && type != AccessibilityEvent.TYPE_WINDOW_CONTENT_CHANGED) return;
        CharSequence name = event.getPackageName();
        int id = event.getWindowId();
        if (id < 0 || name == null) return;
        int role = QA.contentEquals(name) ? APP : picker != null && picker.contentEquals(name) ? FILES : 0;
        if (role == 0) return;
        synchronized (owners) {
            int old = owners.get(id);
            if (old != 0 && old != role || old == 0 && owners.size() >= 64) conflictingEvidence = true;
            else if (old == 0) owners.put(id, role);
        }
    }

    private int role(int id) {
        synchronized (owners) { require(!conflictingEvidence, Fault.EVENTS); return owners.get(id); }
    }

    /** The only caller arms this after its single successful native Add files dispatch. */
    static void expectPicker(int qaWindowId) {
        OwnedWindows s = session;
        if (s == null || s.inst == null || s.app == null || s.appWindow != qaWindowId || s.expectingPicker || s.files != null)
            throw new IllegalStateException(Fault.SESSION.receipt);
        s.expectingPicker = true;
    }

    // Called only after the exact provider-backed nonce leaf acknowledged ACTION_CLICK.
    static void expectAppReturn(int selectedWindow){
        OwnedWindows s=session;
        ScopedReader.check(s!=null && s.inst!=null && s.app!=null && s.files!=null && s.expectingPicker && !s.leafSelected &&
            !s.pickerFinished && selectedWindow==s.pickerWindow && s.app.record.equals(s.files.result) && s.app.task()==s.files.task(),"QA return selection mismatch");
        s.leafSelected=true;s.returnDeadline=SystemClock.elapsedRealtime()+8000;
    }
    /** This is the reader's already-proved QA window, never a new pin made by a native action. */
    static int nativeWindow(ReaderInstrumentation caller, Activity owner, View decor) {
        OwnedWindows s = session;
        if (s == null || caller == null || caller != s.inst || owner == null || owner != s.activity ||
            caller.currentActivity() != owner || decor == null || decor != s.decor || s.app == null || s.appWindow < 0 || (s.files != null && !s.pickerFinished))
            throw new IllegalStateException(Fault.LOCAL.receipt);
        return s.appWindow;
    }
    static WebView admittedWeb(){return session.admittedWeb;}

    static AccessibilityNodeInfo root() {
        try { return session.readRoot(); }
        catch (Waiting wait) {
            if(session.returning())session.resetReturn(wait.getMessage());else session.launchWait=wait.getMessage();
            return null;
        }
        catch (RuntimeException ex) { throw receipt(ex, Fault.METADATA); }
    }

    static void verifyPicker(int windowId) {
        try {
            OwnedWindows s = session;
            require(s != null && s.files != null && !s.leafSelected && !s.pickerFinished && windowId == s.pickerWindow && s.current(windowId, FILES) != null, Fault.SESSION);
            Proof fresh = s.snapshot(true);
            require(s.files.same(fresh) && s.current(windowId, FILES) != null, Fault.SESSION);
        } catch (RuntimeException ex) { throw receipt(ex, Fault.SESSION); }
    }

    // An AX action has no single physical hit point. The WHOLE actionable rectangle
    // must belong to this window. Read regions only, never other window roots or titles.
    static void verifyActionRegion(int window, Rect bounds) {
        session.ui.clearCache();
        verifyActionRegion(session.ui.getWindows(), window, bounds);
    }
    static void verifyActionRegion(List<AccessibilityWindowInfo> windows, int window, Rect bounds) {
        AccessibilityWindowInfo owner = NativeTargetInput.windowAt(windows, window, null, null);
        Region region = new Region(), outside = new Region(bounds);
        owner.getRegionInScreen(region);
        ScopedReader.check(!bounds.isEmpty() && !outside.op(region, Region.Op.DIFFERENCE), "picker target obscured");
        for (AccessibilityWindowInfo w : windows) {
            if (w.getDisplayId() != Display.DEFAULT_DISPLAY || w.getId() == window || w.getLayer() < owner.getLayer()) continue;
            w.getRegionInScreen(region);
            ScopedReader.check(!region.op(bounds, Region.Op.INTERSECT), "window overlaps target");
        }
    }

    // Never use the active-window root. getWindows returns metadata; require one window
    // accounting for BOTH focus and active state, then address only that immutable AX ID.
    private AccessibilityWindowInfo focused() {
        require(Looper.myLooper() != Looper.getMainLooper(), Fault.METADATA);
        ui.clearCache();
        AccessibilityWindowInfo candidate = null;
        for (AccessibilityWindowInfo w : ui.getWindows()) {
            if (w.getDisplayId() != Display.DEFAULT_DISPLAY || (!w.isFocused() && !w.isActive())) continue;
            if (candidate != null || !w.isActive() || !w.isFocused()) {
                launchWait="QA launch focus split"; return null;
            }
            candidate = w;
        }
        if (candidate == null) launchWait="QA launch focus absent";
        return candidate;
    }

    private AccessibilityWindowInfo current(int id, int expectedRole) {
        AccessibilityWindowInfo w = focused();
        return w != null && w.getId() == id && w.getType() == AccessibilityWindowInfo.TYPE_APPLICATION &&
            !w.isInPictureInPictureMode() && role(id) == expectedRole ? w : null;
    }

    // Android can recreate the Java Activity and its AX/WM windows during launch while
    // keeping the very same ActivityRecord and task. No provisional root is read. Bracket
    // the first window pin with two matching AM/WM proofs and samples of AX focus.
    private Proof settledLaunch(int id) {
        if (launchWindow == id && SystemClock.uptimeMillis() - launchSince < LAUNCH_SETTLE_MS) {
            launchWait = "QA launch window not settled"; return null;
        }
        Proof fresh = snapshot(false);
        if (fresh == null) { launchWindow = -1; return null; }
        if (current(id, APP) == null) { launchWindow = -1; launchWait = "QA launch focus changed"; return null; }
        ScopedReader.check(inst == null || fresh.pid == android.os.Process.myPid(), "QA launch process mismatch");
        require(launchCandidate == null || launchCandidate.record.equals(fresh.record) &&
            launchCandidate.process.equals(fresh.process) && launchCandidate.pid == fresh.pid, Fault.TASK);
        if (launchCandidate == null || launchWindow != id || !launchCandidate.window.equals(fresh.window)) {
            launchCandidate = fresh;
            launchWindow = id;
            launchSince = SystemClock.uptimeMillis();
            launchWait = "QA launch window not settled";
            return null;
        }
        return fresh;
    }

    private void resetReturn(String reason){returnCandidate=-1;returnWait=reason;}
    private void returnInTime(){ScopedReader.check(SystemClock.elapsedRealtime()<returnDeadline && SystemClock.elapsedRealtime()<ScopedReader.deadline,returnWait);}
    private void returnIdentity(Proof fresh){
        ScopedReader.check(app.task()==fresh.task(),"QA return task changed");
        ScopedReader.check(app.record.equals(fresh.record),"QA return ActivityRecord changed");
        ScopedReader.check(app.pid==fresh.pid && app.process.equals(fresh.process) && fresh.pid==android.os.Process.myPid(),"QA return process changed");
        ScopedReader.check(app.window.equals(fresh.window),"QA return WM window changed");
    }
    private void returnLocal(int id){
        Local live=localOwner(id,true);
        ScopedReader.check(live.a==activity && live.a.getTaskId()==app.task(),"QA return local Activity changed");
        ScopedReader.check(live.v==decor,"QA return decor changed");
        ScopedReader.check(live.web==admittedWeb,"QA return WebView changed");
    }
    // No AX root or actionable target is returned in the gap. Each sample ties
    // the current public AX handle back to the original, not a replacement WM window.
    private boolean returnSample(int id){
        returnSawQA=true;
        Proof fresh=snapshot(false);
        if(fresh==null){resetReturn(launchWait);return false;}
        returnIdentity(fresh);returnLocal(id);
        if(current(id,APP)==null){resetReturn("QA return focused AX changed");return false;}
        returnInTime();long now=SystemClock.elapsedRealtime();
        if(returnCandidate!=id){returnCandidate=id;returnSince=now;returnWait="QA return AX not settled";return false;}
        return now-returnSince>=230;
    }
    private AccessibilityNodeInfo readRoot() {
        if(returning())returnInTime();
        AccessibilityWindowInfo w = focused();
        if (w == null) { launchWindow = -1; if(returning())resetReturn("QA return focus not established");return null; }
        int id = w.getId();
        int role = w.getType() == AccessibilityWindowInfo.TYPE_APPLICATION && !w.isInPictureInPictureMode() ? role(id) : 0;
        if (role != APP) launchWindow = -1;
        if (role == 0) {
            if(returning())resetReturn("QA return AX role unresolved");
            if (app == null) { launchWait = Fault.UNKNOWN.receipt; return null; } // Never read the launcher.
            // A new focused window can reach getWindows before its package event arrives.
            long now = SystemClock.uptimeMillis();
            if (pendingWindow != id) { pendingWindow = id; pendingSince = now; }
            require(now - pendingSince < 1000, Fault.UNKNOWN);
            return null;
        }
        pendingWindow = -1;
        if (role == APP) {
            if(files!=null && !pickerFinished){
                ScopedReader.check(leafSelected,"picker returned to app before selection");
                if(!returnSample(id))return null;
            }else{
                require(appWindow < 0 || id == appWindow, Fault.WINDOW);
                if (app != null && inst != null) localOwner(id,false);
            }
            if (app == null) {
                Proof first = settledLaunch(id);
                if(first==null)return null;
                if(inst!=null){
                    Local candidate=localOwner(id,true);
                    require(first.task()==candidate.a.getTaskId(),Fault.TASK);
                    int[] points=launchPoints(candidate,id);
                    Proof again=snapshot(false);
                    if(again==null){launchWindow=-1;return null;}
                    if(current(id,APP)==null){launchWindow=-1;launchWait="QA launch focus changed";return null;}
                    require(first.record.equals(again.record),Fault.TASK);
                    ScopedReader.check(first.process.equals(again.process) && first.pid==again.pid,"QA launch process mismatch");
                    ScopedReader.check(first.window.equals(again.window),"QA launch WM window changed");
                    Local last=localOwner(id,true);
                    ScopedReader.check(candidate.a==last.a,"QA launch Activity changed");
                    ScopedReader.check(candidate.v==last.v,"QA launch decor changed");
                    ScopedReader.check(candidate.web==last.web,"QA launch WebView changed");
                    ScopedReader.check(Arrays.equals(points,launchPoints(last,id)),"QA launch target moved");
                    ready(SystemClock.elapsedRealtime()<ScopedReader.deadline,"QA launch proof expired");
                    activity=last.a;decor=last.v;admittedWeb=last.web;
                }
                app = first;
                appWindow = id;
            }
        } else {
            if (app == null) { launchWait = "QA launch unexpected picker"; return null; }
            require(expectingPicker && !pickerFinished && !returnSawQA && inst != null && (files == null || pickerWindow == id), Fault.SESSION);
            if(returning())resetReturn("QA return Files still focused");
            Proof fresh = snapshot(true);
            if (fresh == null || current(id, FILES) == null) return null;
            require(app.record.equals(fresh.result) && app.task() == fresh.task() && fresh.uid == inst.getTargetContext().getApplicationInfo().uid, Fault.CALLER);
            if (files == null) { files = fresh; pickerWindow = id; }
            else require(files.same(fresh), Fault.SESSION);
            if(returning())return null; // Selection consumed. No more Files roots or actions.
        }
        w = current(id, role);
        if (w == null) {if(returning())resetReturn("QA return focused AX changed");return null;}
        AccessibilityNodeInfo root = w.getRoot(0); // No prefetch or request for any other window.
        if (root == null || current(id, role) == null) {if(returning())resetReturn("QA return root not settled");return null;}
        require(root.getWindowId() == id && root.getPackageName() != null && (role == APP ? QA : picker).contentEquals(root.getPackageName()), Fault.ROOT);
        if(returning()){
            returnLocal(id);
            if(current(id,APP)==null){resetReturn("QA return focused AX changed");return null;}
            returnInTime();appWindow=id;pickerFinished=true;
        }
        return root;
    }

    // Prove the welcome witness and actual Add contact, not the WebView rectangle. Never read
    // another window's root, identity or title, or exempt any owner/type of overlay at a point.
    private int[] launchPoints(Local local,int id) {
        int[] xy=NativeTargetInput.emptyPoints(inst,local.web,id);
        ui.clearCache();
        List<AccessibilityWindowInfo> windows=ui.getWindows();
        NativeTargetInput.windowAt(windows,id,xy[0],xy[1]);
        NativeTargetInput.windowAt(windows,id,xy[2],xy[3]);
        ready(current(id,APP)!=null,"QA launch focus changed");
        return xy;
    }
    private static final class Local {
        final Activity a;final View v;final WebView web;
        Local(Activity a,View v,WebView web){this.a=a;this.v=v;this.web=web;}
    }
    private Local localOwner(int id,boolean initial) {
        return NativeTargetInput.main(inst,()->{
            Activity a=inst.currentActivity();
            ready(a!=null,"QA resumed Activity absent");
            ScopedReader.check(QA.equals(a.getPackageName()),"QA Activity package mismatch");
            ScopedReader.check(a.getComponentName()!=null && QA.equals(a.getComponentName().getPackageName()) &&
                MAIN.equals(a.getComponentName().getClassName()),"QA Activity component mismatch");
            ScopedReader.check(MAIN.equals(a.getClass().getName()),"QA Activity class mismatch");
            ScopedReader.check(!a.isFinishing(),"QA Activity finishing");
            ScopedReader.check(!a.isDestroyed(),"QA Activity destroyed");
            ScopedReader.check(!a.isInMultiWindowMode(),"QA Activity in multiwindow");
            ScopedReader.check(!a.isInPictureInPictureMode(),"QA Activity in picture in picture");
            ScopedReader.check(activity==null || activity==a,returning()?"QA return local Activity changed":"QA launch Activity changed");
            ready(a.getWindow()!=null,"QA Activity window absent");
            View v=a.getWindow().peekDecorView();ready(v!=null,"QA decor absent");
            ScopedReader.check(decor==null || decor==v,returning()?"QA return decor changed":"QA launch decor changed");
            ready(v.isAttachedToWindow(),"QA decor detached");
            ready(a.hasWindowFocus(),"QA Activity not focused");
            ready(v.hasWindowFocus(),"QA decor not focused");
            ScopedReader.check(v.getDisplay()!=null && v.getDisplay().getDisplayId()==Display.DEFAULT_DISPLAY,"QA decor display mismatch");
            AccessibilityNodeInfo local=v.createAccessibilityNodeInfo();
            ready(local!=null && local.getWindowId()>=0,"QA decor AX window absent");
            if(initial) ready(local.getWindowId()==id,returning()?"QA return decor AX mismatch":"QA decor AX window mismatch");
            else ScopedReader.check(local.getWindowId()==id,"QA admitted decor AX mismatch");
            return new Local(a,v,initial?NativeTargetInput.emptyWeb(v,id):null);
        });
    }

    private static final class Proof {
        final String record;
        String window, process, result, request;
        int pid = -1, uid = -1;
        boolean resumed, visible, open;
        Proof(String record) { this.record = record; }
        int task() { return Integer.parseInt(record.substring(record.indexOf(':') + 1)); }
        boolean same(Proof p) {
            return p != null && record.equals(p.record) && window.equals(p.window) && result.equals(p.result) &&
                request.equals(p.request) && uid == p.uid;
        }
    }

    // The package argument is NOT a privacy filter on API 36. Project the stream *in the
    // shell*, before it crosses the pipe. Only structural markers and bounded owner-0
    // identities are passed; foreign packages, window titles, intents, extras and paths are not.
    private static final String TOKEN = "([a-f0-9]{1,10})", NUMBER = "([0-9]{1,10})";
    private static String literal(String name) { return name.replace(".", "[.]"); }
    private static String record(String cmp) { return "ActivityRecord\\{" + TOKEN + " u0 " + cmp + " t" + NUMBER + "\\}"; }
    private static String project(String pattern, String replacement) {
        return "/^ *" + pattern.replace("/", "\\/") + "$/ {\ns@^ *" + pattern + "$@" + replacement + "@p\nd\n}\n";
    }
    private byte[] command(boolean forPicker) {
        String pkg = forPicker ? picker : QA;
        String qaComponent = literal(QA + "/" + MAIN);
        // ActivityRecord may abbreviate a class in its own package; WindowState uses a full name.
        String full = literal(pkg + "/" + (forPicker ? "com.android.documentsui.picker.PickActivity" : MAIN));
        String shortCmp = forPicker && AOSP.equals(pkg) ? literal(pkg + "/.picker.PickActivity") : full;
        String[] components = full.equals(shortCmp) ? new String[]{full} : new String[]{full, shortCmp};
        StringBuilder sed = new StringBuilder(3200);
        sed.append("/^(Display #| *Display: mDisplayId=|ActivityTaskSupervisor state:| *Resumed activities in task display areas| *ResumedActivity:| *\\* (Task\\{|Hist +#))/ {\n")
            .append("h\ns/.*/-/\nx\n") // clear the approved-Hist bit in hold space at EVERY block boundary
            .append(project("Display #0 \\(activities from top to bottom\\):", "ACT"))
            .append(project("Display: mDisplayId=0( .*)?", "WM"))
            .append("/^ *\\* Task\\{/{\ns/.*/TASK/p\nd\n}\n");
        String hist = "\\* Hist +#[0-9]+: ";
        for (String c : components) {
            sed.append("/^ *").append(hist).append(record(c).replace("/", "\\/")).append("$/ {\nh\ns/.*/owned/\nx\n")
                .append("s@^ *").append(hist).append(record(c)).append("$@H \\1:\\2@p\nd\n}\n");
        }
        sed.append("/^ *\\* Hist +#/{\ns/.*/H/p\nd\n}\ns/.*/OFF/p\nd\n}\n");
        for (String c : components) {
            sed.append(project("topResumedActivity=" + record(c), "T \\1:\\2"))
                .append(project("mFocusedApp=" + record(c), "F \\1:\\2"));
        }
        sed.append(project("mCurrentFocus=Window\\{" + TOKEN + " u0 " + full + "\\}", "C \\1"))
            .append("x\n/^owned$/!{\nx\nd\n}\nx\n") // nothing below this point reads fields of a foreign record
            .append(project("windows=\\[Window\\{" + TOKEN + " u0 " + full + "\\}\\]", "W \\1"))
            .append(project("state=RESUMED delayedResume=false finishing=false", "S"))
            .append(project("mVisibleRequested=true mVisible=true mClientVisible=true reportedDrawn=true reportedVisible=true", "V"));
        if (forPicker) {
            sed.append(project("launchedFromUid=" + NUMBER + " launchedFromPackage=" + literal(QA) + " launchedFromFeature=null userId=0", "L \\1"))
                .append(project("resultTo=" + record(qaComponent) + " resultWho=null resultCode=" + NUMBER, "R \\1:\\2 \\3"))
                .append("/^ *Intent \\{ act=android[.]intent[.]action[.]OPEN_DOCUMENT /{\ns/.*/I/p\nd\n}\n");
        } else {
            sed.append(project("app=ProcessRecord\\{" + TOKEN + " ([1-9][0-9]{0,8}):" + literal(QA) + "/u0a[0-9]{1,7}\\}", "P \\1 \\2"));
        }
        return ("set -o pipefail\n/system/bin/dumpsys -t 4 activity activities " + pkg +
            " 2>/dev/null | /system/bin/sed -nE '" + sed + "' && echo END\n").getBytes(StandardCharsets.US_ASCII);
    }

    // The cold observer is already a shell process with an in-process
    // UiAutomationConnection. Run the identical fixed projection directly;
    // shell-command descriptor transfer belongs to the remote instrumentation case.
    private BufferedReader projection(boolean pickerRecord) throws IOException {
        if (inst == null) {
            require(!pickerRecord && android.os.Process.myUid() == android.os.Process.SHELL_UID, Fault.COMMAND);
            Process process = new ProcessBuilder("/system/bin/sh", "-c", new String(appCommand, StandardCharsets.US_ASCII))
                .redirectError(new java.io.File("/dev/null")).start();
            process.getOutputStream().close();
            return new BufferedReader(new InputStreamReader(process.getInputStream(), StandardCharsets.US_ASCII));
        }
        return remoteProjection(pickerRecord);
    }

    private BufferedReader remoteProjection(boolean pickerRecord) throws IOException {
        ParcelFileDescriptor[] pipes;
        try { pipes = ui.executeShellCommandRw("/system/bin/sh"); }
        catch (RuntimeException ex) { throw new Refusal(Fault.COMMAND); }
        require(pipes != null && pipes.length == 2 && pipes[0] != null && pipes[1] != null, Fault.COMMAND);
        BufferedReader reader = new BufferedReader(new InputStreamReader(new ParcelFileDescriptor.AutoCloseInputStream(pipes[0]), StandardCharsets.US_ASCII));
        try (OutputStream script = new ParcelFileDescriptor.AutoCloseOutputStream(pipes[1])) {
            script.write(pickerRecord ? pickerCommand : appCommand);
        } catch (IOException | RuntimeException ex) {
            reader.close();
            throw ex;
        }
        return reader;
    }

    private Proof snapshot(boolean pickerRecord) {
        try (BufferedReader in = projection(pickerRecord)) {
            String top = null, focus = null, focusWindow = null;
            boolean activities = false, wm = false, ended = false;
            Proof chosen = null, block = null;
            for (String line; (line = in.readLine()) != null;) {
                require(!ended && line.length() < 80, Fault.MALFORMED);
                if ("END".equals(line)) { ended = true; continue; }
                if ("ACT".equals(line) || "WM".equals(line) || "OFF".equals(line)) {
                    activities = "ACT".equals(line); wm = "WM".equals(line); top = null; block = null;
                } else if ("TASK".equals(line)) { top = null; block = null; }
                else if ("H".equals(line)) block = null;
                else if (activities && line.startsWith("T ")) { require(top == null, Fault.AMBIGUOUS); top = line.substring(2); }
                else if (activities && line.startsWith("H ")) {
                    block = null;
                    if (line.substring(2).equals(top)) { require(chosen == null, Fault.AMBIGUOUS); block = chosen = new Proof(top); }
                } else if (wm && line.startsWith("F ")) { require(focus == null, Fault.AMBIGUOUS); focus = line.substring(2); }
                else if (wm && line.startsWith("C ")) { require(focusWindow == null, Fault.AMBIGUOUS); focusWindow = line.substring(2); }
                else if (block != null) {
                    if (line.startsWith("W ")) { require(block.window == null, Fault.AMBIGUOUS); block.window = line.substring(2); }
                    else if (line.startsWith("P ")) {
                        require(block.process == null, Fault.AMBIGUOUS); int at = line.indexOf(' ', 2);
                        block.process = line.substring(2, at); block.pid = Integer.parseInt(line.substring(at + 1));
                    }
                    else if (line.startsWith("R ")) {
                        require(block.result == null, Fault.AMBIGUOUS); int at = line.indexOf(' ', 2);
                        block.result = line.substring(2, at); block.request = line.substring(at + 1);
                    } else if (line.startsWith("L ")) { require(block.uid == -1, Fault.AMBIGUOUS); block.uid = Integer.parseInt(line.substring(2)); }
                    else if ("S".equals(line)) block.resumed = true;
                    else if ("V".equals(line)) block.visible = true;
                    else if ("I".equals(line)) block.open = true;
                }
            }
            require(ended, Fault.INCOMPLETE);
            if (!pickerRecord) {
                if (chosen==null) launchWait="QA top Activity not established";
                else if (!chosen.resumed) launchWait="QA top Activity not resumed";
                else if (!chosen.visible) launchWait="QA top Activity not visible";
                else if (!chosen.record.equals(focus)) launchWait="QA focused Activity mismatch";
                else if (chosen.window==null || !chosen.window.equals(focusWindow)) launchWait="QA focused window mismatch";
                else if (chosen.process==null) launchWait="QA Activity process absent";
                else return chosen;
                return null;
            }
            if (chosen==null || !chosen.resumed || !chosen.visible || !chosen.record.equals(focus) ||
                chosen.window==null || !chosen.window.equals(focusWindow)) return null;
            require(!pickerRecord || chosen.open && chosen.uid >= 0 && chosen.result != null && chosen.request != null, Fault.FIELDS);
            return chosen;
        } catch (IOException ex) { throw new Refusal(Fault.COMMAND); }
          catch (NumberFormatException | IndexOutOfBoundsException ex) { throw new Refusal(Fault.MALFORMED); }
    }
}
