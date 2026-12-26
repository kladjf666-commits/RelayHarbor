package io.relayharbor.app;
import java.util.*;
public final class PolicyTest {
    static Map<String,Object> result(Profile p){
        return Profile.map(Profile.reader().load(p.compile()));
    }
    static void invalid(String yaml){
        Profile p=new Profile(); p.yaml=yaml;
        try{p.compile();throw new AssertionError("unsafe input accepted");}
        catch(RuntimeException expected){}
    }
    public static void main(String[] args){
        Usage u=Usage.parse("upload=1073741824; Download = 2147483648; total=4294967296; expire=1893456000");
        assert u.percent()==75 && u.remaining()==1073741824 && u.expires==1893456000000L;
        assert Usage.bytes(u.used()).equals("3.00 GiB");
        assert Usage.parse("upload=50;download=100;total=120").remaining()==0;
        assert Usage.parse("total=0;upload=abc;expire=0").percent()==-1;
        assert Usage.parse(null).used()==-1;
        assert Usage.parse("upload=9223372036854775807;download=10;total=1").used()==-1;
        assert Usage.unpack(560)==560 && Usage.unpack((2L<<30)|150)==1572864;
        Profile p=new Profile();
        p.yaml="mixed-port: 7890\nexternal-controller: 0.0.0.0:9090\nallow-lan: true\n"+
            "proxies:\n- {name: Node, type: http, server: 127.0.0.1, port: 8888}\n"+
            "proxy-groups:\n- {name: Select, type: select, proxies: [Node]}\n"+
            "sub-rules:\n  news:\n  - MATCH,Select\n"+
            "rules:\n- DOMAIN,local.invalid,DIRECT\n- DOMAIN,ads.invalid,REJECT\n"+
            "- SUB-RULE,(DOMAIN,news.invalid),news\n- IP-CIDR,1.2.3.0/24,Select,no-resolve\n- MATCH,Select\n";
        p.home=new Residence("first","A","example.invalid","9999","HTTPS","u","p:#\\\"");
        p.policies.put("org.example.lock","only");p.policies.put("org.example.base","original");
        for(int mode=0;mode<3;mode++){
            p.residential=mode!=0;p.global=mode==2;
            Map<String,Object> c=result(p);
            List<Object> r=Profile.list(c.get("rules"));
            assert !c.containsKey("mixed-port")&&!c.containsKey("external-controller")&&Boolean.FALSE.equals(c.get("allow-lan"));
            assert "rule".equals(c.get("mode"));
            if(mode==0){
                assert r.get(0).equals("PROCESS-NAME,org.example.lock,REJECT");
                assert r.size()==6 && r.get(5).equals("MATCH,Select");
                assert !p.compile().contains("example.invalid");
                continue;
            }
            String via=Profile.TAG+"exit_0";
            assert r.get(0).equals("PROCESS-NAME,org.example.lock,"+via);
            assert r.get(1).equals("PROCESS-NAME,org.example.lock,REJECT");
            assert r.get(2).equals("SUB-RULE,(PROCESS-NAME,org.example.base),"+Profile.ORIGINAL);
            Map<String,Object> sub=Profile.map(c.get("sub-rules"));
            assert Profile.list(sub.get(Profile.ORIGINAL)).contains("MATCH,Select");
            Map<String,Object> exit=Profile.map(Profile.list(c.get("proxies")).get(1));
            assert exit.get("dialer-proxy").equals("Select")&&p.home.pass.equals(exit.get("password"));
            assert Boolean.TRUE.equals(exit.get("tls"));
            if(mode==1){
                assert r.contains("DOMAIN,local.invalid,DIRECT")&&r.contains("DOMAIN,ads.invalid,REJECT");
                assert r.contains("IP-CIDR,1.2.3.0/24,"+via+",no-resolve");
                assert r.contains("IP-CIDR,1.2.3.0/24,REJECT,no-resolve");
                assert Profile.list(sub.get(Profile.TAG+"sub_news")).contains("MATCH,"+via);
            }else{
                assert r.get(r.size()-2).equals("NETWORK,TCP,"+via);
                assert r.get(r.size()-1).equals("MATCH,REJECT");
                assert r.contains("IP-CIDR,192.168.0.0/16,DIRECT,no-resolve");
            }
        }
        Map<String,Integer> ids=new HashMap<>();
        ids.put("org.example.lock",10911);
        ids.put("org.example.base",10911);
        Profile.Plan live=p.plan(false,ids);
        assert live.front.equals("Select")&&live.group;
        List<Object> active=Profile.list(Profile.map(Profile.reader().load(live.payload)).get("rules"));
        assert active.get(0).equals("UID,10911,"+Profile.TAG+"exit_0");
        assert active.get(1).equals("UID,10911,REJECT");
        assert active.get(2).equals("PROCESS-NAME,org.example.lock,"+Profile.TAG+"exit_0");
        assert active.get(3).equals("PROCESS-NAME,org.example.lock,REJECT");
        Profile.Plan deny=p.plan(true,ids);
        List<Object> blocked=Profile.list(Profile.map(Profile.reader().load(deny.payload)).get("rules"));
        assert blocked.get(0).equals("UID,10911,REJECT");
        assert blocked.get(1).equals("PROCESS-NAME,org.example.lock,REJECT");
        assert blocked.contains("DOMAIN,local.invalid,DIRECT")&&blocked.contains("MATCH,Select");
        assert !deny.payload.contains("example.invalid") && !deny.payload.contains(p.home.pass);
        assert Profile.bypass("Direct")&&Profile.bypass("PASS")&&!Profile.bypass("TestFront");

        Profile multi=new Profile();
        multi.yaml="proxies:\n- {name: A, type: http, server: 127.0.0.1, port: 8888}\n"+
            "- {name: B, type: http, server: 127.0.0.1, port: 8889}\n"+
            "proxy-groups:\n- {name: Home, type: select, proxies: [A, B]}\n"+
            "- {name: Other, type: select, proxies: [B, A]}\n"+
            "rules:\n- DOMAIN,local.invalid,DIRECT\n- DOMAIN,ads.invalid,REJECT\n"+
            "- DOMAIN,example.invalid,A\n- MATCH,Other\n";
        multi.home=new Residence("main","","house.invalid","1080","SOCKS5","","");multi.residential=true;
        multi.choices.put("Home","B");multi.policies.put("app.only","only");
        multi.policies.put("app.keep","original");
        multi.indexNodes();
        assert multi.plan(false,ids).front.equals("Home"):"residential ignored the home group";
        for(boolean global:new boolean[]{false,true}){
            multi.global=global;
            Map<String,Object> compiled=result(multi);
            List<Object> nodes=Profile.list(compiled.get("proxies"));
            assert nodes.size()==3;
            assert Profile.map(nodes.get(2)).get("dialer-proxy").equals("Home");
            assert Profile.list(Profile.map(compiled.get("sub-rules")).get(Profile.ORIGINAL)).contains("MATCH,Other");
            List<Object> rules=Profile.list(compiled.get("rules"));
            assert rules.contains("PROCESS-NAME,app.only,"+Profile.TAG+"exit_0");
            if(!global){
                assert rules.contains("DOMAIN,example.invalid,"+Profile.TAG+"exit_0");
                assert rules.contains("MATCH,"+Profile.TAG+"exit_0");
                assert rules.contains("DOMAIN,local.invalid,DIRECT")&&rules.contains("DOMAIN,ads.invalid,REJECT");
            }else assert rules.contains("NETWORK,TCP,"+Profile.TAG+"exit_0");
        }
        multi.homeGroup="Other";
        multi.choices.put("Other","A");
        assert multi.plan(false,ids).front.equals("Other");
        multi.global=false;
        assert Profile.map(Profile.list(result(multi).get("proxies")).get(2)).get("dialer-proxy").equals("Other");
        multi.importText(multi.yaml);
        assert multi.homeGroup.equals("Other")&&multi.choices.get("Home").equals("B");
        multi.importText(multi.yaml.replace("Other","Replacement"));
        assert multi.homeGroup.equals("Home")&&!multi.choices.containsKey("Other");
        multi.residential=false;
        assert Profile.list(result(multi).get("rules")).contains("MATCH,Replacement");
        Profile many=new Profile();
        many.insert("线路 A");
        String a=many.id;
        many.yaml=p.yaml;many.document="content://test/a";many.usage=u;
        many.homeGroup="Select";many.choices.put("Select","Node");
        many.policies.put("org.example.lock","only");many.home=new Residence("main","","fixture.invalid","1080","SOCKS5","","");many.residential=true;
        many.insert(many.availableName("线路 A"));
        String b=many.id;
        assert many.title().equals("线路 A 2")&&many.choices.isEmpty()&&many.homeGroup.isEmpty();
        many.yaml="second";many.url="https://test.invalid/second";many.choices.put("Select","Other");
        many.activate(a);
        assert many.document.equals("content://test/a")&&many.homeGroup.equals("Select")&&many.usage==u;
        assert many.choices.get("Select").equals("Node")&&many.get(b).choices.get("Select").equals("Other");
        assert many.hasOnly()&&many.residential&&many.home.host.equals("fixture.invalid");
        try{many.removeSubscription(a,false);throw new AssertionError();}catch(Profile.Problem expected){}
        many.removeSubscription(b,true);
        assert many.saved.isEmpty()&&many.id.equals(a);
        try{many.removeSubscription(a,true);throw new AssertionError();}catch(Profile.Problem expected){}
        many.removeSubscription(a,false);
        assert many.yaml.isEmpty()&&many.id.isEmpty()&&many.hasOnly();
        Profile plain=new Profile();
        plain.yaml="proxies:\n- {name: A, type: http, server: 127.0.0.1, port: 8888}\n";
        plain.indexNodes();p.indexNodes();
        assert plain.preview.get(Profile.TAG+"select").equals(Arrays.asList("A"));
        assert p.preview.get("Select").equals(Arrays.asList("Node"));
        p.choices.put("Select","Node");p.choices.put("Removed","Old");
        p.reconcileSelectors(p.parse());
        assert p.choices.size()==1 && "Node".equals(p.choices.get("Select"));
        p.choices.put("Select","Missing");
        p.reconcileSelectors(p.parse());
        assert p.choices.isEmpty();
        assert Profile.list(result(plain).get("rules")).contains("MATCH,"+Profile.TAG+"select");
        assert Profile.list(result(plain).get("proxy-groups")).size()==1;
        Profile homes=new Profile();
        homes.yaml=p.yaml;
        Residence houseA=p.home,houseB=new Residence("second","B","second.invalid","1080","SOCKS5","user2","private2");
        homes.putHome(houseA,true,false);
        homes.putHome(houseB,true,false);
        assert homes.home==houseA&&homes.residences().size()==2;
        homes.residential=true;
        assert !homes.compile().contains("private2");
        homes.selectHome(houseB.id);
        String compiled=homes.compile();
        assert compiled.contains("private2")&&!compiled.contains("example.invalid")&&compiled.contains("dialer-proxy: Select");
        assert !homes.plan(true,Collections.emptyMap()).payload.contains("private2");
        for(Runnable op:Arrays.<Runnable>asList(
            ()->homes.putHome(new Residence("third","b","another.invalid","80","HTTP","",""),true,true),
            ()->homes.putHome(new Residence("wrong","C","another.invalid","65536","HTTP","",""),true,true),
            ()->homes.selectHome("missing"),()->homes.removeHome("second"))){
            try{op.run();throw new AssertionError("bad home change accepted");}catch(Profile.Problem expected){}
            assert homes.home==houseB&&homes.otherHomes.get("first")==houseA;
        }
        homes.removeHome("first");
        try{homes.removeHome("second");throw new AssertionError("deleted live home");}catch(Profile.Problem expected){}
        homes.residential=false;
        homes.removeHome("second");
        assert homes.home==Residence.EMPTY&&homes.residences().isEmpty();
        invalid("not houseA subscription");
        invalid("!!java.lang.Object {}");
        invalid("proxies: &p [*p]");
        invalid("proxies: []");
        invalid("proxy-providers: {foo: {type: file, path: /bad}}");
        System.out.println("Policy matrix, credentials, nested rules and unsafe input checks passed");
    }
}
