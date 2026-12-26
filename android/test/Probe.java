package io.relayharbor.probe;

import android.app.Activity;
import android.os.Bundle;
import android.util.Log;
import android.widget.TextView;
import java.io.InputStream;
import java.net.InetSocketAddress;
import java.net.Socket;

/** Standalone, emulator-only test client. Only accesses a fixed local fixture. */
public class Probe extends Activity {
    /** A second VPN owner on the disposable emulator. Do not route any test or public traffic. */
    public static final class Replacement extends android.net.VpnService {
        private android.os.ParcelFileDescriptor route;
        @Override public int onStartCommand(android.content.Intent i,int flags,int id){
            route=new Builder().setSession("Replacement fixture").addAddress("192.0.2.1",30)
                .addRoute("192.0.2.0",30).establish();
            return START_NOT_STICKY;
        }
        @Override public void onDestroy(){
            if(route!=null)try{route.close();}catch(java.io.IOException ignored){}
            super.onDestroy();
        }
    }
    @Override protected void onActivityResult(int request,int result,android.content.Intent data){
        super.onActivityResult(request,result,data);
        if(request==1&&result==RESULT_OK)startService(new android.content.Intent(this,Replacement.class));
    }
    @Override public void onCreate(Bundle b){
        super.onCreate(b);
        TextView label=new TextView(this);
        label.setText("RelayHarbor · local probe");
        setContentView(label);
        if(getIntent().getBooleanExtra("replace",false)){
            android.content.Intent request=android.net.VpnService.prepare(this);
            if(request!=null)startActivityForResult(request,1);
            else startService(new android.content.Intent(this,Replacement.class));
            return;
        }
        new Thread(()->{
            for(int port:new int[]{39193,39194,39195}){
                String verdict="BLOCKED";
                try(Socket s=new Socket()){
                    s.connect(new InetSocketAddress("10.0.2.2",port),3500);
                    s.setSoTimeout(4000);
                    s.getOutputStream().write("GET /probe HTTP/1.1\r\nHost: local.invalid\r\nConnection: close\r\n\r\n".getBytes("US-ASCII"));
                    InputStream input=s.getInputStream();
                    byte[] data=new byte[1024];
                    int n=input.read(data);
                    if(n>0){
                        String response=new String(data,0,n,"US-ASCII");
                        for(String word:new String[]{"RESIDENTIAL","BACKUP","DIRECT","FRONT"})if(response.contains(word))verdict=word;
                    }
                }catch(Exception ignored){}
                Log.i("HarborProbe",port+" "+verdict);
            }
            runOnUiThread(this::finish);
        }).start();
    }
}
