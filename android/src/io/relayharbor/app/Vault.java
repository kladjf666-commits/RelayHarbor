package io.relayharbor.app;


import android.content.Context;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.AtomicFile;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import java.util.*;
import javax.crypto.*;
import javax.crypto.spec.GCMParameterSpec;
import javax.net.ssl.HttpsURLConnection;
import org.json.JSONObject;
import org.json.JSONArray;

/** Store credentials, source URL, subscription and preferences as one atomic encrypted record. */
final class Vault {
    private static final String ALIAS="RelayHarbor.profile.v1";
    private static SecretKey key() throws Exception{
        KeyStore store=KeyStore.getInstance("AndroidKeyStore");
        store.load(null);
        if(store.containsAlias(ALIAS)) return (SecretKey)store.getKey(ALIAS,null);
        KeyGenerator gen=KeyGenerator.getInstance("AES","AndroidKeyStore");
        gen.init(new KeyGenParameterSpec.Builder(ALIAS,KeyProperties.PURPOSE_ENCRYPT|KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setKeySize(256).build());
        return gen.generateKey();
    }
    private static AtomicFile file(Context ctx){return new AtomicFile(new File(ctx.getNoBackupFilesDir(),"profile.v1"));}
    private static JSONObject encode(Subscription p)throws Exception{
        return new JSONObject().put("id",p.id).put("name",p.name).put("manualName",p.manualName).put("choices",new JSONObject(p.choices))
            .put("source",p.yaml).put("url",p.url).put("label",p.label).put("homeGroup",p.homeGroup)
            .put("favorites",new JSONArray(p.favorites)).put("document",p.document).put("refreshed",p.refreshed)
            .put("up",p.usage.up).put("down",p.usage.down).put("total",p.usage.total).put("expires",p.usage.expires);
    }
    private static void decode(JSONObject d,Subscription p)throws Exception{
        p.yaml=d.getString("source");p.url=d.getString("url");p.label=d.getString("label");
        // Stable ID until the first write migrates an existing 0.1.x record.
        p.id=d.optString("id",p.yaml.isEmpty()?"":"original");
        p.name=d.optString("name","");
        p.manualName=d.optBoolean("manualName",!p.name.isEmpty());
        p.document=d.optString("document","");p.refreshed=d.optLong("refreshed",0);
        p.usage=new Usage(d.optLong("up",-1),d.optLong("down",-1),d.optLong("total",-1),d.optLong("expires",-1));
        // The legacy front override could disagree with the home selector. Never migrate it.
        p.homeGroup=d.optString("homeGroup","");
        JSONArray favorites=d.optJSONArray("favorites");
        for(int i=0;favorites!=null&&i<favorites.length();i++)p.favorites.add(favorites.getString(i));
        readMap(d.getJSONObject("choices"),p.choices);
        Profile.require(p.id.isEmpty()?p.yaml.isEmpty():p.id.matches("original|[a-f0-9-]{36}"),"订阅标识无效");
    }
    private static JSONObject writeHome(JSONObject d,Residence h)throws Exception{
        return d.put("homeId",h.id).put("homeName",h.name).put("host",h.host).put("port",h.port)
            .put("protocol",h.protocol).put("user",h.user).put("pass",h.pass);
    }
    private static Residence readHome(JSONObject d)throws Exception{
        String host=d.getString("host");
        if(host.isEmpty())return Residence.EMPTY;
        // A deterministic ID keeps the first edit valid across loads of a 1.0.1 record.
        String id=d.optString("homeId","legacy");
        Profile.require(!id.isEmpty(),"住宅标识无效");
        return new Residence(id,d.optString("homeName",""),host,d.getString("port"),
            d.getString("protocol"),d.getString("user"),d.getString("pass"));
    }
    static synchronized void save(Context ctx,Profile p)throws Exception{
        JSONArray saved=new JSONArray();
        for(Subscription item:p.saved.values())saved.put(encode(item));
        JSONArray others=new JSONArray();
        for(Residence item:p.otherHomes.values())others.put(writeHome(new JSONObject(),item));
        JSONObject data=writeHome(encode(p),p.home).put("saved",saved).put("otherHomes",others)
            .put("global",p.global)
            .put("residential",p.residential).put("apps",new JSONObject(p.policies));
        Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.ENCRYPT_MODE,key());
        byte[] encrypted=cipher.doFinal(data.toString().getBytes(StandardCharsets.UTF_8));
        AtomicFile f=file(ctx);
        FileOutputStream out=f.startWrite();
        try{out.write(cipher.getIV());out.write(encrypted);f.finishWrite(out);}
        catch(Exception e){f.failWrite(out);throw e;}
    }
    static synchronized Profile load(Context ctx)throws Exception{
        Profile p=new Profile();
        AtomicFile f=file(ctx);
        if(!f.getBaseFile().exists())return p;
        byte[] bytes=f.readFully();
        Cipher c=Cipher.getInstance("AES/GCM/NoPadding");
        c.init(Cipher.DECRYPT_MODE,key(),new GCMParameterSpec(128,bytes,0,12));
        JSONObject d=new JSONObject(new String(c.doFinal(bytes,12,bytes.length-12),StandardCharsets.UTF_8));
        decode(d,p);
        JSONArray saved=d.optJSONArray("saved");
        for(int i=0;saved!=null&&i<saved.length();i++){
            Subscription item=new Subscription();
            decode(saved.getJSONObject(i),item);
            Profile.require(!item.id.isEmpty()&&!item.id.equals(p.id)&&!p.saved.containsKey(item.id),"订阅记录重复");
            p.saved.put(item.id,item);
        }
        p.home=readHome(d);
        JSONArray others=d.optJSONArray("otherHomes");
        for(int i=0;others!=null&&i<others.length();i++){
            Residence h=readHome(others.getJSONObject(i));
            Profile.require(!p.home.id.isEmpty()&&!h.id.isEmpty()&&!p.home.id.equals(h.id)&&!p.otherHomes.containsKey(h.id),
                "住宅记录无效或重复");
            p.otherHomes.put(h.id,h);
        }
        p.global=d.getBoolean("global");p.residential=d.getBoolean("residential");
        readMap(d.getJSONObject("apps"),p.policies);
        return p;
    }
    private static void readMap(JSONObject o,Map<String,String> m)throws Exception{
        Iterator<String> keys=o.keys();
        while(keys.hasNext()){String key=keys.next();m.put(key,o.getString(key));}
    }
    static String read(InputStream input)throws IOException{
        try(InputStream in=input;ByteArrayOutputStream out=new ByteArrayOutputStream()){
            byte[] b=new byte[16384]; int n;
            while((n=in.read(b))!=-1){
                Profile.require(out.size()+n<=Profile.LIMIT,"订阅超过 6 MB");
                out.write(b,0,n);
            }
            return Links.utf8(out.toByteArray());
        }
    }
    static String download(String address,Profile next)throws Exception{
        URL url=new URL(address);
        for(int redirects=0;redirects<=4;redirects++){
            Sources.key(url.toExternalForm());
            HttpsURLConnection conn=(HttpsURLConnection)url.openConnection();
            try{
                conn.setInstanceFollowRedirects(false);conn.setUseCaches(false);
                conn.setConnectTimeout(12000);conn.setReadTimeout(20000);
                conn.setRequestProperty("User-Agent","ClashMetaForAndroid/2.11.38 RelayHarbor/0.3");
                int status=conn.getResponseCode();
                if(status>=300&&status<400){
                    String location=conn.getHeaderField("Location");
                    Profile.require(location!=null&&!location.isEmpty(),"订阅跳转地址缺失");
                    url=new URL(url,location);continue;
                }
                Profile.require(status==200,"订阅服务器返回 HTTP "+status);
                Profile.require(conn.getContentLengthLong()<=Profile.LIMIT,"订阅超过 6 MB");
                next.usage=Usage.parse(conn.getHeaderField("Subscription-Userinfo"));
                next.autoName(Sources.title(conn.getHeaderField("profile-title"),conn.getHeaderField("Content-Disposition"),""));
                return read(conn.getInputStream());
            }catch(javax.net.ssl.SSLException e){throw new Profile.Problem("HTTPS 安全连接失败，请核对订阅地址和证书");}
            catch(SocketTimeoutException e){throw new Profile.Problem("订阅请求超时，请稍后重试");}
            catch(IOException e){throw new Profile.Problem("HTTPS 请求或响应读取失败，请检查网络");}
            finally{conn.disconnect();}
        }
        throw new Profile.Problem("订阅跳转次数过多");
    }
}
