using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Threading;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Web.Script.Serialization;
using RelayHarbor.Standalone;

class TestStandalone {
    static string root, bin;
    static void Check(bool pass, string message, [System.Runtime.CompilerServices.CallerLineNumber] int line=0) {
        if (!pass) {
            Console.Error.WriteLine("Standalone assertion failed at line " + line + ": " + message);
            throw new InvalidOperationException(message);
        }
    }
    static void Check(bool pass, [System.Runtime.CompilerServices.CallerLineNumber] int line=0) {
        Check(pass, "condition", line);
    }
    static StState FakeState(string status, bool connected, string now, string error, string notice) {
        var select = new StGroup {
            name="手动组", type="select", typeLabel="手动选择", now=now, readOnly=false,
            members=new string[]{"A","B","C","DIRECT"}
        };
        var auto = new StGroup {
            name="自动组", type="url-test", typeLabel="自动测速", now="A", readOnly=true,
            members=new string[]{"A","B"}
        };
        var delayRun = new StDelayRun { id=1, total=0, done=0, active=false, cancelled=false };
        var delays = new StDelay[] { };
        if (connected) {
            delays = new StDelay[] {
                new StDelay{node="A", state="ok", text="12 ms", ms=12},
                new StDelay{node="B", state="ok", text="25 ms", ms=25},
                new StDelay{node="C", state="timeout", text="超时", ms=0}
            };
            delayRun = new StDelayRun { id=1, total=3, done=3, active=false, cancelled=false };
        }
        return new StState {
            status=status, connected=connected, error=error??"", notice=notice??"",
            message=connected?("已连接本机代理端口 127.0.0.1:17890（仅本机回环）。"):(status=="imported"?"配置已就绪，尚未连接。":"尚未导入本地配置。"),
            address=connected?"127.0.0.1:17890":"", port=connected?17890:0, hostPort=connected?17890:0,
            pid=connected?43210:0, coreVersion="v1.19.35", betaVersion="0.1",
            source=(status=="idle")?null:new StSource{path=@"C:\Fixture\local.yaml", name="local.yaml", sha256=new string('a',64), size=512},
            groups=(status=="idle")?new StGroup[0]:new StGroup[]{select,auto},
            delays=delays, delayRun=delayRun
        };
    }
    static void Draw(StandaloneUi ui, string name, int width, int height) {
        var panel = (FrameworkElement)ui.Win.Content;
        if (name == "beta-connected-bottom") ui.Get<ScrollViewer>("Viewport").ScrollToBottom();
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
        Console.WriteLine("preview " + name + " " + width + "x" + height);
    }
    static void Press(StandaloneUi ui, string name) {
        ui.Get<Button>(name).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        Drain(ui);
    }
    static void Drain(StandaloneUi ui) {
        if (!ui.Busy) return;
        var frame = new DispatcherFrame();
        var timeout = Stopwatch.StartNew();
        var timer = new DispatcherTimer(DispatcherPriority.Normal);
        timer.Interval = TimeSpan.FromMilliseconds(8);
        timer.Tick += delegate { if (!ui.Busy || timeout.ElapsedMilliseconds >= 40000) frame.Continue = false; };
        timer.Start();
        try { Dispatcher.PushFrame(frame); } finally { timer.Stop(); }
        Check(!ui.Busy, "UI dispatcher timeout");
    }
    static void SelectGroup(StandaloneUi ui, string name) {
        var list = ui.Get<ListBox>("Groups");
        foreach (var item in list.Items) {
            var row = item as GroupRow;
            if (row != null && row.Name == name) { list.SelectedItem = row; return; }
        }
        Check(false, "group not found: " + name);
    }
    static void SelectNode(StandaloneUi ui, string node) {
        var list = ui.Get<ListBox>("Nodes");
        foreach (var item in list.Items) {
            var row = item as NodeRow;
            if (row != null && row.Node == node) { list.SelectedItem = row; return; }
        }
        Check(false, "node not found: " + node);
    }
    static Dictionary<string,object> Cmd(string action) {
        var cmd = new Dictionary<string,object>();
        cmd["action"] = action;
        return cmd;
    }
    static Dictionary<string,object> Cmd(string action, string key, object value) {
        var cmd = Cmd(action);
        cmd[key] = value;
        return cmd;
    }
    static int FreePort() {
        var random = new Random();
        for (int i=0; i<64; i++) {
            int port = random.Next(49152,65536);
            var listener = new TcpListener(IPAddress.Loopback, port);
            try {
                listener.Start();
                using (var udp = new UdpClient(AddressFamily.InterNetwork)) {
                    udp.ExclusiveAddressUse = true;
                    udp.Client.Bind(new IPEndPoint(IPAddress.Loopback, port));
                    return port;
                }
            } catch (SocketException) {
                // Hyper-V may reserve a different range for UDP.
            } finally { listener.Stop(); }
        }
        throw new InvalidOperationException("No local TCP/UDP port available");
    }
    static string ReadHeaders(NetworkStream stream) {
        var buffer = new byte[8192];
        int count = 0;
        var sw = Stopwatch.StartNew();
        while (count < buffer.Length && sw.ElapsedMilliseconds < 6000) {
            int read;
            try { read = stream.Read(buffer, count, buffer.Length - count); }
            catch (IOException) { break; }
            if (read <= 0) break;
            count += read;
            string text = Encoding.ASCII.GetString(buffer, 0, count);
            if (text.Contains("\r\n\r\n")) return text;
        }
        return Encoding.ASCII.GetString(buffer, 0, count);
    }
    static bool WaitFor(Func<bool> condition, int timeoutMs) {
        var sw = Stopwatch.StartNew();
        while (sw.ElapsedMilliseconds < timeoutMs) {
            if (condition()) return true;
            Thread.Sleep(40);
        }
        return condition();
    }
    sealed class RawResponse {
        public string Head, Body;
        public int Status {
            get {
                var parts = (Head ?? "").Split(' ');
                int code;
                return parts.Length > 1 && Int32.TryParse(parts[1], out code) ? code : 0;
            }
        }
    }
    static RawResponse ProxyGet(int proxyPort, int targetPort, string path) {
        var response = new RawResponse { Head="", Body="" };
        using (var client = new TcpClient("127.0.0.1", proxyPort)) {
            client.ReceiveTimeout = 8000;
            client.SendTimeout = 8000;
            using (var ns = client.GetStream()) {
                string request = "GET http://127.0.0.1:" + targetPort + path + " HTTP/1.1\r\n" +
                    "Host: 127.0.0.1:" + targetPort + "\r\nProxy-Connection: close\r\nConnection: close\r\n\r\n";
                var bytes = Encoding.ASCII.GetBytes(request);
                ns.Write(bytes, 0, bytes.Length);
                ns.Flush();
                var all = new List<byte>();
                var buffer = new byte[4096];
                while (true) {
                    int read;
                    try { read = ns.Read(buffer, 0, buffer.Length); }
                    catch (IOException) { break; }
                    if (read <= 0) break;
                    for (int i = 0; i < read; i++) all.Add(buffer[i]);
                }
                string text = Encoding.UTF8.GetString(all.ToArray());
                int split = text.IndexOf("\r\n\r\n", StringComparison.Ordinal);
                if (split < 0) { response.Head = text; }
                else {
                    response.Head = text.Substring(0, split);
                    response.Body = text.Substring(split + 4);
                    if (response.Head.ToLowerInvariant().Contains("transfer-encoding: chunked")) {
                        var decoded = new StringBuilder();
                        string rest = response.Body;
                        while (rest.Length > 0) {
                            int eol = rest.IndexOf("\r\n", StringComparison.Ordinal);
                            if (eol < 0) break;
                            int size;
                            if (!Int32.TryParse(rest.Substring(0, eol).Split(';')[0].Trim(),
                                    System.Globalization.NumberStyles.HexNumber, null, out size)) break;
                            if (size == 0) break;
                            rest = rest.Substring(eol + 2);
                            if (rest.Length < size) { decoded.Append(rest); break; }
                            decoded.Append(rest.Substring(0, size));
                            rest = rest.Substring(size + 2);
                        }
                        response.Body = decoded.ToString();
                    }
                }
            }
        }
        return response;
    }

    sealed class TargetServer {
        readonly TcpListener listener;
        volatile bool stop;
        public readonly List<string> Records = new List<string>();
        public readonly int Port;
        public TargetServer() {
            listener = new TcpListener(IPAddress.Loopback, 0);
            listener.Start();
            Port = ((IPEndPoint)listener.LocalEndpoint).Port;
            var thread = new Thread(Loop); thread.IsBackground = true; thread.Start();
        }
        void Loop() {
            while (!stop) {
                try {
                    var client = listener.AcceptTcpClient();
                    ThreadPool.QueueUserWorkItem(delegate(object state) { Handle((TcpClient)state); }, client);
                } catch (Exception) { if (stop) break; }
            }
        }
        void Handle(TcpClient client) {
            try {
                using (client) {
                    client.ReceiveTimeout = 5000;
                    using (var ns = client.GetStream()) {
                        string request = ReadHeaders(ns);
                        var lines = request.Split(new string[] { "\r\n" }, StringSplitOptions.None);
                        string path = "/";
                        var parts = lines[0].Split(' ');
                        if (parts.Length > 1) path = parts[1];
                        string via = "";
                        for (int i = 1; i < lines.Length; i++) {
                            if (lines[i].StartsWith("X-Via:", StringComparison.OrdinalIgnoreCase))
                                via = lines[i].Substring(6).Trim();
                        }
                        lock (Records) Records.Add(path + "|" + via);
                        byte[] response;
                        if (path.StartsWith("/delay")) {
                            response = Encoding.ASCII.GetBytes("HTTP/1.1 204 No Content\r\nContent-Length: 0\r\nConnection: close\r\n\r\n");
                        } else {
                            byte[] body = Encoding.ASCII.GetBytes("via=" + via);
                            string head = "HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: " +
                                body.Length + "\r\nConnection: close\r\n\r\n";
                            byte[] headBytes = Encoding.ASCII.GetBytes(head);
                            response = new byte[headBytes.Length + body.Length];
                            Array.Copy(headBytes, response, headBytes.Length);
                            Array.Copy(body, 0, response, headBytes.Length, body.Length);
                        }
                        ns.Write(response, 0, response.Length); ns.Flush();
                    }
                }
            } catch (Exception) { }
        }
        public void Stop() {
            stop = true;
            try { listener.Stop(); } catch (Exception) { }
        }
    }

    sealed class ForwardServer {
        readonly TcpListener listener;
        readonly string marker;
        volatile bool stop;
        public readonly List<string> Requests = new List<string>();
        public readonly int Port;
        readonly int targetPort;
        public ForwardServer(string marker, int targetPort) {
            this.targetPort = targetPort;
            this.marker = marker;
            listener = new TcpListener(IPAddress.Loopback, 0);
            listener.Start();
            Port = ((IPEndPoint)listener.LocalEndpoint).Port;
            var thread = new Thread(Loop); thread.IsBackground = true; thread.Start();
        }
        void Loop() {
            while (!stop) {
                try {
                    var client = listener.AcceptTcpClient();
                    ThreadPool.QueueUserWorkItem(delegate(object state) { Handle((TcpClient)state); }, client);
                } catch (Exception) { if (stop) break; }
            }
        }
        void Handle(TcpClient client) {
            try {
                using (client) {
                    client.ReceiveTimeout = 5000;
                    using (var ns = client.GetStream()) {
                        string request = ReadHeaders(ns);
                        var lines = request.Split(new string[] { "\r\n" }, StringSplitOptions.None);
                        var parts = lines[0].Split(' ');
                        if (parts.Length < 2) return;
                        string address = "127.0.0.1:" + targetPort;
                        if (parts[0] == "CONNECT") {
                            if (parts[1] != address) return;
                            byte[] ok = Encoding.ASCII.GetBytes("HTTP/1.1 200 Connection Established\r\n\r\n");
                            ns.Write(ok, 0, ok.Length);
                            parts = ReadHeaders(ns).Split('\r')[0].Split(' ');
                        }
                        if (parts.Length < 2 || (parts[0] != "GET" && parts[0] != "HEAD")) return;
                        string uri = parts[1];
                        var parsed = new Uri(uri.StartsWith("/") ? "http://" + address + uri : uri);
                        if (parsed.Authority != address) return;
                        string host = parsed.Host;
                        int port = parsed.Port;
                        lock (Requests) Requests.Add(uri);
                        using (var upstream = new TcpClient(host, port)) {
                            upstream.ReceiveTimeout = 5000;
                            upstream.SendTimeout = 5000;
                            using (var up = upstream.GetStream()) {
                                string forward = parts[0] + " " + parsed.PathAndQuery + " HTTP/1.1\r\nHost: " +
                                    host + ":" + port + "\r\nX-Via: " + marker + "\r\nConnection: close\r\n\r\n";
                                byte[] bytes = Encoding.ASCII.GetBytes(forward);
                                up.Write(bytes, 0, bytes.Length); up.Flush();
                                var buffer = new byte[4096];
                                while (true) {
                                    int read;
                                    try { read = up.Read(buffer, 0, buffer.Length); }
                                    catch (IOException) { break; }
                                    if (read <= 0) break;
                                    ns.Write(buffer, 0, read);
                                }
                                ns.Flush();
                            }
                        }
                    }
                }
            } catch (Exception) { }
        }
        public void Stop() {
            stop = true;
            try { listener.Stop(); } catch (Exception) { }
        }
    }

    sealed class HangingServer {
        readonly TcpListener listener;
        readonly ManualResetEvent release = new ManualResetEvent(false);
        volatile bool stop;
        public readonly int Port;
        public HangingServer() {
            listener = new TcpListener(IPAddress.Loopback, 0);
            listener.Start();
            Port = ((IPEndPoint)listener.LocalEndpoint).Port;
            var thread = new Thread(Loop); thread.IsBackground = true; thread.Start();
        }
        void Loop() {
            while (!stop) {
                try {
                    var client = listener.AcceptTcpClient();
                    new Thread(new ThreadStart(delegate { Handle(client); })){IsBackground=true}.Start();
                } catch (Exception) { if (stop) break; }
            }
        }
        void Handle(TcpClient client) {
            try {
                using (client) {
                    client.ReceiveTimeout = 5000;
                    using (var ns = client.GetStream()) {
                        ReadHeaders(ns);
                        release.WaitOne(15000);
                    }
                }
            } catch (Exception) { }
        }
        public void Stop() {
            stop = true;
            release.Set();
            try { listener.Stop(); } catch (Exception) { }
        }
    }

    static void PreviewChecks() {
        new Application();
        var idle = FakeState("idle", false, "", "", "");
        var imported = FakeState("imported", false, "B", "", "已导入本地配置：local.yaml（2 个策略组）。");
        var connected = FakeState("connected", true, "A", "", "已连接本机代理端口 127.0.0.1:17890。");
        var failed = FakeState("error", false, "", "本机端口 17890 已被占用，无法监听。请更换端口后重试。", "");
        var ui = new StandaloneUi(delegate(Dictionary<string,object> cmd) { return idle; }, false);
        ui.ApplyState(idle);
        ui.Get<Expander>("Advanced").IsExpanded=true;
        Draw(ui, "beta-idle", 940, 780);
        Check(ui.Get<Button>("Connect").IsEnabled == false);
        ui.ApplyState(imported);
        Draw(ui, "beta-imported", 940, 780);
        Check(ui.Get<Button>("Connect").IsEnabled == true);
        Check(ui.Get<Button>("Connect").ActualHeight == 36);
        Check(ui.Get<Button>("Import").ActualHeight == 36);
        Check(ui.Get<TextBox>("SourcePath").ActualHeight == 40);
        Check(ui.Get<TextBox>("Port").ActualHeight == 40);
        ui.ApplyState(connected);
        Check(ui.State.connected && ui.Get<Button>("Disconnect").IsEnabled);
        Check(ui.Get<ListBox>("Groups").Items.Count == 2);
        Draw(ui, "beta-connected", 940, 780);
        Draw(ui, "beta-connected-narrow", 520, 760);
        Check(ui.Get<ListBox>("Nodes").ActualHeight >= 90, "usable narrow node list");
        Check(ui.Get<ListBox>("Nodes").ActualWidth >= 150, "legible narrow node list");
        Draw(ui, "beta-connected-bottom", 520, 760);
        Check((ui.Get<ScrollViewer>("Viewport")).VerticalOffset > 0, "scroll narrow view");
        SelectGroup(ui, "自动组");
        Check(ui.Get<Button>("ApplyNode").IsEnabled == false);
        Check((string)ui.Get<Button>("ApplyNode").Content == "自动组只读");
        Check(ui.Get<TextBlock>("GroupHint").Text.Contains("只读"));
        ui.ApplyState(failed);
        Check(ui.Get<Border>("Banner").Visibility == Visibility.Visible);
        Check(ui.Get<TextBlock>("BannerText").Text.Contains("占用"));
        Draw(ui, "beta-error", 940, 780);
        int uiThread = Thread.CurrentThread.ManagedThreadId;
        int worker = uiThread;
        var nonblocking = new StandaloneUi(delegate(Dictionary<string,object> cmd) {
            worker = Thread.CurrentThread.ManagedThreadId;
            Thread.Sleep(80);
            return idle;
        }, false);
        nonblocking.RefreshState();
        Check(nonblocking.Busy, "pending call must return to dispatcher");
        Drain(nonblocking);
        Check(worker != uiThread && nonblocking.State == idle, "background pipeline");
        Console.WriteLine("WPF preview checks OK");
    }

    [STAThread]
    static void Main(string[] args) {
        root = args[0];
        bin = args.Length > 1 ? args[1] : Path.Combine(root, "RelayHarbor-1.2.1");
        string exe = Path.Combine(bin, "RelayHarbor.exe");
        try {
            var packaged = System.Reflection.Assembly.Load(File.ReadAllBytes(exe));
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
        Check(typeof(StandaloneUi).Assembly == packaged, "run packaged WPF assembly");
        PreviewChecks();

        string temp = Path.Combine(root, "rh-beta-ui-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(temp);
        var target = new TargetServer();
        var frontA = new ForwardServer("A", target.Port);
        var frontB = new ForwardServer("B", target.Port);
        var hanging = new HangingServer();
        int closedPort = FreePort();
        try {
            string yamlPath = Path.Combine(temp, "local.yaml");
            File.WriteAllText(yamlPath,
                "proxies:\r\n" +
                "- {name: A, type: http, server: 127.0.0.1, port: " + frontA.Port + "}\r\n" +
                "- {name: B, type: http, server: 127.0.0.1, port: " + frontB.Port + "}\r\n" +
                "- {name: C, type: http, server: 127.0.0.1, port: " + closedPort + "}\r\n" +
                "- {name: H, type: http, server: 127.0.0.1, port: " + hanging.Port + "}\r\n" +
                "proxy-groups:\r\n" +
                "- name: 手动组\r\n  type: select\r\n  proxies: [A, B, C, DIRECT]\r\n" +
                "- name: 自动组\r\n  type: url-test\r\n  url: http://127.0.0.1:" + target.Port + "/delay\r\n" +
                "  interval: 3600\r\n  lazy: true\r\n  proxies: [A, B]\r\n" +
                "- name: 慢速组\r\n  type: select\r\n  proxies: [H]\r\n" +
                "rules:\r\n- MATCH,手动组\r\n", new UTF8Encoding(false));
            string dataDir = Path.Combine(temp, "data");
            Environment.SetEnvironmentVariable("RH_STANDALONE_DATA", dataDir);
            StandaloneBridge.Root = bin;
            StandaloneBridge.Stop();

            var ui = new StandaloneUi(StandaloneBridge.Run, false);
            ui.Get<TextBox>("SourcePath").Text = yamlPath;
            Press(ui, "Import");
            Check(ui.State.error == "" && ui.State.status == "imported" && ui.State.source != null, "import");
            Check(ui.State.groups.Length == 3, "preview groups");
            ui.OpenSource(Path.Combine(temp, "invalid.yaml"));
            Check(!ui.Get<Button>("Connect").IsEnabled, "changed file must be imported before connecting");
            File.WriteAllText(ui.Get<TextBox>("SourcePath").Text, "proxies: [", new UTF8Encoding(false));
            Press(ui, "Import");
            Check(!String.IsNullOrEmpty(ui.State.error) && !ui.Get<Button>("Connect").IsEnabled, "reject bad import");
            ui.OpenSource(yamlPath);
            Press(ui, "Import");
            Check(ui.Get<Button>("Connect").IsEnabled, "valid re-import");
            int port = FreePort();
            ui.Get<TextBox>("Port").Text = port.ToString();
            Press(ui, "Connect");
            Check(ui.State.connected && ui.State.error == "", "connect: " + ui.State.error);
            Check(ui.State.address == "127.0.0.1:" + port, "address " + ui.State.address);
            Check(ui.State.coreVersion == "v1.19.35", "core version");
            Draw(ui, "beta-live-connected", 940, 780);

            var steps = new List<Dictionary<string,object>>();
            Action<string, string> verifyPath = delegate(string via, string id) {
                int before;
                lock (target.Records) before = target.Records.Count;
                var response = ProxyGet(port, target.Port, "/probe?id=" + id);
                Check(response.Status == 200, "probe status " + response.Status + " " + response.Head);
                Check(response.Body == "via=" + via, "probe body " + response.Body);
                bool seen = false;
                lock (target.Records) {
                    for (int i = before; i < target.Records.Count; i++)
                        if (target.Records[i] == "/probe?id=" + id + "|" + via) seen = true;
                }
                Check(seen, "target record for " + id + " via " + via);
                var step = new Dictionary<string,object>();
                step["id"] = id; step["requested_via"] = via; step["target_record"] = "via=" + via;
                step["response_body"] = response.Body;
                steps.Add(step);
            };
            Action<string, string> selectViaUi = delegate(string group, string node) {
                SelectGroup(ui, group);
                SelectNode(ui, node);
                if (ui.Get<Button>("ApplyNode").IsEnabled) Press(ui, "ApplyNode");
                StGroup found = null;
                foreach (var g in ui.State.groups) if (g.name == group) found = g;
                Check(found != null && found.now == node, "readback " + group + "=" + (found == null ? "null" : found.now));
            };

            SelectGroup(ui, "手动组");
            string now = ui.State.groups[0].now;
            Check(now == "A", "initial selection " + now);
            verifyPath("A", "1");
            steps[steps.Count - 1]["readback"] = now;

            selectViaUi("手动组", "B");
            verifyPath("B", "2");
            steps[steps.Count - 1]["readback"] = "B";
            Draw(ui, "beta-live-b", 940, 780);

            selectViaUi("手动组", "A");
            verifyPath("A", "3");
            steps[steps.Count - 1]["readback"] = "A";

            // Auto group is read-only in UI and in the backend.
            SelectGroup(ui, "自动组");
            Check(ui.Get<Button>("ApplyNode").IsEnabled == false &&
                  (string)ui.Get<Button>("ApplyNode").Content == "自动组只读", "auto group UI readonly");
            var autoCmd = Cmd("select", "group", "自动组");
            autoCmd["node"] = "B";
            ui.Execute(autoCmd);
            Drain(ui);
            Check(ui.State.error.Contains("只读"), "auto group backend error: " + ui.State.error);

            // Delay test through the UI: A/B ok, C refused by a closed port (Mihomo 503), start is non-blocking.
            SelectGroup(ui, "手动组");
            ui.Get<TextBox>("DelayUrl").Text = "http://127.0.0.1:" + target.Port + "/delay";
            var watch = Stopwatch.StartNew();
            Press(ui, "TestGroup");
            long startMs = watch.ElapsedMilliseconds;
            Check(startMs < 2000, "delay start blocked UI for " + startMs + " ms");
            Check(ui.State.error == "", "delay start error: " + ui.State.error);
            Check(ui.State.delayRun.active, "delay run active");
            Check(WaitFor(delegate() {
                ui.RefreshState();
                Drain(ui);
                return ui.State.delayRun != null && !ui.State.delayRun.active;
            }, 20000), "delay polling finished");
            var delayMap = new Dictionary<string, StDelay>();
            foreach (var d in ui.State.delays) delayMap[d.node] = d;
            Check(delayMap.ContainsKey("A") && delayMap["A"].state == "ok", "delay A");
            Check(delayMap.ContainsKey("B") && delayMap["B"].state == "ok", "delay B");
            Check(delayMap.ContainsKey("C"), "delay C present");
            Console.WriteLine("C closed port: {0} / {1}", delayMap["C"].state, delayMap["C"].text);
            Check(delayMap["C"].state == "error" && delayMap["C"].text == "内核返回 503", "delay C refused connection");
            long delayDoneMs = watch.ElapsedMilliseconds;

            // Cancel a hanging delay via the UI; UI must remain responsive.
            SelectGroup(ui, "慢速组");
            Press(ui, "TestGroup");
            Check(ui.State.delayRun.active, "hang delay active");
            Thread.Sleep(150);
            watch = Stopwatch.StartNew();
            Press(ui, "CancelTest");
            long cancelMs = watch.ElapsedMilliseconds;
            Check(cancelMs < 2000, "cancel blocked UI for " + cancelMs + " ms");
            Check(ui.State.delayRun.cancelled && !ui.State.delayRun.active, "cancelled state");

            // Rapid switching through the UI ends on the last choice.
            SelectGroup(ui, "手动组");
            string[] rapid = new string[]{"B","A","C","B","A","B"};
            foreach (var node in rapid) {
                SelectNode(ui, node);
                if (ui.Get<Button>("ApplyNode").IsEnabled) Press(ui, "ApplyNode");
                Check(ui.State.error == "", "rapid select error " + ui.State.error);
            }
            StGroup manualNow = null;
            foreach (var g in ui.State.groups) if (g.name == "手动组") manualNow = g;
            Check(manualNow != null && manualNow.now == "B", "rapid final selection");
            verifyPath("B", "rapid");
            steps[steps.Count - 1]["readback"] = "B";

            // Stop at B, restart the packaged entry, selection memory restores B.
            Press(ui, "Disconnect");
            Check(!ui.State.connected && ui.State.error == "", "disconnect");
            StandaloneBridge.Stop();
            var ui2 = new StandaloneUi(StandaloneBridge.Run, false);
            ui2.Get<TextBox>("SourcePath").Text = yamlPath;
            Press(ui2, "Import");
            Check(ui2.State.status == "imported", "restart import");
            ui2.Get<TextBox>("Port").Text = "";
            Press(ui2, "Connect");
            Check(ui2.State.connected && ui2.State.error == "", "restart connect: " + ui2.State.error);
            StGroup restored = null;
            foreach (var g in ui2.State.groups) if (g.name == "手动组") restored = g;
            Check(restored != null && restored.now == "B", "restart memory selected B");
            int port2 = ui2.State.port;
            var resp4 = ProxyGet(port2, target.Port, "/probe?id=4");
            Check(resp4.Body == "via=B", "restart request via B: " + resp4.Body);
            Draw(ui2, "beta-live-restored", 940, 780);
            Press(ui2, "Disconnect");
            Press(ui2, "Disconnect");
            Check(!ui2.State.connected && ui2.State.error == "", "repeated disconnect");
            Check(!IsListening(port2), "port not listening after disconnect");
            StandaloneBridge.Stop();

            var json = new Dictionary<string,object>();
            json["steps"] = steps;
            json["target_records"] = target.Records;
            json["front_a_requests"] = frontA.Requests;
            json["front_b_requests"] = frontB.Requests;
            json["delay_start_ms"] = startMs;
            json["delay_done_ms"] = delayDoneMs;
            json["delay_results"] = new Dictionary<string,object> {
                {"A", delayMap["A"].text}, {"B", delayMap["B"].text}, {"C", delayMap["C"].text}};
            json["cancel_return_ms"] = cancelMs;
            json["rapid_sequence"] = rapid;
            json["rapid_final"] = "B";
            json["restart_selected"] = "B";
            json["restart_request_via"] = "B";
            json["disconnect_repeated_clean"] = true;
            json["port_closed_after_disconnect"] = true;
            string evidence = Environment.GetEnvironmentVariable("RH_TEST_EVIDENCE");
            if (!String.IsNullOrEmpty(evidence)) {
                Directory.CreateDirectory(evidence);
                var js = new JavaScriptSerializer();
                File.WriteAllText(Path.Combine(evidence, "T05-A-ui.json"), js.Serialize(json), new UTF8Encoding(false));
            }
            Console.WriteLine("WPF packaged entry A->B->A, delay, cancel, restart OK");
        } finally {
            StandaloneBridge.Stop();
            target.Stop(); frontA.Stop(); frontB.Stop(); hanging.Stop();
            Environment.SetEnvironmentVariable("RH_STANDALONE_DATA", null);
            try { Directory.Delete(temp, true); } catch (Exception) { }
        }
    }
    static bool IsListening(int port) {
        try {
            using (var client = new TcpClient()) {
                var result = client.BeginConnect("127.0.0.1", port, null, null);
                bool ok = result.AsyncWaitHandle.WaitOne(400);
                if (!ok) return false;
                client.EndConnect(result);
                return true;
            }
        } catch (Exception) { return false; }
    }
}
