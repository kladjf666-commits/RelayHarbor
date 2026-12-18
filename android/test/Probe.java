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
    @Override public void onCreate(Bundle b){
        super.onCreate(b);
        TextView label=new TextView(this);
        label.setText("RelayHarbor · local probe");
        setContentView(label);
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
                        for(String word:new String[]{"RESIDENTIAL","DIRECT","FRONT"})if(response.contains(word))verdict=word;
                    }
                }catch(Exception ignored){}
                Log.i("HarborProbe",port+" "+verdict);
            }
            runOnUiThread(this::finish);
        }).start();
    }
}
