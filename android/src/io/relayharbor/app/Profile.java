package io.relayharbor.app;


import java.util.*;
import org.yaml.snakeyaml.*;
import org.yaml.snakeyaml.constructor.SafeConstructor;

/** The imported subscription remains unchanged. Compile from a fresh copy on every apply. */
@SuppressWarnings("unchecked")
final class Profile extends Subscription {
    static final String TAG = "__RelayHarbor_", ORIGINAL = TAG+"original";
    static final int LIMIT = 6*1024*1024;
    String previewIssue="";
    Residence home=Residence.EMPTY;
    final Map<String,Residence> otherHomes=new LinkedHashMap<>();
    boolean residential, global, providers;
    final Map<String,String> policies=new LinkedHashMap<>();
    final Map<String,Subscription> saved=new LinkedHashMap<>();

    Subscription get(String key){
        Subscription item=id.equals(key)&&!id.isEmpty()?this:saved.get(key);
        require(item!=null,"订阅已变更，请重新选择");
        return item;
    }
    String findSource(String url,String doc){
        String key=url.isEmpty()?"":Sources.key(url);
        List<Subscription> all=new ArrayList<>(saved.values());all.add(this);
        for(Subscription sub:all){
            if(!doc.isEmpty()&&doc.equals(sub.document))return sub.id;
            if(!key.isEmpty()&&!sub.url.isEmpty()){
                try{if(key.equals(Sources.key(sub.url)))return sub.id;}
                catch(Problem ignored){ /* An old malformed URL must remain replaceable. */ }
            }
        }
        return "";
    }
    void activate(String key){
        Subscription next=get(key);
        if(next==this)return;
        saved.remove(key);
        if(!id.isEmpty()){
            Subscription last=new Subscription();
            last.copyFrom(this);
            saved.put(id,last);
        }
        copyFrom(next);
        preview.clear();
    }
    void insert(String title){
        Subscription added=new Subscription();
        added.id=UUID.randomUUID().toString();
        added.name=title;
        saved.put(added.id,added);
        activate(added.id);
    }
    String availableName(String base){
        return availableName(base,false);
    }
    String availableName(String base,boolean excludeCurrent){
        String candidate=base;
        Set<String> names=new HashSet<>();
        if(!excludeCurrent&&!id.isEmpty())names.add(title());
        for(Subscription sub:saved.values())names.add(sub.title());
        for(int i=2;names.contains(candidate);i++)candidate=base+" "+i;
        return candidate;
    }
    void removeSubscription(String key,boolean running){
        Subscription gone=get(key);
        if(gone==this){
            require(saved.isEmpty(),"请先切换到其他订阅");
            require(!running,"请先断开 VPN");
            copyFrom(new Subscription());preview.clear();
        }else saved.remove(key);
    }
    // Nodes declared inline can be selected before the VPN or remote providers start.
    final Map<String,List<String>> preview=new LinkedHashMap<>();
    final Set<String> automatic=new HashSet<>();

    // A residential dialer references the selector, never a snapshot of its current node.
    // The same resolution is used before connection, at service startup and after refresh.
    String primaryGroup(Map<String,Object> cfg){
        List<Object> groups=list(cfg.get("proxy-groups"));
        if(groups.isEmpty())return TAG+"select";
        String first="",manual="",inline="";
        for(Object row:groups){
            Map<String,Object> group=map(row);
            if(Boolean.TRUE.equals(group.get("hidden")))continue;
            String name=str(group.get("name"));
            if(name.equals(homeGroup))return name;
            if(first.isEmpty())first=name;
            if("select".equals(group.get("type"))){
                if(manual.isEmpty())manual=name;
                if(inline.isEmpty()&&!list(group.get("proxies")).isEmpty())inline=name;
            }
        }
        return !inline.isEmpty()?inline:!manual.isEmpty()?manual:first;
    }
    void reconcileSelectors(Map<String,Object> cfg){
        // Keep dynamic provider choices: their names are resolved by the running core.
        Set<String> keep=new HashSet<>();
        List<Object> groups=list(cfg.get("proxy-groups"));
        if(groups.isEmpty()){
            String key=TAG+"select";
            if(!map(cfg.get("proxy-providers")).isEmpty() || names(cfg).contains(choices.get(key)))keep.add(key);
        }
        for(Object row:groups){
            Map<String,Object> group=map(row);
            String name=str(group.get("name"));
            if(!"select".equals(group.get("type")))continue;
            if(group.containsKey("use")||Boolean.TRUE.equals(group.get("include-all"))
                ||Boolean.TRUE.equals(group.get("include-all-proxies"))||Boolean.TRUE.equals(group.get("include-all-providers"))
                ||list(group.get("proxies")).contains(choices.get(name)))keep.add(name);
        }
        choices.keySet().retainAll(keep);
        homeGroup=primaryGroup(cfg);
    }
    void indexNodes(){
        preview.clear();automatic.clear();
        if(yaml.isEmpty())return;
        Map<String,Object> cfg=parse();
        homeGroup=primaryGroup(cfg);
        providers=!map(cfg.get("proxy-providers")).isEmpty()||!map(cfg.get("rule-providers")).isEmpty();
        List<Object> groups=list(cfg.get("proxy-groups"));
        if(groups.isEmpty()){
            List<String> keys=new ArrayList<>(names(cfg));
            preview.put(TAG+"select",keys);
        }
        for(Object row:groups){
            Map<String,Object> group=map(row);
            if(Boolean.TRUE.equals(group.get("hidden")))continue;
            String name=str(group.get("name"));
            if(!"select".equals(group.get("type")))automatic.add(name);
            List<String> keys=new ArrayList<>();
            for(Object key:list(group.get("proxies")))keys.add(str(key));
            preview.put(name,keys);
        }
    }

    static final class Problem extends IllegalArgumentException {
        Problem(String message){super(message);}
    }
    static void require(boolean ok,String msg){if(!ok)throw new Problem(msg);}
    static List<Object> list(Object v){
        if(v==null)return new ArrayList<>();
        require(v instanceof List,"订阅中的列表格式有误");
        return (List<Object>)v;
    }
    static Map<String,Object> map(Object v){
        if(v==null)return new LinkedHashMap<>();
        require(v instanceof Map,"需要 Clash / Mihomo YAML 配置");
        return (Map<String,Object>)v;
    }
    static String str(Object v){return v==null?"":v.toString().trim();}
    static Yaml reader(){
        LoaderOptions l=new LoaderOptions();
        l.setAllowDuplicateKeys(false);
        l.setMaxAliasesForCollections(300);
        l.setNestingDepthLimit(48);
        l.setCodePointLimit(LIMIT);
        return new Yaml(new SafeConstructor(l));
    }
    static String dump(Object v){
        DumperOptions d=new DumperOptions();
        d.setDefaultFlowStyle(DumperOptions.FlowStyle.BLOCK);
        d.setSplitLines(false);
        return new Yaml(d).dump(v);
    }
    static void check(Object o,IdentityHashMap<Object,Boolean> seen,int depth){
        require(depth<50,"订阅层级过深");
        if(!(o instanceof Map || o instanceof List)){
            require(o==null||o instanceof String||o instanceof Number||o instanceof Boolean,"订阅包含不支持的值，请为日期等文本加引号");
            return;
        }
        if(seen.containsKey(o)){require(seen.get(o),"订阅含循环引用");return;}
        seen.put(o,false);
        if(o instanceof List)for(Object x:list(o))check(x,seen,depth+1);
        else for(Map.Entry<?,?> e:((Map<?,?>)o).entrySet()){
            require(e.getKey() instanceof String,"订阅包含无效键名");
            String key=((String)e.getKey()).toLowerCase(Locale.ROOT);
            if(Arrays.asList("private-key","certificate","ca","ca-cert","client-cert","client-key","key-file",
                    "certificate-file","private-key-file","ca-file","config-file","ssh-key").contains(key)){
                require(e.getValue() instanceof String&&!((String)e.getValue()).matches("(?s)^(?:[./~\\\\]|[A-Za-z]:|file:).*")
                    &&!((String)e.getValue()).matches("(?i).*\\.(pem|key|crt|p12)$"),"订阅不能指定本地密钥或证书路径");
            }
            check(e.getValue(),seen,depth+1);
        }
        seen.put(o,true);
    }
    Map<String,Object> importText(String text){
        String old=yaml;
        try{
            yaml=Links.unpack(text);
            Map<String,Object> cfg=parse();
            compile();
            reconcileSelectors(cfg);
            return cfg;
        }catch(Problem e){yaml=old;throw e;}
        catch(RuntimeException|StackOverflowError e){yaml=old;throw new Problem("解析 YAML 失败，请检查格式、重复键或嵌套层级");}
    }
    private static void validateNodes(List<Object> nodes){
        require(nodes.size()<=Links.MAX_NODES,"节点数量超过 4096");
        Set<String> known=new HashSet<>(Arrays.asList(("ss ssr socks5 http vmess vless trojan hysteria hysteria2 "+
            "tuic wireguard snell ssh mieru anytls sudoku dns direct reject pass tor").split(" ")));
        for(Object entry:nodes){
            Map<String,Object> n=map(entry);
            String type=str(n.get("type"));
            require(known.contains(type),"YAML 节点协议无效或暂不支持");
            if(bypass(type)||type.equals("tor"))continue;
            if(type.equals("vmess")||type.equals("vless"))
                require(!str(n.get("uuid")).isEmpty(),"节点缺少 UUID");
            if(type.equals("ss")||type.equals("trojan")||type.equals("hysteria2"))
                require(!str(n.get("password")).isEmpty(),"节点缺少密码");
            if(type.equals("ss"))require(!str(n.get("cipher")).isEmpty(),"SS 节点缺少加密方式");
            String port=str(n.get("port"));
            require(n.get("server") instanceof String&&!str(n.get("server")).isEmpty()
                &&(port.matches("[0-9]{1,5}")&&Integer.parseInt(port)>0&&Integer.parseInt(port)<=65535
                    ||port.isEmpty()&&n.containsKey("ports")),"YAML 节点地址或端口无效");
        }
    }
    Map<String,Object> parse(){
        require(!yaml.isEmpty(),"请先导入 Clash 订阅");
        require(yaml.length()<=LIMIT&&!yaml.contains(TAG),"配置过大或包含保留名称");
        Object o=reader().load(yaml);
        check(o,new IdentityHashMap<>(),0);
        Map<String,Object> cfg=map(o);
        require(!list(cfg.get("proxies")).isEmpty()||!map(cfg.get("proxy-providers")).isEmpty(),
            "未找到节点，请使用 Clash Meta 格式订阅或 YAML 文件");
        require(list(cfg.get("proxy-groups")).size()<=1024,"策略组数量超过 1024");
        validateNodes(list(cfg.get("proxies")));
        return cfg;
    }
    static LinkedHashSet<String> names(Map<String,Object> cfg){
        LinkedHashSet<String> all=new LinkedHashSet<>();
        Set<String> seen=new HashSet<>();
        for(String section:new String[]{"proxy-groups","proxies"}){
            for(Object obj:list(cfg.get(section))){
                Map<String,Object> n=map(obj);
                String name=str(n.get("name"));
                require(n.get("name") instanceof String&&!name.isEmpty()&&seen.add(name)&&!name.contains(",")&&!name.contains("\n")&&!name.contains("\r")&&!name.contains(TAG),"节点或策略组名称无效");
                if(!Arrays.asList("direct","reject","pass","dns").contains(str(n.get("type")).toLowerCase(Locale.ROOT)))all.add(name);
            }
        }
        return all;
    }
    List<Residence> residences(){
        List<Residence> result=new ArrayList<>();
        if(!home.id.isEmpty())result.add(home);
        result.addAll(otherHomes.values());
        return result;
    }
    void validateHome(Residence item,boolean adding){
        item.validate();
        boolean exists=home.id.equals(item.id)||otherHomes.containsKey(item.id);
        require(adding!=exists,"住宅配置已变更，请重新打开");
        for(Residence old:residences()){
            require(old.id.equals(item.id)||!old.title().equalsIgnoreCase(item.title()),
                "已有同名配置，请填写不同的配置名称");
        }
    }
    void putHome(Residence item,boolean adding,boolean select){
        validateHome(item,adding);
        if(home.id.isEmpty()||home.id.equals(item.id))home=item;
        else{
            otherHomes.put(item.id,item);
            if(select)selectHome(item.id);
        }
    }
    void selectHome(String key){
        if(key.equals(home.id)&&!key.isEmpty())return;
        Residence item=otherHomes.get(key);
        require(item!=null,"住宅配置已移除，请重新选择");
        item.validate();
        otherHomes.remove(key);
        otherHomes.put(home.id,home);
        home=item;
    }
    void removeHome(String key){
        if(home.id.equals(key)){
            require(otherHomes.isEmpty(),"请先切换到其他住宅配置");
            require(!residential,"请先关闭住宅 IP");
            home=Residence.EMPTY;
        }else require(otherHomes.remove(key)!=null,"住宅配置已移除");
    }
    boolean hasOnly(){return policies.containsValue("only");}
    static boolean bypass(String name){
        return Arrays.asList("DIRECT","REJECT","REJECT-DROP","REJECT-NO-DROP","PASS","COMPATIBLE","DNS")
            .contains(name.toUpperCase(Locale.ROOT));
    }
    private final class Compiler {
        final boolean residential;
        final Map<String,Integer> uids;
        Compiler(boolean deny,Map<String,Integer> uids){
            this.residential=Profile.this.residential&&!deny;
            this.uids=uids;
        }
        final Map<String,Object> c=parse();
        final List<Object> nodes=new ArrayList<>(list(c.get("proxies")));
        final LinkedHashSet<String> names=names(c);
        final String primary=primaryGroup(c);
        final List<String> main=new ArrayList<>();
        String exitName;
        String exit(){
            if(exitName!=null)return exitName;
            String name=TAG+"exit_0";
            Map<String,Object> out=new LinkedHashMap<>();
            out.put("name",name);out.put("server",home.host);out.put("port",Integer.parseInt(home.port));
            out.put("type",home.protocol.equals("SOCKS5")?"socks5":"http");
            out.put("tls",home.protocol.equals("HTTPS"));out.put("udp",false);
            if(!home.user.isEmpty())out.put("username",home.user);
            if(!home.pass.isEmpty())out.put("password",home.pass);
            out.put("dialer-proxy",primary);
            nodes.add(out);exitName=name;return name;
        }
        // Trailing options follow the policy, including for nested logical rules.
        int target(String[] fields){
            int i=fields.length-1;
            while(i>1 && Arrays.asList("no-resolve","src").contains(fields[i].trim().toLowerCase(Locale.ROOT)))i--;
            require(i>=1,"订阅中有不完整的分流规则");
            return i;
        }
        List<String> rewrite(List<?> rules){
            List<String> result=new ArrayList<>();
            for(Object r:rules){
                String line=str(r);
                String[] f=line.split(",",-1);
                int i=target(f);
                String dest=f[i].trim();
                if(f[0].trim().equalsIgnoreCase("SUB-RULE")){
                    f[i]=TAG+"sub_"+dest;
                    result.add(String.join(",",f));
                }else if(names.contains(dest)){
                    f[i]=exit();result.add(String.join(",",f));
                    f[i]="REJECT";result.add(String.join(",",f));
                }else{
                    require(Arrays.asList("DIRECT","REJECT","REJECT-DROP","PASS","COMPATIBLE","REJECT-NO-DROP").contains(dest),
                        "规则目标无法安全改写，请检查订阅节点或策略组");
                    result.add(line);
                }
            }
            return result;
        }
        void validateRules(List<Object> rows,Set<String> targets){
            for(Object row:rows){
                require(row instanceof String,"分流规则必须为文本");
                String[] f=str(row).split(",",-1);
                int i=target(f);
                String kind=f[0].trim().toUpperCase(Locale.ROOT),dest=f[i].trim();
                require(!kind.isEmpty()&&!kind.equals("SCRIPT")&&!dest.isEmpty(),"分流规则格式有误或包含脚本");
                if(kind.equals("SUB-RULE"))require(map(c.get("sub-rules")).containsKey(dest),"分流子规则不存在");
                else require(bypass(dest)||targets.contains(dest),"规则中的节点或策略组不存在");
            }
        }
        void prepare(){
            // Only the VPN owns ingress. Do not expose listeners or control APIs from a subscription.
            c.keySet().retainAll(Arrays.asList("proxies","proxy-groups","proxy-providers","rule-providers",
                "rules","sub-rules","dns","hosts","sniffer","ipv6","tcp-concurrent","unified-delay",
                "global-client-fingerprint","keep-alive-interval","keep-alive-idle","disable-keep-alive"));
            c.put("allow-lan",false);c.put("mode","rule");c.put("log-level","silent");
            c.put("geo-auto-update",false);c.put("find-process-mode","always");
            if(c.get("dns") instanceof Map)map(c.get("dns")).remove("listen");
            for(String section:new String[]{"proxy-providers","rule-providers"}){
                for(Object value:map(c.get(section)).values()){
                    Map<String,Object> provider=map(value);
                    String type=str(provider.get("type"));
                    require(type.equals("inline")||type.equals("http")&&str(provider.get("url")).startsWith("https://"),
                        "远程规则和节点提供器需使用 HTTPS 或内嵌数据");
                    if(type.equals("http"))Sources.key(str(provider.get("url")));
                    else if(section.equals("proxy-providers"))validateNodes(list(provider.get("payload")));
                    provider.remove("path");
                }
            }
            if(residential)home.validate();
            if(list(c.get("proxy-groups")).isEmpty() && (!names.isEmpty()||!map(c.get("proxy-providers")).isEmpty())){
                Map<String,Object> group=new LinkedHashMap<>();
                group.put("name",TAG+"select");group.put("type","select");
                if(!names.isEmpty())group.put("proxies",new ArrayList<>(names));
                if(!map(c.get("proxy-providers")).isEmpty())group.put("use",new ArrayList<>(map(c.get("proxy-providers")).keySet()));
                List<Object> groups=new ArrayList<>(list(c.get("proxy-groups")));
                groups.add(group);c.put("proxy-groups",groups);names.add(TAG+"select");
            }
            require(!names.isEmpty(),"未找到可用的前置节点");
            Set<String> targets=new HashSet<>(names);
            for(Object node:nodes)targets.add(str(map(node).get("name")));
            for(Object row:list(c.get("proxy-groups"))){
                Map<String,Object> group=map(row);
                require(Arrays.asList("select","url-test","fallback","load-balance","relay","smart").contains(group.get("type")),
                    "策略组类型无效或暂不支持");
                for(Object member:list(group.get("proxies")))
                    require(member instanceof String&&(targets.contains(member)||bypass(str(member))),"策略组中的节点不存在");
                for(Object provider:list(group.get("use")))
                    require(map(c.get("proxy-providers")).containsKey(provider),"策略组引用的节点提供器不存在");
            }
            validateRules(list(c.get("rules")),targets);
            for(Object rows:map(c.get("sub-rules")).values())validateRules(list(rows),targets);
            for(Object line:list(c.get("rules")))main.add(str(line));
            if(main.isEmpty()){
                // Preserve the subscription's implicit route for non-residential traffic.
                main.add("MATCH,"+(names.contains(TAG+"select")?TAG+"select":names.iterator().next()));
            }else{
                String[] last=main.get(main.size()-1).split(",");
                if(last.length!=2||!(last[0].equalsIgnoreCase("MATCH")||last[0].equalsIgnoreCase("FINAL")))
                    main.add("MATCH,DIRECT");
            }
            if(residential)require(!primary.isEmpty()&&names.contains(primary),"没有可用的首页策略组，请检查订阅");
            // Prevent include-all groups from recursively including their own residential exits.
            if(residential)for(Object o:list(c.get("proxy-groups"))){
                Map<String,Object> group=map(o);
                if(Boolean.TRUE.equals(group.get("include-all"))||Boolean.TRUE.equals(group.get("include-all-proxies"))){
                    String old=str(group.get("exclude-filter"));
                    group.put("exclude-filter",(old.isEmpty()?"":old+"|")+"^"+TAG);
                }
            }
        }
        Map<String,Object> compile(){
            prepare();
            List<String> rules=new ArrayList<>();
            Map<String,Object> subs=new LinkedHashMap<>(map(c.get("sub-rules")));
            // UID survives a missing process name. A shared UID takes the stricter policy.
            Set<Integer> protectedIds=new LinkedHashSet<>();
            for(Map.Entry<String,String> a:policies.entrySet()){
                Integer uid=uids.get(a.getKey());
                if("only".equals(a.getValue()) && uid!=null && uid>0 && protectedIds.add(uid)){
                    if(residential)rules.add("UID,"+uid+","+exit());
                    rules.add("UID,"+uid+",REJECT");
                }
            }
            for(Map.Entry<String,String> a:policies.entrySet()){
                String pkg=a.getKey();
                require(pkg.matches("[A-Za-z0-9_.]+"),"应用包名无效");
                String cond="PROCESS-NAME,"+pkg;
                if("only".equals(a.getValue())){
                    if(residential)rules.add(cond+","+exit());
                    rules.add(cond+",REJECT");
                }else if("original".equals(a.getValue())&&residential){
                    subs.put(ORIGINAL,main);
                    rules.add("SUB-RULE,("+cond+"),"+ORIGINAL);
                    rules.add(cond+",REJECT");
                }
            }
            if(!residential)rules.addAll(main);
            else if(global){
                for(String net:new String[]{"127.0.0.0/8","10.0.0.0/8","172.16.0.0/12","192.168.0.0/16","169.254.0.0/16","::1/128","fc00::/7","fe80::/10"})
                    rules.add((net.contains(":")?"IP-CIDR6,":"IP-CIDR,")+net+",DIRECT,no-resolve");
                rules.add("NETWORK,TCP,"+exit());
                rules.add("MATCH,REJECT");
            }else{
                for(Map.Entry<String,Object> sub:map(c.get("sub-rules")).entrySet())
                    subs.put(TAG+"sub_"+sub.getKey(),rewrite(list(sub.getValue())));
                rules.addAll(rewrite(main));
            }
            c.put("rules",rules);c.put("proxies",nodes);
            if(!subs.isEmpty())c.put("sub-rules",subs);
            return c;
        }
    }
    static final class Plan {
        final String payload,front;
        final boolean group;
        Plan(String payload,String front,boolean group){this.payload=payload;this.front=front;this.group=group;}
    }
    Plan plan(boolean deny,Map<String,Integer> uids){
        return plan(deny,uids,null);
    }
    Plan plan(boolean deny,Map<String,Integer> uids,ProbeClient.Gate gate){
        Compiler compiler=new Compiler(deny,uids);
        Map<String,Object> config=compiler.compile();
        if(gate!=null)gate.install(config,compiler.primary,compiler.residential?compiler.exit():null);
        return new Plan(dump(config),compiler.primary,!compiler.primary.isEmpty());
    }
    String compile(){return plan(false,Collections.emptyMap()).payload;}
}
