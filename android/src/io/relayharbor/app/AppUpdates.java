package io.relayharbor.app;

import android.content.*;
import java.util.concurrent.*;
import java.util.regex.Pattern;
import org.json.*;

/** VPN transitions and check completion are serialized by HarborVpn.work. No network I/O on that thread. */
final class AppUpdates {
    static final String AUTO="updateChecks";
    private static final String REPO="kladjf666-commits/RelayHarbor";
    static final String PAGE="https://github.com/"+REPO+"/releases/tag/android-";
    static volatile String endpoint="https://api.github.com/repos/"+REPO+"/releases?per_page=100";
    static final long DAY=TimeUnit.DAYS.toMillis(1),RETRY=TimeUnit.HOURS.toMillis(1);
    private static final Pattern VERSION=Pattern.compile("[0-9]{1,8}(\\.[0-9]{1,8}){1,3}");
    private static volatile String installed;
    static String version(Context ctx){
        if(installed==null)try{
            installed=ctx.getPackageManager().getPackageInfo(ctx.getPackageName(),0).versionName;
        }catch(android.content.pm.PackageManager.NameNotFoundException ignored){return "";}
        return installed;
    }

    // Compare components numerically, including 1.10 > 1.9 and 1.0 == 1.0.0.
    static boolean newer(String candidate,String current){
        if(!VERSION.matcher(candidate).matches())return false;
        if(current.isEmpty())return true;
        if(!VERSION.matcher(current).matches())return false;
        String[] a=candidate.split("\\."),b=current.split("\\.");
        for(int i=0;i<Math.max(a.length,b.length);i++){
            int x=i<a.length?Integer.parseInt(a[i]):0,y=i<b.length?Integer.parseInt(b[i]):0;
            if(x!=y)return x>y;
        }
        return false;
    }
    static String latest(String body)throws JSONException{
        JSONArray releases=new JSONArray(body);
        String best="";
        for(int i=0;i<releases.length();i++){
            JSONObject release=releases.optJSONObject(i);
            if(release==null||release.optBoolean("draft",true)||release.optBoolean("prerelease",true))continue;
            String tag=release.optString("tag_name");
            if(!tag.startsWith("android-"))continue;
            String name=tag.substring("android-".length());
            if(newer(name,best))best=name;
        }
        return best;
    }

    static SharedPreferences prefs(Context ctx){return ctx.getSharedPreferences("android-updates",Context.MODE_PRIVATE);}
    static String available(Context ctx){
        String name=prefs(ctx).getString("release","");
        return newer(name,version(ctx))?name:"";
    }
    static long delay(long now,long checked,boolean success){
        long elapsed=now-checked;
        return checked<=0||elapsed<0?0:Math.max(0,(success?DAY:RETRY)-elapsed);
    }
    static boolean failed(SharedPreferences prefs){
        return prefs.getBoolean("failed",false);
    }
    static final class Check {
        final String key;
        volatile ProbeClient.Job job;
        Check(String key){this.key=key;}
        long remaining(Context ctx){
            SharedPreferences p=prefs(ctx);
            long checked=p.getLong(key,0),success=p.getLong("success",0);
            // An attempt on each path is required. Retry sooner only if neither path worked.
            boolean recent=success>0&&Math.abs(checked-success)<RETRY;
            return delay(System.currentTimeMillis(),checked,p.getBoolean(key+"Ok",false)||recent);
        }
        void cancel(){
            if(job!=null){job.cancel();job=null;}
        }
        void start(Context ctx,ProbeClient.Gate gate,boolean manual){
            if(job!=null||!manual&&(!RouteMonitor.enabled(ctx,AUTO)||remaining(ctx)>0))return;
            ProbeClient.Job request=job=new ProbeClient.Job();
            notifyUi(ctx);
            RouteMonitor.io.execute(()->{
                ProbeClient.Result result=request.send(gate,gate==null?"":ProbeClient.FRONT,endpoint,true,8000,2*1024*1024);
                String name="";
                if(result.code==200&&result.completed()&&!request.stopped()){
                    try{name=latest(result.body);}catch(JSONException ignored){}
                }
                final String found=name;
                HarborVpn.work.execute(()->{
                    if(job!=request)return;
                    job=null;
                    long now=System.currentTimeMillis();
                    SharedPreferences p=prefs(ctx);
                    SharedPreferences.Editor edit=p.edit().putLong(key,now).putBoolean(key+"Ok",!found.isEmpty());
                    long previous=p.getLong("success",0);
                    boolean recent=previous>0&&now>=previous&&now-previous<RETRY;
                    edit.putBoolean("failed",found.isEmpty()&&(manual||!recent));
                    if(!found.isEmpty()){
                        // Preserve the higher version if the two paths disagree during a check.
                        if(manual||!recent||newer(found,p.getString("release","")))
                            edit.putString("release",found);
                        edit.putLong("success",now);
                    }
                    edit.apply();
                    schedule(ctx);
                    notifyUi(ctx);
                });
            });
        }
    }

    static final Check direct=new Check("direct"),proxy=new Check("proxy");
    private static ScheduledFuture<?> timer;
    private static ProbeClient.Gate channel;
    static boolean checking(){return direct.job!=null||proxy.job!=null;}
    private static void notifyUi(Context ctx){
        ctx.sendBroadcast(new Intent(HarborVpn.STATE).setPackage(ctx.getPackageName()));
    }
    static void before(Context ctx){direct.start(ctx.getApplicationContext(),null,false);}
    static void online(Context ctx,ProbeClient.Gate gate){
        channel=gate;
        schedule(ctx.getApplicationContext());
    }
    private static void schedule(Context ctx){
        if(timer!=null){timer.cancel(false);timer=null;}
        if(channel==null||proxy.job!=null||!RouteMonitor.enabled(ctx,AUTO))return;
        long wait=proxy.remaining(ctx);
        if(wait==0)proxy.start(ctx,channel,false);
        else timer=HarborVpn.work.schedule(()->schedule(ctx),wait,TimeUnit.MILLISECONDS);
    }
    static void pause(){
        channel=null;proxy.cancel();
        if(timer!=null){timer.cancel(false);timer=null;}
    }
    static void stop(){pause();direct.cancel();}
    static void settings(Context context){
        Context ctx=context.getApplicationContext();
        HarborVpn.work.execute(()->{
            if(!RouteMonitor.enabled(ctx,AUTO)){direct.cancel();proxy.cancel();}
            schedule(ctx);notifyUi(ctx);
        });
    }
    static void manual(Context context){
        Context ctx=context.getApplicationContext();
        HarborVpn.work.execute(()->{
            if(HarborVpn.busy||checking())return;
            if(!HarborVpn.connected)direct.start(ctx,null,true);
            else if(channel!=null&&!HarborVpn.locked)proxy.start(ctx,channel,true);
        });
    }
}
