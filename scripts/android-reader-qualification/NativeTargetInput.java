package org.kiwix.workbench.qa012.test;

import android.app.Activity;
import android.content.pm.PackageManager;
import android.graphics.Rect;
import android.graphics.Region;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.ParcelFileDescriptor;
import android.os.SystemClock;
import android.view.Display;
import android.view.InputDevice;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewConfiguration;
import android.view.ViewGroup;
import android.view.accessibility.AccessibilityNodeInfo;
import android.view.accessibility.AccessibilityWindowInfo;
import android.webkit.WebView;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.URI;
import java.util.List;
import java.util.concurrent.Callable;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import java.util.regex.Pattern;

/** Signed instrumentation only. No shell input, arbitrary script, coordinate or URI entry point. */
final class NativeTargetInput {
  private NativeTargetInput() {}
  private static final String APP = "org.kiwix.workbench.qa012", TEST = APP + ".test";
  private static final String ACTIVITY = "org.kiwix.workbench.MainActivity";
  private static final String SHELL = "http://tauri.localhost";
  // The frozen ZIM's UUID, plus ReaderServer's 16-hex per-origin nonce and ephemeral port.
  private static final String HOST = "(?:dd8a2bd2-c05b-ac6c-8074-6c30e14803fb|dd8a2bd2c05bac6c80746c30e14803fb)-[0-9a-f]{16}";
  private static final Pattern HOST_NAME = Pattern.compile(HOST + "\\.localhost");
  // The frozen reader assigns frameId = crypto.randomUUID() to each admitted document (including in-place navigation).
  private static final String FRAME_ID="[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}";
  private static final Pattern FRAME_KEY=Pattern.compile("\"(?:I|R)?"+FRAME_ID+"\\|"+HOST+"\\.localhost:([1-9][0-9]{0,4})\"");
  private static final long PROOF_MS=180;

  private enum Action {
    ADD("add-files", "Add files", null), BOOK("imported-Wikipedia-100", "Wikipedia 100", null),
    ANIMAL("open-Animal-link", "Animal", "Wikipedia"), EUK("open-Eukaryota-link", "Eukaryota", "Animal"),
    REVEAL("reveal-reader-controls", "Reader navigation", null), SEARCH("open-archive-search", "Search books", null),
    BIRD("open-Bird-result", "Bird", null), FIELD(null, "Search books", null), SCROLL(null, "Domain:", "Animal");
    final String step, label, document;
    Action(String s, String l, String d) { step=s; label=l; document=d; }
    boolean link() { return this==ANIMAL || this==EUK; }
    String linkPath() { return this==ANIMAL ? "/Animal" : "/Eukaryote"; }
    static Action tap(String step) {
      for (Action a : values()) if (a.step!=null && a.step.equals(step)) return a;
      throw new IllegalStateException("unapproved local action");
    }
  }
  private static void require(boolean ok, String error) { if (!ok) throw new IllegalStateException(error); }
  static <T> T main(ReaderInstrumentation inst, Callable<T> op) {
    FutureTask<T> task=new FutureTask<>(op); inst.runOnMainSync(task);
    try { return task.get(); }
    catch (ExecutionException e) {
      if (e.getCause() instanceof IllegalStateException) throw (IllegalStateException)e.getCause();
      throw new IllegalStateException("native UI operation failed");
    } catch (InterruptedException e) { Thread.currentThread().interrupt(); throw new IllegalStateException("native UI interrupted"); }
  }
  private static <T> T await(CompletableFuture<T> f) {
    try { return f.get(1500,TimeUnit.MILLISECONDS); }
    catch (InterruptedException e) { Thread.currentThread().interrupt(); throw new IllegalStateException("native proof interrupted"); }
    catch (Exception e) { throw new IllegalStateException("native proof unavailable"); }
  }
  private static void caller(ReaderInstrumentation inst) {
    require(Looper.myLooper()!=Looper.getMainLooper() && inst!=null && inst.getClass()==ReaderInstrumentation.class &&
      TEST.equals(inst.getContext().getPackageName()) && APP.equals(inst.getTargetContext().getPackageName()) &&
      inst.getTargetContext().getPackageManager().checkSignatures(TEST,APP)==PackageManager.SIGNATURE_MATCH && ScopedReader.ui!=null,
      "wrong native input caller");
  }
  private static Rect bounds(AccessibilityNodeInfo n) { Rect r=new Rect(); n.getBoundsInScreen(r); return r; }
  private static boolean label(AccessibilityNodeInfo n,String s) { return s.contentEquals(n.getText()==null?"":n.getText()) || s.contentEquals(n.getContentDescription()==null?"":n.getContentDescription()); }
  private static boolean button(AccessibilityNodeInfo n) {
    return "android.widget.Button".contentEquals(n.getClassName()) || "android.widget.ToggleButton".contentEquals(n.getClassName());
  }
  private static boolean descendant(AccessibilityNodeInfo n, AccessibilityNodeInfo ancestor) {
    for (int i=0;n!=null && i<64 && APP.contentEquals(n.getPackageName());i++,n=n.getParent()) if(n.equals(ancestor)) return true;
    return false;
  }
  private static Rect visible(View v) {
    Rect r=new Rect(); if (!v.isShown() || !v.getLocalVisibleRect(r)) return new Rect();
    int[] origin=new int[2]; v.getLocationOnScreen(origin);r.offset(origin[0],origin[1]);return r;
  }
  private static WebView web(View v) {
    if (!v.isShown()) return null;
    if (v instanceof WebView) return (WebView)v;
    WebView found=null;
    if(v instanceof ViewGroup) { ViewGroup g=(ViewGroup)v;
      for(int i=0;i<g.getChildCount();i++) { WebView w=web(g.getChildAt(i)); if(w!=null) {
        require(found==null,"ambiguous native WebView"); found=w;
      }}
    }
    return found;
  }
  private static boolean shell(String url) { return (SHELL+"/").equals(url) || (SHELL+"/index.html").equals(url); }
  private static final String ADD_SELECTOR="header .workspace-actions button.icon-button[aria-label=\"Add files\"]";
  static WebView emptyWeb(View decor,int id){
    WebView w=web(decor);OwnedWindows.ready(w!=null,"no native WebView");
    require(w.getRootView()==decor && w.isAttachedToWindow() && w.getWindowToken()!=null && w.getWindowToken()==decor.getWindowToken(),"QA WebView attachment mismatch");
    require(w.getDisplay()!=null && w.getDisplay().getDisplayId()==Display.DEFAULT_DISPLAY,"QA WebView display mismatch");
    OwnedWindows.ready(w.getWidth()>0 && w.getHeight()>0,"QA WebView size unavailable");
    String url=w.getUrl();OwnedWindows.ready(url!=null && !url.equals("about:blank"),"QA shell not loaded");
    require(shell(url),"QA WebView shell mismatch");
    AccessibilityNodeInfo local=w.createAccessibilityNodeInfo();
    OwnedWindows.ready(local!=null && local.getWindowId()==id,"QA WebView AX window mismatch");return w;
  }
  // Never expose DOM strings. Only finite readiness codes or two CSS hit-tested, rounded
  // contact positions from this exact top-level shell can leave the renderer.
  static int[] emptyPoints(ReaderInstrumentation inst,WebView w,int id){
    CompletableFuture<String> result=new CompletableFuture<>();int[] origin=new int[2],size=new int[2];
    main(inst,()->{require(shell(w.getUrl()),"QA WebView shell mismatch");w.getLocationOnScreen(origin);
      size[0]=w.getWidth();size[1]=w.getHeight();
      String script="(()=>{if(window!==top||location.origin!=='"+SHELL+"'||!['/','/index.html'].includes(location.pathname)||location.search||location.hash)return -1;"+
        "if(document.readyState!=='complete')return -2;const v=visualViewport,k=devicePixelRatio;if(!v||!Number.isFinite(k)||k<=0||v.scale!==1||v.offsetLeft||v.offsetTop||scrollX||scrollY||Math.abs(v.width*k-"+size[0]+")>3)return -3;"+
        "const h=document.querySelectorAll('.empty-state > h2'),b=document.querySelectorAll('"+ADD_SELECTOR+"');if(h.length!==1||h[0].textContent.trim()!=='Welcome to Kiwix')return -4;"+
        "if(b.length!==1||b[0].disabled)return -5;const xy=[];for(const e of [h[0],b[0]]){const r=e.getBoundingClientRect(),x=Math.round((r.left+r.width/2)*k),y=Math.round((r.top+r.height/2)*k);"+
        "if(r.width<=0||r.height<=0||e.closest('[hidden],[aria-hidden=true],[inert]')||!e.contains(document.elementFromPoint(x/k,y/k)))return e===h[0]?-6:-7;xy.push(x,y);}return xy;})()";
      w.evaluateJavascript(script,result::complete);return null;});
    String value=await(result);
    require(!"-1".equals(value),"QA WebView shell mismatch");
    OwnedWindows.ready(!"-2".equals(value),"QA shell not loaded");
    OwnedWindows.ready(!"-3".equals(value),"QA launch viewport mismatch");
    OwnedWindows.ready(!"-4".equals(value),"QA welcome heading unavailable");
    OwnedWindows.ready(!"-5".equals(value),"QA Add control unavailable");
    require(!"-6".equals(value),"QA welcome DOM hit obscured");
    require(!"-7".equals(value),"QA Add DOM hit obscured");
    require(value!=null && value.matches("\\[[0-9]{1,5}(,[0-9]{1,5}){3}\\]"),"QA launch points malformed");
    String[] fields=value.substring(1,value.length()-1).split(",");int[] xy=new int[4];
    for(int i=0;i<4;i++)xy[i]=Integer.parseInt(fields[i])+origin[i%2];
    return main(inst,()->{
      Activity a=inst.currentActivity();require(a!=null && a.getWindow()!=null && a.getWindow().peekDecorView()==w.getRootView() && a.hasWindowFocus(),"QA launch focus changed");
      View decor=w.getRootView();require(emptyWeb(decor,id)==w,"QA launch WebView changed");
      int[] now=new int[2];w.getLocationOnScreen(now);
      require(now[0]==origin[0] && now[1]==origin[1] && w.getWidth()==size[0] && w.getHeight()==size[1],"QA launch target moved");
      nativePoint(decor,w,xy[0],xy[1]);nativePoint(decor,w,xy[2],xy[3]);return xy;
    });
  }

  // Immutable identity and native-to-screen transform. Do not use AX's sometimes oversized WebView rectangle as an origin.
  private static final class Surface {
    final ReaderInstrumentation inst;
    final Activity activity;
    final View decor;
    final WebView web;
    final AccessibilityNodeInfo host;
    final int win, width, height;
    final float density;
    final int[] dw=new int[2], ww=new int[2];
    Surface(ReaderInstrumentation i) {
      inst=i; activity=i.currentActivity();
      require(activity!=null && APP.equals(activity.getPackageName()) && ACTIVITY.equals(activity.getClass().getName()),"wrong resumed Activity");
      decor=activity.getWindow().peekDecorView();win=OwnedWindows.nativeWindow(inst,activity,decor);
      web=web(decor);require(web!=null,"no native WebView");
      require(web==OwnedWindows.admittedWeb(),"QA launch WebView changed");
      density=web.getResources().getDisplayMetrics().density;require(Float.isFinite(density) && density>0,"invalid native display density");
      host=web.createAccessibilityNodeInfo();require(host!=null && host.getWindowId()==win,"QA local owner mismatch");
      width=web.getWidth();height=web.getHeight();
      decor.getLocationOnScreen(dw);web.getLocationOnScreen(ww); state();
    }
    void state() {
      require(inst.currentActivity()==activity && !activity.isFinishing() && !activity.isDestroyed() && !activity.isInMultiWindowMode() && !activity.isInPictureInPictureMode() &&
        activity.hasWindowFocus() && activity.getWindow().getDecorView()==decor && decor.isAttachedToWindow() && decor.hasWindowFocus() &&
        decor.getDisplay()!=null && decor.getDisplay().getDisplayId()==Display.DEFAULT_DISPLAY && web.getRootView()==decor && web.isAttachedToWindow() &&
        web.getWindowToken()==decor.getWindowToken() && web.getDisplay()!=null && web.getDisplay().getDisplayId()==Display.DEFAULT_DISPLAY && web.getWidth()==width && web.getHeight()==height &&
        width>0 && height>0 && web.getResources().getDisplayMetrics().density==density && web.isEnabled() && shell(web.getUrl()) && win>=0,"owned surface changed");
      int[] at=new int[2];web.getLocationOnScreen(at);require(at[0]==ww[0] && at[1]==ww[1],"WebView moved");
      decor.getLocationOnScreen(at);require(at[0]==dw[0] && at[1]==dw[1],"decor moved");
    }
    void point(int x,int y){state();nativePoint(decor,web,x,y);ownedWindow(this,x,y);}
  }
    private static boolean clear(View other,Rect area) {
      return !other.isShown() || (other.getMatrix().isIdentity() && other.getAnimation()==null && !Rect.intersects(visible(other),area));
    }
    private static void nativePoint(View decor,WebView web,int x,int y) {
      nativeArea(decor,web,new Rect(x,y,x+1,y+1));
    }
    private static void nativeArea(View decor,WebView web,Rect area) {
      Rect viewport=new Rect(); decor.getWindowVisibleDisplayFrame(viewport);
      require(!area.isEmpty() && viewport.contains(area) && web.getScrollX()==0 && web.getScrollY()==0,"outside native viewport");
      View child=web;
      // Reject *any* sibling at the contact, even when nominally behind the WebView. No guess about custom drawing order.
      while(true) {
        require(child.getMatrix().isIdentity() && child.getAnimation()==null && child.getAlpha()==1f && visible(child).contains(area),"native point clipped or transformed");
        if(child instanceof ViewGroup) { ViewGroup g=(ViewGroup)child;
          if(child==web) for(int j=0;j<g.getChildCount();j++) require(clear(g.getChildAt(j),area),"WebView child obscures target");
        }
        if(child==decor) break;
        require(child.getParent() instanceof ViewGroup,"native route detached");ViewGroup p=(ViewGroup)child.getParent();
        for(int j=0;j<p.getChildCount();j++) { View sib=p.getChildAt(j); if(sib!=child) require(clear(sib,area),"native sibling obscures target"); }
        child=p;
      }
    }
  // Never ask another window for a root, title, anchor, or text. Region coordinates and layer are sufficient.
  static AccessibilityWindowInfo windowAt(List<AccessibilityWindowInfo> ws,int win,Integer x,Integer y) {
    AccessibilityWindowInfo own=null;
    for(AccessibilityWindowInfo w:ws) if(w.getDisplayId()==Display.DEFAULT_DISPLAY) {
      if(w.getId()==win){require(own==null,"duplicate owned window");own=w;}
      else require(!w.isFocused() && !w.isActive(),"foreign window has focus or active state");
    }
    require(own!=null,"owned window absent");
    require(own.isActive() && own.isFocused(),"QA window not active and focused");
    require(own.getType()==AccessibilityWindowInfo.TYPE_APPLICATION,"owned window type changed");
    require(!own.isInPictureInPictureMode(),"owned window in picture in picture");
    if(x!=null) {
      Region r=new Region();own.getRegionInScreen(r);require(r.contains(x,y),"point outside QA window");
      for(AccessibilityWindowInfo w:ws) if(w.getId()!=win && w.getDisplayId()==Display.DEFAULT_DISPLAY && w.getLayer()>=own.getLayer()) {
        w.getRegionInScreen(r);require(!r.contains(x,y),"window overlaps target");
      }
    }
    return own;
  }
  private static AccessibilityWindowInfo ownedWindow(Surface s,Integer x,Integer y) {
    ScopedReader.ui.clearCache();
    AccessibilityWindowInfo own=windowAt(ScopedReader.ui.getWindows(),s.win,x,y);
    require(s.win==OwnedWindows.nativeWindow(s.inst,s.activity,s.decor),"QA local owner mismatch");
    return own;
  }
  // Shell controls must fit entirely. A link needs a visible intersection with a
  // strictly interior screen pixel; every later check uses the same fixed point.
  static boolean admissibleBox(boolean link,int l,int t,int r,int b,int vl,int vt,int vr,int vb) {
    if(l>=r || t>=b || vl>=vr || vt>=vb)return false;
    if(!link)return l>=vl && t>=vt && r<=vr && b<=vb;
    return (long)Math.min(r,vr)-Math.max(l,vl)>=2 && (long)Math.min(b,vb)-Math.max(t,vt)>=2;
  }
  private static boolean eligible(AccessibilityNodeInfo n,Action a,Rect viewport) {
    if(!APP.contentEquals(n.getPackageName()) || !n.isVisibleToUser() || !n.isEnabled() || !label(n,a.label)) return false;
    Rect b=bounds(n);if(!admissibleBox(false,b.left,b.top,b.right,b.bottom,viewport.left,viewport.top,viewport.right,viewport.bottom))return false;
    if(a==Action.SCROLL) return !n.isClickable() && !n.isLongClickable() && !n.isEditable();
    return n.isClickable() && n.getActionList().contains(AccessibilityNodeInfo.AccessibilityAction.ACTION_CLICK) && button(n);
  }
  private static final class Target {
    final AccessibilityNodeInfo node,doc,container,first;final Rect raw,box,frame;
    final long checked;
    Target(AccessibilityNodeInfo n,AccessibilityNodeInfo d,AccessibilityNodeInfo container,AccessibilityNodeInfo first,Rect f,long checked) {
      node=n;this.first=first;doc=d;this.container=container;raw=bounds(n);box=new Rect(raw);require(box.intersect(f),"empty projected target");frame=f;this.checked=checked;
    }
    void same(Target other) {
      require(node.equals(other.node) && node.getWindowId()==other.node.getWindowId() && java.util.Objects.equals(doc,other.doc) &&
        raw.equals(other.raw) && frame.equals(other.frame) && box.equals(other.box),"pressed target projection changed");
    }
  }
  // Chromium's virtual provider need not implement findAccessibilityNodeInfosByText. Walk the live, visible
  // native tree; a shell query never traverses an article or reads a different window. Bound even a malformed tree.
  private interface Visitor { void see(AccessibilityNodeInfo n); }
  private static void visit(AccessibilityNodeInfo n,Rect area,Visitor v,int win,int[] count,int depth) {
    require(depth<72 && ++count[0]<30000,"oversized AX scope");
    if(n.getWindowId()!=win || !APP.contentEquals(n.getPackageName()) || !n.isVisibleToUser() || !Rect.intersects(bounds(n),area)) return;
    v.see(n);if(label(n,"Article content")) return;
    for(int i=0;i<n.getChildCount();i++) {
      AccessibilityNodeInfo child=n.getChild(i);require(child!=null,"AX tree changed");
      visit(child,area,v,win,count,depth+1);
    }
  }
  private static void visit(AccessibilityNodeInfo root,Rect area,Visitor v) {visit(root,area,v,root.getWindowId(),new int[1],0);}
  // The named document and its actual containing frame already bound enumeration.
  // Eukaryota occurs elsewhere in Animal, so require the exact taxobox value cell.
  private static boolean ownedNode(AccessibilityNodeInfo n,int win){return n!=null && n.getWindowId()==win && APP.contentEquals(n.getPackageName());}
  private static boolean domainRow(AccessibilityNodeInfo n,int win){
    AccessibilityNodeInfo cell=n.getParent();if(!ownedNode(cell,win))return false;
    AccessibilityNodeInfo row=cell.getParent();if(!ownedNode(row,win) || row.getChildCount()!=2)return false;
    AccessibilityNodeInfo key=row.getChild(0),value=row.getChild(1);
    return ownedNode(key,win) && ownedNode(value,win) && value.equals(cell) && label(key,"Domain:") && label(value,"Eukaryota");
  }
  private static String linkIssue(Surface s,Action a,AccessibilityNodeInfo n,AccessibilityNodeInfo doc,AccessibilityNodeInfo container,Rect viewport){
    if(n.getWindowId()!=s.win)return "anchor window changed";
    if(!APP.contentEquals(n.getPackageName()))return "anchor package changed";
    if(!label(n,a.label))return "anchor name changed";
    if(!n.isVisibleToUser())return "anchor hidden";
    if(!n.isEnabled())return "anchor disabled";
    if(!"android.view.View".contentEquals(n.getClassName()))return "anchor class changed";
    if(!n.isClickable() || !n.getActionList().contains(AccessibilityNodeInfo.AccessibilityAction.ACTION_CLICK))return "anchor click unavailable";
    if(viewport!=null){Rect b=bounds(n);if(!admissibleBox(true,b.left,b.top,b.right,b.bottom,viewport.left,viewport.top,viewport.right,viewport.bottom))return "anchor bounds outside document";}
    if(a==Action.EUK && !domainRow(n,s.win))return "taxobox row changed";
    if(!descendant(n,doc))return "anchor outside document";
    if(!descendant(doc,container))return "document outside frame";
    if(!descendant(container,s.host))return "frame outside WebView";
    return null;
  }
  private static void checkedLink(String stage,Surface s,Action a,AccessibilityNodeInfo n,AccessibilityNodeInfo doc,AccessibilityNodeInfo container,Rect viewport){
    String issue=n.refresh()?linkIssue(s,a,n,doc,container,viewport):"anchor refresh failed";
    if(issue!=null)throw new IllegalStateException("link "+stage+" "+issue);
  }
  private static void sameLink(Target pinned,Target fresh){
    require(pinned.container.equals(fresh.container),"link rebind frame replaced");
    require(pinned.doc.equals(fresh.doc),"link rebind document replaced");
    require(pinned.node.equals(fresh.node),"link rebind anchor replaced");
  }
  private static void currentDocument(Surface s,Action a,Target t){
    AccessibilityNodeInfo f=t.container;
    require(f.refresh(),"link activate frame refresh failed");
    require(f.getWindowId()==s.win,"link activate frame window changed");
    require(APP.contentEquals(f.getPackageName()),"link activate frame package changed");
    require(label(f,"Article content"),"link activate frame name changed");
    require(f.isVisibleToUser() && !f.isClickable(),"link activate frame unavailable");
    require(t.doc.equals(ScopedReader.documentRect(f,a.document)),"link activate document structure changed");
  }
  private static Target resolve(Surface s,Action a,AccessibilityNodeInfo initial,ScopedReader.Query match) {
    return resolve(s,a,initial,match,false,null);
  }
  // Only describes the last scoped observation at timeout. Nothing recorded here is an input target.
  private static void rejectedMatch(String[] miss,boolean clickable,String issue){
    if(!clickable){if("link acquire exact label absent".equals(miss[0]))miss[0]="link acquire exact label nonclickable";return;}
    if("link acquire exact label absent".equals(miss[0]) || "link acquire exact label nonclickable".equals(miss[0]))miss[0]="link acquire "+issue;
    else miss[0]="link acquire multiple ineligible clickable matches";
  }
  private static Target resolve(Surface s,Action a,AccessibilityNodeInfo initial,ScopedReader.Query match,boolean waiting,String[] miss) {
    ScopedReader.ui.clearCache();AccessibilityNodeInfo root=ownedWindow(s,null,null).getRoot(0);
    require(root!=null && APP.contentEquals(root.getPackageName()) && root.getWindowId()==s.win,"owned AX root missing");
    Rect viewport=bounds(root);AccessibilityNodeInfo scope=root, doc=null, frame=null;
    if(a.document!=null) {
      AccessibilityNodeInfo[] frames={null};
      visit(root,viewport,f->{if(!f.isClickable() && label(f,"Article content") && descendant(f,s.host)) {
        require(frames[0]==null,"ambiguous article frame");frames[0]=f;
      }});
      frame=frames[0];
      if(waiting && frame==null){if(miss!=null)miss[0]="link acquire AX frame absent";return null;}
      require(frame!=null && viewport.intersect(bounds(frame)),"article viewport absent");
      doc=ScopedReader.document(frame,a.document,viewport,miss);if(waiting && doc==null)return null;
      require(doc!=null && viewport.intersect(bounds(doc)),"named article document absent"); scope=doc;
    }
    final AccessibilityNodeInfo domain=scope,container=frame;
    if(miss!=null)miss[0]="link acquire exact label absent";
    AccessibilityNodeInfo[] hits={null,null};
    visit(scope,viewport,n->{
      if(a==Action.ANIMAL)recordFirst(hits,n);
      if(a==Action.REVEAL) require(!(button(n) && label(n,"Search books")),"Search books already visible");
      boolean hit;
      if(a.link()){
        String issue=linkIssue(s,a,n,domain,container,viewport);hit=issue==null;
        // visit() already admitted this package/window/visible viewport before exposing its label.
        if(miss!=null && !hit && !"anchor name changed".equals(issue))rejectedMatch(miss,n.isClickable(),issue);
      }else hit=n.getWindowId()==s.win && eligible(n,a,viewport) && (match==null || match.matches(n)) && descendant(n,domain) && descendant(n,s.host);
      if(hit){
        require(hits[0]==null,"ambiguous live target");hits[0]=n;
      }
    });
    AccessibilityNodeInfo found=hits[0];
    if(waiting && found==null)return null;
    long checked=SystemClock.uptimeMillis(); // Before the final live AX refresh, never after a slow binder operation.
    if(a.link()){
      if(found==null){
        // The exact pinned handle is diagnostic only. It cannot substitute for
        // fresh unique enumeration, even if all its individual predicates pass.
        checkedLink("rebind",s,a,initial,domain,container,viewport);
        throw new IllegalStateException("link rebind absent");
      }
      checkedLink(waiting?"acquire":"rebind",s,a,found,domain,container,viewport);
    }else{
      require(found!=null,"local target absent");require(found.refresh(),"local target refresh failed");
      require(found.getWindowId()==s.win,"target window changed");require(eligible(found,a,viewport),"local target ineligible");
      require(match==null || match.matches(found),"local target predicate changed");
    }
    if(initial!=null && !a.link()) {
      require(initial.getWindowId()==s.win,"target window changed");
      require(initial.equals(found),"target node replaced");
      require(bounds(initial).equals(bounds(found)),"target bounds changed");
    }
    if(a==Action.SCROLL) {
      AccessibilityNodeInfo n=found;
      for(int depth=0; depth<64 && n!=null && !n.equals(doc);depth++,n=n.getParent()) require(!n.isClickable() && !n.isLongClickable() && !n.isEditable(),"interactive scroll origin");
    }
    return new Target(found,doc,container,hits[1],viewport,checked);
  }

  // Shell actions export one boolean. An admitted article may additionally export ONLY its validated frame UUID
  // and fixture authority, never its URL, DOM or body. Compare the bounded key natively on every subsequent proof.
  private static final class Receipt {
    final Surface surface;final int x,y;final long until;final String key;
    Receipt(Surface s,int x,int y,long until,String key){surface=s;this.x=x;this.y=y;this.until=until;this.key=key;}
    void current(Surface s,int px,int py) {
      require(Looper.myLooper()==Looper.getMainLooper() && s==surface && x==px && y==py && SystemClock.uptimeMillis()<until,"stale local dispatch proof");
    }
  }
  private static String frameBody(Action a,boolean point,String cover){
    return "const fs=[...document.querySelectorAll('section.rw-page[aria-label=\"Article content\"] > iframe.rw-archive-frame')].filter(e=>e.getClientRects().length);if(!fs.length)return -4;if(fs.length!==1)return -5;"+
      "const f=fs[0],id=f.getAttribute('data-frame-id'),u=new URL(f.src);if(f.closest('[inert],[aria-hidden=true]'))return -7;"+
      "if(!id||id.length!==36||!/^"+FRAME_ID+"$/.test(id))return -9;if(u.protocol!=='http:'||!/^"+HOST+"\\.localhost$/.test(u.hostname)||!u.port||+u.port<1||+u.port>65535||u.username||u.password)return -10;"+
      "if(f.classList.contains('is-pending')||f.parentElement.getAttribute('aria-busy')!=='false')return -6;if(f.closest('[aria-busy=true]'))return -7;"+
      (a==Action.SCROLL && !point?"if(f.title==='Article: Wikipedia'&&!u.search&&!u.hash&&['/index','/'].includes(u.pathname))return -12;":"")+
      "if(f.title!=='Article: "+a.document+"')return -8;"+
      (point?"if(hit!==f)return -11;"+cover:"")+
      (a==Action.ANIMAL?"if(u.search||u.hash||!['/index','/'].includes(u.pathname))return false;return (u.pathname==='/index'?'I':'R')+id+'|'+u.host;":"return id+'|'+u.host;");
  }
  private static final String SHELL_GUARD="if(window!==top||location.origin!=='"+SHELL+"'||!['/','/index.html'].includes(location.pathname)||location.search||location.hash)return -1;";
  private static String frameObservation(Surface s,Action a){
    CompletableFuture<String> result=new CompletableFuture<>();main(s.inst,()->{s.state();
      s.web.evaluateJavascript("(()=>{"+SHELL_GUARD+frameBody(a,false,"")+"})()",result::complete);return null;});
    return await(result);
  }
  private static String frameIdentity(String value){
    if(value!=null && value.length()<=128){
      java.util.regex.Matcher m=FRAME_KEY.matcher(value);
      if(m.matches() && Integer.parseInt(m.group(1))<=65535)return value;
    }
    return null;
  }
  private static void rendererStatus(String value){
    switch(value==null?"":value){
      case "-1":throw new IllegalStateException("renderer shell changed");
      case "-2":throw new IllegalStateException("renderer viewport changed");
      case "-3":throw new IllegalStateException("renderer point outside viewport");
      case "-4":throw new IllegalStateException("renderer article frame absent");
      case "-5":throw new IllegalStateException("renderer article frame ambiguous");
      case "-6":throw new IllegalStateException("renderer article frame pending");
      case "-7":throw new IllegalStateException("renderer article frame inert");
      case "-8":throw new IllegalStateException("renderer article title changed");
      case "-9":throw new IllegalStateException("renderer frame identifier invalid");
      case "-10":throw new IllegalStateException("renderer fixture authority invalid");
      case "-11":throw new IllegalStateException("renderer article point obscured");
      case "-13":throw new IllegalStateException("renderer search field obscured");
      case "-14":throw new IllegalStateException("renderer search surface too large");
    }
  }
  private static String indexKey(Surface s){
    String value=frameObservation(s,Action.ANIMAL);
    if("-4".equals(value)||"-6".equals(value))return null;
    rendererStatus(value);require(!"false".equals(value),"renderer index route changed");
    String key=frameIdentity(value);require(key!=null,"renderer frame identity invalid");return key;
  }
  // Only inspect the owned shell document. For each non-ancestor box intersecting
  // the actionable area, require a paint-order witness below its shell element
  // (the input or the article iframe); reject partial overlaps from a sticky header.
  private static final String SURFACE_COVER=
    "if(r.left<0||r.top<0||r.right>v.width||r.bottom>v.height||r.width<=0||r.height<=0||e.getClientRects().length!==1)return -13;"+
    "const shell=e.closest('.app-shell.is-mobile.is-reading');const noPseudoPaint=(o,name,p)=>{if(p.content==='none'||p.content==='normal'||p.display==='none'||p.visibility==='hidden'||p.visibility==='collapse')return true;"+
    "let plain=true;for(let a=o;a;a=a.parentElement){const c=getComputedStyle(a);if(c.display==='none'||(c.opacity==='0'&&p.pointerEvents==='none'))return true;"+
    "if(c.transform!=='none'||c.translate!=='none'||c.scale!=='none'||c.rotate!=='none'||c.perspective!=='none'||c.offsetPath!=='none'||c.filter!=='none'||c.webkitBoxReflect!=='none'||!['1','normal'].includes(c.zoom))plain=false;}"+
    // Only the pinned phone navigation dot has a supported paint geometry. Its
    // relatively positioned flex button is the containing block (not a grid area).
    "if(!plain||name!=='::after'||!shell||!matchMedia('(max-width: 540px)').matches)return false;"+
    "const markers=shell.querySelectorAll(':scope > aside.sidebar > nav.main-nav[aria-label=\"Main navigation\"] > button.active[aria-current=\"page\"]');if(markers.length!==1||markers[0]!==o)return false;"+
    "const c=getComputedStyle(o);if(!['flex','inline-flex'].includes(c.display)||c.position!=='relative'||c.writingMode!=='horizontal-tb'||o.getClientRects().length!==1||o.clientHeight<8||o.scrollTop!==0)return false;"+
    "if(p.content!=='\"\"'||p.position!=='absolute'||p.display!=='block'||p.width!=='4px'||p.height!=='4px'||p.bottom!=='3px'||p.pointerEvents!=='none'||p.writingMode!=='horizontal-tb'||"+
    "p.marginTop!=='0px'||p.marginBottom!=='0px'||p.paddingTop!=='0px'||p.paddingBottom!=='0px'||p.borderTopWidth!=='0px'||p.borderBottomWidth!=='0px'||"+
    "p.filter!=='none'||p.webkitBoxReflect!=='none'||!['1','normal'].includes(p.zoom)||p.boxShadow!=='none'||p.outlineStyle!=='none'||p.borderImageSource!=='none'||p.offsetPath!=='none'||p.translate!=='none'||p.scale!=='none'||p.rotate!=='none'||p.animationName!=='none')return false;"+
    "if(p.transform!=='matrix(1, 0, 0, 1, -2, 0)')return false;"+
    "if(p.top!=='auto'&&(!/^[0-9]+(?:[.][0-9]+)?px$/.test(p.top)||Math.abs(parseFloat(p.top)-(o.clientHeight-7))>1))return false;"+
    "const b=o.getBoundingClientRect();return b.bottom+2<r.top||b.top-2>r.bottom;};"+
    "const all=document.getElementsByTagName('*');if(all.length>4096)return -14;for(const o of all){"+
    "for(const pseudo of ['::before','::after'])if(!noPseudoPaint(o,pseudo,getComputedStyle(o,pseudo)))return -13;"+
    "if(o.contains(e)){const c=getComputedStyle(o),b=o.getBoundingClientRect();if(c.transformStyle==='preserve-3d'||c.clipPath!=='none'||c.opacity!=='1')return -13;"+
    "if(o!==e&&((c.overflowX!=='visible'&&(r.left<b.left+o.clientLeft||r.right>b.left+o.clientLeft+o.clientWidth))||(c.overflowY!=='visible'&&(r.top<b.top+o.clientTop||r.bottom>b.top+o.clientTop+o.clientHeight))))return -13;"+
    "continue;}"+
    "for(const q of o.getClientRects()){const l=Math.max(q.left,r.left),t=Math.max(q.top,r.top),h=Math.min(q.right,r.right),b=Math.min(q.bottom,r.bottom);if(l>=h||t>=b)continue;"+
    "const css=getComputedStyle(o);if(css.visibility==='hidden'||css.visibility==='collapse')continue;"+
    "const stack=document.elementsFromPoint((l+h)/2,(t+b)/2);if(stack[0]!==e||stack.indexOf(o)<1||css.transformStyle==='preserve-3d')return -13;}}";
  private static Receipt proof(Surface s,Action a,Rect b,int x,int y,String authority,Receipt pin,long checked) {
    CompletableFuture<String> answer=new CompletableFuture<>();
    main(s.inst,()->{
      s.point(x,y);
      String pre="(()=>{"+SHELL_GUARD+
        "const v=visualViewport,k=devicePixelRatio;if(!v||!Number.isFinite(k)||k<=0||v.scale!==1||v.offsetLeft!==0||v.offsetTop!==0||scrollX||scrollY||Math.abs(v.width*k-"+s.width+")>3)return -2;"+
        "const x="+(x-s.ww[0])+"/k,y="+(y-s.ww[1])+"/k;if(x<0||y<0||x>=v.width||y>=v.height)return -3;const hit=document.elementFromPoint(x,y);";
      String body;
      if(a.document!=null) {
        // Only the owned shell can attest the visible iframe at this pointer. Navigation is verified separately.
        String cover=authority==null?"":"const e=f,z=e.getBoundingClientRect(),r={left:"+(b.left-s.ww[0])+"/k,top:"+(b.top-s.ww[1])+"/k,right:"+(b.right-s.ww[0])+"/k,bottom:"+(b.bottom-s.ww[1])+"/k};"+
          "if(r.left<z.left-1/k||r.top<z.top-1/k||r.right>z.right+1/k||r.bottom>z.bottom+1/k)return -13;"+
          "r.left=Math.max(r.left,z.left,0);r.top=Math.max(r.top,z.top,0);r.right=Math.min(r.right,z.right,v.width);r.bottom=Math.min(r.bottom,z.bottom,v.height);r.width=r.right-r.left;r.height=r.bottom-r.top;"+SURFACE_COVER;
        body=frameBody(a,true,cover);
      } else {
        String selector,extra="";
        switch(a) {
          case ADD: selector=ADD_SELECTOR;break;
          case BOOK: selector=".book-card-body button.book-title";break;
          case REVEAL: selector="button.rw-reveal-controls";extra="&&!e.closest('[role=toolbar]')";break;
          case SEARCH: selector="[role=toolbar] button[data-reader-control=search][aria-label=\"Search books\"]";break;
          case BIRD: selector=".rw-search-results article.rw-result button.rw-result-title";extra="&&e.closest('.rw-search-results').querySelector('.rw-search-scope')?.textContent.trim()==='Searching Wikipedia 100'";break;
          case FIELD: selector="aside[aria-label=\"Search books\"] form[role=search][aria-label=\"Search your offline library\"] .rw-search-input > input";break;
          default: throw new IllegalStateException("unapproved shell action");
        }
        String target=a==Action.FIELD?"const e=hit;if(document.querySelectorAll('"+selector+"').length!==1||e?.readOnly)return false;":"const e=hit?.closest('button');";
        body=target+"if(!e||!e.matches('"+selector+"')||e.disabled||e.closest('[inert],[aria-hidden=true]'))return false;"+
          "const r=e.getBoundingClientRect();"+(a==Action.FIELD?SURFACE_COVER:"")+"return Math.abs(r.left*k-"+(b.left-s.ww[0])+")<=2*k+2&&Math.abs(r.right*k-"+(b.right-s.ww[0])+")<=2*k+2&&Math.abs(r.top*k-"+(b.top-s.ww[1])+")<=2*k+2&&Math.abs(r.bottom*k-"+(b.bottom-s.ww[1])+")<=2*k+2&&"+
          (a==Action.FIELD?"e.type==='text'&&e.placeholder==='Search books'":"(e.getAttribute('aria-label')||e.textContent.trim())==='"+a.label+"'"+extra)+";";
      }
      s.web.evaluateJavascript(pre+body+"})()",answer::complete);return null;
    });
    String value=await(answer);
    if(a.link() && "-13".equals(value))throw new IllegalStateException("renderer article link obscured");
    if(a.link() && "-14".equals(value))throw new IllegalStateException("renderer article surface too large");
    rendererStatus(value);String key="";
    if(a.document==null)require("true".equals(value),"renderer shell target changed");
    else {
      key=frameIdentity(value);require(key!=null,"renderer frame identity invalid");
      require(authority==null || key.endsWith("|"+authority+"\""),"native link authority changed");
    }
    require(pin==null || (pin.surface==s && key.equals(pin.key)),"pinned renderer identity changed");
    return new Receipt(s,x,y,checked+PROOF_MS,key);
  }

  // Chromium puts the destination on the virtual anchor. Some versions also expose
  // the documented URLSpan of the node's own exact accessible text. Never read a
  // child, infer a URL from a name, or ask which link last had focus.
  private static String spanUrl(String name,CharSequence label){
    if(!(label instanceof android.text.Spanned) || !name.contentEquals(label))return null;
    android.text.Spanned text=(android.text.Spanned)label;
    android.text.style.URLSpan[] spans=text.getSpans(0,text.length(),android.text.style.URLSpan.class);
    if(spans.length==0)return null;
    require(spans.length==1 && text.getSpanStart(spans[0])==0 && text.getSpanEnd(spans[0])==text.length(),"native link href span invalid");
    String url=spans[0].getURL();return url==null || url.isEmpty()?null:url; // Empty markers do not attest a destination.
  }
  private static String linkAuthority(Action a,AccessibilityNodeInfo node){
    return linkAuthority(a.label,a.linkPath(),node);
  }
  private static String linkAuthority(String name,String path,AccessibilityNodeInfo node){
    Object role=node.getExtras().get("AccessibilityNodeInfo.chromeRole"),value=node.getExtras().get("AccessibilityNodeInfo.targetUrl");
    String span=spanUrl(name,node.getText()),description=spanUrl(name,node.getContentDescription());
    require(span==null || description==null || span.equals(description),"native link href witnesses disagree");
    if(span==null)span=description;
    if(role==null)throw new IllegalStateException(value==null && span==null?"native link role and href absent":"native link role absent");
    require(role instanceof CharSequence && "link".contentEquals((CharSequence)role),"native link role invalid");
    if(value==null)value=span;
    require(value!=null,"native link href absent");
    require(value instanceof CharSequence && ((CharSequence)value).length()>0,"native link href malformed");
    require(span==null || span.contentEquals((CharSequence)value),"native link href witnesses disagree");
    require(((CharSequence)value).length()<=255,"native link href malformed");
    URI v;try{v=URI.create(value.toString());}catch(IllegalArgumentException malformed){throw new IllegalStateException("native link href malformed");}
    require("http".equals(v.getScheme()) && v.getHost()!=null && HOST_NAME.matcher(v.getHost()).matches() && v.getPort()>=1 && v.getPort()<=65535 &&
      (v.getHost()+":"+v.getPort()).equals(v.getRawAuthority()),"native link authority invalid");
    require(v.getRawQuery()==null && v.getRawFragment()==null && path.equals(v.getRawPath()),"native link route invalid");
    return v.getRawAuthority();
  }
  private static final class Contact {
    final Surface s;final int x,startY;final Handler h=new Handler(Looper.getMainLooper());
    long down,deadline;int y;boolean live;final Runnable expiry=this::cancel;
    Contact(Surface s,int x,int y) {this.s=s;this.x=x;startY=this.y=y;}
    private boolean event(int action,int at,Receipt receipt) {
      MotionEvent.PointerProperties p=new MotionEvent.PointerProperties();p.id=0;p.toolType=MotionEvent.TOOL_TYPE_FINGER;
      MotionEvent.PointerCoords c=new MotionEvent.PointerCoords();c.x=x;c.y=at;c.pressure=action==MotionEvent.ACTION_UP?0:1;c.size=1;
      MotionEvent e=MotionEvent.obtain(down,SystemClock.uptimeMillis(),action,1,new MotionEvent.PointerProperties[]{p},new MotionEvent.PointerCoords[]{c},0,0,1,1,0,0,InputDevice.SOURCE_TOUCHSCREEN,0);
      e.offsetLocation(-s.dw[0],-s.dw[1]); // View-local getX/Y, while rawX/Y retain the corresponding screen position.
      try {
        if(action!=MotionEvent.ACTION_CANCEL) {
          require(SystemClock.elapsedRealtime()<ScopedReader.deadline,"stage timeout");
          receipt.current(s,x,at);require(SystemClock.uptimeMillis()<deadline,"contact deadline expired");
          if(action==MotionEvent.ACTION_DOWN)live=true;
        }
        return s.decor.dispatchTouchEvent(e);
      } finally {e.recycle();}
    }
    void begin(Receipt receipt) {
      s.point(x,startY);receipt.current(s,x,startY);down=SystemClock.uptimeMillis();
      deadline=down+Math.min(350,ViewConfiguration.getLongPressTimeout()-50);
      require(deadline>down && h.postAtTime(expiry,deadline),"cannot bound contact duration");
      require(event(MotionEvent.ACTION_DOWN,startY,receipt),"decor refused down");
    }
    void move(int at,Receipt receipt) {
      s.point(x,at);require(live,"scroll contact expired");require(event(MotionEvent.ACTION_MOVE,at,receipt),"decor refused move");y=at;
      if(Math.abs(startY-y)>2*ViewConfiguration.get(s.activity).getScaledTouchSlop()) {
        if(deadline<down+1500) {deadline=down+1500;h.removeCallbacks(expiry);require(h.postAtTime(expiry,deadline),"cannot bound scroll duration");}
      }
    }
    void end(Receipt receipt) {
      s.point(x,y);require(live,"contact expired before proof");
      require(event(MotionEvent.ACTION_UP,y,receipt),"decor refused up");live=false;h.removeCallbacks(expiry);
    }
    void cancel() {
      h.removeCallbacks(expiry);if(live) { live=false; if(s.decor.isAttachedToWindow())event(MotionEvent.ACTION_CANCEL,y,null); }
    }
  }
  private static boolean interior(Rect b,int x,int y){return b.left<x && x<b.right && b.top<y && y<b.bottom;}
  private static AccessibilityNodeInfo captionNode(Action a,Target t,int win){
    if(a!=Action.ANIMAL)return t.node;
    AccessibilityNodeInfo found=null;
    // Frozen index tile: link -> neutral View wrapper -> visible text View.
    // The thumbnail is neither a prerequisite nor a contact candidate.
    require(t.node.getChildCount()<=32,"oversized AX scope");
    for(int i=0;i<t.node.getChildCount();i++){
      AccessibilityNodeInfo wrapper=t.node.getChild(i);
      if(!ownedNode(wrapper,win) || !wrapper.isVisibleToUser() || wrapper.isClickable() ||
        !"android.view.View".equals(wrapper.getClassName()) || !t.node.equals(wrapper.getParent()))continue;
      require(wrapper.getChildCount()<=32,"oversized AX scope");
      for(int j=0;j<wrapper.getChildCount();j++){
        AccessibilityNodeInfo n=wrapper.getChild(j);
        if(!ownedNode(n,win) || !n.isVisibleToUser() || n.isClickable() || !wrapper.equals(n.getParent()) ||
          !"android.view.View".equals(n.getClassName()) || n.getChildCount()!=0)continue;
        CharSequence text=n.getText();if(text==null || !"Animal".contentEquals(text))continue;
        require(found==null,"link Animal caption ambiguous");found=n;
      }
    }return found;
  }
  // On the signed narrow index, two stable stacked half-width cards are still
  // the loading layout. Masonry puts these exact first two links side by side.
  private static final String FIRST_TITLE="List_of_presidents_of_the_United_States";
  private static final String FIRST_PATH="/"+FIRST_TITLE;
  private static boolean firstName(AccessibilityNodeInfo n){CharSequence d=n.getContentDescription();return d!=null && FIRST_TITLE.contentEquals(d);}
  private static void recordFirst(AccessibilityNodeInfo[] hits,AccessibilityNodeInfo n){
    // Called only by the owned visible-document walker, never as a contact target.
    if(n.isClickable() && firstName(n)){require(hits[1]==null,"index first tile ambiguous");hits[1]=n;}
  }
  private static final class IndexRow {
    final Rect left,right;
    IndexRow(Rect left,Rect right){this.left=left;this.right=right;}
    static boolean near(int x,int y,int slop){return Math.abs((long)x-y)<=slop;}
    static boolean close(Rect x,Rect y,int slop){return near(x.left,y.left,slop) && near(x.right,y.right,slop) && near(x.top,y.top,slop) && near(x.bottom,y.bottom,slop);}
    boolean matches(IndexRow other,int slop){return other!=null && close(left,other.left,slop) && close(right,other.right,slop);}
    static int slop(Surface s){return Math.min(8,Math.max(1,(int)Math.ceil(2*s.density)));}
    static IndexRow observe(Surface s,Target t,String authority){
      AccessibilityNodeInfo first=t.first;
      require(first!=null && first.refresh() && ownedNode(first,s.win) && first.isVisibleToUser() && first.isEnabled() && first.isClickable() &&
        "android.view.View".equals(first.getClassName()) && first.getActionList().contains(AccessibilityNodeInfo.AccessibilityAction.ACTION_CLICK) && firstName(first),"index first tile identity changed");
      AccessibilityNodeInfo grid=t.node.getParent();
      require(ownedNode(grid,s.win) && grid.equals(first.getParent()) && descendant(grid,t.doc) && grid.getChildCount()>=2 &&
        first.equals(grid.getChild(0)) && t.node.equals(grid.getChild(1)),"index first tile identity changed");
      try{require(authority.equals(linkAuthority(FIRST_TITLE,FIRST_PATH,first)),"index first tile URL invalid");}
      catch(IllegalStateException badUrl){throw new IllegalStateException("index first tile URL invalid");}
      Rect l=bounds(first),r=bounds(t.node),v=t.frame;int d=slop(s);
      // AX outlines can overlap a few physical pixels. Interior centers must be
      // visible on opposite sides and first-row edges must actually be adjacent.
      if(l.width()<=2*d || r.width()<=2*d || l.height()<=2*d || r.height()<=2*d || !near(l.top,r.top,d) || !near(l.right,r.left,d) ||
        !(v.left<=l.centerX() && l.centerX()<v.centerX() && v.centerX()<r.centerX() && r.centerX()<v.right &&
          l.centerX()<r.left && l.right<r.centerX() && Math.max(l.top,v.top)<Math.min(Math.min(l.bottom,r.bottom),v.bottom)))return null;
      return new IndexRow(l,r);
    }
  }
  private static Rect captionBox(Target t,AccessibilityNodeInfo caption){
    Rect b=new Rect(t.box);if(!b.intersect(bounds(caption)))b.setEmpty();return b;
  }
  private static void visualPaint(Surface s){
    CompletableFuture<Boolean> drawn=new CompletableFuture<>();
    android.view.ViewTreeObserver.OnDrawListener listener=()->s.web.post(()->drawn.complete(true));
    try{
      main(s.inst,()->{s.state();s.web.postVisualStateCallback(0,new WebView.VisualStateCallback(){
        @Override public void onComplete(long id){
          if(drawn.isDone())return;
          s.web.getViewTreeObserver().addOnDrawListener(listener);s.web.invalidate();
        }});return null;});
      drawn.get(1500,TimeUnit.MILLISECONDS);
    }catch(InterruptedException ex){Thread.currentThread().interrupt();throw new IllegalStateException("native proof interrupted");}
    catch(IllegalStateException ex){throw ex;}
    catch(Exception ex){throw new IllegalStateException("link visual commit unavailable");}
    finally{drawn.cancel(false);main(s.inst,()->{android.view.ViewTreeObserver tree=s.web.getViewTreeObserver();
      if(tree.isAlive())tree.removeOnDrawListener(listener);return null;});}
  }
  private static Receipt linkReceipt(Surface s,Action a,Target before,AccessibilityNodeInfo caption,IndexRow row,Rect point,String authority,Receipt pin,String stage){
    int x=point.left,y=point.top;Receipt ready=proof(s,a,point,x,y,authority,pin,SystemClock.uptimeMillis());
    main(s.inst,()->{s.state();require(s.web==OwnedWindows.admittedWeb() && web(s.decor)==s.web,"QA launch WebView changed");nativeArea(s.decor,s.web,point);return null;});
    ScopedReader.ui.clearCache();actionWindow(ScopedReader.ui.getWindows(),s.win,point,true);
    require(before.doc.refresh(),"link activate document refresh failed");
    require(before.doc.getWindowId()==s.win,"link activate document window changed");
    require(APP.contentEquals(before.doc.getPackageName()),"link activate document package changed");
    require(label(before.doc,a.document),"link activate document name changed");
    require(before.doc.isVisibleToUser(),"link activate document hidden");
    currentDocument(s,a,before);
    checkedLink("activate",s,a,before.node,before.doc,before.container,null);
    if(!interior(bounds(before.container),x,y))throw new IllegalStateException("link "+stage+" point left frame");
    if(!interior(bounds(before.doc),x,y))throw new IllegalStateException("link "+stage+" point left document");
    if(!interior(bounds(before.node),x,y))throw new IllegalStateException("link "+stage+" point left anchor");
    if(a==Action.ANIMAL){
      require(caption.equals(captionNode(a,before,s.win)),"link Animal caption changed");
      require(caption.refresh() && ownedNode(caption,s.win) && caption.isVisibleToUser() && !caption.isClickable() &&
        "Animal".contentEquals(caption.getText()==null?"":caption.getText()) && descendant(caption,before.node),"link Animal caption changed");
      if(!interior(bounds(caption),x,y))throw new IllegalStateException("link "+stage+" point left caption");
      require(row!=null && row.matches(IndexRow.observe(s,before,authority),IndexRow.slop(s)),"index first row changed");
    }
    require(authority.equals(linkAuthority(a,before.node)),"native link authority changed");
    return ready;
  }
  private static void linkContact(Surface s,Action a,Target before,AccessibilityNodeInfo caption,IndexRow row,String authority,Receipt pin,int x,int y){
    Rect point=new Rect(x,y,x+1,y+1);
    Receipt down=linkReceipt(s,a,before,caption,row,point,authority,pin,"down");
    Contact c=new Contact(s,x,y);
    try{
      main(s.inst,()->{c.begin(down);return null;});
      // Refresh the pinned objects and the current sole named frame child, not the
      // whole AX tree under a live finger. Never pick a new anchor or a new point.
      Receipt up=linkReceipt(s,a,before,caption,row,point,authority,pin,"pressed");
      main(s.inst,()->{c.end(up);return null;});
    }finally{main(s.inst,()->{c.cancel();return null;});}
  }
  private static String linkFrame(Surface s,Action a){return a==Action.ANIMAL?indexKey(s):settledAnimalKey(s);}
  static void tap(ReaderInstrumentation inst,String step,AccessibilityNodeInfo target,ScopedReader.Query match) {
    caller(inst);Action a=Action.tap(step);require(a.link()?target==null && match==null:target!=null && match!=null,"missing target predicate");
    Surface s=main(inst,()->new Surface(inst));
    if(a.link()){
      String original=null;
      while(original==null && SystemClock.elapsedRealtime()<ScopedReader.deadline){
        ownedWindow(s,null,null);original=linkFrame(s,a);if(original==null)SystemClock.sleep(75);
      }
      require(original!=null,a==Action.ANIMAL?"index frame not ready":"named article document absent");
      Receipt pin=new Receipt(s,0,0,0,original); // identity only: never dispatchable
      Target t=null;String[] miss={"link acquire AX deadline before lookup"};
      while(t==null && SystemClock.elapsedRealtime()<ScopedReader.deadline){
        require(original.equals(linkFrame(s,a)),"named article document changed");
        t=resolve(s,a,null,match,true,miss);if(t==null)SystemClock.sleep(75);
      }
      require(t!=null,miss[0]);
      String authority=linkAuthority(a,t.node);
      // Only sampling is repeatable. Uncontacted edges may move between paints;
      // immutable anchor, document, frame and route must agree on every sample.
      AccessibilityNodeInfo caption=captionNode(a,t,s.win);
      Rect previous=a==Action.ANIMAL || caption==null?null:captionBox(t,caption);
      AccessibilityNodeInfo first=t.first;IndexRow row=null;boolean rowMatched=a!=Action.ANIMAL;
      if(first!=null)IndexRow.observe(s,t,authority); // Authenticate without counting an uncommitted pose.
      while(SystemClock.elapsedRealtime()<ScopedReader.deadline){
        visualPaint(s);
        Target before=resolve(s,a,t.node,null);sameLink(t,before);
        require(authority.equals(linkAuthority(a,before.node)),"native link authority changed");
        require(original.equals(linkFrame(s,a)),"named article document changed");
        AccessibilityNodeInfo fresh=captionNode(a,before,s.win);
        if(caption!=null)require(caption.equals(fresh),"link Animal caption changed");
        if(a==Action.ANIMAL){
          if(first!=null)require(first.equals(before.first),"index first tile identity changed");
          first=before.first;IndexRow next=first==null?null:IndexRow.observe(s,before,authority);
          rowMatched=next!=null && next.matches(row,IndexRow.slop(s));row=next;
        }
        if(fresh==null)continue; // No input while this verified rich tile lacks its caption.
        caption=fresh;Rect box=captionBox(before,caption);
        if(rowMatched && previous!=null && previous.intersect(box) && previous.width()>=2 && previous.height()>=2){
          linkContact(s,a,before,caption,row,authority,pin,previous.centerX(),previous.centerY());return;
        }
        previous=box;
      }
      if(a==Action.ANIMAL){require(first!=null,"index first tile unavailable");require(rowMatched,"index first row not settled");}
      throw new IllegalStateException(caption==null?"link Animal caption unavailable":"link samples lack common interior");
    }
    Target t=resolve(s,a,target,match);int x=t.box.centerX(),y=t.box.centerY();
    Receipt pin=proof(s,a,t.box,x,y,null,null,t.checked);
    Target before=resolve(s,a,t.node,match);t.same(before);
    Receipt down=proof(s,a,t.box,x,y,null,pin,before.checked);
    Contact c=new Contact(s,x,y);
    try {
      main(inst,()->{c.begin(down);return null;});
      long checked=SystemClock.uptimeMillis();
      require(t.node.refresh() && t.node.getWindowId()==s.win && t.raw.equals(bounds(t.node)) && eligible(t.node,a,t.frame) && match.matches(t.node),"pressed AX target changed");
      Receipt up=proof(s,a,t.box,x,y,null,pin,checked);
      main(inst,()->{c.end(up);return null;});
    } finally {main(inst,()->{c.cancel();return null;});}
  }
  // The complete search field or the article finger pixel must belong to the QA window.
  private static void actionWindow(List<AccessibilityWindowInfo> ws,int win,Rect area,boolean link){
    AccessibilityWindowInfo own=windowAt(ws,win,null,null);Region region=new Region(),outside=new Region(area);
    own.getRegionInScreen(region);require(!area.isEmpty() && !outside.op(region,Region.Op.DIFFERENCE),link?"article link outside QA window":"search field outside QA window");
    for(AccessibilityWindowInfo w:ws)if(w.getId()!=win && w.getDisplayId()==Display.DEFAULT_DISPLAY && w.getLayer()>=own.getLayer()){
      w.getRegionInScreen(region);require(!region.op(area,Region.Op.INTERSECT),link?"window overlaps article link":"window overlaps search field");
    }
  }
  static void setBird(ReaderInstrumentation inst,AccessibilityNodeInfo input,android.os.Bundle args){
    caller(inst);Surface s=main(inst,()->new Surface(inst));
    Rect area=bounds(input);int x=area.centerX(),y=area.centerY();
    ScopedReader.ui.clearCache();AccessibilityNodeInfo root=OwnedWindows.root();
    require(root!=null && APP.contentEquals(root.getPackageName()) && root.getWindowId()==s.win,"owned AX root missing");
    int[] matches={0};visit(root,bounds(root),n->{
      if(!ScopedReader.queryField(n))return;
      require(n.getWindowId()==s.win && n.equals(input) && descendant(n,s.host) && ++matches[0]==1,"search field rebound");
    });
    require(matches[0]==1,"search field rebound");
    long checked=SystemClock.uptimeMillis();Receipt field=proof(s,Action.FIELD,area,x,y,null,null,checked);
    ScopedReader.ui.clearCache();
    require(input.refresh() && input.getWindowId()==s.win && area.equals(bounds(input)) && descendant(input,s.host) && ScopedReader.queryField(input) &&
      input.getActionList().contains(AccessibilityNodeInfo.AccessibilityAction.ACTION_SET_TEXT),"search field changed");
    main(inst,()->{
      s.state();require(s.web==OwnedWindows.admittedWeb() && web(s.decor)==s.web,"QA launch WebView changed");
      nativeArea(s.decor,s.web,area);return null;
    });
    ScopedReader.ui.clearCache();actionWindow(ScopedReader.ui.getWindows(),s.win,area,false);
    require(SystemClock.uptimeMillis()<field.until,"stale local dispatch proof");
    require(input.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT,args),"search field refused input");
  }
  // Dismiss only the IME requested by this QA window. A global Back could
  // instead close the search drawer if the keyboard had already withdrawn.
  static void dismissSearchIme(ReaderInstrumentation inst, AccessibilityNodeInfo input) {
    caller(inst);Surface s=main(inst,()->new Surface(inst));
    ownedWindow(s,null,null);
    require(input.refresh() && input.getWindowId()==s.win && descendant(input,s.host) &&
        ScopedReader.queryField(input) && label(input,"Bird"),"search field changed");
    main(inst,()->{
      s.state();android.view.WindowInsetsController controller=s.decor.getWindowInsetsController();
      require(controller!=null,"search keyboard unavailable");controller.hide(android.view.WindowInsets.Type.ime());return null;
    });
    long until=SystemClock.uptimeMillis()+5000,hiddenSince=0;
    while(SystemClock.uptimeMillis()<until) {
      boolean hidden=main(inst,()->{
        require(OwnedWindows.nativeWindow(inst,s.activity,s.decor)==s.win && s.decor.hasWindowFocus(),"QA local owner mismatch");
        android.view.WindowInsets insets=s.decor.getRootWindowInsets();
        return insets!=null && !insets.isVisible(android.view.WindowInsets.Type.ime());
      });
      long now=SystemClock.uptimeMillis();
      if(!hidden)hiddenSince=0;
      else if(hiddenSince==0)hiddenSince=now;
      else if(now-hiddenSince>=230)return;
      SystemClock.sleep(50);
    }
    throw new IllegalStateException("search keyboard still visible");
  }
  private static boolean regressionAvd() {
    if(Build.VERSION.SDK_INT!=36 || !"ranchu".equals(Build.HARDWARE)) return false;
    try(ParcelFileDescriptor p=ScopedReader.ui.executeShellCommand("getprop ro.boot.qemu.avd_name");
        BufferedReader r=new BufferedReader(new InputStreamReader(new ParcelFileDescriptor.AutoCloseInputStream(p)))) {
      return "KiwixRelease012Api36".equals(r.readLine()) && r.readLine()==null;
    } catch(Exception e) {return false;}
  }
  private static String settledAnimalKey(Surface s){
    String value=frameObservation(s,Action.SCROLL);
    // AX can expose Animal before the shell admits its new frame. Observe
    // absence/loading without authorizing input; invalid authorities, hidden
    // owners or ambiguous frames are refusals, not reasons to keep waiting.
    if("-4".equals(value)||"-6".equals(value)||"-12".equals(value))return null;
    rendererStatus(value);String key=frameIdentity(value);require(key!=null,"renderer frame identity invalid");return key;
  }
  private static final class ScrollOrigin {
    final Target target;final String key;
    ScrollOrigin(Target target,String key){this.target=target;this.key=key;}
    boolean same(ScrollOrigin other){
      Target a=target,b=other.target;
      return key.equals(other.key) && a.doc.equals(b.doc) && a.node.equals(b.node) && a.raw.equals(b.raw) && a.frame.equals(b.frame) && a.box.equals(b.box);
    }
  }
  private static ScrollOrigin observeScrollOrigin(Surface s){
    ownedWindow(s,null,null);String key=settledAnimalKey(s);if(key==null)return null;
    Target target=resolve(s,Action.SCROLL,null,null,true,null);
    return target!=null && key.equals(settledAnimalKey(s))?new ScrollOrigin(target,key):null;
  }
  private static ScrollOrigin settledScrollOrigin(Surface s) {
    ScrollOrigin first=null;long end=SystemClock.uptimeMillis()+8000;
    while(SystemClock.uptimeMillis()<end){
      ScrollOrigin now=observeScrollOrigin(s);
      if(SystemClock.uptimeMillis()>=end)break;
      if(first!=null && now!=null && first.same(now))return now;
      first=now;SystemClock.sleep(230);
    }
    throw new IllegalStateException("scroll origin did not settle");
  }
  static void scrollAnimal(ReaderInstrumentation inst) {
    caller(inst);require(regressionAvd(),"scroll restricted to qualification AVD");
    Surface s=main(inst,()->new Surface(inst));ScrollOrigin origin=settledScrollOrigin(s);Target t=origin.target;
    int y=t.frame.top+65*t.frame.height()/100, distance=32*t.frame.height()/100;
    int slop=ViewConfiguration.get(s.activity).getScaledTouchSlop();
    require(distance>16*slop,"insufficient article scroll corridor");
    // Prefer the middle of the named document, or a clear lane in the document margin beside the taxobox.
    // Reject interactive AX nodes anywhere along the proposed path, not only at the initial point.
    int lane=-1;
    for(int candidate:new int[]{t.frame.centerX(),(t.frame.left+t.box.left)/2}) {
      Rect strip=new Rect(candidate-slop,y-distance-slop,candidate+slop+1,y+slop+1);
      if(!t.frame.contains(strip))continue;
      boolean[] clear={true};
      visit(t.doc,strip,n->{if(n.isClickable() || n.isLongClickable() || n.isEditable())clear[0]=false;});
      if(clear[0]) {lane=candidate;break;}
    }
    require(lane>=0,"no unobstructed article scroll lane");final int x=lane;
    // End with CANCEL rather than a release fling or accidental click. Validate every contact position.
    Receipt identity=new Receipt(s,0,0,0,origin.key); // Never dispatch the observation; bind the actual lane to it.
    Receipt pin=proof(s,Action.SCROLL,t.box,x,y,null,identity,t.checked);
    for(int i=1;i<=10;i++) proof(s,Action.SCROLL,t.box,x,y-i*distance/10,null,pin,t.checked);
    Target before=resolve(s,Action.SCROLL,t.node,null);
    t.same(before);
    Rect strip=new Rect(x-slop,y-distance-slop,x+slop+1,y+slop+1);
    visit(before.doc,strip,n->require(!n.isClickable() && !n.isLongClickable() && !n.isEditable(),"scroll lane became interactive"));
    Receipt down=proof(s,Action.SCROLL,t.box,x,y,null,pin,before.checked);
    Contact c=new Contact(s,x,y);
    try {
      main(inst,()->{c.begin(down);return null;});
      for(int i=1;i<=10;i++) {
        int at=y-i*distance/10;
        long delay=c.down+i*65-SystemClock.uptimeMillis();if(delay>0)SystemClock.sleep(delay);
        long checked=SystemClock.uptimeMillis();
        require(t.doc.refresh() && t.doc.getWindowId()==s.win && t.doc.isVisibleToUser() && label(t.doc,"Animal") &&
          bounds(t.doc).contains(x,at) && descendant(t.doc,s.host),"live Animal document changed");
        Receipt move=proof(s,Action.SCROLL,t.box,x,at,null,pin,checked);
        main(inst,()->{c.move(at,move);return null;});
      }
    } finally {main(inst,()->{c.cancel();return null;});}
    Target after=resolve(s,Action.SCROLL,null,null);
    require(t.doc.equals(after.doc) && t.box.centerY()-t.frame.top-(after.box.centerY()-after.frame.top)>ViewConfiguration.get(s.activity).getScaledTouchSlop(),"Animal did not scroll");
  }
}
