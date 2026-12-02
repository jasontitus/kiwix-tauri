"""Replay actual bounded production guard expressions on hostile snapshots."""
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
p=Path(__file__).resolve().parent;n=(p/'NativeTargetInput.java').read_text();w=(p/'OwnedWindows.java').read_text()
def cut(s,start,end): i=s.index(start);return s[i:s.index(end,i)]
route=cut(n,'if(u.search||u.hash', '"'); js="const run=u=>{let id='doc';"+route+"};const base='http://fixture.localhost:9212';let key=run(new URL(base+'/index'));if(!key||key===run(new URL(base+'/'))||key===run(new URL('http://fixture.localhost:9222/index')))throw Error();for(const path of ['/index?other','/index#other','/Animal'])if(run(new URL(base+path)))throw Error();console.log('PASS changed index route, query, fragment and authority');";subprocess.run(['node','-e',js],check=True)
# Execute the renderer expression from the harness itself with inert, local fixture elements.
import json,re
literal=r'"(?:[^"\\]|\\.)*"'
expr=cut(n,'String script=', 'w.evaluateJavascript(script,').split('=',1)[1].strip().removesuffix(';')
terms=re.findall(literal+r'|SHELL|ADD_SELECTOR|size\[0\]',expr)
constants={key:json.loads(re.search(r'\b'+key+r'\s*=\s*('+literal+')',n)[1]) for key in ('SHELL','ADD_SELECTOR')}
constants['size[0]']='100'
script=''.join(json.loads(t) if t.startswith('"') else constants[t] for t in terms)
fixture="""const top=globalThis,window=top,location={origin:'http://tauri.localhost',pathname:'/',search:'',hash:''},visualViewport={scale:1,offsetLeft:0,offsetTop:0,width:100},devicePixelRatio=1,scrollX=0,scrollY=0;
const elem=(left,top)=>({textContent:'',contains(x){return this===x},closest(){return null},getBoundingClientRect(){return {left,top,width:10,height:10}}});
const h=elem(45,95),b=elem(75,15);h.textContent='Welcome to Kiwix';let heads=[h],buttons=[b],cover;const document={readyState:'complete',querySelectorAll(s){if(s==='.empty-state > h2')return heads;if(s==='header .workspace-actions button.icon-button[aria-label="Add files"]')return buttons;throw Error('selector mismatch')},elementFromPoint(x,y){let node=x===50&&y===100?h:x===80&&y===20?b:null;return node===cover?null:node;}};
const run=()=>SCRIPT;function check(answer){if(JSON.stringify(run())!==JSON.stringify(answer))throw Error('wrong launch decision');}
check([50,100,80,20]);cover=b;check(-7);cover=h;check(-6);cover=null;buttons=[b,b];check(-5);buttons=[b];b.disabled=true;check(-5);b.disabled=false;heads=[];check(-4);heads=[h];visualViewport.scale=2;check(-3);visualViewport.scale=1;document.readyState='loading';check(-2);document.readyState='complete';location.hash='#other';check(-1);console.log('PASS DOM shell, readiness, viewport, unique heading/Add and both contact hits');"""
subprocess.run(['node','-e',fixture.replace('SCRIPT',script)],check=True)
# Exact admission and target identity predicates: a moved or changed link cannot be activated.
expiry=cut(w,'ready(SystemClock.elapsedRealtime()<ScopedReader.deadline',';')+';'
pin=cut(w,'require(appWindow < 0 || id == appWindow',';')+';'
windows=cut(n,'static AccessibilityWindowInfo windowAt(', '  private static AccessibilityWindowInfo ownedWindow(')
frame=cut(n,'require(node.equals(other.node)',';')+';'
source='''import java.util.*;class Refuse {
 static class Display{static final int DEFAULT_DISPLAY=0;}
 static class Region{int l,t,r,b;boolean contains(int x,int y){return x>=l&&x<r&&y>=t&&y<b;}}
 static class AccessibilityWindowInfo{static final int TYPE_APPLICATION=1;int id,layer,l,t,r,b;boolean own;
  AccessibilityWindowInfo(int id,int layer,int l,int t,int r,int b){this.id=id;this.layer=layer;this.l=l;this.t=t;this.r=r;this.b=b;}
  int getLayer(){return layer;} int getDisplayId(){return 0;} int getId(){return id;} int getType(){return 1;} boolean isInPictureInPictureMode(){return false;}
  boolean isFocused(){return own;} boolean isActive(){return own;} void getRegionInScreen(Region v){v.l=l;v.t=t;v.r=r;v.b=b;}}
 WINDOWS
 static class SystemClock {static int now;static int elapsedRealtime(){return now;}} static class ScopedReader{static int deadline=20;}
 enum Fault{WINDOW}static void require(boolean ok,Object why){if(!ok)throw new IllegalStateException(why.toString());} static void ready(boolean ok,String why){require(ok,why);}
 static void start(int id,int appWindow){PIN EXPIRY}
 static class N {int win=11;int getWindowId(){return win;}}static class T{N node=new N();String frame="frame",box="clip",raw="raw",doc="doc";void same(T other){SAME}}
 static boolean click(T t,T fresh){t.same(fresh);return true;}
 static void rejects(Runnable action){try{action.run();}catch(IllegalStateException x){return;}throw new AssertionError();}
 public static void main(String[] args){AccessibilityWindowInfo own=new AccessibilityWindowInfo(11,4,0,0,100,200), bar=new AccessibilityWindowInfo(12,5,0,0,100,15);own.own=true;
 List<AccessibilityWindowInfo> ws=Arrays.asList(own,bar);windowAt(ws,11,50,100);windowAt(ws,11,84,24); // Untouched inset inside WebView bounds.
 for(int layer:new int[]{4,5}){bar.layer=layer;bar.b=25;rejects(()->windowAt(ws,11,84,24));bar.b=101;rejects(()->windowAt(ws,11,50,100));}
 bar.b=15;bar.own=true;rejects(()->windowAt(ws,11,84,24));bar.own=false;rejects(()->windowAt(ws,11,100,24));
 rejects(()->start(12,11));SystemClock.now=20;rejects(()->start(11,-1));SystemClock.now=19;start(11,-1);
 T t=new T(),q=new T();rejects(()->click(t,q));q.node=t.node;q.frame="other";rejects(()->click(t,q));q.frame=t.frame;
 q.box="moved";rejects(()->click(t,q));q.box=t.box;q.raw="moved";rejects(()->click(t,q));q.raw=t.raw;q.doc="new";rejects(()->click(t,q));q.doc=t.doc;if(!click(t,q))throw new AssertionError();System.out.println("PASS untouched inset, equal/higher overlay at either witness, foreign focus, outside region, changed window, deadline, changed node/document/projection");}}
'''.replace('WINDOWS',windows).replace('PIN',pin).replace('EXPIRY',expiry).replace('SAME',frame)
with TemporaryDirectory() as td:
 f=Path(td)/'Refuse.java';f.write_text(source);subprocess.run(['java',str(f)],check=True)
