package org.kiwix.workbench.qa012.test;

import android.app.Activity;
import android.app.Application;
import android.app.Instrumentation;
import android.app.UiAutomation;
import android.content.ComponentName;
import android.content.Intent;
import android.os.Build;
import android.os.Bundle;
import android.os.ParcelFileDescriptor;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;

/** Entry point only in the independently signed test APK, never in the release candidate. */
public final class ReaderInstrumentation extends Instrumentation implements Application.ActivityLifecycleCallbacks {
    private static final String QA="org.kiwix.workbench.qa012", TEST=QA+".test", MAIN="org.kiwix.workbench.MainActivity";
    private volatile Activity activity;
    private Bundle parameters;
    @Override public void onCreate(Bundle args){super.onCreate(args);parameters=new Bundle(args);start();}
    String arg(String name){return parameters.getString(name,"");}
    void witness(String fixed){Bundle b=new Bundle();b.putString("witness",fixed);sendStatus(0,b);}
    Activity currentActivity(){return activity;}
    private String avdName() throws Exception {
        try(ParcelFileDescriptor.AutoCloseInputStream pipe=new ParcelFileDescriptor.AutoCloseInputStream(ScopedReader.ui.executeShellCommand("getprop ro.boot.qemu.avd_name"));
            BufferedReader rd=new BufferedReader(new InputStreamReader(pipe,StandardCharsets.US_ASCII))){String name=rd.readLine();return rd.readLine()==null?name:null;}
    }
    @Override public void onStart(){
        Bundle result=new Bundle();boolean ok=false;String stage="setup";Application app=null;
        try {
            ScopedReader.check(TEST.equals(getContext().getPackageName()) && QA.equals(getTargetContext().getPackageName()) && QA.equals(Application.getProcessName()),"wrong instrumentation target");
            String picker=arg("picker"),stress=arg("rehearseScrolled");
            ScopedReader.check((picker.equals("com.android.documentsui")||picker.equals("com.google.android.documentsui")) && (stress.equals("true")||stress.equals("false")) && !parameters.containsKey("folder") && !parameters.containsKey("file"),"invalid qualification parameters");
            FixtureDocumentsProvider.Tree fixture=new FixtureDocumentsProvider.Tree(arg("fixtureMarker"));
            ScopedReader.inst=this;ScopedReader.ui=getUiAutomation(UiAutomation.FLAG_DONT_SUPPRESS_ACCESSIBILITY_SERVICES);ScopedReader.configure(picker);
            if(stress.equals("true"))ScopedReader.check(Build.VERSION.SDK_INT==36 && "KiwixRelease012Api36".equals(avdName()),"scrolled rehearsal requires pinned emulator");
            app=(Application)getTargetContext().getApplicationContext();app.registerActivityLifecycleCallbacks(this);
            stage="QA Activity launch failed";Activity launched=startActivitySync(new Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER).setComponent(new ComponentName(QA,MAIN)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            ScopedReader.check(launched!=null,"QA launch returned no Activity");
            ScopedReader.check(QA.equals(launched.getPackageName()),"QA Activity package mismatch");
            ScopedReader.check(new ComponentName(QA,MAIN).equals(launched.getComponentName()),"QA Activity component mismatch");
            stage="workflow";ScopedReader.flow(fixture.folder,fixture.leaf,stress.equals("true"));ok=true;
        }catch(Throwable ex){
            // Don't copy platform exception messages; they can contain private paths or activity names.
            String detail=ex instanceof IllegalStateException && ex.getStackTrace().length>0 && ex.getStackTrace()[0].getClassName().startsWith(TEST+".")?ex.getMessage():null;
            witness("FAIL "+(SafeFailure.known(detail)?detail:stage));
        }finally{
            if(app!=null)app.unregisterActivityLifecycleCallbacks(this);activity=null;
            result.putString("qualification",ok?"PASS":"FAIL");finish(ok?Activity.RESULT_OK:Activity.RESULT_CANCELED,result);
        }
    }
    @Override public void onActivityResumed(Activity a){activity=a;}
    @Override public void onActivityPaused(Activity a){if(activity==a)activity=null;}
    @Override public void onActivityDestroyed(Activity a){if(activity==a)activity=null;}
    @Override public void onActivityStarted(Activity a){}
    @Override public void onActivityStopped(Activity a){}
    @Override public void onActivityCreated(Activity a,Bundle state){}
    @Override public void onActivitySaveInstanceState(Activity a,Bundle state){}
}
