// Compiled with MainForm.cs only in the offline Windows tests. No browser is launched.
using System;
using System.IO;
using System.Collections.Generic;
using System.Windows.Forms;

namespace RelayHarbor
{
    internal static class WindowsTests
    {
        [STAThread]
        static int Main(string[] args)
        {
            try
            {
                MainForm.CheckFixture(args[0], args[1]);
                return 0;
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine(ex);
                return 1;
            }
        }
    }

    internal partial class MainForm
    {
        static void Check(bool ok, string message)
        {
            if (!ok) throw new Exception(message);
        }

        internal static void CheckFixture(string root, string scenario)
        {
            List<string> calls = new List<string>();
            using (MainForm form = new MainForm(root, delegate(string action) {
                calls.Add(action);
                if (action == "global") return "timeout";
                if (action == "off") return "browser_only";
                return "off";
            }))
            {
                Check(!form.Visible, "fixture must be hidden");
                foreach (Control child in form.Controls)
                    Check(form.ClientRectangle.Contains(child.Bounds), "control clipped");
                if (scenario == "save") form.CheckSave();
                else if (scenario == "queue") form.CheckQueue(calls);
                else form.CheckStatus(scenario);
            }
        }

        void CheckStatus(string scenario)
        {
            bool ready = scenario == "Ready";
            Check(ReadListener(_runtimeDir).ToString() == scenario, "listener " + scenario);
            _state = "browser_only";
            RenderState();
            Check(_independent.Checked && !_toggle.Checked && !CanSave(), "browser_only");
            Check(_policyLabel.Text.Contains("已申请"), "requested policy");
            Check(_explainLabel.Text.Contains(ready ? "已监听" :
                scenario == "Conflict" ? "被占用" : "未就绪"), "listener message");
            if (ready) Check(_explainLabel.Text.Contains("未确认当前窗口"), "unmanaged window");
            foreach (BrowserKind kind in Enum.GetValues(typeof(BrowserKind)))
                Check(CheckLaunch(kind, true) == ready, "protected gate " + kind);
            _state = "off";
            RenderState();
            if (ready) Check(_explainLabel.Text.Contains("等待住宅"), "no route");
            foreach (string mode in new[] { "off", "strict", "auto" })
            {
                File.WriteAllText(_policyPath, mode, Utf8NoBom);
                Check(CheckLaunch(BrowserKind.Firefox, false), "ordinary Firefox");
                Check(_policyLabel.Text.Contains("独立关闭"), "off policy");
                Check(CheckLaunch(BrowserKind.Edge, false) == ready, "ordinary Edge");
                Check(CheckLaunch(BrowserKind.Chrome, false) == ready, "ordinary Chrome");
            }
            foreach (string mode in new[] { "home-auto", "home-strict", "strict-clash" })
            {
                File.WriteAllText(_policyPath, mode, Utf8NoBom);
                Check(!CheckLaunch(BrowserKind.Firefox, false), "changed policy");
                Check(CheckLaunch(BrowserKind.Firefox, true) == ready, "strict compatible");
            }
            File.WriteAllBytes(_policyPath, new byte[] {0xff,0xfe,111,0,102,0,102,0});
            Check(!CheckLaunch(BrowserKind.Firefox, false), "non-UTF8 refused");
            File.WriteAllText(_policyPath, "broken", Utf8NoBom);
            foreach (BrowserKind kind in Enum.GetValues(typeof(BrowserKind)))
                Check(!CheckLaunch(kind, false), "broken policy " + kind);
            Check(!_knownPolicy && _explainLabel.Text.Contains("无效"), "policy message");
            Check(_policyLabel.Text.Contains("阻止启动"), "invalid policy");
            File.Delete(_policyPath);
            Check(!CheckLaunch(BrowserKind.Firefox, false), "missing policy");
        }

        void CheckSave()
        {
            _hostBox.Text = "new.invalid";
            string original = File.ReadAllText(_filePath);
            File.WriteAllText(_policyPath, "off", Utf8NoBom);
            ShowPolicy();
            foreach (string state in new[] {"on","global_on","pending","bypass","browser_only","legacy"})
            {
                _state = state;
                SaveConfig();
                Check(File.ReadAllText(_filePath) == original && !CanSave(), "active " + state);
            }
            _state = "off";
            _busy = true;
            SaveConfig();
            Check(File.ReadAllText(_filePath) == original, "busy save");
            _busy = false;
            using (FileStream guard = new FileStream(Path.Combine(_runtimeDir, "residential.lock"),
                FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.ReadWrite))
            {
                guard.Lock(0, 1);
                SaveConfig();
                Check(File.ReadAllText(_filePath) == original, "concurrent controller");
            }
            File.WriteAllText(_policyPath, "strict-clash", Utf8NoBom);
            SaveConfig();
            Check(File.ReadAllText(_filePath) == original, "changed browser policy");
            File.WriteAllText(_policyPath, "off", Utf8NoBom);
            using (File.Open(_filePath, FileMode.Open, FileAccess.Read, FileShare.Read))
                SaveConfig();
            Check(_noteLabel.Text.Contains("失败") && File.ReadAllText(_filePath) == original &&
                _dirty && Directory.GetFiles(_runtimeDir, "*.tmp.*").Length == 0, "preserve after write failure");
            File.Delete(_filePath);
            SaveConfig();
            Check(File.ReadAllText(_filePath).Contains("new.invalid") && !_dirty, "save when off");
            Check(File.GetAccessControl(_filePath).AreAccessRulesProtected, "protected ACL");
            _hostBox.Text = "replacement.invalid";
            SaveConfig();
            Check(File.ReadAllText(_filePath).Contains("replacement.invalid"), "atomic replace");
            Check(File.GetAccessControl(_filePath).AreAccessRulesProtected, "retain protected ACL");
            _independent.Checked = true;
            OnPolicyChanged();
            Check(File.ReadAllText(_policyPath) == "strict-clash" &&
                _browserInfoLabel.Text.Contains("申请"), "policy write");
        }

        void CheckQueue(List<string> calls)
        {
            // Let the real background callback run, without showing a window.
            IntPtr handle = Handle;
            SyncState("read");
            SyncState("rule");
            SyncState("off");
            SyncState("global");
            SyncState("read");
            File.WriteAllText(_policyPath, "off", Utf8NoBom);
            WaitForSync();
            Check(String.Join(",", calls) == "read,global,read", "coalesced choices and timeout read");
            Check(_state == "off" && !_independent.Checked && _noteLabel.Text.Contains("超时"), "timeout status");
            SyncState("off");
            WaitForSync();
            Check(_state == "browser_only" && _noteLabel.Text == "" && !_toggle.Checked, "off success");
            FinishSync("read", "mode", false);
            Check(_statusLabel.Text.Contains("规则模式"), "mode guidance");
            string front = new string('组',120);
            FinishSync("read", "global_on|" + front, false);
            Check(_statusTip.GetToolTip(_statusLabel).EndsWith(front), "full tooltip");
        }

        void WaitForSync()
        {
            using (ApplicationContext context = new ApplicationContext())
            using (Timer timer = new Timer())
            {
                timer.Interval = 25;
                timer.Tick += delegate { if (!_busy) context.ExitThread(); };
                timer.Start();
                Application.Run(context);
            }
        }
    }
}
