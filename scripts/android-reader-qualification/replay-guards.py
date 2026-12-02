"""Replay the exact Java guard clauses, not platform input; no guest is contacted."""
from pathlib import Path
import subprocess, tempfile
p=Path(__file__).resolve().parent
s=(p/'NativeTargetInput.java').read_text()
reader=(p/'ScopedReader.java').read_text()
def method(source,declaration):
 start=source.index(declaration);return source[start:source.index('\n  }',start)+4]
document=reader[reader.index('  static AccessibilityNodeInfo document('):reader.index('  static boolean onScreen(')]+method(reader,'  static AccessibilityNodeInfo documentRect(')
def clause(start,end):
 assert s.count(start)==1,start
 return s[s.index(start):s.index(end,s.index(start))+len(end)]
same=clause('require(node.equals(other.node)', '"pressed target projection changed");')
unique=clause('require(hits[0]==null', 'hits[0]=n;')
route=s[s.index('  private static String spanUrl('):s.index('  private static final class Contact {')].replace('android.text.Spanned','Spanned').replace('android.text.style.URLSpan','URLSpan')
assert 'requestFocusNodeHref' not in s and 'getHitTestResult' not in s
# Only the fresh named document's body can turn a dispatched contact into an article pass.
flow=method(reader,'  static void flow(')
for dispatch,body in [('openLink("open-Animal-link"','article("Animal","organisms belonging to the biological kingdom")'),('openLink("open-Eukaryota-link"','article("Eukaryote","distinct cell nucleus")')]:
 assert flow.index(dispatch)<flow.index(body)
link=method(reader,'  static void openLink(')
assert 'NativeTargetInput.tap(inst,step,null,null);ok(step+"-dispatched");' in link and '-body' not in link
body_code=reader[reader.index('  interface Query {'):reader.index('  static AccessibilityNodeInfo await(')]+reader[reader.index('  static boolean onScreen('):reader.index('  static boolean id(')]+method(reader,'  static void mark(')
visual=method(s,'  private static void visualPaint(')
assert visual.index('postVisualStateCallback(')<visual.index('addOnDrawListener(listener)')<visual.index('s.web.invalidate()')<visual.index('drawn.get(')<visual.index('removeOnDrawListener(listener)')
click=s[s.index('    if(a.link()){',s.index('  static void tap(')):s.index('    Target t=resolve(s,a,target,match);')]
sampling=click[click.index('      AccessibilityNodeInfo caption=captionNode('):click.index('link samples lack common interior");')+len('link samples lack common interior");')]
geometry=method(s,'  static boolean admissibleBox(')
comparison=s[s.index('  private static void sameLink('):s.index('  private static Target resolve(')]
checks=s[s.index('  private static boolean ownedNode('):s.index('  private static void sameLink(')]
receipt=method(s,'  private static Receipt linkReceipt(');contact=method(s,'  private static void linkContact(')
assert 'performAction(AccessibilityNodeInfo.ACTION_CLICK)' not in s
for body,guards in [(click,['caption=captionNode(', 'visualPaint(s)', 'sameLink(t,before)', 'linkAuthority(a,before.node)', 'original.equals(linkFrame(s,a))', 'fresh=captionNode(', 'previous.intersect(box)', 'linkContact(s,a,before,caption,row,authority,pin,previous.centerX(),previous.centerY())']),
 (receipt,['Receipt ready=proof(', 'nativeArea(', 'actionWindow(', 'before.doc.refresh()', 'currentDocument(s,a,before)', 'checkedLink("activate"', 'interior(bounds(before.container)', 'interior(bounds(before.doc)', 'interior(bounds(before.node)', 'require(authority.equals(linkAuthority', 'return ready;']),
 (contact,['linkReceipt(s,a,before,caption,row,point,authority,pin,"down")', 'c.begin(down)', 'linkReceipt(s,a,before,caption,row,point,authority,pin,"pressed")','c.end(up)', 'c.cancel()'])]:
 last=-1
 for guard in guards:last=body.index(guard,last+1)
authority=clause('require(authority==null || key.endsWith', '"native link authority changed");')
target=s[s.index('  private static final class Target {'):s.index("  // Chromium's virtual provider")]
assert 'getChild' not in target and 'getParent' not in target and 'postOnAnimation' not in click
# These are the production predicates with inert replay values, not Android identity generation or input.
source='''import java.net.*;import java.util.*;import java.util.regex.*;
class Replay {
 static void require(boolean x,String m){if(!x)throw new IllegalStateException(m);}
 static final class Node {int win;Node(int n){win=n;}int getWindowId(){return win;}public boolean equals(Object n){return n instanceof Node;} public int hashCode(){return 1;}}
 static final class Snapshot {Node node;String raw,frame="frame",box="538,265,1080,788",doc="Wikipedia";Snapshot(int win,String r){node=new Node(win);raw=r;}void same(Snapshot other){SAME}}
 static void add(Object[] hits,Object n){UNIQUE}
 static final Pattern HOST_NAME=Pattern.compile("dd8a2bd2c05bac6c80746c30e14803fb-0123456789abcdef\\\\.localhost");
 static class URLSpan {String url;URLSpan(String url){this.url=url;}String getURL(){return url;}}
 static class Spanned implements CharSequence {String label;int start,end;URLSpan[] spans;Spanned(String label,int start,int end,String... urls){this.label=label;this.start=start;this.end=end;spans=Arrays.stream(urls).map(URLSpan::new).toArray(URLSpan[]::new);}
 public int length(){return label.length();}public CharSequence subSequence(int s,int e){return label.substring(s,e);}public char charAt(int n){return label.charAt(n);}public String toString(){return label;}
 URLSpan[] getSpans(int a,int b,Class<URLSpan> type){return spans;}int getSpanStart(URLSpan s){return start;}int getSpanEnd(URLSpan s){return end;}}
 static final String APP="owned";
 static class Rect {void setEmpty(){left=right=top=bottom=0;}Rect(){}Rect(Rect b){this(b.left,b.top,b.right,b.bottom);}Rect(int l,int t,int r,int b){left=l;top=t;right=r;bottom=b;}int width(){return right-left;}int height(){return bottom-top;}boolean intersect(Rect b){if(!intersects(this,b))return false;left=Math.max(left,b.left);top=Math.max(top,b.top);right=Math.min(right,b.right);bottom=Math.min(bottom,b.bottom);return true;}int centerX(){return (left+right)/2;}int centerY(){return (top+bottom)/2;}public boolean equals(Object o){if(!(o instanceof Rect))return false;Rect r=(Rect)o;return left==r.left&&top==r.top&&right==r.right&&bottom==r.bottom;}boolean isEmpty(){return right<=left || bottom<=top;}static boolean intersects(Rect a,Rect b){return a.left<b.right && b.left<a.right && a.top<b.bottom && b.top<a.bottom;}int left=1,top=2,right=10,bottom=15;}static class Surface {Object web=WEB,decor=new Object(),inst=new Object();void state(){}int win=1;float density=1;AccessibilityNodeInfo host=new AccessibilityNodeInfo();}
 static Rect bounds(AccessibilityNodeInfo n){return new Rect(n.rect);} GEOMETRY
 static boolean label(AccessibilityNodeInfo n,String name){return name.equals(n.getText())||name.equals(n.getContentDescription());}static boolean descendant(AccessibilityNodeInfo n,AccessibilityNodeInfo parent){for(;n!=null;n=n.parent)if(n.equals(parent))return true;return false;}
 static class AccessibilityNodeInfo {Map<String,Object> extras=new HashMap<>();CharSequence text,desc;Map<String,Object> getExtras(){return extras;}void ownedRead(){if(win!=1||!APP.equals(pkg))throw new AssertionError("foreign text access");}CharSequence getText(){ownedRead();return text;}CharSequence getContentDescription(){ownedRead();return desc;}void getBoundsInScreen(Rect dst){dst.left=rect.left;dst.top=rect.top;dst.right=rect.right;dst.bottom=rect.bottom;}
 static class AccessibilityAction{static final Object ACTION_CLICK=new Object();}List<Object> getActionList(){return clickable?Collections.singletonList(AccessibilityAction.ACTION_CLICK):Collections.emptyList();}
 boolean refresh=true,visible=true,enabled=true,clickable=true;String pkg=APP,cls="android.view.View";int win=1;Rect rect=new Rect();AccessibilityNodeInfo parent;List<AccessibilityNodeInfo> children=new ArrayList<>();
 boolean isHeading(){return false;}boolean refresh(){return refresh;}int getWindowId(){return win;}String getPackageName(){return pkg;}String getClassName(){return cls;}boolean isVisibleToUser(){return visible;}boolean isEnabled(){return enabled;}boolean isClickable(){return clickable;}
 AccessibilityNodeInfo getParent(){return parent;}int getChildCount(){return children.size();}AccessibilityNodeInfo getChild(int i){return children.get(i);}}
 static AccessibilityNodeInfo sentinel;
 static class Target {Rect raw=new Rect(),frame=new Rect(-8,2,10,15),box=new Rect();long checked;AccessibilityNodeInfo node,doc,container,first=sentinel;Target(AccessibilityNodeInfo n,AccessibilityNodeInfo d,AccessibilityNodeInfo f){node=n;doc=d;container=f;}}
 static String s(CharSequence x){return x==null?"":x.toString();}static class ScopedReader {static long deadline;static UI ui=new UI();static Set<String> passes=new HashSet<>();static void ok(String step){passes.add(step);}static void emit(String step){}static void check(boolean value,String failure){require(value,failure);}DOCUMENT BODYCODE}
 CHECKS COMPARISON REJECTED
 enum Action {ANIMAL("Animal"),EUK("Eukaryota");final String label,document;Action(String l){label=l;document=l.equals("Animal")?"Wikipedia":"Animal";}String linkPath(){return this==ANIMAL?"/Animal":"/Eukaryote";}}
 ROUTE
 static int witnesses,downs,ups,cancels;static class UI{void clearCache(){}Object getWindows(){return null;}}
 static final Object WEB=new Object();static class OwnedWindows{static AccessibilityNodeInfo active;static AccessibilityNodeInfo root(){return active;}static Object admittedWeb(){return WEB;}}static Object web(Object decor){return WEB;}
 static Runnable paintHook=()->{};static void visualPaint(Surface s){SystemClock.sleep(32);paintHook.run();}
 static void nativeArea(Object decor,Object web,Rect area){}static void actionWindow(Object windows,int win,Rect area,boolean link){}
 static class Receipt{String key;Receipt(String k){key=k;}}
 static void checkRoute(Action action,AccessibilityNodeInfo node,String key){String authority=linkAuthority(action,node);AUTHORITY witnesses++;}
 static class SystemClock {static long time;static long uptimeMillis(){return time;}static long elapsedRealtime(){return time;}static void sleep(int ms){time+=ms;}}
 static Target[] samples;static int reads,lastX,lastY;static String observedFrame;
 static Target resolve(Surface s,Action a,AccessibilityNodeInfo pinned,Object unused){return samples[reads++];}static String linkFrame(Surface s,Action a){return observedFrame;}
 static void sample(Surface s,Action a,Target t,String authority,Receipt pin,String original){SAMPLING}
 static Receipt proof(Surface s,Action a,Rect b,int x,int y,String authority,Receipt pin,long checked){require(x==b.centerX()&&y==b.centerY(),"unexpected point");String key=pin.key;AUTHORITY return pin;}
 static <T>T main(Object inst,java.util.function.Supplier<T> fn){return fn.get();}
 static Runnable onDown=()->{};static class Contact{boolean live;int x,y;Contact(Surface s,int x,int y){this.x=x;this.y=y;}void begin(Receipt r){if(live)throw new AssertionError();live=true;lastX=x;lastY=y;downs++;onDown.run();}
 void end(Receipt r){if(!live)throw new AssertionError();live=false;ups++;}void cancel(){if(live){live=false;cancels++;}}}
 INTERIOR CAPTION RECEIPT CONTACT
 static void commitBound(Action a,Target pinned,Target fresh,String key){sameLink(pinned,fresh);Surface s=new Surface();fresh.container.parent=s.host;AccessibilityNodeInfo cap=captionNode(a,fresh,s.win);require(cap!=null,"link Animal caption unavailable");IndexRow row=new IndexRow(bounds(sentinel),bounds(fresh.node));linkContact(s,a,fresh,cap,row,linkAuthority(a,fresh.node),new Receipt(key),fresh.box.centerX(),fresh.box.centerY());}
 static void pressedRefuses(String reason,Runnable ready,Runnable mutate){int d=downs,c=cancels;onDown=mutate;try{refuses(reason,ready);if(downs!=d+1||cancels!=c+1)throw new AssertionError(reason);}finally{onDown=()->{};}}
 static void predicates(){Surface s=new Surface();Rect area=new Rect();AccessibilityNodeInfo frame=new AccessibilityNodeInfo(),doc=new AccessibilityNodeInfo(),n=new AccessibilityNodeInfo();n.text="Animal";n.parent=doc;doc.parent=frame;frame.parent=s.host;
 for(String stage:new String[]{"acquire","rebind","activate"}){Runnable check=()->checkedLink(stage,s,Action.ANIMAL,n,doc,frame,stage.equals("activate")?null:area);check.run();String prefix="link "+stage+" ";n.refresh=false;refuses(prefix+"anchor refresh failed",check);n.refresh=true;
 n.win=2;refuses(prefix+"anchor window changed",check);n.win=1;n.pkg="wrong";refuses(prefix+"anchor package changed",check);n.pkg=APP;n.text="other";refuses(prefix+"anchor name changed",check);n.text="Animal";
 n.visible=false;refuses(prefix+"anchor hidden",check);n.visible=true;n.enabled=false;refuses(prefix+"anchor disabled",check);n.enabled=true;n.cls="Button";refuses(prefix+"anchor class changed",check);n.cls="android.view.View";
 n.clickable=false;refuses(prefix+"anchor click unavailable",check);n.clickable=true;n.rect.left=area.right;if(!stage.equals("activate"))refuses(prefix+"anchor bounds outside document",check);n.rect.left=area.left;
 n.parent=frame;refuses(prefix+"anchor outside document",check);n.parent=doc;doc.parent=s.host;refuses(prefix+"document outside frame",check);doc.parent=frame;frame.parent=null;refuses(prefix+"frame outside WebView",check);frame.parent=s.host;
 n.text="Eukaryota";refuses(prefix+"taxobox row changed",()->checkedLink(stage,s,Action.EUK,n,doc,frame,area));n.text="Animal";check.run();}}
 static void refuses(String why,Runnable r){int before=ups;try{r.run();}catch(IllegalStateException ex){if(!why.equals(ex.getMessage())||ups!=before)throw ex;return;}throw new AssertionError(why);}
 static void rejects(String label,Runnable r){try{r.run();}catch(IllegalStateException ex){System.out.println("PASS "+label);return;}throw new AssertionError(label);}
 static AccessibilityNodeInfo ax(AccessibilityNodeInfo parent,String name){AccessibilityNodeInfo n=new AccessibilityNodeInfo();n.parent=parent;n.text=name;n.clickable=false;n.rect=new Rect(0,0,40,40);if(parent!=null)parent.children.add(n);return n;}
 static void expectDoc(AccessibilityNodeInfo frame,String want){String[] miss={"unobserved"};Rect area=new Rect(0,0,40,40);if(ScopedReader.document(frame,"Wikipedia",area,miss)!=null||!miss[0].equals(want)||ScopedReader.document(frame,"Wikipedia",area)!=null)throw new AssertionError(miss[0]);}
 static void acquisitionDiagnostics(){
  AccessibilityNodeInfo f=ax(null,"Article content");expectDoc(f,"link acquire document chain empty");
  f.children.add(null);expectDoc(f,"link acquire document child unavailable");f.children.clear();
  AccessibilityNodeInfo d=ax(f,"Wikipedia");expectDoc(f,"link acquire named document empty");AccessibilityNodeInfo caption=ax(d,"Animal");
  if(ScopedReader.document(f,"Wikipedia",f.rect)!=d)throw new AssertionError("accepted structure changed");
  ax(f,"");expectDoc(f,"link acquire document chain branched");f.children.remove(1);
  d.win=2;expectDoc(f,"link acquire document child owner changed");d.win=1;d.pkg="foreign";expectDoc(f,"link acquire document child owner changed");d.pkg=APP;
  d.clickable=true;expectDoc(f,"link acquire document child interactive");d.clickable=false;
  d.visible=false;expectDoc(f,"link acquire named document not visible");d.visible=true;d.rect.left=d.rect.right;expectDoc(f,"link acquire named document not visible");d.rect.left=0;
  d.text="Other";expectDoc(f,"link acquire different named container");d.text="";caption.text="";AccessibilityNodeInfo wrapper=ax(ax(caption,""),"");ax(wrapper,"Wikipedia");expectDoc(f,"link acquire document depth exhausted");
  String[] miss={"link acquire exact label absent"};rejectedMatch(miss,false,"anchor class changed");if(!miss[0].equals("link acquire exact label nonclickable"))throw new AssertionError();
  rejectedMatch(miss,true,"anchor class changed");rejectedMatch(miss,false,"anchor class changed");if(!miss[0].equals("link acquire anchor class changed"))throw new AssertionError();
  rejectedMatch(miss,true,"anchor disabled");if(!miss[0].equals("link acquire multiple ineligible clickable matches"))throw new AssertionError();
  System.out.println("PASS finite document chain gates, unsafe aliases never adopted, exact-label-only and rejected clickable candidates remain diagnostic");
 }
 public static void main(String[] args){Snapshot a=new Snapshot(127,"538,265,1082,788");a.same(new Snapshot(127,a.raw));
  acquisitionDiagnostics();
 rejects("changed raw with identical clipped box",()->a.same(new Snapshot(127,"538,265,1081,788")));
 rejects("changed window even with equal provider node",()->a.same(new Snapshot(128,a.raw)));
 Object[] hits={null};add(hits,new Object());rejects("duplicate eligible link",()->add(hits,new Object()));
 String base="http://dd8a2bd2c05bac6c80746c30e14803fb-0123456789abcdef.localhost:3000";
 AccessibilityNodeInfo node=new AccessibilityNodeInfo();String role="AccessibilityNodeInfo.chromeRole",href="AccessibilityNodeInfo.targetUrl";String key="frame|"+URI.create(base).getRawAuthority()+'"';
 Runnable animal=()->checkRoute(Action.ANIMAL,node,key);refuses("native link role and href absent",animal);node.extras.put(href,base+"/Animal");refuses("native link role absent",animal);
 node.extras.put(role,"image");refuses("native link role invalid",animal);node.extras.put(role,"link");node.extras.remove(href);
 node.extras.put("url",base+"/Animal");refuses("native link href absent",animal);node.extras.put(href,5);refuses("native link href malformed",animal);
 node.extras.put(href,"bad uri");refuses("native link href malformed",animal);
 for(String suffix:new String[]{"/Bird","/animal","/Animal?a","/Animal#b","/%41nimal","/b/../Animal"}){node.extras.put(href,base+suffix);refuses("native link route invalid",animal);}
 for(String bad:new String[]{base.replace("http:","https:"),base.replace("//","//user@"),base.replace(":3000",":03000"),"http://example.org:3000"}){node.extras.put(href,bad+"/Animal");refuses("native link authority invalid",animal);}
 node.extras.put(href,base.replace(":3000",":3001")+"/Animal");refuses("native link authority changed",animal);
 node.extras.put(href,new StringBuilder(base+"/Animal"));animal.run();refuses("native link route invalid",()->checkRoute(Action.EUK,node,key));
 node.extras.put(href,base+"/Eukaryote");checkRoute(Action.EUK,node,key);if(witnesses!=2)throw new AssertionError();
 node.extras.remove(href);node.text="Animal";refuses("native link href absent",animal);node.text=new Spanned("Animal",0,6,"");refuses("native link href absent",animal);
 node.text=new Spanned("Animal",1,6,base+"/Animal");refuses("native link href span invalid",animal);node.text=new Spanned("Animal",0,6,base+"/Animal",base+"/Animal");refuses("native link href span invalid",animal);
 node.text=new Spanned("Bird",0,4,base+"/Animal");refuses("native link href absent",animal);node.text=new Spanned("Animal",0,6,base+"/Animal");animal.run();
 node.desc=new Spanned("Animal",0,6,base+"/Bird");refuses("native link href witnesses disagree",animal);node.desc=null;
 node.extras.put(href,base+"/Bird");refuses("native link href witnesses disagree",animal);node.extras.remove(href);
 node.text=null;node.desc=new Spanned("Eukaryota",0,9,base+"/Eukaryote");checkRoute(Action.EUK,node,key);if(witnesses!=4)throw new AssertionError();
 node.text=null;node.desc=null;node.extras.put(href,base+"/Animal");AccessibilityNodeInfo doc=new AccessibilityNodeInfo(),frame=new AccessibilityNodeInfo();Target pinned=new Target(node,doc,frame);
 refuses("link rebind document replaced",()->commitBound(Action.ANIMAL,pinned,new Target(node,new AccessibilityNodeInfo(),frame),key));
 refuses("link rebind frame replaced",()->commitBound(Action.ANIMAL,pinned,new Target(node,doc,new AccessibilityNodeInfo()),key));
 refuses("link rebind anchor replaced",()->commitBound(Action.ANIMAL,pinned,new Target(new AccessibilityNodeInfo(),doc,frame),key));
 frame.text="Article content";frame.clickable=false;doc.text="Wikipedia";doc.clickable=false;frame.children.add(doc);doc.children.add(node);node.text="Animal";node.parent=doc;doc.parent=frame;
 AccessibilityNodeInfo wrapper=new AccessibilityNodeInfo(),caption=new AccessibilityNodeInfo();wrapper.clickable=caption.clickable=false;wrapper.parent=node;caption.parent=wrapper;caption.text="Animal";node.children.add(wrapper);wrapper.children.add(caption);
 sentinel=new AccessibilityNodeInfo();sentinel.desc=FIRST_TITLE;sentinel.parent=doc;doc.children.add(0,sentinel);sentinel.rect=new Rect(-8,2,1,15);sentinel.extras.put(role,"link");sentinel.extras.put(href,base+FIRST_PATH);pinned.first=sentinel;
 AccessibilityNodeInfo[] pair={null,null};recordFirst(pair,sentinel);if(pair[0]!=null || pair[1]!=sentinel)throw new AssertionError("witness must not be contact target");refuses("index first tile ambiguous",()->recordFirst(pair,sentinel));
 Runnable ready=()->commitBound(Action.ANIMAL,pinned,new Target(node,doc,frame),key);
 frame.children.add(new AccessibilityNodeInfo());refuses("link activate document structure changed",ready);frame.children.remove(1);
 frame.win=2;refuses("link activate frame window changed",ready);frame.win=1;frame.pkg="foreign";refuses("link activate frame package changed",ready);frame.pkg=APP;
 doc.win=2;refuses("link activate document window changed",ready);refuses("link activate document structure changed",()->currentDocument(new Surface(),Action.ANIMAL,pinned));doc.win=1;
 if(downs!=0||ups!=0||cancels!=0)throw new AssertionError();ready.run();if(downs!=1||ups!=1||cancels!=0)throw new AssertionError();
 pressedRefuses("link activate document structure changed",ready,()->frame.children.set(0,new AccessibilityNodeInfo()));frame.children.set(0,doc);
 pressedRefuses("link activate frame refresh failed",ready,()->frame.refresh=false);frame.refresh=true;
 pressedRefuses("link activate anchor refresh failed",ready,()->node.refresh=false);node.refresh=true;
 for(int i=0;i<3;i++){AccessibilityNodeInfo changed=new AccessibilityNodeInfo[]{node,doc,frame}[i];String who=new String[]{"anchor","document","frame"}[i];
 changed.rect.left=6;refuses("link down point left "+who,ready);changed.rect.left=1;
 pressedRefuses("link pressed point left "+who,ready,()->changed.rect.left=6);changed.rect.left=1;}
 int completed=ups,started=downs;onDown=()->{node.rect.bottom+=1;doc.rect.left=2;frame.rect.bottom--;};ready.run();onDown=()->{};
 if(ups!=completed+1||downs!=started+1||lastX!=5||lastY!=8)throw new AssertionError("retained finger point");node.rect=new Rect();doc.rect=new Rect();frame.rect=new Rect();
 pressedRefuses("link activate document structure changed",ready,()->frame.children.add(new AccessibilityNodeInfo()));frame.children.remove(1);
 pressedRefuses("link Animal caption changed",ready,()->caption.visible=false);caption.visible=true;
 pressedRefuses("link pressed point left caption",ready,()->caption.rect.left=6);caption.rect.left=1;
 wrapper.children.add(caption);refuses("link Animal caption ambiguous",ready);wrapper.children.remove(1);
 caption.win=2;refuses("link Animal caption unavailable",ready);caption.win=1;
 System.out.println("PASS missing pressed caption and point leaving caption cancel with zero UP");
 // A real dispatch returned above. Neither a previous document nor even the right title alone can score its body.
 OwnedWindows.active=frame;Runnable score=()->ScopedReader.article("Animal","organisms belonging to the biological kingdom");
 refuses("article witness absent",score);doc.text="Animal";AccessibilityNodeInfo heading=new AccessibilityNodeInfo();heading.cls="android.widget.TextView";heading.text="Animal";heading.clickable=false;doc.children.add(heading);
 refuses("article witness absent",score);if(!ScopedReader.passes.isEmpty())throw new AssertionError("dispatch or title claimed body");
 AccessibilityNodeInfo prose=new AccessibilityNodeInfo();prose.text="organisms belonging to the biological kingdom";doc.children.add(prose);score.run();
 if(!ScopedReader.passes.equals(Collections.singleton("article-Animal-body")))throw new AssertionError("body receipt absent");
 doc.children.remove(prose);doc.children.remove(heading);doc.text="Wikipedia";System.out.println("PASS dispatch and title alone cannot score body; independent repeated visible prose can");
 pressedRefuses("native link route invalid",ready,()->node.extras.put(href,base+"/Bird"));node.extras.put(href,base+"/Animal");
 Surface surface=new Surface();frame.parent=surface.host;String authority=linkAuthority(Action.ANIMAL,node);observedFrame=key;
 // Same stable caption while both first tiles are stacked must never authorize DOWN. Use actual production sampling and contact guards.
 Target tile=new Target(node,doc,frame);int rowDowns=downs,rowUps=ups;Runnable rows=()->sample(surface,Action.ANIMAL,tile,authority,new Receipt(key),key);
 Rect twoCols=new Rect(sentinel.rect);sentinel.rect=new Rect(1,-12,10,2);samples=new Target[]{tile,tile};reads=0;ScopedReader.deadline=SystemClock.time+64;refuses("index first row not settled",rows);if(downs!=rowDowns)throw new AssertionError("stacked grid dispatched DOWN");
 samples=new Target[]{tile,tile,tile};reads=0;ScopedReader.deadline=SystemClock.time+96;paintHook=()->{if(reads==1)sentinel.rect=new Rect(twoCols);};rows.run();paintHook=()->{};
 if(reads!=3 || downs!=rowDowns+1 || ups!=rowUps+1 || lastX<=sentinel.rect.right)throw new AssertionError("contact before two committed columns or wrong tile");
 pressedRefuses("index first row changed",ready,()->sentinel.rect.left=1);sentinel.rect=new Rect(twoCols);
 pressedRefuses("index first tile URL invalid",ready,()->sentinel.extras.put(href,base+"/Bird"));sentinel.extras.put(href,base+FIRST_PATH);
 sentinel.extras.put(href,base.replace(":3000",":3001")+FIRST_PATH);refuses("index first tile URL invalid",rows);sentinel.extras.put(href,base+FIRST_PATH);
 pressedRefuses("index first tile identity changed",ready,()->doc.children.set(0,new AccessibilityNodeInfo()));doc.children.set(0,sentinel);
 frame.parent=surface.host; // Leave the one-contact fixture and return to the sampling surface.
 tile.first=null;samples=new Target[]{tile,tile};reads=0;ScopedReader.deadline=SystemClock.time+64;refuses("index first tile unavailable",rows);tile.first=sentinel;
 System.out.println("PASS stacked index never dispatches, two committed first rows dispatch only Animal; changed sibling row, identity or URL cancels");
 Target second=new Target(node,doc,frame),third=new Target(node,doc,frame);pinned.box=new Rect(1,2,4,15);second.box=new Rect(6,2,10,15);third.box=new Rect(7,2,10,15);
 Runnable sampled=()->sample(surface,Action.ANIMAL,pinned,authority,new Receipt(key),key);
 completed=ups;started=downs;samples=new Target[]{second,third};reads=0;ScopedReader.deadline=SystemClock.time+100;sampled.run();if(ups!=completed+1||downs!=started+1||lastX!=8||lastY!=8||reads!=2)throw new AssertionError("common interior pair");
 samples=new Target[]{second,pinned};reads=0;ScopedReader.deadline=SystemClock.time+64;refuses("link samples lack common interior",sampled);
 caption.visible=false;reads=0;samples=new Target[]{pinned,pinned};ScopedReader.deadline=SystemClock.time+64;started=downs;refuses("link Animal caption unavailable",sampled);if(downs!=started)throw new AssertionError();
 paintHook=()->caption.visible=true;reads=0;ScopedReader.deadline=SystemClock.time+64;sampled.run();paintHook=()->{};
 samples=new Target[]{new Target(new AccessibilityNodeInfo(),doc,frame)};reads=0;ScopedReader.deadline=SystemClock.time+64;refuses("link rebind anchor replaced",sampled);
 observedFrame="new-frame";samples=new Target[]{second};reads=0;refuses("named article document changed",sampled);
 predicates();System.out.println("PASS common interior sampling before the one contact; retained finger after minor edge reflow completes; replaced identity, route, or point leaving anchor/document/frame cancels before UP");
 System.out.println("PASS both exact link routes, owner-first predicates, no foreign label access or semantic fallback");}}
'''.replace('SAME',same).replace('UNIQUE',unique).replace('ROUTE',route).replace('AUTHORITY',authority).replace('CHECKS',checks).replace('COMPARISON',comparison).replace('DOCUMENT',document).replace('RECEIPT',receipt).replace('CONTACT',contact).replace('INTERIOR',s[s.index('  private static boolean interior('):s.index('  private static AccessibilityNodeInfo captionNode(')]).replace('CAPTION',s[s.index('  private static AccessibilityNodeInfo captionNode('):s.index('  private static void visualPaint(')]).replace('BODYCODE',body_code).replace('GEOMETRY',geometry).replace('SAMPLING',sampling)
source=source.replace('REJECTED',method(s,'  private static void rejectedMatch('))
with tempfile.TemporaryDirectory() as td:
 f=Path(td)/'Replay.java';f.write_text(source);subprocess.run(['javac',str(f)],check=True);subprocess.run(['java','-cp',td,'Replay'],check=True)
