package io.relayharbor.app;

import android.content.*;
import android.content.pm.*;
import android.os.Build;
import java.io.*;
import java.net.URI;
import java.security.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.zip.ZipFile;
import org.json.*;

/** One user-initiated transfer, pinned to the network path in use at the time of the tap. */
final class UpdateDownload implements Runnable {
    private static final ExecutorService worker=Executors.newSingleThreadExecutor();
    private static final int MAX_APK=256*1024*1024;
    private static final String RELEASES="https://api.github.com/repos/"+AppUpdates.REPO+"/releases/tags/android-";
    private static final String FILES="https://github.com/"+AppUpdates.REPO+"/releases/download/android-";
    static final String PROGRESS="io.relayharbor.app.UPDATE_PROGRESS";
    static volatile UpdateDownload current;
    final String version;
    final Context ctx;
    final ProbeClient.Gate gate;
    final ProbeClient.Job job=new ProbeClient.Job();
    volatile boolean running=true;
    volatile String status="正在获取安装包信息";
    private String failure="获取安装包失败，请检查网络后重试";

    UpdateDownload(Context ctx,String version,ProbeClient.Gate gate){
        this.ctx=ctx.getApplicationContext();this.version=version;this.gate=gate;
    }
    static boolean blocked(){
        return HarborVpn.busy||HarborVpn.connected&&(HarborVpn.locked||AppUpdates.channel==null);
    }
    static synchronized boolean start(Context ctx,String version){
        if(blocked()||current!=null&&current.running||!version.equals(AppUpdates.available(ctx))||version.isEmpty())return false;
        current=new UpdateDownload(ctx,version,HarborVpn.connected?AppUpdates.channel:null);
        worker.execute(current);
        return true;
    }
    static synchronized void networkChanged(){
        if(current!=null&&current.running)current.cancel("线路已切换，请重新下载");
    }
    void cancel(String reason){
        synchronized(UpdateDownload.class){
            if(!running)return;
            job.cancel();status=reason;
        }
    }
    void progress(String message){
        synchronized(UpdateDownload.class){
            if(job.stopped())return;
            status=message;
        }
        ctx.sendBroadcast(new Intent(PROGRESS).setPackage(ctx.getPackageName()));
    }
    static File directory(Context ctx){return new File(ctx.getCacheDir(),"updates");}
    static File ready(Context ctx,String version){
        SharedPreferences prefs=AppUpdates.prefs(ctx);
        if(version.isEmpty()||!version.equals(AppUpdates.available(ctx))||!version.equals(prefs.getString("verified","")))return null;
        String name=prefs.getString("apk","");
        if(!name.matches("[a-f0-9]{64}\\.apk"))return null;
        File file=new File(directory(ctx),name);
        return file.isFile()&&file.length()==prefs.getLong("size",-1)?file:null;
    }
    static void cleanup(Context ctx){
        worker.execute(()->{
            File keep=ready(ctx,AppUpdates.available(ctx));
            File[] files=directory(ctx).listFiles();
            if(files!=null)for(File f:files)if(!f.equals(keep))f.delete();
        });
    }
    static String abi(){
        for(String abi:Build.SUPPORTED_ABIS)if(abi.equals("arm64-v8a")||abi.equals("x86_64"))return abi;
        throw new IllegalStateException();
    }
    static JSONObject asset(String body,String version,String name)throws JSONException{
        JSONObject release=new JSONObject(body);
        if(!("android-"+version).equals(release.optString("tag_name"))||release.optBoolean("draft",true)||
            release.optBoolean("prerelease",true))throw new JSONException("release");
        JSONArray assets=release.getJSONArray("assets");
        for(int i=0;i<assets.length();i++){
            JSONObject a=assets.getJSONObject(i);
            long size=a.optLong("size",-1);
            if(name.equals(a.optString("name"))&&"uploaded".equals(a.optString("state"))&&size>0&&size<=MAX_APK&&
                a.optString("digest").matches("sha256:[a-f0-9]{64}"))return a;
        }
        throw new JSONException("asset");
    }
    static boolean trusted(URI uri){
        return "https".equalsIgnoreCase(uri.getScheme())&&uri.getUserInfo()==null&&uri.getFragment()==null&&
            (uri.getPort()==-1||uri.getPort()==443)&&Arrays.asList("github.com","release-assets.githubusercontent.com",
                "objects.githubusercontent.com","github-releases.githubusercontent.com").contains(uri.getHost());
    }
    private final class Stream extends OutputStream implements ProbeClient.Response {
        final OutputStream out;
        final int size;
        int count;
        long last;
        String location;
        Stream(OutputStream out,int size){this.out=out;this.size=size;}
        @Override public void read(int code,Map<String,String> headers,InputStream in)throws IOException{
            location=null;
            if(code==301||code==302||code==303||code==307||code==308)location=headers.get("location");
            else if(code==200){
                if(headers.containsKey("content-length")&&!Integer.toString(size).equals(headers.get("content-length")))throw new IOException();
                ProbeClient.transfer(in,headers,size,this);
            }
        }
        @Override public void write(int b)throws IOException{write(new byte[]{(byte)b},0,1);}
        @Override public void write(byte[] b,int off,int n)throws IOException{
            if(job.stopped())throw new InterruptedIOException();
            out.write(b,off,n);count+=n;
            long now=android.os.SystemClock.elapsedRealtime();
            if(now-last>=500){
                last=now;progress("下载中 "+(count*100L/size)+"%");
            }
        }
    }
    private void download(String url,int size,OutputStream out)throws IOException{
        Stream stream=new Stream(out,size);
        URI target=URI.create(url);
        for(int i=0;i<=4&&trusted(target)&&!job.stopped();i++){
            ProbeClient.Result result=job.send(gate,gate==null?"":ProbeClient.FRONT,target.toASCIIString(),true,300000,size,stream);
            if(!result.completed())break;
            if(result.code==200&&stream.count==size)return;
            if(stream.location==null)break;
            target=target.resolve(stream.location);
        }
        throw new IOException();
    }
    static boolean compatible(Context ctx,File apk,String version,String abi)throws Exception{
        PackageManager pm=ctx.getPackageManager();
        PackageInfo installed=pm.getPackageInfo(ctx.getPackageName(),PackageManager.GET_SIGNING_CERTIFICATES);
        // Android 10 only collects archive certificates when GET_SIGNATURES is also set.
        int flags=PackageManager.GET_SIGNING_CERTIFICATES|PackageManager.GET_SIGNATURES;
        PackageInfo next=pm.getPackageArchiveInfo(apk.getAbsolutePath(),flags);
        if(next==null||!installed.packageName.equals(next.packageName)||!version.equals(next.versionName)||
            next.getLongVersionCode()<=installed.getLongVersionCode()||next.signingInfo==null||installed.signingInfo==null||
            !Arrays.equals(installed.signingInfo.getApkContentsSigners(),next.signingInfo.getApkContentsSigners()))return false;
        try(ZipFile zip=new ZipFile(apk)){
            String lib="lib/"+abi+"/";
            return zip.getEntry(lib+"libbridge.so")!=null&&zip.getEntry(lib+"libclash.so")!=null;
        }
    }
    private void fetch(File part)throws Exception{
        String abi=abi(),name="RelayHarbor-"+version+"-"+abi+".apk";
        ProbeClient.Result meta=job.send(gate,gate==null?"":ProbeClient.FRONT,RELEASES+version,true,15000,512*1024);
        if(!meta.completed()||meta.code!=200||job.stopped())throw new IOException();
        failure="没有适配此设备的正式安装包";
        JSONObject info=asset(meta.body,version,name);
        int size=info.getInt("size");
        String hash=info.getString("digest").substring(7);
        failure="存储空间不足，请清理后重试";
        File dir=directory(ctx);
        if((!dir.isDirectory()&&!dir.mkdirs())||dir.getUsableSpace()<size)throw new IOException();
        MessageDigest digest=MessageDigest.getInstance("SHA-256");
        try(OutputStream out=new DigestOutputStream(new BufferedOutputStream(new FileOutputStream(part)),digest)){
            failure="下载失败，请检查网络和存储空间";
            download(FILES+version+"/"+name,size,out);
        }
        progress("正在校验安装包");
        failure="安装包校验失败，已停止安装";
        String actual=String.format(Locale.ROOT,"%064x",new java.math.BigInteger(1,digest.digest()));
        if(job.stopped()||!hash.equals(actual))throw new IOException();
        failure="安装包签名、版本或架构不匹配";
        if(!compatible(ctx,part,version,abi))throw new IOException();
        failure="安装包已失效，请重新检查更新";
        synchronized(UpdateDownload.class){
            if(job.stopped()||!version.equals(AppUpdates.available(ctx)))throw new IOException();
            File file=new File(dir,hash+".apk");
            if(!part.renameTo(file))throw new IOException();
            AppUpdates.prefs(ctx).edit().putString("verified",version).putString("apk",file.getName()).putLong("size",size).apply();
            status="已校验，可安装";running=false;
        }
        cleanup(ctx);
    }
    @Override public void run(){
        File part=new File(directory(ctx),"download.part.apk");
        try{fetch(part);}
        catch(Exception ignored){if(!job.stopped())status=failure;}
        finally{
            part.delete();running=false;
            AppUpdates.notifyUi(ctx);
        }
    }
}
