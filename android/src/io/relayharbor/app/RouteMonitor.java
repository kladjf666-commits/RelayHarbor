package io.relayharbor.app;

import android.content.*;
import android.os.*;
import java.util.*;
import java.util.concurrent.*;
import org.json.*;

/** All session transitions run on HarborVpn.work. Only bounded socket work runs on the pool. */
final class RouteMonitor {
    static final ExecutorService io=Executors.newFixedThreadPool(4);
    static final String AUTO="speed",IP="ip",SWITCH="switch",CROSS="cross";
    static volatile RouteMonitor active;
    static volatile String first=ProbeClient.CF,second=ProbeClient.GOOGLE,lookup=ProbeClient.IP;
    static SharedPreferences prefs(Context ctx){return ctx.getSharedPreferences("controls",Context.MODE_PRIVATE);}
    static boolean enabled(Context ctx,String key){return prefs(ctx).getBoolean(key,key.equals(AUTO)||key.equals(IP)||key.equals(AppUpdates.AUTO));}
    static boolean compare(Context ctx){return enabled(ctx,IP)&&prefs(ctx).getBoolean("notice",false);}
    static final class Location {
        final String ip,country;
        final float lat,lon;
        Location(String body)throws Exception{
            JSONObject obj=new JSONObject(body);
            ip=obj.getString("ip");
            if(!ip.matches("[a-fA-F0-9.:]{3,45}"))throw new IllegalArgumentException();
            String region=obj.optString("country");
            country=region.matches("[A-Z]{2}")?region:"";
            String[] coordinates=obj.optString("loc").split(",");
            lat=coordinates.length==2?Float.parseFloat(coordinates[0]):Float.NaN;
            lon=coordinates.length==2?Float.parseFloat(coordinates[1]):Float.NaN;
        }
        boolean located(){return Math.abs(lat)<=90&&Math.abs(lon)<=180;}
    }
    final HarborVpn vpn;
    Watch watch=new Watch();
    volatile Location before,after;
    volatile int frontMs,homeMs;
    volatile String message="",report="";
    volatile boolean diagnosing,measuring,checkingIp;
    final java.util.concurrent.atomic.AtomicLong manual=new java.util.concurrent.atomic.AtomicLong();
    private long epoch;
    private final Set<ProbeClient.Job> jobs=Collections.newSetFromMap(new ConcurrentHashMap<>());
    private ScheduledFuture<?> scheduled,scanTimeout,observe,refresh;
    private ServiceConnection scan;
    private String group="",selected="";
    private ProbeClient.Gate gate;
    private boolean residence;
    private long frontUntil,homeUntil;
    private ProbeClient.Job diagnostics,measure,ipJob;
    RouteMonitor(HarborVpn service){vpn=service;}
    private static long now(){return SystemClock.elapsedRealtime();}
    private boolean valid(long id){return epoch==id&&active==this&&HarborVpn.connected&&!vpn.closing;}
    private ProbeClient.Job job(){ProbeClient.Job j=new ProbeClient.Job();jobs.add(j);return j;}
    private void finish(ProbeClient.Job j){jobs.remove(j);}
    void interrupt(){for(ProbeClient.Job j:jobs)j.cancel();}
    void stop(){
        epoch++;interrupt();stopScan();
        if(scheduled!=null)scheduled.cancel(false);
        if(observe!=null)observe.cancel(false);
        if(refresh!=null)refresh.cancel(false);
        measuring=diagnosing=checkingIp=false;
        frontMs=homeMs=0;frontUntil=homeUntil=0;report=message="";
    }
    void disconnect(){
        stop();before=after=null;gate=null;if(active==this)active=null;
        Journal.event(vpn,"VPN 断开 · 清除本次观测");
    }
    private Location query(ProbeClient.Job job,ProbeClient.Gate g){
        ProbeClient.Result r=job.send(g,g==null?"":ProbeClient.POLICY,lookup,true,3500);
        if(!job.stopped())Journal.probe(vpn,g==null?"连接前":"规则出口",r);
        try{return r.code==200?new Location(r.body):null;}catch(Exception ignored){return null;}
    }
    void beforeChange(boolean original){
        Location previous=after;
        stop();
        before=null;after=null;
        if(!compare(vpn)||vpn.closing)return;
        if(!original&&gate==null)return;
        ProbeClient.Job j=job();
        Future<Location> request=io.submit(()->query(j,original?null:gate));
        try{before=request.get(3500,TimeUnit.MILLISECONDS);}
        catch(Exception failure){j.cancel();request.cancel(true);}
        finally{finish(j);}
        if(before==null&&!original)before=previous;
    }
    void start(Profile p,String primary,ProbeClient.Gate channel){
        stop();active=this;gate=channel;group=primary;
        residence=p.residential&&!HarborVpn.locked;
        selected=current();
        if(!compare(vpn))before=after=null;
        watch.reset(now());
        Journal.event(vpn,"VPN 已应用 · "+(HarborVpn.locked?"仅住宅阻断":residence?p.global?"全局住宅":"规则住宅":"原订阅"));
        if(!HarborVpn.locked&&channel!=null){
            if(compare(vpn))queryAfter();
            if(enabled(vpn,AUTO))speed(false);
            if(enabled(vpn,SWITCH))schedule();
            long id=epoch;
            observe=HarborVpn.work.scheduleWithFixedDelay(()->{
                if(!valid(id))return;
                try{
                    if(!vpn.refreshSelection(group,selected))return;
                    before=after;after=null;
                    start(Vault.load(vpn),group,gate);vpn.notifyState();
                }catch(Exception|LinkageError ignored){}
            },8,8,TimeUnit.SECONDS);
        }
    }
    private String current(){
        JSONObject g=HarborVpn.groups.get(group);
        return g==null?"":g.optString("now");
    }
    void queryAfter(){
        if(!compare(vpn)||checkingIp||gate==null||HarborVpn.locked)return;
        checkingIp=true;
        final long id=epoch;
        ProbeClient.Gate channel=gate;
        ProbeClient.Job j=ipJob=job();
        io.execute(()->{
            Location result=query(j,channel);
            HarborVpn.work.execute(()->{
                finish(j);
                if(!valid(id)||ipJob!=j)return;
                checkingIp=false;
                if(!j.stopped())after=result;
                vpn.notifyState();
            });
        });
    }
    void speed(boolean force){
        if(measuring){
            if(force){
                measure.cancel();measuring=false;
                if(refresh!=null)refresh.cancel(false);
                if(enabled(vpn,AUTO))refresh=HarborVpn.work.schedule(()->speed(false),60,TimeUnit.SECONDS);
                vpn.notifyState();
            }
            return;
        }
        if(gate==null||HarborVpn.locked)return;
        boolean front=force||now()>=frontUntil,home=residence&&(force||now()>=homeUntil);
        if(!front&&!home)return;
        final long id=epoch;
        ProbeClient.Gate channel=gate;
        ProbeClient.Job j=measure=job();measuring=true;vpn.notifyState();
        io.execute(()->{
            ProbeClient.Result f=front?j.health(channel,ProbeClient.FRONT,first,second):null;
            ProbeClient.Result h=home&&!j.stopped()?j.health(channel,ProbeClient.HOME,first,second):null;
            HarborVpn.work.execute(()->{
                finish(j);
                if(!valid(id)||j!=measure||j.stopped())return;
                measuring=false;
                if(f!=null){frontMs=f.latency();frontUntil=now()+Watch.ttl(frontMs);Journal.probe(vpn,"前置",f);}
                if(h!=null){homeMs=h.latency();homeUntil=now()+Watch.ttl(homeMs);Journal.probe(vpn,"住宅全程",h);}
                if(refresh!=null)refresh.cancel(false);
                long next=residence?Math.min(frontUntil,homeUntil):frontUntil;
                if(enabled(vpn,AUTO))refresh=HarborVpn.work.schedule(()->speed(false),Math.max(1,next-now()+1),TimeUnit.MILLISECONDS);
                vpn.notifyState();
            });
        });
    }
    void diagnose(String url){
        if(gate==null||HarborVpn.locked)return;
        if(diagnosing){
            diagnostics.cancel();diagnosing=false;report="已取消";vpn.notifyState();return;
        }
        long id=epoch;
        ProbeClient.Job j=diagnostics=job();
        ProbeClient.Gate channel=gate;
        diagnosing=true;report="";vpn.notifyState();
        io.execute(()->{
            StringBuilder out=new StringBuilder();
            for(String site:url==null?ProbeClient.SITES:new String[]{url}){
                if(j.stopped())break;
                ProbeClient.Result result=j.send(channel,ProbeClient.POLICY,url==null?"https://"+site+"/":site,false,6500);
                if(j.stopped())break;
                Journal.probe(vpn,"诊断",result);
                out.append(result.host).append("  ").append(result.summary()).append('\n');
                String partial=out.toString().trim();
                HarborVpn.work.execute(()->{
                    if(valid(id)&&j==diagnostics&&!j.stopped()){report=partial;vpn.notifyState();}
                });
            }
            HarborVpn.work.execute(()->{
                finish(j);if(valid(id)&&j==diagnostics){diagnosing=false;vpn.notifyState();}
            });
        });
    }
    void settings(String key){
        if(active!=this||HarborVpn.locked)return;
        if(IP.equals(key)){
            if(compare(vpn))queryAfter();
            else{
                if(ipJob!=null)ipJob.cancel();
                ipJob=null;before=after=null;checkingIp=false;
            }
        }else if(AUTO.equals(key)){
            if(enabled(vpn,AUTO)){
                frontUntil=homeUntil=0;speed(false);
            }else{
                if(refresh!=null)refresh.cancel(false);
                if(measuring){measure.cancel();measuring=false;}
            }
        }else{
            manual.incrementAndGet();
            stopScan();message="";
            if(scheduled!=null)scheduled.cancel(false);
            watch.reset(now());schedule();
        }
        vpn.notifyState();
    }
    private void schedule(){
        if(scheduled!=null)scheduled.cancel(false);
        if(enabled(vpn,SWITCH))scheduled=HarborVpn.work.schedule(this::tick,Math.max(1,watch.delay(now())),TimeUnit.MILLISECONDS);
    }
    private void tick(){
        if(!valid(epoch)||!enabled(vpn,SWITCH)||HarborVpn.locked)return;
        JSONObject g=HarborVpn.groups.get(group);
        if(g==null||!vpn.switchable()){
            message="自动切换需要手动组中的具体节点";vpn.notifyState();watch.reset(now());schedule();return;
        }
        long id=epoch,token=manual.get();
        ProbeClient.Job j=job();
        ProbeClient.Gate channel=gate;
        io.execute(()->{
            ProbeClient.Result r=j.health(channel,ProbeClient.FRONT,first,second);
            HarborVpn.work.execute(()->{
                finish(j);
                if(!valid(id))return;
                if(j.stopped()||token!=manual.get()){watch.reset(now());schedule();return;}
                Journal.probe(vpn,"前置监测",r);
                if(r.reachable())message="";
                if(watch.front(enabled(vpn,SWITCH),r.reachable(),now())==Watch.Action.SEARCH)search(false,id,token);
                else schedule();
                vpn.notifyState();
            });
        });
    }
    private void stopScan(){
        if(scanTimeout!=null)scanTimeout.cancel(false);
        if(scan!=null){vpn.unbindService(scan);scan=null;}
    }
    private void keep(String line){
        message=line;Journal.event(vpn,line);watch.reset(now());schedule();vpn.notifyState();
    }
    private void search(boolean other,long id,long token){
        try{
            Profile p=Vault.load(vpn);
            final String expected=p.id;
            final long snapshot=p.refreshed;
            ServiceConnection conn=new ServiceConnection(){
                public void onServiceConnected(ComponentName n,IBinder b){}
                public void onServiceDisconnected(ComponentName n){
                    HarborVpn.work.execute(()->{if(scan==this){stopScan();keep("检查进程退出，保留原线路");}});
                }
            };
            ResultReceiver reply=new ResultReceiver(null){
                protected void onReceiveResult(int status,Bundle data){
                    HarborVpn.work.execute(()->{
                        if(scan!=conn||!valid(id))return;
                        stopScan();
                        if(status!=1||token!=manual.get()||!enabled(vpn,SWITCH)||other&&!enabled(vpn,CROSS)){
                            keep("检查中断，保留原线路");return;
                        }
                        try{
                            Profile next=Vault.load(vpn);
                            if(!expected.equals(next.id)||snapshot!=next.refreshed||!selected.equals(current())){
                                keep("线路已变化，丢弃旧结果");return;
                            }
                            if(!data.containsKey("found")){
                                if(other){keep("没有可用的备用订阅，保留原线路");return;}
                                Watch.Action action=watch.exhausted(enabled(vpn,CROSS),now());
                                if(action==Watch.Action.OTHER)HarborVpn.work.schedule(()->{
                                    if(valid(id)&&manual.get()==token&&enabled(vpn,SWITCH)&&enabled(vpn,CROSS))search(true,id,token);
                                    else if(valid(id))keep("切换已取消");
                                },500,TimeUnit.MILLISECONDS);
                                else if(action==Watch.Action.KEEP)keep("当前订阅无可用节点，保留原线路");
                                else{message="本轮无可用节点，15 秒后复核";schedule();vpn.notifyState();}
                                return;
                            }
                            next.activate(data.getString("found"));
                            if(next.refreshed!=data.getLong("snapshot")){keep("订阅已刷新，丢弃旧结果");return;}
                            next.homeGroup=data.getString("group");
                            next.choices.put(next.homeGroup,data.getString("node"));
                            HarborVpn.saveChecked(vpn,next,()->manual.get()==token&&enabled(vpn,SWITCH)&&(!other||enabled(vpn,CROSS)));
                            watch.switched(now());schedule();
                            message=other?"已切换至可用备用订阅":"已切换至可用节点";
                            Journal.event(vpn,message);
                            vpn.sendBroadcast(new Intent(HarborVpn.CHANGED).setPackage(vpn.getPackageName()));
                        }catch(Exception|LinkageError ignored){keep("自动切换未完成，请检查原线路");}
                    });
                }
            };
            Intent req=new Intent(vpn,LatencyService.class).putExtra("id",p.id).putExtra("reply",reply)
                .putExtra("search",true).putExtra("other",other).putExtra("skip",selected)
                .putExtra("first",first).putExtra("second",second);
            if(!vpn.bindService(req,conn,Context.BIND_AUTO_CREATE))throw new IllegalStateException();
            scan=conn;message=other?"正在验证备用订阅":"正在验证备用节点";vpn.notifyState();
            scanTimeout=HarborVpn.work.schedule(()->{if(scan==conn){stopScan();keep("验证超时，保留原线路");}},120,TimeUnit.SECONDS);
        }catch(Exception ignored){keep("无法检查备用节点，保留原线路");}
    }
}
