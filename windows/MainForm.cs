using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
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

    internal class MainForm : Form
    {
        private static readonly UTF8Encoding Utf8NoBom = new UTF8Encoding(false);
        private static readonly Regex HostRegex = new Regex(@"^[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*$", RegexOptions.Compiled);
        private static readonly Regex PortRegex = new Regex(@"^[0-9]{1,5}$", RegexOptions.Compiled);

        private readonly string _runtimeDir;
        private readonly string _filePath;
        private readonly string _policyPath;
        private readonly string _legacyNodePath;

        private enum BrowserKind { Chrome, Edge, Firefox }

        private ToggleSwitch _toggle;
        private Label _statusLabel;
        private ComboBox _routeCombo;
        private string _front = "";
        private ComboBox _kindCombo;
        private TextBox _hostBox;
        private TextBox _portBox;
        private TextBox _userBox;
        private TextBox _passBox;
        private Label _noteLabel;
        private Button _resetButton;
        private Button _saveButton;
        private ToggleSwitch _independent;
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
            _legacyNodePath = Path.Combine(vergeDir, "oregon-private", "node.yaml");

            LoadSavedConfig();
            BuildUi();
            RestoreFields();
            ShowPolicy();
            Shown += delegate { SyncState("read"); };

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
            Icon = System.Drawing.Icon.ExtractAssociatedIcon(Application.ExecutablePath);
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
            Label titleLabel = MakeLabel("使用住宅 IP", 28, 22, 185, 30, 14F, FontStyle.Bold, Color.FromArgb(24, 24, 24));
            Controls.Add(titleLabel);

            _routeCombo = new ComboBox();
            _routeCombo.DropDownStyle = ComboBoxStyle.DropDownList;
            _routeCombo.AccessibleName = "住宅出口分流方式";
            _routeCombo.Items.AddRange(new object[] { "遵循 Clash 规则", "全局代理" });
            _routeCombo.Location = new Point(248, 24);
            _routeCombo.Size = new Size(200, 28);
            _routeCombo.SelectedIndex = 0;
            _routeCombo.SelectedIndexChanged += delegate
            {
                if (!_suppressEdit && _toggle != null && _toggle.Checked)
                    SyncState(_routeCombo.SelectedIndex == 1 ? "global" : "rule");
            };
            Controls.Add(_routeCombo);

            _toggle = new ToggleSwitch();
            _toggle.Location = new Point(470, 24);
            _toggle.Size = new Size(50, 26);
            _toggle.AccessibleName = "使用住宅 IP";
            _toggle.CheckedChanged += delegate
            {
                SyncState(_toggle.Checked ? (_routeCombo.SelectedIndex == 1 ? "global" : "rule") : "off");
            };
            Controls.Add(_toggle);

            _statusLabel = MakeLabel("", 28, 56, 492, 24, 9.5F, FontStyle.Regular, Color.FromArgb(100, 100, 100));
            _statusLabel.AutoEllipsis = true;
            _statusLabel.UseMnemonic = false;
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

            Controls.Add(MakeLabel("在 Clash 选节点，开启后保持规则模式。在此切换分流，住宅仅支持 TCP。", 28, 390, 492, 20, 8.5F, FontStyle.Regular, Color.FromArgb(115, 115, 115)));
            Controls.Add(MakeLabel("切换订阅后后台会重新适配，确认状态前请暂停敏感访问。", 28, 412, 492, 20, 8.5F, FontStyle.Regular, Color.FromArgb(115, 115, 115)));

            // Bottom: Browser proxy section
            Controls.Add(MakeSeparator(28, 446, 492));

            Controls.Add(MakeLabel("浏览器独立代理", 28, 463, 148, 28, 12F, FontStyle.Bold, Color.FromArgb(24, 24, 24)));
            _independent = new ToggleSwitch();
            _independent.Location = new Point(175, 464);
            _independent.Size = new Size(50, 26);
            _independent.AccessibleName = "浏览器独立代理";
            _independent.CheckedChanged += delegate { OnPolicyChanged(); };
            Controls.Add(_independent);

            Controls.Add(MakeLabel("仅住宅出口 · 失败即断网", 248, 464, 274, 28, 10F, FontStyle.Bold, Color.FromArgb(0, 103, 192)));

            _explainLabel = MakeLabel("", 28, 502, 492, 22, 9F, FontStyle.Regular, Color.FromArgb(100, 100, 100));
            Controls.Add(_explainLabel);

            _chromeButton = new Button();
            _chromeButton.Text = "正常启动 Chrome";
            _chromeButton.Location = new Point(28, 536);
            _chromeButton.Size = new Size(156, 38);
            _chromeButton.FlatStyle = FlatStyle.System;
            _chromeButton.Click += delegate { StartBrowser(BrowserKind.Chrome); };
            Controls.Add(_chromeButton);

            _edgeButton = new Button();
            _edgeButton.Text = "正常启动 Edge";
            _edgeButton.Location = new Point(196, 536);
            _edgeButton.Size = new Size(156, 38);
            _edgeButton.FlatStyle = FlatStyle.System;
            _edgeButton.Click += delegate { StartBrowser(BrowserKind.Edge); };
            Controls.Add(_edgeButton);

            _firefoxButton = new Button();
            _firefoxButton.Text = "正常启动 Firefox";
            _firefoxButton.Location = new Point(364, 536);
            _firefoxButton.Size = new Size(156, 38);
            _firefoxButton.FlatStyle = FlatStyle.System;
            _firefoxButton.Click += delegate { StartBrowser(BrowserKind.Firefox); };
            Controls.Add(_firefoxButton);

            _browserInfoLabel = MakeLabel("首次接入请完全退出浏览器，从这里启动。之后直接切开关，无需重启。", 28, 590, 492, 36, 8.5F, FontStyle.Regular, Color.FromArgb(110, 110, 110));
            Controls.Add(_browserInfoLabel);

            Controls.Add(MakeLabel("保持 Clash 规则模式。独立开关只管已接入的浏览器，不改变其他应用。", 28, 632, 492, 22, 8.5F, FontStyle.Regular, Color.FromArgb(115, 115, 115)));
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
            bool applied = _state == "on" || _state == "global_on";
            bool pending = _state == "pending" || _state == "bypass";
            bool ready = applied || _state == "off" || _state == "browser_only";
            _toggle.Checked = applied || pending;
            _toggle.Enabled = !_busy && (applied || pending || (ready && !_dirty && _saved != null));
            _routeCombo.Enabled = !_busy && ready && !_dirty;
            if (applied)
            {
                _suppressEdit = true;
                _routeCombo.SelectedIndex = _state == "global_on" ? 1 : 0;
                _suppressEdit = false;
            }
            switch (_state)
            {
                case "on": _statusLabel.Text = "已启用规则分流 · 各代理策略沿用原节点，直连和拦截不变"; break;
                case "global_on": _statusLabel.Text = "已启用全局代理 · 前置为 " + _front; break;
                case "browser_only": _statusLabel.Text = "已关闭 · 其他应用按原规则联网，仅浏览器使用住宅出口"; break;
                case "off": _statusLabel.Text = "已关闭 · 使用 Clash 原有模式和节点"; break;
                case "pending": _statusLabel.Text = "住宅未生效 · 正在等待订阅适配，可关闭开关取消"; break;
                case "bypass": _statusLabel.Text = "住宅未生效 · 请将 Clash 切回规则模式"; break;
                case "mode": _statusLabel.Text = "请先在 Clash 选择规则或全局模式"; break;
                case "legacy": _statusLabel.Text = "检测到旧版住宅出口，请重载 Clash 本地配置"; break;
                case "unsupported": _statusLabel.Text = "无法识别订阅目标，请检查记忆选择和住宅配置"; break;
                case "stale": _statusLabel.Text = "订阅正在更新，请稍后重试"; break;
                default: _statusLabel.Text = "请检查 Clash 配置和安装的 Python 控制模块"; break;
            }
            UpdateBrowserStatus();
            _statusLabel.ForeColor = !ready ? Color.FromArgb(196, 102, 0)
                : applied ? Color.FromArgb(0, 103, 192) : Color.FromArgb(100, 100, 100);
        }

        // Use the same local controller as the macOS UI.
        private string SelectExit(string action)
        {
            try
            {
                string python = File.ReadAllText(Path.Combine(_runtimeDir, "python.path"), Utf8NoBom).Trim();
                string control = Path.Combine(_runtimeDir, "control.py");
                if (!Path.IsPathRooted(python) || !File.Exists(python)) return "missing";
                ProcessStartInfo info = new ProcessStartInfo(python, "-I \"" + control + "\" " + action);
                info.UseShellExecute = false;
                info.CreateNoWindow = true;
                info.RedirectStandardOutput = true;
                info.StandardOutputEncoding = Encoding.UTF8;
                using (Process child = Process.Start(info))
                {
                    if (!child.WaitForExit(8000))
                    {
                        child.Kill();
                        return "missing";
                    }
                    return child.ExitCode == 0 ? child.StandardOutput.ReadToEnd().Trim() : "missing";
                }
            }
            catch { return "missing"; }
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
                _routeCombo.Enabled = false;
                _statusLabel.Text = "正在切换 Clash 出口…";
            }

            ThreadPool.QueueUserWorkItem(delegate
            {
                string result = SelectExit(action);
                try
                {
                    if (!IsDisposed && IsHandleCreated)
                    {
                        BeginInvoke((MethodInvoker)delegate
                        {
                            _busy = false;
                            string[] fields = result.Split(new char[] { '|' }, 2);
                            _state = fields[0];
                            _front = fields.Length == 2 ? fields[1] : "";
                            RenderState();
                            bool matched = (action == "rule" && _state == "on") ||
                                           (action == "global" && _state == "global_on") ||
                                           (action == "off" && (_state == "off" || _state == "browser_only" || _state == "mode"));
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
            _noteLabel.Text = "尚未保存。开启中修改配置，请保存后重新开启。";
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
            _noteLabel.Text = "已保存。若正在使用旧出口，请关闭两个开关后按需重开。";
        }

        private void UpdateBrowserStatus()
        {
            if (_independent == null || _explainLabel == null) return;
            bool blocked = _independent.Checked && _state != "global_on" && _state != "on" && _state != "browser_only";
            _explainLabel.Text = !_independent.Checked ? "已关闭 · 已接入的浏览器按 Clash 当前规则联网，可能直连。"
                : blocked ? "暂时阻断 · 等待住宅入口就绪，请保持 Clash 规则模式。"
                : "已接入的浏览器单独走住宅出口，核验失败即断网。";
            _explainLabel.ForeColor = blocked ? Color.FromArgb(181, 71, 0) : Color.FromArgb(95, 95, 95);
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

            bool enabled = val == "home-auto" || val == "home-strict" || val == "strict-clash";
            _independent.Checked = enabled;
            UpdateBrowserStatus();
            string verb = enabled ? "独立启动 " : "正常启动 ";
            _chromeButton.Text = "接入 Chrome";
            _edgeButton.Text = "接入 Edge";
            _firefoxButton.Text = verb + "Firefox";
        }

        private void OnPolicyChanged()
        {
            if (_suppressEdit) return;
            bool enabled = _independent.Checked;
            if (enabled && (_saved == null || _dirty))
            {
                ShowPolicy();
                _browserInfoLabel.Text = "请先填写并保存住宅代理。";
                return;
            }
            try
            {
                string value = enabled ? "strict-clash" : "off";
                WriteFileAtomic(_policyPath, Utf8NoBom.GetBytes(value), false);
                ShowPolicy();
                _browserInfoLabel.Text = enabled
                    ? "已开启。已接入的窗口无需重启，刷新网页即可。普通快捷方式启动的窗口不受保护。"
                    : "已关闭。已接入的窗口交回 Clash，刷新网页即可。重新开启无需重启。";
                if (!enabled && Process.GetProcessesByName("firefox").Length == 0 && !ConfigureFirefox(null))
                    _browserInfoLabel.Text = "已关闭。请完全退出 Firefox，再点击正常启动以恢复原配置。";
            }
            catch (Exception ex)
            {
                MessageBox.Show(this, "保存策略失败：" + ex.Message, "住宅 IP 助手", MessageBoxButtons.OK, MessageBoxIcon.Error);
                ShowPolicy();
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
            try
            {
                string python = File.ReadAllText(Path.Combine(_runtimeDir, "python.path"), Utf8NoBom).Trim();
                string script = Path.Combine(_runtimeDir, "firefox_prefs.py");
                string action = profile == null ? "restore" :
                    (_independent.Checked ? "on" : "off") + " \"" + profile.TrimEnd('\\') + "\"";
                ProcessStartInfo info = new ProcessStartInfo(python, "-I \"" + script + "\" " + action);
                info.UseShellExecute = false;
                info.CreateNoWindow = true;
                using (Process child = Process.Start(info))
                {
                    return child.WaitForExit(6000) && child.ExitCode == 0;
                }
            }
            catch { return false; }
        }

        private void StartBrowser(BrowserKind kind)
        {
            ShowPolicy();
            bool independent = _independent.Checked;
            if (independent && (_saved == null || _dirty))
            {
                _browserInfoLabel.Text = "请先保存住宅代理配置。";
                return;
            }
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

            List<Process> runningBrowsers = GetSessionProcesses(procName);
            foreach (Process process in runningBrowsers) process.Dispose();
            if (runningBrowsers.Count > 0)
            {
                DialogResult answer = MessageBox.Show(
                    this,
                    "检测到 " + browserLabel + " 仍在运行（可能包含系统托盘或后台进程）。\n是否立即关闭所有 " + browserLabel + " 进程并按当前设置启动？请先保存工作。",
                    "住宅 IP 助手",
                    MessageBoxButtons.YesNo,
                    MessageBoxIcon.Question,
                    MessageBoxDefaultButton.Button2);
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

            string args = "";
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
                args = "--disable-quic --proxy-server=http://127.0.0.1:18758 " +
                       "--host-resolver-rules=\"MAP * ~NOTFOUND, EXCLUDE 127.0.0.1\" " +
                       "--force-webrtc-ip-handling-policy=disable_non_proxied_udp " +
                       "--restore-last-session";
            }

            try
            {
                ProcessStartInfo psi = new ProcessStartInfo(exe, args);
                psi.UseShellExecute = false;
                Process.Start(psi);
                if (!independent && kind == BrowserKind.Firefox)
                    _browserInfoLabel.Text = browserLabel + " 已按原有设置启动，断网策略不生效。";
                else if (kind == BrowserKind.Firefox)
                    _browserInfoLabel.Text = "Firefox 已接入，之后可直接切开关。";
                else
                    _browserInfoLabel.Text = browserLabel + " 已接入。切换开关无需重启。完全退出后请从助手再次启动。";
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
