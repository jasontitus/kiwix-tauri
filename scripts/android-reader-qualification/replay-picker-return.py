"""Replay the selected Files→QA gate using inert Activity/WM/AX observations, never a device."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

here = Path(__file__).resolve().parent
w = (here / 'OwnedWindows.java').read_text()
s = (here / 'ScopedReader.java').read_text()


def cut(text, first, after):
    i = text.index(first)
    return text[i:text.index(after, i)]


# The callback may not be moved before acknowledgement, run for navigation, or
# be used for a different leaf. Both original/fresh semantic row proofs precede it.
assert s.count('OwnedWindows.expectAppReturn(') == 1
click = cut(s, '  static Listing pickerClick(', '  static Listing openRow(')
assert ('check(live.performAction(AccessibilityNodeInfo.ACTION_CLICK),"node refused click");\n'
        'if("owned-zim".equals(step))OwnedWindows.expectAppReturn(original.window);') in '\n'.join(line.strip() for line in click.splitlines())
assert click.index('PickerContact.acquire(') < click.index('OwnedWindows.expectAppReturn(')
assert 'folder?"owned-directory":"owned-zim"' in s
assert '!s.leafSelected && !s.pickerFinished && windowId == s.pickerWindow' in w
assert 'if(initial) ready(local.getWindowId()==id,returning()?"QA return decor AX mismatch"' in w
assert 'initial?NativeTargetInput.emptyWeb(v,id):null' in w

# Run the actual readRoot branch and return state machine. The unrelated first
# launch branch must be unreachable in every test; its independent replay is
# replay-admission.py. All Android observations below are supplied by the fixture.
read_root = cut(w, '    private AccessibilityNodeInfo readRoot()', '    // Prove the welcome')
start = read_root.index('            if (app == null) {\n                Proof first')
end = read_root.index('                appWindow = id;\n            }', start) + len('                appWindow = id;\n            }')
read_root = read_root[:start] + '            if(app==null)throw new AssertionError("unexpected launch");\n' + read_root[end:]
source = '''class OwnedWindows {
  static final int APP=1,FILES=2;static final String QA="qa",picker="files";
  enum Fault{UNKNOWN,WINDOW,SESSION,CALLER,ROOT;final String receipt=name();}
  static class ScopedReader{static long deadline=9000;static void check(boolean pass,String reason){if(!pass)throw new IllegalStateException(reason);}}
  static class SystemClock{static long now;static long elapsedRealtime(){return now;}static long uptimeMillis(){return now;}}
  static void require(boolean pass,Fault fault){ScopedReader.check(pass,fault.receipt);}
  static class Activity{int getTaskId(){return 42;}}
  static class View{}static class WebView extends View{}
  static class Inst{int uid=1;Inst getTargetContext(){return this;}Inst getApplicationInfo(){return this;}}
  static class AccessibilityNodeInfo{int id;String pkg;int getWindowId(){return id;}String getPackageName(){return pkg;}}
  static int roots;
  static class AccessibilityWindowInfo{static final int TYPE_APPLICATION=1;int id,tag;int getType(){return 1;}
    int getId(){return id;}boolean isInPictureInPictureMode(){return false;}AccessibilityNodeInfo getRoot(int flags){roots++;
    AccessibilityNodeInfo node=new AccessibilityNodeInfo();node.id=id;node.pkg=tag==APP?QA:picker;return node;}}
  static OwnedWindows session;Inst inst=new Inst();Activity activity=new Activity();View decor=new View();WebView admittedWeb=new WebView();
  Local local=new Local(activity,decor,admittedWeb);int localId=12;int appWindow=10,pickerWindow=11,launchWindow=-1,pendingWindow=-1;
  long pendingSince,snapshotCost;String launchWait="snapshot incomplete";Proof app,files,qaRead,filesRead;
  AccessibilityWindowInfo focus;int role(int id){return focus!=null&&focus.id==id?focus.tag:0;}
  AccessibilityWindowInfo focused(){return focus;}AccessibilityWindowInfo current(int id,int role){return this.role(id)==role?focus:null;}
  Local localOwner(int id,boolean initial){ScopedReader.check(id==localId,initial?"QA return decor AX mismatch":"QA admitted decor AX mismatch");return local;}
  Proof snapshot(boolean isFiles){SystemClock.now+=snapshotCost;return isFiles?filesRead:qaRead;}
  void focus(int id,int role){focus=new AccessibilityWindowInfo();focus.id=id;focus.tag=role;}
  RETURN_STATE LOCAL PROOF ACK GATE ROOT
  static OwnedWindows start(){session=new OwnedWindows();SystemClock.now=0;roots=0;ScopedReader.deadline=9000;OwnedWindows d=session;
    d.app=app("a:42");d.qaRead=app("a:42");d.files=new Proof("f:42");d.files.result="a:42";d.files.window="files";
    d.files.uid=1;d.files.request="request";d.filesRead=d.files;d.expectingPicker=true;d.focus(12,APP);return d;}
  static Proof app(String id){Proof p=new Proof(id);p.window="wm";p.process="proc";p.pid=101;return p;}
  static void noRoot(OwnedWindows d){if(d.readRoot()!=null||roots!=0)throw new AssertionError("provisional root");}
  static void reject(String message,Runnable r){try{r.run();}catch(IllegalStateException e){if(e.getMessage().equals(message))return;throw e;}throw new AssertionError(message);}
  static OwnedWindows armed(){OwnedWindows d=start();expectAppReturn(11);return d;}
  static void same(boolean pass){if(!pass)throw new AssertionError();}
  public static void main(String[] args){
    {OwnedWindows d=start();reject("picker returned to app before selection",()->d.readRoot());same(roots==0&&d.appWindow==10);
      reject("QA return selection mismatch",()->expectAppReturn(12));d.files.result="other:42";reject("QA return selection mismatch",()->expectAppReturn(11));}
    {OwnedWindows d=armed();reject("QA return selection mismatch",()->expectAppReturn(11));d.focus(11,FILES);noRoot(d);d.focus(12,APP);noRoot(d);
      d.focus=null;noRoot(d);SystemClock.now+=230;d.focus(12,APP);noRoot(d);SystemClock.now+=229;noRoot(d);SystemClock.now++;
      same(d.readRoot()!=null&&d.appWindow==12&&d.pickerFinished&&roots==1);d.focus(11,FILES);reject("SESSION",()->d.readRoot());
      d.focus(13,APP);reject("WINDOW",()->d.readRoot());}
    {OwnedWindows d=armed();noRoot(d);d.focus(11,FILES);reject("SESSION",()->d.readRoot());}
    {OwnedWindows d=armed();d.focus(13,FILES);reject("SESSION",()->d.readRoot());}
    {OwnedWindows d=armed();d.focus(11,FILES);d.filesRead=app("other:42");reject("CALLER",()->d.readRoot());same(roots==0);}
    {OwnedWindows d=armed();d.focus(11,FILES);Proof changed=new Proof("other:42");changed.result=d.files.result;changed.uid=d.files.uid;
      changed.request=d.files.request;changed.window=d.files.window;d.filesRead=changed;reject("SESSION",()->d.readRoot());same(roots==0);}
    {OwnedWindows d=armed();noRoot(d);SystemClock.now=7999;d.snapshotCost=2;
      reject("QA return AX not settled",()->d.readRoot());same(!d.pickerFinished&&d.appWindow==10&&roots==0);}
    {OwnedWindows d=armed();noRoot(d);SystemClock.now=250;d.focus(13,APP);d.localId=13;noRoot(d);SystemClock.now+=230;
      same(d.readRoot()!=null&&d.appWindow==13);}
    {OwnedWindows d=armed();d.localId=10;d.focus(10,APP);noRoot(d);d.qaRead.window="replacement";
      reject("QA return WM window changed",()->d.readRoot());same(!d.pickerFinished&&roots==0);}
    {OwnedWindows d=armed();d.qaRead=app("other:42");reject("QA return ActivityRecord changed",()->d.readRoot());}
    {OwnedWindows d=armed();d.qaRead=app("a:43");reject("QA return task changed",()->d.readRoot());}
    {OwnedWindows d=armed();d.qaRead.pid++;reject("QA return process changed",()->d.readRoot());}
    {OwnedWindows d=armed();d.localId=10;reject("QA return decor AX mismatch",()->d.readRoot());}
    {OwnedWindows d=armed();d.local=new Local(new Activity(),d.decor,d.admittedWeb);reject("QA return local Activity changed",()->d.readRoot());}
    {OwnedWindows d=armed();d.local=new Local(d.activity,new View(),d.admittedWeb);reject("QA return decor changed",()->d.readRoot());}
    {OwnedWindows d=armed();d.local=new Local(d.activity,d.decor,new WebView());reject("QA return WebView changed",()->d.readRoot());}
    System.out.println("PASS acknowledged original Files session, separated return observations, new AX registration only, lost focus, deadline, premature/second picker and replaced QA identities");
  }
}'''
for marker, code in {
    'RETURN_STATE': cut(w, '    private boolean expectingPicker', '    private OwnedWindows('),
    'LOCAL': cut(w, '    private static final class Local', '    private Local localOwner('),
    'PROOF': cut(w, '    private static final class Proof', '    // The package argument'),
    'ACK': cut(w, '    static void expectAppReturn(', '    /** This is the reader'),
    'GATE': cut(w, '    private void resetReturn(', '    private AccessibilityNodeInfo readRoot()').replace('android.os.Process.myPid()', '101'),
    'ROOT': read_root,
}.items():
    # Replace only the marker declaration, not Fault enum constants or string literals.
    source = source.replace(' ' + marker + ('\n' if marker == 'ROOT' else ' '), ' ' + code + ('\n' if marker == 'ROOT' else ' '), 1)
with TemporaryDirectory() as td:
    f = Path(td) / 'OwnedWindows.java'
    f.write_text(source)
    subprocess.run(['java', str(f)], check=True)
