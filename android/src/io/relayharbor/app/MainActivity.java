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
    int BG=0xfff3f6fb,INK=0xff152646,MUTED=0xff526b8b,BLUE=0xff1e5bdc,PALE=0xffeaf1ff,
        GREEN=0xff087f70,RED=0xffbb384b,WHITE=0xffffffff,LINE=0xffdfe7f3;
    static final int MATCH=-1,WRAP=-2;
    // On phones, cards and sheets share a 32 dp text inset from the screen edge.
    static final int PAGE_EDGE=16, CARD_INSET=16, SHEET_EDGE=12, FIELD_INSET=12;
    static final int SHEET_INSET=PAGE_EDGE+CARD_INSET-SHEET_EDGE-FIELD_INSET;
    static final int VPN=71,FILE=72,EXPORT=74,INSTALL_SOURCE=75,ACCENT=0xff205bd6,SELECT=0xff163f88;
    boolean dark,mapOpen,reveal,reloadPending;
    RouteMonitor.Location revealedAddress;
    String autoKey="";
    long nextAuto;
    Runnable autoTick=this::autoGroup;
    Profile p;
    int page;
    boolean resetScroll;
    boolean busy,registered,resumed;
    String fileTarget="",refreshing="",failedRefresh="";
    Runnable trafficTick,refreshProgress;
    String error="",pendingUpdate="",permissionUpdate="";
    Runnable refreshNodes;
    int visibleNodeCount;
    LinearLayout root,content;
    ScrollView scroll;
    Dialog sheet;
    final BroadcastReceiver receiver=new BroadcastReceiver(){
        @Override public void onReceive(Context c,Intent i){
            if(UpdateDownload.PROGRESS.equals(i.getAction())){
                if(resumed&&refreshProgress!=null)refreshProgress.run();
                return;
            }
            if(HarborVpn.CHANGED.equals(i.getAction())){
                if(sheet!=null)sheet.dismiss();
                if(busy)reloadPending=true;
                else task(()->Vault.load(MainActivity.this),v->p=v);
                return;
            }
            render();
            if(refreshNodes!=null)refreshNodes.run();
            finishDownload();
        }
    };
    @Override protected void onCreate(Bundle state){
        super.onCreate(state);
        if(state!=null){page=state.getInt("tab");fileTarget=state.getString("fileTarget","");}
        if(state!=null){
            pendingUpdate=state.getString("pendingUpdate","");
            permissionUpdate=state.getString("permissionUpdate","");
        }
        UpdateDownload.cleanup(getApplicationContext());
        dark=(getResources().getConfiguration().uiMode&0x30)==0x20;
        if(dark){
            BG=0xff0d1524;WHITE=0xff172339;LINE=0xff304362;PALE=0xff203657;
            INK=0xfff2f6ff;MUTED=0xffb0c3df;BLUE=0xff94bcff;GREEN=0xff64dfc3;RED=0xffff949d;
        }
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
        IntentFilter events=new IntentFilter(HarborVpn.STATE);events.addAction(HarborVpn.CHANGED);
        events.addAction(UpdateDownload.PROGRESS);
        if(Build.VERSION.SDK_INT>=33)registerReceiver(receiver,events,Context.RECEIVER_NOT_EXPORTED);
        else registerReceiver(receiver,events);
        registered=true;
        task(()->Vault.load(this),v->p=v);
    }
    @Override protected void onResume(){super.onResume();resumed=true;if(p!=null)render();finishDownload();}
    @Override protected void onPause(){
        resumed=false;reveal=false;root.removeCallbacks(autoTick);if(mapOpen)render();
        if(trafficTick!=null)root.removeCallbacks(trafficTick);
        super.onPause();
    }
    @Override protected void onDestroy(){
        if(!isChangingConfigurations()&&!HarborVpn.connected)
            HarborVpn.work.execute(()->{if(!HarborVpn.connected)HarborVpn.cancelCheck();});
        if(registered)unregisterReceiver(receiver);
        if(sheet!=null)sheet.dismiss();
        super.onDestroy();
    }
    @Override protected void onSaveInstanceState(Bundle b){
        super.onSaveInstanceState(b);b.putInt("tab",page);b.putString("fileTarget",fileTarget);
        b.putString("pendingUpdate",pendingUpdate);b.putString("permissionUpdate",permissionUpdate);
    }
    private Object backHandler;
    private void updateBack(){
        if(Build.VERSION.SDK_INT<33)return;
        if(page!=0&&backHandler==null){
            android.window.OnBackInvokedCallback callback=()->tab(0);
            getOnBackInvokedDispatcher().registerOnBackInvokedCallback(android.window.OnBackInvokedDispatcher.PRIORITY_DEFAULT,callback);
            backHandler=callback;
        }else if(page==0&&backHandler!=null){
            getOnBackInvokedDispatcher().unregisterOnBackInvokedCallback((android.window.OnBackInvokedCallback)backHandler);
            backHandler=null;
        }
    }
    @Override public void onBackPressed(){if(page!=0)tab(0);else super.onBackPressed();}
    void tab(int n){page=n;error="";resetScroll=true;render();}
    int dp(int n){return Math.round(n*getResources().getDisplayMetrics().density);}
    LinearLayout col(){LinearLayout v=new LinearLayout(this);v.setOrientation(LinearLayout.VERTICAL);return v;}
    LinearLayout row(){LinearLayout v=new LinearLayout(this);v.setGravity(Gravity.CENTER_VERTICAL);v.setBaselineAligned(false);return v;}
    void pad(View v,int x,int y){v.setPadding(dp(x),dp(y),dp(x),dp(y));}
    GradientDrawable bg(int color,int r){
        GradientDrawable g=new GradientDrawable();g.setColor(color);g.setCornerRadius(dp(r));return g;
    }
    void add(LinearLayout box,View v,int top){
        LinearLayout.LayoutParams a=new LinearLayout.LayoutParams(MATCH,WRAP);a.topMargin=dp(top);box.addView(v,a);
    }
    void grow(LinearLayout box,View v,int gap){
        LinearLayout.LayoutParams a=new LinearLayout.LayoutParams(0,WRAP,1);a.setMarginStart(dp(gap));box.addView(v,a);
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
        TextView b=text(name,15,primary?Color.WHITE:BLUE,true);
        b.setGravity(Gravity.CENTER);b.setMinHeight(dp(48));
        action(b,bg(primary?ACCENT:PALE,12),v->{if(!busy&&!HarborVpn.busy)click.run();});
        pad(b,12,8);
        if(busy||HarborVpn.busy){b.setAlpha(.55f);b.setEnabled(false);}
        return b;
    }
    LinearLayout card(){
        LinearLayout box=col();
        GradientDrawable border=bg(WHITE,20);border.setStroke(dp(1),LINE);box.setBackground(border);
        pad(box,CARD_INSET,16);add(content,box,16);return box;
    }
    void footnote(String message,int size){
        TextView note=text(message,size,MUTED,false);
        pad(note,CARD_INSET,0);
        add(content,note,16);
    }
    void heading(LinearLayout box,String title,String summary){
        add(box,text(title,17,INK,true),0);
        if(!summary.isEmpty())add(box,label(summary),8);
    }
    LinearLayout entry(String title,String subtitle,String tag,Runnable click){
        return entryWithDetail(title,subtitle.isEmpty()?null:text(subtitle,13,MUTED,false),tag,click);
    }
    LinearLayout entryWithDetail(String title,TextView subtitle,String tag,Runnable click){
        LinearLayout v=row(),lines=col();
        add(lines,text(title,16,INK,true),0);
        if(subtitle!=null)add(lines,subtitle,4);
        grow(v,lines,0);
        TextView t=text(tag,13,BLUE,true);t.setMaxWidth(dp(112));t.setGravity(Gravity.END);
        t.setPaddingRelative(dp(8),0,0,0);v.addView(t);
        action(v,bg(WHITE,12),x->{if(!busy&&!HarborVpn.busy)click.run();});
        pad(v,0,12);v.setMinimumHeight(dp(52));return v;
    }
    void line(LinearLayout v){
        View d=new View(this);d.setBackgroundColor(LINE);v.addView(d,MATCH,dp(1));
    }
    LinearLayout segments(String[] labels,int current,Consumer<Integer> select){
        LinearLayout bar=row();bar.setBackground(bg(PALE,16));pad(bar,4,4);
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
        RouteMonitor m=RouteMonitor.active;
        if(m!=null&&p!=null)m.manual.incrementAndGet();
        busy=true;error="";HarborVpn.issue="";render();
        HarborVpn.work.execute(()->{
            try{
                T result=job.call();
                if(result instanceof Profile){
                    Profile next=(Profile)result;
                    if(p!=null&&next.yaml.equals(p.yaml)&&next.homeGroup.equals(p.homeGroup)){
                        next.preview.putAll(p.preview);next.automatic.addAll(p.automatic);
                        next.providers=p.providers;next.previewIssue=p.previewIssue;
                    }
                    else try{next.indexNodes();}
                    catch(RuntimeException e){
                        // Older records must remain manageable even if newer validation rejects them.
                        next.preview.clear();
                        next.previewIssue=HarborVpn.message(e);
                    }
                }
                runOnUiThread(()->{
                    if(isDestroyed())return;
                    if(refreshing.equals(failedRefresh))failedRefresh="";
                    refreshing="";busy=false;done.accept(result);render();
                });
            }catch(Throwable ex){
                runOnUiThread(()->{
                    if(isDestroyed())return;
                    if(!refreshing.isEmpty())failedRefresh=refreshing;
                    refreshing="";busy=false;error=HarborVpn.message(ex);render();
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
        if(reloadPending&&!busy){reloadPending=false;task(()->Vault.load(this),v->p=v);return;}
        root.removeCallbacks(autoTick);
        if(resumed&&!busy&&page==0&&p!=null)root.postDelayed(autoTick,700);
        updateBack();
        if(trafficTick!=null){root.removeCallbacks(trafficTick);trafficTick=null;}
        int y=resetScroll||scroll==null?0:scroll.getScrollY();resetScroll=false;
        refreshProgress=null;
        root.removeAllViews();
        LinearLayout top=row();pad(top,PAGE_EDGE,12);
        ImageView icon=new ImageView(this);icon.setImageResource(R.drawable.icon);top.addView(icon,dp(32),dp(32));
        grow(top,text("RelayHarbor  "+AppUpdates.version(this),17,INK,true),10);
        boolean on=HarborVpn.connected;
        TextView chip=text(HarborVpn.busy?"处理中":HarborVpn.uncertain?"●  待确认":HarborVpn.locked?"●  保护中":on?"●  已连接":"○  未连接",12,HarborVpn.locked?RED:on?GREEN:MUTED,true);
        chip.setBackground(bg(dark?PALE:on?0xffdaf6ed:0xffe5ecf6,20));pad(chip,12,8);top.addView(chip);
        add(root,top,0);
        scroll=new ScrollView(this);scroll.setVerticalScrollBarEnabled(false);
        content=col();content.setPadding(dp(PAGE_EDGE),0,dp(PAGE_EDGE),dp(24));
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
        if(problem.isEmpty()&&p!=null)problem=p.previewIssue;
        if(!problem.isEmpty()){
            TextView t=text(problem,14,RED,false);t.setBackground(bg(dark?0xff46242e:0xffffe9ea,12));pad(t,CARD_INSET,12);add(content,t,8);
        }
        RouteMonitor session=RouteMonitor.active;
        if(session==null||session.after!=revealedAddress){reveal=false;revealedAddress=null;}
        if(p!=null){
            if(page==0)home();else if(page==1)subscription();else if(page==2)apps();else tools();
        }
        if(p!=null&&page==0){
            LinearLayout dock=col();pad(dock,PAGE_EDGE,8);dock.setBackgroundColor(WHITE);
            TextView connect=button(on?"断开 VPN":p.yaml.isEmpty()?"导入订阅":"连接 VPN",!on,this::toggleVPN);
            if(on)connect.setTextColor(RED);
            add(dock,connect,0);add(root,dock,0);
        }
        line(root);
        LinearLayout nav=row();nav.setBackgroundColor(WHITE);pad(nav,12,8);
        String[] titles={"首页","订阅","应用","工具"};
        for(int n=0;n<titles.length;n++){
            int idx=n;int color=page==idx?BLUE:MUTED;
            LinearLayout item=col();item.setGravity(Gravity.CENTER);item.setSelected(idx==page);
            final Path path=new Path();
            if(n==0){
                path.moveTo(3,11);path.lineTo(12,3);path.lineTo(21,11);path.lineTo(21,21);
                path.lineTo(15,21);path.lineTo(15,14);path.lineTo(9,14);path.lineTo(9,21);path.lineTo(3,21);path.close();
            }else if(n==1){
                path.addRect(3,5,21,10,Path.Direction.CW);path.addRect(3,14,21,19,Path.Direction.CW);
            }else if(n==3){
                path.moveTo(2,13);path.lineTo(7,13);path.lineTo(10,4);path.lineTo(14,20);path.lineTo(17,11);path.lineTo(22,11);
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
        String update=AppUpdates.available(this);
        if(!update.isEmpty()&&!update.equals(AppUpdates.prefs(this).getString("dismiss",""))){
            LinearLayout banner=row();banner.setBackground(bg(PALE,16));pad(banner,CARD_INSET,4);
            TextView link=text("新版 "+update+" · "+updateAction(update)+"  ›",15,BLUE,true);
            refreshProgress=()->link.setText("新版 "+update+" · "+updateAction(update)+"  ›");
            link.setMinHeight(dp(48));link.setGravity(Gravity.CENTER_VERTICAL);
            action(link,bg(PALE,12),v->updateTap(update));grow(banner,link,0);
            TextView hide=button("×",false,()->{
                AppUpdates.prefs(this).edit().putString("dismiss",update).apply();render();
            });
            hide.setContentDescription("隐藏此版本提醒");banner.addView(hide,dp(48),dp(48));
            add(content,banner,4);
        }
        boolean on=HarborVpn.connected;
        FrameLayout hero=new FrameLayout(this);
        GradientDrawable grad=new GradientDrawable(GradientDrawable.Orientation.TL_BR,new int[]{0xff122d67,0xff215ac8,0xff4197ed});
        grad.setCornerRadius(dp(24));hero.setBackground(grad);hero.setClipToOutline(true);
        hero.addView(new Beacon(this),new FrameLayout.LayoutParams(dp(120),dp(94),Gravity.END|Gravity.BOTTOM));
        LinearLayout copy=col();pad(copy,CARD_INSET,14);

        add(copy,text(HarborVpn.uncertain?"待确认":HarborVpn.locked?"已阻断":on?"已连接":HarborVpn.busy?"请稍候":"未连接",23,Color.WHITE,true),0);
        add(copy,text(HarborVpn.uncertain?"请暂停使用仅住宅应用":HarborVpn.locked?"仅住宅应用暂停联网":on?(p.residential?(p.global?"全局住宅":"规则分流"):"原订阅分流"):p.yaml.isEmpty()?"先导入一份订阅":"订阅已就绪",14,0xffe4f0ff,false),4);
        hero.addView(copy,MATCH,WRAP);add(content,hero,4);
        if(on){
            TextView flow=text("",13,Color.WHITE,true);add(copy,flow,10);
            trafficTick=new Runnable(){
                public void run(){
                    if(this!=trafficTick||!resumed||!HarborVpn.connected)return;
                    long rate=HarborVpn.traffic(false),total=HarborVpn.traffic(true);
                    flow.setText("↑ "+Usage.bytes(Usage.unpack(rate>>>32))+"/s   ↓ "+Usage.bytes(Usage.unpack(rate))+
                        "/s\n本次流量 "+Usage.bytes(Usage.unpack(total>>>32)+Usage.unpack(total)));
                    root.postDelayed(this,1000);
                }
            };
            trafficTick.run();
        }
        if(HarborVpn.locked){
            LinearLayout retry=card();
            heading(retry,"住宅链路未确认",(HarborVpn.onlyTunnel?"其他应用暂时使用系统网络。":"")+"检查前置节点与订阅后重新应用。断开 VPN 将解除保护。");
            add(retry,button("重新应用",true,()->change(x->{})),12);
        }
        if(!p.yaml.isEmpty()){
            RouteMonitor monitor=RouteMonitor.active;
            if(on&&monitor!=null&&!HarborVpn.locked)pathCards(monitor);
            nodeCard();
            if(on&&monitor!=null&&RouteMonitor.compare(this)&&!HarborVpn.locked)ipCard(monitor);
        }
        LinearLayout box=card(),r=row();
        grow(r,text("住宅 IP",18,INK,true),0);
        Switch sw=new Switch(this);sw.setContentDescription("住宅 IP");sw.setChecked(p.residential);
        sw.setEnabled(!busy&&!HarborVpn.busy);sw.setMinHeight(dp(48));
        sw.setOnClickListener(v->{
            sw.setChecked(p.residential);
            if(!p.residential&&!concrete(p.homeGroup,currentNode(p.homeGroup))){
                error="请先在首页的手动策略组选择具体代理节点";render();return;
            }
            if(p.home.id.isEmpty()){editResidential(Residence.EMPTY,true);return;}
            change(x->x.residential=!x.residential);
        });
        r.addView(sw);add(box,r,0);
        add(box,segments(new String[]{"规则模式","全局模式"},p.global?1:0,i->{
            if((i==1)!=p.global)change(x->x.global=i==1);
        }),4);
        add(box,label(p.residential?(p.global?"公网 TCP 经当前节点转至住宅，保留局域网访问。":"保留直连和拦截，代理请求经当前节点转至住宅。"):"住宅已关闭。VPN 连接时，已识别的「仅住宅 IP」请求会被阻断。"),12);
        if(p.home.id.isEmpty()){
            add(box,entry("配置住宅代理","HTTP / HTTPS / SOCKS5","添加  ›",()->editResidential(Residence.EMPTY,false)),8);
        }else{
            add(box,entry(p.home.title(),p.home.subtitle()+"  ·  共 "+(p.otherHomes.size()+1)+" 份",
                p.otherHomes.isEmpty()?"管理  ›":"切换  ›",this::manageHomes),8);
        }
        LinearLayout quick=card();
        add(quick,entry("应用独立设置",p.policies.isEmpty()?"未设置的应用跟随顶部模式":"已设置 "+p.policies.size()+" 个应用","管理  ›",()->tab(2)),0);
        if(on&&Build.VERSION.SDK_INT>=33&&checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS)!=PackageManager.PERMISSION_GRANTED)
            add(content,button("允许在通知栏查看并断开 VPN",false,()->requestPermissions(
                new String[]{android.Manifest.permission.POST_NOTIFICATIONS},73)),12);
        footnote("断开 VPN 后，应用策略停止生效。",13);
    }
    void toggleVPN(){
        if(HarborVpn.connected){
            startService(new Intent(this,HarborVpn.class).setAction(HarborVpn.STOP));return;
        }
        if(p.yaml.isEmpty()){tab(1);return;}
        if(RouteMonitor.enabled(this,RouteMonitor.IP)&&!RouteMonitor.compare(this)){
            new AlertDialog.Builder(this).setTitle("自动对比出口 IP")
                .setMessage("连接前会通过原网络请求 IPinfo，对方可见你的公网 IP。连接后及切换线路时按当前规则查询，结果默认遮挡。可随时在工具页关闭。")
                .setPositiveButton("同意并连接",(d,w)->consent(true))
                .setNegativeButton("关闭对比并连接",(d,w)->consent(false)).show();return;
        }
        HarborVpn.work.execute(HarborVpn::cancelCheck);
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
        if(request==INSTALL_SOURCE){
            String version=permissionUpdate;permissionUpdate="";
            if(!version.isEmpty()&&getPackageManager().canRequestPackageInstalls())installUpdate(version);
            else Toast.makeText(this,"未允许安装，可稍后点「安装更新」继续",Toast.LENGTH_LONG).show();
        }else if(request==EXPORT&&result==RESULT_OK&&data!=null&&data.getData()!=null){
            Uri dest=data.getData();
            if("content".equals(dest.getScheme()))task(()->{
                try(java.io.OutputStream out=getContentResolver().openOutputStream(dest,"wt")){
                    out.write(Journal.read(this).getBytes(java.nio.charset.StandardCharsets.UTF_8));
                }
                return "日志已导出";
            },msg->Toast.makeText(this,msg,Toast.LENGTH_SHORT).show());
        }else if(request==VPN){
            if(result==RESULT_OK)startVpn();
            else{error="没有获得 VPN 授权";render();}
        }else if(request==FILE&&result==RESULT_OK&&data!=null&&data.getData()!=null){
            Uri uri=data.getData();
            if(!"content".equals(uri.getScheme()))return;
            importProfile("",uri,fileTarget,"");
        }
    }

    final class Sheet {
        final Dialog dialog=new Dialog(MainActivity.this,dark?android.R.style.Theme_Material_NoActionBar:android.R.style.Theme_Material_Light_NoActionBar);
        final LinearLayout body=col(), base=col();
        final ScrollView pane=new ScrollView(MainActivity.this);
        final TextView warning=text("",14,RED,false);
        Sheet(String title){this(title,false);}
        Sheet(String title,boolean form){
            if(sheet!=null)sheet.dismiss();sheet=dialog;
            dialog.requestWindowFeature(Window.FEATURE_NO_TITLE);
            base.setBackground(bg(WHITE,24));pad(base,SHEET_INSET,16);
            // Form fields and selectable rows supply their own inset inside the painted background.
            if(!form)pad(body,FIELD_INSET,0);
            pad(warning,FIELD_INSET,0);
            LinearLayout head=row();pad(head,FIELD_INSET,0);grow(head,text(title,20,INK,true),0);
            TextView close=button("×",false,dialog::dismiss);close.setTextSize(22);close.setContentDescription("关闭");
            head.addView(close,dp(48),dp(48));add(base,head,0);
            pane.addView(body);pane.setVerticalScrollBarEnabled(false);
            LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(MATCH,0,1);lp.topMargin=dp(12);
            base.addView(pane,lp);warning.setVisibility(View.GONE);add(base,warning,8);
        }
        void warn(String msg){warning.setText(msg);warning.setVisibility(View.VISIBLE);}
        void show(String title,Runnable accept,int goal){
            if(accept!=null){
                LinearLayout actions=col();pad(actions,FIELD_INSET,0);
                add(actions,button(title,true,accept),0);add(base,actions,12);
            }
            // Measure against the area above the keyboard, including on edge-to-edge Android 15.
            FrameLayout surround=new FrameLayout(MainActivity.this){
                @Override protected void onMeasure(int widthSpec,int heightSpec){
                    int width=MeasureSpec.getSize(widthSpec)-getPaddingLeft()-getPaddingRight();
                    int height=MeasureSpec.getSize(heightSpec)-getPaddingTop()-getPaddingBottom();
                    FrameLayout.LayoutParams params=(FrameLayout.LayoutParams)base.getLayoutParams();
                    params.width=Math.max(1,Math.min(dp(520),width-2*dp(SHEET_EDGE)));
                    int desired=goal;
                    if(refreshNodes!=null)desired=Math.min(goal,306+74*Math.max(3,visibleNodeCount));
                    params.height=Math.max(1,Math.min((int)(height*.90f),dp(desired)));
                    super.onMeasure(widthSpec,heightSpec);
                }
            };
            surround.setOnClickListener(v->dialog.dismiss());
            base.setClickable(true);
            FrameLayout.LayoutParams position=new FrameLayout.LayoutParams(WRAP,WRAP,Gravity.BOTTOM|Gravity.CENTER_HORIZONTAL);
            position.bottomMargin=dp(8);
            surround.addView(base,position);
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
        void formLabel(TextView line){
            pad(line,FIELD_INSET,0);add(body,line,12);
        }
        EditText input(String title,String hint,String value,boolean secret){
            formLabel(text(title,13,MUTED,true));
            EditText edit=field(hint,value,secret);add(body,edit,4);return edit;
        }
    }
    EditText field(String hint,String value,boolean secret){
        EditText e=new EditText(this);e.setSingleLine();e.setSaveEnabled(false);e.setTextSize(15);
        e.setTextColor(INK);e.setHintTextColor(MUTED);
        e.setInputType(InputType.TYPE_CLASS_TEXT|(secret?InputType.TYPE_TEXT_VARIATION_PASSWORD:InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS));
        e.setHint(hint);e.setText(value);e.setMinHeight(dp(48));
        StateListDrawable states=new StateListDrawable();
        GradientDrawable focus=bg(WHITE,12);focus.setStroke(dp(2),BLUE);
        GradientDrawable normal=bg(BG,12);normal.setStroke(dp(1),LINE);
        states.addState(new int[]{android.R.attr.state_focused},focus);states.addState(new int[]{},normal);
        e.setBackground(states);pad(e,FIELD_INSET,8);return e;
    }
    String value(EditText e){return e.getText().toString().trim();}
    // Only a change to the effective exit needs a live tunnel reload.
    void changeHome(Change change,boolean reopen){
        String expected=p.home.id;
        task(()->{
            Profile next=Vault.load(this);
            Profile.require(expected.equals(next.home.id),"当前住宅已变更，请重新选择");
            Residence previous=next.home;
            boolean wasEnabled=next.residential;
            change.update(next);
            if(wasEnabled!=next.residential||next.residential&&!previous.sameConnection(next.home))
                HarborVpn.save(this,next);
            else Vault.save(this,next);
            return next;
        },next->{
            p=next;
            if(reopen&&!next.home.id.isEmpty())manageHomes();
        });
    }
    void manageHomes(){
        Sheet d=new Sheet("住宅 IP 配置");
        add(d.body,label(p.residential?"点选即可切换出口，前置跟随首页节点。":"点选配置后，下次开启住宅 IP 时生效。"),0);
        for(Residence item:p.residences()){
            boolean current=item.id.equals(p.home.id);
            LinearLayout r=row();
            LinearLayout choice=entry(item.title(),item.subtitle(),current?"✓ 已选":"选用",()->{
                d.dialog.dismiss();
                if(!current)changeHome(x->x.selectHome(item.id),false);
            });
            if(current){
                TextView mark=(TextView)choice.getChildAt(1);
                mark.setTextColor(Color.WHITE);mark.setBackground(bg(SELECT,10));pad(mark,8,5);
            }
            choice.setSelected(current);grow(r,choice,0);
            TextView edit=button("编辑",false,()->editResidential(item,false));
            edit.setContentDescription("编辑 "+item.title());
            LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(WRAP,WRAP);
            lp.setMarginStart(dp(10));r.addView(edit,lp);
            add(d.body,r,8);line(d.body);
        }
        d.show("＋  添加住宅 IP",()->editResidential(Residence.EMPTY,false),
            Math.min(640,206+74*(p.otherHomes.size()+1)));
    }
    void removeHome(Residence item){
        new AlertDialog.Builder(this).setTitle("删除住宅配置")
            .setMessage("确认删除「"+item.title()+"」和对应的本机凭据？")
            .setNegativeButton("取消",null)
            .setPositiveButton("删除",(dialog,which)->{
                sheet.dismiss();
                changeHome(x->x.removeHome(item.id),true);
            }).show();
    }
    void editResidential(Residence item,boolean enable){
        boolean adding=item.id.isEmpty(),current=!adding&&item.id.equals(p.home.id);
        Sheet d=new Sheet(adding?"添加住宅 IP":"编辑住宅 IP",true);
        String[] protocols={"HTTP","HTTPS","SOCKS5"};
        int[] selected={Arrays.asList(protocols).indexOf(item.protocol)};
        LinearLayout selector=col();pad(selector,FIELD_INSET,0);
        Runnable redraw=new Runnable(){
            public void run(){
                selector.removeAllViews();
                add(selector,segments(protocols,selected[0],idx->{selected[0]=idx;run();}),0);
            }
        };
        redraw.run();add(d.body,selector,0);
        EditText title=d.input("配置名称","选填，默认使用服务器和端口",item.name,false);
        title.setFilters(new InputFilter[]{new InputFilter.LengthFilter(40)});
        EditText host=d.input("服务器","域名或 IP 地址",item.host,false);
        EditText port=d.input("端口","1 – 65535",item.port,false);port.setInputType(InputType.TYPE_CLASS_NUMBER);
        EditText user=d.input("用户名","可选",item.user,false);
        EditText pass=d.input("密码","可选",item.pass,true);
        CheckBox use=new CheckBox(this);
        if(!current&&!p.home.id.isEmpty()){
            use.setText("保存后选用此配置");use.setTextColor(INK);use.setMinHeight(dp(48));d.formLabel(use);
        }
        d.formLabel(label("本机加密保存。使用 Mihomo，前置跟随首页节点。切换出口可能短暂中断连接。"));
        if(!adding){
            if(current&&(p.residential||!p.otherHomes.isEmpty()))
                d.formLabel(label(p.otherHomes.isEmpty()?"关闭住宅 IP 后可删除此配置。":"请先选用另一份配置，再删除当前配置。"));
            else{
                TextView remove=button("删除配置",false,()->removeHome(item));remove.setTextColor(RED);
                LinearLayout wrap=col();pad(wrap,FIELD_INSET,0);add(wrap,remove,0);add(d.body,wrap,12);
            }
        }
        d.show(enable?"保存并开启住宅":"保存配置",()->{
            Residence edited=new Residence(adding?UUID.randomUUID().toString():item.id,value(title),
                value(host),value(port),protocols[selected[0]],value(user),pass.getText().toString());
            try{p.validateHome(edited,adding);}catch(Profile.Problem e){d.warn(e.getMessage());return;}
            boolean select=use.isChecked();
            d.dialog.dismiss();
            changeHome(x->{x.putHome(edited,adding,select);if(enable)x.residential=true;},
                !p.home.id.isEmpty()&&!select);
        },720);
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
    String summary(Subscription sub){
        Usage u=sub.usage;
        String usage=(u.used()<0?"已用未知":"已用 "+Usage.bytes(u.used()))+" / "+(u.total<0?"额度未知":Usage.bytes(u.total));
        String expiry=u.expires<0?"到期未知":(u.expires<=System.currentTimeMillis()?"已到期 ":"到期 ")+date(u.expires,"yyyy-MM-dd");
        String state=sub.id.equals(refreshing)?"刷新中…":sub.id.equals(failedRefresh)?"刷新失败 · 保留上次配置":
            sub.refreshed>0?"更新于 "+date(sub.refreshed,"MM-dd HH:mm"):"尚未刷新";
        return usage+"\n"+expiry+"  ·  "+state;
    }
    void subscription(){
        LinearLayout box=card();
        boolean ready=!p.yaml.isEmpty();
        if(ready){
            LinearLayout head=row();
            grow(head,text(p.title(),19,INK,true),0);
            TextView badge=text("✓ 当前订阅",12,Color.WHITE,true);
            badge.setBackground(bg(SELECT,12));pad(badge,12,4);head.addView(badge);
            add(box,head,0);add(box,label(p.label),8);
            add(box,text(summary(p),13,MUTED,false),4);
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
                String sub=item.label+"\n"+summary(item);
                add(list,entry(item.title(),sub,"切换 / 管理  ›",()->manage(item)),0);
            }
            usageCard();
        }else{
            heading(box,"添加第一份订阅","支持 HTTPS 和本地文件，可读取 Clash Meta YAML、逐行节点链接及单层 Base64。");
            add(box,button("导入订阅链接",true,()->url(null)),16);
            add(box,button("从文件导入",false,()->chooseFile("")),8);
            add(box,text("请只使用信任的订阅。节点选择与测速位于首页。",13,MUTED,false),12);
        }
        footnote("Mihomo / CMFA 2.11.38",12);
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
        add(d.body,label("每份订阅独立保存策略组、节点选择和用量。"),0);
        add(d.body,button("导入订阅链接",true,()->url(null)),16);
        add(d.body,button("从文件导入",false,()->{d.dialog.dismiss();chooseFile("");}),8);
        d.show("",null,292);
    }
    void url(Subscription item){
        Sheet d=new Sheet(item==null?"添加在线订阅":"更换订阅链接",true);
        EditText title=d.input("订阅名称","选填，例如日常线路",item==null||!item.manualName?"":item.title(),false);
        title.setFilters(new InputFilter[]{new InputFilter.LengthFilter(40)});
        EditText input=d.input("HTTPS 链接","https://…","",true);
        d.formLabel(label("订阅可能包含私人令牌。链接只用于下载配置，不会显示在首页。"));
        d.show("导入并检查",()->{
            String u=value(input);
            try{Sources.key(u);}catch(Profile.Problem e){d.warn(e.getMessage());return;}
            if(!value(title).isEmpty()&&Sources.clean(value(title)).isEmpty()){d.warn("请使用不含链接或凭据的名称");return;}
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
            p=next;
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
        Sheet d=new Sheet("重命名订阅",true);
        EditText input=d.input("订阅名称","不超过 40 个字符",item.title(),false);
        input.setFilters(new InputFilter[]{new InputFilter.LengthFilter(40)});
        d.show("保存",()->{
            String name=Sources.clean(value(input));
            if(name.isEmpty()){d.warn("请输入订阅名称");return;}
            d.dialog.dismiss();
            task(()->{
                Profile x=Vault.load(this);x.get(item.id).name=name;x.get(item.id).manualName=true;Vault.save(this,x);return x;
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
                if(x.id.equals(item.id))HarborVpn.resetChecks();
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
            LinearLayout totals=row();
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
        LinearLayout totals=row();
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
                return Sources.title(null,null,c.getString(0));
            }
        }catch(RuntimeException ignored){}
        return "";
    }
    void importProfile(String address,Uri uri,String target,String title){
        String doc=uri==null?"":uri.toString();
        String duplicate;
        try{duplicate=p==null?"":p.findSource(address,doc);}
        catch(Profile.Problem ex){error=ex.getMessage();render();return;}
        refreshing=target.isEmpty()?duplicate:target;
        task(()->{
            Profile x=Vault.load(this);
            String active=x.id,existing=x.findSource(address,doc);
            Profile.require(target.isEmpty()||existing.isEmpty()||existing.equals(target),"此来源已属于另一份订阅，请刷新原记录");
            String key=target.isEmpty()?existing:target;
            if(key.isEmpty())x.insert("");
            else x.activate(key);
            if(!x.manualName&&(!x.url.equals(address)||!x.document.equals(doc)))x.name="";
            if(!title.isEmpty()&&(key.isEmpty()||!target.isEmpty())){
                x.name=Sources.clean(title);x.manualName=!x.name.isEmpty();
            }
            String previous=x.document,oldYaml=x.yaml,source;
            if(uri==null){
                source=Vault.download(address,x);
            }else{
                try{
                    java.io.InputStream in=getContentResolver().openInputStream(uri);
                    Profile.require(in!=null,"文件暂时不可用，请重新选择");
                    source=Vault.read(in);
                }catch(SecurityException|java.io.IOException ex){
                    throw new Profile.Problem("文件读取失败或授权失效，请在管理中重新选择文件");
                }
                x.autoName(localName(uri));x.usage=Usage.parse(null);
            }
            if(x.name.isEmpty())x.name=x.availableName(uri==null?"在线订阅":"本地订阅",true);
            else if(key.isEmpty()||!x.manualName)x.name=x.availableName(x.name,true);
            x.document=doc;x.url=address;
            Map<String,Object> c=x.importText(source);
            x.label=(uri==null?"在线订阅":"本地文件")+"  ·  "+Profile.list(c.get("proxies")).size()+" 个节点  ·  "+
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
            }catch(Exception|LinkageError e){
                if(!previous.equals(nextDoc))releaseFile(nextDoc);
                throw e;
            }
            releaseUnused(x,previous);
            return x;
        },x->{
            p=x;
            Toast.makeText(this,target.isEmpty()&&duplicate.isEmpty()?(p.saved.isEmpty()?"订阅已导入":"已添加，当前订阅不变"):"订阅已更新",Toast.LENGTH_SHORT).show();
        });
    }
    String groupTitle(String key){return key.startsWith(Profile.TAG)?"订阅节点":key;}
    String currentNode(String group){
        JSONObject obj=HarborVpn.groups.get(group);
        if(HarborVpn.connected && obj!=null)return obj.optString("now");
        if(p.automatic.contains(group))return "";
        List<String> keys=p.preview.get(group);
        String saved=p.choices.get(group);
        if(keys==null||keys.isEmpty())return saved==null?"":saved;
        return saved!=null&&keys.contains(saved)?saved:keys.get(0);
    }
    boolean manual(String group){
        JSONObject g=HarborVpn.groups.get(group);
        return HarborVpn.connected?g!=null&&g.optBoolean("manual"):!p.automatic.contains(group);
    }
    int delay(String group,JSONObject node){
        if(node==null)return 0;
        int ms=HarborVpn.cached(group,node.optString("name"));
        return ms==0||ms==HarborVpn.TIMEOUT||ms>0&&ms<65535?ms:HarborVpn.FAILED;
    }
    String timing(String group,JSONObject node){
        if(group.equals(HarborVpn.testing))return "测速中…";
        int ms=delay(group,node);
        if(ms!=0)return latency(ms);
        return !HarborVpn.connected&&p.providers?"连接后可测速":"未测速";
    }
    void styleTest(TextView b,String group){
        boolean running=group.equals(HarborVpn.testing);
        boolean enabled=!busy&&!HarborVpn.busy&&(running||HarborVpn.testing.isEmpty()&&(HarborVpn.connected||!p.providers));
        b.setEnabled(enabled);b.setAlpha(enabled?1f:.55f);
        b.setText(running?"取消":"测速");
        b.setMinWidth(dp(80));
    }
    void nodeCard(){
        Set<String> keys=HarborVpn.connected?HarborVpn.groups.keySet():p.preview.keySet();
        LinearLayout box=card();
        if(p.saved.isEmpty()){
            add(box,entry(p.title(),"当前订阅","管理  ›",()->tab(1)),0);
            line(box);
        }else{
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
        String key=p.homeGroup;
        boolean available=keys.contains(key);
        LinearLayout head=row();
        TextView title=text(groupTitle(key)+(keys.size()>1||!available?"  ▾":""),16,INK,true);
        title.setGravity(Gravity.CENTER_VERTICAL);title.setMinHeight(dp(48));
        if(keys.size()>1||!available)action(title,bg(WHITE,12),v->{
            List<Item> groups=new ArrayList<>();
            for(String group:keys)groups.add(new Item(groupTitle(group),currentNode(group),group));
            picker("选择策略组",groups,key,i->choosePrimary(i.key));
        });
        grow(head,title,0);
        if(!available||!HarborVpn.connected&&p.preview.getOrDefault(key,Collections.emptyList()).isEmpty()){
            add(box,head,10);
            add(box,label(available?"连接 VPN 后加载本组节点。":"当前策略组不可用，请切换策略组。"),4);
            return;
        }
        TextView test=button("测速",false,()->HarborVpn.checkGroup(this,p,key));
        styleTest(test,key);head.addView(test);add(box,head,10);
        String now=currentNode(key);
        JSONObject data=HarborVpn.groups.get(key),node=null;
        JSONArray nodes=data==null?null:data.optJSONArray("proxies");
        if(nodes!=null)for(int i=0;i<nodes.length();i++){
            JSONObject n=nodes.optJSONObject(i);
            if(n!=null&&now.equals(n.optString("name"))){node=n;break;}
        }
        if(node==null)node=new JSONObject(Collections.singletonMap("name",now));
        String summary=(manual(key)?"当前节点":"自动选择")+"  ·  "+timing(key,node);
        add(box,entry(now.isEmpty()?(manual(key)?"选择节点":"自动选择"):now,summary,manual(key)?"切换  ›":"查看  ›",()->chooseGroup(key)),4);
        if(manual(key))frequent(box,key);
        RouteMonitor m=RouteMonitor.active;
        if(m!=null&&!m.message.isEmpty())add(box,label(m.message),8);
    }
    void choosePrimary(String group){
        if(group.equals(p.homeGroup))return;
        if(p.residential&&!concrete(group,currentNode(group))){error="住宅开启时需要具体代理节点，请先关闭住宅或选择其他手动组";render();return;}
        task(()->{
            Profile next=Vault.load(this);
            Profile.require(next.id.equals(p.id),"订阅已变更，请重新选择");
            next.homeGroup=group;
            HarborVpn.cancelCheck();
            if(next.residential||HarborVpn.connected)HarborVpn.save(this,next);
            else Vault.save(this,next);
            return next;
        },next->p=next);
    }
    void selectNode(String group,String key){
        if(p.residential&&!concrete(group,key)){error="住宅开启时需要具体代理节点";render();return;}
        task(()->{
            Profile fresh=Vault.load(this);
            Profile.require(fresh.id.equals(p.id),"订阅已变更，请重新选择");
            HarborVpn.select(this,fresh,group,key);
            return fresh;
        },x->p=x);
    }
    void autoGroup(){
        if(!resumed||busy||page!=0||p==null||!RouteMonitor.enabled(this,RouteMonitor.AUTO))return;
        String group=p.homeGroup;
        if(group.isEmpty()||HarborVpn.locked||HarborVpn.busy||
            (!HarborVpn.connected&&(p.providers||p.preview.getOrDefault(group,Collections.emptyList()).isEmpty())))return;
        String key=p.id+":"+p.refreshed+":"+HarborVpn.connected+":"+group;
        long now=SystemClock.elapsedRealtime();
        if(!key.equals(autoKey)){autoKey=key;nextAuto=0;}
        if(HarborVpn.testing.isEmpty()&&now>=nextAuto){
            Map<String,Integer> values=HarborVpn.results.getOrDefault(group,Collections.emptyMap());
            boolean stale=values.isEmpty();
            for(String name:values.keySet())if(HarborVpn.cached(group,name)==0){stale=true;break;}
            nextAuto=now+60000;
            if(stale)HarborVpn.checkGroup(this,p,group,true);
        }
        root.postDelayed(autoTick,Math.max(1000,nextAuto-now));
    }
    boolean concrete(String group,String name){
        return !name.isEmpty()&&!name.startsWith(Profile.TAG)&&manual(group)&&!Profile.bypass(name)&&
            !p.preview.containsKey(name)&&!HarborVpn.groups.containsKey(name);
    }
    int colorFor(int ms){
        switch(Watch.band(ms)){
            case 1:return GREEN;
            case 2:return dark?0xffffdf70:0xff846400;
            case 3:return dark?0xffffac67:0xffaf4e00;
            case 4:return RED;
            default:return ms==0?MUTED:RED;
        }
    }
    String latency(int ms){return ms>0?ms+" ms":ms==HarborVpn.TIMEOUT?"超时":ms<0?"失败":"未测速";}
    void frequent(LinearLayout box,String key){
        List<String> names=new ArrayList<>();
        JSONObject group=HarborVpn.groups.get(key);
        JSONArray live=group==null?null:group.optJSONArray("proxies");
        if(HarborVpn.connected&&live!=null){
            for(int i=0;i<live.length();i++){
                JSONObject n=live.optJSONObject(i);
                if(n!=null)names.add(n.optString("name"));
            }
        }else names.addAll(p.preview.getOrDefault(key,Collections.emptyList()));
        names.removeIf(name->name.startsWith(Profile.TAG)||!concrete(key,name));
        if(names.isEmpty())return;
        String now=currentNode(key);
        names.sort(Comparator.comparingInt(name->now.equals(name)?0:p.favorites.contains(name)?1:2));
        HorizontalScrollView h=new HorizontalScrollView(this);h.setHorizontalScrollBarEnabled(false);
        LinearLayout strip=row();h.addView(strip);add(box,h,4);
        for(String name:names.subList(0,Math.min(names.size(),8))){
            boolean current=now.equals(name);
            int ms=HarborVpn.cached(key,name);
            LinearLayout chip=col();
            TextView title=text((current?"✓  ":"")+(p.favorites.contains(name)?"★ ":"")+name,13,current?Color.WHITE:INK,true);
            title.setMaxWidth(dp(152));title.setSingleLine();title.setEllipsize(TextUtils.TruncateAt.END);
            add(chip,title,0);add(chip,text(latency(ms),12,current?0xffe2edff:colorFor(ms),true),3);
            action(chip,bg(current?SELECT:PALE,12),v->{if(!current&&!busy&&!HarborVpn.busy)selectNode(key,name);});
            chip.setSelected(current);pad(chip,12,9);chip.setMinimumHeight(dp(48));
            LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(WRAP,WRAP);
            if(strip.getChildCount()>0)lp.setMarginStart(dp(8));strip.addView(chip,lp);
        }
    }
    void favorite(String name){
        String id=p.id;
        boolean want=!p.favorites.contains(name);
        task(()->{
            Profile latest=Vault.load(this);
            Subscription sub=latest.get(id);
            if(want)sub.favorites.add(name);else sub.favorites.remove(name);
            Vault.save(this,latest);return latest;
        },next->{p=next;if(refreshNodes!=null)refreshNodes.run();});
    }
    void runMonitor(Consumer<RouteMonitor> run){
        RouteMonitor m=RouteMonitor.active;
        if(m!=null)HarborVpn.work.execute(()->{if(m==RouteMonitor.active)run.accept(m);});
    }
    void pathCards(RouteMonitor m){
        LinearLayout bar=row();add(content,bar,12);
        for(int k=0;k<2;k++){
            boolean front=k==0;
            int value=front?m.frontMs:m.homeMs;
            boolean off=!front&&!p.residential;
            LinearLayout cell=col();
            add(cell,text(front?"前置节点":"住宅全程",13,MUTED,true),0);
            add(cell,text(off?"未启用":m.measuring?"测速中…":latency(value),17,
                off||m.measuring?MUTED:colorFor(value),true),5);
            action(cell,bg(WHITE,16),v->runMonitor(x->x.speed(true)));
            cell.setContentDescription((front?"前置节点":"住宅全程")+" "+(off?"未启用":latency(value))+(m.measuring?"，取消测速":"，重新测速"));
            pad(cell,CARD_INSET,12);grow(bar,cell,k*10);
        }
    }
    void consent(boolean yes){
        RouteMonitor.prefs(this).edit().putBoolean("notice",yes).putBoolean(RouteMonitor.IP,yes).apply();
        toggleVPN();
    }
    String location(RouteMonitor.Location loc){
        return loc==null?"暂无结果":(loc.country.isEmpty()?"":loc.country+"  ")+(reveal?loc.ip:"•••.•••.•••.•••");
    }
    void ipCard(RouteMonitor m){
        LinearLayout box=card();
        RouteMonitor.Location a=m.before,b=m.after;
        String state=m.checkingIp?"查询中…":a==null||b==null?"按当前规则查询":a.ip.equals(b.ip)?"出口未变化":"出口已变化";
        add(box,entry("出口 IP",state,mapOpen?"收起  ▴":"地图  ▾",()->{mapOpen=!mapOpen;reveal=false;render();}),0);
        if(!mapOpen)return;
        Beacon.Atlas atlas=new Beacon.Atlas(this,a,b,dark);
        box.addView(atlas,MATCH,dp(152));
        add(box,text("●  之前   "+location(a),14,BLUE,true),12);
        add(box,text("●  当前   "+location(b),14,GREEN,true),8);
        add(box,label("IPinfo 近似位置，可能与实际位置不同。"),8);
        LinearLayout actions=row();
        grow(actions,button(reveal?"遮挡 IP":"显示 IP",false,()->{reveal=!reveal;revealedAddress=reveal?m.after:null;render();}),0);
        grow(actions,button("重新查询",false,()->runMonitor(RouteMonitor::queryAfter)),8);add(box,actions,12);
    }
    void toggle(LinearLayout box,String title,String key,boolean allowed){
        LinearLayout r=row();
        grow(r,text(title,15,allowed?INK:MUTED,true),0);
        Switch sw=new Switch(this);sw.setContentDescription(title);sw.setMinHeight(dp(52));
        sw.setChecked(RouteMonitor.enabled(this,key)&&allowed);sw.setEnabled(allowed&&!busy&&!HarborVpn.busy);
        sw.setOnClickListener(v->{
            boolean yes=sw.isChecked();
            SharedPreferences.Editor e=RouteMonitor.prefs(this).edit().putBoolean(key,yes);
            if(key.equals(RouteMonitor.IP)){e.putBoolean("notice",yes);reveal=false;}
            if(key.equals(RouteMonitor.SWITCH)&&!yes)e.putBoolean(RouteMonitor.CROSS,false);
            e.apply();
            if(key.equals(RouteMonitor.AUTO)){
                nextAuto=0;
                if(!yes)HarborVpn.work.execute(()->{HarborVpn.cancelCheck();runOnUiThread(this::render);});
            }
            if(key.equals(AppUpdates.AUTO))AppUpdates.settings(this);
            else runMonitor(m->m.settings(key));
            render();
        });
        r.addView(sw);add(box,r,0);
    }
    UpdateDownload transfer(String version){
        UpdateDownload current=UpdateDownload.current;
        return current!=null&&version.equals(current.version)?current:null;
    }
    String updateAction(String version){
        UpdateDownload task=transfer(version);
        if(task!=null&&task.running)return task.status+" · 取消";
        if(UpdateDownload.ready(this,version)!=null)return "安装更新";
        return task==null?"下载并安装":"重新下载";
    }
    void updateTap(String version){
        if(version.isEmpty()||!version.equals(AppUpdates.available(this)))return;
        UpdateDownload task=transfer(version);
        if(task!=null&&task.running){
            pendingUpdate="";task.cancel("已取消下载");render();
        }else if(UpdateDownload.ready(this,version)!=null)installUpdate(version);
        else if(UpdateDownload.start(this,version)){
            pendingUpdate=version;render();
        }else Toast.makeText(this,"请等待线路稳定或当前下载结束",Toast.LENGTH_SHORT).show();
    }
    void finishDownload(){
        if(!resumed||pendingUpdate.isEmpty())return;
        UpdateDownload task=transfer(pendingUpdate);
        if(task!=null&&task.running)return;
        String version=pendingUpdate;pendingUpdate="";
        if(UpdateDownload.ready(this,version)!=null)installUpdate(version);
        else if(task!=null)Toast.makeText(this,task.status,Toast.LENGTH_LONG).show();
    }
    void installUpdate(String version){
        java.io.File apk=UpdateDownload.ready(this,version);
        if(apk==null){Toast.makeText(this,"安装包已失效，请重新下载",Toast.LENGTH_LONG).show();return;}
        try{
            if(!getPackageManager().canRequestPackageInstalls()){
                permissionUpdate=version;
                Toast.makeText(this,"请允许 RelayHarbor 安装更新，返回后继续",Toast.LENGTH_LONG).show();
                startActivityForResult(new Intent(android.provider.Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                    Uri.parse("package:"+getPackageName())),INSTALL_SOURCE);
                return;
            }
            startActivity(new Intent(Intent.ACTION_VIEW).setDataAndType(UpdateProvider.uri(apk),UpdateProvider.TYPE)
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION));
        }catch(ActivityNotFoundException|SecurityException e){
            permissionUpdate="";
            Toast.makeText(this,"无法启动安装，请检查系统安装权限",Toast.LENGTH_LONG).show();
        }
    }
    void updateCard(){
        SharedPreferences prefs=AppUpdates.prefs(this);
        String update=AppUpdates.available(this);
        long success=prefs.getLong("success",0);
        boolean checking=AppUpdates.checking();
        boolean blocked=HarborVpn.connected&&HarborVpn.locked;
        String status=success==0?"尚未检查":"上次成功检查 "+date(success,"MM-dd HH:mm");
        if(checking)status="正在检查 GitHub…";
        else if(blocked)status="线路恢复后可检查更新";
        else if(AppUpdates.failed(prefs))
            status="检查失败，请稍后重试";
        else if(success>0&&update.isEmpty())status="已是最新版本 · "+date(success,"MM-dd HH:mm");
        LinearLayout box=card(),head=row(),info=col();
        heading(info,"版本更新",status);grow(head,info,0);
        TextView check=button("立即检查",false,()->AppUpdates.manual(this));
        if(checking||blocked){check.setEnabled(false);check.setAlpha(.55f);}
        head.addView(check);add(box,head,0);
        if(!update.isEmpty()){
            UpdateDownload task=transfer(update);
            boolean running=task!=null&&task.running;
            String detail=running?task.status:UpdateDownload.ready(this,update)!=null?"安装包已校验":
                task!=null?task.status:"自动匹配设备，下载后由系统确认安装";
            TextView infoLine=text(detail,13,MUTED,false);
            if(running)refreshProgress=()->infoLine.setText(task.status);
            add(box,entryWithDetail("Android "+update,infoLine,running?"取消":updateAction(update)+"  ›",()->updateTap(update)),8);
        }
        toggle(box,"自动检查更新",AppUpdates.AUTO,true);
        add(box,label("每天在连接前通过原网络、连接后通过当前节点各检查一次。只提示正式版，不自动下载。"),0);
    }
    void tools(){
        updateCard();
        LinearLayout box=card();
        heading(box,"连接偏好","");
        toggle(box,"自动测速",RouteMonitor.AUTO,true);
        toggle(box,"自动对比出口 IP",RouteMonitor.IP,true);
        add(box,label("IPinfo 可见你的公网 IP。连接前使用原网络，连接后按当前规则查询。"),0);
        toggle(box,"自动切换节点",RouteMonitor.SWITCH,true);
        toggle(box,"允许跨订阅切换",RouteMonitor.CROSS,RouteMonitor.enabled(this,RouteMonitor.SWITCH));
        add(box,label("每 30 秒检查前置。当前订阅连续两轮无可用节点才检查备用订阅，切换后冷却 2 分钟。"),2);
        LinearLayout diag=card();
        RouteMonitor m=RouteMonitor.active;
        heading(diag,"线路诊断","通过当前规则发起请求。HEAD 403 不代表浏览器无法访问。");
        if(m==null||!HarborVpn.connected||HarborVpn.locked)add(diag,label("请先连接可用线路。"),10);
        else{
            if(m.diagnosing)add(diag,button("停止诊断",false,()->runMonitor(x->x.diagnose(null))),12);
            else{
                LinearLayout actions=row();
                grow(actions,button("单站测试",false,this::singleProbe),0);
                grow(actions,button("六站排查",true,()->runMonitor(x->x.diagnose(null))),8);
                add(diag,actions,12);
            }
            if(!m.report.isEmpty())add(diag,text(m.report,13,INK,false),12);
        }
        LinearLayout logs=card();
        add(logs,entry("本地日志","最多 64 KiB · 仅手动导出","查看  ›",this::logs),0);
    }
    void singleProbe(){
        Sheet d=new Sheet("单站测试",true);
        EditText address=d.input("HTTP(S) 或 WebSocket","https://example.com/","",false);
        d.formLabel(label("请勿输入账号、密钥或订阅地址。"));
        d.show("开始测试",()->{
            String url=value(address);
            if(url.isEmpty()){d.warn("请输入完整网址");return;}
            d.dialog.dismiss();runMonitor(x->x.diagnose(url));
        },390);
    }
    void logs(){
        Sheet d=new Sheet("本地日志");
        LinearLayout wrap=col();pad(wrap,FIELD_INSET,0);add(d.body,wrap,0);
        add(wrap,label("分享前请检查域名、节点和网络信息。"),0);
        add(wrap,button("清空日志",false,()->{Journal.clear(this);d.dialog.dismiss();}),8);
        String lines=Journal.read(this);
        add(wrap,text(lines.isEmpty()?"暂无记录":lines,12,INK,false),12);
        d.show("导出日志",()->{
            d.dialog.dismiss();
            startActivityForResult(new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                .setType("text/plain").putExtra(Intent.EXTRA_TITLE,"RelayHarbor.log.txt"),EXPORT);
        },640);
    }
    void chooseGroup(String group){
        Sheet d=new Sheet(manual(group)?"切换节点":"节点延迟");
        d.base.removeView(d.pane);
        LinearLayout tools=row();
        EditText search=field("搜索节点","",false);grow(tools,search,0);
        TextView test=button("测速",false,()->HarborVpn.checkGroup(this,p,group));
        LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(WRAP,WRAP);
        lp.setMarginStart(dp(8));tools.setPaddingRelative(0,0,dp(FIELD_INSET),0);tools.addView(test,lp);add(d.base,tools,12);
        int[] order={0};
        LinearLayout filters=col();pad(filters,FIELD_INSET,0);add(d.base,filters,10);
        Runnable drawOrder=new Runnable(){
            public void run(){
                filters.removeAllViews();
                add(filters,segments(new String[]{"原序","延迟","收藏"},order[0],idx->{
                    order[0]=idx;run();if(refreshNodes!=null)refreshNodes.run();
                }),0);
            }
        };
        drawOrder.run();
        LinearLayout options=row();pad(options,FIELD_INSET,0);
        TextView hint=text("",12,MUTED,false);grow(options,hint,0);
        CheckBox hide=new CheckBox(this);hide.setText("隐藏失败");hide.setTextSize(13);hide.setTextColor(INK);
        hide.setMinHeight(dp(48));options.addView(hide);add(d.base,options,0);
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
                add(info,text((selected?"✓  ":"")+name,15,selected?Color.WHITE:INK,true),0);
                String type=node.optString("type","订阅节点");
                add(info,text((selected?"已选  ·  ":"")+type,12,selected?0xffdbebff:MUTED,false),4);
                grow(r,info,0);
                int ms=delay(group,node);
                int color=selected?Color.WHITE:colorFor(ms);
                TextView tag=text(timing(group,node),13,color,true);
                tag.setMaxWidth(dp(96));tag.setPaddingRelative(dp(8),0,0,0);r.addView(tag);
                boolean saved=p.favorites.contains(name);
                TextView star=text(saved?"★":"☆",23,selected?Color.WHITE:saved?BLUE:MUTED,true);
                star.setGravity(Gravity.CENTER);star.setContentDescription((saved?"取消收藏 ":"收藏 ")+name);
                star.setOnClickListener(v->favorite(name));star.setFocusable(false);
                r.addView(star,dp(48),dp(48));
                r.setBackground(bg(selected?SELECT:WHITE,12));pad(r,FIELD_INSET,8);
                return r;
            }
        };
        list.setAdapter(adapter);
        list.setOnItemClickListener((parent,v,pos,id)->{
            if(!manual(group)||busy||HarborVpn.busy)return;
            String key=shown.get(pos).optString("name");d.dialog.dismiss();
            selectNode(group,key);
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
            shown.removeIf(n->hide.isChecked()&&delay(group,n)<0||order[0]==2&&!p.favorites.contains(n.optString("name")));
            if(order[0]==1)shown.sort(Comparator.comparingInt(n->{int ms=delay(group,n);return ms>0?ms:Integer.MAX_VALUE;}));
            String message=shown.size()+" 个节点";
            if(!HarborVpn.connected&&p.providers)message="含提供器的订阅请连接后测速";
            else if(group.equals(HarborVpn.testing))message="正在检测本组节点延迟…";
            else if(!HarborVpn.issue.isEmpty())message=HarborVpn.issue;
            if(!manual(group))message="自动策略组  ·  "+message;
            hint.setText(shown.isEmpty()?"未找到匹配的节点":message);
            if(query.isEmpty())visibleNodeCount=shown.size();
            adapter.notifyDataSetChanged();
        };
        refreshNodes=refresh;hide.setOnCheckedChangeListener((v,b)->refresh.run());
        d.dialog.setOnDismissListener(dialog->{if(refreshNodes==refresh)refreshNodes=null;});
        search.addTextChangedListener(new TextWatcher(){
            public void beforeTextChanged(CharSequence s,int a,int b,int c){}
            public void onTextChanged(CharSequence s,int a,int b,int c){}
            public void afterTextChanged(Editable e){refresh.run();}
        });
        refresh.run();d.show("",null,616);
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
                LinearLayout r=entry(i.title,i.sub,i.key.equals(selected)?"✓ 已选":"›",()->{d.dialog.dismiss();pick.accept(i);});
                pad(r,FIELD_INSET,12);r.setFocusable(false);return r;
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
        footnote("按 Android 识别到的联网应用匹配。共享 UID、系统代发及部分 UDP 连接可能无法区分。断开 VPN 后不再阻断。",13);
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
        add(d.body,entry("仅住宅 IP","住宅关闭或前置异常时阻断，可能影响共享 UID 的应用。","only".equals(active)?"✓ 已选":"›",()->{
            d.dialog.dismiss();change(x->x.policies.put(pkg,"only"));
        }),12);
        line(d.body);
        add(d.body,entry("原 Clash 规则","即使全局开启，也按原订阅分流。","original".equals(active)?"✓ 已选":"›",()->{
            d.dialog.dismiss();change(x->x.policies.put(pkg,"original"));
        }),0);
        if(active!=null)d.show("移除独立设置",()->{d.dialog.dismiss();change(x->x.policies.remove(pkg));},420);
        else d.show("",null,344);
    }
}
