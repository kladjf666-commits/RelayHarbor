using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using RelayHarbor.Standalone;
using RelayHarbor.V2;

class TestT08 {
    static string root, bin, fixtureRoot, firefoxExe, otherExe, localYaml, missingExe, textFile, longExe;
    static void Check(bool pass, string message, [System.Runtime.CompilerServices.CallerLineNumber] int line=0) {
        if (!pass) { Console.Error.WriteLine("T08 UI assertion failed at line " + line + ": " + message); Environment.Exit(1); }
    }
    static StUsage Usage(bool known) {
        return new StUsage {
            known=known, remainingKnown=known, upload=120, download=300, used=420,
            total=1000, remaining=580, expire=1893456000,
            expireText=known?"2030-01-01 00:00 UTC":""
        };
    }
    static StState IdleState() {
        return new StState {
            status="idle", connected=false, error="", notice="", message="尚未选择订阅。",
            address="", port=0, hostPort=0, pid=0, coreVersion="v1.19.35", betaVersion="0.1",
            source=null, groups=new StGroup[0], delays=new StDelay[0], delayRun=new StDelayRun{},
            mode="rule", modeLabel="规则", front="", ruleDigest="", activeId="",
            subscriptions=new StSub[0], usage=new StUsage{known=false}, usageText="服务商额度未知",
            traffic=new StTraffic{realtime=new StTrafficRealtime{}, session=new StTrafficSession{}},
            systemProxy=new StSysProxy{adapterAvailable=true, takeover="local", status="idle",
                existing="无代理", message="", error="", originalSummary="", plannedAddress=""}
        };
    }
    static StSub ActiveSub(bool usageKnown) {
        return new StSub {
            id="sub-aaaaaaaa", name="主订阅", kind="local", display="local.yaml",
            active=true, pending=false, updatedAt="2026-12-18T12:00:00+00:00",
            lastAttemptAt="2026-12-18T12:00:00+00:00", refreshStatus="ok", refreshError="",
            usage=Usage(usageKnown), usageText=usageKnown?"已用 420":"服务商额度未知"
        };
    }
    static StGroup[] Groups(string manualNow) {
        return new StGroup[] {
            new StGroup{name="手动组", type="select", typeLabel="手动选择", now=manualNow, readOnly=false,
                members=new string[]{"A","B","DIRECT"}},
            new StGroup{name="自动组", type="url-test", typeLabel="自动测速", now="A", readOnly=true,
                members=new string[]{"A","B"}}
        };
    }
    static StState ImportedState() {
        var s=IdleState();
        s.status="imported"; s.message="配置已就绪，尚未连接。";
        s.source=new StSource{path=localYaml, name="local.yaml", sha256=new string('a',64), size=512,
            id="sub-aaaaaaaa", kind="local", display="local.yaml", localPath=localYaml};
        s.groups=Groups("A"); s.subscriptions=new StSub[]{ActiveSub(false)}; s.activeId="sub-aaaaaaaa";
        return s;
    }
    static StState AppliedState() {
        var s=ImportedState();
        s.status="connected"; s.connected=true; s.message="已连接本机代理端口 127.0.0.1:17890（仅本机回环）。";
        s.address="127.0.0.1:17890"; s.port=17890; s.hostPort=17890; s.pid=43210;
        s.groups=Groups("B"); s.mode="global"; s.modeLabel="全局"; s.front="A";
        s.ruleDigest=new string('b',64);
        s.usage=Usage(true); s.usageText="已用 420 · 总量 1000 · 剩余 580 · 到期 2030-01-01 00:00 UTC";
        s.subscriptions=new StSub[]{ActiveSub(true)};
        s.traffic=new StTraffic{
            realtime=new StTrafficRealtime{known=true, up=12, down=34, upTotal=120, downTotal=340},
            session=new StTrafficSession{known=true, upload=11111, download=22222, total=33333}
        };
        s.systemProxy=new StSysProxy{
            adapterAvailable=true, takeover="system", status="applied", applied=true,
            confirmRequired=false, repairRequired=false, external=false, recordPresent=true,
            existing="无代理", originalSummary="无代理", plannedAddress="127.0.0.1:17890",
            message="系统代理已接管为 127.0.0.1:17890（原状态：无代理），断开时恢复。", error=""
        };
        return s;
    }
    static StState ConfirmState() {
        var s=ImportedState();
        s.status="connected"; s.connected=true; s.address="127.0.0.1:17890"; s.port=17890; s.pid=43210;
        s.systemProxy=new StSysProxy{
            adapterAvailable=true, takeover="local", status="confirm", applied=false,
            confirmRequired=true, repairRequired=false, external=false, recordPresent=false,
            existing="已有手动代理（可能含例外）", originalSummary="已有手动代理（可能含例外）",
            plannedAddress="127.0.0.1:17890",
            message="准备将当前用户默认 LAN 系统代理设置为 127.0.0.1:17890。确认后才会写入；取消不改动系统设置。",
            error=""
        };
        return s;
    }
    static StState RestoredIdleState() {
        var s=IdleState();
        s.status="imported"; s.notice="已恢复系统代理并断开本机代理端口。";
        s.source=new StSource{path=localYaml, name="local.yaml", sha256=new string('a',64), size=512,
            id="sub-aaaaaaaa", kind="local", display="local.yaml", localPath=localYaml};
        s.groups=Groups("A"); s.subscriptions=new StSub[]{ActiveSub(false)}; s.activeId="sub-aaaaaaaa";
        s.systemProxy=new StSysProxy{
            adapterAvailable=true, takeover="local", status="restored", applied=false,
            confirmRequired=false, repairRequired=false, external=false, recordPresent=false,
            existing="无代理", originalSummary="无代理", plannedAddress="", message="已恢复系统代理原值。", error=""
        };
        return s;
    }
    static StState RepairState() {
        var s=ImportedState();
        s.status="error"; s.connected=true; s.error="系统代理恢复失败，内核保持运行。";
        s.address="127.0.0.1:17890"; s.port=17890; s.pid=43210;
        s.systemProxy=new StSysProxy{
            adapterAvailable=true, takeover="local", status="repair_required", applied=false,
            confirmRequired=false, repairRequired=true, external=false, recordPresent=true,
            existing="无代理", originalSummary="无代理", plannedAddress="127.0.0.1:17890",
            message="系统代理恢复失败：无法写入当前用户系统代理设置。内核保持运行；请重试断开或使用「修复系统代理」。",
            error="无法写入当前用户系统代理设置。"
        };
        return s;
    }
    static StState ErrorState() {
        var s=ImportedState();
        s.status="error"; s.connected=false;
        s.error="连接失败：https://sub.invalid/path?token=FAKE-T08-TOKEN password=FAKE-T08-PASSWORD";
        s.source.localPath=@"C:\\Private\\Secret\\user\\local.yaml";
        s.systemProxy=null;
        return s;
    }
    static StState CoreExitState() {
        var s=RestoredIdleState();
        s.status="error"; s.connected=false; s.error="内核已异常退出（退出码 9），连接已断开。";
        s.notice="";
        return s;
    }
    static void DrawScaled(StandaloneUi ui, string name, int width, int height, double scale) {
        var panel=(FrameworkElement)ui.Win.Content;
        panel.Width=width; panel.Height=height;
        panel.Measure(new Size(width,height)); panel.Arrange(new Rect(0,0,width,height)); panel.UpdateLayout();
        panel.Measure(new Size(width,height)); panel.Arrange(new Rect(0,0,width,height)); panel.UpdateLayout();
        int pixelW=(int)Math.Ceiling(width*scale), pixelH=(int)Math.Ceiling(height*scale);
        var image=new RenderTargetBitmap(pixelW,pixelH,96,96,PixelFormats.Pbgra32);
        var visual=new DrawingVisual();
        using(var dc=visual.RenderOpen()){
            dc.DrawRectangle(ui.Win.Background,null,new Rect(0,0,pixelW,pixelH));
            if(scale!=1.0)dc.PushTransform(new ScaleTransform(scale,scale));
            dc.DrawRectangle(new VisualBrush(panel){ViewboxUnits=BrushMappingMode.Absolute,
                Viewbox=new Rect(0,0,width,height),Stretch=Stretch.Fill,AutoLayoutContent=false},
                null,new Rect(0,0,width,height));
            if(scale!=1.0)dc.Pop();
        }
        image.Render(visual);
        var encoder=new PngBitmapEncoder();
        encoder.Frames.Add(BitmapFrame.Create(image));
        using(var stream=File.Create(Path.Combine(root,name+".png")))encoder.Save(stream);
    }
    static void Click(StandaloneUi ui, string name) {
        ui.Get<Button>(name).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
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
    static void WaitUntil(Func<bool> condition, int timeoutMs, string label) {
        if(condition())return;
        var frame=new DispatcherFrame();
        var sw=Stopwatch.StartNew();
        var timer=new DispatcherTimer(DispatcherPriority.Normal);
        timer.Interval=TimeSpan.FromMilliseconds(10);
        timer.Tick+=delegate { if(condition()||sw.ElapsedMilliseconds>=timeoutMs)frame.Continue=false; };
        timer.Start();
        try{Dispatcher.PushFrame(frame);}finally{timer.Stop();}
        Check(condition(),"UI wait timeout: "+label);
    }
    static void CheckNoHorizontalOverflow(StandaloneUi ui, string label) {
        var scroll=ui.Get<ScrollViewer>("Viewport");
        Check(scroll.ScrollableWidth<=1.0,label+" horizontal overflow");
        Check(scroll.ViewportWidth>100,label+" viewport width");
    }
    static string[] Pages() {
        return new string[]{"home","subscriptions","nodes","residential","apps","diagnostics","settings"};
    }
    static List<AppEntry> FakeApps() {
        var list=new List<AppEntry>();
        list.Add(new AppEntry{Name="Mozilla Firefox", Exe=firefoxExe, Source="开始菜单"});
        list.Add(new AppEntry{Name="火狐浏览器", Exe=firefoxExe, Source="WinGet"});
        list.Add(new AppEntry{Name="Other Tool", Exe=otherExe, Source="App Paths"});
        list.Add(new AppEntry{Name="便携程序", Folder=Path.GetDirectoryName(firefoxExe), Source="开始菜单"});
        list.Add(new AppEntry{Name="已失效", Exe=missingExe, Source="旧快捷方式"});
        return list;
    }
    [DllImport("user32.dll", CharSet=CharSet.Auto)]
    static extern IntPtr SendMessage(IntPtr hWnd, uint msg, IntPtr wParam, IntPtr lParam);
    [STAThread]
    static void Main(string[] args) {
        root=args[0];
        bin=args.Length>1?args[1]:Path.Combine(root,"RelayHarbor-1.2.2");
        try {
            var packaged=System.Reflection.Assembly.Load(File.ReadAllBytes(Path.Combine(bin,"RelayHarbor.exe")));
            AppDomain.CurrentDomain.AssemblyResolve+=delegate(object sender, ResolveEventArgs e) {
                return e.Name==packaged.FullName?packaged:null;
            };
            RunTests(packaged);
        } catch(Exception ex) {
            Console.Error.WriteLine(ex);
            Environment.ExitCode=1;
        }
    }
    [System.Runtime.CompilerServices.MethodImpl(System.Runtime.CompilerServices.MethodImplOptions.NoInlining)]
    static void RunTests(System.Reflection.Assembly packaged) {
        Check(typeof(StandaloneUi).Assembly==packaged,"run packaged WPF assembly");
        // Each case closes its own window and the remaining cases reuse the dispatcher.
        new Application { ShutdownMode=ShutdownMode.OnExplicitShutdown };
        fixtureRoot=Path.Combine(root,"rh8-"+Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(fixtureRoot);
        firefoxExe=Path.Combine(fixtureRoot,"firefox.exe");
        otherExe=Path.Combine(fixtureRoot,"other.exe");
        localYaml=Path.Combine(fixtureRoot,"local.yaml");
        missingExe=Path.Combine(fixtureRoot,"missing.exe");
        textFile=Path.Combine(fixtureRoot,"notes.txt");
        try {
            File.WriteAllText(firefoxExe,"fixture-not-executed");
            File.WriteAllText(otherExe,"fixture-not-executed");
            File.WriteAllText(localYaml,"proxies: []\n");
            File.WriteAllText(textFile,"not an exe");
            string nested=fixtureRoot;
            const string filename="a-very-long-application-name-for-narrow-layout-checks.exe";
            // Keep a genuinely long fixture within .NET Framework's legacy path limit.
            while(nested.Length+filename.Length+2<239){
                nested=Path.Combine(nested,new string('x',Math.Min(45,239-2-nested.Length-filename.Length)));
            }
            Directory.CreateDirectory(nested);
            longExe=Path.Combine(nested,filename);
            Check(longExe.Length>=238 && longExe.Length<260,"long path fixture length");
            File.WriteAllText(longExe,"fixture-not-executed");
            PreviewAndLayout();
            AppSearchTests();
            KeyboardTests();
            DisconnectedDelayAndNotices();
            StateAndTrayTests();
            Console.WriteLine("T08 WPF main UI, pages, apps, diagnostics and tray checks OK");
        } finally {
            try{Directory.Delete(fixtureRoot,true);}catch(Exception){}
        }
    }
    static void PreviewAndLayout() {
        var applied=AppliedState();
        var idle=IdleState();
        applied.source.path=applied.source.localPath=@"C:\Fixture\local.yaml";
        var ui=new StandaloneUi(delegate(Dictionary<string,object> cmd){return applied;},false);
        ui.ApplyState(applied);
        Check(ui.CurrentPage=="home","default page home");
        Check(ui.Get<TextBlock>("HomeConnState").Text.Contains("本机端口已连接"),"home connection summary");
        Check(ui.Get<TextBlock>("HomeConnState").Text.Contains("系统代理已接管"),"home proxy summary");
        Check(ui.Get<TextBlock>("HomeMode").Text.Contains("全局"),"home mode summary");
        Check(ui.Get<TextBlock>("HomeSubSummary").Text.Contains("主订阅"),"home subscription summary");
        Check(ui.Get<TextBlock>("HomeSubSummary").Text.Contains("手动组 = B"),"home node summary");
        Check(ui.Get<TextBlock>("HomeRate").Text.Contains("↑12.0 B/s")||ui.Get<TextBlock>("HomeRate").Text.Contains("↑12 B/s"),"home realtime rate");
        Check(ui.Get<TextBlock>("HomeRate").Text.EndsWith("会话累计 ↑"+10.9.ToString("0.0")+
              " KB ↓"+21.7.ToString("0.0")+" KB"),"home session upload and download separate from rates");
        Check(ui.Get<TextBlock>("HomeResidential").Text.Contains("未接入"),"home residential not faked");
        Check(ui.Get<TextBlock>("HomeApps").Text.Contains("未接入"),"home apps not faked");
        ui.Get<Expander>("Advanced").IsExpanded=true;
        DrawScaled(ui,"beta-t08-initial",960,900,1.0);
        Check(ui.Get<Button>("Connect").ActualHeight==36,"primary button height");
        foreach(string page in Pages()){
            ui.ShowPage(page);
            Check(ui.CurrentPage==page,"page switch "+page);
            DrawScaled(ui,"beta-t08-"+page,960,900,1.0);
            CheckNoHorizontalOverflow(ui,"page "+page);
            if(page!="home"){
                Check(ui.Get<StackPanel>("HomePage").Visibility==Visibility.Collapsed,"home hidden on "+page);
            }
        }
        ui.ShowPage("residential");
        Check(ui.Get<Button>("ResidentialRule").IsEnabled==false&&ui.Get<Button>("ResidentialGlobal").IsEnabled==false&&
              ui.Get<Button>("ResidentialToggle").IsEnabled==false&&ui.Get<Button>("ResidentialFirefox").IsEnabled==false,
              "residential entry disabled and clearly marked");
        Check(ui.Get<TextBlock>("ResidentialStatus").Text.Contains("未接入"),"residential status text");
        ui.ShowPage("diagnostics");
        Check(ui.Get<TextBlock>("DiagConnection").Text.Contains("已连接"),"diagnostic connected");
        Check(ui.Get<TextBlock>("DiagMode").Text.Contains("全局"),"diagnostic mode");
        Check(ui.Get<TextBlock>("DiagMode").ToolTip.ToString().Contains("bbbbbbbb"),"diagnostic digest on hover");
        Check(ui.Get<TextBlock>("DiagUsage").Text.Contains("已用 420"),"diagnostic usage");
        Check(ui.Get<TextBlock>("DiagTraffic").Text.Contains("↑12"),"diagnostic realtime");
        Check(ui.Get<TextBlock>("DiagTakeover").Text.Contains("系统代理已接管"),"diagnostic proxy state");
        // Simulated 100/150/200% scaling and narrow logical widths.
        ui.ShowPage("home");
        ui.Get<Expander>("Advanced").IsExpanded=true;
        DrawScaled(ui,"beta-t08-home-150",640,640,1.5);
        CheckNoHorizontalOverflow(ui,"home 150%");
        DrawScaled(ui,"beta-t08-home-200",480,640,2.0);
        CheckNoHorizontalOverflow(ui,"home 200%");
        DrawScaled(ui,"beta-t08-home-narrow",420,620,1.0);
        CheckNoHorizontalOverflow(ui,"home narrow");
        Check(ui.Get<Button>("ApplyNode").ActualHeight==36,"narrow action button height");
        var scroll=ui.Get<ScrollViewer>("Viewport");
        scroll.ScrollToBottom(); scroll.UpdateLayout();
        Check(scroll.VerticalOffset>0,"narrow home scrolls to bottom controls");
        // Empty state on every page.
        ui.ApplyState(idle);
        foreach(string page in Pages()){
            ui.ShowPage(page);
            DrawScaled(ui,"beta-t08-empty-"+page,520,700,1.0);
            CheckNoHorizontalOverflow(ui,"empty "+page);
        }
        ui.ShowPage("home");
        Check(ui.Get<TextBlock>("HomeSubSummary").Text.Contains("尚未选择订阅"),"empty home summary");
        Check(ui.Get<TextBlock>("DiagSub").Text.Contains("未选择订阅"),"empty diagnostic");
        // Error state with fake secrets must be redacted in banner/diagnostics.
        var error=ErrorState();
        ui.ShowPage("home");
        ui.ApplyState(error);
        Check(ui.Get<Border>("Banner").Visibility==Visibility.Visible,"error banner visible");
        Check(!ui.Get<TextBlock>("BannerText").Text.Contains("FAKE-T08"),"banner redacted token");
        Check(!ui.Get<TextBlock>("BannerText").Text.Contains("https://"),"banner redacted url");
        ui.ShowPage("diagnostics");
        Check(!ui.Get<TextBlock>("DiagError").Text.Contains("FAKE-T08"),"diagnostic redacted token");
        Check(!ui.Get<TextBlock>("DiagError").Text.Contains("https://"),"diagnostic redacted url");
        Check(!ui.Get<TextBlock>("DiagSub").Text.Contains("Secret"),"diagnostic hides local path");
        DrawScaled(ui,"beta-t08-error",520,700,1.0);
        CheckNoHorizontalOverflow(ui,"error narrow");
        ui.ShowPage("apps");
        Check(ui.Get<Button>("AppsPolicyDisabled").IsEnabled==false,"app policy entry disabled before T09");
        Console.WriteLine("T08 preview/layout checks OK");
        ui.Win.Close();
    }
    static void AppSearchTests() {
        var idle=IdleState();
        var ui=new StandaloneUi(delegate(Dictionary<string,object> cmd){return idle;},false,FakeApps);
        ui.ApplyState(idle);
        ui.ShowPage("apps");
        Click(ui,"AppsDiscover");
        WaitUntil(delegate{return !ui.AppsLoading;},10000,"apps discovery");
        Check(ui.Get<ListBox>("AppsList").Items.Count==4,"dedupe same EXE multi-source: "+ui.Get<ListBox>("AppsList").Items.Count);
        Check(ui.Get<TextBlock>("AppsCount").Text.Contains("4"),"count text shows 4");
        ui.Get<TextBox>("AppsSearch").Text="火狐";
        Check(ui.Get<ListBox>("AppsList").Items.Count==1,"alias search");
        ui.Get<TextBox>("AppsSearch").Text="mzlf";
        Check(ui.Get<ListBox>("AppsList").Items.Count==1,"fuzzy subsequence search");
        ui.Get<TextBox>("AppsSearch").Text="不存在的应用名";
        Check(ui.Get<ListBox>("AppsList").Items.Count==0,"empty search result");
        DrawScaled(ui,"beta-t08-apps-empty",520,700,1.0);
        ui.Get<TextBox>("AppsSearch").Text="";
        var list=ui.Get<ListBox>("AppsList");
        Check(list.Items.Count==4,"reset search");
        // Non-selectable folder entry needs manual EXE selection.
        AppEntry folderEntry=null, staleEntry=null;
        foreach(var item in list.Items){
            var entry=item as AppEntry;
            if(entry!=null&&entry.Name=="便携程序")folderEntry=entry;
            if(entry!=null&&entry.Name=="已失效")staleEntry=entry;
        }
        Check(folderEntry!=null&&staleEntry!=null,"fixture entries present");
        list.SelectedItem=folderEntry;
        Check(ui.Get<TextBlock>("AppsProblem").Visibility==Visibility.Visible,"folder entry guidance visible");
        Check(ui.Get<TextBlock>("AppsProblem").Text.Contains("未提供唯一 EXE"),"folder guidance text");
        Check(ui.Get<TextBlock>("AppsSelectedPath").Text.Contains("目录"),"folder shown as directory");
        list.SelectedItem=staleEntry;
        Check(ui.Get<TextBlock>("AppsProblem").Text.Contains("失效"),"stale path warning");
        Check(ui.Get<TextBlock>("AppsSelectedPath").Text.Contains("路径已失效"),"stale path marked");
        // Manual full path selection and validation.
        ui.Get<TextBox>("AppsPath").Text=firefoxExe;
        Click(ui,"AppsUsePath");
        Check(ui.Get<TextBlock>("AppsProblem").Visibility==Visibility.Collapsed,"valid manual path clears problem");
        Check(ui.Get<TextBlock>("AppsSelectedPath").Text.Contains(firefoxExe),"manual full path selected");
        Check(ui.Get<Button>("AppsPolicyDisabled").IsEnabled==false,"manual selection does not enable policy");
        Check(File.Exists(firefoxExe),"fixture exe was not launched or deleted");
        ui.Get<TextBox>("AppsPath").Text=missingExe;
        Click(ui,"AppsUsePath");
        Check(ui.Get<TextBlock>("AppsProblem").Text.Contains("失效"),"missing manual path rejected");
        ui.Get<TextBox>("AppsPath").Text=textFile;
        Click(ui,"AppsUsePath");
        Check(ui.Get<TextBlock>("AppsProblem").Text.Contains(".exe"),"non-exe path rejected");
        ui.Get<TextBox>("AppsPath").Text=firefoxExe;
        ui.SubmitField("AppsPath");
        Check(ui.Get<TextBlock>("AppsSelectedPath").Text.Contains(firefoxExe),"Enter on path field selects path");
        // Long full path and narrow layout.
        ui.Get<TextBox>("AppsPath").Text=longExe;
        Click(ui,"AppsUsePath");
        Check(ui.Get<TextBlock>("AppsProblem").Visibility==Visibility.Collapsed,"long path accepted");
        var pathLabel=ui.Get<TextBlock>("AppsSelectedPath");
        Check(pathLabel.TextWrapping==TextWrapping.NoWrap&&pathLabel.TextTrimming==TextTrimming.CharacterEllipsis
              &&(string)pathLabel.ToolTip==pathLabel.Text,"single-line path with full tooltip");
        Check(ui.Get<TextBlock>("AppsSelectedPath").Text.Contains(longExe),"selected full long path");
        // Preview a path of the same length without publishing the local account or workspace.
        var display=@"C:\Fixture\"+new string('x',longExe.Length-15)+".exe";
        ui.Get<TextBox>("AppsPath").Text=display;
        ui.Get<TextBlock>("AppsSelectedPath").Text="已选择完整路径："+display;
        DrawScaled(ui,"beta-t08-apps-long",520,700,1.0);
        CheckNoHorizontalOverflow(ui,"apps long path");
        DrawScaled(ui,"beta-t08-apps-narrow",420,680,1.0);
        CheckNoHorizontalOverflow(ui,"apps narrow");
        ui.Get<TextBox>("AppsPath").Text="relative.exe";
        Click(ui,"AppsUsePath");
        Check(ui.Get<TextBlock>("AppsProblem").Text.Contains("完整路径"),"relative path rejected");
        Console.WriteLine("T08 app search/manual/no-WinGet checks OK");
        ui.Win.Close();
    }
    static void KeyboardTests() {
        var idle=IdleState();
        var imported=ImportedState();
        var confirm=ConfirmState();
        string last="";
        var ui=new StandaloneUi(delegate(Dictionary<string,object> cmd){
            last=(string)cmd["action"];
            if(last=="read")return idle;
            if(last=="import")return imported;
            if(last=="proxy_cancel")return imported;
            return idle;
        },false);
        ui.ApplyState(idle);
        ui.ShowPage("apps");
        Check(ui.HandleShortcutKey(System.Windows.Input.Key.Escape),"Esc handled on subpage");
        Check(ui.CurrentPage=="home","Esc returns home");
        Check(ui.HandleShortcutKey(System.Windows.Input.Key.F5),"F5 handled");
        DrainOnce(ui);
        Check(last=="read","F5 refreshes state");
        ui.Get<TextBox>("SourcePath").Text=localYaml;
        last="";
        ui.SubmitField("SourcePath");
        DrainOnce(ui);
        Check(last=="import","Enter in local path starts import");
        ui.ApplyState(confirm);
        last="";
        Check(ui.HandleShortcutKey(System.Windows.Input.Key.Escape),"Esc cancels pending confirmation");
        DrainOnce(ui);
        Check(last=="proxy_cancel","Esc sends proxy_cancel, not bypass");
        Console.WriteLine("T08 keyboard shortcut checks OK");
        ui.Win.Close();
    }
    static void DisconnectedDelayAndNotices(){
        var initial=ImportedState();
        initial.notice="已切换到测试订阅";
        var started=ImportedState();
        started.delayRun=new StDelayRun{id=1,active=true,total=2};
        started.notice="正在测速";
        var finished=ImportedState();
        finished.delayRun=new StDelayRun{id=1,done=2,total=2};
        finished.notice="测速完成";
        finished.delays=new[]{new StDelay{node="A",ms=28,text="28 ms",state="ok"}};
        var trace=new List<string>();
        var ui=new StandaloneUi(delegate(Dictionary<string,object> cmd){
            var action=(string)cmd["action"];
            trace.Add(action);
            return action=="delay"?started:trace.Contains("delay")?finished:initial;
        },true,FakeApps);
        ui.Win.ShowActivated=false;
        ui.Win.ShowInTaskbar=false;
        ui.Win.Opacity=0;
        ui.Win.Show();
        WaitUntil(delegate{return ui.State==initial&&!ui.Busy;},5000,"initial disconnected UI");
        var banner=ui.Get<Border>("Banner");
        Check(banner.Visibility==Visibility.Visible,"success visible initially");
        ui.ShowPage("nodes");
        ui.ApplyState(initial);
        Check(banner.Visibility==Visibility.Collapsed,"same notice remains dismissed across pages");
        Check(ui.Get<Button>("PageTestGroup").IsEnabled&&ui.Get<Button>("TestGroup").IsEnabled,
              "group delay enabled before connecting");
        Click(ui,"PageTestGroup");DrainOnce(ui);
        Check(ui.Get<Button>("PageCancelTest").IsEnabled&&!ui.Get<Button>("PageTestGroup").IsEnabled,
              "temporary delay is cancellable");
        WaitUntil(delegate{return ui.State==finished&&!ui.Busy;},2500,"automatic progress while disconnected");
        Check(!ui.State.connected&&!trace.Contains("connect")&&ui.Get<TextBlock>("PageDelayInfo").Text.Contains("完成"),
              "finish delay without connecting");
        WaitUntil(delegate{return banner.Visibility==Visibility.Collapsed;},4500,"success expires without a backend read");
        ui.ApplyState(finished);
        Check(banner.Visibility==Visibility.Collapsed,"identical backend notice stays hidden");
        finished.error="测试错误";
        ui.ApplyState(finished);ui.ShowPage("home");
        Check(banner.Visibility==Visibility.Visible&&ui.Get<TextBlock>("BannerText").Text==finished.error,"errors persist");
        ui.RequestExit();
        Console.WriteLine("T08 disconnected delay, polling and transient notices OK");
    }
    static void StateAndTrayTests() {
        var boot=RepairState();
        boot.connected=false;
        int writes=0;
        var preview=new StandaloneUi(delegate(Dictionary<string,object> cmd){writes++;return IdleState();},false);
        preview.ApplyState(boot);
        preview.RequestExit();
        DrainOnce(preview);
        Check(writes==0,"closing recovery preview must not trigger implicit repair");

        bool pendingClosed=false;
        var connectGate=new ManualResetEvent(false);
        var sequence=new List<string>();
        var pending=new StandaloneUi(delegate(Dictionary<string,object> cmd){
            string op=(string)cmd["action"];
            sequence.Add(op);
            if(op=="connect"){connectGate.WaitOne(5000);return AppliedState();}
            return RestoredIdleState();
        },false);
        pending.Win.Closed+=delegate{pendingClosed=true;};
        pending.ApplyState(ImportedState());
        pending.Execute(Cmd("connect"));
        pending.RequestExit();
        Check(!pendingClosed,"connecting window must wait before exit");
        connectGate.Set();
        WaitUntil(delegate{return pendingClosed;},5000,"pending connect followed by exit");
        Check(String.Join(",",sequence)=="connect,disconnect","busy connect is safely disconnected");

        var uncertain=new StandaloneUi(delegate(Dictionary<string,object> cmd){
            throw new IOException("fixture");
        },false);
        bool uncertainClosed=false;
        uncertain.Win.Closed+=delegate{uncertainClosed=true;};
        uncertain.ApplyState(AppliedState());
        uncertain.RequestExit();
        DrainOnce(uncertain);
        Check(!uncertainClosed&&uncertain.Get<TextBlock>("HomeConnState").Text.Contains("无法确认"),
              "transport error is not evidence of successful recovery");
        uncertain.ApplyState(RestoredIdleState());
        uncertain.RequestExit();

        var applied=AppliedState();
        var idle=IdleState();
        var restored=RestoredIdleState();
        // Rapid clicks and stale read responses.
        var gate=new ManualResetEvent(false);
        var enter=new ManualResetEvent(false);
        int connects=0;
        var ui=new StandaloneUi(delegate(Dictionary<string,object> cmd){
            string action=(string)cmd["action"];
            if(action=="connect"){
                connects++; enter.Set(); gate.WaitOne(5000); return applied;
            }
            return idle;
        },false);
        ui.ApplyState(ImportedState());
        Click(ui,"Connect");
        Check(enter.WaitOne(3000),"connect worker started");
        Click(ui,"Connect");
        Click(ui,"Connect");
        gate.Set();
        WaitUntil(delegate{return !ui.Busy;},5000,"connect drain");
        Check(connects==1,"repeated clicks during busy do not start duplicate backend commands");
        Check(ui.State.connected,"final state reflects completed connect");

        var readGate=new ManualResetEvent(false);
        var readStarted=new ManualResetEvent(false);
        var order=new List<string>();
        var stale=new StandaloneUi(delegate(Dictionary<string,object> cmd){
            string action=(string)cmd["action"];
            order.Add(action);
            if(action=="read"){readStarted.Set(); readGate.WaitOne(5000); return AppliedState();}
            if(action=="disconnect")return RestoredIdleState();
            if(action=="repair_system_proxy")return RestoredIdleState();
            return idle;
        },false);
        stale.ApplyState(AppliedState());
        stale.RefreshState();
        Check(readStarted.WaitOne(3000),"read worker started");
        stale.Execute(Cmd("disconnect"));
        readGate.Set();
        WaitUntil(delegate{return !stale.Busy;},5000,"stale read/action drain");
        Check(order.Count>=2&&order[0]=="read"&&order[1]=="disconnect","queued user action runs after in-flight read");
        Check(!stale.State.connected&&stale.State.systemProxy.status=="restored","stale read response does not overwrite user disconnect");
        stale.Win.Close();

        // Background failure and core exit state.
        var failed=new StandaloneUi(delegate(Dictionary<string,object> cmd){
            string action=(string)cmd["action"];
            if(action=="repair_system_proxy")return restored;
            return CoreExitState();
        },false);
        failed.ApplyState(applied);
        failed.RefreshState();
        DrainOnce(failed);
        Check(!failed.State.connected,"core exit clears connected");
        Check(failed.Get<TextBlock>("StatusText").Text.Contains("出错"),"status reflects error");
        Check(failed.Get<TextBlock>("HomeConnState").Text.Contains("出错"),"home reflects error");
        Check(failed.Get<Border>("Banner").Visibility==Visibility.Visible,"error banner shown");
        Check(failed.Get<TextBlock>("BannerText").Text.Contains("退出码 9"),"core exit error displayed");
        failed.Win.Close();

        // Busy exit waits for the in-flight command before closing.
        bool closed=false;
        var exitGate=new ManualResetEvent(false);
        var exitEnter=new ManualResetEvent(false);
        var exitOrder=new List<string>();
        var busyUi=new StandaloneUi(delegate(Dictionary<string,object> cmd){
            string action=(string)cmd["action"];
            exitOrder.Add(action);
            if(action=="read"){exitEnter.Set(); exitGate.WaitOne(5000); return AppliedState();}
            if(action=="disconnect")return RestoredIdleState();
            if(action=="repair_system_proxy")return RestoredIdleState();
            return idle;
        },false);
        busyUi.Win.Closed+=delegate {closed=true;};
        busyUi.ApplyState(applied);
        busyUi.RefreshState();
        Check(exitEnter.WaitOne(3000),"busy read started");
        busyUi.RequestExit();
        Check(!closed&&!busyUi.Win.Dispatcher.HasShutdownStarted,"exit pauses while backend busy");
        exitGate.Set();
        WaitUntil(delegate{return closed;},5000,"busy exit closes after cleanup");
        Check(closed,"window closes only after disconnect/restore confirmed");
        Check(exitOrder.Contains("disconnect"),"busy exit issues disconnect before close");

        using(var slowGate=new ManualResetEvent(false)){
            var slow=new StandaloneUi(delegate(Dictionary<string,object> cmd){
                if((string)cmd["action"]=="read"){slowGate.WaitOne(12000);return AppliedState();}
                return RestoredIdleState();
            },true,FakeApps,delegate{return new System.Windows.Forms.ContextMenuStrip();});
            slow.ApplyState(AppliedState());
            slow.Win.Opacity=0;
            slow.Win.ShowInTaskbar=false;
            slow.Win.ShowActivated=false;
            slow.Win.Show();
            try{
                WaitUntil(delegate{return slow.TrayTooltip.Contains("无法确认");},9000,"stale tray warning");
                Check(slow.Get<TextBlock>("HomeConnState").Text.Contains("无法确认")&&
                      !slow.Get<TextBlock>("DiagTakeover").Text.Contains("系统代理已接管")&&
                      !slow.Get<TextBlock>("StatusText").Text.Contains("已连接"),"expired state across pages");
            }finally{slowGate.Set();}
            DrainOnce(slow);
            Check(slow.TrayTooltip.Contains("已接管"),"fresh reply restores verified state");
            slow.RequestExit();
            DrainOnce(slow);
        }

        // Tray initialization failure leaves a safe exit path, never an unrecoverable hidden window.
        bool failClosed=false;
        var trayFail=new StandaloneUi(delegate(Dictionary<string,object> cmd){
            string action=(string)cmd["action"];
            if(action=="disconnect")return RestoredIdleState();
            return applied;
        },false,null,new Func<System.Windows.Forms.ContextMenuStrip>(delegate{throw new InvalidOperationException("fixture");}));
        trayFail.Win.Closed+=delegate {failClosed=true;};
        Check(!trayFail.TrayAvailable&&!String.IsNullOrEmpty(trayFail.TrayProblem),"tray failure reported");
        Check(trayFail.TrayProblem.Contains("托盘初始化失败"),"tray failure reason text");
        trayFail.ApplyState(applied);
        trayFail.Win.ShowActivated=false;
        trayFail.Win.ShowInTaskbar=false;
        trayFail.Win.Opacity=0;
        trayFail.Win.Show();
        SendMessage(new WindowInteropHelper(trayFail.Win).Handle,0x0112,(IntPtr)0xF060,IntPtr.Zero);
        Check(!trayFail.TrayHidden&&trayFail.Win.WindowState==WindowState.Minimized&&!failClosed,
              "unavailable tray keeps the taskbar path");
        Click(trayFail,"ExitClient");
        WaitUntil(delegate{return failClosed;},5000,"safe exit without tray");
        Check(failClosed,"no unrecoverable window when tray unavailable");

        // Tray operations: status, X to tray, restore, disconnect, fully exit.
        var trayState=AppliedState();
        bool trayClosed=false;
        string trayLast="";
        var menu=new System.Windows.Forms.ContextMenuStrip();
        var trayUi=new StandaloneUi(delegate(Dictionary<string,object> cmd){
            trayLast=(string)cmd["action"];
            if(trayLast=="read")return trayState;
            if(trayLast=="disconnect")return RestoredIdleState();
            if(trayLast=="repair_system_proxy")return RestoredIdleState();
            return trayState;
        },false,null,delegate{return menu;});
        trayUi.Win.Closed+=delegate {trayClosed=true;};
        trayUi.ApplyState(trayState);
        Check(trayUi.TrayTooltip.Contains("系统代理已接管"),"tray tooltip mirrors applied state");
        Check(trayUi.TrayDisconnectEnabled,"tray disconnect enabled while connected");
        var unresolved=AppliedState();
        unresolved.systemProxy.status="unverified";
        unresolved.systemProxy.applied=false;
        unresolved.systemProxy.message="无法确认";
        unresolved.subscriptions[0].name=@"C:\Secret\personal.yaml";
        unresolved.front="Bearer FAKE-PRIVATE";
        trayUi.ApplyState(unresolved);
        Check(trayUi.TrayTooltip.Contains("无法确认")&&trayUi.Get<TextBlock>("HomeConnState").Text.Contains("无法确认")
              &&trayUi.Get<TextBlock>("DiagTakeover").Text.Contains("无法确认"),"unverified status shared");
        Check(!trayUi.Get<TextBlock>("DiagSub").Text.Contains("Secret")&&
              !trayUi.Get<TextBlock>("DiagMode").Text.Contains("FAKE-PRIVATE"),"diagnostic labels sanitized");
        trayUi.ApplyState(RepairState());
        Check(trayUi.TrayTooltip.Contains("待修复"),"repair required in tray");
        trayUi.ApplyState(trayState);
        trayUi.Win.ShowActivated=false;
        trayUi.Win.ShowInTaskbar=false;
        trayUi.Win.Opacity=0;
        trayUi.Win.Show();
        IntPtr hwnd=new WindowInteropHelper(trayUi.Win).Handle;
        Check(trayUi.TrayAvailable,"Windows registered the icon: "+trayUi.TrayProblem);
        SendMessage(hwnd,0x0112,(IntPtr)0xF060,IntPtr.Zero);
        Check(trayUi.TrayHidden&&!trayUi.Win.IsVisible&&!trayClosed,"X button hides window to tray");
        SendMessage(hwnd,0x8000+73,(IntPtr)1,(IntPtr)0x0202);
        Check(!trayUi.TrayHidden&&trayUi.Win.IsVisible,"tray restore brings window back");
        trayUi.ApplyState(ConfirmState());
        Check(trayUi.TrayTooltip.Contains("待确认"),"tray tooltip mirrors confirm state");
        trayState=RestoredIdleState();
        trayUi.TrayDisconnect();
        WaitUntil(delegate{return !trayUi.Busy;},5000,"tray disconnect");
        Check(trayLast=="disconnect","tray disconnect sends command");
        Check(!trayUi.State.connected&&!trayUi.TrayDisconnectEnabled,"tray state refreshed after disconnect");
        trayUi.ApplyState(CoreExitState());
        Check(trayUi.TrayTooltip.Contains("出错"),"tray tooltip mirrors error state");
        trayUi.ApplyState(applied);
        trayLast="";
        SendMessage(hwnd,0x0112,(IntPtr)0xF060,IntPtr.Zero);
        SendMessage(hwnd,0x8000+73,(IntPtr)1,(IntPtr)0x0205);
        Check(menu.Visible&&menu.Items["ExitRelayHarbor"].Text=="完全退出","right click opens tray exit");
        menu.Items["ExitRelayHarbor"].PerformClick();
        WaitUntil(delegate{return trayClosed;},5000,"tray exit waits for disconnect");
        Check(trayClosed&&!trayUi.TrayAvailable&&trayLast=="disconnect","tray exit closes cleanly");
        Console.WriteLine("T08 state/tray consistency checks OK");
    }
    static Dictionary<string,object> Cmd(string action) {
        var cmd=new Dictionary<string,object>();
        cmd["action"]=action;
        return cmd;
    }
}
