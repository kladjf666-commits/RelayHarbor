package io.relayharbor.app;

import android.app.*;
import android.content.*;
import android.net.*;
import android.os.*;
import java.util.*;
import java.util.concurrent.*;
import java.io.*;

/** Signed instrumentation for a disposable emulator with Alpha.yaml and Beta.yaml already imported. */
public final class DeviceTest extends Instrumentation {
    private String phase,publicCert;
    private Context ctx;
    private MainActivity ui;
    private Bundle result=new Bundle();
    private static final String PROBE="io.relayharbor.probe";
    @Override public void onCreate(Bundle args){publicCert=args.getString("cert");phase=args.getString("phase");start();}
    void expect(boolean ok,String message){if(!ok)throw new AssertionError(message);}
    void step(String s){result.putString("report",result.getString("report","")+" "+s);}
    void waitWork()throws Exception{
        HarborVpn.work.submit(()->{}).get(45,TimeUnit.SECONDS);
        waitForIdleSync();
    }
    void act(Runnable r)throws Exception{runOnMainSync(r);waitWork();}
    void execute()throws Exception{
        Profile p=Vault.load(ctx);
        expect(android.os.Build.MODEL.toLowerCase(Locale.ROOT).contains("sdk")||android.os.Build.FINGERPRINT.contains("generic"),"disposable emulator required");
        expect(p.saved.size()>=1&&"Alpha".equals(p.name),"missing fixture profiles");
        Subscription b=p.saved.values().iterator().next();
        if(phase.equals("seed")){
            expect("Alpha".equals(p.name)&&"Beta".equals(b.name)&&"TestBackup".equals(p.choices.get("Select")),"baseline");
            b.choices.put("Select","TestFront");
            // The seed phase runs against the old APK, before the homeGroup field existed.
            java.lang.reflect.Field oldFront=Subscription.class.getDeclaredField("front");
            oldFront.setAccessible(true);
            oldFront.set(b,"TestFront");oldFront.set(p,"TestOffline");
            p.host="10.0.2.2";p.port="39192";p.protocol="HTTP";
            p.policies.put(PROBE,"original");Vault.save(ctx,p);step("0.2 seeded");return;
        }
        ui=(MainActivity)startActivitySync(new Intent(ctx,MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        waitWork();
        expect(ui.p!=null,"activity load");
        if(phase.equals("upgrade")||phase.equals("retest")){
            expect(p.manualName&&"TestBackup".equals(p.choices.get("Select"))&&"TestFront".equals(b.choices.get("Select"))
                &&"Select".equals(ui.p.homeGroup)&&"39192".equals(p.port)&&"original".equals(p.policies.get(PROBE)),"migration");
            for(Subscription item:Arrays.asList(p,b)){
                try(InputStream in=ctx.getContentResolver().openInputStream(Uri.parse(item.document))){expect(in.read()>=0,"document");}
            }
            act(()->ui.importProfile("",Uri.parse(b.document),"",""));
            expect(ui.error.isEmpty()&&ui.p.id.equals(p.id)&&ui.p.saved.size()==1&&ui.p.get(b.id).refreshed>b.refreshed,"duplicate");
            step("migration+SAF+dedup");
            if(phase.equals("upgrade"))expect(android.net.VpnService.prepare(ctx)!=null,"already authorized");
            check(false);
            expect(!HarborVpn.connected,"unexpected VPN");
            if(phase.equals("upgrade")){expect(android.net.VpnService.prepare(ctx)!=null,"unexpected authorization");step("no authorization");}
            return;
        }

        if(phase.equals("web")){
            p.saved.values().removeIf(sub->sub.url.startsWith("https://10.0.2.2:39200/"));
            Vault.save(ctx,p);
            java.security.KeyStore ks=java.security.KeyStore.getInstance(java.security.KeyStore.getDefaultType());
            ks.load(null,null);
            ks.setCertificateEntry("fixture",java.security.cert.CertificateFactory.getInstance("X.509")
                .generateCertificate(new ByteArrayInputStream(Base64.getDecoder().decode(publicCert))));
            javax.net.ssl.TrustManagerFactory tm=javax.net.ssl.TrustManagerFactory.getInstance(javax.net.ssl.TrustManagerFactory.getDefaultAlgorithm());
            tm.init(ks);
            javax.net.ssl.SSLContext tls=javax.net.ssl.SSLContext.getInstance("TLS");
            tls.init(null,tm.getTrustManagers(),null);
            javax.net.ssl.HttpsURLConnection.setDefaultSSLSocketFactory(tls.getSocketFactory());
            String address="https://10.0.2.2:39200/";
            try{
                int count=p.saved.size();
                act(()->ui.importProfile(address+"valid",null,"",""));
                expect(ui.error.isEmpty()&&ui.p.saved.size()==count+1&&ui.p.id.equals(p.id),"HTTPS "+ui.error);
                String key=ui.p.findSource(address+"valid","");
                Subscription sub=ui.p.get(key);
                expect("测试线路".equals(sub.name)&&sub.usage.used()==30&&sub.usage.expires==1893456000000L,"headers");
                sub.manualName=true;sub.name="Manual";Vault.save(ctx,ui.p);
                act(()->ui.importProfile(address+"valid",null,"","ignored"));
                expect(ui.p.saved.size()==count+1&&ui.p.get(key).name.equals("Manual"),"manual name");
                step("HTTPS+title+usage+dedup");
                act(()->ui.importProfile(address+"fallback",null,"",""));
                expect(ui.error.isEmpty(),"fallback "+ui.error);
                expect(ui.p.get(ui.p.findSource(address+"fallback","")).name.equals("Lab Nodes"),"filename");
                for(String path:new String[]{"empty","invalid","html","big"}){
                    act(()->ui.importProfile(address+path,null,key,""));
                    expect(!ui.error.isEmpty()&&Vault.load(ctx).get(key).url.equals(address+"valid"),"rollback "+path);
                    String reason=path.equals("big")?"6 MB":path.equals("html")?"网页":path.equals("invalid")?"第 1 行":"为空";
                    expect(ui.error.contains(reason),"reason "+path+" "+ui.error);
                    step(path+"="+ui.error);
                }
                act(()->ui.importProfile(address+"links",null,key,""));
                expect(ui.error.isEmpty()&&ui.p.get(key).yaml.contains("hysteria2"),"links");
                step("links+filename");
            }finally{Vault.save(ctx,p);}
            return;
        }
        if(phase.equals("cancel")){
            HarborVpn.checkGroup(ctx,ui.p,"Select");
            HarborVpn.work.execute(HarborVpn::cancelCheck);waitWork();
            act(()->ui.switchSource(b.id));
            Thread.sleep(1000);waitWork();
            expect(ui.p.id.equals(b.id)&&HarborVpn.testing.isEmpty()&&HarborVpn.results.isEmpty(),"cancel");
            act(()->ui.switchSource(p.id));step("cancel+switch");
            return;
        }
        if(phase.equals("lost")){
            ctx.getContentResolver().releasePersistableUriPermission(Uri.parse(b.document),Intent.FLAG_GRANT_READ_URI_PERMISSION);
            act(()->ui.refreshSubscription(b));
            expect(!ui.error.isEmpty()&&Vault.load(ctx).get(b.id).yaml.equals(b.yaml),"permission rollback");
            step("revoked file grant");
            return;
        }
        expect(phase.equals("live")||phase.equals("interrupt")||phase.equals("primary"),"unknown phase");
        act(()->ui.startVpn());
        Thread.sleep(1200);waitWork();
        expect(HarborVpn.connected,"connect "+HarborVpn.issue);
        if(phase.equals("interrupt")){
            // Queue a real switch, then stop the service before the queued change can commit.
            CountDownLatch gate=new CountDownLatch(1),closing=new CountDownLatch(1);
            BroadcastReceiver stop=new BroadcastReceiver(){
                @Override public void onReceive(Context c,Intent i){if(HarborVpn.busy)closing.countDown();}
            };
            ctx.registerReceiver(stop,new IntentFilter(HarborVpn.STATE),Context.RECEIVER_NOT_EXPORTED);
            HarborVpn.work.execute(()->{
                try{gate.await(10,TimeUnit.SECONDS);}catch(InterruptedException e){Thread.currentThread().interrupt();}
            });
            try{
                runOnMainSync(()->{ui.switchSource(b.id);ui.toggleVPN();});
                expect(closing.await(5,TimeUnit.SECONDS),"missing shutdown");
            }finally{gate.countDown();ctx.unregisterReceiver(stop);}
            waitWork();
            expect(!HarborVpn.connected&&!ui.error.isEmpty()&&Vault.load(ctx).id.equals(p.id),"interrupted switch");
            step("interrupted switch retained active ID");return;
        }
        try{
            if(phase.equals("primary")){
                expect("Select".equals(ui.p.homeGroup)&&"TestBackup".equals(ui.currentNode("Select")),"upgraded selection");
                act(()->ui.change(x->{x.residential=true;x.global=true;x.policies.put(PROBE,"only");}));
                probe("RESIDENTIAL RESIDENTIAL RESIDENTIAL");
                step("legacy override ignored");
                act(()->ui.change(x->{
                    x.global=false;x.policies.clear();
                    x.importText(x.yaml.replace("rules:", "  - {name: Alternate, type: select, proxies: [TestOffline, TestFront], url: 'http://10.0.2.2:39193/generate_204'}\nrules:")
                        .replace("MATCH,Select","MATCH,Alternate"));
                }));
                probe("DIRECT BLOCKED RESIDENTIAL");
                act(()->ui.choosePrimary("Alternate"));
                expect("Alternate".equals(Vault.load(ctx).homeGroup)&&"TestOffline".equals(ui.currentNode("Alternate")),"group");
                probe("DIRECT BLOCKED BLOCKED");
                act(()->ui.selectNode("Alternate","TestFront"));
                expect("TestFront".equals(ui.currentNode("Alternate")),"changed node");
                probe("DIRECT BLOCKED RESIDENTIAL");
                act(()->ui.change(x->x.policies.put(PROBE,"only")));
                act(()->ui.selectNode("Alternate","TestOffline"));
                probe("BLOCKED BLOCKED BLOCKED");
                act(()->ui.choosePrimary("Select"));
                expect("TestBackup".equals(ui.currentNode("Select")),"remember selection");
                probe("RESIDENTIAL RESIDENTIAL RESIDENTIAL");
                step("home node+group");return;
            }
            check(true);
            act(()->ui.change(x->{x.residential=false;x.global=false;x.policies.clear();}));
            probe("DIRECT BLOCKED FRONT");
            act(()->ui.refreshSubscription(b));
            expect(ui.error.isEmpty()&&ui.p.id.equals(p.id)&&HarborVpn.connected,"refresh inactive");
            act(()->ui.change(x->x.residential=true));
            probe("DIRECT BLOCKED RESIDENTIAL");
            act(()->ui.change(x->x.global=true));
            probe("DIRECT DIRECT DIRECT");
            act(()->ui.change(x->x.policies.put(PROBE,"original")));
            probe("DIRECT BLOCKED FRONT");
            act(()->ui.change(x->x.policies.put(PROBE,"only")));
            probe("RESIDENTIAL RESIDENTIAL RESIDENTIAL");
            act(()->ui.change(x->x.residential=false));
            probe("BLOCKED BLOCKED BLOCKED");
            act(()->ui.change(x->{x.residential=true;x.choices.put("Select","TestOffline");}));
            probe("BLOCKED BLOCKED BLOCKED");
            act(()->ui.change(x->x.choices.put("Select","TestBackup")));
            act(()->ui.refreshSubscription(ui.p));
            probe("RESIDENTIAL RESIDENTIAL RESIDENTIAL");
            Profile broken=Vault.load(ctx);
            broken.get(b.id).yaml=b.yaml.replace("type: http","type: ss, cipher: invalid, password: fixture");
            Vault.save(ctx,broken);
            act(()->ui.switchSource(b.id));
            expect(!ui.error.isEmpty()&&Vault.load(ctx).id.equals(p.id)&&HarborVpn.connected,"switch rollback");
            probe("RESIDENTIAL RESIDENTIAL RESIDENTIAL");
            step("rollback");
            broken=Vault.load(ctx);broken.get(b.id).yaml=b.yaml;Vault.save(ctx,broken);
            act(()->ui.switchSource(b.id));
            expect(ui.error.isEmpty()&&ui.p.id.equals(b.id),"switch");
            probe("RESIDENTIAL RESIDENTIAL RESIDENTIAL");
            act(()->ui.switchSource(p.id));
            expect(ui.p.id.equals(p.id),"restore alpha");
            act(()->ui.change(x->x.choices.put("Select","TestBackup")));
            step("restore");
        }finally{
            if(HarborVpn.connected)act(()->ui.toggleVPN());
            Thread.sleep(500);waitWork();Vault.save(ctx,p);
        }
    }
    String shell(String cmd)throws Exception{
        try(InputStream in=new ParcelFileDescriptor.AutoCloseInputStream(getUiAutomation().executeShellCommand(cmd))){
            return Vault.read(in);
        }
    }
    void probe(String expected)throws Exception{
        expect(ui.error.isEmpty()||ui.error.contains("内核拒绝"),"apply "+ui.error);
        String previous=shell("logcat -d -v raw -s HarborProbe:I");
        shell("am start -W -n io.relayharbor.probe/.Probe");
        Thread.sleep(expected.equals("BLOCKED BLOCKED BLOCKED")?12000:expected.endsWith("BLOCKED")?5000:1300);
        String[] lines=shell("logcat -d -v raw -s HarborProbe:I").trim().split("\\n");
        expect(lines.length>=(previous.trim().isEmpty()?0:previous.trim().split("\\n").length)+3,"missing fresh probe");
        StringJoiner actual=new StringJoiner(" ");
        for(int i=lines.length-3;i<lines.length;i++){
            String[] parts=lines[i].split(" ");
            expect(parts[0].equals(String.valueOf(39196+i-lines.length)),"probe incomplete");
            actual.add(parts[1]);
        }
        step("["+actual+"]");
        expect(expected.equals(actual.toString()),"wanted "+expected);

    }
    void check(boolean live)throws Exception{
        CountDownLatch done=new CountDownLatch(1);
        BroadcastReceiver receiver=new BroadcastReceiver(){
            @Override public void onReceive(Context c,Intent i){
                if(HarborVpn.testing.isEmpty()&&HarborVpn.results.containsKey("Select"))done.countDown();
            }
        };
        ctx.registerReceiver(receiver,new IntentFilter(HarborVpn.STATE),Context.RECEIVER_NOT_EXPORTED);
        try{
            HarborVpn.checkGroup(ctx,ui.p,"Select");
            expect(done.await(70,TimeUnit.SECONDS),"callback deadline");
            waitWork();
        }finally{ctx.unregisterReceiver(receiver);}
        Map<String,Integer> ms=HarborVpn.results.get("Select");
        expect(ms!=null,"missing result");
        step((live?"live":"standalone")+"="+ms);
        for(String key:Arrays.asList("TestFront","TestBackup"))expect(ms.get(key)>0&&ms.get(key)<65535,"online");
        int offline=ms.get("TestOffline");expect(offline<=0||offline==65535,"offline");
    }
    @Override public void onStart(){
        ctx=getTargetContext();
        try{execute();step("PASS");finish(Activity.RESULT_OK,result);}
        catch(Throwable e){
            step("FAIL "+e.getClass().getSimpleName()+" "+(e instanceof AssertionError?e.getMessage():""));
            for(StackTraceElement frame:e.getStackTrace())if(frame.getClassName().contains("relayharbor"))step(frame.toString());
            finish(Activity.RESULT_CANCELED,result);
        }
    }
}
