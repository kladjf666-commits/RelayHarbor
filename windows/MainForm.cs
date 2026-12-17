using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.IO.Pipes;
using System.Net;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Win32;

namespace RelayHarbor
{
    internal static class NativeMethods
    {
        public const int EM_SETCUEBANNER = 0x1501;

        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        public static extern IntPtr SendMessage(IntPtr hWnd, int msg, IntPtr wParam, string lParam);
    }

    internal class ToggleSwitch : Control
    {
        private bool _checked;

        public event EventHandler CheckedChanged;

        public bool Checked
        {
            get { return _checked; }
            set
            {
                if (_checked == value) return;
                _checked = value;
                Invalidate();
            }
        }

        public ToggleSwitch()
        {
            SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint |
                     ControlStyles.OptimizedDoubleBuffer | ControlStyles.Selectable, true);
            Size = new Size(48, 26);
            Cursor = Cursors.Hand;
        }

        protected override void OnClick(EventArgs e)
        {
            base.OnClick(e);
            if (!Enabled) return;
            _checked = !_checked;
            Invalidate();
            EventHandler handler = CheckedChanged;
            if (handler != null) handler(this, EventArgs.Empty);
        }

        protected override void OnKeyDown(KeyEventArgs e)
        {
            base.OnKeyDown(e);
            if (Enabled && (e.KeyCode == Keys.Space || e.KeyCode == Keys.Enter))
            {
                OnClick(EventArgs.Empty);
                e.Handled = true;
            }
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            Graphics g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.Clear(Parent != null ? Parent.BackColor : SystemColors.Control);

            int h = Height - 2;
            int w = Width - 2;
            if (h < 10 || w < h) return;

            Color trackColor;
            if (!Enabled)
            {
                trackColor = _checked ? Color.FromArgb(150, 195, 232) : Color.FromArgb(214, 214, 214);
            }
            else
            {
                trackColor = _checked ? Color.FromArgb(0, 120, 212) : Color.FromArgb(180, 180, 180);
            }

            using (GraphicsPath path = RoundedRect(new Rectangle(1, 1, w, h), h))
            using (SolidBrush brush = new SolidBrush(trackColor))
            {
                g.FillPath(brush, path);
            }

            int pad = 3;
            int knobSize = h - pad * 2;
            int knobX = _checked ? (1 + w - pad - knobSize) : (1 + pad);
            int knobY = 1 + pad;

            using (SolidBrush knobBrush = new SolidBrush(Enabled ? Color.White : Color.FromArgb(245, 245, 245)))
            {
                g.FillEllipse(knobBrush, knobX, knobY, knobSize, knobSize);
            }
        }

        private static GraphicsPath RoundedRect(Rectangle rect, int diameter)
        {
            GraphicsPath path = new GraphicsPath();
            path.AddArc(rect.X, rect.Y, diameter, diameter, 180, 90);
            path.AddArc(rect.Right - diameter, rect.Y, diameter, diameter, 270, 90);
            path.AddArc(rect.Right - diameter, rect.Bottom - diameter, diameter, diameter, 0, 90);
            path.AddArc(rect.X, rect.Bottom - diameter, diameter, diameter, 90, 90);
            path.CloseFigure();
            return path;
        }
    }

    internal static class MihomoClient
    {
        private const string GroupName = "住宅助手 · 规则出口";
        private const string RelayName = "住宅助手 · 中转";
        private static readonly UTF8Encoding Utf8NoBom = new UTF8Encoding(false);

        private static List<string> FindPipeNames()
        {
            List<string> result = new List<string>();
            HashSet<string> seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);

            // 1. Check active pipes matching verge-mihomo*
            try
            {
                string[] active = Directory.GetFiles(@"\\.\pipe\", "verge-mihomo*");
                Array.Sort(active, StringComparer.OrdinalIgnoreCase);
                foreach (string full in active)
                {
                    string name = full.StartsWith(@"\\.\pipe\", StringComparison.OrdinalIgnoreCase)
                        ? full.Substring(9)
                        : Path.GetFileName(full);
                    if (!string.IsNullOrEmpty(name) && seen.Add(name))
                    {
                        result.Add(name);
                    }
                }
            }
            catch { }

            // 2. Fallback to default name if enumeration failed
            if (seen.Add("verge-mihomo")) result.Add("verge-mihomo");
            return result;
        }

        private static Dictionary<string, object> Call(string path, string choice)
        {
            Exception lastErr = null;
            foreach (string pipeName in FindPipeNames())
            {
                try
                {
                    return CallPipe(pipeName, path, choice);
                }
                catch (Exception ex)
                {
                    lastErr = ex;
                }
            }
            throw lastErr ?? new IOException("No verge-mihomo pipe found");
        }

        private static Dictionary<string, object> CallPipe(string pipeName, string path, string choice)
        {
            using (NamedPipeClientStream pipe = new NamedPipeClientStream(".", pipeName, PipeDirection.InOut))
            {
                pipe.Connect(1000);
                string method = choice == null ? "GET" : "PUT";
                byte[] bodyBytes = choice == null ? null : Utf8NoBom.GetBytes(
                    new JavaScriptSerializer().Serialize(new Dictionary<string, object> { { "name", choice } }));

                StringBuilder req = new StringBuilder();
                req.Append(method).Append(' ').Append(path).Append(" HTTP/1.1\r\n");
                req.Append("Host: localhost\r\n");
                req.Append("Connection: close\r\n");
                if (bodyBytes != null)
                {
                    req.Append("Content-Type: application/json\r\n");
                    req.Append("Content-Length: ").Append(bodyBytes.Length).Append("\r\n");
                }
                req.Append("\r\n");

                byte[] headerBytes = Encoding.ASCII.GetBytes(req.ToString());
                pipe.Write(headerBytes, 0, headerBytes.Length);
                if (bodyBytes != null)
                {
                    pipe.Write(bodyBytes, 0, bodyBytes.Length);
                }
                pipe.Flush();

                byte[] raw;
                using (MemoryStream ms = new MemoryStream())
                {
                    byte[] buf = new byte[4096];
                    int read;
                    while ((read = pipe.Read(buf, 0, buf.Length)) > 0)
                    {
                        ms.Write(buf, 0, read);
                    }
                    raw = ms.ToArray();
                }

                int sep = IndexOfHeaderEnd(raw);
                if (sep < 0) throw new IOException("Invalid HTTP response");

                string headText = Encoding.ASCII.GetString(raw, 0, sep);
                string[] lines = headText.Split(new[] { "\r\n" }, StringSplitOptions.None);
                if (lines.Length == 0) throw new IOException("Empty HTTP status");

                string[] statusParts = lines[0].Split(' ');
                if (statusParts.Length < 2) throw new IOException("Malformed HTTP status");
                int statusCode = int.Parse(statusParts[1]);
                if (statusCode != 200 && statusCode != 204) throw new IOException("Unexpected status " + statusCode);

                if (choice != null || statusCode == 204) return null;

                bool chunked = false;
                for (int i = 1; i < lines.Length; i++)
                {
                    if (lines[i].StartsWith("Transfer-Encoding:", StringComparison.OrdinalIgnoreCase) &&
                        lines[i].IndexOf("chunked", StringComparison.OrdinalIgnoreCase) >= 0)
                    {
                        chunked = true;
                    }
                }

                int bodyStart = sep + 4;
                byte[] respBody;
                if (chunked)
                {
                    respBody = DecodeChunked(raw, bodyStart);
                }
                else
                {
                    respBody = new byte[raw.Length - bodyStart];
                    Buffer.BlockCopy(raw, bodyStart, respBody, 0, respBody.Length);
                }

                string json = Utf8NoBom.GetString(respBody);
                return new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(json);
            }
        }

        private static int IndexOfHeaderEnd(byte[] data)
        {
            for (int i = 0; i <= data.Length - 4; i++)
            {
                if (data[i] == 13 && data[i + 1] == 10 && data[i + 2] == 13 && data[i + 3] == 10)
                    return i;
            }
            return -1;
        }

        private static byte[] DecodeChunked(byte[] data, int offset)
        {
            using (MemoryStream ms = new MemoryStream())
            {
                int pos = offset;
                while (pos < data.Length)
                {
                    int lineEnd = -1;
                    for (int i = pos; i <= data.Length - 2; i++)
                    {
                        if (data[i] == 13 && data[i + 1] == 10) { lineEnd = i; break; }
                    }
                    if (lineEnd < 0) break;
                    string sizeText = Encoding.ASCII.GetString(data, pos, lineEnd - pos).Trim();
                    int semi = sizeText.IndexOf(';');
                    if (semi >= 0) sizeText = sizeText.Substring(0, semi);
                    int size = Convert.ToInt32(sizeText, 16);
                    pos = lineEnd + 2;
                    if (size == 0) break;
                    if (pos + size > data.Length) size = data.Length - pos;
                    ms.Write(data, pos, size);
                    pos += size + 2;
                }
                return ms.ToArray();
            }
        }

        public static string Select(string action)
        {
            try
            {
                string path = "/proxies/" + Uri.EscapeDataString(GroupName);
                Dictionary<string, object> data = Call(path, null);
                if (data == null || !data.ContainsKey("all") || !data.ContainsKey("now")) return "missing";

                ArrayList all = data["all"] as ArrayList;
                string now = data["now"] as string;
                if (all == null || all.Count != 2 || now == null) return "missing";

                string upstream = all[0] as string;
                string relay = all[1] as string;
                if (relay != RelayName || (now != upstream && now != relay)) return "missing";

                Dictionary<string, object> cfg = Call("/configs", null);
                string mode = cfg != null && cfg.ContainsKey("mode") ? (cfg["mode"] as string) : null;
                if (mode == null) return "mode";
                string lowerMode = mode.ToLowerInvariant();
                if (lowerMode != "rule" && lowerMode != "global") return "mode";

                if (lowerMode == "global")
                {
                    string gpath = "/proxies/GLOBAL";
                    Dictionary<string, object> gdata = Call(gpath, null);
                    ArrayList gall = gdata != null && gdata.ContainsKey("all") ? (gdata["all"] as ArrayList) : null;
                    string gnow = gdata != null && gdata.ContainsKey("now") ? (gdata["now"] as string) : null;
                    if (gall == null || gnow == null || !gall.Contains(GroupName) || !gall.Contains(upstream)) return "missing";

                    if (action == "on")
                    {
                        Call(path, relay);
                        Call(gpath, GroupName);
                        Dictionary<string, object> v1 = Call(path, null);
                        Dictionary<string, object> v2 = Call(gpath, null);
                        if (v1 == null || v2 == null ||
                            !string.Equals(v1["now"] as string, relay, StringComparison.Ordinal) ||
                            !string.Equals(v2["now"] as string, GroupName, StringComparison.Ordinal))
                            return "missing";
                        return "global_on";
                    }
                    if (action == "off")
                    {
                        Call(path, upstream);
                        if (gnow == GroupName || gnow == RelayName)
                        {
                            Call(gpath, upstream);
                        }
                        Dictionary<string, object> v1 = Call(path, null);
                        Dictionary<string, object> v2 = Call(gpath, null);
                        string v2now = v2 != null ? (v2["now"] as string) : null;
                        if (v1 == null || v2 == null ||
                            !string.Equals(v1["now"] as string, upstream, StringComparison.Ordinal) ||
                            v2now == GroupName || v2now == RelayName)
                            return "missing";
                        return "global_off";
                    }
                    return (now == relay && (gnow == GroupName || gnow == RelayName)) ? "global_on" : "global_off";
                }

                if (action == "on" || action == "off")
                {
                    string target = action == "on" ? relay : upstream;
                    Call(path, target);
                    Dictionary<string, object> verify = Call(path, null);
                    if (verify == null || !string.Equals(verify["now"] as string, target, StringComparison.Ordinal))
                        return "missing";
                    return action;
                }
                return now == relay ? "on" : "off";
            }
            catch
            {
                return "missing";
            }
        }
    }

    internal class MainForm : Form
    {
        private static readonly UTF8Encoding Utf8NoBom = new UTF8Encoding(false);
        private static readonly Regex HostRegex = new Regex(@"^[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*$", RegexOptions.Compiled);
        private static readonly Regex PortRegex = new Regex(@"^[0-9]{1,5}$", RegexOptions.Compiled);

        private readonly string _runtimeDir;
        private readonly string _filePath;
        private readonly string _policyPath;
        private readonly string _clashGeneratedPath;
        private readonly string _legacyNodePath;

        private enum BrowserKind { Chrome, Edge, Firefox }

        private ToggleSwitch _toggle;
        private Label _statusLabel;
        private ComboBox _kindCombo;
        private TextBox _hostBox;
        private TextBox _portBox;
        private TextBox _userBox;
        private TextBox _passBox;
        private Label _noteLabel;
        private Button _resetButton;
        private Button _saveButton;
        private ComboBox _policyCombo;
        private Label _explainLabel;
        private Button _chromeButton;
        private Button _edgeButton;
        private Button _firefoxButton;
        private Label _browserInfoLabel;
        private System.Windows.Forms.Timer _pollTimer;

        private Dictionary<string, object> _saved;
        private string _state = "missing";
        private bool _dirty;
        private bool _busy;
        private bool _suppressEdit;

        public MainForm()
        {
            string appData = Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData);
            _runtimeDir = Path.Combine(appData, "RelayHarbor", "browser-switch");
            _filePath = Path.Combine(_runtimeDir, "residential.json");
            _policyPath = Path.Combine(_runtimeDir, "browser-mode");
            string vergeDir = Path.Combine(appData, "io.github.clash-verge-rev.clash-verge-rev");
            _clashGeneratedPath = Path.Combine(vergeDir, "clash-verge.yaml");
            _legacyNodePath = Path.Combine(vergeDir, "oregon-private", "node.yaml");

            LoadSavedConfig();
            BuildUi();
            RestoreFields();
            ShowPolicy();
            SyncState("read");

            _pollTimer = new System.Windows.Forms.Timer();
            _pollTimer.Interval = 5000;
            _pollTimer.Tick += delegate
            {
                if (Visible && WindowState != FormWindowState.Minimized && !_busy)
                {
                    SyncState("read");
                }
            };
            _pollTimer.Start();
        }

        private void LoadSavedConfig()
        {
            JavaScriptSerializer serializer = new JavaScriptSerializer();
            try
            {
                if (File.Exists(_filePath))
                {
                    _saved = serializer.Deserialize<Dictionary<string, object>>(File.ReadAllText(_filePath, Utf8NoBom));
                    return;
                }
                if (File.Exists(_legacyNodePath))
                {
                    Dictionary<string, object> root = serializer.Deserialize<Dictionary<string, object>>(File.ReadAllText(_legacyNodePath, Utf8NoBom));
                    if (root != null && root.ContainsKey("proxies"))
                    {
                        ArrayList proxies = root["proxies"] as ArrayList;
                        if (proxies != null && proxies.Count > 0)
                        {
                            _saved = proxies[0] as Dictionary<string, object>;
                        }
                    }
                }
            }
            catch
            {
                _saved = null;
            }
        }

        private void BuildUi()
        {
            Text = "住宅 IP 助手";
            AutoScaleMode = AutoScaleMode.Dpi;
            AutoScaleDimensions = new SizeF(96F, 96F);
            Font = new Font("Microsoft YaHei UI", 9.5F, FontStyle.Regular);
            ClientSize = new Size(548, 680);
            FormBorderStyle = FormBorderStyle.FixedSingle;
            MaximizeBox = false;
            MinimizeBox = true;
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = Color.FromArgb(248, 249, 250);

            // Top: Residential IP switch
            Label titleLabel = MakeLabel("使用住宅 IP", 28, 22, 380, 30, 14F, FontStyle.Bold, Color.FromArgb(24, 24, 24));
            Controls.Add(titleLabel);

            _toggle = new ToggleSwitch();
            _toggle.Location = new Point(470, 24);
            _toggle.Size = new Size(50, 26);
            _toggle.AccessibleName = "使用住宅 IP";
            _toggle.CheckedChanged += delegate
            {
                SyncState(_toggle.Checked ? "on" : "off");
            };
            Controls.Add(_toggle);

            _statusLabel = MakeLabel("", 28, 56, 492, 24, 9.5F, FontStyle.Regular, Color.FromArgb(100, 100, 100));
            Controls.Add(_statusLabel);

            Controls.Add(MakeSeparator(28, 88, 492));

            // Middle: Proxy config form
            Controls.Add(MakeLabel("代理协议", 28, 108, 92, 26, 9.5F, FontStyle.Regular, Color.FromArgb(30, 30, 30)));
            _kindCombo = new ComboBox();
            _kindCombo.DropDownStyle = ComboBoxStyle.DropDownList;
            _kindCombo.Items.AddRange(new object[] { "HTTP", "HTTPS", "SOCKS5" });
            _kindCombo.Location = new Point(126, 104);
            _kindCombo.Size = new Size(394, 28);
            _kindCombo.SelectedIndexChanged += delegate { OnFieldEdited(_kindCombo); };
            Controls.Add(_kindCombo);

            _hostBox = AddFieldRow("服务器", 148, "住宅代理 IP 或域名", false);
            _portBox = AddFieldRow("端口", 190, "代理商提供的端口", false);
            _userBox = AddFieldRow("用户名", 232, "免认证时留空", false);
            _passBox = AddFieldRow("密码", 274, "免认证时留空", true);

            _noteLabel = MakeLabel("", 28, 314, 492, 22, 9F, FontStyle.Regular, Color.FromArgb(110, 110, 110));
            Controls.Add(_noteLabel);

            _resetButton = new Button();
            _resetButton.Text = "撤销修改";
            _resetButton.Location = new Point(284, 344);
            _resetButton.Size = new Size(112, 34);
            _resetButton.FlatStyle = FlatStyle.System;
            _resetButton.Click += delegate { RestoreFields(); };
            Controls.Add(_resetButton);

            _saveButton = new Button();
            _saveButton.Text = "保存配置";
            _saveButton.Location = new Point(406, 344);
            _saveButton.Size = new Size(114, 34);
            _saveButton.FlatStyle = FlatStyle.System;
            _saveButton.Click += delegate { SaveConfig(); };
            Controls.Add(_saveButton);
            AcceptButton = _saveButton;

            Controls.Add(MakeLabel("规则模式按分流走住宅；全局模式全部流量走住宅（仅支持 TCP）。", 28, 390, 492, 20, 8.5F, FontStyle.Regular, Color.FromArgb(115, 115, 115)));
            Controls.Add(MakeLabel("密码保存在当前用户的本地文件中。关闭窗口后，开关仍然有效。", 28, 412, 492, 20, 8.5F, FontStyle.Regular, Color.FromArgb(115, 115, 115)));

            // Bottom: Browser proxy section
            Controls.Add(MakeSeparator(28, 446, 492));

            Controls.Add(MakeLabel("浏览器代理", 28, 466, 170, 28, 12F, FontStyle.Bold, Color.FromArgb(24, 24, 24)));

            _policyCombo = new ComboBox();
            _policyCombo.DropDownStyle = ComboBoxStyle.DropDownList;
            _policyCombo.Items.AddRange(new object[] { "前置断网 → 自动直连", "前置断网 → 同步断网" });
            _policyCombo.Location = new Point(240, 464);
            _policyCombo.Size = new Size(280, 28);
            _policyCombo.AccessibleName = "浏览器断网策略";
            _policyCombo.SelectedIndexChanged += delegate
            {
                if (!_suppressEdit) OnPolicyChanged();
            };
            Controls.Add(_policyCombo);

            _explainLabel = MakeLabel("", 28, 502, 492, 22, 9F, FontStyle.Regular, Color.FromArgb(100, 100, 100));
            Controls.Add(_explainLabel);

            _chromeButton = new Button();
            _chromeButton.Text = "配置并启动 Chrome";
            _chromeButton.Location = new Point(28, 536);
            _chromeButton.Size = new Size(156, 38);
            _chromeButton.FlatStyle = FlatStyle.System;
            _chromeButton.Click += delegate { StartBrowser(BrowserKind.Chrome); };
            Controls.Add(_chromeButton);

            _edgeButton = new Button();
            _edgeButton.Text = "配置并启动 Edge";
            _edgeButton.Location = new Point(196, 536);
            _edgeButton.Size = new Size(156, 38);
            _edgeButton.FlatStyle = FlatStyle.System;
            _edgeButton.Click += delegate { StartBrowser(BrowserKind.Edge); };
            Controls.Add(_edgeButton);

            _firefoxButton = new Button();
            _firefoxButton.Text = "配置并启动 Firefox";
            _firefoxButton.Location = new Point(364, 536);
            _firefoxButton.Size = new Size(156, 38);
            _firefoxButton.FlatStyle = FlatStyle.System;
            _firefoxButton.Click += delegate { StartBrowser(BrowserKind.Firefox); };
            Controls.Add(_firefoxButton);

            _browserInfoLabel = MakeLabel("三款浏览器共用此策略。首次配置前请完全退出对应浏览器。", 28, 590, 492, 36, 8.5F, FontStyle.Regular, Color.FromArgb(110, 110, 110));
            Controls.Add(_browserInfoLabel);

            Controls.Add(MakeLabel("Chrome 和 Edge 每次从这里启动。Firefox 配置会写入当前用户的 user.js。", 28, 632, 492, 22, 8.5F, FontStyle.Regular, Color.FromArgb(115, 115, 115)));
        }

        private Label MakeLabel(string text, int x, int y, int w, int h, float size, FontStyle style, Color color)
        {
            Label lbl = new Label();
            lbl.Text = text;
            lbl.Location = new Point(x, y);
            lbl.Size = new Size(w, h);
            lbl.Font = new Font("Microsoft YaHei UI", size, style);
            lbl.ForeColor = color;
            return lbl;
        }

        private Control MakeSeparator(int x, int y, int w)
        {
            Panel line = new Panel();
            line.Location = new Point(x, y);
            line.Size = new Size(w, 1);
            line.BackColor = Color.FromArgb(218, 220, 224);
            return line;
        }

        private TextBox AddFieldRow(string title, int y, string hint, bool secure)
        {
            Controls.Add(MakeLabel(title, 28, y + 3, 92, 24, 9.5F, FontStyle.Regular, Color.FromArgb(30, 30, 30)));
            TextBox tb = new TextBox();
            tb.Location = new Point(126, y);
            tb.Size = new Size(394, 27);
            tb.AccessibleName = title;
            if (secure) tb.UseSystemPasswordChar = true;
            tb.HandleCreated += delegate
            {
                NativeMethods.SendMessage(tb.Handle, NativeMethods.EM_SETCUEBANNER, (IntPtr)1, hint);
            };
            tb.TextChanged += delegate { OnFieldEdited(tb); };
            Controls.Add(tb);
            return tb;
        }

        private void RenderState()
        {
            bool pending = true;
            try
            {
                if (File.Exists(_clashGeneratedPath))
                {
                    string yaml = File.ReadAllText(_clashGeneratedPath, Utf8NoBom);
                    pending = yaml.IndexOf("browser-strict", StringComparison.Ordinal) < 0;
                }
            }
            catch
            {
                pending = true;
            }

            bool isGlobal = _state == "global_on" || _state == "global_off";
            bool on = _state == "on" || _state == "global_on";
            bool ready = on || _state == "off" || _state == "global_off";
            _toggle.Checked = on;
            _toggle.Enabled = !_busy && ready && (on || (!_dirty && _saved != null));

            if (!ready)
            {
                _statusLabel.Text = _state == "mode"
                    ? "请在 Clash Verge 选择「规则」或「全局」模式"
                    : "请在 Clash Verge 重新加载订阅配置";
                _statusLabel.ForeColor = Color.FromArgb(196, 102, 0);
            }
            else if (pending)
            {
                _statusLabel.Text = on
                    ? "住宅已开启 · 请重载 Clash 配置以启用新版 DNS 和浏览器策略"
                    : "住宅已关闭 · 请重载 Clash 配置以启用新版 DNS 和浏览器策略";
                _statusLabel.ForeColor = Color.FromArgb(196, 102, 0);
            }
            else if (isGlobal)
            {
                _statusLabel.Text = on
                    ? "已开启（全局） · 全部流量 → Clash 节点 → 住宅 IP"
                    : "已关闭（全局） · 全部流量 → Clash 节点";
                _statusLabel.ForeColor = on
                    ? Color.FromArgb(0, 103, 192)
                    : Color.FromArgb(100, 100, 100);
            }
            else
            {
                _statusLabel.Text = on
                    ? "已开启（规则） · 代理规则 → Clash 节点 → 住宅 IP"
                    : "已关闭（规则） · 使用订阅原有节点";
                _statusLabel.ForeColor = on
                    ? Color.FromArgb(0, 103, 192)
                    : Color.FromArgb(100, 100, 100);
            }
        }

        private void SyncState(string action)
        {
            if (_busy)
            {
                if (action != "read")
                {
                    _toggle.Enabled = false;
                    System.Windows.Forms.Timer retry = new System.Windows.Forms.Timer();
                    retry.Interval = 200;
                    retry.Tick += delegate
                    {
                        retry.Stop();
                        retry.Dispose();
                        if (!IsDisposed) SyncState(action);
                    };
                    retry.Start();
                }
                return;
            }

            _busy = true;
            bool isChange = action != "read";
            if (isChange)
            {
                _toggle.Enabled = false;
                _statusLabel.Text = "正在切换 Clash 规则出口…";
            }

            ThreadPool.QueueUserWorkItem(delegate
            {
                string result = MihomoClient.Select(action);
                try
                {
                    if (!IsDisposed && IsHandleCreated)
                    {
                        BeginInvoke((MethodInvoker)delegate
                        {
                            _busy = false;
                            _state = result;
                            RenderState();
                            bool matched = (action == "on" && (result == "on" || result == "global_on")) ||
                                           (action == "off" && (result == "off" || result == "global_off"));
                            if (isChange && !matched)
                            {
                                _noteLabel.Text = "切换未完成，请检查 Clash 配置后重试。";
                                _noteLabel.ForeColor = Color.FromArgb(196, 43, 28);
                            }
                        });
                    }
                }
                catch
                {
                    // Form closed while background request was in flight.
                }
            });
        }

        private void OnFieldEdited(object sender)
        {
            if (_suppressEdit) return;
            _dirty = true;
            if (sender == _hostBox || sender == _portBox || sender == _kindCombo || sender == _userBox)
            {
                _suppressEdit = true;
                _passBox.Text = "";
                _suppressEdit = false;
            }
            _noteLabel.Text = "尚未保存。保存后对新连接生效。";
            _noteLabel.ForeColor = Color.FromArgb(196, 102, 0);
            RenderState();
        }

        private void RestoreFields()
        {
            _suppressEdit = true;
            try
            {
                string type = GetSavedString("type");
                string upper = string.IsNullOrEmpty(type) ? "HTTP" : type.ToUpperInvariant();
                int idx = _kindCombo.Items.IndexOf(upper);
                _kindCombo.SelectedIndex = idx >= 0 ? idx : 0;

                _hostBox.Text = GetSavedString("server");
                _portBox.Text = GetSavedString("port");
                _userBox.Text = GetSavedString("username");
                _passBox.Text = GetSavedString("password");
            }
            finally
            {
                _suppressEdit = false;
            }

            _dirty = false;
            _noteLabel.Text = _saved != null
                ? "已载入本机配置。更换服务器后请重新填写密码。"
                : "请先填写并保存住宅代理信息。";
            _noteLabel.ForeColor = Color.FromArgb(110, 110, 110);
            RenderState();
        }

        private string GetSavedString(string key)
        {
            if (_saved == null || !_saved.ContainsKey(key) || _saved[key] == null) return "";
            return Convert.ToString(_saved[key]);
        }

        private void SaveConfig()
        {
            string h = (_hostBox.Text ?? "").Trim();
            string u = _userBox.Text ?? "";
            string p = _passBox.Text ?? "";
            string type = (_kindCombo.SelectedItem as string ?? "HTTP").ToLowerInvariant();
            string portText = _portBox.Text ?? "";

            _noteLabel.ForeColor = Color.FromArgb(196, 43, 28);

            if (h.StartsWith("[") && h.EndsWith("]") && h.Length >= 2)
            {
                h = h.Substring(1, h.Length - 2);
            }

            IPAddress parsedIp;
            bool isIpv6 = IPAddress.TryParse(h, out parsedIp) && parsedIp.AddressFamily == AddressFamily.InterNetworkV6;
            if (h.Length == 0 || h.Length > 253 || (!HostRegex.IsMatch(h) && !isIpv6))
            {
                _noteLabel.Text = "请填写 IP 或域名，不要包含协议和端口。";
                return;
            }

            int n;
            if (!PortRegex.IsMatch(portText) || !int.TryParse(portText, out n) || n < 1 || n > 65535)
            {
                _noteLabel.Text = "端口应为 1 至 65535 的整数。";
                return;
            }

            if ((u.Length == 0) != (p.Length == 0))
            {
                _noteLabel.Text = "账号和密码请同时填写，免认证时两项都留空。";
                return;
            }

            bool badAuth = type == "socks5"
                ? (Utf8NoBom.GetByteCount(u) > 255 || Utf8NoBom.GetByteCount(p) > 255)
                : u.IndexOf(':') >= 0;
            if (badAuth)
            {
                _noteLabel.Text = "请检查账号格式或密码长度。";
                return;
            }

            Dictionary<string, object> obj = new Dictionary<string, object>
            {
                { "type", type },
                { "server", h },
                { "port", n },
                { "username", u },
                { "password", p }
            };

            try
            {
                string json = new JavaScriptSerializer().Serialize(obj);
                WriteFileAtomic(_filePath, Utf8NoBom.GetBytes(json), true);
            }
            catch (Exception ex)
            {
                MessageBox.Show(this, "保存配置失败：" + ex.Message, "住宅 IP 助手", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return;
            }

            _saved = obj;
            RestoreFields();
            _noteLabel.ForeColor = Color.FromArgb(16, 124, 16);
            _noteLabel.Text = "已保存到本机，开关状态保持不变。";
        }

        private void ShowPolicy()
        {
            string val = "";
            try
            {
                if (File.Exists(_policyPath)) val = File.ReadAllText(_policyPath, Utf8NoBom).Trim();
            }
            catch
            {
                val = "";
            }

            bool strict = val != "auto";
            _suppressEdit = true;
            _policyCombo.SelectedIndex = strict ? 1 : 0;
            _suppressEdit = false;

            _explainLabel.Text = strict
                ? "按 Clash 当前模式分流，前置或 Clash 失联时不回退直连。"
                : "按 Clash 当前模式分流，前置或 Clash 失联时自动改为直连。";
        }

        private void OnPolicyChanged()
        {
            string value = _policyCombo.SelectedIndex == 1 ? "strict" : "auto";
            try
            {
                WriteFileAtomic(_policyPath, Utf8NoBom.GetBytes(value), false);
                ShowPolicy();
                _browserInfoLabel.Text = "已保存。浏览器通过 18758 接入的旧连接将断开。";
            }
            catch (Exception ex)
            {
                MessageBox.Show(this, "保存策略失败：" + ex.Message, "住宅 IP 助手", MessageBoxButtons.OK, MessageBoxIcon.Error);
                ShowPolicy();
                _browserInfoLabel.Text = "保存失败";
            }
        }

        private string FindBrowserExecutable(BrowserKind kind)
        {
            string exeName;
            if (kind == BrowserKind.Firefox) exeName = "firefox.exe";
            else if (kind == BrowserKind.Edge) exeName = "msedge.exe";
            else exeName = "chrome.exe";

            string subKey = @"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\" + exeName;
            foreach (RegistryKey hive in new[] { Registry.CurrentUser, Registry.LocalMachine })
            {
                try
                {
                    using (RegistryKey key = hive.OpenSubKey(subKey))
                    {
                        if (key != null)
                        {
                            string p = key.GetValue(null) as string;
                            if (!string.IsNullOrEmpty(p))
                            {
                                p = p.Trim('"');
                                if (File.Exists(p)) return p;
                            }
                        }
                    }
                }
                catch { }
            }

            string pf = Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles);
            string pf86 = Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86);
            string localApp = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            string[] candidates;
            if (kind == BrowserKind.Firefox)
            {
                candidates = new[]
                {
                    Path.Combine(pf, "Mozilla Firefox", "firefox.exe"),
                    Path.Combine(pf86, "Mozilla Firefox", "firefox.exe"),
                    Path.Combine(localApp, "Mozilla Firefox", "firefox.exe")
                };
            }
            else if (kind == BrowserKind.Edge)
            {
                candidates = new[]
                {
                    Path.Combine(pf86, "Microsoft", "Edge", "Application", "msedge.exe"),
                    Path.Combine(pf, "Microsoft", "Edge", "Application", "msedge.exe"),
                    Path.Combine(localApp, "Microsoft", "Edge", "Application", "msedge.exe")
                };
            }
            else
            {
                candidates = new[]
                {
                    Path.Combine(pf, "Google", "Chrome", "Application", "chrome.exe"),
                    Path.Combine(pf86, "Google", "Chrome", "Application", "chrome.exe"),
                    Path.Combine(localApp, "Google", "Chrome", "Application", "chrome.exe")
                };
            }

            foreach (string c in candidates)
            {
                if (!string.IsNullOrEmpty(c) && File.Exists(c)) return c;
            }
            return null;
        }

        private string FindFirefoxProfile()
        {
            string appData = Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData);
            string baseDir = Path.Combine(appData, "Mozilla", "Firefox");
            string installsIni = Path.Combine(baseDir, "installs.ini");
            HashSet<string> found = new HashSet<string>(StringComparer.OrdinalIgnoreCase);

            try
            {
                if (File.Exists(installsIni))
                {
                    foreach (string rawLine in File.ReadAllLines(installsIni, Utf8NoBom))
                    {
                        string line = rawLine.Trim();
                        if (!line.StartsWith("Default=", StringComparison.Ordinal)) continue;
                        string rel = line.Substring(8).Replace('/', Path.DirectorySeparatorChar);
                        string full = Path.IsPathRooted(rel) ? rel : Path.Combine(baseDir, rel);
                        if (File.Exists(Path.Combine(full, "prefs.js"))) found.Add(full);
                    }
                }
            }
            catch { }

            if (found.Count == 1)
            {
                foreach (string only in found) return only;
            }

            using (FolderBrowserDialog dlg = new FolderBrowserDialog())
            {
                dlg.Description = "请选择 Firefox 当前配置目录（含 prefs.js，一般以 .default-release 结尾）。";
                string profilesDir = Path.Combine(baseDir, "Profiles");
                if (Directory.Exists(profilesDir)) dlg.SelectedPath = profilesDir;
                if (dlg.ShowDialog(this) != DialogResult.OK) return null;
                if (!File.Exists(Path.Combine(dlg.SelectedPath, "prefs.js"))) return null;
                return dlg.SelectedPath;
            }
        }

        private bool ConfigureFirefox(string profile)
        {
            string path = Path.Combine(profile, "user.js");
            string existing = "";
            try
            {
                if (File.Exists(path))
                {
                    FileAttributes attrs = File.GetAttributes(path);
                    if ((attrs & FileAttributes.ReparsePoint) != 0 || (attrs & FileAttributes.Directory) != 0)
                        return false;
                    existing = File.ReadAllText(path, Utf8NoBom);
                }

                const string begin = "// BEGIN ResidentialHelper managed proxy";
                const string end = "// END ResidentialHelper managed proxy";
                int start = existing.IndexOf(begin, StringComparison.Ordinal);
                int finish = existing.IndexOf(end, StringComparison.Ordinal);
                if (start >= 0)
                {
                    if (finish < start) return false;
                    existing = existing.Remove(start, (finish + end.Length) - start);
                }

                string prefs =
                    "user_pref(\"network.proxy.type\", 1);\n" +
                    "user_pref(\"network.proxy.http\", \"127.0.0.1\");\n" +
                    "user_pref(\"network.proxy.http_port\", 18758);\n" +
                    "user_pref(\"network.proxy.ssl\", \"127.0.0.1\");\n" +
                    "user_pref(\"network.proxy.ssl_port\", 18758);\n" +
                    "user_pref(\"network.proxy.no_proxies_on\", \"localhost, 127.0.0.1, ::1\");\n" +
                    "user_pref(\"network.proxy.failover_direct\", false);\n" +
                    "user_pref(\"network.dns.disablePrefetch\", true);\n" +
                    "user_pref(\"network.dns.disablePrefetchFromHTTPS\", true);\n" +
                    "user_pref(\"network.trr.mode\", 5);\n" +
                    "user_pref(\"media.peerconnection.ice.proxy_only\", true);\n";

                string trimmed = existing.Trim('\r', '\n');
                string output = (trimmed.Length > 0 ? trimmed + "\n" : "") + begin + "\n" + prefs + end + "\n";

                string bak = path + ".before-residential-helper";
                if (File.Exists(path) && !File.Exists(bak))
                {
                    File.Copy(path, bak, false);
                }
                WriteFileAtomic(path, Utf8NoBom.GetBytes(output), false);
                return true;
            }
            catch (Exception ex)
            {
                MessageBox.Show(this, "写入 Firefox 配置失败：" + ex.Message, "住宅 IP 助手", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return false;
            }
        }

        private void StartBrowser(BrowserKind kind)
        {
            string exe = FindBrowserExecutable(kind);
            if (exe == null)
            {
                _browserInfoLabel.Text = "未找到浏览器，请确认已安装。";
                return;
            }

            string procName;
            string browserLabel;
            if (kind == BrowserKind.Firefox) { procName = "firefox"; browserLabel = "Firefox"; }
            else if (kind == BrowserKind.Edge) { procName = "msedge"; browserLabel = "Edge"; }
            else { procName = "chrome"; browserLabel = "Chrome"; }

            if (GetSessionProcesses(procName).Count > 0)
            {
                DialogResult answer = MessageBox.Show(
                    this,
                    "检测到 " + browserLabel + " 仍在运行（可能包含系统托盘或后台进程）。\n是否立即关闭所有 " + browserLabel + " 进程并按代理配置启动？",
                    "住宅 IP 助手",
                    MessageBoxButtons.YesNo,
                    MessageBoxIcon.Question,
                    MessageBoxDefaultButton.Button1);
                if (answer != DialogResult.Yes)
                {
                    _browserInfoLabel.Text = "已取消。请先完全退出 " + browserLabel + " 后再启动。";
                    return;
                }
                _browserInfoLabel.Text = "正在关闭 " + browserLabel + " 进程…";
                _browserInfoLabel.Refresh();
                if (!TerminateBrowserProcesses(procName))
                {
                    _browserInfoLabel.Text = "未能完全关闭 " + browserLabel + "，请在任务管理器中结束后重试。";
                    return;
                }
            }

            string args;
            if (kind == BrowserKind.Firefox)
            {
                string profile = FindFirefoxProfile();
                if (string.IsNullOrEmpty(profile) || !ConfigureFirefox(profile))
                {
                    _browserInfoLabel.Text = "未写入 Firefox 配置，请检查目录和访问权限。";
                    return;
                }
                args = "-profile \"" + profile + "\"";
            }
            else
            {
                args = "--proxy-server=http://127.0.0.1:18758 " +
                       "--host-resolver-rules=\"MAP * ~NOTFOUND, EXCLUDE 127.0.0.1\" " +
                       "--force-webrtc-ip-handling-policy=disable_non_proxied_udp " +
                       "--restore-last-session";
            }

            try
            {
                ProcessStartInfo psi = new ProcessStartInfo(exe, args);
                psi.UseShellExecute = false;
                Process.Start(psi);
                if (kind == BrowserKind.Firefox)
                    _browserInfoLabel.Text = "Firefox 已配置。代理设置保存在所选的用户目录。";
                else if (kind == BrowserKind.Edge)
                    _browserInfoLabel.Text = "Edge 已按专用参数启动。完全退出后请从此处再次启动。";
                else
                    _browserInfoLabel.Text = "Chrome 已按专用参数启动。完全退出后请从此处再次启动。";
            }
            catch
            {
                _browserInfoLabel.Text = "启动失败，请检查应用权限。";
            }
        }

        private static List<Process> GetSessionProcesses(string procName)
        {
            int mySession = Process.GetCurrentProcess().SessionId;
            List<Process> list = new List<Process>();
            foreach (Process p in Process.GetProcessesByName(procName))
            {
                try
                {
                    if (p.SessionId == mySession && !p.HasExited)
                    {
                        list.Add(p);
                        continue;
                    }
                }
                catch { }
                p.Dispose();
            }
            return list;
        }

        private static bool TerminateBrowserProcesses(string procName)
        {
            List<Process> procs = GetSessionProcesses(procName);
            try
            {
                // First ask top-level windows to close gracefully so tabs/profile flush cleanly.
                foreach (Process p in procs)
                {
                    try
                    {
                        if (p.MainWindowHandle != IntPtr.Zero) p.CloseMainWindow();
                    }
                    catch { }
                }
            }
            finally
            {
                foreach (Process p in procs) p.Dispose();
            }

            Stopwatch sw = Stopwatch.StartNew();
            while (sw.ElapsedMilliseconds < 1200)
            {
                List<Process> remaining = GetSessionProcesses(procName);
                int count = remaining.Count;
                foreach (Process p in remaining) p.Dispose();
                if (count == 0) return true;
                Thread.Sleep(100);
            }

            // Force-kill any lingering background processes (e.g., Edge Startup Boost / Chrome background apps).
            procs = GetSessionProcesses(procName);
            try
            {
                foreach (Process p in procs)
                {
                    try { p.Kill(); } catch { }
                }
            }
            finally
            {
                foreach (Process p in procs) p.Dispose();
            }

            sw.Restart();
            while (sw.ElapsedMilliseconds < 3000)
            {
                List<Process> remaining = GetSessionProcesses(procName);
                int count = remaining.Count;
                foreach (Process p in remaining) p.Dispose();
                if (count == 0) return true;
                Thread.Sleep(100);
            }
            return false;
        }

        private static void WriteFileAtomic(string path, byte[] data, bool restrictAcl)
        {
            string dir = Path.GetDirectoryName(path);
            if (!string.IsNullOrEmpty(dir) && !Directory.Exists(dir))
            {
                Directory.CreateDirectory(dir);
            }

            string tmp = path + ".tmp." + Guid.NewGuid().ToString("N");
            File.WriteAllBytes(tmp, data);

            if (restrictAcl)
            {
                try
                {
                    WindowsIdentity identity = WindowsIdentity.GetCurrent();
                    if (identity != null && identity.User != null)
                    {
                        FileSecurity sec = new FileSecurity();
                        sec.SetAccessRuleProtection(true, false);
                        sec.AddAccessRule(new FileSystemAccessRule(
                            identity.User,
                            FileSystemRights.FullControl,
                            AccessControlType.Allow));
                        File.SetAccessControl(tmp, sec);
                    }
                }
                catch
                {
                    // Best-effort ACL tightening on non-NTFS volumes.
                }
            }

            if (File.Exists(path))
            {
                File.Replace(tmp, path, null, true);
            }
            else
            {
                File.Move(tmp, path);
            }
        }

        [STAThread]
        private static void Main()
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new MainForm());
        }
    }
}
