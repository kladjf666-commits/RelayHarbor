package io.relayharbor.app;

import java.util.*;
import java.nio.charset.StandardCharsets;

public final class ImportTest {
    static String b64(String s){
        return Base64.getUrlEncoder().withoutPadding().encodeToString(s.getBytes(StandardCharsets.UTF_8));
    }
    static void rejects(String s){
        try{new Profile().importText(s);throw new AssertionError("Invalid input accepted");}
        catch(Profile.Problem expected){assert !expected.getMessage().contains("fixture-secret");}
    }
    public static void main(String[] args){
        String id="f15ad642-45bc-4ead-bacd-11d3d8d6a32b";
        String ss="ss://"+b64("aes-128-gcm:fixture-secret")+"@127.0.0.1:39101#%E9%A6%99";
        String vm="vmess://"+b64("{\"ps\":\"London\",\"add\":\"127.0.0.1\",\"port\":\"39103\",\"id\":\""+id+"\"}");
        String vless="vless://"+id+"@127.0.0.1:39102?security=tls&type=ws&host=edge.test&path=%2Fws&sni=edge.test#Tokyo";
        String mix=String.join("\r\n",ss,vless,vm,"trojan://fixture-secret@127.0.0.1:39104?sni=edge.test#Paris",
            "hy2://fixture-secret@127.0.0.1:39105#New%20York","ss://"+b64("aes-128-gcm:pass:word@[::1]:4321")+"#香");
        Profile p=new Profile();
        for(String input:new String[]{mix,b64(mix),"\ufeff"+Base64.getMimeEncoder().encodeToString(mix.getBytes(StandardCharsets.UTF_8))}){
            p.importText(input);
            List<Object> nodes=Profile.list(p.parse().get("proxies"));
            assert new ArrayList<>(Profile.names(p.parse())).equals(Arrays.asList("香","Tokyo","London","Paris","New York","香 (2)"));
            assert Profile.map(Profile.map(nodes.get(1)).get("ws-opts")).get("path").equals("/ws");
            assert Profile.map(nodes.get(2)).get("port").equals(39103);
            assert Profile.map(nodes.get(5)).get("server").equals("::1");
            assert Profile.map(nodes.get(5)).get("password").equals("pass:word");
        }
        String yaml="proxies: [{name: A, type: http, server: 127.0.0.1, port: 1234}]\n";
        p.importText(b64(yaml+"script: {code: bad}\nexternal-controller: bad\nlisteners: []\ntun: {enable: true}\ndns: {listen: bad}\n"));
        assert !p.compile().contains("bad")&&!p.compile().contains("tun:");
        for(String bad:new String[]{"","<html>fixture-secret",b64("<html>"),"aabb!!!==",b64(b64(yaml)),ss+"\nunknown://fixture-secret",
            ss+"\nbad",ss.replace("#","?plugin=bad#"),ss+"%0A",vless.replace("#","&#"),vless.replace("tls","bad"),"vmess://!fixture-secret",
            yaml.replace("http","bogus"),yaml.replace("1234","99999"),yaml.replace("1234","1234, private-key: /tmp/key"),
            yaml+"rules: [broken]",yaml+"rules: ['MATCH,Missing']" ,yaml+"proxy-providers: {p: {type: file, path: /tmp/a}}",new String(new char[Profile.LIMIT+1])})rejects(bad);
        assert Sources.title("优先","filename=a.yaml","").equals("优先");
        assert Sources.title("base64:"+b64("东京"),null,"").equals("东京");
        assert Sources.title(null,"attachment; filename=plain.yml; filename*=UTF-8''%E9%A6%99%2B.yaml","").equals("香+");
        assert Sources.title("base64:!!","attachment; filename=\"Dir/name.yaml\"","").equals("name");
        assert Sources.title("https://fixture.invalid/a?token=fixture-secret","filename=user:fixture-secret@host","../Local.txt").equals("Local");
        assert Sources.title("x\r\ntoken=fixture-secret",null,"").isEmpty();
        p.insert("Manual");p.manualName=true;p.url="https://example.invalid/a";String key=p.id;
        p.choices.put("G","A");p.homeGroup="G";p.insert("Other");String current=p.id;
        assert p.findSource("https://EXAMPLE.invalid:443/a#test","").equals(key);
        p.activate(key);p.autoName("Server");p.activate(current);
        assert p.get(key).name.equals("Manual")&&p.get(key).homeGroup.equals("G")&&p.get(key).choices.get("G").equals("A");
        System.out.println("Subscription envelopes, restrictions, naming and duplicate refresh checks passed");
    }
}
