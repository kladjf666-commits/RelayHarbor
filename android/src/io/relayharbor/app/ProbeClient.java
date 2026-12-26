package io.relayharbor.app;

import java.net.*;
import java.io.*;
import java.util.*;
import java.util.concurrent.*;
import javax.net.ssl.*;
import java.nio.charset.StandardCharsets;

/** Bounded, cookie-free requests. No redirects, credentials from URLs or raw peer messages in results. */
final class ProbeClient {
    static final String CF="https://cp.cloudflare.com/generate_204", GOOGLE="https://www.gstatic.com/generate_204";
    static final String IP="https://ipinfo.io/json";
    static final String FRONT="front", HOME="home", POLICY="policy";
    static final String[] SITES={"chatgpt.com","claude.ai","gemini.google.com","www.youtube.com","www.cloudflare.com","example.com"};
    static final ScheduledExecutorService timer=Executors.newSingleThreadScheduledExecutor(r->{
        Thread t=new Thread(r,"probe-deadline");t.setDaemon(true);return t;
    });
    static final class Gate {
        final int port;
        private final String pass=UUID.randomUUID().toString();
        Gate()throws IOException{
            try(ServerSocket s=new ServerSocket(0,1,InetAddress.getByName("127.0.0.1"))){port=s.getLocalPort();}
        }
        void install(Map<String,Object> cfg,String primary,String exit){
            cfg.put("port",port);cfg.put("allow-lan",false);cfg.put("bind-address","127.0.0.1");
            cfg.put("authentication",Arrays.asList(FRONT+":"+pass,HOME+":"+pass,POLICY+":"+pass));
            List<Object> rules=Profile.list(cfg.get("rules"));
            rules.addAll(0,Arrays.asList("IN-USER,front,"+(primary.isEmpty()?"REJECT":primary),
                "IN-USER,front,REJECT","IN-USER,home,"+(exit==null?"REJECT":exit),"IN-USER,home,REJECT"));
        }
        String auth(String route){
            if(route.isEmpty())return "";
            return "Proxy-Authorization: Basic "+Base64.getEncoder().encodeToString((route+":"+pass).getBytes(StandardCharsets.US_ASCII))+"\r\n";
        }
    }
    static final class Result {
        final String stage,host,body;
        final int code,ms;
        final boolean timeout;
        Result(String stage,String host,int code,long start,boolean timeout,String body){
            this.stage=stage;this.host=host;this.code=code;this.timeout=timeout;this.body=body;
            ms=(int)Math.max(1,(System.nanoTime()-start)/1000000);
        }
        boolean completed(){return code>0&&!stage.equals("CONNECT");}
        boolean reachable(){return healthy()||completed()&&code==403;}
        boolean healthy(){return completed()&&code==204;}
        int latency(){return healthy()?ms:timeout?-2:-1;}
        String summary(){
            return stage+" · "+(timeout?"超时":code==0?"失败":String.valueOf(code))+" · "+ms+" ms";
        }
    }
    static String line(InputStream in)throws IOException{
        return line(in,4096);
    }
    private static String line(InputStream in,int limit)throws IOException{
        StringBuilder s=new StringBuilder();
        while(s.length()<limit){
            int b=in.read();
            if(b<0)throw new EOFException();
            if(b=='\n')return s.toString();
            if(b!='\r')s.append((char)b);
        }
        throw new IOException();
    }
    private static int headers(InputStream in,Map<String,String> attrs)throws IOException{
        String[] first=line(in).split(" ",3);
        if(!first[0].startsWith("HTTP/")||first.length<2||!first[1].matches("[1-5][0-9]{2}"))throw new IOException();
        // GitHub release redirects include a Content-Security-Policy above 4 KiB.
        int remaining=64*1024;
        for(int n=0;n<100;n++){
            String h=line(in,Math.min(16384,remaining));
            remaining-=h.length()+2;
            if(h.isEmpty())return Integer.parseInt(first[1]);
            int colon=h.indexOf(':');
            if(colon>0)attrs.put(h.substring(0,colon).toLowerCase(Locale.ROOT),h.substring(colon+1).trim());
        }
        throw new IOException();
    }
    private static String body(InputStream in,Map<String,String> headers,int maxBytes)throws IOException{
        ByteArrayOutputStream bytes=new ByteArrayOutputStream();
        transfer(in,headers,maxBytes,bytes);
        return bytes.toString("UTF-8");
    }
    interface Response {
        void read(int status,Map<String,String> headers,InputStream in)throws IOException;
    }
    static void transfer(InputStream in,Map<String,String> headers,int maxBytes,OutputStream out)throws IOException{
        boolean chunked="chunked".equalsIgnoreCase(headers.get("transfer-encoding"));
        boolean untilEof=!chunked&&!headers.containsKey("content-length");
        int total=0;
        byte[] block=new byte[8192];
        do{
            int count=chunked?Integer.parseInt(line(in).split(";",2)[0],16):
                untilEof?maxBytes:Integer.parseInt(headers.get("content-length"));
            if(count<0||count>maxBytes-total)throw new IOException();
            if(count==0)break;
            while(count>0){
                int n=in.read(block,0,Math.min(count,block.length));
                if(n<0){
                    if(!untilEof)throw new EOFException();
                    break;
                }
                out.write(block,0,n);count-=n;total+=n;
            }
            if(chunked&&!line(in).isEmpty())throw new IOException();
            if(untilEof&&count==0&&in.read()!=-1)throw new IOException();
        }while(chunked);
    }
    static void close(Socket socket){try{socket.close();}catch(IOException ignored){}}
    static final class Job {
        private volatile Socket current;
        private volatile boolean cancelled;
        void cancel(){cancelled=true;Socket s=current;if(s!=null)close(s);}
        boolean stopped(){return cancelled;}
        Result send(Gate gate,String route,String url,boolean get,int limit){
            return send(gate,route,url,get,limit,16384);
        }
        Result send(Gate gate,String route,String url,boolean get,int limit,int maxBytes){
            return send(gate,route,url,get,limit,maxBytes,null);
        }
        Result send(Gate gate,String route,String url,boolean get,int limit,int maxBytes,Response response){
            int idle=Math.min(limit,20000);
            long start=System.nanoTime();
            String stage="地址",host="";
            Socket raw=new Socket(Proxy.NO_PROXY);
            current=raw;
            ScheduledFuture<?> deadline=timer.schedule(()->close(raw),limit,TimeUnit.MILLISECONDS);
            try{
                URI u=URI.create(url);
                String scheme=u.getScheme().toLowerCase(Locale.ROOT);
                boolean tls=scheme.equals("https")||scheme.equals("wss"),ws=scheme.startsWith("ws");
                if(!Arrays.asList("https","http","wss","ws").contains(scheme)||u.getHost()==null||u.getUserInfo()!=null||
                    u.getFragment()!=null||u.getPort()>65535||u.getPort()==0||url.length()>(response==null?2048:4096))throw new IOException();
                host=u.getHost();
                int port=u.getPort()>0?u.getPort():tls?443:80;
                String dest=host+":"+port;
                String path=u.getRawPath().isEmpty()?"/":u.getRawPath();
                if(u.getRawQuery()!=null)path+="?"+u.getRawQuery();
                if(cancelled||gate==null&&!route.isEmpty())throw new IOException();
                stage="CONNECT";
                raw.setSoTimeout(idle);
                if(gate==null)raw.connect(new InetSocketAddress(host,port),idle);
                else{
                    raw.connect(new InetSocketAddress("127.0.0.1",gate.port),Math.min(1200,limit));
                    String req="CONNECT "+dest+" HTTP/1.1\r\nHost: "+dest+"\r\n"+gate.auth(route)+"\r\n";
                    raw.getOutputStream().write(req.getBytes(StandardCharsets.US_ASCII));
                    int status=headers(raw.getInputStream(),new HashMap<>());
                    if(status!=200)return new Result(stage,host,status,start,false,"");
                }
                Socket s=raw;
                if(tls){
                    stage="TLS";
                    SSLSocket ssl=(SSLSocket)((SSLSocketFactory)SSLSocketFactory.getDefault()).createSocket(raw,host,port,true);
                    SSLParameters params=ssl.getSSLParameters();params.setEndpointIdentificationAlgorithm("HTTPS");
                    ssl.setSSLParameters(params);ssl.setSoTimeout(idle);ssl.startHandshake();s=ssl;
                }
                stage=ws?"WebSocket":get?"GET":"HEAD";
                String key="";
                if(ws){
                    byte[] nonce=new byte[16];new java.security.SecureRandom().nextBytes(nonce);
                    key=Base64.getEncoder().encodeToString(nonce);
                }
                String request=(ws||get?"GET ":"HEAD ")+path+" HTTP/1.1\r\nHost: "+(u.getPort()<0?host:dest)+
                    "\r\nUser-Agent: RelayHarbor-Android\r\nAccept-Encoding: identity\r\n"+
                    (ws?"Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: "+key+"\r\n":"Connection: close\r\n")+"\r\n";
                s.getOutputStream().write(request.getBytes(StandardCharsets.US_ASCII));
                Map<String,String> attrs=new HashMap<>();
                InputStream in=new BufferedInputStream(s.getInputStream());
                int status=headers(in,attrs);
                if(ws&&status==101){
                    String expected=Base64.getEncoder().encodeToString(java.security.MessageDigest.getInstance("SHA-1")
                        .digest((key+"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").getBytes(StandardCharsets.US_ASCII)));
                    if(!Arrays.asList(attrs.getOrDefault("connection","").toLowerCase(Locale.ROOT).split("\\s*,\\s*")).contains("upgrade")||
                        !expected.equals(attrs.get("sec-websocket-accept"))||!"websocket".equalsIgnoreCase(attrs.get("upgrade")))throw new IOException();
                }
                if(response!=null)response.read(status,attrs,in);
                return new Result(stage,host,status,start,false,response==null&&get&&status==200?body(in,attrs,maxBytes):"");
            }catch(Exception e){
                return new Result(stage,host,0,start,e instanceof SocketTimeoutException||deadline.isDone()||
                    System.nanoTime()-start>=limit*1000000L,"");
            }finally{deadline.cancel(false);close(raw);current=null;}
        }
        Result health(Gate gate,String route,String first,String second){
            Result r=send(gate,route,first,false,4000);
            if(r.healthy()||cancelled)return r;
            Result alt=send(gate,route,second,false,4000);
            return alt.healthy()||!r.reachable()?alt:r;
        }
    }
}
