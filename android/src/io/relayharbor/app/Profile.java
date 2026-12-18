package io.relayharbor.app;


import java.util.*;
import org.yaml.snakeyaml.*;
import org.yaml.snakeyaml.constructor.SafeConstructor;

/** The imported subscription remains unchanged. Compile from a fresh copy on every apply. */
@SuppressWarnings("unchecked")
final class Profile extends Subscription {
    static final String TAG = "__RelayHarbor_", ORIGINAL = TAG+"original";
    static final int LIMIT = 6*1024*1024;
    String host="",port="1080",protocol="SOCKS5",user="",pass="";
    boolean residential, global;
    final Map<String,String> policies=new LinkedHashMap<>();
    final Map<String,Subscription> saved=new LinkedHashMap<>();

    Subscription get(String key){
        Subscription item=id.equals(key)&&!id.isEmpty()?this:saved.get(key);
        require(item!=null,"订阅已变更，请重新选择");
        return item;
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
        String candidate=base;
        Set<String> names=new HashSet<>();
        if(!id.isEmpty())names.add(title());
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
    }
    void indexNodes(){
        preview.clear();
        if(yaml.isEmpty())return;
        Map<String,Object> cfg=parse();
        List<Object> groups=list(cfg.get("proxy-groups"));
        if(groups.isEmpty()){
            List<String> keys=new ArrayList<>(names(cfg));
            if(!keys.isEmpty())preview.put(TAG+"select",keys);
        }
        for(Object row:groups){
            Map<String,Object> group=map(row);
            if(!"select".equals(group.get("type"))||Boolean.TRUE.equals(group.get("hidden")))continue;
            List<String> keys=new ArrayList<>();
            for(Object key:list(group.get("proxies")))keys.add(str(key));
            if(!keys.isEmpty())preview.put(str(group.get("name")),keys);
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
            check(e.getValue(),seen,depth+1);
        }
        seen.put(o,true);
    }
    Map<String,Object> parse(){
        require(!yaml.isEmpty(),"请先导入 Clash 订阅");
        require(yaml.length()<=LIMIT&&!yaml.contains(TAG),"配置过大或包含保留名称");
        Object o=reader().load(yaml);
        check(o,new IdentityHashMap<>(),0);
        Map<String,Object> cfg=map(o);
        require(!list(cfg.get("proxies")).isEmpty()||!map(cfg.get("proxy-providers")).isEmpty(),
            "未找到节点，请使用 Clash Meta 格式订阅或 YAML 文件");
        return cfg;
    }
    static LinkedHashSet<String> names(Map<String,Object> cfg){
        LinkedHashSet<String> all=new LinkedHashSet<>();
        for(String section:new String[]{"proxy-groups","proxies"}){
            for(Object obj:list(cfg.get(section))){
                Map<String,Object> n=map(obj);
                String name=str(n.get("name"));
                require(!name.isEmpty()&&!name.contains(",")&&!name.contains("\n"),"节点或策略组名称无效");
                if(!Arrays.asList("direct","reject","pass","dns").contains(str(n.get("type")).toLowerCase(Locale.ROOT)))all.add(name);
            }
        }
        return all;
    }
    void validateResidential(){
        require(!host.isEmpty() && !host.matches(".*[\\s/@?#].*") && (!host.contains(":")||host.indexOf(':')!=host.lastIndexOf(':')),"请填写主机名或 IP，端口请单独填写");
        require(port.matches("[0-9]{1,5}")&&Integer.parseInt(port)>0&&Integer.parseInt(port)<=65535,"端口范围为 1 至 65535");
        require(Arrays.asList("SOCKS5","HTTP","HTTPS").contains(protocol),"请选择住宅协议");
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
        final Map<String,String> exits=new LinkedHashMap<>();
        final List<String> main=new ArrayList<>();
        String fallback;
        String exit(String target){
            if(exits.containsKey(target))return exits.get(target);
            String name=TAG+"exit_"+exits.size();
            Map<String,Object> out=new LinkedHashMap<>();
            out.put("name",name);out.put("server",host);out.put("port",Integer.parseInt(port));
            out.put("type",protocol.equals("SOCKS5")?"socks5":"http");
            out.put("tls",protocol.equals("HTTPS"));out.put("udp",false);
            if(!user.isEmpty())out.put("username",user);
            if(!pass.isEmpty())out.put("password",pass);
            out.put("dialer-proxy",target);
            nodes.add(out);exits.put(target,name);return name;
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
                    f[i]=exit(dest);result.add(String.join(",",f));
                    f[i]="REJECT";result.add(String.join(",",f));
                }else{
                    require(Arrays.asList("DIRECT","REJECT","REJECT-DROP","PASS","COMPATIBLE","REJECT-NO-DROP").contains(dest),
                        "规则目标无法安全改写，请检查订阅节点或策略组");
                    result.add(line);
                }
            }
            return result;
        }
        void prepare(){
            // Only the VPN owns ingress. Do not expose listeners or control APIs from a subscription.
            for(String key:new ArrayList<>(c.keySet())){
                if(key.startsWith("external-")||key.endsWith("-port")||Arrays.asList(
                    "port","allow-lan","bind-address","listeners","tun","secret","hosts-file",
                    "authentication","tunnels","iptables","routing-mark","interface-name","profile",
                    "geox-url","geo-auto-update","experimental","clash-for-android").contains(key)) c.remove(key);
            }
            c.put("allow-lan",false);c.put("mode","rule");c.put("log-level","silent");
            c.put("geo-auto-update",false);c.put("find-process-mode","always");
            if(c.get("dns") instanceof Map)map(c.get("dns")).remove("listen");
            for(String section:new String[]{"proxy-providers","rule-providers"}){
                for(Object value:map(c.get(section)).values()){
                    Map<String,Object> provider=map(value);
                    String type=str(provider.get("type"));
                    require(type.equals("inline")||type.equals("http")&&str(provider.get("url")).startsWith("https://"),
                        "远程规则和节点提供器需使用 HTTPS 或内嵌数据");
                    provider.remove("path");
                }
            }
            if(residential)validateResidential();
            if(list(c.get("proxy-groups")).isEmpty() && (!names.isEmpty()||!map(c.get("proxy-providers")).isEmpty())){
                Map<String,Object> group=new LinkedHashMap<>();
                group.put("name",TAG+"select");group.put("type","select");
                if(!names.isEmpty())group.put("proxies",new ArrayList<>(names));
                if(!map(c.get("proxy-providers")).isEmpty())group.put("use",new ArrayList<>(map(c.get("proxy-providers")).keySet()));
                List<Object> groups=new ArrayList<>(list(c.get("proxy-groups")));
                groups.add(group);c.put("proxy-groups",groups);names.add(TAG+"select");
            }
            require(!names.isEmpty(),"未找到可用的前置节点");
            for(Object line:list(c.get("rules"))){
                require(line instanceof String,"分流规则必须为文本");
                main.add(str(line));
            }
            fallback=names.contains(TAG+"select")?TAG+"select":names.iterator().next();
            if(!main.isEmpty()){
                String[] last=main.get(main.size()-1).split(",");
                if(last.length==2 && (last[0].equalsIgnoreCase("MATCH")||last[0].equalsIgnoreCase("FINAL"))){
                    if(names.contains(last[1].trim()))fallback=last[1].trim();
                }else main.add("MATCH,DIRECT");
            }else main.add("MATCH,"+fallback);
            if(residential&&!front.isEmpty()){
                require(names.contains(front),"前置已从订阅移除，请重新选择");
                fallback=front;
            }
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
                    if(residential)rules.add("UID,"+uid+","+exit(fallback));
                    rules.add("UID,"+uid+",REJECT");
                }
            }
            for(Map.Entry<String,String> a:policies.entrySet()){
                String pkg=a.getKey();
                require(pkg.matches("[A-Za-z0-9_.]+"),"应用包名无效");
                String cond="PROCESS-NAME,"+pkg;
                if("only".equals(a.getValue())){
                    if(residential)rules.add(cond+","+exit(fallback));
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
                rules.add("NETWORK,TCP,"+exit(fallback));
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
        Compiler compiler=new Compiler(deny,uids);
        Map<String,Object> config=compiler.compile();
        boolean group=false;
        for(Object o:list(config.get("proxy-groups")))
            if(compiler.fallback.equals(map(o).get("name")))group=true;
        return new Plan(dump(config),compiler.fallback,group);
    }
    String compile(){return plan(false,Collections.emptyMap()).payload;}
}
