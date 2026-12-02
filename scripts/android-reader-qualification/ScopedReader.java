package org.kiwix.workbench.qa012.test;
import android.app.UiAutomation;
import android.graphics.Rect;
import android.os.Bundle;
import android.os.Looper;
import android.os.SystemClock;
import android.view.accessibility.AccessibilityNodeInfo;
import java.util.*;

/** Fixed, fixture-specific AX witnesses. Only the signed test instrumentation may dispatch in-app input. */
public final class ScopedReader {
  static final String APP="org.kiwix.workbench.qa012";
  static UiAutomation ui;
  static String picker, other="";
  static ReaderInstrumentation inst;
  static void emit(String event){if(inst!=null)inst.witness(event);else{System.out.println(event);System.out.flush();}}
  static long deadline;
  static void check(boolean ok, String error) { if (!ok) throw new IllegalStateException(error); }
  static String s(CharSequence value) { return value == null ? "" : value.toString(); }
  static boolean label(AccessibilityNodeInfo n, String exact) {
    return exact.equals(s(n.getText())) || exact.equals(s(n.getContentDescription()));
  }
  interface Query { boolean matches(AccessibilityNodeInfo n); }
  static AccessibilityNodeInfo find(AccessibilityNodeInfo root, String pkg, Query q) {
    return find(root,pkg,q,false);
  }
  static AccessibilityNodeInfo find(AccessibilityNodeInfo root,String pkg,Query q,boolean chromeOnly) {
    ArrayDeque<AccessibilityNodeInfo> stack=new ArrayDeque<>();stack.push(root);
    int count=0;
    while (!stack.isEmpty()) {
      if ((count++ & 63)==0) check(SystemClock.elapsedRealtime()<deadline,"stage timeout");
      check(count<30000,"scope exceeds node limit");
      AccessibilityNodeInfo n=stack.pop(); if (!pkg.equals(s(n.getPackageName()))) continue;
      if(chromeOnly && label(n,"Article content"))continue;
      if(q.matches(n)) return n;
      for(int i=n.getChildCount()-1;i>=0;i--) { AccessibilityNodeInfo c=n.getChild(i);if(c!=null) stack.push(c); }
    }
    return null;
  }
  static AccessibilityNodeInfo await(String step,String pkg,Query q,int seconds) {
    return await(step,pkg,q,seconds,false);
  }
  static AccessibilityNodeInfo await(String step,String pkg,Query q,int seconds,boolean chromeOnly) {
    emit("STEP "+step);deadline=SystemClock.elapsedRealtime()+seconds*1000L;
    while(SystemClock.elapsedRealtime()<deadline) {
      ui.clearCache();
      AccessibilityNodeInfo r=OwnedWindows.root();
      if(r!=null) {
        String owner=s(r.getPackageName());
        check(pkg.equals(owner) || (!other.isEmpty() && other.equals(owner)),"unexpected foreground package");
        if(pkg.equals(owner)) { other=""; AccessibilityNodeInfo n=find(r,pkg,q,chromeOnly); if(n!=null) return n; }
      }
      SystemClock.sleep(230);
    }
    throw new IllegalStateException(OwnedWindows.timeoutReason("expected UI did not appear"));
  }
  static void ok(String step){emit("PASS "+step);}
  static void click(String step,String pkg,Query q,int seconds) {
    check(APP.equals(pkg) && inst!=null,"no in-process input owner");
    appTouch(step,q,seconds);
  }
  static void button(String step,String text) { click(step,APP,n->label(n,text) && s(n.getClassName()).endsWith("Button"),36); }
  // A hyperlink on the index and a reader toolbar title do not identify an article.
  // Chromium exposes the iframe's DOCUMENT as a noninteractive named container,
  // sometimes behind unnamed wrappers. Never descend through a different document.
  static AccessibilityNodeInfo document(AccessibilityNodeInfo frame,String name,Rect viewport) {
    return document(frame,name,viewport,null);
  }
  private static AccessibilityNodeInfo documentMiss(String[] miss,String reason){
    if(miss!=null)miss[0]=reason;return null;
  }
  static AccessibilityNodeInfo document(AccessibilityNodeInfo frame,String name,Rect viewport,String[] miss) {
    AccessibilityNodeInfo n=frame;
    for(int i=0;i<4;i++) {
      int children=n.getChildCount();
      if(children==0)return documentMiss(miss,"link acquire document chain empty");
      if(children!=1)return documentMiss(miss,"link acquire document chain branched");
      n=n.getChild(0);if(n==null)return documentMiss(miss,"link acquire document child unavailable");
      if(n.getWindowId()!=frame.getWindowId() || !APP.equals(s(n.getPackageName())))return documentMiss(miss,"link acquire document child owner changed");
      if(n.isClickable())return documentMiss(miss,"link acquire document child interactive");
      if(label(n,name)){
        if(n.getChildCount()==0)return documentMiss(miss,"link acquire named document empty");
        if(!onScreen(n,viewport))return documentMiss(miss,"link acquire named document not visible");
        return n;
      }
      if(!s(n.getText()).isEmpty() || !s(n.getContentDescription()).isEmpty())return documentMiss(miss,"link acquire different named container");
    }
    return documentMiss(miss,"link acquire document depth exhausted");
  }
  static boolean onScreen(AccessibilityNodeInfo node,Rect viewport){
    Rect b=new Rect();node.getBoundsInScreen(b);return node.isVisibleToUser() && !b.isEmpty() && Rect.intersects(b,viewport);
  }
  static final String[][] ANIMAL_PAIRS={{"Domain:","Eukaryota"},{"Clade:","Podiata"}},
    BIRD_PAIRS={{"Phylum:","Chordata"},{"Clade:","Reptiliomorpha"}},
    EUKARYOTE_PAIRS={{"Domain:","Eukaryota (Chatton, 1925) Whittaker & Margulis, 1978"}};
  static boolean tableWitness(AccessibilityNodeInfo table,String name,Rect viewport){
    String[][] pairs="Animal".equals(name)?ANIMAL_PAIRS:"Bird".equals(name)?BIRD_PAIRS:EUKARYOTE_PAIRS;
    if("Bird".equals(name) && table.getChildCount()>=3) {
      AccessibilityNodeInfo header=table.getChild(0),caption=table.getChild(2);
      if(header!=null && caption!=null && find(header,APP,n->label(n,"Birds") && onScreen(n,viewport))!=null
        && find(caption,APP,n->label(n,"Eurasian nuthatch (Sitta europaea)") && onScreen(n,viewport))!=null)return true;
    }
    int mask=0;boolean shown=false;
    for(int i=0;i<Math.min(16,table.getChildCount());i++){
      AccessibilityNodeInfo row=table.getChild(i);if(row==null || row.getChildCount()!=2)continue;
      AccessibilityNodeInfo key=row.getChild(0),val=row.getChild(1);
      if(key==null || val==null || !APP.equals(s(key.getPackageName())) || !APP.equals(s(val.getPackageName())))continue;
      for(int j=0;j<pairs.length;j++)if(label(key,pairs[j][0]) && label(val,pairs[j][1])){
        mask|=1<<j;shown|=onScreen(key,viewport) && onScreen(val,viewport);
      }
    }
    if(mask!=(1<<pairs.length)-1)return false;
    if(!"Eukaryote".equals(name))return shown;
    AccessibilityNodeInfo caption=table.getChild(0);
    if(caption==null)return false;
    AccessibilityNodeInfo era=find(caption,APP,n->label(n,"Temporal range: Statherian–Present"));
    return era!=null && (shown || onScreen(era,viewport));
  }
  static String articleKind(AccessibilityNodeInfo root,String name,String prose,String phase,Set<String> seen) {
    check(APP.equals(s(root.getPackageName())),"unexpected foreground article");
    Rect viewport=new Rect(),window=new Rect();root.getBoundsInScreen(window);
    AccessibilityNodeInfo frame=find(root,APP,n->label(n,"Article content") && n.isVisibleToUser());
    if(frame==null)return null;frame.getBoundsInScreen(viewport);
    if(!viewport.intersect(window))return null;
    mark(seen,phase,"frame");AccessibilityNodeInfo doc=document(frame,name,viewport);
    if(doc==null)return null;
    mark(seen,phase,"named-document");
    AccessibilityNodeInfo taxobox=find(doc,APP,n->"android.widget.GridView".equals(s(n.getClassName())));
    if(taxobox!=null && tableWitness(taxobox,name,viewport))return "taxobox";
    // Original paragraph route: an offscreen or toolbar title never qualifies.
    AccessibilityNodeInfo scope=doc;
    if(find(scope,APP,n->{
      if(!n.isVisibleToUser() || n.isClickable() || !label(n,name) ||
        (!n.isHeading() && !"android.widget.TextView".equals(s(n.getClassName()))))return false;
      Rect b=new Rect();n.getBoundsInScreen(b);return !b.isEmpty() && Rect.intersects(b,viewport);
    })==null)return null;
    mark(seen,phase,"visible-heading");
    return find(scope,APP,n->onScreen(n,viewport) && s(n.getText()).contains(prose))==null?null:"prose";
  }
  static String article(String name,String prose) {
    String phase="article-"+name;emit("STEP "+phase);
    Set<String> seen=new HashSet<>();deadline=SystemClock.elapsedRealtime()+65000;
    String previous=null;int matchedWindow=-1;
    while(SystemClock.elapsedRealtime()<deadline) {
      ui.clearCache();AccessibilityNodeInfo root=OwnedWindows.root();
      String kind=root==null?null:articleKind(root,name,prose,phase,seen);
      if(kind!=null && kind.equals(previous) && root.getWindowId()==matchedWindow) {
        mark(seen,phase,kind);ok(phase+"-body");return kind;
      }
      previous=kind;matchedWindow=kind==null?-1:root.getWindowId();
      SystemClock.sleep(180);
    }
    throw new IllegalStateException("article witness absent");
  }
  static boolean id(AccessibilityNodeInfo n,String local) {
    return n!=null && (picker+":id/"+local).equals(n.getViewIdResourceName());
  }
  static boolean under(AccessibilityNodeInfo n,String local) {
    for(int i=0;i<20 && n!=null && picker.equals(s(n.getPackageName()));i++,n=n.getParent())if(id(n,local))return true;
    return false;
  }
  static boolean toolbarNavigation(AccessibilityNodeInfo n) {
    return n.isVisibleToUser() && n.isEnabled() && n.isClickable() &&
      "android.widget.ImageButton".equals(s(n.getClassName())) && id(n.getParent(),"toolbar") && under(n,"drawer_layout");
  }
  static final String[][] APP_ERRORS={
    {"Another file action is still open.","native-operation-busy"},
    {"Bring Kiwix back to the screen, then try again.","native-not-visible"},
    {"Kiwix restarted its window before this finished.","native-recreated"},
    {"Kiwix was closed before this finished.","native-stale-activity"},
    {"This window is out of date.","source-window-stale"},
    {"This application window has closed","window-closed"},
    {"Browsing session expired after a privacy transition","privacy-stale"},
    {"Android did not let Kiwix read that file.","native-permission"},
    {"Could not connect to the local library service.","service-unavailable"}
  };
  static void mark(Set<String> seen,String phase,String fixed) {
    if(seen.add(phase+"-"+fixed))emit("STEP "+phase+"-"+fixed);
  }
  static boolean inWindow(AccessibilityNodeInfo n,Rect window) {
    Rect b=new Rect();n.getBoundsInScreen(b);return !b.isEmpty() && !window.isEmpty() && window.contains(b);
  }
  static boolean directAdd(AccessibilityNodeInfo n,Rect window) {
    return APP.equals(s(n.getPackageName())) && n.isVisibleToUser() && n.isEnabled() && n.isClickable() &&
      "android.widget.Button".equals(s(n.getClassName())) && label(n,"Add files") && inWindow(n,window) &&
      n.getActionList().contains(AccessibilityNodeInfo.AccessibilityAction.ACTION_CLICK);
  }
  static final class AppState {AccessibilityNodeInfo add;int count;boolean welcome,importing;}
  static AppState appState(AccessibilityNodeInfo root,Set<String> seen,String phase) {
    check(APP.equals(s(root.getPackageName())),"unexpected app window");Rect window=new Rect();root.getBoundsInScreen(window);
    AppState state=new AppState();find(root,APP,n->{
      if(!n.isVisibleToUser())return false;
      if(label(n,"Welcome to Kiwix"))state.welcome=true;
      if(label(n,"Importing archives…"))state.importing=true;
      if("android.widget.Button".equals(s(n.getClassName()))) {
        if(label(n,"Add files")) {
          mark(seen,phase,n.isEnabled()?"add-enabled":"add-disabled");
          if(directAdd(n,window)){state.add=n;state.count++;}
        } else if(label(n,"Open file"))mark(seen,phase,inWindow(n,window)?"welcome-open-onscreen":"welcome-open-clipped");
      }
      String text=s(n.getText());
      if(label(n,"Dismiss error")||text.contains("The operation could not be completed."))mark(seen,phase,"app-error");
      for(String[] error:APP_ERRORS)if(text.contains(error[0]))mark(seen,phase,error[1]);
      return false;
    });
    if(state.importing)mark(seen,phase,"import-status");
    if(state.count==1)mark(seen,phase,"add-direct-onscreen");
    return state;
  }
  static int startImport(Set<String> seen) {
    await("empty-library",APP,n->label(n,"Welcome to Kiwix")&&n.isVisibleToUser(),35);
    try{ui.waitForIdle(500,5000);}catch(java.util.concurrent.TimeoutException ex){throw new IllegalStateException("library did not settle");}
    ui.clearCache();AccessibilityNodeInfo root=OwnedWindows.root();check(root!=null,"missing library window");
    deadline=SystemClock.elapsedRealtime()+5000;
    AppState state=appState(root,seen,"qa-before");
    check(state.welcome && !state.importing && state.count==1,"no unique enabled onscreen Add files in empty library");
    Rect window=new Rect();AccessibilityNodeInfo current=OwnedWindows.root();
    check(current!=null && APP.equals(s(current.getPackageName())) && current.getWindowId()==root.getWindowId(),"library window changed");
    current.getBoundsInScreen(window);check(state.add.refresh() && state.add.getWindowId()==current.getWindowId() && directAdd(state.add,window),"Add files no longer actionable");
    NativeTargetInput.tap(inst,"add-files",state.add,n->directAdd(n,window));
    OwnedWindows.expectPicker(current.getWindowId());ok("add-files-dispatched");
    return current.getWindowId();
  }
  // Classify the first transition before relying on any toolbar or translated text.
  // Only fixed states are emitted: no package names, labels, documents or event text.
  static String pickerLanding(Set<String> seen,int originalWindow) {
    boolean entered=false;
    deadline=SystemClock.elapsedRealtime()+25000;
    while(SystemClock.elapsedRealtime()<deadline) {
      ui.clearCache();AccessibilityNodeInfo root=OwnedWindows.root();
      String owner=root==null?"":s(root.getPackageName());
      String role=root==null?"no-root":picker.equals(owner)?"documents":APP.equals(owner)?"qa":
        "android".equals(owner)||"com.android.intentresolver".equals(owner)?"system-dialog":"unapproved";
      if(seen.add(role))emit("STEP picker-transition-"+role);
      if(role.equals("qa")) {
        check(!entered,"picker returned to app before selection");
        if(root.getWindowId()!=originalWindow)mark(seen,"qa-after","window-changed");
        appState(root,seen,"qa-after");
      }
      else if(role.equals("documents")) {
        entered=true;
        AccessibilityNodeInfo roots=one(root,"roots_list");
        if(roots!=null && roots.isVisibleToUser())return "open-roots";
        if(navigation(root)!=null)return "drawer-navigation";
        for(String marker:new String[]{"toolbar","drawer_layout","dir_list","container_directory"}) {
          AccessibilityNodeInfo node=one(root,marker);
          if(node!=null && node.isVisibleToUser() && seen.add(marker))emit("STEP picker-structure-"+marker);
        }
      } else check(role.equals("no-root"),"unexpected foreground before picker");
      SystemClock.sleep(90);
    }
    throw new IllegalStateException(entered?"unsupported DocumentsUI navigation":"no accessible picker transition");
  }
  static Listing navigatePicker(String dir) {
    Set<String> seen=new HashSet<>();int originalWindow=startImport(seen);
    String state=pickerLanding(seen,originalWindow);ok("picker-landing-"+state);
    // Never read the document rows at landing or adopt a remembered directory.
    Listing baseline=null;
    long end=SystemClock.elapsedRealtime()+10000;
    while(baseline==null && SystemClock.elapsedRealtime()<end) {
      ui.clearCache();AccessibilityNodeInfo r=OwnedWindows.root();
      if(r!=null && picker.contentEquals(r.getPackageName()))baseline=recentListing(r);
      if(baseline==null)SystemClock.sleep(120);
    }
    check(baseline!=null,"picker listing baseline absent");
    final Listing recent=baseline;
    if(state.equals("drawer-navigation"))
      pickerClick("system-picker-roots","unsupported DocumentsUI navigation",(root)->{
        if(!recent.same(recentListing(root)))return null;
        AccessibilityNodeInfo drawer=one(root,"roots_list");
        return drawer!=null && drawer.isVisibleToUser()?null:pin(recent,navigation(root));
      });
    String summary=FixtureDocumentsProvider.AUTHORITY+" "+dir.substring("000-KiwixQA-".length());
    pickerClick("system-fixture-library","fixture root listing not established",(root)->
      recent.same(recentListing(root))?pin(recent,fixtureLibraryRow(root,summary)):null);
    return recent;
  }
  static AccessibilityNodeInfo navigation(AccessibilityNodeInfo root) {
    AccessibilityNodeInfo toolbar=one(root,"toolbar"),hit=null;
    if(toolbar==null)return null;
    for(int i=0;i<toolbar.getChildCount();i++) {
      AccessibilityNodeInfo child=toolbar.getChild(i);
      if(child!=null && toolbarNavigation(child)){
        check(hit==null,"ambiguous toolbar navigation");hit=child;
      }
    }
    return hit;
  }
  // Anchor only on the authority/install summary. A different root can use the same
  // display title; never query its title or inspect arbitrary drawer children.
  static AccessibilityNodeInfo fixtureLibraryRow(AccessibilityNodeInfo root,String summary) {
    AccessibilityNodeInfo list=one(root,"roots_list");
    if(list==null || !list.isVisibleToUser() || !"android.widget.ListView".contentEquals(list.getClassName()))return null;
    // Bind the direct row containing this marker before reading any title.
    AccessibilityNodeInfo marker=exactText(list,"android:id/summary",summary);
    if(marker==null)return null;
    AccessibilityNodeInfo row=marker;
    for(int i=0;i<8 && row!=null;i++,row=row.getParent()) {
      if(!picker.contentEquals(row.getPackageName()) || row.getWindowId()!=list.getWindowId())return null;
      if(!list.equals(row.getParent()))continue;
      Rect viewport=new Rect();list.getBoundsInScreen(viewport);
      if(!"android.widget.LinearLayout".contentEquals(row.getClassName()) || !inWindow(row,viewport))return null;
      return marker.equals(exactText(row,"android:id/summary",summary)) &&
        exactText(row,"android:id/title",FixtureDocumentsProvider.TITLE)!=null?row:null;
    }
    return null;
  }
  static AccessibilityNodeInfo exactText(AccessibilityNodeInfo scope,String viewId,String value) {
    AccessibilityNodeInfo match=null;
    for(AccessibilityNodeInfo hit:scope.findAccessibilityNodeInfosByText(value)){
      // Files may also expose an aggregate description on the actionable parent.
      if(!viewId.equals(hit.getViewIdResourceName()))continue;
      if(hit.getWindowId()!=scope.getWindowId() || !picker.contentEquals(hit.getPackageName()) ||
          !hit.isVisibleToUser() || !value.contentEquals(s(hit.getText())) || match!=null)return null;
      match=hit;
    }
    return match;
  }
  // AOSP DirectoryFragment.create replaces the fragment; onCreateView inflates a
  // fresh dir_list. The container and window survive. Breadcrumbs alone precede
  // this replacement and are not a witness of the asynchronous loader's source.
  static List<AccessibilityNodeInfo> ids(AccessibilityNodeInfo parent,String name) {
    return parent.findAccessibilityNodeInfosByViewId(picker+":id/"+name);
  }
  static AccessibilityNodeInfo one(AccessibilityNodeInfo parent,String name) {
    List<AccessibilityNodeInfo> hits=ids(parent,name);
    return hits.size()==1 && picker.contentEquals(hits.get(0).getPackageName())?hits.get(0):null;
  }
  static final class Listing {
    final AccessibilityNodeInfo container,list;
    Listing(AccessibilityNodeInfo container,AccessibilityNodeInfo list){this.container=container;this.list=list;}
    boolean same(Listing other){return other!=null && container.equals(other.container) && list.equals(other.list);}
  }
  static Listing listing(AccessibilityNodeInfo r) {
    AccessibilityNodeInfo c=one(r,"container_directory"),l=c==null?null:one(c,"dir_list");
    return l!=null && under(l,"refresh_layout") && l.getWindowId()==r.getWindowId() ?new Listing(c,l):null;
  }
  static boolean searchClosed(AccessibilityNodeInfo r) {
    AccessibilityNodeInfo search=one(r,"option_menu_search");
    return search!=null && search.isClickable() && "Search".equals(s(search.getContentDescription())) &&
      under(search,"toolbar") && ids(r,"search_src_text").isEmpty();
  }
  static Listing recentListing(AccessibilityNodeInfo r) {
    AccessibilityNodeInfo header=one(r,"header_title");
    if(header==null || !under(header,"directory_header") || !"Recent files".equals(s(header.getText())) ||
        !searchClosed(r))return null;
    for(AccessibilityNodeInfo bar:ids(r,"horizontal_breadcrumb"))if(bar.isVisibleToUser() || bar.getChildCount()!=0)return null;
    return listing(r);
  }
  static boolean pathMatches(AccessibilityNodeInfo r,String dir) {
    // This read-only provider does not advertise search. Never accept search results.
    if(!ids(r,"search_src_text").isEmpty() || !ids(r,"option_menu_search").isEmpty() && !searchClosed(r))return false;
    for(AccessibilityNodeInfo drawer:ids(r,"roots_list"))if(drawer.isVisibleToUser())return false;
    AccessibilityNodeInfo bar=one(r,"horizontal_breadcrumb");
    if(bar==null || !bar.isVisibleToUser() || !under(bar,"directory_header"))return false;
    int count=dir==null?1:2;
    // The full two-component path can be wider than the display. Require its
    // complete ordered adapter model rather than assuming it cannot scroll.
    AccessibilityNodeInfo.CollectionInfo path=bar.getCollectionInfo();
    if(bar.getChildCount()!=count || path==null || path.getRowCount()!=1 || path.getColumnCount()!=count)return false;
    for(int i=0;i<count;i++) {
      AccessibilityNodeInfo cell=bar.getChild(i),text=cell==null?null:one(cell,"breadcrumb_text");
      AccessibilityNodeInfo.CollectionItemInfo pos=cell==null?null:cell.getCollectionItemInfo();
      if(pos==null || pos.getRowIndex()!=0 || pos.getColumnIndex()!=i || pos.getRowSpan()!=1 || pos.getColumnSpan()!=1)return false;
      if(text==null || !text.isVisibleToUser() || !(i==0?FixtureDocumentsProvider.TITLE:dir).equals(s(text.getText())))return false;
    }
    return true;
  }
  static Listing replacement(AccessibilityNodeInfo r,Listing old,String dir) {
    if(!picker.contentEquals(r.getPackageName()) || r.getWindowId()!=old.list.getWindowId() || !pathMatches(r,dir))return null;
    Listing fresh=listing(r);
    if(fresh==null || !old.container.equals(fresh.container) || old.list.equals(fresh.list) ||
        !fresh.list.isVisibleToUser() || old.list.refresh())return null;
    return fresh;
  }
  // The grid folder card's title shares a LinearLayout with its small MIME icon.
  // File cards put the title under nameplate and expose the actual file size.
  // Accept only these known card layouts, not arbitrary rows sharing a title.
  static boolean typedCard(AccessibilityNodeInfo row,AccessibilityNodeInfo title,boolean folder) {
    if(folder) {
      AccessibilityNodeInfo box=title.getParent(),icon=one(row,"icon");
      return box!=null && "android.widget.LinearLayout".contentEquals(box.getClassName()) && icon!=null &&
        box.equals(icon.getParent()) && one(icon,"icon_mime_sm")!=null && ids(row,"nameplate").isEmpty();
    }
    AccessibilityNodeInfo details=one(row,"details");
    return under(title,"nameplate") && details!=null && details.isVisibleToUser() && "333 MB".equals(s(details.getText()));
  }
  // Both virtual directories contain exactly one card. Refuse any other model without
  // enumerating it. Unused span columns in a one-item grid are not document rows.
  static AccessibilityNodeInfo typedRow(Listing listing,String target,boolean folder) {
    AccessibilityNodeInfo list=listing.list;
    AccessibilityNodeInfo.CollectionInfo grid=list.getCollectionInfo();
    if(grid==null || list.isScrollable() || !"android.widget.GridView".contentEquals(list.getClassName()) ||
        grid.getRowCount()!=1 || grid.getColumnCount()<1 || grid.getItemCount()>1 || list.getChildCount()!=1)return null;
    AccessibilityNodeInfo title=exactText(list,"android:id/title",target);
    if(title==null)return null;
    AccessibilityNodeInfo row=list.getChild(0);
    if(!id(row,"item_root") || !picker.contentEquals(row.getPackageName()) ||
        !title.equals(exactText(row,"android:id/title",target)))return null;
    AccessibilityNodeInfo.CollectionItemInfo cell=row.getCollectionItemInfo();
    if(cell==null || cell.getRowIndex()!=0 || cell.getColumnIndex()!=0 || cell.getRowSpan()!=1 ||
        cell.getColumnSpan()<1 || cell.getColumnSpan()>grid.getColumnCount())return null;
    Rect viewport=new Rect();list.getBoundsInScreen(viewport);
    if(!inWindow(row,viewport))return null;
    check(typedCard(row,title,folder),"owned row type mismatch");
    return row;
  }
  interface PickerTarget { PickerContact.Pin<AccessibilityNodeInfo> resolve(AccessibilityNodeInfo root); }
  static PickerContact.Pin<AccessibilityNodeInfo> pin(Listing listing,AccessibilityNodeInfo row) {
    if(row==null || !picker.contentEquals(row.getPackageName()) || !row.isVisibleToUser())return null;
    check(row.getWindowId()==listing.list.getWindowId(),"picker window changed");
    boolean actionable=row.isEnabled() && row.isClickable() &&
        row.getActionList().contains(AccessibilityNodeInfo.AccessibilityAction.ACTION_CLICK);
    Rect bounds=new Rect();row.getBoundsInScreen(bounds);
    if(bounds.isEmpty())return null;
    return new PickerContact.Pin<>(row.getWindowId(),actionable?AccessibilityNodeInfo.ACTION_CLICK:0,row,bounds,listing.container,listing.list);
  }
  // One dispatch point for drawer, root, directory and archive. Rebind the same
  // actionable node, bounds, fragment and caller before checking its full hit region.
  static Listing pickerClick(String step,String absent,PickerTarget target) {
    emit("STEP "+step);deadline=SystemClock.elapsedRealtime()+15000;
    class Landing implements PickerContact.Landing<AccessibilityNodeInfo> {
      AccessibilityNodeInfo root;
      public boolean inTime(){return SystemClock.elapsedRealtime()<deadline;}
      boolean sawCandidate;
      public void settle(){
        if(sawCandidate)SystemClock.sleep(Math.min(250,Math.max(0,deadline-SystemClock.elapsedRealtime())));
        long left=deadline-SystemClock.elapsedRealtime();
        check(left>=250,"stage timeout");
        try{ui.waitForIdle(250,Math.min(4000,left));}catch(java.util.concurrent.TimeoutException e){throw new IllegalStateException("target did not settle");}
      }
      public PickerContact.Pin<AccessibilityNodeInfo> read(){
        ui.clearCache();root=OwnedWindows.root();
        if(root!=null)check(picker.contentEquals(root.getPackageName()),"picker session changed");
        PickerContact.Pin<AccessibilityNodeInfo> p=root==null?null:target.resolve(root);
        sawCandidate=p!=null;
        if(p==null)SystemClock.sleep(Math.min(120,Math.max(0,deadline-SystemClock.elapsedRealtime())));
        return p;
      }
    }
    Landing landing=new Landing();
    PickerContact.Pin<AccessibilityNodeInfo> original=PickerContact.first(landing,absent);
    final AccessibilityNodeInfo root=landing.root;
    check(original.action==AccessibilityNodeInfo.ACTION_CLICK,"picker action changed");
    emit("STEP "+step+"-settled");
    AccessibilityNodeInfo live=PickerContact.acquire(original,new PickerContact.Source<AccessibilityNodeInfo>(){
      long at;
      public boolean inTime(){return SystemClock.elapsedRealtime()<deadline;}
      public boolean fresh(){return SystemClock.uptimeMillis()-at<=200;}
      public PickerContact.Pin<AccessibilityNodeInfo> read(){
        OwnedWindows.verifyPicker(original.window);at=SystemClock.uptimeMillis();
        ui.clearCache();
        check(root.refresh() && picker.contentEquals(root.getPackageName()) && root.getWindowId()==original.window,"picker window changed");
        PickerContact.Pin<AccessibilityNodeInfo> current=target.resolve(root);
        check(current!=null,"picker target missing");
        OwnedWindows.verifyActionRegion(current.window,(Rect)current.bounds);
        return current;
      }
    });
    check(live.performAction(AccessibilityNodeInfo.ACTION_CLICK),"node refused click");
    if("owned-zim".equals(step))OwnedWindows.expectAppReturn(original.window);
    ok(step);
    return new Listing((AccessibilityNodeInfo)original.container,(AccessibilityNodeInfo)original.list);
  }
  static Listing openRow(Listing old,String dir,String target) {
    boolean folder=dir==null;
    boolean[] witnessed={false};
    return pickerClick(folder?"owned-directory":"owned-zim",folder?"fixture root listing not established":"owned directory listing not established",r->{
      Listing fresh=replacement(r,old,dir);
      PickerContact.Pin<AccessibilityNodeInfo> result=fresh==null?null:pin(fresh,typedRow(fresh,target,folder));
      if(folder && result!=null && !witnessed[0]){witnessed[0]=true;emit("STEP fixture-root");}
      return result;
    });
  }
  static void flow(String dir,String file,boolean scrolled) {
    Listing recent=navigatePicker(dir);
    Listing fixture=openRow(recent,null,dir);
    openRow(fixture,dir,file);other=picker;
    button("imported-Wikipedia-100","Wikipedia 100");
    openLink("open-Animal-link",50);
    if(scrolled){
      // Wait for the real document to render; don't score an extra Animal pass.
      await("Animal-document-before-scroll",APP,n->label(n,"Article content") && documentRect(n,"Animal")!=null,30);
      NativeTargetInput.scrollAnimal(inst);
    }
    String found=article("Animal","organisms belonging to the biological kingdom");
    if(scrolled){
      AccessibilityNodeInfo r=OwnedWindows.root(),frame=r==null?null:find(r,APP,n->label(n,"Article content") && n.isVisibleToUser());
      Rect viewport=new Rect();check(frame!=null,"missing scrolled frame");frame.getBoundsInScreen(viewport);
      AccessibilityNodeInfo doc=document(frame,"Animal",viewport);
      AccessibilityNodeInfo headline=doc==null?null:find(doc,APP,n->!n.isClickable() && label(n,"Animal") && "android.widget.TextView".equals(s(n.getClassName())));
      check("taxobox".equals(found) && headline!=null && !onScreen(headline,viewport)
        && chromeState()==2,"offscreen Animal taxobox not established");ok("scrolled-Animal-taxobox");
    }
    if(chromeState()==2) {
      check(scrolled,"standard reader controls collapsed");
      click("reveal-reader-controls",APP,ScopedReader::reveal,8);
      await("expanded-search-control",APP,ScopedReader::searchControl,10,true);
      check(chromeState()==1,"reader controls not expanded");ok("reader-controls-expanded");
    }
    openLink("open-Eukaryota-link",20);
    article("Eukaryote","distinct cell nucleus");
    button("open-archive-search","Search books");
    AccessibilityNodeInfo input=await("query-field",APP,ScopedReader::queryField,12,true);
    Bundle args=new Bundle();args.putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE,"Bird");
    NativeTargetInput.setBird(inst,input,args);
    AccessibilityNodeInfo entered=await("entered-Bird",APP,n->queryField(n)&&label(n,"Bird"),8,true);
    NativeTargetInput.dismissSearchIme(inst,entered);
    await("search-book-scope",APP,n->label(n,"Searching Wikipedia 100")&&inside(n,"Search results","Search books"),20,true);
    click("open-Bird-result",APP,n->"android.widget.Button".equals(s(n.getClassName())) && label(n,"Bird")&&inside(n,"Search results","Search books"),30);bird();
  }
  static boolean inside(AccessibilityNodeInfo node,String group,String outer){
    boolean groupSeen=false;for(AccessibilityNodeInfo p=node.getParent();p!=null;p=p.getParent()){
      if(!APP.equals(s(p.getPackageName())) || label(p,"Article content"))return false;
      if(groupSeen && label(p,outer))return true;
      groupSeen|=label(p,group);
    }return false;
  }
  static boolean queryField(AccessibilityNodeInfo n){
    return n.isVisibleToUser() && n.isEnabled() && !n.isPassword() && n.isEditable() && "android.widget.EditText".equals(s(n.getClassName()))
      && inside(n,"Search your offline library","Search books");
  }
  static void bird(){article("Bird","only known living dinosaurs");}
  static AccessibilityNodeInfo documentRect(AccessibilityNodeInfo frame,String name){
    Rect rect=new Rect();frame.getBoundsInScreen(rect);return rect.isEmpty()?null:document(frame,name,rect);
  }
  static void openLink(String step,int seconds){
    emit("STEP "+step);deadline=SystemClock.elapsedRealtime()+seconds*1000L;
    NativeTargetInput.tap(inst,step,null,null);ok(step+"-dispatched");
  }
  static boolean reveal(AccessibilityNodeInfo n){
    if(!buttonLabel(n,"Reader navigation"))return false;
    for(AccessibilityNodeInfo p=n.getParent();p!=null;p=p.getParent()){
      if(!APP.equals(s(p.getPackageName())) || label(p,"Article content") || label(p,"Reader navigation"))return false;
    }
    return true;
  }
  static boolean searchControl(AccessibilityNodeInfo n){
    String role=s(n.getClassName());return n.isVisibleToUser() && n.isEnabled() && n.isClickable() && label(n,"Search books")
      && ("android.widget.ToggleButton".equals(role)||"android.widget.Button".equals(role));
  }
  static boolean buttonLabel(AccessibilityNodeInfo n,String name){
    return n.isVisibleToUser() && n.isEnabled() && n.isClickable() && "android.widget.Button".equals(s(n.getClassName())) && label(n,name);
  }
  // Don't traverse archive contents when looking for application chrome.
  static int chromeState(){
    ui.clearCache();AccessibilityNodeInfo r=OwnedWindows.root();check(r!=null && APP.equals(s(r.getPackageName())),"QA chrome unavailable");
    Rect win=new Rect();r.getBoundsInScreen(win);ArrayDeque<AccessibilityNodeInfo> a=new ArrayDeque<>();a.push(r);int count=0,flags=0;
    while(!a.isEmpty()){
      AccessibilityNodeInfo n=a.pop();check(++count<=1500,"unexpected chrome structure");
      if(!APP.equals(s(n.getPackageName())) || label(n,"Article content"))continue;
      if(inWindow(n,win)){if(searchControl(n))flags|=1;if(reveal(n))flags|=2;}
      for(int i=0;i<n.getChildCount();i++){AccessibilityNodeInfo c=n.getChild(i);if(c!=null)a.push(c);}
    }return flags;
  }
  static void appTouch(String step,Query match,int seconds) {
    // No accessibility scroll or synthetic click to expose an offscreen target.
    Query actionable=n->{Rect rect=new Rect();n.getBoundsInScreen(rect);
      return n.isVisibleToUser() && n.isEnabled() && n.isClickable() && !rect.isEmpty() && match.matches(n);};
    AccessibilityNodeInfo node=await(step,APP,actionable,seconds,true);
    NativeTargetInput.tap(inst,step,node,match);ok(step+"-dispatched");
  }
  static void configure(String approvedPicker){
    picker=approvedPicker;OwnedWindows.configure(ui,picker,inst);
  }
  public static void main(String[] args) {
    Looper.prepareMainLooper();
    new Thread(()->drive(args),"qa-driver").start();
    Looper.loop();
  }
  static void drive(String[] args) {
    int code=1;
    try {
      check(args.length==1 && "cold".equals(args[0]),"shell observer is cold-only");
      Object c=Class.forName("android.app.UiAutomationConnection").getConstructor().newInstance();
      ui=UiAutomation.class.getConstructor(Looper.class,Class.forName("android.app.IUiAutomationConnection")).newInstance(Looper.getMainLooper(),c);
      UiAutomation.class.getMethod("connect",int.class).invoke(ui,UiAutomation.FLAG_DONT_SUPPRESS_ACCESSIBILITY_SERVICES);
      configure(null);emit("STEP cold-armed");
      long until=SystemClock.elapsedRealtime()+45000;
      while(OwnedWindows.root()==null){check(SystemClock.elapsedRealtime()<until,OwnedWindows.timeoutReason("cold target not observed"));SystemClock.sleep(120);}
      bird();ok("cold-Bird-restored");code=0;
    } catch(Throwable t) { String reason=t instanceof IllegalStateException?t.getMessage():null;System.out.println("FAIL "+(SafeFailure.known(reason)?reason:"cold observer failed")); }
    finally { if(ui!=null)try{UiAutomation.class.getMethod("disconnect").invoke(ui);}catch(Throwable t){code=1;} }
    System.exit(code);
  }
}
