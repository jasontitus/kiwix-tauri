"""Exercise the canonical pre-action gates with inert AX/window/clock samples, never a device."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

here = Path(__file__).resolve().parent
native = (here / 'NativeTargetInput.java').read_text()
reader = (here / 'ScopedReader.java').read_text()


def section(start, end):
    begin = native.index(start)
    return native[begin:native.index(end, begin)]


# Exercise the decision that actually leads to ACTION_SET_TEXT. A partial overlay
# deliberately misses the center; a replacement keeps the same window and geometry.
assert 'NativeTargetInput.setBird(inst,input,args);' in reader
assert 'input.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT' not in reader
assert 'web==OwnedWindows.admittedWeb()' in native
assert 'input.getWindowId()==s.win && area.equals(bounds(input)) && descendant(input,s.host)' in native
assert 'n.getWindowId()==s.win && n.equals(input) && descendant(n,s.host)' in native
assert 't.same(before);' in section('static void scrollAnimal(', '    Receipt down=proof(s,Action.SCROLL')
assert 'Receipt move=proof(s,Action.SCROLL,t.box,x,at,null,pin,checked)' in native

source = '''import java.util.*;
class ReplayAction {
  static void require(boolean pass,String reason){if(!pass)throw new IllegalStateException(reason);}
  static class Display {static final int DEFAULT_DISPLAY=0;}
  static class Rect {
    int left,top,right,bottom;Rect(int l,int t,int r,int b){left=l;top=t;right=r;bottom=b;}
    boolean isEmpty(){return right<=left || bottom<=top;}
    boolean covers(Rect r){return left<=r.left && top<=r.top && right>=r.right && bottom>=r.bottom;}
    boolean overlaps(Rect r){return left<r.right && r.left<right && top<r.bottom && r.top<bottom;}
  }
  // Fixtures are rectangular, so a difference is nonempty exactly when containment fails.
  static class Region {
    enum Op {DIFFERENCE, INTERSECT} Rect v;Region(){}Region(Rect r){v=r;}
    boolean contains(int x,int y){return v.covers(new Rect(x,y,x+1,y+1));}
    boolean op(Rect r,Op o){if(o!=Op.INTERSECT)throw new AssertionError();return v.overlaps(r);}
    boolean op(Region r,Op o){if(o!=Op.DIFFERENCE)throw new AssertionError();return !r.v.covers(v);}
  }
  static class AccessibilityWindowInfo {
    static final int TYPE_APPLICATION=1;int id,layer;Rect area;boolean focus;
    AccessibilityWindowInfo(int i,int z,Rect r){id=i;layer=z;area=r;focus=id==1;}
    int getId(){return id;}int getDisplayId(){return 0;}int getLayer(){return layer;}int getType(){return 1;}
    boolean isActive(){return focus;}boolean isFocused(){return focus;}boolean isInPictureInPictureMode(){return false;}
    void getRegionInScreen(Region r){r.v=area;}
  }
  WINDOWS FIELD_WINDOW
  static class SystemClock {static long now;static long uptimeMillis(){return now;}static void sleep(long t){now+=t;}}
  static class Surface {int win=1;Object inst,decor,web=admitted;void state(){} }
  static Object admitted=new Object(),currentWeb;static Object web(Object decor){return currentWeb;}
  static class OwnedWindows {static Object admittedWeb(){return admitted;}}
  static class ScopedReader {static UI ui=new UI();}
  static class UI {void clearCache(){}List<AccessibilityWindowInfo> getWindows(){return windows;}}
  static List<AccessibilityWindowInfo> windows; static int writes;
  static class AccessibilityNodeInfo {static final int ACTION_SET_TEXT=2097152;boolean performAction(int what,Object args){writes++;return true;}}
  static class Receipt {long until=180;}
  static void nativeArea(Object decor,Object web,Rect area){} // Window-region and local WebView decisions are under test.
  static void main(Object inst,java.util.function.Supplier<Void> exec){exec.get();}
  static void write(Surface s,AccessibilityNodeInfo input,Rect area,Receipt field,Object args){ FINAL_WRITE }
  static class Target {String doc="Animal",node="Domain:",raw="raw",frame="frame",box="box";}
  ORIGIN_CLASS
  static ScrollOrigin[] observations;static int sample;static long lastReadCost;
  static ScrollOrigin observeScrollOrigin(Surface s){
    if(sample==observations.length){SystemClock.now+=8000;return null;}
    if(sample==observations.length-1)SystemClock.now+=lastReadCost;
    return observations[sample++];
  }
  SETTLE
  static void refuses(String reason,Runnable r){try{r.run();}catch(IllegalStateException e){if(reason.equals(e.getMessage()))return;throw e;}throw new AssertionError(reason);}
  static ScrollOrigin[] seq(ScrollOrigin... os){return os;}
  static ScrollOrigin acquire(ScrollOrigin[] os,long cost){SystemClock.now=0;sample=0;observations=os;lastReadCost=cost;return settledScrollOrigin(new Surface());}
  public static void main(String[] args){
    Rect area=new Rect(10,30,90,60);AccessibilityWindowInfo own=new AccessibilityWindowInfo(1,3,new Rect(0,0,100,100));
    AccessibilityWindowInfo other=new AccessibilityWindowInfo(2,4,new Rect(0,0,100,20));windows=Arrays.asList(own,other);
    Surface s=new Surface();currentWeb=admitted;Runnable act=()->write(s,new AccessibilityNodeInfo(),area,new Receipt(),null);
    for(int layer:new int[]{3,4}){other.layer=layer;other.area=new Rect(87,55,100,100);refuses("window overlaps search field",act);}
    other.area=new Rect(0,0,100,20);currentWeb=new Object();refuses("QA launch WebView changed",act);currentWeb=admitted;
    other.focus=true;refuses("foreign window has focus or active state",act);other.focus=false;
    own.area=new Rect(0,0,89,100);refuses("search field outside QA window",act);own.area=new Rect(0,0,100,100);
    SystemClock.now=180;refuses("stale local dispatch proof",act);SystemClock.now=0;
    if(writes!=0)throw new AssertionError("wrote despite rejection");act.run();if(writes!=1)throw new AssertionError();
    ScrollOrigin a=new ScrollOrigin(new Target(),"A"),b=new ScrollOrigin(new Target(),"B");
    refuses("scroll origin did not settle",()->acquire(seq(a,null,a),0));
    if(acquire(seq(a,b,b),0)!=b || sample!=3)throw new AssertionError();
    if(acquire(seq(a,null,a,a),0)!=a || sample!=4)throw new AssertionError();
    refuses("scroll origin did not settle",()->acquire(seq(a,a),7770));
    refuses("scroll origin did not settle",()->acquire(seq(a,a),7771));
    System.out.println("PASS partial field overlap, rebound WebView, focus, clipping, stale write, clear write; adjacent same-frame origins and completed-read deadline");
  }
}'''
for marker, start, end in [
    ('WINDOWS', '  static AccessibilityWindowInfo windowAt(', '  private static AccessibilityWindowInfo ownedWindow('),
    ('FIELD_WINDOW', '  private static void actionWindow(', '  static void setBird('),
    ('ORIGIN_CLASS', '  private static final class ScrollOrigin', '  private static ScrollOrigin observeScrollOrigin'),
    ('SETTLE', '  private static ScrollOrigin settledScrollOrigin(', '  static void scrollAnimal('),
]:
    source = source.replace(marker, section(start, end))
write = section('  static void setBird(', '  // Dismiss only the IME')
source = source.replace('FINAL_WRITE', write[write.index('    main(inst,()->{'):write.rindex('  }')].replace('main(inst,', 'main(s.inst,'))
with TemporaryDirectory() as td:
    f = Path(td) / 'ReplayAction.java'
    f.write_text(source)
    subprocess.run(['java', str(f)], check=True)

    # Run the actual renderer return vocabulary, including the difference
    # between a replaced index that is only observed and an actionable Animal.
    emit = ('class Frames {enum Action {ANIMAL("Wikipedia"), SCROLL("Animal");'
            'String document;Action(String doc){document=doc;}}'
            + section('  private static final String HOST =', '  private static final Pattern HOST_NAME')
            + section('  private static final String FRAME_ID=', '  private static final Pattern FRAME_KEY')
            + section('  private static String frameBody(', '  private static final String SHELL_GUARD=')
            + section('  private static final String SURFACE_COVER=', '  private static Receipt proof(')
            + 'public static void main(String[] args){System.out.println("function sample(){"+frameBody(Action.SCROLL,false,"")+"}");'
              'System.out.println("function contact(){"+frameBody(Action.SCROLL,true,"")+"}");'
              'System.out.println("function fieldCover(e,r,v){"+SURFACE_COVER+"return true;}");}}')
    f = Path(td) / 'Frames.java'
    f.write_text(emit)
    predicates = subprocess.check_output(['java', str(f)], text=True)
    fixture = """
let frames=[],pending=false,busy=false,hidden=false,id='00000000-0000-4000-8000-000000000000';
const authority='dd8a2bd2c05bac6c80746c30e14803fb-0123456789abcdef.localhost:3333';
const document={querySelectorAll:()=>frames};
const f={title:'Article: Animal',src:'http://'+authority+'/Animal',getClientRects:()=>[{}],
  getAttribute:()=>id,parentElement:{getAttribute:()=>busy?'true':'false'},classList:{contains:()=>pending},
  closest:s=>hidden&&s.includes('[inert]')?f:null};let hit=f;
function check(a,b){if(a!==b)throw Error('wrong frame decision');}
check(sample(),-4);frames=[f,f];check(sample(),-5);frames=[f];pending=true;check(sample(),-6);pending=false;
busy=true;check(sample(),-6);busy=false;hidden=true;check(sample(),-7);hidden=false;
f.title='Article: Wikipedia';f.src='http://'+authority+'/index';check(sample(),-12);check(contact(),-8);
f.src+='?other';check(sample(),-8);f.title='Article: Animal';f.src='https://example.org/';check(sample(),-10);
f.src='http://'+authority+'/Animal';check(sample(),id+'|'+authority);check(contact(),sample());
hit=null;check(contact(),-11);id='not-a-frame';check(sample(),-9);
console.log('PASS renderer loading/index observations, exact frame, authority, ambiguous/inert frame and obstructed contact');
const r={left:4,top:4,right:64,bottom:24,width:60,height:20},v={width:100,height:100},e={contains:x=>x===e,getBoundingClientRect:()=>r,getClientRects:()=>[r]};
const box=(l,t,h,b)=>({contains:()=>false,getClientRects:()=>[{left:l,top:t,right:h,bottom:b}]});
const backdrop=box(0,0,100,100),edge=box(63,5,80,15);let nodes=[e,backdrop],writes=0;
const off=box(82,1,95,20);let generated=null;const normal={transformStyle:'flat',clipPath:'none',opacity:'1',content:'none',visibility:'visible',display:'block',
  position:'relative',transform:'none',translate:'none',scale:'none',rotate:'none',perspective:'none',offsetPath:'none',filter:'none',webkitBoxReflect:'none',zoom:'1',
  paddingTop:'0px',paddingBottom:'0px',borderTopWidth:'0px',borderBottomWidth:'0px'};
let navMarker=null,layout='flex';const shell={querySelectorAll:s=>s.includes('aside.sidebar > nav.main-nav')&&navMarker?[navMarker]:[]};
e.closest=()=>shell;const matchMedia=()=>({matches:true});
const getComputedStyle=(o,p)=>o===off&&p==='::after'&&generated?{...normal,...generated}:o===off&&!p?{...normal,display:layout,writingMode:'horizontal-tb'}:normal;
document.getElementsByTagName=()=>nodes;
document.elementsFromPoint=(x,y)=>nodes.includes(edge)&&x>=63&&y>=5&&y<15?[edge,e,backdrop]:[e,backdrop];
const write=()=>{if(fieldCover(e,r,v)===true)writes++;};
nodes.push(edge);check(document.elementsFromPoint(34,14)[0],e);check(fieldCover(e,r,v),-13);write();check(writes,0);
nodes=[e,backdrop,off];generated={content:'""',position:'fixed',pointerEvents:'none'};check(document.elementsFromPoint(34,14)[0],e);
check(fieldCover(e,r,v),-13);write();check(writes,0);
generated.display='none';write();check(writes,1);generated.display='block';generated.visibility='hidden';write();check(writes,2);
generated=null;write();check(writes,3);
// Same dimensions as the real dot do not authorize a foreign origin or grid area.
off.getBoundingClientRect=()=>({top:85,bottom:95});off.clientTop=off.scrollTop=0;off.clientHeight=10;
generated={content:'""',position:'absolute',width:'4px',height:'4px',top:'auto',bottom:'3px',marginTop:'0px',marginBottom:'0px',boxShadow:'none',outlineStyle:'none',
  pointerEvents:'none',writingMode:'horizontal-tb',transform:'matrix(1, 0, 0, 1, -2, 0)',borderImageSource:'none',animationName:'none'};
write();check(writes,3);navMarker=off;write();check(writes,4);
// An explicitly positioned grid area can extend above its originating button:
// owner y=85..95, overflowing grid row y=16..26, bottom=3 and height=4 paint y=19..23.
layout='grid';generated.gridRowStart='2';generated.gridRowEnd='3';check(document.elementsFromPoint(34,14)[0],e);
check(fieldCover(e,r,v),-13);write();check(writes,4);layout='flex';off.getBoundingClientRect=()=>({top:12,bottom:22});write();check(writes,4);
console.log('PASS owner/grid/pseudo-only edge refuse before text write; verified disjoint navigation marker passes');
"""
    subprocess.run(['node'], input=predicates + fixture, text=True, check=True)

    # Only two recognized incomplete index states may restart acquisition.
    index = '''class Index {
      enum Action {ANIMAL} static class Surface {}
      static String frameObservation(Surface s,Action a){return value;}
      static String value;static String frameIdentity(String v){return "valid".equals(v)?v:null;}
      static void require(boolean ok,String reason){if(!ok)throw new IllegalStateException(reason);}
      STATUS KEY
      static void refuse(String v,String message){value=v;try{indexKey(null);}catch(IllegalStateException x){
        if(x.getMessage().equals(message))return;throw x;}throw new AssertionError(v);}
      public static void main(String[] args){for(String v:new String[]{"-4","-6"}){value=v;if(indexKey(null)!=null)throw new AssertionError();}
        refuse("-5","renderer article frame ambiguous");refuse("-10","renderer fixture authority invalid");
        refuse("false","renderer index route changed");refuse("null","renderer frame identity invalid");
        value="valid";if(!value.equals(indexKey(null)))throw new AssertionError();
        System.out.println("PASS index acquisition retries only absent/pending frames");}
    }'''.replace('STATUS', section('  private static void rendererStatus(', '  private static String indexKey(')).replace(
        'KEY', section('  private static String indexKey(', '  // Only inspect the owned shell'))
    f = Path(td) / 'Index.java'
    f.write_text(index)
    subprocess.run(['java', str(f)], check=True)
