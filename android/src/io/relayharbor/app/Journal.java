package io.relayharbor.app;

import android.content.Context;
import java.io.*;
import java.text.SimpleDateFormat;
import java.util.*;
import java.nio.charset.StandardCharsets;

/** Only fixed event labels, stages, status codes and sanitized hosts. No request/response text. */
final class Journal {
    private static final int LIMIT=64*1024;
    private static File file(Context c){return new File(c.getNoBackupFilesDir(),"events.log");}
    static synchronized void event(Context c,String event){
        String time=new SimpleDateFormat("MM-dd HH:mm:ss",Locale.ROOT).format(new Date());
        byte[] line=(time+"  "+event+"\n").getBytes(StandardCharsets.UTF_8);
        File f=file(c);
        try(FileOutputStream out=new FileOutputStream(f,f.length()+line.length<=LIMIT)){
            out.write(line);
        }catch(IOException ignored){}
    }
    static void probe(Context c,String route,ProbeClient.Result r){
        String domain=r.host.matches("[A-Za-z0-9.-]{1,253}")?r.host:"";
        event(c,route+" "+domain+" "+r.summary());
    }
    static synchronized String read(Context c){
        try{return Vault.read(new FileInputStream(file(c)));}
        catch(IOException ignored){return "";}
    }
    static synchronized void clear(Context c){file(c).delete();}
}
