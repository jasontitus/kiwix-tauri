"""Exercise guard expressions taken from the candidate, not a substitute acceptance run."""
from pathlib import Path
from tempfile import TemporaryDirectory
import runpy, subprocess, sys
p=Path(__file__).resolve().parent
n=(p/'NativeTargetInput.java').read_text(); w=(p/'OwnedWindows.java').read_text()
def between(s,a,b): return s[s.index(a):s.index(b,s.index(a))]
# Exercise the actual acquisition loops: explicit hydration, exact original frame,
# and a fresh unique anchor, never thumbnail geometry or a post-on-animation retry.
acquire=between(n,'      String original=null;', '      String authority=linkAuthority(')
tap=n[n.index('  static void tap('):];local=tap[tap.index('    Target t=resolve(s,a,target,match);'):]
assert tap.index('sameLink(t,before)')<tap.index('linkContact(s,a,before,caption,row,authority,pin,previous.centerX(),previous.centerY())')<tap.index('    Target t=resolve(s,a,target,match);')
assert local.index('Contact c=new Contact(s,x,y);')<local.index('c.begin(down)')<local.index('pressed AX target changed')<local.index('c.end(up)')<local.index('c.cancel();return null;')
assert 'key.equals(pin.key)' in n and "u.search||u.hash||!['/index','/'].includes(u.pathname)" in n
assert 'require(SystemClock.elapsedRealtime()<ScopedReader.deadline,"stage timeout")' in n
cold=between(w,'if (launchCandidate == null || launchWindow != id','return fresh;')
assert 'if(initial) ready(local.getWindowId()==id' in w
assert 'admittedWeb=last.web;' in w and 'web==OwnedWindows.admittedWeb()' in n
pin=between(w,'int[] points=launchPoints(candidate,id);','appWindow = id;')
order=['int[] points=launchPoints(candidate,id);','Proof again=snapshot(false);','current(id,APP)==null','Local last=localOwner(id,true);','candidate.a==last.a','candidate.v==last.v','candidate.web==last.web','Arrays.equals(points,launchPoints(last,id))','SystemClock.elapsedRealtime()<ScopedReader.deadline','activity=last.a;decor=last.v;','app = first;']
assert [pin.index(s) for s in order]==sorted(pin.index(s) for s in order)
assert 'windowAt(windows,id,xy[0],xy[1])' in w and 'windowAt(windows,id,xy[2],xy[3])' in w
assert 'nativePoint(decor,w,xy[0],xy[1]);nativePoint(decor,w,xy[2],xy[3])' in n
source='''class ReplayAdmission {
static void require(boolean v,String m){if(!v)throw new IllegalStateException(m);}
enum Action{ANIMAL,EUK}static class Surface{}static class Target{}static class Receipt{Receipt(Surface s,int x,int y,int z,String original){}}
static class ScopedReader{static int deadline=500;}static class SystemClock{static int now;static int elapsedRealtime(){return now;}static int uptimeMillis(){return now;}static void sleep(int ms){now+=ms;}}
static String[] frames;static int reads,missing;static Target anchor=new Target();
static String linkFrame(Surface s,Action a){String result=frames[Math.min(reads++,frames.length-1)];if(result!=null && result.equals("LATE"))SystemClock.now=ScopedReader.deadline;return result;}static void ownedWindow(Surface s,Object x,Object y){}static Target resolve(Surface s,Action a,Object initial,Object match,boolean waiting,String[] miss){if(missing-->0){miss[0]=missing%2==0?"link acquire AX frame absent":"link acquire exact label absent";return null;}return anchor;}
static Target read(Action a,int absent,String... timeline){SystemClock.now=0;reads=0;frames=timeline;missing=absent;Surface s=new Surface();Object match=new Object();ACQUIRE return t;}
static void reject(String reason,Runnable r){try{r.run();}catch(IllegalStateException e){if(reason.equals(e.getMessage()))return;throw e;}throw new AssertionError(reason);}
static class P {String window;P(String w){window=w;}}
static P launchCandidate;static String launchWait;static int launchWindow=-1,launchSince;static P screen(int id,P fresh){COLD return fresh;}
public static void main(String[]a){for(Action action:Action.values()){if(read(action,1,null,"A","A","A")!=anchor||reads!=4)throw new AssertionError();reject("named article document changed",()->read(action,1,"A","A","B"));reject("link acquire exact label absent",()->read(action,20,"A"));reject("link acquire AX frame absent",()->read(action,21,"A"));reject("link acquire AX deadline before lookup",()->read(action,0,"LATE"));}
reject("index frame not ready",()->read(Action.ANIMAL,0,(String)null));reject("named article document absent",()->read(Action.EUK,0,(String)null));
P splash=new P("splash"),app=new P("decor");if(screen(10,splash)!=null||screen(11,app)!=null||screen(11,app)!=app)throw new AssertionError();System.out.println("PASS both links hydrate without decorative nodes; changed frame, missing target, missing frame refuse; launch 10->11->11");}}
'''.replace('ACQUIRE',acquire).replace('COLD',cold)
with TemporaryDirectory() as temp:
 f=Path(temp)/'ReplayAdmission.java';f.write_text(source);subprocess.run(['java',str(f)],check=True)
print('Source order: freshness/deadline/route/overlay/pinned local guards present before admission; pressed-side identity before UP then CANCEL.')
# Execute only the signing recipe's vocabulary generator, not the APK build. Feed
# the real signed reporter's status Bundle to the real, unconnected host decoder.
reasons=['link acquire '+s for s in (
    'AX deadline before lookup','AX frame absent','document chain empty','document chain branched','document child unavailable',
    'document child owner changed','document child interactive','named document empty','named document not visible',
    'different named container','document depth exhausted','exact label absent','exact label nonclickable','multiple ineligible clickable matches')]
assert len(set(reasons))==14
host=runpy.run_path(str(p/'run.py')); instrumentation=(p/'ReaderInstrumentation.java').read_text()
recipe=(p/'build-instrumentation.sh').read_text().split("""python3 - "$out/SafeFailure.java" <<'PY'\n""",1)[1].split('\nPY\n',1)[0]
report=between(instrumentation,'            String detail=ex instanceof','        }finally{')
witness=between(instrumentation,'    void witness(String fixed)', '\n')
package=host['TEST']; unknown='link acquire exact label absent /untrusted-extra'; retired='link acquire absent'
with TemporaryDirectory() as temp:
    td=Path(temp); safe=td/'SafeFailure.java'
    subprocess.run([sys.executable,'-B','-',str(safe)],input=recipe,text=True,cwd=p,check=True)
    driver=td/'ReplayReporter.java'
    driver.write_text('package '+package+'; class ReplayReporter { static final String TEST="'+package+'";'+"""
        static class Bundle {String key,value;void putString(String k,String v){key=k;value=v;}}
        void sendStatus(int code,Bundle b){System.out.println("INSTRUMENTATION_STATUS: "+b.key+"="+b.value);System.out.println("INSTRUMENTATION_STATUS_CODE: "+code);}
        WITNESS
        void report(Throwable ex){String stage="workflow";REPORT}
        public static void main(String[] data){ReplayReporter r=new ReplayReporter();for(String reason:data)r.report(new IllegalStateException(reason));
            IllegalStateException foreign=new IllegalStateException(data[0]);foreign.setStackTrace(new StackTraceElement[]{new StackTraceElement("outside.Reporter","emit","Caller.java",1)});r.report(foreign);
            r.report(new RuntimeException(data[0]));}
    }""".replace('WITNESS',witness).replace('REPORT',report))
    subprocess.run(['javac','-d',str(td),str(safe),str(driver)],check=True)
    output=subprocess.check_output(['java','-cp',str(td),package+'.ReplayReporter',*reasons,unknown,retired]).splitlines()
def decode(lines, expected):
    events=[]; decoder=host['Witnesses'](events.append,True)
    decoder.line(lines[0]);assert not events
    try:decoder.line(lines[1])
    except host['Failure'] as exc:assert str(exc)=='UI witness failed'
    else:raise AssertionError('failure admitted as success')
    assert events==expected and decoder.next==0,events
expected=reasons+['workflow']*4
assert len(output)==2*len(expected)
for index,reason in enumerate(expected):decode(output[2*index:2*index+2],['FAIL '+reason])
for bad in (unknown,retired):decode([('INSTRUMENTATION_STATUS: witness=FAIL '+bad).encode(),b'INSTRUMENTATION_STATUS_CODE: 0'],[])
print('PASS 14 specific acquisition refusals survive signed filtering and host decoding; unknown, retired, and untrusted-origin details do not.')
