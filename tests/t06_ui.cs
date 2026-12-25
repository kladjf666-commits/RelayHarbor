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

class TestT06 {
    static string root, bin;
    static void Check(bool pass, string message, [System.Runtime.CompilerServices.CallerLineNumber] int line=0) {
        if (!pass) { Console.Error.WriteLine("T06 UI assertion failed at line " + line + ": " + message); Environment.Exit(1); }
    }
    static StUsage Usage(bool known) {
        return new StUsage {
            known=known, remainingKnown=known, upload=120, download=300, used=420,
            total=1000, remaining=580, expire=1893456000,
            expireText=known?"2030-01-01 00:00 UTC":""
        };
    }
    static StState State(string mode) {
        var sub1 = new StSub {
            id="sub-aaaaaaaa", name="主订阅", kind="local", display="local.yaml",
            active=true, pending=false, updatedAt="2026-12-18T12:00:00+00:00",
            refreshStatus="ok", refreshError="", usage=Usage(true),
            usageText=checkText(true)
        };
        var sub2 = new StSub {
            id="sub-bbbbbbbb", name="备用 HTTPS", kind="https",
            display="https://example.test", active=false, pending=true,
            updatedAt="2026-12-18T12:01:00+00:00", refreshStatus="error",
            refreshError="HTTP 404", usage=Usage(false), usageText="服务商额度未知"
        };
        var global = (mode=="global");
        var direct = (mode=="direct");
        return new StState {
            status="connected", connected=true, error="", notice="已连接本机代理端口 127.0.0.1:17890。",
            message="已连接本机代理端口 127.0.0.1:17890（仅本机回环）。",
            address="127.0.0.1:17890", port=17890, hostPort=17890, pid=43210,
            coreVersion="v1.19.35", betaVersion="0.1",
            source=new StSource{kind="local", path=@"C:\Fixture\local.yaml", name="local.yaml",
                sha256=new string('a',64), size=512, id=sub1.id, display="local.yaml"},
            groups=new StGroup[]{
                new StGroup{name="手动组", type="select", typeLabel="手动选择", now="A", readOnly=false,
                    members=new string[]{"A","B","DIRECT"}},
                new StGroup{name="自动组", type="url-test", typeLabel="自动测速", now="A", readOnly=true,
                    members=new string[]{"A","B"}}
            },
            delays=new StDelay[0], delayRun=new StDelayRun{},
            mode=mode, modeLabel=(mode=="global"?"全局":(mode=="direct"?"直连":"规则")),
            front="A", ruleDigest=new string('b',64), activeId=sub1.id,
            subscriptions=new StSub[]{sub1, sub2}, usage=Usage(true),
            usageText=checkText(true),
            traffic=new StTraffic{
                realtime=new StTrafficRealtime{known=true, up=12, down=34, upTotal=120, downTotal=340},
                session=new StTrafficSession{known=true, upload=111, download=222, total=333}
            }
        };
    }
    static string checkText(bool known) {
        if (!known) return "服务商额度未知";
        return "已用 420 · 总量 1000 · 剩余 580 · 到期 2030-01-01 00:00 UTC";
    }
    static void Draw(StandaloneUi ui, string name, int width, int height) {
        var panel = (FrameworkElement)ui.Win.Content;
        panel.Measure(new Size(width, height)); panel.Arrange(new Rect(0, 0, width, height)); panel.UpdateLayout();
        panel.Measure(new Size(width, height)); panel.Arrange(new Rect(0, 0, width, height)); panel.UpdateLayout();
        var image = new RenderTargetBitmap(width, height, 96, 96, PixelFormats.Pbgra32);
        var visual = new DrawingVisual();
        using (var dc = visual.RenderOpen()) {
            dc.DrawRectangle(ui.Win.Background, null, new Rect(0, 0, width, height));
            dc.DrawRectangle(new VisualBrush(panel) { ViewboxUnits = BrushMappingMode.Absolute,
                Viewbox = new Rect(0, 0, width, height), Stretch = Stretch.Fill, AutoLayoutContent = false },
                null, new Rect(0, 0, width, height));
        }
        image.Render(visual);
        var encoder = new PngBitmapEncoder();
        encoder.Frames.Add(BitmapFrame.Create(image));
        using (var stream = File.Create(Path.Combine(root, name + ".png"))) encoder.Save(stream);
    }
    static void Drain(StandaloneUi ui) {
        if (!ui.Busy) return;
        var frame = new DispatcherFrame();
        var timeout = Stopwatch.StartNew();
        var timer = new DispatcherTimer(DispatcherPriority.Normal);
        timer.Interval = TimeSpan.FromMilliseconds(8);
        timer.Tick += delegate { if (!ui.Busy || timeout.ElapsedMilliseconds >= 15000) frame.Continue = false; };
        timer.Start();
        try { Dispatcher.PushFrame(frame); } finally { timer.Stop(); }
        Check(!ui.Busy, "UI dispatcher timeout");
    }
    [STAThread]
    static void Main(string[] args) {
        root = args[0];
        bin = args.Length > 1 ? args[1] : Path.Combine(root, "RelayHarbor-1.1.1");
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
        Check(typeof(StandaloneUi).Assembly == packaged, "test the packaged UI");
        new Application();
        string lastAction = "";
        var rule = State("rule");
        var global = State("global");
        var direct = State("direct");
        var ui = new StandaloneUi(delegate(Dictionary<string,object> cmd) {
            lastAction = (string)cmd["action"];
            if (lastAction == "set_mode") return (string)cmd["mode"] == "direct" ? direct : global;
            return rule;
        }, false);
        ui.ApplyState(rule);
        Check(ui.Get<ListBox>("Subscriptions").Items.Count == 2, "subscription list");
        Check(ui.Get<TextBox>("SubName").Text == "主订阅", "selected subscription name");
        Check(ui.Get<TextBlock>("UsageInfo").Text.Contains("已用 420"), "provider usage shown");
        Check(ui.Get<TextBlock>("UsageInfo").Text.Contains("剩余 580"), "provider remaining shown");
        Check(ui.Get<TextBlock>("TrafficInfo").Text.Contains("实时流量"), "realtime traffic shown");
        Check(ui.Get<TextBlock>("TrafficInfo").Text.Contains("会话统计"), "session traffic shown");
        Check(ui.Get<TextBlock>("TrafficInfo").Text.Contains("↑111 B"), "session totals shown");
        Check(ui.Get<RadioButton>("ModeRule").IsChecked == true, "rule mode checked");
        Check(ui.Get<RadioButton>("ModeGlobal").IsChecked == false, "global mode unchecked");
        Check(ui.Get<Button>("RefreshSub").IsEnabled && ui.Get<Button>("RenameSub").IsEnabled &&
              ui.Get<Button>("DeleteSub").IsEnabled && ui.Get<Button>("SwitchSub").IsEnabled,
              "subscription actions enabled");
        Draw(ui, "beta-t06-rule", 960, 840);

        ui.ApplyState(global);
        Check(ui.Get<RadioButton>("ModeGlobal").IsChecked == true, "global mode checked");
        Check(ui.Get<TextBlock>("ModeInfo").Text.Contains("节点 A"), "global front shown");
        Check(ui.Get<TextBlock>("ModeInfo").Text.Contains("私网直连") &&
              ui.Get<TextBlock>("ModeInfo").Text.Contains("其他流量拒绝"), "global TCP policy note");
        Draw(ui, "beta-t06-global", 960, 840);

        ui.Get<RadioButton>("ModeDirect").RaiseEvent(
            new RoutedEventArgs(System.Windows.Controls.Primitives.ButtonBase.ClickEvent));
        Drain(ui);
        Check(lastAction == "set_mode", "mode click sends command");
        Check(ui.Get<RadioButton>("ModeDirect").IsChecked == true, "direct mode checked");
        Draw(ui, "beta-t06-direct", 960, 840);

        var httpsSource = State("rule");
        httpsSource.source = new StSource {
            kind="https", path="https://example.test", display="https://example.test",
            name="HTTPS 订阅", sha256=new string('c',64), size=777,
            id=httpsSource.activeId
        };
        httpsSource.groups = new StGroup[0];
        ui.Get<TextBox>("SourcePath").Text = @"C:\Fixture\local.yaml";
        ui.ApplyState(httpsSource);
        Check(ui.Get<TextBox>("SourcePath").Text == @"C:\Fixture\local.yaml",
              "https display did not overwrite local path field");
        Check(!ui.Get<TextBlock>("SourceInfo").Text.Contains("token"), "no token in source info");
        Draw(ui, "beta-t06-https-source", 960, 840);
        Console.WriteLine("T06 WPF preview checks OK");
    }
}
