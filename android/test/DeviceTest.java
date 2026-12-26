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
        if(phase.equals("fresh")&&p.yaml.isEmpty()){
            String fixture=new String(Base64.getDecoder().decode(publicCert),"UTF-8");
            p.insert("Beta");p.importText(fixture);p.choices.put("Select","TestFront");
            p.insert("Alpha");p.importText(fixture);p.choices.put("Select","TestBackup");
            p.home=new Residence("legacy","","10.0.2.2","39192","HTTP","","");
            Vault.save(ctx,p);
        }
        expect(p.saved.size()>=1&&"Alpha".equals(p.name),"missing fixture profiles");
        Subscription b=p.saved.values().iterator().next();
        if(phase.equals("seed")){
            expect("Alpha".equals(p.name)&&"Beta".equals(b.name)&&"TestBackup".equals(p.choices.get("Select")),"baseline");
            b.choices.put("Select","TestFront");
            // The seed phase runs against the old APK, before the homeGroup field existed.
            java.lang.reflect.Field oldFront=Subscription.class.getDeclaredField("front");
            oldFront.setAccessible(true);
            oldFront.set(b,"TestFront");oldFront.set(p,"TestOffline");
            Profile.class.getDeclaredField("host").set(p,"10.0.2.2");
            Profile.class.getDeclaredField("port").set(p,"39192");
            Profile.class.getDeclaredField("protocol").set(p,"HTTP");
            p.policies.put(PROBE,"original");Vault.save(ctx,p);step("0.2 seeded");return;
        }
        if(ctx.getPackageManager().getPackageInfo(ctx.getPackageName(),0).versionCode>=9){
            ctx.getSharedPreferences("controls",Context.MODE_PRIVATE).edit().clear()
                .putBoolean("speed",false).putBoolean("ip",false).putBoolean("updateChecks",false).commit();
        }
        ui=(MainActivity)startActivitySync(new Intent(ctx,MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        waitWork();
        expect(ui.p!=null,"activity load");
        if(phase.equals("installer")||phase.equals("installer-live")){
            String version="1.1.1";
            expect(UpdateDownload.trusted(java.net.URI.create("https://release-assets.githubusercontent.com/file?a=b")),"CDN");
            for(String link:Arrays.asList("http://github.com/file","https://github.com.evil.invalid/file",
                "https://test@github.com/file","https://github.com:8443/file","https://127.0.0.1/"))
                expect(!UpdateDownload.trusted(java.net.URI.create(link)),"unsafe redirect");
            String name="RelayHarbor-"+version+"-x86_64.apk";
            String json=new org.json.JSONObject().put("tag_name","android-"+version).put("draft",false)
                .put("prerelease",false).put("assets",new org.json.JSONArray().put(new org.json.JSONObject()
                .put("name",name).put("size",128).put("state","uploaded").put("digest","sha256:"+String.format("%064d",0)))).toString();
            expect(UpdateDownload.asset(json,version,name).getInt("size")==128,"matched");
            for(String bad:Arrays.asList(json.replace("false","true"),json.replace("128","300000000"),
                json.replace("x86_64","arm64-v8a"),json.replace("sha256:",""),json.replace(version,"1.2.0"))){
                try{UpdateDownload.asset(bad,version,name);throw new AssertionError("accepted invalid release");}
                catch(org.json.JSONException expected){}
            }
            expect(!UpdateDownload.compatible(ctx,new File(ctx.getApplicationInfo().sourceDir),
                AppUpdates.version(ctx),UpdateDownload.abi()),"same version");
            step("metadata, redirect allowlist, reject reinstall");
            if(phase.equals("installer-live")){
                UpdateDownload old=new UpdateDownload(ctx,"1.1.0",null);
                old.run();
                step(old.status);
                expect(old.status.contains("版本或架构不匹配"),"live release download and rollback guard");
            }
            return;
        }
        if(phase.equals("installer-seed")){
            AppUpdates.prefs(ctx).edit().clear().putString("release","1.1.1").commit();
            expect("1.1.1".equals(AppUpdates.available(ctx)),"use the older emulator fixture build");
            return;
        }
        if(phase.equals("homes-offline")){
            expect("39192".equals(p.home.port)&&p.otherHomes.isEmpty(),"initial home");
            try{
                Residence alt=new Residence("spare","备用","10.0.2.2","39196","SOCKS5","spare","fixture-only");
                act(()->ui.changeHome(x->x.putHome(alt,true,true),false));
                Profile loaded=Vault.load(ctx);
                expect(!loaded.residential&&loaded.home.id.equals("spare")&&loaded.home.pass.equals("fixture-only"),"offline save");
                act(()->ui.switchSource(b.id));
                expect(ui.p.home.id.equals("spare")&&ui.p.otherHomes.size()==1,"shared across subscriptions");
                act(()->ui.changeHome(x->x.selectHome(p.home.id),false));
                act(()->ui.changeHome(x->x.removeHome(alt.id),false));
                expect(Vault.load(ctx).otherHomes.isEmpty(),"removed backup");
                act(()->ui.changeHome(x->x.removeHome(p.home.id),false));
                expect(Vault.load(ctx).home.id.isEmpty(),"empty");
                step("offline selection, credentials, subscription switch, delete");
            }finally{Vault.save(ctx,p);}
            return;
        }
        if(phase.equals("fresh")){
            expect(VpnService.prepare(ctx)!=null,"expected ungranted VPN");
            boolean had=ui.p.favorites.contains("TestFront");
            act(()->ui.favorite("TestFront"));
            expect(Vault.load(ctx).favorites.contains("TestFront")!=had,"favorite");
            act(()->ui.favorite("TestFront"));
            expect(ui.delay("Select",new org.json.JSONObject().put("name","TestOffline"))==0,"unmeasured");
            check(false);
            expect(!HarborVpn.connected&&VpnService.prepare(ctx)!=null,"VPN access");
            step("API "+Build.VERSION.SDK_INT+" favorites + offline without VPN");
            return;
        }
        if(phase.equals("upgrade")||phase.equals("retest")){
            expect(p.manualName&&"TestBackup".equals(p.choices.get("Select"))&&"TestFront".equals(b.choices.get("Select"))
                &&"Select".equals(ui.p.homeGroup)&&"39192".equals(p.home.port)&&"original".equals(p.policies.get(PROBE)),"migration");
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
        final String base="http://10.0.2.2:39195";
        boolean updates=Arrays.asList("updates","updates-ok","updates-direct","updates-down").contains(phase);
        if(updates){
            AppUpdates.prefs(ctx).edit().clear().commit();
            RouteMonitor.prefs(ctx).edit().remove(AppUpdates.AUTO).commit();
            // fixture routes 39193 DIRECT by default, so a successful second request must override it.
            AppUpdates.endpoint="http://10.0.2.2:39193/"+phase;
            expect(!AppUpdates.newer("1.0.0","1.0")&&AppUpdates.newer("1.10","1.9"),"version order");
            expect(!AppUpdates.newer("1.20-rc1","1.0")&&!AppUpdates.newer("1.2/evil","1.0"),"invalid version");
            expect(AppUpdates.latest("[]").isEmpty(),"empty feed");
            expect(AppUpdates.delay(2,1,true)==AppUpdates.DAY-1&&AppUpdates.delay(1,2,true)==0,"24h or clock reset");
            expect(AppUpdates.delay(AppUpdates.DAY+1,1,true)==0&&AppUpdates.delay(AppUpdates.RETRY+1,1,false)==0,"expired");
        }
        if(phase.equals("monitor")){
            RouteMonitor.lookup=base+"/location";
            RouteMonitor.first=RouteMonitor.second=base+"/generate_204";
            RouteMonitor.prefs(ctx).edit().putBoolean("ip",true).putBoolean("notice",true).commit();
        }
        expect(phase.equals("homes")||updates||phase.equals("guard")||phase.equals("monitor")||phase.equals("watch")||phase.equals("routes")||phase.equals("live")||phase.equals("interrupt")||phase.equals("primary"),"unknown phase");
        expect(VpnService.prepare(ctx)==null,"authorize VPN on test emulator first");
        act(()->ui.startVpn());
        Thread.sleep(1200);waitWork();
        expect(HarborVpn.connected,"connect "+HarborVpn.issue);
        if(phase.equals("interrupt")){
            // Queue a real switch, then stop the service before the queued change can commit.
            CountDownLatch gate=new CountDownLatch(1),closing=new CountDownLatch(1);
            BroadcastReceiver stop=new BroadcastReceiver(){
                @Override public void onReceive(Context c,Intent i){if(HarborVpn.busy)closing.countDown();}
            };
            listen(stop,HarborVpn.STATE);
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
            if(phase.equals("homes")){
                expect("legacy".equals(p.home.id)&&"39192".equals(p.home.port)&&p.otherHomes.isEmpty(),"legacy home migration");
                act(()->ui.change(x->{x.residential=true;x.policies.put(PROBE,"only");}));
                probe("RESIDENTIAL RESIDENTIAL RESIDENTIAL");
                ProbeClient.Gate gate=HarborVpn.gate;
                Residence alt=new Residence("spare","备用线路","10.0.2.2","39196","HTTP","","");
                act(()->ui.changeHome(x->x.putHome(alt,true,false),false));
                act(()->ui.changeHome(x->x.putHome(new Residence("spare","住宅 B",alt.host,alt.port,alt.protocol,"",""),false,false),false));
                expect(HarborVpn.gate==gate&&Vault.load(ctx).otherHomes.get("spare").name.equals("住宅 B"),"inactive reload");
                act(()->ui.changeHome(x->x.selectHome("spare"),false));
                expect(HarborVpn.gate!=gate&&Vault.load(ctx).home.id.equals("spare"),"switch exit");
                probe("BACKUP BACKUP BACKUP");
                act(()->ui.manageHomes());Thread.sleep(600);
                shell("screencap -p /sdcard/rh-homes.png");
                act(()->ui.sheet.dismiss());
                act(()->ui.changeHome(x->x.removeHome("spare"),false));
                expect(!ui.error.isEmpty()&&Vault.load(ctx).home.id.equals("spare"),"delete protection");
                act(()->ui.changeHome(x->x.selectHome(p.home.id),false));
                probe("RESIDENTIAL RESIDENTIAL RESIDENTIAL");
                expect(ui.currentNode("Select").equals("TestBackup")&&ui.p.residential,"unchanged front");
                act(()->ui.changeHome(x->{
                    x.selectHome("spare");
                    x.yaml=x.yaml.replace("type: http","type: ss, cipher: invalid, password: fixture");
                },false));
                expect(ui.error.contains("内核拒绝")&&Vault.load(ctx).home.id.equals(p.home.id)&&HarborVpn.connected,"failed reload rollback");
                probe("RESIDENTIAL RESIDENTIAL RESIDENTIAL");
                step("migration, inactive edit, A-B-A only, front, protected deletion, rollback");
                return;
            }
            if(updates){
                SharedPreferences store=AppUpdates.prefs(ctx);
                awaitResult(()->!AppUpdates.checking());
                long direct=store.getLong("direct",0),proxy=store.getLong("proxy",0);
                boolean directOk=phase.equals("updates-ok")||phase.equals("updates-direct");
                boolean proxyOk=phase.equals("updates-ok")||phase.equals("updates");
                expect(direct>0&&proxy>0&&store.getBoolean("directOk",false)==directOk
                    &&store.getBoolean("proxyOk",false)==proxyOk,"before/after results");
                expect(AppUpdates.failed(store)==(!directOk&&!proxyOk),"combined result");
                if(!directOk&&!proxyOk){
                    expect(AppUpdates.available(ctx).isEmpty()&&AppUpdates.proxy.remaining(ctx)<=AppUpdates.RETRY,"backoff");
                    step("both failed, VPN unaffected");return;
                }
                expect(AppUpdates.proxy.remaining(ctx)>AppUpdates.RETRY&&AppUpdates.direct.remaining(ctx)>AppUpdates.RETRY,"daily");
                expect("1.10".equals(AppUpdates.available(ctx)),"stable Android tag");
                step(phase+" before+proxy, 1.10");
                act(()->ui.tab(3));
                waitForIdleSync();Thread.sleep(350);
                shell("screencap -p /sdcard/rh-updates.png");
                act(()->ui.toggleVPN());Thread.sleep(500);waitWork();
                expect(!HarborVpn.connected,"disconnect");
                act(()->ui.startVpn());Thread.sleep(1200);waitWork();
                expect(HarborVpn.connected&&!AppUpdates.checking()&&direct==store.getLong("direct",0)
                    &&proxy==store.getLong("proxy",0),"reconnect throttled");
                step("reconnect throttled");
                act(()->AppUpdates.manual(ctx));
                awaitResult(()->!AppUpdates.checking());
                expect(store.getLong("proxy",0)>proxy&&store.getLong("direct",0)==direct,"manual proxy");
                if(phase.equals("updates-ok")){
                    long last=store.getLong("proxy",0);
                    store.edit().putLong("proxy",System.currentTimeMillis()-AppUpdates.DAY+1000).commit();
                    act(()->AppUpdates.settings(ctx));
                    awaitResult(()->store.getLong("proxy",0)>last);
                    expect(store.getLong("direct",0)==direct,"no direct while connected");
                    step("timer");
                }
                RouteMonitor.prefs(ctx).edit().putBoolean(AppUpdates.AUTO,false).commit();
                store.edit().clear().commit();
                act(()->AppUpdates.settings(ctx));
                act(()->ui.change(x->{}));
                expect(!AppUpdates.checking()&&store.getAll().isEmpty(),"disabled");
                step("manual + off");
                return;
            }
            if(phase.equals("guard")){
                RouteMonitor.first=RouteMonitor.second=base+"/generate_204";
                RouteMonitor m=RouteMonitor.active;
                act(()->ui.change(x->{
                    x.residential=true;x.policies.put(PROBE,"only");
                    x.yaml=x.yaml.replace("port: 39191","port: 39198");
                }));
                HarborVpn.work.submit(()->{m.watch=new Watch(1000,800,2500);}).get();
                RouteMonitor.prefs(ctx).edit().putBoolean("switch",true).commit();
                HarborVpn.work.submit(()->m.settings(RouteMonitor.SWITCH)).get();
                awaitResult(()->m.message.contains("保留原线路"),120);
                expect(Vault.load(ctx).id.equals(p.id)&&"TestBackup".equals(ui.currentNode("Select")),"unexpected cross");
                step("no cross");
                RouteMonitor.prefs(ctx).edit().putBoolean("switch",false).commit();
                HarborVpn.work.submit(()->m.settings(RouteMonitor.SWITCH)).get();
                probe("BLOCKED BLOCKED BLOCKED");
                act(()->ui.change(x->{x.yaml=p.yaml;x.choices.put("Select","TestOffline");}));
                RouteMonitor.prefs(ctx).edit().putBoolean("switch",true).commit();
                HarborVpn.work.submit(()->m.settings(RouteMonitor.SWITCH)).get();
                awaitResult(()->m.message.contains("正在验证备用节点"));
                act(()->ui.selectNode("Select","TestBackup"));
                expect("TestBackup".equals(Vault.load(ctx).choices.get("Select")),"manual priority");
                probe("RESIDENTIAL RESIDENTIAL RESIDENTIAL");step("manual priority");
                runOnMainSync(m.vpn::onRevoke);
                awaitResult(()->!HarborVpn.connected);
                expect(RouteMonitor.active==null&&HarborVpn.gate==null,"revoke");
                step("revoke callback");
                return;
            }
            if(phase.equals("monitor")){
                RouteMonitor m=RouteMonitor.active;
                awaitResult(()->!m.checkingIp);
                expect(m.before!=null&&m.before.ip.endsWith(".1")&&m.after!=null&&m.after.ip.endsWith(".2"),"original to front");
                act(()->ui.change(x->{x.residential=true;x.global=false;x.policies.clear();}));
                awaitResult(()->!m.checkingIp);
                expect(m.before.ip.endsWith(".2")&&m.after.ip.endsWith(".3"),"front to home");
                step("IP 1→2→3");
                act(()->{ui.mapOpen=true;ui.render();});
                HarborVpn.work.submit(()->m.speed(true)).get();
                awaitResult(()->!m.measuring);
                expect(m.frontMs>0&&m.homeMs>0,"full chain latency");
                step("front="+m.frontMs+" home="+m.homeMs);
                expect(!ui.location(m.after).contains(m.after.ip),"IP masking");
                shell("screencap -p /sdcard/rh-speed.png");
                // Wait until the broadcast has laid out the replacement scroll view.
                waitForIdleSync();
                runOnMainSync(()->ui.scroll.scrollTo(0,ui.dp(560)));
                waitForIdleSync();
                Thread.sleep(350);
                shell("screencap -p /sdcard/rh-map.png");
                HarborVpn.work.submit(()->m.diagnose(base+"/denied")).get();
                awaitResult(()->!m.diagnosing);
                expect(m.report.contains("HEAD · 403"),"HEAD 403 "+m.report);
                expect(!Journal.read(ctx).contains("/denied")&&!Journal.read(ctx).contains(m.after.ip),"log disclosure");
                step("403 + log privacy");
                HarborVpn.work.submit(()->m.diagnose(base+"/slow")).get();
                act(()->ui.selectNode("Select","TestFront"));
                awaitResult(()->!m.checkingIp);
                expect(!m.diagnosing&&m.report.isEmpty()&&m.frontMs==0&&m.homeMs==0,"stale results");
                act(()->ui.change(x->{x.home=new Residence(x.home.id,"","10.0.2.2","39197","HTTP","","");x.policies.put(PROBE,"only");}));
                HarborVpn.work.submit(()->m.speed(true)).get();
                awaitResult(()->!m.measuring);
                expect(m.frontMs>0&&m.homeMs<0&&"TestFront".equals(ui.currentNode("Select")),"407 isolation");
                probe("BLOCKED BLOCKED BLOCKED");step("407 isolation");
                act(()->ui.toggleVPN());Thread.sleep(600);waitWork();
                expect(m.before==null&&m.after==null&&RouteMonitor.active==null,"clear");
                step("disconnect clear");
                return;
            }
            if(phase.equals("watch")){
                String test="http://10.0.2.2:39193/generate_204";
                RouteMonitor.first=RouteMonitor.second=test;
                act(()->ui.change(x->{x.residential=true;x.policies.put(PROBE,"only");x.choices.put("Select","TestOffline");}));
                expect("TestOffline".equals(ui.currentNode("Select")),"disabled");
                RouteMonitor rm=RouteMonitor.active;
                ctx.getSharedPreferences("controls",Context.MODE_PRIVATE).edit().putBoolean("switch",true).commit();
                HarborVpn.work.submit(()->{rm.watch=new Watch(500,1500,2500);}).get();step("disabled retained");
                waitForSwitch(rm);
                expect(!"TestOffline".equals(Vault.load(ctx).choices.get("Select")),"same subscription");
                probe("RESIDENTIAL RESIDENTIAL RESIDENTIAL");
                step("same subscription");
                act(()->ui.change(x->{x.yaml=x.yaml.replace("port: 39191","port: 39198");}));
                ctx.getSharedPreferences("controls",Context.MODE_PRIVATE).edit().putBoolean("cross",true).commit();
                waitForSwitch(rm);
                expect(b.id.equals(Vault.load(ctx).id),"cross subscription");
                probe("RESIDENTIAL RESIDENTIAL RESIDENTIAL");
                step("two rounds+cross");
                return;
            }
            if(phase.equals("routes")){
                act(()->ui.change(x->{x.residential=true;x.global=false;x.policies.clear();}));
                for(String route:new String[]{"","front","home","policy"}){
                    ProbeClient.Result r=new ProbeClient.Job().send(HarborVpn.gate,route,"http://10.0.2.2:39193/generate_204",false,3500);
                    step(route+"="+r.summary());
                    expect(route.isEmpty()?r.code==407:r.code==204,"gate "+route);
                }
                return;
            }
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
            if(updates){
                AppUpdates.prefs(ctx).edit().clear().commit();
                RouteMonitor.prefs(ctx).edit().putBoolean(AppUpdates.AUTO,false).commit();
            }
            RouteMonitor.prefs(ctx).edit().putBoolean("ip",false).putBoolean("switch",false).putBoolean("cross",false).commit();
            if(HarborVpn.connected)act(()->ui.toggleVPN());
            Thread.sleep(500);waitWork();Vault.save(ctx,p);
        }
    }
    void listen(BroadcastReceiver receiver,String action){
        if(Build.VERSION.SDK_INT>=33)ctx.registerReceiver(receiver,new IntentFilter(action),Context.RECEIVER_NOT_EXPORTED);
        else ctx.registerReceiver(receiver,new IntentFilter(action));
    }
    void awaitResult(java.util.function.BooleanSupplier condition)throws Exception{
        awaitResult(condition,18);
    }
    void awaitResult(java.util.function.BooleanSupplier condition,int seconds)throws Exception{
        CountDownLatch done=new CountDownLatch(1);
        BroadcastReceiver signal=new BroadcastReceiver(){
            public void onReceive(Context c,Intent i){if(condition.getAsBoolean())done.countDown();}
        };
        listen(signal,HarborVpn.STATE);
        try{expect(condition.getAsBoolean()||done.await(seconds,TimeUnit.SECONDS),"monitor timeout");waitWork();}
        finally{ctx.unregisterReceiver(signal);}
    }
    void waitForSwitch(RouteMonitor rm)throws Exception{
        CountDownLatch done=new CountDownLatch(1);
        BroadcastReceiver receiver=new BroadcastReceiver(){
            @Override public void onReceive(Context c,Intent i){done.countDown();}
        };
        listen(receiver,HarborVpn.CHANGED);
        try{
            HarborVpn.work.execute(()->rm.settings(RouteMonitor.SWITCH));
            expect(done.await(150,TimeUnit.SECONDS),"watch "+rm.message);
            waitWork();
        }finally{ctx.unregisterReceiver(receiver);}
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
        listen(receiver,HarborVpn.STATE);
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
