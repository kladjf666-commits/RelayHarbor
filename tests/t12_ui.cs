using System;
using System.IO;
using System.Linq;
using System.Windows.Threading;
using System.Diagnostics;
using System.Collections.Generic;
using System.Windows;
using System.Windows.Input;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using RelayHarbor.Standalone;

class TestT12 {
    static string root;
    static void Check(bool pass,string label){if(!pass)throw new Exception(label);}
    static void DrawScaled(StandaloneUi ui, string name, int width, int height) {
        var panel=(FrameworkElement)ui.Win.Content;
        panel.Width=width; panel.Height=height;
        panel.Measure(new Size(width,height)); panel.Arrange(new Rect(0,0,width,height)); panel.UpdateLayout();
        panel.Measure(new Size(width,height)); panel.Arrange(new Rect(0,0,width,height)); panel.UpdateLayout();
        var image=new RenderTargetBitmap(width,height,96,96,PixelFormats.Pbgra32);
        var visual=new DrawingVisual();
        using(var dc=visual.RenderOpen()){
            dc.DrawRectangle(ui.Win.Background,null,new Rect(0,0,width,height));
            dc.DrawRectangle(new VisualBrush(panel){ViewboxUnits=BrushMappingMode.Absolute,
                Viewbox=new Rect(0,0,width,height),Stretch=Stretch.Fill,AutoLayoutContent=false},
                null,new Rect(0,0,width,height));
        }
        image.Render(visual);
        var encoder=new PngBitmapEncoder(); encoder.Frames.Add(BitmapFrame.Create(image));
        using(var stream=File.Create(Path.Combine(root,name+".png")))encoder.Save(stream);
    }
    static void CheckNoHorizontalOverflow(StandaloneUi ui, string label) {
        var scroll=ui.Get<ScrollViewer>("Viewport");
        Check(scroll.ScrollableWidth<=1.0,label+" horizontal overflow");
        Check(scroll.ViewportWidth>100,label+" viewport width");
    }

    static Button Pin(StandaloneUi ui,string city){
        return ui.Get<Canvas>("World").Children.OfType<Button>().FirstOrDefault(b=>(string)b.Tag==city);
    }
    static void Tap(Button b){
        Check(b!=null&&b.IsEnabled,"action enabled");
        b.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    }
    static void CheckLatencyAlignment(StandaloneUi ui){
        var tile=ui.Get<Border>("LatencyTile");
        Func<FrameworkElement,double> center=e=>e.TranslatePoint(new Point(e.ActualWidth/2,0),tile).X;
        foreach(var key in new[]{"Front","Home"}){
            var button=ui.Get<Button>(key=="Front"?"MapToggle":"CopyLocal");
            foreach(var suffix in new[]{"Label","Time"}){
                var text=ui.Get<TextBlock>(key+suffix);
                Check(text.ActualWidth>0&&Math.Abs(center(text)-center(button))<=1,key+suffix+" aligned with button");
            }
        }
    }
    static void CheckPair(StandaloneUi ui){
        var board=ui.Get<Grid>("AtlasLayout");
        var left=ui.Get<Border>("AtlasConsole");
        var right=ui.Get<Grid>("MapPanel");
        var a=left.TranslatePoint(new Point(),board);
        var b=right.TranslatePoint(new Point(),board);
        Check(a.Y==b.Y&&left.ActualHeight==right.ActualHeight,"equal panel heights");
        Check(left.ActualWidth==right.ActualWidth&&Math.Abs(b.X-a.X-left.ActualWidth-14)<=1,"equal panel widths and gutter");
        Console.WriteLine("Atlas panels {0}x{1} / {2}x{3}",left.ActualWidth,left.ActualHeight,right.ActualWidth,right.ActualHeight);
    }
    static void Press(StandaloneUi ui,string key){
        var b=ui.Get<Button>(key);Check(b.IsEnabled,key);
        b.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    }
    static void DrainOnce(StandaloneUi ui) {
        if(!ui.Busy)return;
        var frame=new DispatcherFrame();
        var timeout=Stopwatch.StartNew();
        var timer=new DispatcherTimer(DispatcherPriority.Normal);
        timer.Interval=TimeSpan.FromMilliseconds(8);
        timer.Tick+=delegate { if(!ui.Busy||timeout.ElapsedMilliseconds>=20000)frame.Continue=false; };
        timer.Start();
        try{Dispatcher.PushFrame(frame);}finally{timer.Stop();}
        Check(!ui.Busy,"UI dispatcher timeout");
    }
    static IEnumerable<Button> CardButtons(DependencyObject root){
        if(root is Button){yield return (Button)root;yield break;}
        for(int i=0;i<VisualTreeHelper.GetChildrenCount(root);i++)
            foreach(var btn in CardButtons(VisualTreeHelper.GetChild(root,i)))yield return btn;
    }
    static void Preview(){
        var s=new StState{betaVersion="1.2.4",coreVersion="v1.19.35",status="idle",mode="rule",modeLabel="规则",
            systemProxy=new StSysProxy{status="idle",adapterAvailable=true},
            residential=new StResidential{mode="rule",status="idle",apps=new StResApp[0]}};
        Dictionary<string,object> last=null;
        var ui=new StandaloneUi(delegate(Dictionary<string,object> request){
            last=request;
            if((string)request["action"]=="disconnect"){
                s.connected=false;s.status="imported";s.systemProxy.applied=false;
            }
            return s;
        },false);
        // Loaded paints controls before the first backend response in the live window.
        typeof(StandaloneUi).GetMethod("UpdateControls",System.Reflection.BindingFlags.NonPublic|System.Reflection.BindingFlags.Instance).Invoke(ui,null);
        Check(!ui.Get<Button>("ProbeIP").IsEnabled&&ui.Get<TextBlock>("IPValue").Text=="尚未连接","cold start without state");
        ui.ApplyState(s);
        s.recovery=new StRecovery{required=true,proxyRepairRequired=true};ui.ApplyState(s);
        Check(ui.Get<Border>("StartupNetwork").Visibility==Visibility.Visible&&ui.Get<Button>("StartupRestore").IsEnabled,"startup recovery available");
        s.recovery=null;ui.ApplyState(s);
        Check(ui.Get<Border>("StartupNetwork").Visibility==Visibility.Collapsed,"recovery hidden after repair");
        Check(!ui.Get<Button>("StartupRestore").IsEnabled&&!ui.Get<Button>("RecoveryContinue").IsEnabled,"no stale recovery action");
        foreach(var old in new[]{"CheckTun","MigratePreview","RecoveryInfo","SettingsScope","BetaBadge","LinkHint"})
            Check(ui.Win.FindName(old)==null,"removed "+old);
        Check(ui.Win.Title=="RelayHarbor 1.2.4","single version");
        s.supportsNodeLinks=true;ui.ApplyState(s);
        Check(ui.Win.Title=="RelayHarbor 1.2.4","node links keep title");
        s.supportsSubscriptionTitles=true;ui.ApplyState(s);
        s.hasBundledRoots=true;ui.ApplyState(s);
        Check(ui.Win.Title=="RelayHarbor 1.2.4","backend features keep title");
        foreach(var name in new[]{"ResMessage","ResFirefoxInfo","DiagError","HttpResult","WsResult"})
            Check(ui.Get<TextBlock>(name).Visibility==Visibility.Collapsed,"hide idle "+name);
        Check(!ui.Get<Button>("ProbeIP").IsEnabled&&!ui.Get<Button>("ProbeAll").IsEnabled,"offline probes blocked");
        Check(ui.Get<RadioButton>("ResMihomo").IsChecked==true,"fallback without Xray package");
        s.residential.xrayAvailable=true;
        s.residential.message="住宅已开启并已加载";
        ui.ApplyState(s);
        Check(ui.Get<RadioButton>("ResXray").IsChecked==true,"new HTTP defaults to Xray");
        Check(ui.Get<TextBlock>("ResMessage").Visibility==Visibility.Collapsed,"no redundant success");
        s.residential.error="连接失败";ui.ApplyState(s);
        Check(ui.Get<TextBlock>("ResMessage").Visibility==Visibility.Visible&&ui.Get<TextBlock>("ResMessage").Text=="连接失败","show actual failure");
        s.residential.error=s.residential.message=null;ui.ApplyState(s);
        foreach(string type in new[]{"Http","Https","Socks"}){
            ui.Get<RadioButton>("ResType"+type).IsChecked=true;
            ui.Get<TextBox>("ResServer").Text="192.0.2.10";
            ui.Get<TextBox>("ResPort").Text="8080";
            Press(ui,"ResSave");DrainOnce(ui);
            Check((string)last["action"]=="save_residential"&&(string)last["engine"]==(type=="Http"?"xray":"mihomo"),"save "+type);
        }
        ui.Get<RadioButton>("ResTypeHttp").IsChecked=true;
        ui.Get<RadioButton>("ResMihomo").IsChecked=true;ui.ApplyState(s);
        Check(ui.Get<RadioButton>("ResMihomo").IsChecked==true,"refresh keeps manual choice");
        s.residential.profile=new StResProfile{type="http",engine="mihomo"};ui.ApplyState(s);
        Check(ui.Get<RadioButton>("ResMihomo").IsChecked==true,"existing HTTP keeps Mihomo");
        s.residential.profile=null;s.residential.xrayAvailable=false;ui.ApplyState(s);
        last=null;
        DrawScaled(ui,"T12-empty",1168,844);
        Check(ui.Get<StackPanel>("NavPanel").Orientation==Orientation.Horizontal,"top navigation");
        Check(ui.Get<Grid>("MapPanel").ActualWidth>400,"wide map");
        Check(!ui.Get<Canvas>("World").Children.OfType<Button>().Any(),"no fake markers");
        Check(!ui.Get<RadioButton>("TakeoverTun").IsEnabled,"no unverified activation");
        s.supportsTun=true;ui.ApplyState(s);
        Check(ui.Get<RadioButton>("TakeoverTun").IsEnabled,"TUN available in supported builds");
        Check(ui.Get<TextBox>("PageDelayUrl").Text=="http://cp.cloudflare.com/generate_204"&&
              ui.Get<TextBox>("DelayUrl").Text==ui.Get<TextBox>("PageDelayUrl").Text,"same latency endpoint");
        Check(ui.Get<RadioButton>("TakeoverSystem").IsChecked==true,"system default");
        foreach(string kind in new[]{"Local","Tun","System"}){
            var choice=ui.Get<RadioButton>("Takeover"+kind);
            choice.IsChecked=true;
            choice.RaiseEvent(new RoutedEventArgs(ButtonBase.ClickEvent));
            ui.ApplyState(s);
            Check(choice.IsChecked==true,"preserve offline choice "+kind);
        }
        Press(ui,"Power");Check(ui.CurrentPage=="subscriptions","route to import when empty");
        DrawScaled(ui,"T12-import",1168,844);
        ui.ShowPage("home");
        const long gb=1073741824L;
        var sub=new StSub{id="sub-00000001",kind="https",name="远航 · 标准套餐",active=true,
            usage=new StUsage{known=true,used=47*gb,total=120*gb,remainingKnown=true,remaining=73*gb}};
        s.source=new StSource{id=sub.id,kind=sub.kind,name=sub.name,display="https://example.test"};
        s.status="imported";s.activeId=sub.id;s.subscriptions=new[]{sub};ui.ApplyState(s);
        s.groups=new[]{new StGroup{name="手动",members=new[]{"A","B"}}};ui.ApplyState(s);
        Press(ui,"OpenNodes");
        Check(ui.CurrentPage=="home"&&ui.Get<ListBox>("NodeChoices").Items.Count==2,"offline dropdown");
        ui.Get<TextBox>("NodeFilter").Text="B";
        var options=ui.Get<ListBox>("NodeChoices");
        Check(options.Items.Count==1,"dropdown search");
        Tap((Button)options.Items[0]);DrainOnce(ui);
        Check((string)last["action"]=="select"&&(string)last["node"]=="B","preselect without connect");
        s.connected=true;s.status="connected";s.systemProxy.confirmRequired=true;ui.ApplyState(s);
        Check(ui.Get<Button>("ProbeAll").IsEnabled&&ui.Get<TextBlock>("StatusText").Text=="系统代理待确认","probe before system takeover");
        s.systemProxy.confirmRequired=false;s.systemProxy.applied=true;ui.ApplyState(s);
        s.systemProxy.applied=false;
        foreach(string status in new[]{"external_detected","unverified"}){
            s.systemProxy.status=status;ui.ApplyState(s);
            Check(ui.Get<RadioButton>("TakeoverSystem").IsChecked==true,"preserve system selection "+status);
            Check(!ui.Get<TextBlock>("StatusText").Text.Contains("已连接"),"no false success "+status);
            last=null;
            ui.Get<RadioButton>("TakeoverSystem").RaiseEvent(new RoutedEventArgs(ButtonBase.ClickEvent));DrainOnce(ui);
            Check(last!=null&&(string)last["action"]=="switch_takeover"&&(string)last["takeover"]=="system"
                &&(bool)last["applyIfIdle"],"allow retry "+status);
        }
        s.systemProxy.status="applied";s.systemProxy.applied=true;ui.ApplyState(s);
        Press(ui,"Power");DrainOnce(ui);
        Check((string)last["action"]=="disconnect","power disconnects system proxy");
        ui.ApplyState(s);
        Check(ui.Get<RadioButton>("TakeoverSystem").IsChecked==true,"disconnect and refresh preserve system choice");
        Press(ui,"Power");DrainOnce(ui);
        Check((string)last["action"]=="connect"&&(string)last["takeover"]=="system","reconnect requests system via normal confirmation");
        last=null;
        ui.Get<RadioButton>("TakeoverTun").IsChecked=true;
        Press(ui,"Power");DrainOnce(ui);
        Check(last!=null&&(string)last["action"]=="connect"&&(string)last["takeover"]=="tun","power requests TUN");
        last=null;
        s.connected=true;s.status="connected";s.address="127.0.0.1:17890";s.port=17890;s.pid=100;
        s.tunActive=true;ui.ApplyState(s);
        Check(ui.Get<TextBlock>("StatusText").Text.Contains("TUN")&&ui.Get<RadioButton>("TakeoverSystem").IsEnabled,"TUN state readback");
        ui.Get<RadioButton>("TakeoverSystem").RaiseEvent(new RoutedEventArgs(ButtonBase.ClickEvent));DrainOnce(ui);
        Check((string)last["action"]=="switch_takeover"&&(string)last["takeover"]=="system","switch while connected");
        ui.ShowPage("diagnostics");
        ui.Get<TextBox>("WsUrl").Text="wss://echo.test/live";
        Press(ui,"TestWs");DrainOnce(ui);
        Check((string)last["action"]=="dashboard_probe"&&(string)last["target"]=="ws","manual ws");
        Press(ui,"TestHttp");DrainOnce(ui);Check((string)last["target"]=="http","manual http");
        DrawScaled(ui,"T1258-diagnostics",1152,822);
        ui.ShowPage("home");last=null;
        s.tunActive=false;
        s.systemProxy.applied=true;s.systemProxy.status="applied";s.systemProxy.takeover="system";
        s.groups=new[]{new StGroup{name="默认节点",type="select",now="新加坡  01",members=new[]{"新加坡  01","东京  02","香港  03",new string('W',160)}},
            new StGroup{name="自动选择",type="url-test",readOnly=true,now="东京  02",members=new[]{"东京  02"}}};
        s.delays=new[]{new StDelay{ms=42,text="42 ms",node="新加坡  01"},new StDelay{ms=215,text="215 ms",node="东京  02"},new StDelay{ms=86,text="86 ms",node="香港  03"}};
        s.residential.configured=true;s.residential.profile=new StResProfile{server="192.0.2.31",type="socks5",port=1080};
        s.apps=new[]{new StResApp{path=@"C:\Fixture\Design.exe",policy="residential"},new StResApp{path=@"C:\Fixture\Notes.exe",policy="original"}};
        s.residential.apps=s.apps;
        s.dashboard=new System.Collections.Generic.Dictionary<string,StProbe>{
            {"ip",new StProbe{status="ok",address="192.0.2.30",version="IPv4",location="新加坡 · Singapore",organization="AS64500   Example Networks",at="16:28:35"}},
            {"chatgpt",new StProbe{status="ok",ms=186,http=200}},
            {"gemini",new StProbe{status="redirect",ms=230,http=302}},
            {"youtube",new StProbe{status="ok",ms=92,http=200}}
        };
        s.traffic=new StTraffic{realtime=new StTrafficRealtime{known=true}};
        ui.ApplyState(s);
        var second=new StSub{id="sub-00000002",name="备用套餐",kind="https",
            usage=new StUsage{known=true,used=gb,total=8*gb,remainingKnown=true,remaining=7*gb,expire=1893456000}};
        s.subscriptions=new[]{sub,second};s.importedId=second.id;
        ui.ApplyState(s);s.importedId=null;
        var cards=ui.Get<ItemsControl>("PageSubscriptions");
        var card=(SubRow)cards.Items[1];
        Check(card.Name==second.name&&ui.Get<Grid>("RenameOverlay").Visibility==Visibility.Collapsed,"title only on card");
        Check(card.Hint.Contains(8.0.ToString("0.00")+" GiB")&&card.Hint.Contains(new DateTime(2030,1,1,0,0,0,DateTimeKind.Utc).ToLocalTime().ToString("yyyy-MM-dd HH:mm zzz")),"quota and local expiry");
        Check(ui.Get<TextBlock>("SubTitle").Text==sub.name&&ui.Get<TextBlock>("SubDetail").Text.Contains("GiB"),"active unchanged");
        second.name="海岸网络";second.updatedAt=DateTimeOffset.UtcNow.AddHours(-2).ToString("o");
        second.display="https://example.test";
        sub.updatedAt=DateTimeOffset.UtcNow.AddMinutes(-8).ToString("o");
        sub.usage.expire=1893456000;
        s.subscriptions=new[]{sub,second,new StSub{id="sub-00000003",name="本地配置",kind="local",updatedAt=second.updatedAt}};
        ui.ShowPage("subscriptions");ui.ApplyState(s);
        Check(((SubRow)cards.Items[1]).Name==second.name,"auto refresh title");
        DrawScaled(ui,"subscriptions-cards",1168,740);
        var panel=cards.ItemContainerGenerator.ContainerFromIndex(1);
        var actions=CardButtons(panel).ToDictionary(b=>(string)b.Tag);
        Tap(actions["refresh"]);DrainOnce(ui);
        Check((string)last["action"]=="refresh"&&(string)last["id"]==second.id,"refresh without switch");
        Tap(actions["switch"]);DrainOnce(ui);
        Check((string)last["action"]=="switch"&&(string)last["id"]==second.id,"switch by card");
        s.frontChoice=new StFrontChoice{id=second.id,name=second.name,live=true,revision="snap",
            nodes=new[]{"香港高速 01 · BGP","新加坡 02","Tokyo 03"}};
        Tap(actions["switch"]);DrainOnce(ui);
        var chooser=ui.Get<ListBox>("FrontChoices");
        Check(chooser.Items.Count==3&&!ui.Get<Button>("FrontConfirm").IsEnabled,"no automatic front");
        DrawScaled(ui,"front-choice",1168,740);
        ui.Get<TextBox>("FrontSearch").Text="tokyo";
        Check(chooser.Items.Count==1,"target filtering");
        chooser.SelectedIndex=0;
        Press(ui,"FrontConfirm");DrainOnce(ui);
        Check((string)last["front"]=="Tokyo 03"&&(string)last["frontRevision"]=="snap","choose live front");
        s.frontChoice.live=false;
        Press(ui,"FrontCancel");
        Tap(actions["switch"]);DrainOnce(ui);
        Check(ui.HandleShortcutKey(Key.Escape)&&ui.Get<Grid>("Workspace").IsEnabled,"defer front");
        Tap(actions["switch"]);DrainOnce(ui);
        chooser.SelectedIndex=1;
        s.frontChoice=null;
        Press(ui,"FrontConfirm");DrainOnce(ui);
        Check((string)last["action"]=="set_front"&&(string)last["node"]=="新加坡 02","offline front");
        Tap(actions["more"]);
        var menu=actions["more"].ContextMenu;
        Check(menu.IsOpen&&menu.Items.Count==3,"rename and delete in menu");
        menu.IsOpen=false;
        ((MenuItem)menu.Items[0]).RaiseEvent(new RoutedEventArgs(MenuItem.ClickEvent));
        Check(ui.Get<Grid>("RenameOverlay").Visibility==Visibility.Visible&&ui.Get<TextBox>("PageSubName").Text==second.name,"rename on request");
        ui.Get<TextBox>("PageSubName").Text="新名称";
        ui.SubmitField("PageSubName");DrainOnce(ui);
        Check((string)last["action"]=="rename"&&(string)last["id"]==second.id&&(string)last["name"]=="新名称","rename target");
        DrawScaled(ui,"subscriptions-small",420,740);CheckNoHorizontalOverflow(ui,"subscriptions compact");
        last=null;ui.ShowPage("home");
        s.subscriptions=new[]{sub};ui.ApplyState(s);
        var prior=s.delays;
        s.delays=new[]{new StDelay{node="新加坡  01",state="error",text="内核返回 503"},
            new StDelay{node="东京  02",state="timeout",text="超时"},
            new StDelay{node="香港  03",state="ok",text="86 ms",ms=86}};
        s.delayRun=new StDelayRun{done=3,total=3};ui.ApplyState(s);
        Check(ui.Get<TextBlock>("RouteDelay0").Text=="内核返回 503","home retains failure reason");
        Check(ui.Get<TextBlock>("PageDelayInfo").Text.Contains("成功 1 · 超时 1 · 失败 1"),"delay result counts");
        s.delays=prior;s.delayRun=new StDelayRun();ui.ApplyState(s);
        s.dashboard["youtube"].residential=true;
        s.dashboard["claude"]=new StProbe{status="proxy_closed"};
        ui.ApplyState(s);
        Check(ui.Get<TextBlock>("ResultYouTube").Text=="住宅 · 92 ms" &&
              ui.Get<TextBlock>("ResultClaude").Text=="住宅链路断开","per-request residential evidence");
        foreach(int code in new[]{401,403,405,429,451,503}){
            s.dashboard["claude"]=new StProbe{status=code==503||code==405?"response":"limited",http=code,ms=243};
            ui.ApplyState(s);
            Check(ui.Get<TextBlock>("ResultClaude").Text=="243 ms"&&ui.Get<TextBlock>("HttpClaude").Text=="HEAD "+code,"status shown separately from latency");
            Check(ui.Get<Button>("ProbeClaude").ToolTip.ToString().Contains("GET"),"probe scope explained");
        }
        s.dashboard["claude"]=new StProbe{status="pending",queued=true};ui.ApplyState(s);
        Check(ui.Get<TextBlock>("HttpClaude").Visibility==Visibility.Collapsed,"clear stale HTTP result");
        Check(ui.Get<TextBlock>("ResultClaude").Text=="排队中"&&!ui.Get<Button>("ProbeAll").IsEnabled,"queued residential probe");
        s.dashboard["claude"]=new StProbe{status="tls_closed"};ui.ApplyState(s);
        Check(ui.Get<TextBlock>("ResultClaude").Text=="握手时断开","closure before completed TLS");
        s.dashboard["claude"]=new StProbe{status="rule_reject",route="reject"};ui.ApplyState(s);
        Check(ui.Get<TextBlock>("ResultClaude").Text=="本机规则拒绝","local reject");
        s.dashboard["claude"]=new StProbe{status="tls_closed",route="home"};ui.ApplyState(s);
        Check(ui.Get<TextBlock>("ResultClaude").Text=="住宅选路 · 握手时断开","home selected, not confirmed");
        s.dashboard["youtube"].residential=false;s.dashboard.Remove("claude");ui.ApplyState(s);
        var draw=typeof(StandaloneUi).GetMethod("DrawTraffic",System.Reflection.BindingFlags.Instance|System.Reflection.BindingFlags.NonPublic);
        var now=DateTime.UtcNow;
        for(int i=0;i<=60;i++){
            s.traffic.realtime.down=1048576*(4.5+1.6*Math.Sin(i*.34)+.45*Math.Sin(i*1.9)+.8*Math.Cos(i*.52)+3*Math.Pow(Math.Cos(i*.21),16));
            s.traffic.realtime.up=1048576*(1.1+.4*Math.Sin(i*.53)+.21*Math.Cos(i*1.51)+1.3*Math.Pow(Math.Sin(i*.31),12));
            draw.Invoke(ui,new object[]{s.traffic.realtime,now.AddSeconds(i-60)});
        }
        Check(!ui.Get<TextBlock>("IPValue").Text.Contains("192.")&&ui.Get<TextBlock>("IPValue").ToolTip==null,"private address masked");
        Press(ui,"RevealIP");Check(ui.Get<TextBlock>("IPValue").Text=="192.0.2.30","reveal IP");
        Press(ui,"RevealIP");
        Check(ui.Get<TextBlock>("ResultGemini").Text=="230 ms"&&ui.Get<TextBlock>("HttpGemini").Text=="HEAD 302 · 跳转"&&ui.Get<TextBlock>("ResultYouTube").Text=="92 ms","platform results");
        DrawScaled(ui,"T125-compact",1080,820);CheckPair(ui);
        DrawScaled(ui,"T125-wide",1440,960);CheckPair(ui);
        DrawScaled(ui,"T12-dashboard",1168,844);CheckPair(ui);
        Check(Grid.GetColumn(ui.Get<Grid>("MapPanel"))==1,"map next to console");
        Check(ui.Get<TextBlock>("RouteDelay0").Text=="42 ms","delay");
        Check(Pin(ui,"新加坡")!=null&&Pin(ui,"东京")!=null,"pins");
        Check(ui.Get<System.Windows.Shapes.Polyline>("MiniDown").Points.Count==61,"60s chart");
        DrawScaled(ui,"T12-mid",662,1060);
        CheckNoHorizontalOverflow(ui,"mid");
        Check(Grid.GetRow(ui.Get<Border>("AtlasConsole"))==0&&Grid.GetRow(ui.Get<Grid>("MapPanel"))==1,"controls above map");
        Check(ui.Get<Border>("ConnectionCell").ActualWidth>=ui.Get<Border>("ModeCell").ActualWidth,"mode fits hero");
        Check(ui.Get<UniformGrid>("NormalSegments").Visibility==Visibility.Visible,"normal mode choices");
        Check(ui.Get<Border>("AtlasConsole").Background.ToString()=="#FFFFFFFF","opaque controls");
        DrawScaled(ui,"T12-narrow",420,645);
        Check(ui.Get<UniformGrid>("SiteGrid").Columns==2,"two narrow site columns");
        Check(Grid.GetRow(ui.Get<Border>("ModeCell"))==1,"stack narrow");
        CheckNoHorizontalOverflow(ui,"narrow");
        Check(last==null,"rendering does not call the controller");
        Tap(Pin(ui,"东京"));DrainOnce(ui);
        Check((string)last["action"]=="select"&&(string)last["group"]=="默认节点"&&(string)last["node"]=="东京  02","pin selects real group member");
        last=null;
        Press(ui,"RoutePick2");DrainOnce(ui);
        Check((string)last["action"]=="select"&&(string)last["node"]=="香港  03","quick select");
        s.mode="global";s.front=s.groups[0].now;ui.ApplyState(s);
        Tap(Pin(ui,"香港"));DrainOnce(ui);
        Check((string)last["action"]=="set_front"&&(string)last["node"]=="香港  03","global front");
        s.mode="direct";ui.ApplyState(s);
        Check(!ui.Get<Canvas>("World").Children.OfType<System.Windows.Shapes.Path>().Any(p=>(string)p.Tag=="route"),"no proxy route in direct mode");
        s.mode="rule";s.front=null;var groups=s.groups;
        s.groups=new[]{new StGroup{name="未知",now="自定义",members=new[]{"自定义","Other"}}};
        ui.ApplyState(s);
        Check(!ui.Get<Canvas>("World").Children.OfType<Button>().Any(),"no invented coordinates");
        s.groups=groups;
        s.atlas=new AtlasData{revision="session-a",nodes=new[]{"东京  02","东京  05","香港  03","新加坡  01","US West","London","Sydney","Other"}};
        s.residential.enabled=true;s.residential.loaded=true;s.residential.mode="global";s.residential.front="东京  02";
        ui.ApplyState(s);
        Check(ui.Get<UniformGrid>("HomeSegments").Visibility==Visibility.Visible&&ui.Get<RadioButton>("HeroGlobal").IsChecked==true,"residential mode shown");
        DrawScaled(ui,"T125-world",1168,844);
        Check(Pin(ui,"美国")!=null&&Pin(ui,"伦敦")!=null&&Pin(ui,"悉尼")!=null,"world coverage");
        Check(!ui.Get<Canvas>("World").Children.OfType<Border>().Any(b=>(string)b.Tag=="unknown-exit")&&
            ui.Get<TextBlock>("AtlasNote").Text.Contains("未定位"),"unlocated exit has no invented coordinates");
        last=null;Tap(Pin(ui,"东京"));
        var list=ui.Get<ListBox>("AtlasItems");
        Check(list.Items.Count==2&&last==null,"same-city picker");
        DrawScaled(ui,"T125-picker",420,690);CheckNoHorizontalOverflow(ui,"picker");
        ui.Get<TextBox>("AtlasFilter").Text="05";
        Check(list.Items.Count==1,"city search");
        Tap((Button)list.Items[0]);DrainOnce(ui);
        Check((string)last["action"]=="set_front"&&(string)last["node"]=="东京  05"&&(string)last["atlasRevision"]=="session-a","home front");
        Check(ui.Get<TextBlock>("AtlasTrail").Text.Contains("东京  02"),"no optimistic switch");
        s.atlas.nodes=new[]{"东京  02","香港  03","新加坡  01","首尔 01"};
        var ip=s.dashboard["ip"];ip.coords=new[]{34.1,-118.2};ip.location="US · Los Angeles";
        ui.ApplyState(s);
        Check(ui.Get<TextBlock>("AtlasNote").Text.Contains("IPinfo"),"unrelated request not a home exit");
        ip.ipSource="ipwho.is";ui.ApplyState(s);
        Check(ui.Get<TextBlock>("AtlasNote").Text.Contains("ipwho.is")&&
            ui.Get<TextBlock>("IPLocation").ToolTip.ToString().Contains("限流"),"actual backup provider");
        s.dashboard["ip"]=new StProbe{status="ip_rate_limit",http=429,ipSource="ipwho.is"};ui.ApplyState(s);
        Check(ui.Get<TextBlock>("IPValue").Text=="查询限流"&&Pin(ui,"exit")==null,"quota clears previous exit");
        ip.ipSource="IPinfo";s.dashboard["ip"]=ip;
        ip.residential=true;ip.homeTarget="其他策略组";ui.ApplyState(s);
        Check(ui.Get<TextBlock>("AtlasNote").Text.Contains("未确认"),"distinct policy exit remains separate");
        Check(Pin(ui,"exit")!=null&&!ui.Get<Canvas>("World").Children.OfType<Border>().Any(b=>(string)b.Tag=="unknown-exit"),"only measured exit visible");
        Check(!ui.Get<Canvas>("World").Children.OfType<System.Windows.Shapes.Path>().Any(p=>p.Stroke!=null&&p.Stroke.ToString()=="#FF059C87"),"no speculative green link");
        s.dashboard["claude"]=new StProbe{status="limited",http=403,ms=243};
        DrawScaled(ui,"IP-unverified",1168,844);
        ip.homeTarget=s.residential.front;ui.ApplyState(s);
        s.atlas.homeFront=s.residential.front;
        s.atlas.homeRevision="home-a";
        s.systemProxy.applied=false;s.systemProxy.confirmRequired=true;
        ui.ApplyState(s);
        Press(ui,"QuickSpeed");DrainOnce(ui);
        Check((string)last["action"]=="speed"&&(bool)last["home"]&&!(bool)last["auto"]&&
              (string)last["homeRevision"]=="home-a","quick speed while awaiting system proxy confirmation");
        s.atlas.homeDelay=new StDelay{node=s.residential.front,state="pending"};
        s.delayRun=new StDelayRun{id=5,speed=true,active=true,total=4};
        ui.ApplyState(s);
        Check(ui.Get<TextBlock>("HomeTime").Text=="测速中","residential measurement in progress");
        s.atlas.homeDelay=new StDelay{node=s.residential.front,state="ok",text="283 ms",ms=283};
        s.delayRun=new StDelayRun{id=5,speed=true,done=4,total=4};
        ui.ApplyState(s);
        Check(ui.Get<TextBlock>("HomeTime").Text=="283 ms"&&ui.Get<TextBlock>("FrontTime").Text=="215 ms","separate home delay");
        s.atlas.revision="auto-changed";ui.ApplyState(s);
        Check(ui.Get<TextBlock>("HomeTime").Text=="283 ms","unrelated group updates keep home speed");
        s.atlas.revision="session-a";s.systemProxy.confirmRequired=false;s.systemProxy.applied=true;
        ui.ApplyState(s);
        Check(ui.Get<TextBlock>("RouteDelay0").Foreground.ToString()!=ui.Get<TextBlock>("RouteDelay1").Foreground.ToString(),"colored delays");
        s.watch=new StWatch{automatic=true,
            origin=new StProbe{status="ok",address="192.0.2.11",location="CN · 上海",coords=new[]{31.2,121.5}},
            previous=new StProbe{status="ok",address="192.0.2.12",location="HK · 香港",coords=new[]{22.3,114.2}}};
        ui.ApplyState(s);
        var comparison=ui.Get<TextBlock>("IPOrg");
        Check(comparison.Text.Contains("IP 已变")&&!comparison.ToolTip.ToString().Contains("192.0.2."),"private IP comparison");
        Press(ui,"RevealIP");Check(comparison.Text.Contains("192.0.2.12"),"reveal previous IP");Press(ui,"RevealIP");
        Check(ui.Get<TextBlock>("HeroDetail").Text.Contains("127.0.0.1:"+s.port),"local address");
        DrawScaled(ui,"T125-home-narrow",420,700);CheckNoHorizontalOverflow(ui,"home narrow");CheckLatencyAlignment(ui);
        DrawScaled(ui,"T125-home",1168,844);CheckPair(ui);CheckLatencyAlignment(ui);
        Check(ui.Get<Border>("LatencyTile").ActualWidth==260&&Grid.GetColumn(ui.Get<Border>("PlatformTile"))==1,"standalone latency tile");
        ui.Get<RadioButton>("ThemeDark").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        DrawScaled(ui,"Speed-dark",1168,844);CheckLatencyAlignment(ui);
        Check(ui.Get<Border>("AtlasConsole").Background.ToString()=="#FF18263A","dark palette");
        Check(ui.Get<TextBlock>("HomeTime").Foreground.ToString()=="#FFFFAF76","readable latency on dark surface");
        ui.Get<RadioButton>("ThemeLight").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        Press(ui,"MapToggle");
        Check(ui.Get<Grid>("MapPanel").Visibility==Visibility.Collapsed,"collapse map");
        Check((string)ui.Get<Button>("MapToggle").Content=="展开地图","expand map available");
        DrawScaled(ui,"T125-folded",420,740);CheckNoHorizontalOverflow(ui,"folded narrow");CheckLatencyAlignment(ui);
        Press(ui,"MapToggle");
        s.watch=null;ui.ApplyState(s);
        DrawScaled(ui,"T125-restored",1168,844);CheckPair(ui);
        s.atlas.revision="session-b";s.atlas.homeRevision="home-b";s.atlas.homeDelay=null;s.delays=new StDelay[0];ui.ApplyState(s);
        Check(ui.Get<TextBlock>("HomeTime").Text=="未测速"&&ui.Get<TextBlock>("FrontTime").Text=="215 ms","keep leaf cache only");
        var tick=typeof(StandaloneUi).GetMethod("SpeedTick",System.Reflection.BindingFlags.NonPublic|System.Reflection.BindingFlags.Instance);
        last=null;Check((bool)tick.Invoke(ui,null),"schedule missing home");DrainOnce(ui);
        Check((string)last["action"]=="speed"&&(bool)last["auto"]&&(bool)last["home"]&&((string[])last["nodes"]).Length==0,"skip cached nodes");
        s.atlas.revision="session-a";s.delays=prior;ui.ApplyState(s);
        Check(Pin(ui,"exit")!=null&&ui.Get<TextBlock>("AtlasNote").Text.Contains("住宅查询出口"),"verified exit");
        Check(ui.Get<Canvas>("World").Children.OfType<System.Windows.Shapes.Path>().Count(p=>(string)p.Tag=="route")==2,"double hop");
        double before=Canvas.GetLeft(Pin(ui,"东京"));
        var privateMember=System.Reflection.BindingFlags.Instance|System.Reflection.BindingFlags.NonPublic;
        var wm=typeof(StandaloneUi).GetField("world",privateMember).GetValue(ui);
        wm.GetType().GetMethod("Shift",privateMember).Invoke(wm,new object[]{10.0,0.0});
        Check(Math.Abs(Canvas.GetLeft(Pin(ui,"东京"))-before-10)<1,"map drag delta");
        Press(ui,"ZoomFit");
        wm.GetType().GetMethod("ZoomAt",privateMember).Invoke(wm,new object[]{new Point(270,120),1.24});
        Check(Canvas.GetLeft(Pin(ui,"东京"))!=before,"pointer zoom");
        Press(ui,"ZoomFit");
        Press(ui,"ZoomOut");Check(Canvas.GetLeft(Pin(ui,"东京"))!=before,"zoom");
        Press(ui,"ZoomIn");Press(ui,"ZoomFit");
        Check(Math.Abs(Canvas.GetLeft(Pin(ui,"东京"))-before)<1,"fit");
        s.residential.mode="rule";s.atlas.ruleTargets=new[]{"默认节点"};ui.ApplyState(s);
        string leaf=s.groups[0].now;
        s.atlas.homeFront=ip.homeTarget=leaf;
        s.atlas.ruleTargets=new[]{leaf};ui.ApplyState(s);
        Check(ui.Get<TextBlock>("AtlasNote").Text.Contains("住宅查询出口"),"fixed leaf matched in rule scope");
        Check(ui.Get<Canvas>("World").Children.OfType<System.Windows.Shapes.Path>().Count(p=>(string)p.Tag=="route")==2,"fixed leaf route");
        DrawScaled(ui,"IP-rule",1168,844);
        ip.homeTarget="其他策略组";ui.ApplyState(s);
        Check(ui.Get<TextBlock>("AtlasNote").Text.Contains("未确认"),"other group cannot claim exit");
        s.atlas.homeFront=ip.homeTarget=s.residential.front;s.atlas.ruleTargets=new[]{"默认节点"};ui.ApplyState(s);
        Tap(Pin(ui,"香港"));DrainOnce(ui);
        Check((string)last["action"]=="select"&&(string)last["group"]=="默认节点","residential rule selection");
        Check(ui.Win.FindName("ResFront")==null,"no separate residential front field");
        Press(ui,"AtlasApps");DrawScaled(ui,"T125-app",1140,810);
        Check(ui.Get<TextBlock>("AtlasTrail").Text.Contains("住宅 IP"),"app chain");
        Press(ui,"AtlasScope");Tap((Button)list.Items[1]);
        Check(ui.Get<TextBlock>("AtlasTrail").Text.Contains("原订阅")&&Pin(ui,"东京")==null,"no fake original route");
        s.atlas.flows=new[]{new AtlasFlow{kind="home",node="东京  02",count=3},new AtlasFlow{kind="direct",count=2},
            new AtlasFlow{kind="proxy",node="香港  03",count=4},new AtlasFlow{kind="unknown",count=1}};
        Press(ui,"AtlasLive");DrawScaled(ui,"T125-live",1168,844);
        Check(ui.Get<TextBlock>("AtlasTrail").Text.Contains("10 条连接")&&Pin(ui,"香港")!=null,"live flow aggregation");
        s.atlas.flows=null;ui.ApplyState(s);Check(Pin(ui,"东京")==null,"stale flow removed");
        s.atlas=null;s.residential.enabled=false;s.residential.loaded=false;ip.coords=null;ip.residential=false;
        ui.ApplyState(s);Press(ui,"AtlasDefault");
        last=null;Press(ui,"ProbeYouTube");DrainOnce(ui);
        Check((string)last["action"]=="dashboard_probe"&&(string)last["target"]=="youtube","platform action");
        Press(ui,"ProbeIP");DrainOnce(ui);
        Check((string)last["target"]=="ip","IP action");
        s.atlas=new AtlasData{revision="nodes",nodes=s.groups[0].members};
        s.delayRun=new StDelayRun{id=6,done=3,total=3};
        s.delays=prior;ui.ApplyState(s);
        foreach(var name in new[]{"nodes","apps","subscriptions","settings","diagnostics","residential"}){
            ui.ShowPage(name);
            DrawScaled(ui,"T12-"+name,1168,844);CheckNoHorizontalOverflow(ui,name);
            DrawScaled(ui,"T12-"+name+"-narrow",420,600);CheckNoHorizontalOverflow(ui,name);
            if(name=="nodes"){
                var search=ui.Get<TextBox>("PageNodeFilter");
                search.Text="no matches";
                Check(ui.Get<ListBox>("PageNodes").Items.Count==0&&!ui.Get<Button>("PageApplyNode").IsEnabled,"filter blocks stale selection");
                search.Text="东京";
                Check(ui.Get<ListBox>("PageNodes").Items.Count>0,"search nodes");
                search.Clear();
                var order=ui.Get<ComboBox>("SpeedOrder");
                order.SelectedIndex=1;
                var pageList=ui.Get<ListBox>("PageNodes");
                Check(((NodeRow)pageList.Items[0]).Node=="新加坡  01"&&((NodeRow)pageList.Items[1]).Node=="香港  03","fast first");
                pageList.UpdateLayout();
                var star=CardButtons(pageList).First(b=>(string)b.Tag=="favorite"&&((NodeRow)b.DataContext).Node=="东京  02");
                last=null;Tap(star);order.SelectedIndex=3;
                Check(last==null&&((NodeRow)pageList.Items[0]).Node=="东京  02","favorite without switching");
                order.SelectedIndex=0;
                s.delayRun=new StDelayRun{id=7,total=2,done=2};
                s.delays=new[]{new StDelay{node="香港  03",state="error",text="失败"},new StDelay{node="东京  02",state="timeout",text="超时"}};
                ui.ApplyState(s);
                var hide=ui.Get<CheckBox>("HideFailed");hide.IsChecked=true;hide.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
                Check(!pageList.Items.OfType<NodeRow>().Any(r=>r.Node=="东京  02"||r.Node=="香港  03"),"hide failed");
                hide.IsChecked=false;hide.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
                s.delays=prior;s.delayRun=new StDelayRun();ui.ApplyState(s);
            }
            if(name=="apps"){
                var viewport=ui.Get<ScrollViewer>("Viewport");
                var bar=(ScrollBar)viewport.Template.FindName("PART_VerticalScrollBar",viewport);
                var track=(Track)bar.Template.FindName("PART_Track",bar);
                Check(bar.ActualWidth==12&&track.Thumb.ActualHeight>0,"slim scrollbar hit area");
                Check(((Border)track.Thumb.Template.FindName("Handle",track.Thumb)).Width==7,"slim thumb");
                viewport.PageDown();viewport.UpdateLayout();
                Check(viewport.VerticalOffset>0,"page scrolling still works");
            }
        }
        s.residential.profile.id="first";s.residential.profile.name="洛杉矶 · 工作";
        s.residential.profiles=new[]{s.residential.profile,
            new StResProfile{id="second",name="东京 · 备用",server="192.0.2.45",type="http",engine="xray",port=8080,username="user",hasPassword=true},
            new StResProfile{id="third",server="residential.gateway.example.test",type="https",port=443}};
        s.residential.enabled=true;s.residential.loaded=true;ui.ApplyState(s);
        DrawScaled(ui,"T124-profiles",1080,720);
        DrawScaled(ui,"T124-profiles-small",420,600);CheckNoHorizontalOverflow(ui,"profiles");
        var profileList=ui.Get<ItemsControl>("OtherProfiles");
        Check(profileList.Items.Count==2&&!ui.Get<Button>("DeleteResidential").IsEnabled,"protected current profile");
        var profileActions=CardButtons(profileList).ToArray();
        Tap(profileActions.First(b=>b.Tag as string=="switch"));DrainOnce(ui);
        Check((string)last["action"]=="switch_residential"&&(string)last["profileId"]=="second","select by id");
        Tap(profileActions.First(b=>b.Tag as string=="edit"));
        Check(ui.Get<TextBox>("ResName").Text=="东京 · 备用"&&ui.Get<TextBox>("ResUser").Text=="user","edit spare");
        ui.Get<PasswordBox>("ResPassword").Password="test-only";ui.ApplyState(s);
        Check(ui.Get<PasswordBox>("ResPassword").Password=="test-only","poll preserves draft");
        Press(ui,"CancelSheet");
        Press(ui,"AddResidential");
        Check(ui.Get<TextBox>("ResServer").Text==""&&ui.Get<TextBox>("ResUser").Text==""&&
              ui.Get<PasswordBox>("ResPassword").Password==""&&ui.Get<TextBox>("ResName").Text=="","new profile is empty");
        ui.Get<TextBox>("ResName").Text="备用二";ui.Get<TextBox>("ResServer").Text="192.0.2.80";
        ui.Get<TextBox>("ResPort").Text="8080";Press(ui,"ResSave");DrainOnce(ui);
        Check((string)last["action"]=="save_residential"&&(string)last["profileId"]==""&&
              (string)last["name"]=="备用二","add profile while enabled");
        s.residential.enabled=s.residential.loaded=false;ui.ApplyState(s);
        Press(ui,"EditResidential");
        ui.Get<RadioButton>("ResTypeHttp").IsChecked=true;
        Check(!ui.Get<RadioButton>("ResXray").IsEnabled,"absent Xray disabled");
        s.residential.xrayAvailable=true;
        s.residential.profile.type="http";s.residential.profile.engine="xray";ui.ApplyState(s);
        Check(ui.Get<RadioButton>("ResXray").IsEnabled&&ui.Get<RadioButton>("ResXray").IsChecked==true,"Xray profile");
        DrawScaled(ui,"T12-editor",1100,820);
        DrawScaled(ui,"T12-editor-small",420,520);
        Check(ui.Get<Border>("Sheet").ActualHeight<=442,"85% sheet");
        Check(ui.Get<Button>("ResSave").ActualHeight==42,"footer");
        Check(ui.Get<TextBox>("ResPort").ActualWidth==120,"port width");
        Check(ui.Get<TextBox>("ResServer").ActualHeight==40,"field height");
        Check(ui.Get<ScrollViewer>("SheetScroll").ScrollableWidth==0,"single scroll only");
        ui.Get<PasswordBox>("ResPassword").Password="test-only";
        Check(ui.HandleShortcutKey(Key.Escape)&&ui.CurrentPage=="residential","escape stays on page");
        Check(ui.Get<PasswordBox>("ResPassword").Password=="","discard secret");
    }
    static void CacheRestart(){
        string old=Environment.GetEnvironmentVariable("RH_STANDALONE_DATA");
        string temp=Path.Combine(root,"speed-test-"+Guid.NewGuid().ToString("N"));
        string file=Path.Combine(temp,"desktop-speed.bin");
        try{
            Environment.SetEnvironmentVariable("RH_STANDALONE_DATA",temp);
            var s=new StState{mode="rule",status="imported",activeId="sample",
                source=new StSource{id="sample",kind="local",name="fixture",sha256="001"},
                groups=new[]{new StGroup{name="group",type="select",now="fixture-node",members=new[]{"fixture-node"}}},
                atlas=new AtlasData{nodes=new[]{"fixture-node"},snapshot="one",revision="r1"},
                delays=new[]{new StDelay{node="fixture-node",ms=71,text="71 ms",state="ok"}},
                delayRun=new StDelayRun{speed=true,quiet=true,id=1,total=1,done=1}};
            Func<StandaloneUi> make=()=>new StandaloneUi(delegate{return s;},true,null,delegate{throw new Exception("no tray in fixture");});
            var first=make();first.ApplyState(s);
            Check(File.Exists(file)&&!System.Text.Encoding.UTF8.GetString(File.ReadAllBytes(file)).Contains("fixture-node"),"protected delay cache");
            s.delays=new StDelay[0];s.delayRun=new StDelayRun();
            var second=make();second.ApplyState(s);
            Check(second.Get<TextBlock>("RouteDelay0").Text=="71 ms","warm restart");
            s.atlas.snapshot="new";second.ApplyState(s);
            Check(second.Get<TextBlock>("RouteDelay0").Text=="未测速","snapshot invalidation");
        }finally{
            Environment.SetEnvironmentVariable("RH_STANDALONE_DATA",old);
            if(File.Exists(file))File.Delete(file);
            if(Directory.Exists(temp))Directory.Delete(temp);
        }
    }
    [STAThread] static void Main(string[] args){
        root=args[0];
        var app=System.Reflection.Assembly.Load(File.ReadAllBytes(Path.Combine(args[1],"RelayHarbor.exe")));
        AppDomain.CurrentDomain.AssemblyResolve+=delegate(object sender, ResolveEventArgs e){return e.Name==app.FullName?app:null;};
        try{Preview();CacheRestart();Console.WriteLine("T12 atlas, chart, speed cache, navigation and dialog OK (synthetic data)");}catch(Exception e){Console.Error.WriteLine(e);Environment.ExitCode=1;}
    }
}
