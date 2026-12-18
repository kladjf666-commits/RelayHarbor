package io.relayharbor.app;

import android.app.*;
import android.content.*;
import android.content.pm.*;
import android.content.res.ColorStateList;
import android.graphics.*;
import android.graphics.drawable.*;
import android.net.*;
import android.os.*;
import android.text.*;
import android.view.*;
import android.widget.*;
import java.util.*;
import java.util.function.Consumer;
import java.util.concurrent.Callable;
import org.json.*;

public final class MainActivity extends Activity {
    static final int BG=0xfff3f6fb,INK=0xff152646,MUTED=0xff526b8b,BLUE=0xff1e5bdc,PALE=0xffeaf1ff,
        GREEN=0xff087f70,RED=0xffbb384b,WHITE=0xffffffff,LINE=0xffdfe7f3;
    static final int MATCH=-1,WRAP=-2;
    static final int VPN=71,FILE=72;
    Profile p;
    int page;
    boolean busy,registered,resumed;
    String fileTarget="";
    Runnable trafficTick;
    String error="";
    String selectedGroup="";
    Runnable refreshNodes;
    LinearLayout root,content;
    ScrollView scroll;
    Dialog sheet;
    final BroadcastReceiver receiver=new BroadcastReceiver(){
        @Override public void onReceive(Context c,Intent i){
            render();
            if(refreshNodes!=null)refreshNodes.run();
        }
    };
    @Override protected void onCreate(Bundle state){
        super.onCreate(state);
        if(state!=null){page=state.getInt("tab");fileTarget=state.getString("fileTarget","");}
        root=col();
        root.setBackgroundColor(BG);
        if(Build.VERSION.SDK_INT>=30){
            getWindow().setDecorFitsSystemWindows(false);
            root.setOnApplyWindowInsetsListener((v,win)->{
                Insets i=win.getInsets(WindowInsets.Type.systemBars()|WindowInsets.Type.displayCutout()|WindowInsets.Type.ime());
                v.setPadding(i.left,i.top,i.right,i.bottom);return win;
            });
        }
        setContentView(root);
        if(Build.VERSION.SDK_INT>=33)registerReceiver(receiver,new IntentFilter(HarborVpn.STATE),Context.RECEIVER_NOT_EXPORTED);
        else registerReceiver(receiver,new IntentFilter(HarborVpn.STATE));
        registered=true;
        task(()->Vault.load(this),v->p=v);
    }
    @Override protected void onResume(){super.onResume();resumed=true;if(p!=null)render();}
    @Override protected void onPause(){
        resumed=false;
        if(trafficTick!=null)root.removeCallbacks(trafficTick);
        super.onPause();
    }
    @Override protected void onDestroy(){
        if(registered)unregisterReceiver(receiver);
        if(sheet!=null)sheet.dismiss();
        super.onDestroy();
    }
    @Override protected void onSaveInstanceState(Bundle b){
        super.onSaveInstanceState(b);b.putInt("tab",page);b.putString("fileTarget",fileTarget);
    }
    @Override public void onBackPressed(){if(page!=0)tab(0);else super.onBackPressed();}
    void tab(int n){page=n;error="";render();scroll.scrollTo(0,0);}
    int dp(int n){return Math.round(n*getResources().getDisplayMetrics().density);}
    LinearLayout col(){LinearLayout v=new LinearLayout(this);v.setOrientation(LinearLayout.VERTICAL);return v;}
    LinearLayout row(){LinearLayout v=new LinearLayout(this);v.setGravity(Gravity.CENTER_VERTICAL);return v;}
    void pad(View v,int x,int y){v.setPadding(dp(x),dp(y),dp(x),dp(y));}
    GradientDrawable bg(int color,int r){
        GradientDrawable g=new GradientDrawable();g.setColor(color);g.setCornerRadius(dp(r));return g;
    }
    void add(LinearLayout box,View v,int top){
        LinearLayout.LayoutParams a=new LinearLayout.LayoutParams(MATCH,WRAP);a.topMargin=dp(top);box.addView(v,a);
    }
    void grow(LinearLayout box,View v,int gap){
        LinearLayout.LayoutParams a=new LinearLayout.LayoutParams(0,WRAP,1);a.leftMargin=dp(gap);box.addView(v,a);
    }
    TextView text(String s,int size,int color,boolean bold){
        TextView t=new TextView(this);t.setText(s);t.setTextSize(size);t.setTextColor(color);
        if(bold)t.setTypeface(Typeface.create("sans-serif-medium",Typeface.NORMAL));
        t.setIncludeFontPadding(false);t.setLineSpacing(dp(2),1);return t;
    }
    TextView label(String s){return text(s,14,MUTED,false);}
    void action(View v,Drawable fill,View.OnClickListener listener){
        GradientDrawable focus=bg(0x221e5bdc,12);focus.setStroke(dp(2),0xff80adfa);
        StateListDrawable states=new StateListDrawable();
        states.addState(new int[]{android.R.attr.state_focused},focus);
        states.addState(new int[]{android.R.attr.state_hovered},bg(0x151e5bdc,12));
        states.addState(new int[]{},new ColorDrawable(Color.TRANSPARENT));
        v.setBackground(new RippleDrawable(ColorStateList.valueOf(0x25002e88),new LayerDrawable(new Drawable[]{fill,states}),bg(WHITE,12)));
        v.setFocusable(true);v.setOnClickListener(listener);
    }
    TextView button(String name,boolean primary,Runnable click){
        TextView b=text(name,15,primary?WHITE:BLUE,true);
        b.setGravity(Gravity.CENTER);b.setMinHeight(dp(48));
        action(b,bg(primary?BLUE:PALE,12),v->{if(!busy&&!HarborVpn.busy)click.run();});
        pad(b,12,8);
        if(busy||HarborVpn.busy){b.setAlpha(.55f);b.setEnabled(false);}
        return b;
    }
    LinearLayout card(){
        LinearLayout box=col();
        GradientDrawable border=bg(WHITE,20);border.setStroke(dp(1),LINE);box.setBackground(border);
        pad(box,16,16);add(content,box,16);return box;
    }
    void heading(LinearLayout box,String title,String summary){
        add(box,text(title,17,INK,true),0);
        if(!summary.isEmpty())add(box,label(summary),8);
    }
    LinearLayout entry(String title,String subtitle,String tag,Runnable click){
        LinearLayout v=row(),lines=col();
        add(lines,text(title,16,INK,true),0);
        if(!subtitle.isEmpty())add(lines,text(subtitle,13,MUTED,false),4);
        grow(v,lines,0);
        TextView t=text(tag,13,BLUE,true);t.setMaxWidth(dp(112));t.setGravity(Gravity.END);
        t.setPadding(dp(8),0,0,0);v.addView(t);
        action(v,bg(WHITE,12),x->{if(!busy&&!HarborVpn.busy)click.run();});
        pad(v,4,12);v.setMinimumHeight(dp(52));return v;
    }
    void line(LinearLayout v){
        View d=new View(this);d.setBackgroundColor(LINE);v.addView(d,MATCH,dp(1));
    }
    LinearLayout segments(String[] labels,int current,Consumer<Integer> select){
        LinearLayout bar=row();bar.setBackground(bg(PALE,16));pad(bar,4,4);
        bar.setBaselineAligned(false);
        for(int n=0;n<labels.length;n++){
            int idx=n;
            TextView b=button(labels[n],false,()->select.accept(idx));
            b.setGravity(Gravity.CENTER);b.setTextSize(14);b.setSelected(idx==current);
            b.setTextColor(idx==current?BLUE:MUTED);
            action(b,bg(idx==current?WHITE:Color.TRANSPARENT,12),v->select.accept(idx));
            pad(b,4,8);
            LinearLayout.LayoutParams a=new LinearLayout.LayoutParams(0,MATCH,1);bar.addView(b,a);
        }
        return bar;
    }
    <T> void task(Callable<T> job,Consumer<T> done){
        if(busy)return;
        busy=true;error="";HarborVpn.issue="";render();
        HarborVpn.work.execute(()->{
            try{
                T result=job.call();
                if(result instanceof Profile){
                    Profile next=(Profile)result;
                    if(p!=null&&next.yaml.equals(p.yaml))next.preview.putAll(p.preview);
                    else next.indexNodes();
                }
                runOnUiThread(()->{
                    if(isDestroyed())return;
                    busy=false;done.accept(result);render();
                });
            }catch(Throwable ex){
                runOnUiThread(()->{
                    if(isDestroyed())return;
                    busy=false;error=HarborVpn.message(ex);render();
                    Toast.makeText(this,error,Toast.LENGTH_LONG).show();
                });
            }
        });
    }
    interface Change{void update(Profile next)throws Exception;}
    void change(Change mod){
        task(()->{Profile next=Vault.load(this);mod.update(next);HarborVpn.save(this,next);return next;},next->p=next);
    }
    void render(){
        if(root==null)return;
        if(trafficTick!=null){root.removeCallbacks(trafficTick);trafficTick=null;}
        int y=scroll==null?0:scroll.getScrollY();
        root.removeAllViews();
        LinearLayout top=row();pad(top,20,12);
        ImageView icon=new ImageView(this);icon.setImageResource(R.drawable.icon);top.addView(icon,dp(32),dp(32));
        grow(top,text("RelayHarbor",20,INK,true),12);
        boolean on=HarborVpn.connected;
        TextView chip=text(HarborVpn.busy?"处理中":HarborVpn.uncertain?"●  待确认":HarborVpn.locked?"●  保护中":on?"●  已连接":"○  未连接",12,HarborVpn.locked?RED:on?GREEN:MUTED,true);
        chip.setBackground(bg(on?0xffdaf6ed:0xffe5ecf6,20));pad(chip,12,8);top.addView(chip);
        add(root,top,0);
        scroll=new ScrollView(this);scroll.setVerticalScrollBarEnabled(false);
        content=col();content.setPadding(dp(16),0,dp(16),dp(24));
        FrameLayout center=new FrameLayout(this);
        int width=getResources().getDisplayMetrics().widthPixels>dp(688)?dp(640):MATCH;
        center.addView(content,new FrameLayout.LayoutParams(width,WRAP,Gravity.CENTER_HORIZONTAL));
        scroll.addView(center,new FrameLayout.LayoutParams(MATCH,WRAP));
        root.addView(scroll,new LinearLayout.LayoutParams(MATCH,0,1));
        if(busy || HarborVpn.busy){
            ProgressBar bar=new ProgressBar(this,null,android.R.attr.progressBarStyleHorizontal);
            bar.setIndeterminate(true);content.addView(bar,MATCH,dp(4));
        }
        String problem=error.isEmpty()?HarborVpn.issue:error;
        if(!problem.isEmpty()){
            TextView t=text(problem,14,RED,false);t.setBackground(bg(0xffffe9ea,12));pad(t,16,12);add(content,t,8);
        }
        if(p!=null){
            if(page==0)home();else if(page==1)subscription();else apps();
        }
        line(root);
        LinearLayout nav=row();nav.setBackgroundColor(WHITE);pad(nav,12,8);
        String[] titles={"首页","订阅","应用"};
        for(int n=0;n<3;n++){
            int idx=n;int color=page==idx?BLUE:MUTED;
            LinearLayout item=col();item.setGravity(Gravity.CENTER);item.setSelected(idx==page);
            final Path path=new Path();
            if(n==0){
                path.moveTo(3,11);path.lineTo(12,3);path.lineTo(21,11);path.lineTo(21,21);
                path.lineTo(15,21);path.lineTo(15,14);path.lineTo(9,14);path.lineTo(9,21);path.lineTo(3,21);path.close();
            }else if(n==1){
                path.addRect(3,5,21,10,Path.Direction.CW);path.addRect(3,14,21,19,Path.Direction.CW);
            }else for(int x:new int[]{4,14})for(int topY:new int[]{4,14})path.addRect(x,topY,x+6,topY+6,Path.Direction.CW);
            View glyph=new View(this){
                final Paint paint=new Paint(Paint.ANTI_ALIAS_FLAG);
                protected void onDraw(Canvas c){
                    c.scale(getWidth()/24f,getHeight()/24f);paint.setColor(color);paint.setStyle(Paint.Style.STROKE);
                    paint.setStrokeWidth(1.8f);paint.setStrokeJoin(Paint.Join.ROUND);c.drawPath(path,paint);
                }
            };
            TextView caption=text(titles[n],12,color,true);
            caption.setGravity(Gravity.CENTER);
            item.addView(glyph,dp(24),dp(24));item.addView(caption,MATCH,WRAP);
            action(item,bg(page==idx?PALE:WHITE,16),v->tab(idx));pad(item,8,4);grow(nav,item,4);
        }
        add(root,nav,0);
        ScrollView s=scroll;s.post(()->s.scrollTo(0,y));
    }
    void home(){
        boolean on=HarborVpn.connected;
        FrameLayout hero=new FrameLayout(this);
        GradientDrawable grad=new GradientDrawable(GradientDrawable.Orientation.TL_BR,new int[]{0xff122d67,0xff215ac8,0xff4197ed});
        grad.setCornerRadius(dp(24));hero.setBackground(grad);hero.setClipToOutline(true);
        hero.addView(new Beacon(this),new FrameLayout.LayoutParams(dp(144),dp(112),Gravity.END|Gravity.BOTTOM));
        LinearLayout copy=col();pad(copy,20,20);
        add(copy,text("独立 VPN",14,0xffd0e3ff,true),0);
        add(copy,text(HarborVpn.uncertain?"待确认":HarborVpn.locked?"已阻断":on?"已连接":HarborVpn.busy?"请稍候":"未连接",30,WHITE,true),8);
        add(copy,text(HarborVpn.uncertain?"请暂停使用仅住宅应用":HarborVpn.locked?"仅住宅应用暂停联网":on?(p.residential?(p.global?"全局住宅":"规则分流"):"原订阅分流"):p.yaml.isEmpty()?"先导入一份订阅":"订阅已就绪",14,0xffe4f0ff,false),4);
        TextView connect=button(on?"断开 VPN":p.yaml.isEmpty()?"导入订阅":"连接 VPN",false,this::toggleVPN);
        LinearLayout.LayoutParams connectBox=new LinearLayout.LayoutParams(WRAP,WRAP);connectBox.topMargin=dp(20);
        connect.setMinWidth(dp(120));copy.addView(connect,connectBox);
        hero.addView(copy,MATCH,WRAP);add(content,hero,4);
        if(HarborVpn.locked){
            LinearLayout retry=card();
            heading(retry,"住宅链路未确认",(HarborVpn.onlyTunnel?"其他应用暂时使用系统网络。":"")+"检查前置节点与订阅后重新应用。断开 VPN 将解除保护。");
            add(retry,button("重新应用",true,()->change(x->{})),12);
        }
        if(!p.yaml.isEmpty())nodeCard();
        LinearLayout box=card(),r=row();
        grow(r,text("住宅 IP",18,INK,true),0);
        Switch sw=new Switch(this);sw.setContentDescription("住宅 IP");sw.setChecked(p.residential);
        sw.setEnabled(!busy&&!HarborVpn.busy);sw.setMinHeight(dp(48));
        sw.setOnClickListener(v->{
            sw.setChecked(p.residential);
            if(p.host.isEmpty()){editResidential(true);return;}
            change(x->x.residential=!x.residential);
        });
        r.addView(sw);add(box,r,0);
        add(box,segments(new String[]{"规则模式","全局模式"},p.global?1:0,i->{
            if((i==1)!=p.global)change(x->x.global=i==1);
        }),4);
        add(box,label(p.residential?(p.global?"公网 TCP 经住宅，保留局域网访问。":"保留直连和拦截，代理请求经住宅出口。"):"住宅已关闭。VPN 连接时，已识别的「仅住宅 IP」请求会被阻断。"),12);
        add(box,entry(p.host.isEmpty()?"配置住宅代理":p.host+" · "+p.port,p.host.isEmpty()?"HTTP / HTTPS / SOCKS5":p.protocol+"  ·  本机加密",p.host.isEmpty()?"设置  ›":"编辑  ›",()->editResidential(false)),8);
        line(box);
        add(box,entry("住宅前置",p.front.isEmpty()?"自动选择订阅策略组":p.front,"选择  ›",this::front),0);
        LinearLayout quick=card();
        add(quick,entry("应用独立设置",p.policies.isEmpty()?"未设置的应用跟随顶部模式":"已设置 "+p.policies.size()+" 个应用","管理  ›",()->tab(2)),0);
        if(on&&Build.VERSION.SDK_INT>=33&&checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS)!=PackageManager.PERMISSION_GRANTED)
            add(content,button("允许在通知栏查看并断开 VPN",false,()->requestPermissions(
                new String[]{android.Manifest.permission.POST_NOTIFICATIONS},73)),12);
        add(content,text("断开 VPN 后，应用策略停止生效。",13,MUTED,false),16);
    }
    void toggleVPN(){
        if(HarborVpn.connected){
            startService(new Intent(this,HarborVpn.class).setAction(HarborVpn.STOP));return;
        }
        if(p.yaml.isEmpty()){tab(1);return;}
        Intent auth=android.net.VpnService.prepare(this);
        if(auth!=null)startActivityForResult(auth,VPN);else startVpn();
    }
    void startVpn(){
        try{
            startForegroundService(new Intent(this,HarborVpn.class));
        }catch(RuntimeException e){error="系统未允许启动 VPN，请检查应用权限";render();}
    }
    @Override protected void onActivityResult(int request,int result,Intent data){
        super.onActivityResult(request,result,data);
        if(request==VPN){
            if(result==RESULT_OK)startVpn();
            else{error="没有获得 VPN 授权";render();}
        }else if(request==FILE&&result==RESULT_OK&&data!=null&&data.getData()!=null){
            Uri uri=data.getData();
            if(!"content".equals(uri.getScheme()))return;
            importProfile("",uri,fileTarget,"");
        }
    }

    final class Sheet {
        final Dialog dialog=new Dialog(MainActivity.this,android.R.style.Theme_Material_Light_NoActionBar);
        final LinearLayout body=col(), base=col();
        final ScrollView pane=new ScrollView(MainActivity.this);
        final TextView warning=text("",14,RED,false);
        Sheet(String title){
            if(sheet!=null)sheet.dismiss();sheet=dialog;
            dialog.requestWindowFeature(Window.FEATURE_NO_TITLE);
            base.setBackground(bg(WHITE,24));pad(base,20,16);
            LinearLayout head=row();grow(head,text(title,20,INK,true),0);
            TextView close=button("×",false,dialog::dismiss);close.setTextSize(22);close.setContentDescription("关闭");
            head.addView(close,dp(48),dp(48));add(base,head,0);
            pane.addView(body);pane.setVerticalScrollBarEnabled(false);
            LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(MATCH,0,1);lp.topMargin=dp(12);
            base.addView(pane,lp);warning.setVisibility(View.GONE);add(base,warning,8);
        }
        void warn(String msg){warning.setText(msg);warning.setVisibility(View.VISIBLE);}
        void show(String title,Runnable accept,int goal){
            if(accept!=null)add(base,button(title,true,accept),12);
            // Measure against the area above the keyboard, including on edge-to-edge Android 15.
            FrameLayout surround=new FrameLayout(MainActivity.this){
                @Override protected void onMeasure(int widthSpec,int heightSpec){
                    int width=MeasureSpec.getSize(widthSpec)-getPaddingLeft()-getPaddingRight();
                    int height=MeasureSpec.getSize(heightSpec)-getPaddingTop()-getPaddingBottom();
                    FrameLayout.LayoutParams params=(FrameLayout.LayoutParams)base.getLayoutParams();
                    params.width=Math.max(1,Math.min(dp(520),width-dp(24)));
                    params.height=Math.max(1,Math.min((int)(height*.85f),dp(goal)));
                    super.onMeasure(widthSpec,heightSpec);
                }
            };
            surround.setOnClickListener(v->dialog.dismiss());
            base.setClickable(true);
            surround.addView(base,new FrameLayout.LayoutParams(WRAP,WRAP,Gravity.CENTER));
            dialog.setContentView(surround);
            Window w=dialog.getWindow();
            w.setBackgroundDrawable(new ColorDrawable(Color.TRANSPARENT));
            w.addFlags(WindowManager.LayoutParams.FLAG_DIM_BEHIND);
            w.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE);
            if(Build.VERSION.SDK_INT>=30){
                w.setDecorFitsSystemWindows(false);
                surround.setOnApplyWindowInsetsListener((v,insets)->{
                    Insets edges=insets.getInsets(WindowInsets.Type.systemBars()|WindowInsets.Type.displayCutout()|WindowInsets.Type.ime());
                    v.setPadding(edges.left,edges.top,edges.right,edges.bottom);
                    return insets;
                });
            }
            dialog.show();
            w.setLayout(MATCH,MATCH);
            w.setDimAmount(.45f);
        }
        EditText input(String title,String hint,String value,boolean secret){
            add(body,text(title,13,MUTED,true),12);
            EditText edit=field(hint,value,secret);add(body,edit,4);return edit;
        }
    }
    EditText field(String hint,String value,boolean secret){
        EditText e=new EditText(this);e.setSingleLine();e.setSaveEnabled(false);e.setTextSize(15);
        e.setTextColor(INK);e.setHintTextColor(0xff7084a1);
        e.setInputType(InputType.TYPE_CLASS_TEXT|(secret?InputType.TYPE_TEXT_VARIATION_PASSWORD:InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS));
        e.setHint(hint);e.setText(value);e.setMinHeight(dp(48));
        StateListDrawable states=new StateListDrawable();
        GradientDrawable focus=bg(WHITE,12);focus.setStroke(dp(2),BLUE);
        GradientDrawable normal=bg(BG,12);normal.setStroke(dp(1),LINE);
        states.addState(new int[]{android.R.attr.state_focused},focus);states.addState(new int[]{},normal);
        e.setBackground(states);pad(e,12,8);return e;
    }
    String value(EditText e){return e.getText().toString().trim();}
    void editResidential(boolean enable){
        Sheet d=new Sheet("住宅代理");
        String[] protocols={"HTTP","HTTPS","SOCKS5"};
        int[] selected={Arrays.asList(protocols).indexOf(p.protocol)};
        LinearLayout selector=col();
        Runnable redraw=new Runnable(){
            public void run(){
                selector.removeAllViews();
                add(selector,segments(protocols,selected[0],idx->{selected[0]=idx;run();}),0);
            }
        };
        redraw.run();add(d.body,selector,0);
        EditText host=d.input("服务器","域名或 IP 地址",p.host,false);
        EditText port=d.input("端口","1 – 65535",p.port,false);port.setInputType(InputType.TYPE_CLASS_NUMBER);
        EditText user=d.input("用户名","可选",p.user,false);
        EditText pass=d.input("密码","可选",p.pass,true);
        add(d.body,label("仅在本机加密保存。更改联网策略时现有连接可能中断。"),12);
        d.show(enable?"保存并开启住宅":"保存配置",()->{
            Profile entry=new Profile();
            entry.protocol=protocols[selected[0]];entry.host=value(host);entry.port=value(port);
            entry.user=value(user);entry.pass=pass.getText().toString();
            try{entry.validateResidential();}catch(Profile.Problem e){d.warn(e.getMessage());return;}
            d.dialog.dismiss();
            change(x->{x.protocol=entry.protocol;x.host=entry.host;x.port=entry.port;x.user=entry.user;
                x.pass=entry.pass;if(enable)x.residential=true;});
        },592);
    }
    void chooseFile(String key){
        fileTarget=key;
        Intent i=new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*");
        i.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION|Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION);
        startActivityForResult(i,FILE);
    }
    void refreshSubscription(Subscription item){
        if(!item.url.isEmpty())importProfile(item.url,null,item.id,"");
        else if(!item.document.isEmpty())importProfile("",Uri.parse(item.document),item.id,"");
        else{
            Toast.makeText(this,"请重新选择源文件，之后可直接刷新",Toast.LENGTH_LONG).show();
            chooseFile(item.id);
        }
    }
    void subscription(){
        LinearLayout box=card();
        boolean ready=!p.yaml.isEmpty();
        if(ready){
            LinearLayout head=row();
            grow(head,text(p.title(),19,INK,true),0);
            TextView badge=text("当前订阅",12,GREEN,true);
            badge.setBackground(bg(0xffdef6ef,12));pad(badge,12,4);head.addView(badge);
            add(box,head,0);add(box,label(p.label),8);
            if(p.refreshed>0)add(box,text("上次更新  "+date(p.refreshed,"yyyy-MM-dd HH:mm"),13,MUTED,false),4);
            LinearLayout actions=row();
            grow(actions,button("刷新订阅",true,()->refreshSubscription(p)),0);
            grow(actions,button("管理",false,()->manage(p)),8);
            add(box,actions,16);
            LinearLayout list=card(),bar=row();
            grow(bar,text("其他订阅  "+p.saved.size(),17,INK,true),0);
            bar.addView(button("＋ 添加",false,this::addSource));
            add(list,bar,0);
            if(!p.saved.isEmpty())bar.setPadding(0,0,0,dp(12));
            if(p.saved.isEmpty())add(list,label("可继续添加链接或文件。添加后再切换，当前连接保持不变。"),12);
            for(Subscription item:p.saved.values()){
                line(list);
                String sub=item.label+(item.balance().isEmpty()?"":"\n"+item.balance());
                add(list,entry(item.title(),sub,"切换 / 管理  ›",()->manage(item)),0);
            }
            usageCard();
        }else{
            heading(box,"添加第一份订阅","使用 Clash Meta 格式的 HTTPS 订阅链接，或从手机导入 YAML 文件。");
            add(box,button("导入订阅链接",true,()->url(null)),16);
            add(box,button("从文件导入",false,()->chooseFile("")),8);
            add(box,text("请只使用信任的订阅。节点选择与测速位于首页。",13,MUTED,false),12);
        }
        add(content,text("RelayHarbor  0.2.0   ·   Mihomo / CMFA 2.11.38",12,MUTED,false),16);
        add(content,button("开源许可",false,()->{
            Sheet s=new Sheet("开源许可");
            try{add(s.body,label(Vault.read(getAssets().open("NOTICE.md"))+"\n\n"+Vault.read(getAssets().open("COPYING"))
                +"\n\n"+Vault.read(getAssets().open("Apache-2.0.txt"))),0);}
            catch(Exception e){s.warn("无法读取许可文件");}
            s.show("",null,600);
        }),12);
    }
    void addSource(){
        Sheet d=new Sheet("添加订阅");
        add(d.body,label("每份订阅独立保存节点选择、前置和用量。"),0);
        add(d.body,button("导入订阅链接",true,()->url(null)),16);
        add(d.body,button("从文件导入",false,()->{d.dialog.dismiss();chooseFile("");}),8);
        d.show("",null,292);
    }
    void url(Subscription item){
        Sheet d=new Sheet(item==null?"添加在线订阅":"更换订阅链接");
        EditText title=d.input("订阅名称","选填，例如日常线路",item==null?"":item.title(),false);
        title.setFilters(new InputFilter[]{new InputFilter.LengthFilter(40)});
        EditText input=d.input("HTTPS 链接","https://…","",true);
        add(d.body,label("订阅可能包含私人令牌。链接只用于下载配置，不会显示在首页。"),12);
        d.show("导入并检查",()->{
            String u=value(input);
            if(!u.startsWith("https://")){d.warn("请填写 HTTPS 订阅地址");return;}
            d.dialog.dismiss();importProfile(u,null,item==null?"":item.id,value(title));
        },432);
    }
    void switchSource(String id){
        if(id.equals(p.id))return;
        task(()->{
            Profile next=Vault.load(this);
            next.activate(id);next.compile();
            HarborVpn.save(this,next);
            return next;
        },next->{
            p=next;selectedGroup="";
            Toast.makeText(this,"已切换至 "+p.title(),Toast.LENGTH_SHORT).show();
        });
    }
    void manage(Subscription item){
        boolean current=item==p;
        Sheet d=new Sheet(current?"管理当前订阅":"切换与管理");
        heading(d.body,item.title(),item.label);
        if(item.refreshed>0)add(d.body,label("上次更新  "+date(item.refreshed,"yyyy-MM-dd HH:mm")),4);
        if(!item.balance().isEmpty())add(d.body,label(item.balance()),4);
        if(item.usage.expires>0)add(d.body,label("到期  "+date(item.usage.expires,"yyyy-MM-dd")),4);
        add(d.body,entry("刷新订阅","","更新  ›",()->{d.dialog.dismiss();refreshSubscription(item);}),8);
        line(d.body);
        add(d.body,entry("重命名","","编辑  ›",()->rename(item)),0);
        line(d.body);
        add(d.body,entry("更换链接","","HTTPS  ›",()->url(item)),0);
        line(d.body);
        add(d.body,entry("重新选择文件","","YAML  ›",()->{d.dialog.dismiss();chooseFile(item.id);}),0);
        if(!current||p.saved.isEmpty()&&!HarborVpn.connected){
            TextView remove=button("移除订阅",false,()->removeSource(item));remove.setTextColor(RED);
            add(d.body,remove,12);
        }else add(d.body,label(p.saved.isEmpty()?"断开 VPN 后可移除最后一份订阅。":"要移除当前订阅，请先切换到另一份。"),12);
        if(!current&&HarborVpn.connected)add(d.body,label("切换会重新加载 VPN 规则，现有连接可能短暂中断。"),12);
        d.show(current?"完成":"切换到此订阅",()->{d.dialog.dismiss();if(!current)switchSource(item.id);},592);
    }
    void rename(Subscription item){
        Sheet d=new Sheet("重命名订阅");
        EditText input=d.input("订阅名称","不超过 40 个字符",item.title(),false);
        input.setFilters(new InputFilter[]{new InputFilter.LengthFilter(40)});
        d.show("保存",()->{
            String name=value(input);
            if(name.isEmpty()){d.warn("请输入订阅名称");return;}
            d.dialog.dismiss();
            task(()->{
                Profile x=Vault.load(this);x.get(item.id).name=name;Vault.save(this,x);return x;
            },x->p=x);
        },284);
    }
    void removeSource(Subscription item){
        Sheet d=new Sheet("移除订阅");
        add(d.body,label("移除「"+item.title()+"」及其节点选择和用量记录？手机中的原文件、住宅代理和应用策略都会保留。"),4);
        d.show("确认移除",()->{
            d.dialog.dismiss();
            task(()->{
                Profile x=Vault.load(this);
                String doc=x.get(item.id).document;
                x.removeSubscription(item.id,HarborVpn.connected||HarborVpn.busy);
                Vault.save(this,x);
                releaseUnused(x,doc);
                return x;
            },x->p=x);
        },300);
    }
    String date(long millis,String pattern){
        return new java.text.SimpleDateFormat(pattern,Locale.CHINA).format(new Date(millis));
    }
    TextView metric(LinearLayout box,String title,int margin){
        LinearLayout col=col();
        add(col,text(title,13,MUTED,false),0);
        TextView amount=text("",16,INK,true);add(col,amount,4);grow(box,col,margin);
        return amount;
    }
    void usageCard(){
        Usage u=p.usage;
        LinearLayout box=card();
        LinearLayout head=row();
        grow(head,text("订阅用量",17,INK,true),0);
        if(u.percent()>=0){
            head.addView(text(u.percent()+"%",16,u.percent()>=90?RED:BLUE,true));
            add(box,head,0);
            ProgressBar gauge=new ProgressBar(this,null,android.R.attr.progressBarStyleHorizontal);
            gauge.setMax(100);gauge.setProgress(u.percent());
            gauge.setProgressTintList(ColorStateList.valueOf(u.percent()>=90?RED:BLUE));
            add(box,gauge,12);
        }else add(box,head,0);
        if(u.used()>=0||u.total>0||u.down>=0||u.up>=0){
            LinearLayout totals=row();totals.setBaselineAligned(false);
            metric(totals,"已用",0).setText(Usage.bytes(u.used()));
            metric(totals,"剩余",12).setText(Usage.bytes(u.remaining()));
            add(box,totals,12);
            if(u.total>0)add(box,label("总额度  "+Usage.bytes(u.total)),12);
            add(box,label("上传 "+Usage.bytes(u.up)+"   ·   下载 "+Usage.bytes(u.down)),8);
            add(box,text("由服务商提供，刷新订阅时更新。",13,MUTED,false),8);
        }else{
            add(box,label(p.url.isEmpty()?"本地文件不含服务商额度信息。":"服务商未返回流量额度。"),8);
        }
        if(u.expires>0){
            boolean expired=System.currentTimeMillis()>=u.expires;
            add(box,text((expired?"已到期  ":"到期时间  ")+date(u.expires,"yyyy-MM-dd HH:mm"),14,expired?RED:MUTED,false),8);
        }
        LinearLayout live=card();
        heading(live,"本次 VPN 流量",HarborVpn.connected?"":"连接 VPN 后可查看实时上下行统计。");
        if(!HarborVpn.connected)return;
        LinearLayout totals=row();totals.setBaselineAligned(false);
        TextView up=metric(totals,"上传",0),down=metric(totals,"下载",12);add(live,totals,12);
        LinearLayout rates=row();rates.setBaselineAligned(false);
        TextView send=label(""),receive=label("");grow(rates,send,0);grow(rates,receive,12);add(live,rates,4);
        add(live,text("内核统计包含直连流量，实际扣费以服务商为准。",13,MUTED,false),12);
        trafficTick=new Runnable(){
            public void run(){
                if(this!=trafficTick||!resumed||!HarborVpn.connected)return;
                long total=HarborVpn.traffic(true),rate=HarborVpn.traffic(false);
                up.setText(Usage.bytes(Usage.unpack(total>>>32)));down.setText(Usage.bytes(Usage.unpack(total)));
                send.setText(Usage.bytes(Usage.unpack(rate>>>32))+"/s");
                receive.setText(Usage.bytes(Usage.unpack(rate))+"/s");
                root.postDelayed(this,1000);
            }
        };
        trafficTick.run();
    }
    void releaseFile(String doc){
        if(!doc.isEmpty())try{
            getContentResolver().releasePersistableUriPermission(Uri.parse(doc),Intent.FLAG_GRANT_READ_URI_PERMISSION);
        }catch(SecurityException ignored){}
    }
    void releaseUnused(Profile x,String doc){
        if(doc.isEmpty()||doc.equals(x.document))return;
        for(Subscription s:x.saved.values())if(s.document.equals(doc))return;
        releaseFile(doc);
    }
    String localName(Uri uri){
        String col=android.provider.OpenableColumns.DISPLAY_NAME;
        try(android.database.Cursor c=getContentResolver().query(uri,new String[]{col},null,null,null)){
            if(c!=null&&c.moveToFirst()){
                String name=c.getString(0).replaceFirst("(?i)\\.(ya?ml|txt)$","").trim();
                if(!name.isEmpty()&&name.length()<=40&&!name.contains("://"))return name;
            }
        }catch(RuntimeException ignored){}
        return "本地订阅";
    }
    void importProfile(String address,Uri uri,String target,String title){
        task(()->{
            Profile x=Vault.load(this);
            String active=x.id;
            if(target.isEmpty()){
                String base=title.isEmpty()?(uri==null?"在线订阅":localName(uri)):title;
                x.insert(x.availableName(base));
            }else{
                x.activate(target);
                if(!title.isEmpty())x.name=title;
            }
            for(Subscription other:x.saved.values()){
                boolean duplicate=uri==null?address.equals(other.url):uri.toString().equals(other.document);
                Profile.require(!duplicate,"此来源已添加，请刷新已有订阅");
            }
            String previous=x.document,oldYaml=x.yaml;
            if(uri==null){
                x.yaml=Vault.download(address,x);
                x.document="";
            }else{
                try{
                    java.io.InputStream in=getContentResolver().openInputStream(uri);
                    Profile.require(in!=null,"文件暂时不可用，请重新选择");
                    x.yaml=Vault.read(in);
                }catch(SecurityException|java.io.FileNotFoundException ex){
                    throw new Profile.Problem("原文件不可用，请通过「从文件导入」重新选择");
                }
                x.document=uri.toString();x.usage=Usage.parse(null);
            }
            x.url=address;
            Map<String,Object> c=x.parse();
            x.reconcileSelectors(c);
            if(!x.front.isEmpty()&&!Profile.names(c).contains(x.front))x.front="";
            x.compile();
            x.label=(uri==null?"在线订阅":"本地 YAML")+"  ·  "+Profile.list(c.get("proxies")).size()+" 个节点  ·  "+
                Profile.list(c.get("proxy-groups")).size()+" 个策略组";
            x.refreshed=System.currentTimeMillis();
            if(uri!=null)try{
                getContentResolver().takePersistableUriPermission(uri,Intent.FLAG_GRANT_READ_URI_PERMISSION);
            }catch(SecurityException ignored){
                if(!previous.equals(x.document))x.document="";
            }
            String nextDoc=x.document;
            try{
                if(!active.isEmpty()&&!active.equals(x.id)){
                    x.activate(active);
                    Vault.save(this,x);
                }else if(oldYaml.equals(x.yaml)&&c.get("proxy-providers")==null&&c.get("rule-providers")==null){
                    Vault.save(this,x);
                }else HarborVpn.save(this,x);
            }catch(Exception e){
                if(!previous.equals(nextDoc))releaseFile(nextDoc);
                throw e;
            }
            releaseUnused(x,previous);
            return x;
        },x->{
            p=x;
            Toast.makeText(this,target.isEmpty()?(p.saved.isEmpty()?"订阅已导入":"已添加，当前订阅不变"):"订阅已更新",Toast.LENGTH_SHORT).show();
        });
    }
    String groupTitle(String key){return key.startsWith(Profile.TAG)?"订阅节点":key;}
    String currentNode(String group){
        JSONObject obj=HarborVpn.groups.get(group);
        if(HarborVpn.connected && obj!=null)return obj.optString("now");
        List<String> keys=p.preview.get(group);
        String saved=p.choices.get(group);
        if(keys==null||keys.isEmpty())return "";
        return saved!=null&&keys.contains(saved)?saved:keys.get(0);
    }
    boolean manual(String group){
        JSONObject g=HarborVpn.groups.get(group);
        return !HarborVpn.connected || g!=null&&g.optBoolean("manual");
    }
    static int delay(JSONObject node){
        int ms=node==null?-1:node.optInt("delay",-1);
        return ms>0&&ms<65535?ms:Integer.MAX_VALUE;
    }
    String timing(String group,JSONObject node){
        if(!HarborVpn.connected)return "连接后可测速";
        if(group.equals(HarborVpn.testing))return "测速中…";
        int ms=delay(node);
        if(ms!=Integer.MAX_VALUE)return ms+" ms";
        return HarborVpn.measured.contains(group)?"无响应":"未测速";
    }
    void styleTest(TextView b,String group){
        boolean enabled=!busy&&!HarborVpn.busy&&HarborVpn.connected&&HarborVpn.testing.isEmpty();
        b.setEnabled(enabled);b.setAlpha(enabled?1f:.55f);
        b.setText(group.equals(HarborVpn.testing)?"测速中":"测速");
        b.setMinWidth(dp(80));
    }
    void nodeCard(){
        Set<String> keys=HarborVpn.connected?HarborVpn.groups.keySet():p.preview.keySet();
        LinearLayout box=card();
        if(!p.saved.isEmpty()){
            add(box,entry(p.title(),"当前订阅","切换  ›",()->{
                List<Item> options=new ArrayList<>();
                options.add(new Item(p.title(),p.label,p.id));
                for(Subscription s:p.saved.values())options.add(new Item(s.title(),s.label,s.id));
                picker("切换订阅",options,p.id,i->switchSource(i.key));
            }),0);
            line(box);
        }
        if(keys.isEmpty()){
            heading(box,"节点选择",HarborVpn.connected?"当前订阅没有可用的策略组。":"连接 VPN 后加载订阅的策略组与节点。");
            return;
        }
        if(!keys.contains(selectedGroup)){
            selectedGroup=keys.iterator().next();
            for(String name:keys)if(manual(name)){selectedGroup=name;break;}
        }
        String key=selectedGroup;
        LinearLayout head=row();
        TextView title=text(groupTitle(key)+(keys.size()>1?"  ▾":""),16,INK,true);
        title.setGravity(Gravity.CENTER_VERTICAL);title.setMinHeight(dp(48));
        if(keys.size()>1)action(title,bg(WHITE,12),v->{
            List<Item> groups=new ArrayList<>();
            for(String group:keys)groups.add(new Item(groupTitle(group),currentNode(group),group));
            picker("选择策略组",groups,key,i->{selectedGroup=i.key;render();});
        });
        grow(head,title,0);
        TextView test=button("测速",false,()->HarborVpn.checkGroup(key));
        styleTest(test,key);head.addView(test);add(box,head,0);
        String now=currentNode(key);
        JSONObject data=HarborVpn.groups.get(key),node=null;
        JSONArray nodes=data==null?null:data.optJSONArray("proxies");
        if(nodes!=null)for(int i=0;i<nodes.length();i++){
            JSONObject n=nodes.optJSONObject(i);
            if(n!=null&&now.equals(n.optString("name"))){node=n;break;}
        }
        String summary=(manual(key)?"当前节点":"自动选择")+"  ·  "+timing(key,node);
        add(box,entry(now.isEmpty()?"选择节点":now,summary,manual(key)?"切换  ›":"查看  ›",()->chooseGroup(key)),4);
    }
    void chooseGroup(String group){
        Sheet d=new Sheet(manual(group)?"切换节点":"节点延迟");
        d.base.removeView(d.pane);
        LinearLayout tools=row();
        EditText search=field("搜索节点","",false);grow(tools,search,0);
        TextView test=button("测速",false,()->HarborVpn.checkGroup(group));
        LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(WRAP,WRAP);
        lp.leftMargin=dp(8);tools.addView(test,lp);add(d.base,tools,12);
        TextView hint=text("",13,MUTED,false);add(d.base,hint,12);
        ListView list=new ListView(this);list.setDividerHeight(0);
        d.base.addView(list,new LinearLayout.LayoutParams(MATCH,0,1));
        List<JSONObject> shown=new ArrayList<>();
        BaseAdapter adapter=new BaseAdapter(){
            public int getCount(){return shown.size();}
            public Object getItem(int i){return shown.get(i);}
            public long getItemId(int i){return i;}
            public View getView(int idx,View recycled,ViewGroup parent){
                JSONObject node=shown.get(idx);
                String name=node.optString("name");
                boolean selected=name.equals(currentNode(group));
                LinearLayout r=row(),info=col();
                add(info,text(name,15,selected?BLUE:INK,true),0);
                String type=node.optString("type","订阅节点");
                add(info,text((selected?"已选  ·  ":"")+type,12,selected?BLUE:MUTED,false),4);
                grow(r,info,0);
                int ms=delay(node);
                int color=ms<Integer.MAX_VALUE?(ms<250?GREEN:0xff995600):MUTED;
                TextView tag=text(HarborVpn.connected?timing(group,node):"待连接",13,color,true);
                tag.setMaxWidth(dp(96));tag.setPadding(dp(8),0,0,0);r.addView(tag);
                r.setBackground(bg(selected?PALE:WHITE,12));pad(r,12,12);
                return r;
            }
        };
        list.setAdapter(adapter);
        list.setOnItemClickListener((parent,v,pos,id)->{
            if(!manual(group)||busy||HarborVpn.busy)return;
            String key=shown.get(pos).optString("name");d.dialog.dismiss();
            task(()->{Profile fresh=Vault.load(this);HarborVpn.select(this,fresh,group,key);return fresh;},x->p=x);
        });
        Runnable refresh=()->{
            styleTest(test,group);
            String query=normalize(value(search));shown.clear();
            JSONObject snapshot=HarborVpn.groups.get(group);
            JSONArray live=snapshot==null?null:snapshot.optJSONArray("proxies");
            if(HarborVpn.connected&&live!=null){
                for(int i=0;i<live.length();i++){
                    JSONObject n=live.optJSONObject(i);
                    if(n==null)continue;
                    String name=n.optString("name");
                    if(!name.startsWith(Profile.TAG)&&normalize(name).contains(query))shown.add(n);
                }
            }else{
                for(String name:p.preview.getOrDefault(group,Collections.emptyList())){
                    if(normalize(name).contains(query))shown.add(new JSONObject(Collections.singletonMap("name",name)));
                }
            }
            boolean measured=HarborVpn.measured.contains(group);
            if(measured)shown.sort(Comparator.comparingInt(MainActivity::delay));
            String message=measured?"按延迟从低到高排列":"点击测速，检测本组节点延迟";
            if(!HarborVpn.connected)message="可预选节点，连接 VPN 后可测速";
            else if(group.equals(HarborVpn.testing))message="正在检测本组节点延迟…";
            else if(!HarborVpn.issue.isEmpty())message=HarborVpn.issue;
            if(!manual(group))message="自动策略组  ·  "+message;
            hint.setText(shown.isEmpty()?"未找到匹配的节点":message);
            adapter.notifyDataSetChanged();
        };
        refreshNodes=refresh;
        d.dialog.setOnDismissListener(dialog->{if(refreshNodes==refresh)refreshNodes=null;});
        search.addTextChangedListener(new TextWatcher(){
            public void beforeTextChanged(CharSequence s,int a,int b,int c){}
            public void onTextChanged(CharSequence s,int a,int b,int c){}
            public void afterTextChanged(Editable e){refresh.run();}
        });
        refresh.run();d.show("",null,616);
    }
    void front(){
        if(p.yaml.isEmpty()){tab(1);return;}
        task(()->Profile.names(p.parse()),names->{
            List<Item> all=new ArrayList<>();all.add(new Item("自动选择","优先使用订阅最终规则中的代理组",""));
            for(String name:names)all.add(new Item(name,"仅用于全局和仅住宅 IP",name));
            picker("住宅前置",all,p.front,i->change(x->x.front=i.key));
        });
    }
    static final class Item {
        final String title,sub,key;
        Item(String title,String sub,String key){this.title=title;this.sub=sub;this.key=key;}
    }
    void picker(String title,List<Item> items,String selected,Consumer<Item> pick){
        Sheet d=new Sheet(title);
        d.base.removeView(d.pane);
        EditText search=field("搜索名称或关键字","",false);add(d.base,search,16);
        ListView list=new ListView(this);list.setDividerHeight(0);
        d.base.addView(list,new LinearLayout.LayoutParams(MATCH,0,1));
        TextView empty=label("没有匹配的结果");empty.setGravity(Gravity.CENTER);empty.setVisibility(View.GONE);
        d.base.addView(empty,new LinearLayout.LayoutParams(MATCH,0,1));list.setEmptyView(empty);
        ArrayList<Item> shown=new ArrayList<>(items);
        BaseAdapter adapter=new BaseAdapter(){
            public int getCount(){return shown.size();}
            public Object getItem(int idx){return shown.get(idx);}
            public long getItemId(int idx){return idx;}
            public View getView(int idx,View old,ViewGroup parent){
                Item i=shown.get(idx);
                LinearLayout r=entry(i.title,i.sub,i.key.equals(selected)?"已选":"›",()->{d.dialog.dismiss();pick.accept(i);});
                r.setFocusable(false);return r;
            }
        };
        list.setAdapter(adapter);
        list.setOnItemClickListener((parent,v,pos,id)->{d.dialog.dismiss();pick.accept(shown.get(pos));});
        search.addTextChangedListener(new TextWatcher(){
            public void beforeTextChanged(CharSequence s,int a,int b,int c){}
            public void onTextChanged(CharSequence s,int a,int b,int c){}
            public void afterTextChanged(Editable e){
                String key=normalize(e.toString());shown.clear();
                for(Item i:items)if(normalize(i.title+" "+i.key).contains(key))shown.add(i);
                adapter.notifyDataSetChanged();
            }
        });
        d.show("",null,616);
    }
    String normalize(String v){return v.toLowerCase(Locale.ROOT).replaceAll("[ ._\\-]","");}
    String appName(String pkg){
        try{return getPackageManager().getApplicationLabel(getPackageManager().getApplicationInfo(pkg,0)).toString();}
        catch(Exception e){return pkg;}
    }
    void apps(){
        LinearLayout header=card();
        heading(header,"应用独立设置","普通启动即可生效。未单独设置的应用跟随首页模式。");
        add(header,button("＋  添加应用",true,this::pickApp),16);
        LinearLayout rules=card();
        if(p.policies.isEmpty())heading(rules,"还没有独立策略","例如给浏览器设置「仅住宅 IP」，让其他应用按订阅分流。");
        boolean first=true;
        for(Map.Entry<String,String> e:p.policies.entrySet()){
            String pkg=e.getKey(),name=appName(pkg);
            if(!first)line(rules);first=false;
            add(rules,entry(name,pkg,e.getValue().equals("only")?"仅住宅 IP  ›":"原 Clash 规则  ›",()->policy(pkg,name)),0);
        }
        add(content,text("按 Android 识别到的联网应用匹配。共享 UID、系统代发及部分 UDP 连接可能无法区分。断开 VPN 后不再阻断。",13,MUTED,false),16);
    }
    void pickApp(){
        task(()->{
            Map<String,Item> apps=new LinkedHashMap<>();
            PackageManager pm=getPackageManager();
            Intent launch=new Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER);
            for(ResolveInfo r:pm.queryIntentActivities(launch,0)){
                String pkg=r.activityInfo.packageName;
                if(!pkg.equals(getPackageName()))apps.put(pkg,new Item(r.loadLabel(pm).toString(),pkg,pkg));
            }
            List<Item> all=new ArrayList<>(apps.values());
            all.sort((a,b)->a.title.compareToIgnoreCase(b.title));return all;
        },all->picker("选择应用",all,"",i->policy(i.key,i.title)));
    }
    void policy(String pkg,String name){
        Sheet d=new Sheet("联网策略");
        heading(d.body,name,pkg);
        String active=p.policies.get(pkg);
        add(d.body,entry("仅住宅 IP","住宅关闭或前置异常时阻断，可能影响共享 UID 的应用。","only".equals(active)?"已选":"›",()->{
            d.dialog.dismiss();change(x->x.policies.put(pkg,"only"));
        }),12);
        line(d.body);
        add(d.body,entry("原 Clash 规则","即使全局开启，也按原订阅分流。","original".equals(active)?"已选":"›",()->{
            d.dialog.dismiss();change(x->x.policies.put(pkg,"original"));
        }),0);
        if(active!=null)d.show("移除独立设置",()->{d.dialog.dismiss();change(x->x.policies.remove(pkg));},420);
        else d.show("",null,344);
    }
}
