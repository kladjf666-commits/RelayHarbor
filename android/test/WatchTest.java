package io.relayharbor.app;

import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.*;

/** No public network. Simulates the HTTP CONNECT interface owned by the local core. */
public final class WatchTest {
    static ProbeClient.Result reply(String url,int limit,boolean connect,String response)throws Exception{
        ProbeClient.Gate gate=new ProbeClient.Gate();
        try(ServerSocket local=new ServerSocket(gate.port,1,InetAddress.getByName("127.0.0.1"))){
            local.setSoTimeout(2500);
            FutureTask<Void> peer=new FutureTask<>(()->{
                try(Socket s=local.accept()){
                    s.setSoTimeout(2000);
                    InputStream in=s.getInputStream();OutputStream out=s.getOutputStream();
                    assert ProbeClient.line(in).startsWith("CONNECT example.com:");
                    boolean auth=false;
                    for(String line;!(line=ProbeClient.line(in)).isEmpty();)
                        if(line.startsWith("Proxy-Authorization: Basic "))auth=true;
                    assert auth;
                    if(connect){
                        out.write("HTTP/1.1 200 OK\r\n\r\n".getBytes(StandardCharsets.US_ASCII));
                        if(url.startsWith("https:")){in.read();return null;}
                        String method=ProbeClient.line(in);
                        assert method.startsWith(url.startsWith("ws:")?"GET ":"HEAD ");
                        for(String line;!(line=ProbeClient.line(in)).isEmpty();){
                            assert !line.startsWith("Proxy-Authorization:");
                            if(line.startsWith("Sec-WebSocket-Key: ")){
                                String key=line.substring(19)+"258EAFA5-E914-47DA-95CA-C5AB0DC85B11";
                                String accept=Base64.getEncoder().encodeToString(java.security.MessageDigest.getInstance("SHA-1")
                                    .digest(key.getBytes(StandardCharsets.US_ASCII)));
                                out.write(("HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: websocket\r\nSec-WebSocket-Accept: "+accept+"\r\n\r\n").getBytes(StandardCharsets.US_ASCII));
                                return null;
                            }
                        }
                    }
                    if(response==null){in.read();return null;}
                    out.write(("HTTP/1.1 "+response+"\r\n\r\n").getBytes(StandardCharsets.US_ASCII));
                }
                return null;
            });
            new Thread(peer).start();
            ProbeClient.Result r=new ProbeClient.Job().send(gate,"front",url,false,limit);
            peer.get(5,TimeUnit.SECONDS);
            return r;
        }
    }
    public static void main(String[] args)throws Exception{
        Watch w=new Watch();w.reset(0);
        assert w.delay(0)==30000;
        assert w.front(false,false,30000)==Watch.Action.WAIT;
        assert w.front(true,false,60000)==Watch.Action.SEARCH;
        assert w.exhausted(false,60000)==Watch.Action.WAIT;
        assert w.front(true,false,74999)==Watch.Action.WAIT;
        assert w.front(true,false,75000)==Watch.Action.SEARCH;
        assert w.exhausted(false,75000)==Watch.Action.KEEP;
        assert w.front(true,false,105000)==Watch.Action.SEARCH;
        assert w.exhausted(true,105000)==Watch.Action.WAIT;
        assert w.front(true,true,120000)==Watch.Action.WAIT;
        assert w.front(true,false,150000)==Watch.Action.SEARCH;
        assert w.exhausted(true,150000)==Watch.Action.WAIT;
        assert w.front(true,false,165000)==Watch.Action.SEARCH;
        assert w.exhausted(true,165000)==Watch.Action.OTHER;
        w.switched(165000);
        assert w.delay(165000)==120000&&w.front(true,false,284999)==Watch.Action.WAIT;
        assert w.front(true,false,285000)==Watch.Action.SEARCH;
        Watch.Cache ttl=new Watch.Cache();ttl.put("good",12,1);ttl.put("bad",-2,1);
        assert ttl.fresh("good",300000)&&!ttl.fresh("good",300001);
        assert ttl.fresh("bad",60000)&&!ttl.fresh("bad",60001);
        assert Watch.band(0)==0&&Watch.band(100)==1&&Watch.band(101)==2&&Watch.band(200)==2;
        assert Watch.band(201)==3&&Watch.band(300)==3&&Watch.band(301)==4;
        String url="http://example.com/p?token=fixture";
        ProbeClient.Result r=reply(url,3000,false,"407 Credentials");
        assert r.code==407&&r.stage.equals("CONNECT")&&!r.reachable();
        r=reply("https://example.com/",3000,true,"");
        assert r.stage.equals("TLS")&&r.code==0;
        r=reply(url,3000,true,"403 Forbidden");
        assert r.reachable()&&!r.healthy()&&r.stage.equals("HEAD")&&r.code==403;
        assert !r.summary().contains("fixture")&&r.host.equals("example.com");
        assert reply(url,3000,true,"204 OK").latency()>0;
        String csp="302 Found\r\nContent-Security-Policy: ";
        assert reply(url,3000,true,csp+String.join("",Collections.nCopies(5000,"a"))).code==302;
        assert reply(url,3000,true,csp+String.join("",Collections.nCopies(17000,"a"))).code==0;
        ByteArrayOutputStream sink=new ByteArrayOutputStream();
        Map<String,String> chunks=Collections.singletonMap("transfer-encoding","chunked");
        ProbeClient.transfer(new ByteArrayInputStream("2\r\nab\r\n1\r\nc\r\n0\r\n\r\n".getBytes("ASCII")),chunks,3,sink);
        assert "abc".equals(sink.toString("ASCII"));
        for(String bad:Arrays.asList("2\r\nab\r\n2\r\ncd\r\n0\r\n\r\n","3\r\nab")){
            try{
                ProbeClient.transfer(new ByteArrayInputStream(bad.getBytes("ASCII")),chunks,3,sink);
                throw new AssertionError("overlong or incomplete stream");
            }catch(IOException expected){}
        }
        assert reply(url,400,true,null).latency()==-2;
        assert reply("ws://example.com/",3000,true,"").code==101;
        assert new ProbeClient.Job().send(null,"","https://a:b@example.com/",false,500).stage.equals("地址");
        System.out.println("Switch, cooldown, cache, CONNECT, TLS, HTTP and WebSocket checks passed");
    }
}
