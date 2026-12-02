"""Exercise guard expressions taken from the candidate, not a substitute acceptance run."""
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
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
static String linkFrame(Surface s,Action a){return frames[Math.min(reads++,frames.length-1)];}static void ownedWindow(Surface s,Object x,Object y){}static Target resolve(Surface s,Action a,Object initial,Object match,boolean waiting){return missing-->0?null:anchor;}
static Target read(Action a,int absent,String... timeline){SystemClock.now=0;reads=0;frames=timeline;missing=absent;Surface s=new Surface();Object match=new Object();ACQUIRE return t;}
static void reject(String reason,Runnable r){try{r.run();}catch(IllegalStateException e){if(reason.equals(e.getMessage()))return;throw e;}throw new AssertionError(reason);}
static class P {String window;P(String w){window=w;}}
static P launchCandidate;static String launchWait;static int launchWindow=-1,launchSince;static P screen(int id,P fresh){COLD return fresh;}
public static void main(String[]a){for(Action action:Action.values()){if(read(action,1,null,"A","A","A")!=anchor||reads!=4)throw new AssertionError();reject("named article document changed",()->read(action,1,"A","A","B"));reject("link acquire absent",()->read(action,20,"A"));}
reject("index frame not ready",()->read(Action.ANIMAL,0,(String)null));reject("named article document absent",()->read(Action.EUK,0,(String)null));
P splash=new P("splash"),app=new P("decor");if(screen(10,splash)!=null||screen(11,app)!=null||screen(11,app)!=app)throw new AssertionError();System.out.println("PASS both links hydrate without decorative nodes; changed frame, missing target, missing frame refuse; launch 10->11->11");}}
'''.replace('ACQUIRE',acquire).replace('COLD',cold)
with TemporaryDirectory() as temp:
 f=Path(temp)/'ReplayAdmission.java';f.write_text(source);subprocess.run(['java',str(f)],check=True)
print('Source order: freshness/deadline/route/overlay/pinned local guards present before admission; pressed-side identity before UP then CANCEL.')
