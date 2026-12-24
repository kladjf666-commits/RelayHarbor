package io.relayharbor.app;

import java.io.*;
import java.net.URI;
import java.nio.*;
import java.nio.charset.*;
import java.util.*;
import java.util.regex.Pattern;
import static io.relayharbor.app.Profile.*;

/** Pure, bounded import. Only fixed messages reach the UI. */
final class Links {
    private static final Pattern SCHEME=Pattern.compile("(?i)^[a-z][a-z0-9+.-]{0,23}://");
    private static final Pattern CONTROL=Pattern.compile("[\\p{Cc}\\p{Zl}\\p{Zp}]");
    static final int MAX_NODES=4096;
    static String utf8(byte[] bytes){
        try{
            String s=StandardCharsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(bytes)).toString();
            return s.startsWith("\ufeff")?s.substring(1):s;
        }catch(CharacterCodingException e){throw new Problem("订阅内容不是有效的 UTF-8 文本");}
    }
    static String base64(String s){
        return utf8(Base64.getDecoder().decode(s.replace('-','+').replace('_','/')));
    }
    static String decode(String s){
        ByteArrayOutputStream out=new ByteArrayOutputStream();
        byte[] bytes=s.getBytes(StandardCharsets.UTF_8);
        for(int i=0;i<bytes.length;i++){
            if(bytes[i]!='%')out.write(bytes[i]);
            else{
                check(i+2<bytes.length);
                int a=Character.digit(bytes[++i],16),b=Character.digit(bytes[++i],16);
                check(a>=0&&b>=0);
                out.write(a*16+b);
            }
        }
        return safe(utf8(out.toByteArray()));
    }
    static String unpack(String input){
        require(input.length()<=LIMIT&&input.getBytes(StandardCharsets.UTF_8).length<=LIMIT,"订阅超过 6 MB");
        String source=input.startsWith("\ufeff")?input.substring(1):input;
        String trimmed=source.trim();
        if(!trimmed.isEmpty()&&!trimmed.contains(":")&&!trimmed.startsWith("<")){
            try{
                source=base64(trimmed.replaceAll("\\s+",""));
                trimmed=source.trim();
                require(trimmed.contains(":")||trimmed.startsWith("<"),"Base64 内容无效");
            }catch(IllegalArgumentException e){throw new Problem("Base64 解码失败，或内容不是单层订阅");}
        }
        require(!trimmed.isEmpty(),"订阅内容为空");
        require(!trimmed.startsWith("<"),"订阅返回的是网页，请检查地址或登录状态");
        List<Map<String,Object>> nodes=new ArrayList<>();
        Set<String> used=new HashSet<>();
        Map<String,Integer> counts=new HashMap<>();
        try(BufferedReader reader=new BufferedReader(new StringReader(source))){
            int number=0;
            for(String line;(line=reader.readLine())!=null;){
                number++;line=line.trim();
                if(line.isEmpty()||line.startsWith("#"))continue;
                if(nodes.isEmpty()&&!SCHEME.matcher(line).find())return source;
                require(nodes.size()<MAX_NODES,"节点数量超过 4096");
                require(line.length()<=16384,"第 "+number+" 行节点链接过长");
                try{
                    Map<String,Object> n=parseLink(line);
                    String base=str(n.get("name")).replace(',','，');
                    if(base.isEmpty())base=String.format(Locale.ROOT,"%s %02d",str(n.get("type")).toUpperCase(Locale.ROOT),number);
                    String name=base;
                    while(!used.add(name))name=base+" ("+counts.merge(base,2,(a,b)->a+1)+")";
                    n.put("name",name);nodes.add(n);
                }catch(RuntimeException e){throw new Problem("第 "+number+" 行节点链接无效或协议、参数暂不支持");}
            }
        }catch(IOException e){throw new Problem("节点列表读取失败");}
        return dump(Collections.singletonMap("proxies",nodes));
    }
    private static void check(boolean ok){if(!ok)throw new IllegalArgumentException();}
    private static String safe(String value){check(!CONTROL.matcher(value).find());return value;}
    private static boolean flag(String s){
        if(s.equals("1")||s.equalsIgnoreCase("true"))return true;
        check(s.equals("0")||s.equalsIgnoreCase("false"));return false;
    }
    private static String take(Map<String,String> p,String key,String fallback){
        String value=p.remove(key);
        return value==null||value.isEmpty()?fallback:value;
    }
    private static Map<String,Object> parseLink(String line){
        check(SCHEME.matcher(safe(line)).find());
        int colon=line.indexOf(':');
        String type=line.substring(0,colon).toLowerCase(Locale.ROOT);
        if(type.equals("hy2"))type="hysteria2";
        check(Arrays.asList("ss","vmess","vless","trojan","hysteria2").contains(type));
        String[] body=line.substring(colon+3).split("#",2);
        String name=body.length==2?decode(body[1]).trim():"";
        Map<String,Object> n=new LinkedHashMap<>();
        Map<String,String> p=new LinkedHashMap<>();
        n.put("type",type);
        if(type.equals("vmess")){
            String json=base64(body[0]).trim();
            check(json.startsWith("{")&&json.endsWith("}"));
            Map<String,Object> fields=map(reader().load(json));
            check(Arrays.asList("v ps add port id aid scy net type host path tls sni alpn fp allowInsecure".split(" ")).containsAll(fields.keySet()));
            for(Map.Entry<String,Object> field:fields.entrySet()){
                Object v=field.getValue();
                check(v instanceof String||v instanceof Integer||v instanceof Long);
                p.put(field.getKey(),safe(v.toString()));
            }
            p.remove("v");
            String alias=p.remove("ps");
            if(name.isEmpty()&&alias!=null)name=alias;
            n.put("server",p.remove("add"));n.put("port",Integer.parseInt(p.remove("port")));
            n.put("uuid",p.remove("id"));check(!str(n.get("uuid")).isEmpty());
            n.put("alterId",Integer.parseInt(take(p,"aid","0")));n.put("cipher",take(p,"scy","auto"));
            p.put("headerType",take(p,"type","none"));p.put("type",take(p,"net","tcp"));
            p.put("security",take(p,"tls","none"));
            if(p.get("type").equals("grpc"))p.put("serviceName",take(p,"path",""));
        }else{
            String[] parts=body[0].split("\\?",2);
            if(parts.length==2){
                String[] pairs=parts[1].split("&",-1);check(pairs.length<=48);
                for(String pair:pairs){
                    int pos=pair.indexOf('=');check(pos>0);
                    check(p.put(decode(pair.substring(0,pos)),decode(pair.substring(pos+1)))==null);
                }
            }
            String authority=parts[0];
            if(type.equals("ss")&&!authority.contains("@"))authority=safe(base64(authority));
            int at=authority.lastIndexOf('@');check(at>0);
            String auth=decode(authority.substring(0,at));
            URI uri=URI.create("proxy://"+authority.substring(at+1));
            check(uri.getHost()!=null&&uri.getUserInfo()==null&&uri.getPort()>0&&uri.getPort()<=65535
                &&uri.getQuery()==null&&uri.getFragment()==null&&Arrays.asList("","/").contains(uri.getRawPath()));
            n.put("server",uri.getHost().replace("[","").replace("]",""));n.put("port",uri.getPort());
            if(type.equals("ss")){
                if(!auth.contains(":"))auth=safe(base64(auth));
                int cut=auth.indexOf(':');check(cut>0&&cut<auth.length()-1);
                n.put("cipher",auth.substring(0,cut));n.put("password",auth.substring(cut+1));
            }else n.put(type.equals("vless")?"uuid":"password",auth);
        }
        if(type.equals("hysteria2")){
            if(p.containsKey("obfs")){
                check("salamander".equals(p.get("obfs"))&&!str(p.get("obfs-password")).isEmpty());
                n.put("obfs",p.remove("obfs"));n.put("obfs-password",p.remove("obfs-password"));
            }
        }else if(!type.equals("ss"))transport(type,n,p);
        if(!type.equals("ss")){
            if(p.containsKey("sni"))n.put(type.equals("vmess")||type.equals("vless")?"servername":"sni",p.remove("sni"));
            if(p.containsKey("alpn"))n.put("alpn",Arrays.asList(p.remove("alpn").split(",")));
            if(p.containsKey("fp"))n.put("client-fingerprint",p.remove("fp"));
            for(String k:new String[]{"allowInsecure","insecure","skip-cert-verify"})if(p.containsKey(k))check(!flag(p.remove(k)));
        }
        if(p.containsKey("udp"))n.put("udp",flag(p.remove("udp")));
        for(String v:p.values())check(v.isEmpty());
        n.put("name",name);
        return n;
    }
    private static void transport(String type,Map<String,Object> n,Map<String,String> p){
        String net=take(p,"type","tcp");
        check(take(p,"headerType","none").equals("none"));
        if(!net.equals("tcp")){
            Map<String,Object> opts=new LinkedHashMap<>();
            if(net.equals("grpc")){
                check(take(p,"mode","gun").equals("gun"));
                opts.put("grpc-service-name",take(p,"serviceName",""));
            }else{
                check(net.equals("ws")||net.equals("h2"));
                opts.put("path",take(p,"path","/"));
                String host=take(p,"host","");
                if(!host.isEmpty()){
                    if(net.equals("ws"))opts.put("headers",Collections.singletonMap("Host",host));
                    else opts.put("host",Arrays.asList(host.split(",")));
                }
            }
            n.put("network",net);n.put(net+"-opts",opts);
        }
        String security=take(p,"security",type.equals("trojan")?"tls":"none");
        check(Arrays.asList("none","tls","reality").contains(security));
        if(type.equals("trojan"))check(security.equals("tls"));
        else if(!security.equals("none"))n.put("tls",true);
        if(security.equals("reality")){
            check(type.equals("vless")&&!str(p.get("pbk")).isEmpty()&&!str(p.get("sni")).isEmpty()&&take(p,"spx","/").equals("/"));
            Map<String,String> opts=new LinkedHashMap<>();
            opts.put("public-key",p.remove("pbk"));opts.put("short-id",take(p,"sid",""));
            n.put("reality-opts",opts);
        }
        if(type.equals("vless")){
            check(take(p,"encryption","none").equals("none"));
            if(p.containsKey("flow"))n.put("flow",p.remove("flow"));
        }
    }
}
