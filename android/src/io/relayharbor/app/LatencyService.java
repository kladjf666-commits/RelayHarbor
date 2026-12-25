package io.relayharbor.app;

import android.app.Service;
import android.content.Intent;
import android.os.*;
import com.github.kr328.clash.core.bridge.Bridge;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.TimeUnit;

/** One bound request in :latency. Never prepares a VPN or touches the live core's home. */
public final class LatencyService extends Service {
    private final Object lock=new Object();
    private volatile boolean closed;
    private File config;

    @Override public IBinder onBind(Intent request){
        ResultReceiver reply=request.getParcelableExtra("reply");
        String group=request.getStringExtra("group");
        new Thread(()->{
            Bundle result=new Bundle();
            int status=-1;
            try{
                Profile p=Vault.load(this);
                Profile.require(p.id.equals(request.getStringExtra("id")),"订阅已切换");
                if(request.getBooleanExtra("search",false)){
                    search(request,p,HarborVpn.newCore(this,"latency"),result);
                    reply.send(1,result);return;
                }
                p.policies.clear();p.residential=false;
                Map<String,Object> cfg=p.parse();
                Profile.require(mapEmpty(cfg,"proxy-providers")&&mapEmpty(cfg,"rule-providers"),"远程提供器需连接后测速");
                Bridge core=HarborVpn.newCore(this,"latency");
                File dir=new File(getFilesDir(),"latency/check");
                dir.mkdirs();
                String payload=p.compile();
                synchronized(lock){
                    if(closed)return;
                    config=new File(dir,"config.yaml");
                    try(FileOutputStream out=new FileOutputStream(config)){
                        out.write(payload.getBytes(StandardCharsets.UTF_8));
                    }
                }
                HarborVpn.Loaded loaded=new HarborVpn.Loaded();
                core.nativeLoad(loaded,dir.getAbsolutePath());
                if(!loaded.ready.await(20,TimeUnit.SECONDS)){reply.send(0,result);return;}
                config.delete();
                if(!loaded.valid)throw new IOException();
                for(Map.Entry<String,String> choice:p.choices.entrySet())
                    core.nativePatchSelector(choice.getKey(),choice.getValue());
                HarborVpn.Loaded check=new HarborVpn.Loaded();
                core.nativeHealthCheck(check,group);
                if(!check.ready.await(40,TimeUnit.SECONDS))status=0;
                else if(check.valid){
                    Map<String,Integer> delays=HarborVpn.readDelays(core,group);
                    p.indexNodes();
                    List<String> names=p.preview.get(group);
                    int[] values=new int[names.size()];
                    for(int i=0;i<values.length;i++)values[i]=delays.getOrDefault(names.get(i),-1);
                    result.putIntArray("delays",values);status=1;
                }
            }catch(Exception|LinkageError ignored){
                status=-1;
            }finally{
                if(config!=null)config.delete();
            }
            reply.send(status,result);
        },"latency").start();
        return new Binder();
    }

    // Probe candidates in this disposable process. Never patch the live selector to test it.
    private void search(Intent req,Profile p,Bridge core,Bundle result)throws Exception{
        boolean other=req.getBooleanExtra("other",false);
        List<String> ids=other?new ArrayList<>(p.saved.keySet()):Collections.singletonList(p.id);
        for(String id:ids){
            if(closed)return;
            p.activate(id);
            p.policies.clear();p.residential=false;
            try{
                p.indexNodes();
                String group=p.homeGroup;
                if(group.isEmpty()||p.automatic.contains(group))continue;
                ProbeClient.Gate local=new ProbeClient.Gate();
                File dir=new File(getFilesDir(),"latency/candidates-"+id);
                dir.mkdirs();
                String text=p.plan(false,Collections.emptyMap(),local).payload;
                synchronized(lock){
                    if(closed)return;
                    config=new File(dir,"config.yaml");
                    try(FileOutputStream out=new FileOutputStream(config)){
                        out.write(text.getBytes(StandardCharsets.UTF_8));
                    }
                }
                HarborVpn.Loaded loaded=new HarborVpn.Loaded();
                core.nativeLoad(loaded,dir.getAbsolutePath());
                if(!loaded.ready.await(20,TimeUnit.SECONDS))throw new IOException();
                config.delete();
                if(!loaded.valid){if(!other)throw new IOException();continue;}
                org.json.JSONObject g=new org.json.JSONObject(core.nativeQueryGroup(group,"Default"));
                org.json.JSONArray nodes=g.getJSONArray("proxies");
                for(int i=0;i<nodes.length()&&!closed;i++){
                    org.json.JSONObject node=nodes.getJSONObject(i);
                    String name=node.getString("name");
                    if(!other&&name.equals(req.getStringExtra("skip")))continue;
                    if(p.preview.containsKey(name)||node.optBoolean("isGroup")||Profile.bypass(name)||Profile.bypass(node.optString("type"))||name.startsWith(Profile.TAG))continue;
                    if(!core.nativePatchSelector(group,name)||
                        !name.equals(new org.json.JSONObject(core.nativeQueryGroup(group,"Default")).optString("now")))throw new IOException();
                    ProbeClient.Result r=new ProbeClient.Job().health(local,ProbeClient.FRONT,
                        req.getStringExtra("first"),req.getStringExtra("second"));
                    if(r.healthy()){
                        result.putString("found",id);result.putString("group",group);
                        result.putString("node",name);result.putLong("snapshot",p.refreshed);
                        return;
                    }
                }
            }catch(Exception e){if(!other)throw e;}
            finally{if(config!=null)config.delete();}
        }
    }
    private static boolean mapEmpty(Map<String,Object> cfg,String section){
        return Profile.map(cfg.get(section)).isEmpty();
    }
    @Override public void onDestroy(){
        synchronized(lock){
            closed=true;
            if(config!=null)config.delete();
        }
        super.onDestroy();
        // Native health checks have no cancellation ABI. This private process owns no other component.
        android.os.Process.killProcess(android.os.Process.myPid());
    }
}
