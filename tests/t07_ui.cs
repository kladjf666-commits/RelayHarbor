using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using RelayHarbor.Standalone;

class TestT07 {
    static string root, bin;
    static void Check(bool pass, string message, [System.Runtime.CompilerServices.CallerLineNumber] int line=0) {
        if (!pass) { Console.Error.WriteLine("T07 UI assertion failed at line " + line + ": " + message); Environment.Exit(1); }
    }
    static StState BaseState() {
        return new StState {
            status="imported", connected=false, error="", notice="",
            message="配置已就绪，尚未连接。", address="", port=0, hostPort=0, pid=0,
            coreVersion="v1.19.35", betaVersion="0.1",
            source=new StSource{kind="local", path=@"C:\Fixture\local.yaml", name="local.yaml",
                sha256=new string('a',64), size=512, id="sub-aaaaaaaa", display="local.yaml"},
            groups=new StGroup[]{
                new StGroup{name="手动组", type="select", typeLabel="手动选择", now="A", readOnly=false,
                    members=new string[]{"A","B","DIRECT"}},
            },
            delays=new StDelay[0], delayRun=new StDelayRun{},
            mode="rule", modeLabel="规则", front="A", ruleDigest="", activeId="sub-aaaaaaaa",
            subscriptions=new StSub[0], usage=new StUsage{}, usageText="服务商额度未知",
            traffic=new StTraffic{
                realtime=new StTrafficRealtime{}, session=new StTrafficSession{}},
            systemProxy=new StSysProxy{adapterAvailable=true, takeover="local", status="idle",
                existing="无代理", message="", error="", originalSummary="", plannedAddress=""}
        };
    }
    static StState ConfirmState() {
        var s=BaseState();
        s.connected=true; s.status="connected"; s.address="127.0.0.1:17890"; s.port=17890; s.pid=43210;
        s.systemProxy=new StSysProxy {
            adapterAvailable=true, takeover="local", status="confirm", confirmRequired=true,
            applied=false, repairRequired=false, external=false, recordPresent=false,
            existing="已有手动代理（可能含例外）",
            message="准备将当前用户默认 LAN 系统代理设置为 127.0.0.1:17890（原状态：已有手动代理（可能含例外））。确认后才会写入；取消不改动系统设置。",
            originalSummary="已有手动代理（可能含例外）", plannedAddress="127.0.0.1:17890"
        };
        return s;
    }
    static StState AppliedState() {
        var s=ConfirmState();
        s.systemProxy=new StSysProxy {
            adapterAvailable=true, takeover="system", status="applied", confirmRequired=false,
            applied=true, repairRequired=false, external=false, recordPresent=true,
            existing="已有手动代理（可能含例外）",
            message="系统代理已接管为 127.0.0.1:17890（原状态：已有手动代理（可能含例外）），断开时恢复。",
            originalSummary="已有手动代理（可能含例外）", plannedAddress="127.0.0.1:17890"
        };
        return s;
    }
    static StState RepairState() {
        var s=BaseState();
        s.status="error"; s.error="系统代理恢复失败，内核保持运行。";
        s.systemProxy=new StSysProxy {
            adapterAvailable=true, takeover="local", status="repair_required",
            confirmRequired=false, applied=false, repairRequired=true, external=false,
            recordPresent=true, existing="无代理",
            message="系统代理恢复失败：无法写入当前用户系统代理设置。内核保持运行；请重试断开或使用「修复系统代理」。",
            error="无法写入当前用户系统代理设置。", originalSummary="无代理",
            plannedAddress="127.0.0.1:17890"
        };
        return s;
    }
    static StState RestoredState() {
        var s=BaseState();
        s.notice="已恢复系统代理原值。";
        s.systemProxy=new StSysProxy {
            adapterAvailable=true, takeover="local", status="restored",
            confirmRequired=false, applied=false, repairRequired=false, external=false,
            recordPresent=false, existing="无代理", message="已修复：系统代理恢复为原值。",
            originalSummary="无代理", plannedAddress=""
        };
        return s;
    }
    static StState ExternalState() {
        var s=BaseState();
        s.notice="检测到系统代理已被外部修改，已保留外部值并停止接管。";
        s.systemProxy=new StSysProxy {
            adapterAvailable=true, takeover="local", status="external",
            confirmRequired=false, applied=false, repairRequired=false, external=true,
            recordPresent=true, existing="无代理",
            message="检测到系统代理已被外部修改，已保留外部值并停止接管。",
            originalSummary="无代理", plannedAddress=""
        };
        return s;
    }
    static void Draw(StandaloneUi ui, string name, int width, int height) {
        var panel=(FrameworkElement)ui.Win.Content;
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
        var encoder=new PngBitmapEncoder();
        encoder.Frames.Add(BitmapFrame.Create(image));
        using(var stream=File.Create(Path.Combine(root,name+".png")))encoder.Save(stream);
    }
    static void Drain(StandaloneUi ui) {
        if(!ui.Busy)return;
        var frame=new DispatcherFrame();
        var timeout=Stopwatch.StartNew();
        var timer=new DispatcherTimer(DispatcherPriority.Normal);
        timer.Interval=TimeSpan.FromMilliseconds(8);
        timer.Tick+=delegate { if(!ui.Busy||timeout.ElapsedMilliseconds>=15000)frame.Continue=false; };
        timer.Start();
        try { Dispatcher.PushFrame(frame); } finally { timer.Stop(); }
        Check(!ui.Busy,"UI dispatcher timeout");
    }
    [STAThread]
    static void Main(string[] args) {
        root=args[0];
        bin=args.Length>1?args[1]:Path.Combine(root,"RelayHarbor-1.2.1");
        try {
            var packaged = System.Reflection.Assembly.Load(File.ReadAllBytes(Path.Combine(bin,"RelayHarbor.exe")));
            AppDomain.CurrentDomain.AssemblyResolve += delegate(object sender, ResolveEventArgs e) {
                return e.Name == packaged.FullName ? packaged : null;
            };
            RunTests(packaged);
        } catch (Exception ex) {
            for (; ex != null; ex = ex.InnerException) Console.Error.WriteLine(ex.GetType().Name + " " + ex.Message);
            Environment.ExitCode = 1;
        }
    }
    [System.Runtime.CompilerServices.MethodImpl(System.Runtime.CompilerServices.MethodImplOptions.NoInlining)]
    static void RunTests(System.Reflection.Assembly packaged) {
        Check(typeof(StandaloneUi).Assembly == packaged, "run packaged WPF UI");
        new Application();
        string lastAction="";
        string lastTakeover="";
        var idle=BaseState();
        var confirm=ConfirmState();
        var applied=AppliedState();
        var repair=RepairState();
        var restored=RestoredState();
        var external=ExternalState();
        var ui=new StandaloneUi(delegate(Dictionary<string,object> cmd) {
            lastAction=(string)cmd["action"];
            if(lastAction=="connect"||lastAction=="switch_takeover") {
                lastTakeover=(string)cmd["takeover"];
                if(lastTakeover=="system"){
                    Check(cmd.ContainsKey("applyIfIdle") && Object.Equals(cmd["applyIfIdle"],true),"system click applies when idle");
                    return applied;
                }
                Check(!cmd.ContainsKey("applyIfIdle"),"local leaves system settings alone");
                return idle;
            }
            if(lastAction=="proxy_confirm")return applied;
            if(lastAction=="proxy_cancel")return idle;
            if(lastAction=="repair_system_proxy")return restored;
            return idle;
        }, false);
        ui.ApplyState(confirm);
        Check(ui.Get<RadioButton>("TakeoverSystem").IsChecked==true,"pending confirmation selects system radio");
        Check(ui.Get<Button>("ConfirmProxy").IsEnabled,"confirm button enabled");
        Check(ui.Get<Button>("CancelProxy").IsEnabled,"cancel button enabled");
        Check(ui.Get<Button>("RepairProxy").IsEnabled==false,"repair hidden/disabled during confirm");
        Check(ui.Get<TextBlock>("ProxyInfo").Text.Contains("确认"),"confirm explanation shown");
        Check(ui.Get<TextBlock>("ProxyInfo").Text.Contains("取消"),"cancel path explained");
        Check(!ui.Get<TextBlock>("ProxyInfo").Text.Contains("10.0.0.1"),"no raw existing proxy in UI");
        Draw(ui,"beta-t07-confirm",960,900);

        ui.Get<Button>("ConfirmProxy").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        Drain(ui);
        Check(lastAction=="proxy_confirm","confirm click sends action");
        Check(ui.State.systemProxy.applied,"applied state after confirm");
        Check(ui.Get<RadioButton>("TakeoverSystem").IsChecked==true,"applied radio stays system");
        Check(ui.Get<Button>("ConfirmProxy").IsEnabled==false,"confirm disabled after applied");
        Check(ui.Get<TextBlock>("ProxyInfo").Text.Contains("系统代理已接管"),"applied message shown");
        Check(ui.Get<TextBlock>("ProxyInfo").Text.Contains("127.0.0.1:17890"),"planned address shown");
        Check(ui.Get<Button>("Disconnect").IsEnabled,"disconnect enabled after applied");
        Draw(ui,"beta-t07-applied",960,900);

        ui.ApplyState(repair);
        Check(ui.Get<Button>("RepairProxy").IsEnabled,"repair button enabled when required");
        Check(ui.Get<Button>("Connect").IsEnabled==false,"connect disabled while repair required");
        Check(ui.Get<RadioButton>("TakeoverLocal").IsEnabled==false,"takeover disabled while repair required");
        Check(ui.Get<TextBlock>("ProxyInfo").Text.Contains("修复"),"repair explanation shown");
        Draw(ui,"beta-t07-repair",960,900);
        ui.Get<Button>("RepairProxy").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        Drain(ui);
        Check(lastAction=="repair_system_proxy","repair click sends action");
        Check(ui.State.systemProxy.status=="restored","restored state after repair");

        ui.ApplyState(external);
        Check(ui.Get<TextBlock>("ProxyInfo").Text.Contains("外部"),"external change explained");
        Check(ui.Get<Button>("RepairProxy").IsEnabled==false,"external preserved does not require repair");

        ui.ApplyState(idle);
        ui.Get<RadioButton>("TakeoverSystem").IsChecked=true;
        ui.Get<TextBox>("Port").Text="17890";
        ui.Get<Button>("Connect").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        Drain(ui);
        Check(lastAction=="connect" && lastTakeover=="system","connect sends selected takeover mode");
        Check(ui.Get<Button>("ConfirmProxy").Visibility==Visibility.Collapsed,"no second click when idle");
        var local=BaseState(); local.connected=true; local.status="connected"; local.port=17890;
        ui.ApplyState(local);
        ui.Get<RadioButton>("TakeoverSystem").RaiseEvent(new RoutedEventArgs(RadioButton.ClickEvent));
        Drain(ui);
        Check(lastAction=="switch_takeover" && ui.State.systemProxy.applied,"one click live system switch");
        ui.ApplyState(idle);
        ui.Get<RadioButton>("TakeoverLocal").IsChecked=true;
        ui.Get<Button>("Connect").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        Drain(ui);
        Check(lastTakeover=="local","default/local connect sends local takeover");
        int attempts=0;
        bool closed=false;
        var exitUi=new StandaloneUi(delegate(Dictionary<string,object> cmd){
            Check((string)cmd["action"]=="disconnect","close first requests disconnect");
            if(++attempts==1){
                var failed=RepairState();
                failed.connected=true;
                return failed;
            }
            return restored;
        },false);
        exitUi.ApplyState(applied);
        exitUi.Win.Closed+=delegate {closed=true;};
        exitUi.Win.Close();
        Drain(exitUi);
        Check(!closed&&attempts==1&&exitUi.Get<Button>("RepairProxy").IsEnabled,"keep repair UI on failed restore");
        exitUi.Win.Close();
        Drain(exitUi);
        Check(closed&&attempts==2,"close only after confirmed restore");
        Console.WriteLine("T07 WPF system proxy UI checks OK");
    }
}
