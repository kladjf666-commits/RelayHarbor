using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using RelayHarbor.Standalone;

class TestT10 {
    static string root, bin, ffDir;
    static void Check(bool pass, string message, [System.Runtime.CompilerServices.CallerLineNumber] int line=0) {
        if(!pass){Console.Error.WriteLine("T10 UI assertion failed at line "+line+": "+message);Environment.Exit(1);}
    }
    static StState BaseState() {
        return new StState {
            status="connected", connected=true, error="", notice="", message="已连接。",
            address="", port=0, hostPort=0, pid=0, coreVersion="v1.19.35", betaVersion="0.1",
            source=new StSource{path=@"C:\Fixture\sub.yaml", name="sub.yaml", sha256=new string('a',64),
                size=512, id="sub-11111111", kind="local", display="sub.yaml", localPath=@"C:\Fixture\sub.yaml"},
            groups=new StGroup[]{new StGroup{name="原始",type="select",typeLabel="手动选择",now="B",
                readOnly=false,members=new string[]{"A","B"}}},
            delays=new StDelay[0], delayRun=new StDelayRun{},
            mode="rule", modeLabel="规则", front="A", ruleDigest="", activeId="sub-11111111",
            subscriptions=new StSub[]{new StSub{id="sub-11111111",name="主订阅",kind="local",
                display="sub.yaml",active=true,updatedAt="2026-12-19T00:00:00+00:00",usage=new StUsage{known=false}}},
            usage=new StUsage{known=false}, usageText="服务商额度未知",
            traffic=new StTraffic{realtime=new StTrafficRealtime{},session=new StTrafficSession{}},
            systemProxy=new StSysProxy{adapterAvailable=true,takeover="local",status="idle",existing="无代理"},
            residential=new StResidential{
                configured=true,enabled=true,loaded=true,status="loaded",mode="rule",modeLabel="住宅规则",
                front="A",message="住宅已开启并已加载",error="",
                profile=new StResProfile{type="http",server="res.example.test",port=8080,username="u",hasPassword=true},
                apps=new StResApp[]{
                    new StResApp{path=@"C:\Apps\firefox.exe",name="firefox.exe",policy="residential",
                        policyLabel="仅住宅 IP",adapter="firefox",directory=ffDir,firefoxBound=true,missing=false}
                }},
            apps=new StResApp[]{
                new StResApp{path=@"C:\Apps\firefox.exe",name="firefox.exe",policy="residential",
                    policyLabel="仅住宅 IP",adapter="firefox",directory=ffDir,firefoxBound=true,missing=false}
            },
            firefox=new StFirefox{bound=true,verified=true,blocked=false,port=41234,
                status="loaded",statusLabel="入口已核验",directory=ffDir,directoryName="ff-profile",
                profilePath=@"C:\Apps\firefox.exe",message="Firefox 专用入口已加载并通过链路核验。",error="",
                rejected=0,lastVerified="12:34:56"},
            cleanup=new StCleanup{status="ok",message=""}
        };
    }
    static StState NoFirefoxState() {
        var s=BaseState();
        s.firefox=new StFirefox{bound=false,status="off",statusLabel="未绑定",message="未绑定 Firefox 个人配置。"};
        s.apps=new StResApp[0]; s.residential.apps=new StResApp[0];
        return s;
    }
    static StState ModifiedState() {
        var s=BaseState();
        s.firefox.verified=false; s.firefox.blocked=true; s.firefox.status="modified";
        s.firefox.statusLabel="配置已变化 · 未确认";
        s.firefox.message="Firefox 个人配置已被占用、外部修改或丢失，专用入口未确认，未覆盖外部修改。";
        s.firefox.error=s.firefox.message;
        s.error=s.firefox.message;
        return s;
    }
    static StState CleanupErrorState() {
        var s=BaseState();
        s.firefox.verified=false; s.firefox.blocked=true; s.firefox.status="error";
        s.firefox.statusLabel="受保护连接清理未确认";
        s.firefox.message="部分受保护连接未能关闭，保护状态无法确认。";
        s.firefox.cleanupError=s.firefox.message;
        s.cleanup=new StCleanup{status="error",message=s.firefox.message};
        s.error="切换策略失败，已恢复上次配置："+s.firefox.message;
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
    static void StateSyncAndPreviews() {
        var live=BaseState();
        var ui=new StandaloneUi(delegate(Dictionary<string,object> cmd){return live;},false,null,
            delegate{return new System.Windows.Forms.ContextMenuStrip();});
        ui.ApplyState(live);
        Check(ui.Get<TextBlock>("HomeFirefox").Text.Contains("入口已核验"),"home firefox verified state");
        Check(ui.Get<TextBlock>("HomeFirefox").Text.Contains("ff-profile"),"home firefox profile name");
        Check(ui.Get<TextBlock>("AppsFirefoxBinding").Text.Contains("入口已核验")&&
              ui.Get<TextBlock>("AppsFirefoxBinding").Text.Contains("已核验=是"),"apps firefox binding status");
        Check(ui.Get<TextBlock>("ResFirefoxInfo").Text.Contains("入口已核验"),"residential page firefox status");
        Check(ui.TrayTooltip.Contains("Firefox 入口已核验"),"tray mirrors verified firefox");
        ui.ShowPage("diagnostics");
        Check(ui.Get<TextBlock>("DiagFirefox").Text.Contains("已核验"),"diag firefox verified");
        Check(!ui.Get<TextBlock>("DiagFirefox").Text.Contains(ffDir)&&
              !ui.Get<TextBlock>("DiagFirefox").Text.Contains(@"C:\"),"diag hides personal profile path");
        Check(ui.Get<TextBlock>("DiagCleanup").Visibility==Visibility.Collapsed,"no cleanup warning");
        ui.ShowPage("apps");
        Check(ui.Get<TextBox>("AppsFirefoxDir").Text==ffDir,"bound directory restored to picker");
        Check(ui.Get<ListBox>("AppsPolicyList").Items.Count==1,"policy list shows firefox row");
        Check(ui.Get<TextBlock>("AppsPolicyInfo").Visibility==Visibility.Collapsed,"healthy policies need no warning");
        DrawScaled(ui,"t10-apps-firefox",960,900);
        CheckNoHorizontalOverflow(ui,"apps firefox");
        ui.ShowPage("home");
        DrawScaled(ui,"t10-home-firefox",960,900);
        CheckNoHorizontalOverflow(ui,"home firefox");
        ui.ShowPage("residential");
        DrawScaled(ui,"t10-residential-firefox",520,760);
        CheckNoHorizontalOverflow(ui,"residential firefox narrow");
        // No Firefox / unbound compatibility state.
        ui.ApplyState(NoFirefoxState());
        Check(ui.Get<TextBlock>("HomeFirefox").Text.Contains("未绑定"),"home unbound state");
        Check(ui.Get<TextBlock>("AppsFirefoxBinding").Text.Contains("未绑定"),"apps unbound state");
        Check(ui.TrayTooltip.Contains("Firefox 入口阻断")==false,"unbound does not show firefox warning");
        // External modification/blocked state never claims verified.
        ui.ApplyState(ModifiedState());
        Check(ui.Get<TextBlock>("HomeFirefox").Text.Contains("阻断"),"home modified blocked");
        Check(ui.Get<TextBlock>("AppsFirefoxBinding").Text.Contains("已核验=否"),"modified verified false");
        Check(ui.Get<TextBlock>("HomeFirefox").Text.Contains("未确认"),"modified shown unconfirmed not blocked");
        Check(ui.TrayTooltip.Contains("Firefox 入口异常"),"tray modified error");
        ui.ShowPage("diagnostics");
        Check(ui.Get<TextBlock>("DiagFirefox").Text.Contains("未确认"),"modified Firefox unconfirmed");
        // Cleanup failure is surfaced and prevents verified claim.
        ui.ApplyState(CleanupErrorState());
        Check(ui.Get<TextBlock>("DiagCleanup").Visibility==Visibility.Visible&&
              ui.Get<TextBlock>("DiagCleanup").Text.Contains("无法确认"),"diag cleanup error");
        Check(ui.Get<TextBlock>("HomeFirefox").Text.Contains("未确认"),"cleanup error is unconfirmed");
        Check(ui.Get<TextBlock>("ResMessage").Text.Contains("保护状态无法确认"),"residential cleanup warning remains visible");
        Check(!ui.Get<TextBlock>("HomeFirefox").Text.Contains("已阻断"),"cleanup error does not claim blocked");
        Check(ui.TrayTooltip.Contains("保护状态无法确认"),"tray marks protection uncertain");
        Check(ui.Get<TextBlock>("HomeConnState").Text.Contains("保护状态无法确认"),"home marks protection uncertain");
        Check(!ui.Get<TextBlock>("AppsFirefoxBinding").Text.Contains("已核验=是"),"cleanup error not verified");
        ui.Win.Close();
        Console.WriteLine("T10 state sync and preview checks OK");
    }
    static void BindingActions() {
        var state=NoFirefoxState();
        var last=new Dictionary<string,object>();
        int writes=0;
        var ui=new StandaloneUi(delegate(Dictionary<string,object> cmd){
            if((string)cmd["action"]=="read")return state;
            writes++; last=cmd;
            if((string)cmd["action"]=="save_app"){
                var changed=BaseState();
                state=changed;
            }else if((string)cmd["action"]=="remove_app"){
                state=NoFirefoxState();
            }
            return state;
        },false);
        ui.ApplyState(state);
        ui.ShowPage("apps");
        // Firefox residential without directory is rejected locally.
        ui.Get<TextBox>("AppsPath").Text=@"C:\Apps\firefox.exe";
        ClickRadio(ui,"AppsPolicyResidential");
        ui.Get<TextBox>("AppsFirefoxDir").Text="";
        Click(ui,"AppsApplyPolicy");
        DrainOnce(ui);
        Check(writes==0&&ui.Get<TextBlock>("AppsProblem").Text.Contains("Firefox"),"firefox directory required locally");
        ui.Get<TextBox>("AppsFirefoxDir").Text=ffDir;
        Click(ui,"AppsApplyPolicy");
        DrainOnce(ui);
        Check((string)last["action"]=="save_app"&&(string)last["path"]==@"C:\Apps\firefox.exe"&&
              (string)last["policy"]=="residential"&&(string)last["directory"]==ffDir,
              "save_app includes firefox directory payload");
        Check(ui.Get<TextBlock>("AppsFirefoxBinding").Text.Contains("入口已核验"),"binding state updated");
        Check(ui.Get<TextBox>("AppsFirefoxDir").Text==ffDir,"directory remains visible");
        // Selecting policy row fills directory; remove sends remove_app.
        var list=ui.Get<ListBox>("AppsPolicyList");
        list.SelectedIndex=0;
        Check(ui.Get<TextBox>("AppsFirefoxDir").Text==ffDir,"row selection restores directory");
        Click(ui,"AppsRemovePolicy");
        DrainOnce(ui);
        Check((string)last["action"]=="remove_app"&&(string)last["path"]==@"C:\Apps\firefox.exe",
            "remove sends remove_app");
        // Non-Firefox residential does not require a Firefox directory.
        state=NoFirefoxState();
        ui.ApplyState(state);
        ui.Get<TextBox>("AppsPath").Text=@"C:\Apps\tool.exe";
        ui.Get<TextBox>("AppsFirefoxDir").Text="";
        ClickRadio(ui,"AppsPolicyResidential");
        int before=writes;
        Click(ui,"AppsApplyPolicy");
        DrainOnce(ui);
        Check(writes==before+1&&(string)last["action"]=="save_app"&&
              !last.ContainsKey("directory"),"non-firefox policy has no directory");
        ui.Win.Close();
        Console.WriteLine("T10 Firefox binding UI action checks OK");
    }
    static void RejectionAndCallbackUi() {
        // T09/T08 compatibility markers stay inert while T10 controls are real.
        var idle=NoFirefoxState();
        idle.firefox=null; idle.cleanup=null;
        var ui=new StandaloneUi(delegate(Dictionary<string,object> cmd){return idle;},false);
        ui.ApplyState(idle);
        Check(!ui.Get<Button>("ResidentialFirefox").IsEnabled&&
              ui.Get<TextBlock>("ResidentialStatus").Text.Contains("未接入"),"T08 placeholders inert");
        ui.ShowPage("apps");
        Check(ui.Get<Button>("AppsPickFirefoxDir").IsEnabled,"T10 directory picker enabled");
        Check(!ui.Get<Button>("AppsPolicyDisabled").IsEnabled,"T08 app policy marker inert");
        ui.Win.Close();
        Console.WriteLine("T10 compatibility checks OK");
    }
    [STAThread]
    static void Main(string[] args) {
        root=args[0];
        bin=args.Length>1?args[1]:Path.Combine(root,"RelayHarbor-1.1.1");
        ffDir=Path.Combine(root,"fixture-firefox-profile");
        try {
            Directory.CreateDirectory(ffDir);
            var packaged=System.Reflection.Assembly.Load(File.ReadAllBytes(Path.Combine(bin,"RelayHarbor.exe")));
            AppDomain.CurrentDomain.AssemblyResolve+=delegate(object sender, ResolveEventArgs e){
                return e.Name==packaged.FullName?packaged:null;
            };
            StateSyncAndPreviews();
            BindingActions();
            RejectionAndCallbackUi();
            Console.WriteLine("T10 UI tests passed.");
        } catch(Exception ex) {
            Console.Error.WriteLine(ex); Environment.ExitCode=1;
        } finally {
            try{Directory.Delete(ffDir,true);}catch(Exception){}
        }
    }
}
