"""Host JVM only: production picker-window predicates, provider projections and manifest boundary."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET

here = Path(__file__).resolve().parent
provider = 'org.kiwix.workbench.qa012.test'
android = '{http://schemas.android.com/apk/res/android}'
manifest = ET.parse(here / 'AndroidManifest.xml').getroot()
app = manifest.find('application')
assert manifest.get('package') == provider and app.get(android+'testOnly') == app.get(android+'debuggable') == 'true'
[component] = list(app)
assert component.tag == 'provider' and component.get(android+'name') == '.FixtureDocumentsProvider'
assert component.get(android+'authorities') == provider+'.fixture'
assert component.get(android+'permission') == 'android.permission.MANAGE_DOCUMENTS'
assert component.get(android+'grantUriPermissions') == component.get(android+'exported') == 'true'
assert [e.get(android+'name') for e in component.findall('intent-filter/action')] == ['android.content.action.DOCUMENTS_PROVIDER']

# Exercise exactly the Android-side region decisions. The host Area operations include
# nonrectangular windows, for which testing the bounding rectangle alone is unsound.
source = (here/'OwnedWindows.java').read_text()
i = source.index('static void verifyActionRegion(List<AccessibilityWindowInfo>')
area = source[i:source.index('\n    }', i)+6]
native = (here/'NativeTargetInput.java').read_text()
i = native.index('static AccessibilityWindowInfo windowAt(')
window = native[i:native.index('\n  }', i)+4]
reader = (here/'ScopedReader.java').read_text()
assert reader.count('performAction(AccessibilityNodeInfo.ACTION_CLICK)') == 1
for first, second in [('OwnedWindows.verifyPicker(original.window)', 'current=target.resolve(root)'),
                      ('current=target.resolve(root)', 'OwnedWindows.verifyActionRegion(current.window'),
                      ('OwnedWindows.verifyActionRegion(current.window', 'live.performAction(AccessibilityNodeInfo.ACTION_CLICK)')]:
    assert reader.index(first) < reader.index(second)
i = reader.index('if(chromeState()==2) {')
guard = reader[i:reader.index('click("reveal-reader-controls",APP,ScopedReader::reveal,8);', i)]
guard += 'contact++; }'
i = reader.index('static AccessibilityNodeInfo fixtureLibraryRow(')
sidebar = reader[i:reader.index('  // AOSP DirectoryFragment', i)]

# Model only the platform's scoped substring query and node properties. A test
# tripwire fails if the real resolver queries all titles or reads any foreign title.
sidebar_test = '''static class Sidebar {
 static final String picker="files"; static class FixtureDocumentsProvider {static final String TITLE="Kiwix QA fixtures";}
 static class Rect {} static class AccessibilityNodeInfo {
  final String id,cls,text; final List<AccessibilityNodeInfo> children=new ArrayList<>();
  final AccessibilityNodeInfo parent; boolean forbidden;
  AccessibilityNodeInfo(AccessibilityNodeInfo p,String i,String c,String t){id=i;cls=c;text=t;parent=p;if(p!=null)p.children.add(this);}
  CharSequence getText(){if(forbidden)throw new AssertionError("foreign title read");return text;}
  String getClassName(){return cls;} int getWindowId(){return 1;} String getPackageName(){return picker;}
  boolean isVisibleToUser(){return true;} AccessibilityNodeInfo getParent(){return parent;}
  String getViewIdResourceName(){return id;} void getBoundsInScreen(Rect r){}
  void matches(String value,List<AccessibilityNodeInfo> hits){
   if(text!=null && text.contains(value))hits.add(this);for(AccessibilityNodeInfo c:children)c.matches(value,hits);}
  List<AccessibilityNodeInfo> findAccessibilityNodeInfosByText(String value){
   if(id.equals("roots_list") && value.equals(FixtureDocumentsProvider.TITLE))throw new AssertionError("unscoped title query");
   List<AccessibilityNodeInfo> hits=new ArrayList<>();matches(value,hits);return hits;}
 }
 static String s(CharSequence text){return text==null?"":text.toString();}
 static boolean inWindow(AccessibilityNodeInfo row,Rect viewport){return true;}
 static AccessibilityNodeInfo one(AccessibilityNodeInfo root,String id){return root.id.equals(id)?root:null;}
 METHOD
 static AccessibilityNodeInfo row(AccessibilityNodeInfo list,String title,String summary,boolean forbidden){
  AccessibilityNodeInfo row=new AccessibilityNodeInfo(list,"row","android.widget.LinearLayout",null);
  new AccessibilityNodeInfo(row,"android:id/title","title",title).forbidden=forbidden;
  new AccessibilityNodeInfo(row,"android:id/summary","summary",summary);return row;
 }
 static void run(){
  String title=FixtureDocumentsProvider.TITLE, mark="org.kiwix.workbench.qa012.test.fixture 0000000000000000000004d2";
  AccessibilityNodeInfo list=new AccessibilityNodeInfo(null,"roots_list","android.widget.ListView",null);
  row(list,title,"org.kiwix.workbench.qa012.test.fixture 0000000000000000000004d3",true);
  int actions=0;if(fixtureLibraryRow(list,mark)!=null)actions++;
  if(actions!=0)throw new AssertionError("guessed marker authorized a drawer action");
  row(list,title,"foreign",true);row(list,title+" extra","unrelated",true);
  if(fixtureLibraryRow(list,mark)!=null)throw new AssertionError("title-only root");
  AccessibilityNodeInfo wrong=row(list,"wrong name",mark,false);
  if(fixtureLibraryRow(list,mark)!=null)throw new AssertionError("borrowed foreign title");
  list.children.remove(wrong);AccessibilityNodeInfo ours=row(list,title,mark,false);
  if(fixtureLibraryRow(list,mark)!=ours)throw new AssertionError("did not bind exact marker row");
  AccessibilityNodeInfo duplicate=row(list,title,mark,true);
  if(fixtureLibraryRow(list,mark)!=null)throw new AssertionError("duplicate marker");
  list.children.remove(duplicate);row(list,title,mark+"-extra",true);
  if(fixtureLibraryRow(list,mark)!=null)throw new AssertionError("malformed marker");
 }
}'''.replace('METHOD',sidebar)

java = '''import java.awt.Rectangle; import java.awt.geom.Area; import java.util.*;
class PickerRegions {
 SIDEBAR
 static int state,contact; static int chromeState(){return state;}
 static void check(boolean ok,String why){ScopedReader.check(ok,why);}
 static void reveal(boolean scrolled){GUARD}
 static void revealReplay(){
  state=2;try{reveal(false);throw new AssertionError("standard reveal admitted");}
  catch(IllegalStateException e){if(!"standard reader controls collapsed".equals(e.getMessage()) || contact!=0)throw e;}
  state=1;reveal(false);if(contact!=0)throw new AssertionError("expanded reveal admitted");
  state=2;reveal(true);if(contact!=1)throw new AssertionError("scrolled reveal not admitted");
 }
 static final class Display {static final int DEFAULT_DISPLAY=0;}
 static final class Rect extends Rectangle {Rect(int x,int y,int w,int h){super(x,y,w,h);}}
 static final class Region {enum Op {INTERSECT, DIFFERENCE} Area a=new Area();
  Region(){} Region(Rect box){a=new Area(box);} boolean contains(int x,int y){return a.contains(x,y);}
  boolean op(Region b,Op op){if(op==Op.DIFFERENCE)a.subtract(b.a);else a.intersect(b.a);return !a.isEmpty();}
  boolean op(Rect r,Op op){return op(new Region(r),op);} }
 static final class AccessibilityWindowInfo {static final int TYPE_APPLICATION=1; int id,layer,display; Area surface;
  boolean active,focused; AccessibilityWindowInfo(int id,int layer,Rect bounds){this.id=id;this.layer=layer;surface=new Area(bounds);}
  int getId(){return id;} int getLayer(){return layer;} int getType(){return TYPE_APPLICATION;}
  int getDisplayId(){return display;} boolean isActive(){return active;} boolean isFocused(){return focused;}
  boolean isInPictureInPictureMode(){return false;} void getRegionInScreen(Region out){out.a=new Area(surface);} }
 static class ScopedReader {static void check(boolean ok,String why){if(!ok)throw new IllegalStateException(why);}}
 static class NativeTargetInput {static void require(boolean ok,String why){ScopedReader.check(ok,why);} WINDOW }
 AREA
 static void refused(List<AccessibilityWindowInfo> ws,Rect target,String reason){try{verifyActionRegion(ws,7,target);}
  catch(IllegalStateException x){if(reason.equals(x.getMessage()))return;throw x;}throw new AssertionError(reason);}
 public static void main(String[] args){Rect target=new Rect(10,20,50,30),edge=new Rect(59,49,1,1);
  AccessibilityWindowInfo owner=new AccessibilityWindowInfo(7,4,new Rect(0,0,200,200));owner.focused=owner.active=true;
  AccessibilityWindowInfo other=new AccessibilityWindowInfo(9,3,edge);List<AccessibilityWindowInfo> ws=Arrays.asList(owner,other);
  Sidebar.run(); revealReplay();
  verifyActionRegion(ws,7,target); // lower layers do not obscure this action
  for(int layer:new int[]{4,5}){other.layer=layer;refused(ws,target,"window overlaps target");}
  other.display=3;verifyActionRegion(ws,7,target);other.display=0;other.surface=new Area(new Rect(60,49,1,1));verifyActionRegion(ws,7,target);
  other.focused=true;refused(ws,target,"foreign window has focus or active state");other.focused=false;
  owner.surface.subtract(new Area(edge));refused(ws,target,"picker target obscured");
  refused(ws,new Rect(10,20,0,0),"picker target obscured");System.out.println("PASS picker AX full-area edges, holes, layers, focus, and display bounds");}}
'''.replace('SIDEBAR', sidebar_test).replace('GUARD', guard).replace('WINDOW', window).replace('AREA', area)

with tempfile.TemporaryDirectory() as work:
    replay = Path(work)/'PickerRegions.java'
    replay.write_text(java)
    subprocess.run(['java', str(replay)], check=True)
    sdk = Path(os.environ['ANDROID_HOME'])/'platforms/android-36/android.jar'
    subprocess.run(['javac', '--release', '8', '-cp', str(sdk), '-d', work,
                    str(here/'FixtureMarker.java'), str(here/'FixtureDocumentsProvider.java'), str(here/'FixtureDocumentsProviderTest.java'),
                    str(here/'PickerContact.java'), str(here/'PickerContactTest.java')], check=True)
    for cls in ('FixtureDocumentsProviderTest', 'PickerContactTest'):
        subprocess.run(['java', '-cp', os.pathsep.join((work, str(sdk))), provider+'.'+cls], check=True)
    # Independent provider/helper processes racing first use must publish one value,
    # including on an absent files directory. No marker enters test receipts.
    java = ['java', '-cp', os.pathsep.join((work, str(sdk))), provider+'.FixtureDocumentsProviderTest']
    files = Path(work)/'files'
    racers = [subprocess.Popen([*java, str(files)], stdout=subprocess.PIPE) for _ in range(4)]
    results = [p.communicate()[0] for p in racers]
    assert all(p.returncode == 0 for p in racers) and len(set(results)) == 1
    assert re.fullmatch(rb'[0-9a-f]{24}\n', results[0])
    assert subprocess.check_output([*java, str(files)]) == results[0]
    assert subprocess.check_output([*java, str(Path(work)/'fresh')]) != results[0]
    published = files/'.fixture-marker'
    assert published.stat().st_mode & 0o777 == 0o600
    published.write_bytes(b'bad')
    assert subprocess.run([*java, str(files)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode != 0
    assert published.read_bytes() == b'bad'
    print('PASS cross-process first-use race, restart stability, fresh installation, and corruption refusal')
