package io.relayharbor.app;


import android.app.*;
import android.content.*;
import android.content.pm.ApplicationInfo;
import android.net.*;
import android.os.*;
import com.github.kr328.clash.core.bridge.Bridge;
import com.github.kr328.clash.core.bridge.TunInterface;
import kotlinx.coroutines.CompletableDeferred;
import java.io.*;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.*;
import org.json.*;

public final class HarborVpn extends VpnService implements TunInterface {
    static final String STATE="io.relayharbor.app.STATE";
    static final String CHANGED=STATE+".PROFILE";
    static final String STOP="io.relayharbor.app.STOP";
    static final ScheduledExecutorService work=Executors.newSingleThreadScheduledExecutor();
    static volatile boolean connected,busy,locked,uncertain,onlyTunnel;
    static volatile String issue="";
    static volatile Map<String,JSONObject> groups=Collections.emptyMap();
    static volatile String testing="";
    static volatile Set<String> measured=Collections.emptySet();
    private static long checkId;
    private static Bridge core;
    static volatile ProbeClient.Gate gate;
    static long traffic(boolean total){
        if(!connected||core==null)return 0;
        return total?core.nativeQueryTrafficTotal():core.nativeQueryTrafficNow();
    }
    private static final String CHANNEL="harbor";
    private static final int ID=101;
    private static volatile HarborVpn active;
    volatile boolean closing;
    final RouteMonitor routes=new RouteMonitor(this);
    private boolean attached;
    private ParcelFileDescriptor route;
    private boolean isolated;
    private String front="";
    private boolean frontGroup;
    private ScheduledFuture<?> monitor;
    private ConnectivityManager networks;
    private final ConnectivityManager.NetworkCallback observer=new ConnectivityManager.NetworkCallback(){
        @Override public void onLinkPropertiesChanged(Network n,LinkProperties lp){
            work.execute(()->{if(active==HarborVpn.this && !closing && core!=null)updateDns(lp);});
        }
    };

    @Override public void onCreate(){
        super.onCreate();
        networks=getSystemService(ConnectivityManager.class);
        getSystemService(NotificationManager.class).createNotificationChannel(
            new NotificationChannel(CHANNEL,"VPN 连接",NotificationManager.IMPORTANCE_LOW));
        networks.registerDefaultNetworkCallback(observer);
    }
    private PendingIntent open(){
        return PendingIntent.getActivity(this,0,new Intent(this,MainActivity.class),PendingIntent.FLAG_IMMUTABLE);
    }
    private Notification notification(String line){
        PendingIntent stop=PendingIntent.getService(this,1,new Intent(this,HarborVpn.class).setAction(STOP),PendingIntent.FLAG_IMMUTABLE);
        return new Notification.Builder(this,CHANNEL).setSmallIcon(R.drawable.status)
            .setContentTitle("RelayHarbor").setContentText(line).setContentIntent(open())
            .setOnlyAlertOnce(true).setOngoing(true)
            .addAction(new Notification.Action.Builder(null,"断开 VPN",stop).build()).build();
    }
    void notifyState(){
        sendBroadcast(new Intent(STATE).setPackage(getPackageName()));
    }
    @Override public int onStartCommand(Intent i,int flags,int id){
        if(i==null||STOP.equals(i.getAction())){shutdown();return START_NOT_STICKY;}
        if(active!=null||closing)return START_NOT_STICKY;
        active=this;busy=true;issue="";locked=uncertain=onlyTunnel=false;
        startForeground(ID,notification("正在载入订阅"));
        notifyState();
        work.execute(()->{
            Profile p=null;
            try{
                resetChecks();p=Vault.load(this);
                AppUpdates.before(this);
                if(p.hasOnly())isolate(p);
                routes.beforeChange(true);
                if(closing)return;
                apply(p);
                if(closing)return;
                attach();
                connected=true;
                status(p);
            }catch(Throwable error){
                issue=message(error);Journal.event(this,"内核或配置启动失败");
                if(!closing && route!=null && p!=null && p.hasOnly()){
                    connected=true;
                    locked=true;
                    status(p);
                }else shutdown();
            }finally{
                if(!closing){busy=false;notifyState();}
            }
        });
        return START_NOT_STICKY;
    }
    boolean refreshSelection(String group,String selected)throws Exception{
        if(group.isEmpty())return false;
        String raw=core.nativeQueryGroup(group,"Default");
        if(raw==null||!raw.startsWith("{")||selected.equals(new JSONObject(raw).optString("now")))return false;
        queryGroups();return true;
    }
    private void status(Profile p){
        routes.start(p,front,gate);
        if(!locked&&!closing)AppUpdates.online(this,gate);
        if(monitor!=null)monitor.cancel(false);
        if(!locked && p.residential && p.hasOnly() && frontGroup)
            monitor=work.scheduleWithFixedDelay(()->checkFront(p),2,2,TimeUnit.SECONDS);
        String line=uncertain?"无法确认保护 · 请暂停仅住宅应用":locked?"仅住宅应用已阻断 · 请检查前置节点":p.residential?"住宅已开启 · "+(p.global?"全局模式":"规则模式"):"住宅已关闭 · 原订阅分流";
        getSystemService(NotificationManager.class).notify(ID,notification(line));
    }
    static String message(Throwable e){
        if(e instanceof Profile.Problem)return e.getMessage();
        if(e instanceof LinkageError)return "内核加载失败，请核对手机处理器版本";
        if(e instanceof org.yaml.snakeyaml.error.YAMLException)return "订阅格式有误，请导入 Clash Meta YAML";
        if(e instanceof IOException)return "文件或网络读取失败，请检查地址与网络";
        return "未能应用配置，请检查订阅、节点和 VPN 授权";
    }
    private void init()throws Exception{
        if(core!=null)return;
        core=newCore(this,"clash");
    }
    static Bridge newCore(Context ctx,String folder)throws Exception{
        File home=new File(ctx.getFilesDir(),folder);
        home.mkdirs();
        for(String name:new String[]{"geoip.metadb","geosite.dat","ASN.mmdb"}){
            File dst=new File(home,name);
            if(dst.isFile())continue;
            File tmp=new File(home,name+".tmp");
            try(InputStream in=ctx.getAssets().open(name);OutputStream out=new FileOutputStream(tmp)){
                byte[] b=new byte[65536];int n;
                while((n=in.read(b))!=-1)out.write(b,0,n);
            }
            if(!tmp.renameTo(dst))throw new IOException();
        }
        Bridge b=new Bridge();
        b.nativeInit(home.getAbsolutePath(),AppUpdates.version(ctx),Build.VERSION.SDK_INT);
        return b;
    }
    private void updateDns(LinkProperties lp){
        if(lp==null)return;
        List<String> dns=new ArrayList<>();
        for(java.net.InetAddress ip:lp.getDnsServers())dns.add(ip.getHostAddress());
        core.nativeNotifyDnsChanged(String.join(",",dns));
    }
    private Map<String,Integer> updatePackages(Profile p){
        Map<Integer,String> ids=new LinkedHashMap<>();
        Map<String,Integer> uids=new HashMap<>();
        for(ApplicationInfo a:getPackageManager().getInstalledApplications(0)){
            uids.put(a.packageName,a.uid);
            String old=ids.get(a.uid);
            if(old==null||(!"only".equals(p.policies.get(old))&&p.policies.containsKey(a.packageName)))
                ids.put(a.uid,a.packageName);
        }
        StringBuilder text=new StringBuilder();
        for(Map.Entry<Integer,String> e:ids.entrySet())text.append(e.getKey()).append(':').append(e.getValue()).append(',');
        core.nativeNotifyInstalledAppChanged(text.toString());
        return uids;
    }
    static final class Loaded implements CompletableDeferred {
        final CountDownLatch ready=new CountDownLatch(1);
        volatile boolean valid;
        public boolean complete(Object value){valid=true;ready.countDown();return true;}
        public boolean completeExceptionally(Throwable error){ready.countDown();return true;}
    }
    private void apply(Profile p)throws Exception{
        init();
        boolean ok=load(p,false);
        if(p.residential&&(!ok||!fixedFront()||!safeFront(false))){
            Profile.require(p.hasOnly(),"住宅需要手动策略组中的具体代理节点，请返回首页选择");
            load(p,true);
            locked=true;
        }else locked=false;
    }
    private boolean load(Profile p,boolean deny)throws Exception{
        resetChecks();
        ProbeClient.Gate local=new ProbeClient.Gate();
        Profile.Plan plan=p.plan(deny,updatePackages(p),local);
        updateDns(networks.getLinkProperties(networks.getActiveNetwork()));
        File dir=new File(getFilesDir(),p.id.equals("original")?"clash/session":"clash/session-"+p.id);
        dir.mkdirs();
        File cfg=new File(dir,"config.yaml");
        try{
            try(FileOutputStream out=new FileOutputStream(cfg)){
                out.write(plan.payload.getBytes(StandardCharsets.UTF_8));
            }
            Loaded result=new Loaded();
            core.nativeLoad(result,dir.getAbsolutePath());
            result.ready.await();
            Profile.require(result.valid,"内核拒绝了配置，请检查节点、规则或远程提供器");
        }finally{cfg.delete();}
        boolean applied=true;
        for(Map.Entry<String,String> choice:p.choices.entrySet())
            applied &= core.nativePatchSelector(choice.getKey(),choice.getValue());
        queryGroups();
        for(Map.Entry<String,String> choice:p.choices.entrySet()){
            JSONObject selected=groups.get(choice.getKey());
            if(selected!=null&&!choice.getValue().equals(selected.optString("now")))applied=false;
        }
        gate=local;
        front=plan.front;frontGroup=plan.group;
        return applied;
    }
    private boolean fixedFront(){
        JSONObject g=groups.get(front);
        if(g==null||!g.optBoolean("manual")||groups.containsKey(g.optString("now")))return false;
        JSONArray nodes=g.optJSONArray("proxies");
        if(nodes!=null)for(int i=0;i<nodes.length();i++){
            JSONObject node=nodes.optJSONObject(i);
            if(node!=null&&g.optString("now").equals(node.optString("name")))return !node.optBoolean("isGroup");
        }
        return false;
    }
    private boolean safeFront(boolean refresh)throws JSONException{
        String name=front;
        boolean group=frontGroup;
        Set<String> visited=new HashSet<>();
        while(group){
            if(!visited.add(name))return false;
            JSONObject g=groups.get(name);
            if(g==null)return false;
            if(refresh){
                String raw=core.nativeQueryGroup(name,"Default");
                if(raw==null||!raw.startsWith("{"))return false;
                g=new JSONObject(raw);
            }
            name=g.optString("now");
            JSONArray nodes=g.optJSONArray("proxies");
            JSONObject selected=null;
            if(nodes!=null)for(int i=0;i<nodes.length();i++){
                JSONObject n=nodes.optJSONObject(i);
                if(n!=null&&name.equals(n.optString("name"))){selected=n;break;}
            }
            if(selected==null||Profile.bypass(name)||Profile.bypass(selected.optString("type")))return false;
            group=selected.optBoolean("isGroup")||groups.containsKey(name);
        }
        return !name.isEmpty()&&!name.startsWith(Profile.TAG)&&!Profile.bypass(name);
    }
    boolean switchable(){
        try{return fixedFront()&&safeFront(false);}
        catch(JSONException e){return false;}
    }
    private void checkFront(Profile p){
        if(closing||!connected||locked||active!=this)return;
        try{
            if(safeFront(true))return;
        }catch(Exception | LinkageError ignored){}
        try{
            pauseTun();
            load(p,true);
            attach();
        }catch(Exception | LinkageError failure){emergency(p);}
        locked=true;
        status(p);
        notifyState();
    }
    private static void queryGroups()throws Exception{
        Map<String,JSONObject> current=new LinkedHashMap<>();
        Set<String> manual=new HashSet<>();
        String selectors=core.nativeQueryGroupNames(true);
        if(selectors!=null&&selectors.startsWith("[")){
            JSONArray keys=new JSONArray(selectors);
            for(int i=0;i<keys.length();i++)manual.add(keys.getString(i));
        }
        String raw=core.nativeQueryGroupNames(false);
        if(raw!=null && !raw.equals("null")){
            JSONArray keys=new JSONArray(raw);
            for(int i=0;i<keys.length();i++){
                String name=keys.getString(i);
                String detail=core.nativeQueryGroup(name,"Default");
                if(detail!=null&&detail.startsWith("{"))current.put(name,new JSONObject(detail).put("manual",manual.contains(name)));
            }
        }
        groups=Collections.unmodifiableMap(current);
    }
    private static Runnable release;
    private static ScheduledFuture<?> deadline;
    static volatile Map<String,Map<String,Integer>> results=Collections.emptyMap();
    static final int FAILED=-1,TIMEOUT=-2;
    private static final Watch.Cache expires=new Watch.Cache();
    static int cached(String group,String name){
        if(!expires.fresh(group+"\n"+name,SystemClock.elapsedRealtime()))return 0;
        return results.getOrDefault(group,Collections.emptyMap()).getOrDefault(name,0);
    }
    static void cancelCheck(){
        ++checkId;testing="";
        if(deadline!=null){deadline.cancel(false);deadline=null;}
        if(release!=null){release.run();release=null;}
    }
    static void resetChecks(){
        cancelCheck();expires.clear();measured=Collections.emptySet();results=Collections.emptyMap();
    }
    static void checkGroup(Context context,Profile p,String name){checkGroup(context,p,name,false);}
    static void checkGroup(Context context,Profile p,String name,boolean automatic){
        Context ctx=context.getApplicationContext();
        work.execute(()->{
            if(automatic&&(!testing.isEmpty()||!RouteMonitor.enabled(ctx,RouteMonitor.AUTO)))return;
            if(name.equals(testing)){
                cancelCheck();broadcast(ctx);return;
            }
            if(!testing.isEmpty()||busy)return;
            long id=++checkId;
            testing=name;issue="";broadcast(ctx);
            boolean live=connected;
            deadline=work.schedule(()->finishCheck(ctx,id,name,live,0,null),live?45:65,TimeUnit.SECONDS);
            try{
                if(!live){
                    if(active!=null||p.providers){issue="含提供器的订阅请连接后测速";cancelCheck();broadcast(ctx);return;}
                    ResultReceiver reply=new ResultReceiver(null){
                        protected void onReceiveResult(int status,Bundle data){
                            work.execute(()->finishCheck(ctx,id,name,false,status,data.getIntArray("delays")));
                        }
                    };
                    ServiceConnection conn=new ServiceConnection(){
                        public void onServiceConnected(ComponentName n,IBinder service){}
                        public void onServiceDisconnected(ComponentName n){
                            work.execute(()->finishCheck(ctx,id,name,false,-1,null));
                        }
                    };
                    Intent request=new Intent(ctx,LatencyService.class).putExtra("reply",reply)
                        .putExtra("group",name).putExtra("id",p.id);
                    if(!ctx.bindService(request,conn,Context.BIND_AUTO_CREATE))throw new IllegalStateException();
                    release=()->ctx.unbindService(conn);
                    return;
                }
                if(active==null||active.closing||!groups.containsKey(name))throw new IllegalStateException();
                core.nativeHealthCheck(new CompletableDeferred(){
                    public boolean complete(Object unused){
                        work.execute(()->finishCheck(ctx,id,name,true,1,null));return true;
                    }
                    public boolean completeExceptionally(Throwable error){
                        work.execute(()->finishCheck(ctx,id,name,true,-1,null));return true;
                    }
                },name);
            }catch(RuntimeException|LinkageError e){finishCheck(ctx,id,name,live,-1,null);}
        });
    }
    private static void broadcast(Context ctx){
        ctx.sendBroadcast(new Intent(STATE).setPackage(ctx.getPackageName()));
    }
    // CMFA picks the first URL in a Go map. Multiple test URLs can give different
    // snapshots for the same completed check. Read the group again without sending traffic.
    static Map<String,Integer> readDelays(Bridge bridge,String group)throws JSONException{
        Map<String,Integer> values=new HashMap<>();
        for(int sample=0;sample<6;sample++){
            JSONArray nodes=new JSONObject(bridge.nativeQueryGroup(group,"Default")).getJSONArray("proxies");
            boolean missing=false;
            for(int i=0;i<nodes.length();i++){
                JSONObject n=nodes.getJSONObject(i);
                String name=n.getString("name");
                int ms=n.optInt("delay",FAILED);
                if(ms>0&&ms<65535)values.put(name,ms);
                else if(!values.containsKey(name))missing=true;
            }
            if(!missing||nodes.length()>512)break;
        }
        return values;
    }
    private static void finishCheck(Context ctx,long id,String group,boolean live,int status,int[] values){
        if(id!=checkId||testing.isEmpty())return;
        cancelCheck();
        if(live!=connected||live&&(active==null||active.closing))return;
        try{
            Map<String,Integer> delays=new HashMap<>();
            if(live){
                if(status>0){queryGroups();delays.putAll(readDelays(core,group));}
                JSONArray nodes=groups.get(group).getJSONArray("proxies");
                for(int i=0;i<nodes.length();i++){
                    JSONObject n=nodes.getJSONObject(i);
                    delays.putIfAbsent(n.getString("name"),status==0?TIMEOUT:FAILED);
                }
            }else{
                Profile p=Vault.load(ctx);p.indexNodes();
                List<String> names=p.preview.get(group);
                for(int i=0;i<names.size();i++)
                    delays.put(names.get(i),status>0?values[i]:status==0?TIMEOUT:FAILED);
            }
            Map<String,Map<String,Integer>> updated=new HashMap<>(results);
            updated.put(group,delays);results=updated;measured=updated.keySet();
            for(Map.Entry<String,Integer> e:delays.entrySet())
                expires.put(group+"\n"+e.getKey(),e.getValue(),SystemClock.elapsedRealtime());
            if(status<0)issue="测速未完成，请检查节点配置或网络";
            if(status==0)issue="分组测速超时，请重试";
        }catch(Exception e){issue="无法读取节点延迟，请重试";}
        broadcast(ctx);
    }
    private Builder builder(){
        return new Builder().setSession("RelayHarbor").setConfigureIntent(open())
            .setMtu(9000).setBlocking(false).setMetered(false)
            .addAddress("172.19.0.1",30).addAddress("fdfe:dcba:9876::1",126)
            .addDnsServer("172.19.0.2").addDnsServer("fdfe:dcba:9876::2")
            .addRoute("0.0.0.0",0).addRoute("::",0);
    }
    // Keep the service's descriptor alive while the native adapter is replaced.
    private void pauseTun(){
        AppUpdates.pause();
        if(attached){core.nativeStopTun();attached=false;}
    }
    private void establish(Builder b,boolean only)throws Exception{
        Profile.require(!closing,"VPN 正在断开");
        ParcelFileDescriptor next=b.establish();
        Profile.require(next!=null,"系统 VPN 授权已失效，请重新连接");
        ParcelFileDescriptor previous=route;
        route=next;isolated=only;onlyTunnel=only;
        if(previous!=null)previous.close();
    }
    private void isolate(Profile p)throws Exception{
        Builder b=builder();
        int count=0;
        for(Map.Entry<String,String> e:p.policies.entrySet()){
            if(!"only".equals(e.getValue())||getPackageName().equals(e.getKey()))continue;
            try{b.addAllowedApplication(e.getKey());count++;}
            catch(android.content.pm.PackageManager.NameNotFoundException ignored){}
        }
        // An empty allowed list captures the entire phone.
        if(count>0)establish(b,true);
    }
    private void emergency(Profile p){
        locked=true;
        try{pauseTun();isolate(p);uncertain=!isolated;}
        catch(Exception | LinkageError e){uncertain=true;issue="无法重建应用保护，请暂停使用仅住宅应用";}
    }
    private void attach()throws Exception{
        Profile.require(!closing,"VPN 正在断开");
        pauseTun();
        if(route==null||isolated)establish(builder().addDisallowedApplication(getPackageName()),false);
        core.nativeStartTun(route.dup().detachFd(),"gvisor","172.19.0.1/30,fdfe:dcba:9876::1/126",
            "172.19.0.2,fdfe:dcba:9876::2","0.0.0.0,::",this);
        attached=true;uncertain=false;
    }
    @Override public void markSocket(int fd){protect(fd);}
    private static InetSocketAddress socket(String value){
        int i=value.lastIndexOf(':');
        String host=value.substring(0,i);
        if(host.startsWith("["))host=host.substring(1,host.length()-1);
        return new InetSocketAddress(host,Integer.parseInt(value.substring(i+1)));
    }
    @Override public int querySocketUid(int protocol,String source,String target){
        try{return networks.getConnectionOwnerUid(protocol,socket(source),socket(target));}
        catch(RuntimeException e){return -1;}
    }

    // Run all modifications on the same worker as startup and teardown.
    private void restore(Profile old){
        if(closing)return;
        try{pauseTun();apply(old);attach();}
        catch(Exception | LinkageError rollback){
            if(!old.hasOnly()){shutdown();return;}
            emergency(old);
        }
        status(old);notifyState();
    }
    static void save(Context ctx,Profile p)throws Exception{
        saveChecked(ctx,p,null);
    }
    static void saveChecked(Context ctx,Profile p,java.util.function.BooleanSupplier automatic)throws Exception{
        HarborVpn vpn=active;
        if(vpn==null||!connected){Vault.save(ctx,p);resetChecks();return;}
        Profile.require(!vpn.closing,"请等待 VPN 断开");
        Profile old=Vault.load(ctx);
        try{
            vpn.routes.beforeChange(false);
            vpn.pauseTun();
            vpn.apply(p);
            if(p.residential&&!p.home.sameConnection(old.home))
                Profile.require(!locked,"未确认住宅前置节点，已保留原配置");
            if(automatic!=null){
                JSONObject g=groups.get(p.homeGroup);
                Profile.require(automatic.getAsBoolean()&&!locked&&vpn.fixedFront()&&vpn.safeFront(false)
                    &&g!=null&&g.optString("now").equals(p.choices.get(p.homeGroup)),"自动切换未确认");
            }
            Profile.require(!vpn.closing,"VPN 已中断，已保留原配置");
            vpn.attach();
            Vault.save(ctx,p);
        }catch(Exception | LinkageError failure){
            Journal.event(ctx,"内核切换失败 · 尝试恢复原配置");
            vpn.restore(old);
            throw failure;
        }
        vpn.status(p);
    }
    static void select(Context ctx,Profile p,String group,String target)throws Exception{
        cancelCheck();p.homeGroup=group;p.choices.put(group,target);
        if(connected){
            HarborVpn vpn=active;
            Profile.require(vpn!=null&&!vpn.closing,"请等待 VPN 断开");
            if(locked||!group.equals(vpn.front)){save(ctx,p);return;}
            Profile old=Vault.load(ctx);
            try{
                vpn.routes.beforeChange(false);
                vpn.pauseTun();
                Profile.require(core.nativePatchSelector(group,target),"切换失败，请刷新节点");
                queryGroups();
                Profile.require(groups.containsKey(group)&&target.equals(groups.get(group).optString("now")),
                    "未能确认节点，请刷新后重试");
                if(p.residential&&(!vpn.fixedFront()||!vpn.safeFront(false))){
                    Profile.require(p.hasOnly(),"住宅开启时请选择具体代理节点");
                    vpn.load(p,true);locked=true;
                }
                vpn.attach();
                Vault.save(ctx,p);
            }catch(Exception | LinkageError failure){
                Journal.event(ctx,"内核切换失败 · 尝试恢复原配置");
                vpn.restore(old);
                throw failure;
            }
            vpn.status(p);
            return;
        }
        Vault.save(ctx,p);
    }
    private synchronized void shutdown(){
        if(closing)return;
        closing=true;routes.interrupt();busy=true;notifyState();
        work.execute(()->{
            if(active==this){
                AppUpdates.stop();routes.disconnect();resetChecks();
                if(monitor!=null)monitor.cancel(false);
                pauseTun();
                if(route!=null)try{route.close();}catch(IOException ignored){}
                route=null;locked=uncertain=onlyTunnel=false;
                if(core!=null)core.nativeReset();
                gate=null;connected=false;groups=Collections.emptyMap();
                active=null;
            }
            busy=false;
            stopForeground(STOP_FOREGROUND_REMOVE);stopSelf();notifyState();
        });
    }
    @Override public void onRevoke(){shutdown();}
    @Override public void onDestroy(){
        networks.unregisterNetworkCallback(observer);
        shutdown();
        super.onDestroy();
    }
}
