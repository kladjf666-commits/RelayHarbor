using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Threading;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using RelayHarbor.Standalone;
using RelayHarbor.V2;

class TestT09 {
    static string root, bin, fixtureRoot;
    static void Check(bool pass, string message, [System.Runtime.CompilerServices.CallerLineNumber] int line=0) {
        if(!pass){Console.Error.WriteLine("T09 UI assertion failed at line "+line+": "+message);Environment.Exit(1);}
    }
    static StState BaseState() {
        return new StState {
            status="imported", connected=false, error="", notice="", message="尚未连接。",
            address="", port=0, hostPort=0, pid=0, coreVersion="v1.19.35", betaVersion="0.1",
            source=new StSource{path=@"C:\Fixture\sub.yaml", name="sub.yaml", sha256=new string('a',64),
                size=512, id="sub-11111111", kind="local", display="sub.yaml", localPath=@"C:\Fixture\sub.yaml"},
            groups=new StGroup[]{new StGroup{name="手动组",type="select",typeLabel="手动选择",now="A",
                readOnly=false,members=new string[]{"A","B"}}},
            delays=new StDelay[0], delayRun=new StDelayRun{},
            mode="rule", modeLabel="规则", front="A", ruleDigest="", activeId="sub-11111111",
            subscriptions=new StSub[]{new StSub{id="sub-11111111",name="主订阅",kind="local",
                display="sub.yaml",active=true,updatedAt="2026-12-19T00:00:00+00:00",usage=new StUsage{known=false}}},
            usage=new StUsage{known=false}, usageText="服务商额度未知",
            traffic=new StTraffic{realtime=new StTrafficRealtime{},session=new StTrafficSession{}},
            systemProxy=new StSysProxy{adapterAvailable=true,takeover="local",status="idle",existing="无代理"},
            residential=new StResidential{
                configured=true,enabled=false,loaded=false,status="off",mode="rule",modeLabel="住宅规则",
                front="A",message="住宅已关闭；仅住宅应用保持拒绝",error="",profile=null,apps=new StResApp[0]},
            apps=new StResApp[0]
        };
    }
    static StResProfile Profile() {
        return new StResProfile{type="http",server="res.example.test",port=8080,username="rh-user",hasPassword=true};
    }
    static StState OffState() {
        var s=BaseState();
        s.residential.configured=true;
        s.residential.profile=Profile();
        s.residential.apps=new StResApp[]{
            new StResApp{path=@"C:\Apps\ToolA.exe",name="ToolA.exe",policy="original",policyLabel="原订阅规则",missing=false}
        };
        s.apps=s.residential.apps;
        return s;
    }
    static StState ConnectedResState(string mode) {
        var s=OffState();
        s.status="connected"; s.connected=true; s.address="127.0.0.1:17890"; s.port=17890;
        s.hostPort=17890; s.pid=43210; s.message="已连接本机代理端口 127.0.0.1:17890（仅本机回环）。";
        s.residential.enabled=true; s.residential.loaded=true; s.residential.status="loaded";
        s.residential.mode=mode; s.residential.modeLabel=(mode=="global")?"住宅全局":"住宅规则";
        s.residential.front="A";
        s.residential.message="住宅已开启并已加载";
        s.residential.apps=new StResApp[]{
            new StResApp{path=@"C:\Apps\ToolA.exe",name="ToolA.exe",policy="original",policyLabel="原订阅规则",missing=false},
            new StResApp{path=@"C:\Apps\ToolB.exe",name="ToolB.exe",policy="residential",policyLabel="仅住宅 IP",missing=false}
        };
        s.apps=s.residential.apps;
        s.systemProxy=new StSysProxy{adapterAvailable=true,takeover="local",status="idle",existing="无代理"};
        return s;
    }
    static StState ErrorResState() {
        var s=BaseState();
        s.status="error"; s.connected=false;
        s.residential=new StResidential{
            configured=false,enabled=false,loaded=false,status="error",mode="rule",modeLabel="住宅规则",
            front="",message="",error="住宅配置损坏，已按安全方式停用 https://user:FAKE-T09-PASS@example.invalid password=FAKE-T09-PASSWORD",
            profile=null,apps=new StResApp[0]};
        s.apps=new StResApp[0];
        return s;
    }
    static void Click(StandaloneUi ui, string name) {
        ui.Get<Button>(name).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    }
    static void ClickRadio(StandaloneUi ui, string name) {
        var radio=ui.Get<RadioButton>(name);
        radio.IsChecked=true;
        radio.RaiseEvent(new RoutedEventArgs(ButtonBase.ClickEvent));
    }
    static void DrainOnce(StandaloneUi ui) {
        if(!ui.Busy)return;
        var frame=new DispatcherFrame();
        var timeout=Stopwatch.StartNew();
        var timer=new DispatcherTimer(DispatcherPriority.Normal);
        timer.Interval=TimeSpan.FromMilliseconds(8);
        timer.Tick+=delegate{if(!ui.Busy||timeout.ElapsedMilliseconds>=20000)frame.Continue=false;};
        timer.Start();
        try{Dispatcher.PushFrame(frame);}finally{timer.Stop();}
        Check(!ui.Busy,"UI dispatcher timeout");
    }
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
    static void PreviewAndFormState() {
        var ui=new StandaloneUi(delegate(Dictionary<string,object> cmd){return ConnectedResState("rule");},false);
        ui.ApplyState(ConnectedResState("rule"));
        Check(ui.Get<TextBlock>("HomeResidential").Text.Contains("住宅已开启")&&
              ui.Get<TextBlock>("HomeResidential").Text.Contains("已加载"),"home residential live state");
        Check(ui.Get<TextBlock>("HomeMode").Text.Contains("住宅规则")&&
              ui.Get<TextBlock>("HomeMode").Text.Contains("普通模式已暂停"),"home mode paused notice");
        Check(ui.Get<TextBlock>("HomeApps").Text.Contains("应用策略 2 项"),"home app policy count");
        ui.ShowPage("residential");
        Check(ui.Get<TextBlock>("ResInfo").Text=="住宅已开启","loaded status without duplicate");
        Check(ui.Get<Button>("ResToggle").Content as string=="关闭住宅","toggle label while enabled");
        Check(ui.Get<TextBox>("ResServer").Text=="res.example.test","profile server populated");
        Check(ui.Get<TextBox>("ResPort").Text=="8080","profile port populated");
        Check(ui.Get<TextBox>("ResUser").Text=="rh-user","profile username populated");
        Check(ui.Get<PasswordBox>("ResPassword").Password=="","password never returned to UI");
        Check(!ui.Get<Button>("ResSave").IsEnabled&&!ui.Get<TextBox>("ResServer").IsEnabled&&
              !ui.Get<PasswordBox>("ResPassword").IsEnabled,"profile locked while enabled");
        Check(!ui.Get<Button>("ResidentialRule").IsEnabled&&
              ui.Get<TextBlock>("ResidentialStatus").Text.Contains("未接入"),"T08 compatibility markers stay inert");
        Check(ui.Win.FindName("ResFront")==null,"no separate residential front");
        ui.ShowPage("diagnostics");
        Check(ui.Get<TextBlock>("DiagResidential").Text.Contains("已加载"),"diag residential status");
        Check(ui.Get<TextBlock>("DiagApps").Text.Contains("2 项"),"diag app policy counts");
        ui.ShowPage("home");
        DrawScaled(ui,"t09-home-residential",960,900);
        ui.ShowPage("residential");
        DrawScaled(ui,"t09-residential-enabled",960,900);
        CheckNoHorizontalOverflow(ui,"residential enabled");
        ui.ShowPage("apps");
        DrawScaled(ui,"t09-apps-policy",960,900);
        CheckNoHorizontalOverflow(ui,"apps policy");
        ui.Win.Close();

        var off=new StandaloneUi(delegate(Dictionary<string,object> cmd){return OffState();},false);
        off.ApplyState(OffState());
        off.ShowPage("residential");
        Check(off.Get<Button>("ResSave").IsEnabled&&off.Get<TextBox>("ResServer").IsEnabled&&
              off.Get<PasswordBox>("ResPassword").IsEnabled,"profile editable while disabled");
        Check(off.Get<Button>("ResToggle").Content as string=="开启住宅"&&off.Get<Button>("ResToggle").IsEnabled,
            "toggle can enable saved profile");
        Check(off.Get<RadioButton>("ResModeRule").IsChecked==true,"rule mode selected");
        Check(off.Get<TextBlock>("ResInfo").Text.Contains("住宅已关闭"),"off saved state");
        DrawScaled(off,"t09-residential-off",520,700);
        CheckNoHorizontalOverflow(off,"residential narrow");
        off.Win.Close();

        var nullUi=new StandaloneUi(delegate(Dictionary<string,object> cmd){return BaseState();},false);
        var legacy=BaseState(); legacy.residential=null; legacy.apps=null;
        nullUi.ApplyState(legacy);
        Check(nullUi.Get<TextBlock>("HomeResidential").Text.Contains("未接入"),"null residential fallback");
        Check(nullUi.Get<TextBlock>("HomeApps").Text.Contains("未接入"),"null apps fallback");
        Check(nullUi.Get<TextBlock>("ResInfo").Text.Contains("未提供"),"null residential not faked");
        nullUi.Win.Close();
        Console.WriteLine("T09 preview/form-state checks OK");
    }
    static void ResidentialFormActions() {
        var last=new Dictionary<string,object>();
        int writes=0;
        var state=OffState();
        var ui=new StandaloneUi(delegate(Dictionary<string,object> cmd){
            string action=(string)cmd["action"];
            if(action=="read")return state;
            writes++; last=cmd;
            if(action=="save_residential"){
                var changed=OffState();
                changed.residential.profile=new StResProfile{type=(string)cmd["type"],server=(string)cmd["server"],
                    port=(int)cmd["port"],username=(string)cmd["username"],hasPassword=((string)cmd["password"]).Length>0};
                state=changed;
            }else if(action=="set_residential"){
                var changed=OffState();
                changed.residential.enabled=(bool)cmd["enabled"];
                if(changed.residential.enabled){
                    changed.connected=true; changed.status="connected"; changed.residential.loaded=true;
                    changed.residential.status="loaded";
                }
                state=changed;
            }else if(action=="set_residential_mode"){
                var changed=OffState();
                changed.residential.mode=(string)cmd["mode"];
                changed.residential.modeLabel=changed.residential.mode=="global"?"住宅全局":"住宅规则";
                state=changed;
            }
            return state;
        },false);
        ui.ApplyState(state);
        ui.ShowPage("residential");
        ClickRadio(ui,"ResTypeHttps");
        ui.Get<TextBox>("ResServer").Text="edge.example.test";
        ui.Get<TextBox>("ResPort").Text="8443";
        ui.Get<TextBox>("ResUser").Text="alice";
        ui.Get<PasswordBox>("ResPassword").Password="FAKE-T09-SECRET";
        // Invalid port is rejected locally without a backend request.
        ui.Get<TextBox>("ResPort").Text="70000";
        Click(ui,"ResSave");
        Check(writes==0,"invalid port must not reach backend");
        Check(ui.Get<TextBlock>("BannerText").Text.Contains("端口"),"invalid port error shown");
        ui.Get<TextBox>("ResPort").Text="8443";
        Click(ui,"ResSave");
        DrainOnce(ui);
        Check(writes==1&&(string)last["action"]=="save_residential","save_residential dispatched");
        Check((string)last["type"]=="https"&&(string)last["server"]=="edge.example.test"&&
              (int)last["port"]==8443&&(string)last["username"]=="alice"&&
              (string)last["password"]=="FAKE-T09-SECRET","profile form payload");
        Check(ui.Get<PasswordBox>("ResPassword").Password=="","password field cleared after submit");
        Check(!ui.Get<TextBlock>("ResInfo").Text.Contains("FAKE-T09")&&
              !ui.Get<TextBlock>("ResMessage").Text.Contains("FAKE-T09"),"password never rendered");
        Check(ui.Get<RadioButton>("ResTypeHttps").IsChecked==true,"type selection retained");
        ClickRadio(ui,"ResModeGlobal");
        DrainOnce(ui);
        Check((string)last["action"]=="set_residential_mode"&&(string)last["mode"]=="global",
            "residential mode action");
        Check(ui.Get<RadioButton>("ResModeGlobal").IsChecked==true,"mode radio synchronized");
        ui.ShowPage("home");
        var homeToggle=ui.Get<Button>("HomeResToggle");
        Check(homeToggle.Visibility==Visibility.Visible&&homeToggle.IsEnabled&&
              (string)homeToggle.Content=="开启住宅","home toggle ready");
        Click(ui,"HomeResToggle");
        DrainOnce(ui);
        Check(ui.CurrentPage=="home"&&(string)last["action"]=="set_residential"&&
              (bool)last["enabled"]&&(string)homeToggle.Content=="关闭住宅","enable on home");
        Click(ui,"HomeResToggle");
        DrainOnce(ui);
        Check(ui.CurrentPage=="home"&&!(bool)last["enabled"]&&
              (string)homeToggle.Content=="开启住宅","disable on home");
        Click(ui,"GoResidential");
        Check(ui.CurrentPage=="residential","configuration still accessible");
        Click(ui,"ResToggle");
        DrainOnce(ui);
        Check((string)last["action"]=="set_residential"&&(bool)last["enabled"]==true,"enable dispatch");
        Check(!ui.Get<TextBox>("ResServer").IsEnabled&&ui.Get<Button>("ResToggle").Content as string=="关闭住宅",
            "form locks after enable");
        ui.Get<PasswordBox>("ResPassword").Password="LEFT";
        Click(ui,"ResToggle");
        DrainOnce(ui);
        Check((string)last["action"]=="set_residential"&&(bool)last["enabled"]==false,
            "toggle sent enable false");
        Check(ui.Get<PasswordBox>("ResPassword").Password=="","password field cleared on disable");
        Check(ui.Get<TextBox>("ResServer").IsEnabled,"form unlocks after disable");
        Check(writes>=4,"actions recorded");
        ui.Win.Close();
        Console.WriteLine("T09 residential form action checks OK");
    }
    static void AppPolicyActions() {
        var state=OffState();
        var last=new Dictionary<string,object>();
        int writes=0;
        string pathA=@"C:\Apps\ToolA.exe";
        string pathB=@"C:\Apps\Same\Tool.exe";
        string pathC=@"C:\Apps\Other\Tool.exe";
        state.apps=new StResApp[]{
            new StResApp{path=pathA,name="ToolA.exe",policy="original",policyLabel="原订阅规则",missing=false},
            new StResApp{path=pathB,name="Tool.exe",policy="residential",policyLabel="仅住宅 IP",missing=true}
        };
        state.residential.apps=state.apps;
        var ui=new StandaloneUi(delegate(Dictionary<string,object> cmd){
            if((string)cmd["action"]=="read")return state;
            writes++; last=cmd;
            string action=(string)cmd["action"];
            if(action=="save_app"){
                var changed=OffState();
                string p=(string)cmd["path"]; string pol=(string)cmd["policy"];
                changed.apps=new StResApp[]{new StResApp{path=p,name=Path.GetFileName(p),policy=pol,
                    policyLabel=pol=="residential"?"仅住宅 IP":"原订阅规则",missing=false}};
                changed.residential.apps=changed.apps;
                state=changed;
            }else if(action=="remove_app"){
                var changed=OffState();
                changed.apps=new StResApp[0]; changed.residential.apps=changed.apps;
                state=changed;
            }
            return state;
        },false);
        ui.ApplyState(state);
        Check(ui.Get<TextBlock>("HomeApps").Text.Contains("2 项"),"home app count");
        ui.ShowPage("apps");
        Check(ui.Get<TextBlock>("AppsPolicyInfo").Text.Contains("1 个路径失效"),"app policy warning");
        var list=ui.Get<ListBox>("AppsPolicyList");
        Check(list.Items.Count==2,"policy list rows");
        list.SelectedIndex=1;
        Check(ui.Get<TextBox>("AppsPath").Text==pathB,"selecting policy fills full path");
        Check(ui.Get<RadioButton>("AppsPolicyResidential").IsChecked==true,"selecting policy fills policy");
        Click(ui,"AppsRemovePolicy");
        DrainOnce(ui);
        Check((string)last["action"]=="remove_app"&&(string)last["path"]==pathB,
            "remove uses selected policy path even when file missing");
        Check(list.Items.Count==0&&ui.Get<TextBlock>("AppsPolicyInfo").Visibility==Visibility.Collapsed,"policy list cleared");
        ui.Get<TextBox>("AppsPath").Text=pathA;
        ClickRadio(ui,"AppsPolicyResidential");
        Click(ui,"AppsApplyPolicy");
        DrainOnce(ui);
        Check((string)last["action"]=="save_app"&&(string)last["path"]==pathA&&
              (string)last["policy"]=="residential","save app policy payload");
        ui.ShowPage("diagnostics");
        Check(ui.Get<TextBlock>("DiagApps").Text.Contains("1 项")&&
              !ui.Get<TextBlock>("DiagApps").Text.Contains(pathA),"diagnostic policy count hides paths");
        ui.ShowPage("apps");
        ui.Get<TextBox>("AppsPath").Text="";
        int before=writes;
        Click(ui,"AppsApplyPolicy");
        DrainOnce(ui);
        Check(writes==before&&ui.Get<TextBlock>("AppsProblem").Text.Contains("完整 EXE"),
            "empty path rejected locally");
        // Same filename at two different paths is preserved distinctly from backend state.
        var distinct=OffState();
        distinct.apps=new StResApp[]{
            new StResApp{path=pathB,name="Tool.exe",policy="original",policyLabel="原订阅规则",missing=false},
            new StResApp{path=pathC,name="Tool.exe",policy="residential",policyLabel="仅住宅 IP",missing=false}
        };
        distinct.residential.apps=distinct.apps;
        ui.ApplyState(distinct);
        Check(ui.Get<ListBox>("AppsPolicyList").Items.Count==2,"same filename different path kept separate");
        ui.ShowPage("home");
        Check(ui.Get<TextBlock>("HomeApps").Text.Contains("2 项"),"home policies updated");
        ui.Win.Close();
        Console.WriteLine("T09 app policy action checks OK");
    }
    static void FailClosedAndRedaction() {
        var error=ErrorResState();
        var ui=new StandaloneUi(delegate(Dictionary<string,object> cmd){return error;},false,null,
            new Func<System.Windows.Forms.ContextMenuStrip>(delegate{return new System.Windows.Forms.ContextMenuStrip();}));
        ui.ApplyState(error);
        Check(ui.Get<TextBlock>("HomeResidential").Text.Contains("异常"),"home shows residential error");
        Check(ui.Get<TextBlock>("DiagResidential").Text.Contains("异常"),"diag shows residential error");
        Check(ui.TrayTooltip.Contains("住宅配置异常"),"tray mirrors residential error");
        Check(!ui.Get<TextBlock>("ResMessage").Text.Contains("FAKE-T09")&&
              !ui.Get<TextBlock>("ResMessage").Text.Contains("https://"),"residential error redacted");
        Check(!ui.Get<TextBlock>("DiagResidential").Text.Contains("FAKE-T09"),"diag residential redacted");
        ui.ShowPage("residential");
        Check(!ui.Get<Button>("ResSave").IsEnabled&&!ui.Get<Button>("ResToggle").IsEnabled&&
              !ui.Get<TextBox>("ResServer").IsEnabled,"error state fails closed and disables form");
        Check(ui.Get<TextBlock>("ResInfo").Text.Contains("失败")||ui.Get<TextBlock>("ResInfo").Text.Contains("异常"),
            "error explanation shown");
        DrawScaled(ui,"t09-residential-error",520,700);
        CheckNoHorizontalOverflow(ui,"residential error");
        ui.ShowPage("apps");
        Check(!ui.Get<Button>("AppsApplyPolicy").IsEnabled&&!ui.Get<Button>("AppsRemovePolicy").IsEnabled,
            "app policy disabled during residential store error");
        ui.Win.Close();

        var live=ConnectedResState("global");
        live.systemProxy=new StSysProxy{adapterAvailable=true,takeover="system",status="applied",applied=true,
            existing="无代理",originalSummary="无代理",plannedAddress="127.0.0.1:17890",message="",error=""};
        var tray=new StandaloneUi(delegate(Dictionary<string,object> cmd){return live;},false,null,
            new Func<System.Windows.Forms.ContextMenuStrip>(delegate{return new System.Windows.Forms.ContextMenuStrip();}));
        tray.ApplyState(live);
        Check(tray.TrayTooltip.Contains("住宅全局已加载")&&tray.TrayTooltip.Contains("系统代理接管"),
            "tray mirrors residential global loaded and proxy takeover");
        Check(tray.Get<TextBlock>("DiagResidential").Text.Contains("住宅全局")&&
              tray.Get<TextBlock>("DiagMode").Visibility==Visibility.Collapsed,
            "diag paused normal mode");
        tray.Win.Close();
        Console.WriteLine("T09 fail-closed/redaction/tray checks OK");
    }
    [STAThread]
    static void Main(string[] args) {
        root=args[0];
        bin=args.Length>1?args[1]:Path.Combine(root,"RelayHarbor-1.2.3");
        fixtureRoot=Path.Combine(root,"T09UiFixtures");
        try {
            Directory.CreateDirectory(fixtureRoot);
            var packaged=System.Reflection.Assembly.Load(File.ReadAllBytes(Path.Combine(bin,"RelayHarbor.exe")));
            AppDomain.CurrentDomain.AssemblyResolve+=delegate(object sender, ResolveEventArgs e){
                return e.Name==packaged.FullName?packaged:null;
            };
            PreviewAndFormState();
            ResidentialFormActions();
            AppPolicyActions();
            FailClosedAndRedaction();
            Console.WriteLine("T09 UI tests passed.");
        } catch(Exception ex) {
            Console.Error.WriteLine(ex); Environment.ExitCode=1;
        } finally {
            try{Directory.Delete(fixtureRoot,true);}catch(Exception){}
        }
    }
}
