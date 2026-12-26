using System;
using System.Collections.Generic;
using System.Collections.Concurrent;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Threading;
using System.Web.Script.Serialization;
using System.Windows.Interop;
using System.Text.RegularExpressions;
using Microsoft.Win32;
using RelayHarbor.V2;
using Forms=System.Windows.Forms;

[assembly: AssemblyTitle("RelayHarbor")]
[assembly: AssemblyProduct("RelayHarbor")]
[assembly: AssemblyVersion("1.2.4.0")]
[assembly: AssemblyFileVersion("1.2.4.0")]
[assembly: AssemblyInformationalVersion("1.2.4")]

namespace RelayHarbor.Standalone {
 public sealed class StSource {
    public string path, name, sha256;
    public long size;
    public string id, kind, display, localPath;
 }
 public sealed class StGroup {
    public string name, type, typeLabel, now;
    public bool readOnly;
    public string[] members;
 }
 public sealed class StDelay {
    public string node, state, text;
    public int ms;
 }
 public sealed class StDelayRun {
    public int id, total, done;
    public bool active, cancelled, speed, quiet;
 }
 public sealed class StUsage {
    public bool known, remainingKnown;
    public long upload, download, used, total, remaining, expire;
    public string expireText;
 }
 public sealed class StSub {
    public string id, name, kind, display, updatedAt, lastAttemptAt, refreshStatus, refreshError, usageText;
    public bool active, pending;
    public StUsage usage;
 }
 public sealed class StTrafficRealtime {
    public bool known;
    public double up, down, upTotal, downTotal;
 }
 public sealed class StTrafficSession {
    public bool known;
    public long upload, download, total;
 }
 public sealed class StTraffic {
    public StTrafficRealtime realtime;
    public StTrafficSession session;
 }
 public sealed class StSysProxy {
    public bool adapterAvailable, applied, confirmRequired, repairRequired, external, recordPresent;
    public string takeover, status, existing, message, error, originalSummary, plannedAddress;
 }
 public sealed class StResProfile {
    public string id, name, type, server, username, engine;
    public string ProtocolLabel {get{return (type??"").ToUpperInvariant();}}
    public string Address {get{return server+"  ·  "+port;}}
    public string Title {get{return String.IsNullOrEmpty(name)?Address:name;}}
    public string Detail {get{return (String.IsNullOrEmpty(name)?"":Address+"   /   ")+ProtocolLabel+" · "+(engine=="xray"?"Xray":"Mihomo");}}
    public int port;
    public bool hasPassword;
 }
 public sealed class StResApp {
    public string path, name, policy, policyLabel, adapter, directory;
    public bool missing, firefoxBound;
 }
 public sealed class StResidential {
    public bool configured, enabled, loaded, pausedNormalMode, xrayAvailable;
    public string status, mode, modeLabel, front, message, error;
    public StResProfile profile;
    public StResProfile[] profiles;
    public StResApp[] apps;
 }
 public sealed class StFirefox {
    public bool bound, verified, blocked, profileMissing, profileModified;
    public int port, rejected;
    public string status, statusLabel, directory, directoryName, profilePath;
    public string message, error, lastVerified, cleanupError;
 }
 public sealed class StCleanup {
    public string status, message;
 }
 public sealed class StMigrationNote {
    public string code, message, name;
 }
 public sealed class StMigrationRes {
    public bool enabled;
    public string mode;
 }
 public sealed class StMigrationFirefox {
    public bool bound, profileLockPresent;
    public string directory, directoryName, restore;
    public int port;
 }
 public sealed class StMigrationTarget {
    public StResProfile profile;
    public StMigrationRes residential;
    public string normal_mode;
    public StResApp[] apps;
    public int apps_count;
    public StMigrationFirefox firefox;
 }
 public sealed class StLegacyDeny {
    public bool @checked, detected;
    public string note;
    public string[] files;
 }
 public sealed class StMigrationMarker {
    public string status, plan_id, error;
    public bool files_match;
 }
 public sealed class StMigration {
    public bool ok, available, already_migrated, can_apply, can_rollback;
    public string status, plan_id;
    public string[] blockers;
    public StMigrationNote[] warnings;
    public StMigrationTarget target;
    public StLegacyDeny legacy_deny;
    public StMigrationMarker marker;
 }
 public sealed class StRecoveryHost {
    public int pid, port;
    public string instanceId, directoryName;
 }
 public sealed class StRecoveryJournal {
    public int version;
    public string phase, operation, updatedAt, error;
    public StRecoveryHost host;
 }
 public sealed class StRecoveryLast {
    public bool network_restored, recovery_complete, protection_preserved;
    public string mode, message, warning;
 }
 public sealed class StRecovery {
    public bool required, journalPresent, proxyRepairRequired, mutationBlocked;
    public string journalError, proxyRecordError, notice;
    public StRecoveryJournal journal;
    public StRecoveryLast last;
    public string[] options;
 }
 public sealed class AtlasFlow {
    public string kind, node;
    public int count;
 }
 public sealed class AtlasData {
    public string snapshot, homeFront, homeRevision;
    public StDelay homeDelay;
    public string revision;
    public string[] nodes, ruleTargets;
    public AtlasFlow[] flows;
 }
 public sealed class StProbe {
    public string homeTarget, route, ipSource;
    public double[] coords;
    public bool residential, queued;
    public string status, address, version, location, organization, timezone, at;
    public int http, ms;
 }
 public sealed class StWatch {
    public StProbe origin,previous;
    public string message;
    public bool automatic,checking;
 }
 public sealed class StFrontChoice {
    public string id, name, revision;
    public string[] nodes;
    public bool live;
 }
 public sealed class StDiagnostics {
    public string report, note;
    public bool active;
 }
 public sealed class StState {
    public StDiagnostics diagnostics;
    public StFrontChoice frontChoice;
    public StWatch watch;
    public AtlasData atlas;
    public Dictionary<string,StProbe> dashboard;
    public string error, notice, status, message, address, coreVersion, betaVersion;
    public string tunPath;
    public bool connected, supportsNodeLinks, supportsSubscriptionTitles, hasBundledRoots, supportsTun, tunActive;
    public string importedId;
    public int port, hostPort, pid;
    public StSource source;
    public StGroup[] groups;
    public StDelay[] delays;
    public StDelayRun delayRun;
    public string mode, modeLabel, front, ruleDigest, activeId, usageText, pickedGroup;
    public StSub[] subscriptions;
    public StUsage usage;
    public StTraffic traffic;
    public StSysProxy systemProxy;
    public StResidential residential;
    public StResApp[] apps;
    public StFirefox firefox;
    public StCleanup cleanup;
    public StMigration migration;
    public StRecovery recovery;
 }
 public sealed class SubRow : BadgeRow {
    public bool Active { get; set; }
    public bool Failed { get; set; }
    public string Origin { get; set; }
    public string Updated { get; set; }
    public string Expiry { get; set; }
    public string Quota { get; set; }
    public double Fraction { get; set; }
    public string Hint { get; set; }
    public string Detail { get; set; }
    public string Id { get; set; }
    public string Name { get; set; }
    public string Display { get; set; }
 }
 public sealed class GroupRow {
    public string Detail { get; set; }
    public string Name { get; set; }
    public string Display { get; set; }
 }
 public sealed class NodeRow : BadgeRow {
    public string Star {get;set;}
    public Visibility StarVisibility {get{return Star==null?Visibility.Collapsed:Visibility.Visible;}}
    public string Detail { get; set; }
    public string Node { get; set; }
    public string Display { get; set; }
 }
 public sealed class AppPolicyRow : BadgeRow {
    public string Title { get { return System.IO.Path.GetFileName(Path); } }
    public string Path { get; set; }
    public string Policy { get; set; }
    public string Display { get; set; }
    public string Directory { get; set; }
    public string Adapter { get; set; }
 }

 // Only the packaged python backend (standalone.py) speaks to this bridge.
 // It never imports relay.py/engine.py or looks for Clash Verge.
 public static class StandaloneBridge {
    public static string Root = AppDomain.CurrentDomain.BaseDirectory;
    static Process child;
    public static void Stop(){
        var old=child;
        child=null;
        if(old==null)return;
        using(old){
            try{
                old.StandardInput.Close();
                if(!old.WaitForExit(6000)){old.Kill();old.WaitForExit(2000);}
            }catch(Exception){try{if(!old.HasExited)old.Kill();}catch(Exception){}}
        }
    }
    static string PythonPath(){
        string embedded=Path.Combine(Root,"runtime","python.exe");
        if(File.Exists(embedded))return embedded;
        // A relocated beta can use a locally registered CPython without a launcher.
        try{
            string path=File.ReadAllText(Path.Combine(Root,"python.path")).Trim();
            if(Path.IsPathRooted(path)&&File.Exists(path))return path;
        }catch(Exception){}
        Version newest=new Version(3,9);
        string best=null;
        try{
            string pathValue=Environment.GetEnvironmentVariable("PATH")??"";
            foreach(string raw in pathValue.Split(';')){
                string dir=(raw??"").Trim().Trim('"');
                if(dir.Length==0||dir.IndexOf("WindowsApps",StringComparison.OrdinalIgnoreCase)>=0)continue;
                string candidate;
                try{candidate=Path.Combine(dir,"python.exe");}catch(Exception){continue;}
                if(File.Exists(candidate))return candidate;
            }
        }catch(Exception){}
        foreach(var hive in new[]{Registry.CurrentUser, Registry.LocalMachine}){
            using(var core=hive.OpenSubKey(@"Software\Python\PythonCore")){
                if(core==null)continue;
                foreach(string tag in core.GetSubKeyNames()){
                    Version version;
                    if(!Version.TryParse(tag,out version)||version.Major!=3||version<newest)continue;
                    using(var install=core.OpenSubKey(tag+@"\InstallPath")){
                        if(install==null)continue;
                        string python=install.GetValue("ExecutablePath") as string;
                        if(!String.IsNullOrEmpty(python)&&File.Exists(python)){
                            best=python; newest=version;
                        }
                    }
                }
            }
        }
        return best;
    }
    public static string CheckHome(bool compare){
        var start=new ProcessStartInfo(PythonPath(),"-I -B -S -X utf8 standalone.py "+(compare?"--compare-home":"--check-home")){
            WorkingDirectory=Root,UseShellExecute=false,CreateNoWindow=true,
            RedirectStandardOutput=true,StandardOutputEncoding=Encoding.UTF8
        };
        using(var proc=Process.Start(start)){
            var result=proc.StandardOutput.ReadLineAsync();
            if(!result.Wait(270000)){proc.Kill();return "排查已超时。";}
            if(result.Result==null)return "排查后台异常退出。";
            return new JavaScriptSerializer().Deserialize<string>(result.Result);
        }
    }
    public static StState Run(Dictionary<string,object> cmd){
        try{
            var js=new JavaScriptSerializer{MaxJsonLength=16*1024*1024};
            var python=PythonPath();
            if(String.IsNullOrEmpty(python)||!File.Exists(python))
                return new StState{error="未找到本机 Python 3.9+，请检查安装或包内 python.path。",status="error"};
            var start=new ProcessStartInfo(python,"-I -B -S -X utf8 standalone.py"){
                WorkingDirectory=Root, UseShellExecute=false, CreateNoWindow=true,
                RedirectStandardInput=true, RedirectStandardOutput=true,
                StandardOutputEncoding=Encoding.UTF8
            };
            if(child!=null&&child.HasExited){
                Stop();
                return new StState{error="本机后台意外退出，请重新导入配置。",status="error"};
            }
            if(child==null)child=Process.Start(start);
            if(child==null)return new StState{error="无法启动本机后台。",status="error"};
            var bytes=Encoding.UTF8.GetBytes(js.Serialize(cmd)+"\n");
            var pipe=child.StandardInput.BaseStream;
            pipe.Write(bytes,0,bytes.Length);
            pipe.Flush();
            var read=child.StandardOutput.ReadLineAsync();
            bool elevation=cmd.ContainsKey("takeover")&&Object.Equals(cmd["takeover"],"tun");
            if(!read.Wait(elevation?180000:30000)){
                Stop();
                return new StState{error="本机后台响应超时，已停止连接。请重新打开。",status="error"};
            }
            var line=read.Result;
            if(line==null){Stop();return new StState{error="本机后台已退出，请重新打开。",status="error"};}
            var state=js.Deserialize<StState>(line);
            if(state!=null)return state;
        }catch(Exception){Stop();}
        return new StState{error="无法读取本机后台结果，请检查程序文件。",status="error"};
    }
 }

 public sealed partial class StandaloneUi {
    // The bridge blocks on a pipe. Keep it off both the dispatcher and the
    // shared pool that completes asynchronous pipe reads.
    static readonly BlockingCollection<Action> requests=new BlockingCollection<Action>();
    static StandaloneUi(){
        var thread=new Thread(new ThreadStart(delegate{
            foreach(var request in requests.GetConsumingEnumerable())request();
        })){IsBackground=true,Name="RelayHarbor.Backend"};
        thread.Start();
    }
    public static void Shutdown(){
        using(var done=new ManualResetEvent(false)){
            requests.Add(delegate {StandaloneBridge.Stop();done.Set();});
            requests.CompleteAdding();
            done.WaitOne();
        }
    }
    public readonly Window Win;
    readonly Func<Dictionary<string,object>,StState> invoke;
    readonly bool autoRefresh;
    StState state;
    bool busy, rebuildingGroups, rebuildingNodes, closing, refreshing, exitRequested;
    bool importFailed, rebuildingSubs, updatingMode;
    Dictionary<string,object> queued;
    string selectedSubId="", subSignature="";
    public bool Busy { get { return busy||refreshing; } }
    string selectedGroup="", selectedNode="", groupsSignature="", nodesSignature="", lastSourcePath="";
    readonly DispatcherTimer clock=new DispatcherTimer();
    readonly DispatcherTimer noticeTimer=new DispatcherTimer{Interval=TimeSpan.FromSeconds(3)};
    string lastNotice;
    readonly Func<List<AppEntry>> discover;
    readonly ScrollViewer viewport;
    string page="home";
    string renameId;
    StFrontChoice choosingFront;
    long lastSubscriptionMinute;
    string pageSelectedGroup="", pageSelectedNode="", pageGroupsSignature="", pageNodesSignature="";
    bool rebuildingPageGroups, rebuildingPageNodes, rebuildingApps;
    bool rebuildingPolicies, updatingResMode;
    string resProfileSignature="", appsPolicySignature="", firefoxDirSignature="";
    List<AppEntry> appsCatalog=new List<AppEntry>();
    bool appsLoading=false;
    bool explicitExit, trayHidden, trayHintShown;
    string lastRead;
    readonly Stopwatch snapshotAge=new Stopwatch();
    bool expired;
    bool trayDisconnectRequested;
    public bool TrayAvailable { get; private set; }
    public string TrayProblem { get; private set; }
    public bool TrayHidden { get { return trayHidden; } }
    public bool AppsLoading { get { return appsLoading; } }
    public string CurrentPage { get { return page; } }
    public string TrayTooltip { get { return trayText; } }
    public bool TrayDisconnectEnabled { get { try{return trayDisconnect!=null&&trayDisconnect.Enabled;}catch(Exception){return false;} } }
    string trayText="RelayHarbor";
    IntPtr trayWindow;
    int taskbarCreated;
    Forms.ContextMenuStrip trayMenu;
    Forms.ToolStripMenuItem trayStatus, trayDisconnect;
    System.Drawing.Icon trayIcon;
    public StState State { get { return state; } }
    public T Get<T>(string name) where T:class { return (T)Win.FindName(name); }
    Brush BrushOf(string html){
        if(dark){
            switch(html){
                case "#FFFFFF":html="#18263A";break;
                case "#EEF4FF":case "#E6EFFF":case "#E4EFFF":html="#203E67";break;
                case "#F3F7FE":html="#223348";break;
                case "#475569":case "#415B81":case "#51627D":case "#64748B":html="#B4C5DE";break;
                case "#1955C8":case "#1959D7":case "#164FA7":case "#2563EB":html="#92BFFF";break;
                case "#047857":html="#5CE3BB";break;
                case "#B45309":html="#FFC884";break;
                case "#DC2626":html="#FF8792";break;
            }
        }
        return new SolidColorBrush((Color)ColorConverter.ConvertFromString(html));
    }
    static Dictionary<string,object> Cmd(string action){
        var cmd=new Dictionary<string,object>();
        cmd["action"]=action;
        return cmd;
    }
    public StandaloneUi(Func<Dictionary<string,object>,StState> controller, bool refresh=true,
                        Func<List<AppEntry>> discoverApps=null,
                        Func<Forms.ContextMenuStrip> trayFactory=null){
        invoke=controller;
        autoRefresh=refresh;
        discover=discoverApps??AppCatalog.Scan;
        using(var x=Assembly.GetExecutingAssembly().GetManifestResourceStream("Standalone.xaml"))
            Win=(Window)XamlReader.Load(x);
        Win.Width=Math.Min(Win.Width,SystemParameters.WorkArea.Width-32);
        Win.Height=Math.Min(Win.Height,SystemParameters.WorkArea.Height-32);
        viewport=Get<ScrollViewer>("Viewport");
        InitDashboard();
        InitSpeed();
        InitTheme();
        InitUpdates();
        viewport.SizeChanged+=(s,e)=>{
            bool compact=viewport.ActualWidth<700;
            var panel=Get<Border>("GroupPanel");
            var selection=Get<Grid>("Selection");
            Grid.SetColumn(panel,compact?1:0);
            Grid.SetRow(panel,compact?0:1);
            panel.Height=compact?150:Double.NaN;
            panel.Margin=compact?new Thickness(0,0,0,10):new Thickness(0,0,12,0);
            selection.ColumnDefinitions[0].Width=new GridLength(compact?0:206);
            selection.Height=Math.Max(compact?434:274,viewport.ActualHeight-438);
        };
        try{
            using(var ico=System.Drawing.Icon.ExtractAssociatedIcon(Assembly.GetExecutingAssembly().Location)){
                if(ico!=null)Win.Icon=System.Windows.Interop.Imaging.CreateBitmapSourceFromHIcon(
                    ico.Handle,Int32Rect.Empty,System.Windows.Media.Imaging.BitmapSizeOptions.FromEmptyOptions());
            }
        }catch(Exception){}
        Get<Button>("Browse").Click+=(s,e)=>BrowseFile();
        Get<TextBox>("SourcePath").TextChanged+=(s,e)=>UpdateControls();
        Get<Button>("Import").Click+=(s,e)=>ImportFile();
        Get<Button>("Connect").Click+=(s,e)=>ConnectCore();
        Get<Button>("Disconnect").Click+=(s,e)=>Execute(Cmd("disconnect"));
        Get<Button>("ApplyNode").Click+=(s,e)=>ApplyNode();
        Get<Button>("TestGroup").Click+=(s,e)=>TestGroup();
        Get<Button>("CancelTest").Click+=(s,e)=>Execute(Cmd("delay_cancel"));
        Get<Button>("AddHttps").Click+=(s,e)=>AddHttps();
        Get<Button>("RefreshSub").Click+=(s,e)=>SubAction("refresh");
        Get<Button>("SwitchSub").Click+=(s,e)=>SubAction("switch");
        Get<Button>("RenameSub").Click+=(s,e)=>RenameSub();
        Get<Button>("DeleteSub").Click+=(s,e)=>SubAction("delete");
        Get<ListBox>("Subscriptions").SelectionChanged+=(s,e)=>{
            if(rebuildingSubs)return;
            var row=Get<ListBox>("Subscriptions").SelectedItem as SubRow;
            if(row==null)return;
            if(selectedSubId!=row.Id){
                selectedSubId=row.Id;
                Get<TextBox>("SubName").Text=row.Name??"";
                UpdateSubscriptions();
            }
            UpdateControls();
        };
        Get<RadioButton>("ModeRule").Click+=(s,e)=>{if(!updatingMode)SetMode("rule");};
        Get<RadioButton>("ModeGlobal").Click+=(s,e)=>{if(!updatingMode)SetMode("global");};
        Get<RadioButton>("ModeDirect").Click+=(s,e)=>{if(!updatingMode)SetMode("direct");};
        Get<Button>("ConfirmProxy").Click+=(s,e)=>Execute(Cmd("proxy_confirm"));
        Get<Button>("CancelProxy").Click+=(s,e)=>{
            Execute(Cmd("proxy_cancel"));
        };
        Get<Button>("RepairProxy").Click+=(s,e)=>Execute(Cmd("repair_system_proxy"));
        Get<Button>("NavHome").Click+=(s,e)=>ShowPage("home");
        Get<Button>("NavSubscriptions").Click+=(s,e)=>ShowPage("subscriptions");
        Get<Button>("NavNodes").Click+=(s,e)=>ShowPage("nodes");
        Get<Button>("NavResidential").Click+=(s,e)=>ShowPage("residential");
        Get<Button>("NavApps").Click+=(s,e)=>ShowPage("apps");
        Get<Button>("NavDiagnostics").Click+=(s,e)=>ShowPage("diagnostics");
        Get<Button>("NavSettings").Click+=(s,e)=>ShowPage("settings");
        Get<Button>("ExitClient").Click+=(s,e)=>RequestExit();
        Get<Button>("PageBrowse").Click+=(s,e)=>BrowsePageFile();
        Get<Button>("PageAddHttps").Click+=(s,e)=>AddPageHttps();
        Get<TextBox>("PageHttpsUrl").TextChanged+=(s,e)=>UpdateImportButton();
        var cards=Get<ItemsControl>("PageSubscriptions");
        cards.AddHandler(Button.ClickEvent,new RoutedEventHandler(CardClicked));
        cards.PreviewMouseRightButtonUp+=(s,e)=>{
            var card=ItemsControl.ContainerFromElement(cards,e.OriginalSource as DependencyObject) as FrameworkElement;
            if(card!=null&&card.DataContext is SubRow){
                e.Handled=true;
                OpenCardMenu(card,(SubRow)card.DataContext,true);
            }
        };
        Get<Button>("CancelRename").Click+=(s,e)=>CloseRename();
        Get<TextBox>("FrontSearch").TextChanged+=(s,e)=>FilterFrontChoices();
        var choices=Get<ListBox>("FrontChoices");
        choices.SelectionChanged+=(s,e)=>Get<Button>("FrontConfirm").IsEnabled=choices.SelectedItem!=null;
        choices.MouseDoubleClick+=(s,e)=>{
            if(ItemsControl.ContainerFromElement(choices,e.OriginalSource as DependencyObject) is ListBoxItem)
                ConfirmFrontChoice();
        };
        choices.KeyDown+=(s,e)=>{if(e.Key==Key.Enter&&!e.IsRepeat){e.Handled=true;ConfirmFrontChoice();}};
        Get<Button>("FrontConfirm").Click+=(s,e)=>ConfirmFrontChoice();
        Get<Button>("FrontCancel").Click+=(s,e)=>CloseFrontChoice();
        Get<Button>("PageRename").Click+=(s,e)=>SaveRename();
        Get<TextBox>("PageSubName").TextChanged+=(s,e)=>
            Get<Button>("PageRename").IsEnabled=!String.IsNullOrWhiteSpace(Get<TextBox>("PageSubName").Text);
        Get<ListBox>("PageGroups").SelectionChanged+=(s,e)=>{
            if(rebuildingPageGroups)return;
            var row=Get<ListBox>("PageGroups").SelectedItem as GroupRow;
            if(row==null)return;
            pageSelectedGroup=row.Name; pageSelectedNode="";
            RebuildPageNodes(true); UpdateControls();
            RequestVisibleSpeeds();
        };
        Get<TextBox>("PageNodeFilter").TextChanged+=(s,e)=>{
            if(state==null)return;
            RebuildPageNodes(true);UpdateControls();
        };
        Get<ListBox>("PageNodes").SelectionChanged+=(s,e)=>{
            if(rebuildingPageNodes)return;
            var row=Get<ListBox>("PageNodes").SelectedItem as NodeRow;
            pageSelectedNode=row==null?"":row.Node;
            UpdateControls();
        };
        NodeRow pressedNode=null;
        string pressedRevision=null;
        Get<ListBox>("PageNodes").PreviewMouseLeftButtonDown+=(s,e)=>{
            var list=Get<ListBox>("PageNodes");
            var item=ItemsControl.ContainerFromElement(list,e.OriginalSource as DependencyObject) as ListBoxItem;
            pressedNode=item==null?null:item.DataContext as NodeRow;
            pressedRevision=state==null||state.atlas==null?null:state.atlas.revision;
        };
        Get<ListBox>("PageNodes").MouseLeftButtonUp+=(s,e)=>{
            var list=Get<ListBox>("PageNodes");
            var item=ItemsControl.ContainerFromElement(list,e.OriginalSource as DependencyObject) as ListBoxItem;
            if(item!=null&&item.IsSelected&&pressedNode!=null&&pressedNode==item.DataContext
                &&pressedRevision==(state.atlas==null?null:state.atlas.revision)
                &&Get<Button>("PageApplyNode").IsEnabled)ApplyPageNode();
            pressedNode=null;
        };
        Get<ListBox>("PageNodes").KeyDown+=(s,e)=>{
            if(e.Key==Key.Enter&&!e.IsRepeat&&Get<Button>("PageApplyNode").IsEnabled){e.Handled=true;ApplyPageNode();}
        };
        Get<Button>("PageApplyNode").Click+=(s,e)=>ApplyPageNode();
        Get<Button>("PageTestGroup").Click+=(s,e)=>TestPageGroup();
        Get<Button>("PageCancelTest").Click+=(s,e)=>Execute(Cmd("delay_cancel"));
        Get<Button>("AppsDiscover").Click+=(s,e)=>DiscoverApps();
        Get<Button>("AppsPickExe").Click+=(s,e)=>PickAppExe();
        Get<Button>("AppsUsePath").Click+=(s,e)=>UseManualAppPath();
        Get<TextBox>("AppsSearch").TextChanged+=(s,e)=>ApplyAppsFilter();
        Get<ListBox>("AppsList").SelectionChanged+=(s,e)=>{
            if(rebuildingApps)return;
            var entry=Get<ListBox>("AppsList").SelectedItem as AppEntry;
            if(entry!=null)SelectAppEntry(entry);
        };
        Get<Button>("DiagRefresh").Click+=(s,e)=>RefreshState();
        Get<Button>("TraceHome").Click+=(s,e)=>ShowPage("diagnostics");
        Get<Button>("TraceStart").Click+=(s,e)=>Execute(Cmd("diagnose"));
        Get<Button>("TraceStop").Click+=(s,e)=>Execute(Cmd("diagnose_cancel"));
        Get<Button>("TraceExport").Click+=(s,e)=>Execute(Cmd("diagnose_export"));
        Get<Button>("TraceOpen").Click+=(s,e)=>{
            var root=Environment.GetEnvironmentVariable("RH_STANDALONE_DATA");
            if(String.IsNullOrEmpty(root))root=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"RelayHarbor","v3");
            try{
                string path=Path.Combine(root,"diagnostics");
                if(!Directory.Exists(path))throw new DirectoryNotFoundException();
                Process.Start(new ProcessStartInfo(path){UseShellExecute=true});
            }catch{MessageBox.Show(Win,"无法打开日志目录。");}
        };
        Get<Button>("DiagRepairProxy").Click+=(s,e)=>Execute(Cmd("repair_system_proxy"));
        Get<Button>("ResSave").Click+=(s,e)=>SaveResidential();
        Get<RadioButton>("ResTypeHttp").Checked+=(s,e)=>Get<StackPanel>("ResEnginePanel").Visibility=Visibility.Visible;
        Get<RadioButton>("ResTypeHttp").Unchecked+=(s,e)=>Get<StackPanel>("ResEnginePanel").Visibility=Visibility.Collapsed;
        Get<Button>("ResToggle").Click+=(s,e)=>ToggleResidential();
        Get<Button>("HomeResToggle").Click+=(s,e)=>ToggleResidential();
        Get<RadioButton>("ResModeRule").Click+=(s,e)=>{if(!updatingResMode)SetResidentialMode("rule");};
        Get<RadioButton>("ResModeGlobal").Click+=(s,e)=>{if(!updatingResMode)SetResidentialMode("global");};
        Get<RadioButton>("HeroRule").Click+=(s,e)=>SetResidentialMode("rule");
        Get<RadioButton>("HeroGlobal").Click+=(s,e)=>SetResidentialMode("global");
        Get<PasswordBox>("ResPassword").KeyDown+=(s,e)=>{
            if(e.Key==Key.Enter&&!e.IsRepeat&&Get<Button>("ResSave").IsEnabled){e.Handled=true;SaveResidential();}
        };
        Get<Button>("AppsApplyPolicy").Click+=(s,e)=>SaveAppPolicy();
        Get<Button>("AppsRemovePolicy").Click+=(s,e)=>RemoveAppPolicy();
        Get<Button>("AppsPickFirefoxDir").Click+=(s,e)=>PickFirefoxDir();
        Get<Button>("RecoveryContinue").Click+=(s,e)=>{
            var cmd=Cmd("repair_recovery");cmd["mode"]="continue_protection";Execute(cmd);
        };
        Get<ListBox>("AppsPolicyList").SelectionChanged+=(s,e)=>{
            if(rebuildingPolicies)return;
            var row=Get<ListBox>("AppsPolicyList").SelectedItem as AppPolicyRow;
            if(row==null)return;
            Get<TextBox>("AppsPath").Text=row.Path??"";
            if(!String.IsNullOrEmpty(row.Directory))Get<TextBox>("AppsFirefoxDir").Text=row.Directory;
            Get<RadioButton>("AppsPolicyResidential").IsChecked=row.Policy=="residential";
            Get<RadioButton>("AppsPolicyOriginal").IsChecked=row.Policy!="residential";
            Get<TextBlock>("AppsPolicyInfo").Text="已选策略："+(row.Display??"");
        };
        InitTray(trayFactory);
        Win.SourceInitialized+=(s,e)=>{
            trayWindow=new WindowInteropHelper(Win).Handle;
            HwndSource.FromHwnd(trayWindow).AddHook(WndProc);
            if(trayMenu!=null){
                taskbarCreated=RegisterWindowMessage("TaskbarCreated");
                EnsureTray();
            }
        };
        Get<ListBox>("Groups").SelectionChanged+=(s,e)=>{
            if(rebuildingGroups)return;
            var row=Get<ListBox>("Groups").SelectedItem as GroupRow;
            if(row==null)return;
            selectedGroup=row.Name; selectedNode="";
            RebuildNodes(true);
            UpdateControls();
        };
        Get<ListBox>("Nodes").SelectionChanged+=(s,e)=>{
            if(rebuildingNodes)return;
            var row=Get<ListBox>("Nodes").SelectedItem as NodeRow;
            selectedNode=row==null?"":row.Node;
            UpdateControls();
        };
        Get<ListBox>("Nodes").MouseDoubleClick+=(s,e)=>{
            if(Get<Button>("ApplyNode").IsEnabled)ApplyNode();
        };
        using(var logo=Assembly.GetExecutingAssembly().GetManifestResourceStream("RelayHarbor.ico")){
            var frames=new System.Windows.Media.Imaging.IconBitmapDecoder(logo,System.Windows.Media.Imaging.BitmapCreateOptions.PreservePixelFormat,System.Windows.Media.Imaging.BitmapCacheOption.OnLoad).Frames;
            foreach(var frame in frames)if(Win.Icon==null||frame.PixelWidth>Win.Icon.Width)Win.Icon=frame;
            Get<Image>("BrandIcon").Source=Win.Icon;
        }
        noticeTimer.Tick+=(s,e)=>DismissNotice();
        clock.Interval=TimeSpan.FromSeconds(1);
        clock.Tick+=(s,e)=>{
            if(page=="subscriptions"&&state!=null&&!state.connected&&!trayHidden&&
                lastSubscriptionMinute!=DateTime.UtcNow.Ticks/TimeSpan.TicksPerMinute)UpdateSubscriptions();
            if(state==null)return;
            if(!Busy&&SpeedTick())return;
            if(!state.connected){
                if(!Busy&&state.delayRun!=null&&state.delayRun.active)RefreshState();
                return;
            }
            if(!expired&&snapshotAge.Elapsed>=TimeSpan.FromSeconds(5)){
                expired=true;
                RenderProbes();
                UpdateHomeSummary();
                UpdateTray();
                UpdateDiagnostics();
                UpdateStatus();
                Get<TextBlock>("ListenInfo").Text="正在等待后台确认本机端口。";
                Get<TextBlock>("ProxyInfo").Text="系统代理状态无法确认，请等待刷新。";
                Get<TextBlock>("TrafficInfo").Text="实时流量未知";
                ShowLocalError("后台状态已超过 5 秒未更新，连接和接管状态暂时无法确认。");
            }
            if(!Busy)RefreshState();
        };
        Win.PreviewKeyDown+=(s,e)=>{
            if(HandleShortcutKey(e.Key))e.Handled=true;
        };
        WireEnter("SourcePath",delegate{if(Get<Button>("Import").IsEnabled)ImportFile();});
        WireEnter("HttpsUrl",delegate{if(Get<Button>("AddHttps").IsEnabled)AddHttps();});
        WireEnter("Port",delegate{if(Get<Button>("Connect").IsEnabled)ConnectCore();});
        WireEnter("PageHttpsUrl",delegate{if(Get<Button>("PageAddHttps").IsEnabled)AddPageHttps();});
        WireEnter("PageSubName",SaveRename);
        WireEnter("SubName",delegate{if(Get<Button>("RenameSub").IsEnabled)RenameSub();});
        WireEnter("AppsPath",delegate{if(Get<Button>("AppsUsePath").IsEnabled)UseManualAppPath();});
        Get<TextBox>("AppsSearch").KeyDown+=(s,e)=>{
            if(e.Key==Key.Enter&&Get<ListBox>("AppsList").Items.Count==1){
                e.Handled=true;
                Get<ListBox>("AppsList").SelectedIndex=0;
                var entry=Get<ListBox>("AppsList").SelectedItem as AppEntry;
                if(entry!=null)SelectAppEntry(entry);
            }
        };
        Win.Closing+=(s,e)=>{
            // Keep the bridge and its job alive until disconnect/restore is confirmed.
            // A previous run's recovery journal alone must never authorize a repair.
            if(!Busy&&!HasLiveSession())return;
            e.Cancel=true;
            if(closing)return;
            exitRequested=true;
            queued=null;
            if(trayHidden)RestoreWindow(true);
            if(!Busy)Execute(Cmd("disconnect"));
        };
        Win.Closed+=(s,e)=>{
            SaveSpeedSettings();
            clock.Stop();
            noticeTimer.Stop();
            closing=true;
            queued=null;
            DisposeTray();
        };
        Win.Loaded+=(s,e)=>{
            if(!autoRefresh)return;
            UpdateControls();
            RefreshState();
            clock.Start();
        };
    }
    readonly Dictionary<string,Action> enterActions=new Dictionary<string,Action>();
    public bool HandleShortcutKey(Key key){
        if(choosingFront!=null){
            if(key==Key.Escape)CloseFrontChoice();
            return key==Key.Escape||key==Key.F5;
        }
        if(renameId!=null){
            if(key==Key.Escape)CloseRename();
            return key==Key.Escape||key==Key.F5;
        }
        if(key==Key.Escape&&Editing){if(!busy)CloseEditor();return true;}
        if(key==Key.Escape&&CloseAtlasPicker())return true;
        if(key==Key.F5&&!busy){RefreshState();return true;}
        if(key==Key.Escape&&!busy){
            if(page!="home"){ShowPage("home");return true;}
            if(state!=null&&state.systemProxy!=null&&state.systemProxy.confirmRequired){
                Execute(Cmd("proxy_cancel"));
                return true;
            }
        }
        return false;
    }
    public void SubmitField(string name){
        Action action;
        if(enterActions.TryGetValue(name??"",out action)){
            try{action();}catch(Exception){}
        }
    }
    void WireEnter(string name,Action action){
        enterActions[name]=action;
        var box=Get<TextBox>(name);
        if(box==null)return;
        box.KeyDown+=(s,e)=>{
            if(e.Key==Key.Enter&&!e.IsRepeat){
                e.Handled=true;
                try{action();}catch(Exception){}
            }
        };
    }
    // The managed NotifyIcon.Visible flag only records the requested state.
    // Use the shell's result so the last visible window is never hidden on failure.
    const int TrayMessage=0x8000+73;
    const uint NimAdd=0, NimModify=1, NimDelete=2;
    const uint NifMessage=1, NifIcon=2, NifTip=4, NifInfo=16;
    [StructLayout(LayoutKind.Sequential,CharSet=CharSet.Unicode)]
    struct Notification {
        public int size;
        public IntPtr window;
        public uint id,flags,callback;
        public IntPtr icon;
        [MarshalAs(UnmanagedType.ByValTStr,SizeConst=128)] public string tip;
        public uint state,stateMask;
        [MarshalAs(UnmanagedType.ByValTStr,SizeConst=256)] public string info;
        public uint timeout;
        [MarshalAs(UnmanagedType.ByValTStr,SizeConst=64)] public string title;
        public uint infoFlags;
        public Guid guid;
        public IntPtr balloonIcon;
    }
    [DllImport("shell32.dll",CharSet=CharSet.Unicode,SetLastError=true)]
    static extern bool Shell_NotifyIcon(uint operation,ref Notification data);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)]
    static extern int RegisterWindowMessage(string name);
    [DllImport("user32.dll")]
    static extern bool SetForegroundWindow(IntPtr hwnd);
    bool NotifyShell(uint operation,uint flags,string info=null){
        if(trayWindow==IntPtr.Zero||trayIcon==null)return false;
        var data=new Notification{size=Marshal.SizeOf(typeof(Notification)),window=trayWindow,
            id=1,flags=flags,callback=TrayMessage,icon=trayIcon.Handle,tip=trayText,
            info=info??"",title="RelayHarbor",infoFlags=1};
        return Shell_NotifyIcon(operation,ref data);
    }
    bool EnsureTray(){
        if(trayMenu==null||closing)return false;
        const uint flags=NifMessage|NifIcon|NifTip;
        TrayAvailable=NotifyShell(NimModify,flags)||NotifyShell(NimAdd,flags);
        TrayProblem=TrayAvailable?"":"Windows 未能注册通知区域图标（错误 "+Marshal.GetLastWin32Error()+"）";
        if(!TrayAvailable&&trayHidden)RestoreWindow(false);
        return TrayAvailable;
    }
    void InitTray(Func<Forms.ContextMenuStrip> factory){
        if(!autoRefresh&&factory==null){TrayAvailable=false;TrayProblem="预览模式未启用托盘";return;}
        try{
            using(var stream=Assembly.GetExecutingAssembly().GetManifestResourceStream("RelayHarbor.ico"))
                trayIcon=new System.Drawing.Icon(stream,Forms.SystemInformation.SmallIconSize);
            trayMenu=factory!=null?factory():new Forms.ContextMenuStrip();
            if(trayMenu==null)throw new InvalidOperationException("tray unavailable");
            var open=new Forms.ToolStripMenuItem("打开 RelayHarbor");
            open.Click+=(s,e)=>RestoreWindow(true);
            trayStatus=new Forms.ToolStripMenuItem("状态：未连接"){Enabled=false};
            trayDisconnect=new Forms.ToolStripMenuItem("断开本机端口 / 恢复系统代理");
            trayDisconnect.Click+=(s,e)=>TrayDisconnect();
            var exit=new Forms.ToolStripMenuItem("完全退出"){Name="ExitRelayHarbor"};
            exit.Click+=(s,e)=>RequestExit();
            trayMenu.Items.Add(open);
            trayMenu.Items.Add(trayStatus);
            AddTrayNodes();
            trayMenu.Items.Add(trayDisconnect);
            trayMenu.Items.Add(new Forms.ToolStripSeparator());
            trayMenu.Items.Add(exit);
        }catch(Exception ex){
            TrayAvailable=false;
            TrayProblem="托盘初始化失败："+ex.GetType().Name;
            DisposeTray();
        }
    }
    void DisposeTray(){
        if(TrayAvailable)NotifyShell(NimDelete,0);
        TrayAvailable=false;
        try{if(trayMenu!=null)trayMenu.Dispose();}catch(Exception){}
        try{if(trayIcon!=null)trayIcon.Dispose();}catch(Exception){}
        trayWindow=IntPtr.Zero;
        trayMenu=null;trayIcon=null;trayStatus=null;trayDisconnect=null;
    }
    IntPtr WndProc(IntPtr hwnd,int msg,IntPtr wParam,IntPtr lParam,ref bool handled){
        const int WM_SYSCOMMAND=0x0112;
        const int SC_CLOSE=0xF060;
        if(msg==taskbarCreated&&taskbarCreated!=0&&!closing){
            EnsureTray();
        }
        if(msg==TrayMessage&&wParam.ToInt64()==1&&trayMenu!=null&&!closing){
            handled=true;
            const int LeftUp=0x0202,RightUp=0x0205;
            if(lParam.ToInt64()==LeftUp)RestoreWindow(true);
            if(lParam.ToInt64()==RightUp){
                trayMenu.Show(Forms.Cursor.Position);
                SetForegroundWindow(trayMenu.Handle);
            }
        }
        if(msg==WM_SYSCOMMAND && (wParam.ToInt64() & 0xFFF0)==SC_CLOSE && !explicitExit && !closing){
            handled=true;
            HideToTray();
        }
        return IntPtr.Zero;
    }
    public void HideToTray(){
        if(!EnsureTray()){
            Win.WindowState=WindowState.Minimized;
            return;
        }
        Win.Hide();
        trayHidden=!Win.IsVisible;
        if(!trayHintShown&&autoRefresh){
            trayHintShown=true;
            NotifyShell(NimModify,NifInfo,"已在后台运行。点击任务栏的 ∧ 找到蓝色图标，左键打开，右键可完全退出。");
        }
        UpdateTray();
    }
    public void RestoreWindow(bool activate=true){
        trayHidden=false;
        try{
            if(!Win.IsVisible)Win.Show();
            if(Win.WindowState==WindowState.Minimized)Win.WindowState=WindowState.Normal;
            if(activate){
                Win.Activate();
                Win.Topmost=true;Win.Topmost=false;
                Win.Focus();
            }
        }catch(Exception){}
    }
    public void RequestExit(){
        if(closing)return;
        explicitExit=true;
        queued=null;
        Win.Close();
    }
    bool HasLiveSession(){
        return state!=null&&(state.connected||(state.systemProxy!=null&&
               (state.systemProxy.applied||state.systemProxy.confirmRequired)));
    }
    public void TrayDisconnect(){
        if(Busy||closing)return;
        if(state==null||(!state.connected&&(state.systemProxy==null||
                (!state.systemProxy.applied&&!state.systemProxy.confirmRequired&&!state.systemProxy.repairRequired))))return;
        trayDisconnectRequested=true;
        Execute(Cmd(HasLiveSession()?"disconnect":"repair_system_proxy"));
    }
    string ProxyWarning(){
        if(expired)return "连接与系统代理状态无法确认";
        var sp=state.systemProxy;
        if(sp==null)return state.status=="error"?"系统代理状态无法确认":"";
        if(sp.repairRequired)return "系统代理待修复";
        if(sp.status=="unverified")return "系统代理状态无法确认";
        if(sp.external||sp.status=="external_detected")return "系统代理已被外部修改";
        if(sp.status=="restricted"||sp.status=="unsupported")return "系统代理不可接管";
        if(sp.status=="failed")return "系统代理接管失败";
        return "";
    }
    void UpdateTray(){
        if(trayMenu==null)return;
        try{
            string shortState="未连接";
            if(state!=null){
                if(state.connected){
                    if(state.systemProxy!=null&&state.systemProxy.applied)shortState="系统代理已接管";
                    else if(state.systemProxy!=null&&state.systemProxy.confirmRequired)shortState="系统代理待确认";
                    else shortState="本机端口已连接";
                }else if(state.status=="error")shortState="未连接 · 出错";
                else if(state.source!=null)shortState="已就绪 · 未连接";
            }
            if(state!=null&&state.residential!=null){
                var res=state.residential;
                if(res.status=="error")shortState="住宅配置异常";
                else if(res.enabled&&state.connected){
                    string rlabel=(res.mode=="global")?"住宅全局":"住宅规则";
                    shortState=res.loaded?(rlabel+"已加载"):"住宅未加载";
                    if(res.loaded&&state.systemProxy!=null&&state.systemProxy.applied)
                        shortState="系统代理接管 · "+shortState;
                }else if(res.enabled&&res.loaded)shortState="住宅已加载";
            }
            if(state!=null&&state.firefox!=null&&state.firefox.bound){
                var ff=state.firefox;
                string ffLabel="Firefox 入口未确认";
                if(ff.status=="error"||ff.status=="modified")ffLabel="Firefox 入口异常";
                else if(ff.verified&&state.connected)ffLabel="Firefox 入口已核验";
                else if(ff.blocked)ffLabel="Firefox 入口阻断";
                shortState=ffLabel;
            }
            if(state!=null&&state.cleanup!=null&&state.cleanup.status=="error")
                shortState="保护状态无法确认";
            if(state!=null&&ProxyWarning()!="")shortState=(state.status=="error"?"出错 · ":"")+ProxyWarning();
            if(state!=null&&state.recovery!=null&&state.recovery.required)
                shortState="需要恢复修复"+(ProxyWarning()==""?"":" · "+ProxyWarning());
            string text="RelayHarbor · "+shortState+(state!=null&&state.supportsTun?(state.tunActive?" · TUN 开启":" · TUN 关闭"):"");
            if(state!=null&&state.traffic!=null&&state.traffic.realtime!=null&&state.traffic.realtime.known)
                text+=" · ↓"+FormatBytes(state.traffic.realtime.down)+"/s ↑"+FormatBytes(state.traffic.realtime.up)+"/s";
            if(text.Length>63)text=text.Substring(0,63);
            if(text!=trayText){
                trayText=text;
                if(TrayAvailable&&!NotifyShell(NimModify,NifTip))EnsureTray();
            }
            if(trayStatus!=null)trayStatus.Text="状态："+shortState;
            if(trayDisconnect!=null)trayDisconnect.Enabled=state!=null&&(state.connected||
                (state.systemProxy!=null&&(state.systemProxy.applied||state.systemProxy.confirmRequired||state.systemProxy.repairRequired)));
        }catch(Exception){}
    }
    public void ShowPage(string target){
        if(target=="nodes")RequestVisibleSpeeds();
        string[] names={"home","subscriptions","nodes","residential","apps","diagnostics","settings"};
        bool known=false;
        foreach(string name in names)if(name==target)known=true;
        if(!known)return;
        if(Editing||renameId!=null||choosingFront!=null)return;
        if(page!=target)DismissNotice();
        page=target;
        if(page=="subscriptions"&&state!=null)UpdateSubscriptions();
        if(autoRefresh&&page=="diagnostics")CheckService();
        Get<StackPanel>("HomePage").Visibility=target=="home"?Visibility.Visible:Visibility.Collapsed;
        Get<StackPanel>("SubscriptionsPage").Visibility=target=="subscriptions"?Visibility.Visible:Visibility.Collapsed;
        Get<StackPanel>("NodesPage").Visibility=target=="nodes"?Visibility.Visible:Visibility.Collapsed;
        Get<StackPanel>("ResidentialPage").Visibility=target=="residential"?Visibility.Visible:Visibility.Collapsed;
        Get<StackPanel>("AppsPage").Visibility=target=="apps"?Visibility.Visible:Visibility.Collapsed;
        Get<StackPanel>("DiagnosticsPage").Visibility=target=="diagnostics"?Visibility.Visible:Visibility.Collapsed;
        Get<StackPanel>("SettingsPage").Visibility=target=="settings"?Visibility.Visible:Visibility.Collapsed;
        UpdateNav();
        try{viewport.ScrollToVerticalOffset(0);}catch(Exception){}
        UpdateControls();
    }
    void UpdateNav(){
        Get<TextBlock>("PageTitle").Visibility=Show(page!="home");
        string[] names={"NavHome","NavSubscriptions","NavNodes","NavResidential","NavApps","NavDiagnostics","NavSettings"};
        string[] pages={"home","subscriptions","nodes","residential","apps","diagnostics","settings"};
        for(int i=0;i<names.Length;i++){
            var button=Get<Button>(names[i]);
            bool active=pages[i]==page;
            if(active)Get<TextBlock>("PageTitle").Text=(string)button.ToolTip;
            button.Background=active?BrushOf("#194DC4"):Brushes.Transparent;
            button.Foreground=active?Brushes.White:BrushOf("#475569");
            button.FontWeight=active?FontWeights.SemiBold:FontWeights.Normal;
        }
    }
    static string RedactForDiagnostics(string text){
        if(String.IsNullOrEmpty(text))return "";
        try{
            string value=Regex.Replace(text,@"[A-Za-z][A-Za-z0-9+.-]*://[^\s，。；;]+","[链接已隐藏]");
            value=Regex.Replace(value,@"(?:[A-Za-z]:[\\/]|\\\\)[^\r\n，。；;]+","[路径已隐藏]");
            value=Regex.Replace(value,@"(?i)\b(?:authorization\s*:\s*)?bearer\s+[^\s，。；;]+","[凭据已隐藏]");
            value=Regex.Replace(value,@"(?i)(password|passwd|secret|token|username)\s*[=:]\s*\S+","$1=[已隐藏]");
            return value;
        }catch(Exception){return "（内容已隐藏）";}
    }
    void UpdateHomeSummary(){
        if(state==null)return;
        string conn;
        if(state.connected){
            conn="本机端口已连接";
            if(state.systemProxy!=null&&state.systemProxy.applied)conn+=" · 系统代理已接管";
            else if(state.systemProxy!=null&&state.systemProxy.confirmRequired)conn+=" · 系统代理待确认";
            else conn+=" · 手动代理";
        }else if(state.status=="error")conn="未连接 · 出错";
        else if(state.source!=null)conn="已就绪 · 未连接";
        else conn="已停止 · 未选择订阅";
        if(state.cleanup!=null&&state.cleanup.status=="error")conn+=" · 保护状态无法确认";
        if(state.recovery!=null&&state.recovery.required)conn+=" · 需要恢复修复";
        if(ProxyWarning()!="")conn=(state.connected?"本机端口已连接":conn)+" · "+ProxyWarning();
        if(expired)conn=ProxyWarning();
        Get<TextBlock>("HomeConnState").Text=conn;
        string mode=String.IsNullOrEmpty(state.modeLabel)?(state.mode??"规则"):state.modeLabel;
        if(state.mode=="global")mode+=" · 节点 "+(String.IsNullOrEmpty(state.front)?"未选择":state.front);
        if(state.residential!=null&&state.residential.enabled){
            string rlabel=String.IsNullOrEmpty(state.residential.modeLabel)
                ?((state.residential.mode=="global")?"住宅全局":"住宅规则"):state.residential.modeLabel;
            mode=rlabel+" · 普通模式已暂停（"+mode+"）"+
                (state.residential.loaded?" · 已加载":" · 尚未连接加载");
        }
        Get<TextBlock>("HomeMode").Text=RedactForDiagnostics(mode);
        StSub active=null;
        foreach(var sub in state.subscriptions??new StSub[0])if(sub!=null&&sub.active)active=sub;
        string subText=active==null?"尚未选择订阅":((active.name??"订阅")+" · "+((active.kind=="https")?"HTTPS":"本地"));
        if(state.groups!=null){
            foreach(var group in state.groups){
                if(group!=null&&!group.readOnly&&!String.IsNullOrEmpty(group.now)){
                    subText+=" · "+group.name+" = "+group.now;
                    break;
                }
            }
        }
        Get<TextBlock>("HomeSubSummary").Text=RedactForDiagnostics(subText);
        string rate="实时速率未知";
        string session="会话累计未知";
        var traffic=state.traffic;
        if(traffic!=null&&traffic.realtime!=null&&traffic.realtime.known)
            rate="↑"+FormatBytes(traffic.realtime.up)+"/s ↓"+FormatBytes(traffic.realtime.down)+"/s";
        if(traffic!=null&&traffic.session!=null&&traffic.session.known)
            session="会话累计 ↑"+FormatBytes(traffic.session.upload)+" ↓"+FormatBytes(traffic.session.download);
        Get<TextBlock>("HomeRate").Text=expired?"实时速率未知":rate+Environment.NewLine+session;
        if(state.residential==null){
            Get<TextBlock>("HomeResidential").Text="未接入· 未启用";
        }else{
            var res=state.residential;
            string rlabel=String.IsNullOrEmpty(res.modeLabel)
                ?((res.mode=="global")?"住宅全局":"住宅规则"):res.modeLabel;
            string rtext;
            if(res.status=="error")rtext="住宅配置异常 · 已按安全方式停用";
            else if(res.enabled&&res.loaded)rtext="住宅已开启 · "+rlabel+" · 已加载";
            else if(res.enabled)rtext="住宅已开启 · "+rlabel+" · 尚未连接加载";
            else if(res.configured)rtext="住宅已配置 · 未启用 · 普通模式可用";
            else rtext="住宅未配置 · 未启用";
            if(!String.IsNullOrEmpty(res.front)&&(res.mode=="global"||(res.apps!=null&&res.apps.Length>0)))
                rtext+=" · 节点 "+res.front;
            Get<TextBlock>("HomeResidential").Text=RedactForDiagnostics(rtext);
        }
        string appText=appsCatalog.Count>0?("本机目录 "+appsCatalog.Count+" 项 · "):"";
        if(appsLoading)appText+="正在读取应用目录";
        else if(state.apps==null&&state.residential==null)appText+="应用策略未接入";
        else{
            var policyApps=state.apps;
            if(policyApps==null&&state.residential!=null)policyApps=state.residential.apps;
            int count=policyApps==null?0:policyApps.Length;
            int missing=0;
            if(policyApps!=null)foreach(var a in policyApps)if(a!=null&&a.missing)missing++;
            appText+="应用策略 "+count+" 项"+(count==0?"（默认分流）":"")+(missing>0?(" · 失效路径 "+missing+" 项"):"");
        }
        Get<TextBlock>("HomeApps").Text=appText;
        if(state.firefox==null){
            Get<TextBlock>("HomeFirefox").Text="未接入（兼容状态）";
        }else if(!state.firefox.bound){
            Get<TextBlock>("HomeFirefox").Text="未绑定 Firefox 个人配置";
        }else{
            var ff=state.firefox;
            string ftext=ff.statusLabel??ff.status??"已绑定";
            if(ff.verified)ftext+=" · 已核验";
            else if(ff.blocked)ftext+=" · 阻断";
            else ftext+=" · 未确认";
            if(!String.IsNullOrEmpty(ff.directoryName))ftext+=" · "+ff.directoryName;
            Get<TextBlock>("HomeFirefox").Text=RedactForDiagnostics(ftext);
        }
    }
    void OptionalText(string name,string text){
        var block=Get<TextBlock>(name);
        block.Text=text??"";
        block.Visibility=Show(!String.IsNullOrWhiteSpace(text));
    }
    void UpdateDiagnostics(){
        if(state==null)return;
        var diag=state.diagnostics;
        string report=diag==null?"":diag.report??"";
        var box=Get<TextBox>("TraceReport");
        if(box.Text!=report)box.Text=report;
        box.Visibility=Show(!String.IsNullOrWhiteSpace(report));
        Get<TextBlock>("TraceNote").Text=(diag!=null&&!String.IsNullOrEmpty(diag.note)?diag.note+"  ·  ":"")+
            "日志含节点地址和响应头，分享前请检查。";
        string connect=state.connected
            ?("已连接 · PID "+state.pid)
            :(state.status=="error"?"未连接 · 出错":"未连接");
        Get<TextBlock>("DiagConnection").Text=(expired?"状态待确认":connect)+
            (String.IsNullOrEmpty(lastRead)?"":" · 更新于 "+lastRead);
        var packageVersion=String.IsNullOrEmpty(state.betaVersion)?"1.2.4":state.betaVersion;
        Win.Title="RelayHarbor "+packageVersion;
        Get<TextBlock>("DiagCoreVersion").Text="内核："+(state.coreVersion??"未读取");
        Get<TextBlock>("DiagPort").Text=expired?"本机端口：无法确认":state.connected
            ?("本机端口：127.0.0.1:"+state.port)
            :"本机端口：未监听";
        var sp=state.systemProxy;
        string takeover=state.connected?"手动代理":"未接管";
        if(sp!=null){
            if(sp.applied)takeover="系统代理已接管";
            else if(sp.confirmRequired)takeover="系统代理等待确认";
            else if(sp.repairRequired)takeover="系统代理待修复";
            else if(sp.external)takeover="系统代理已被外部修改（外部值保留）";
            else if(sp.status=="restricted"||sp.status=="unsupported")takeover="系统代理不可接管";
            else if(sp.status=="restored")takeover="系统代理已恢复原值";
            else if(sp.status=="failed")takeover="系统代理接管失败（原值已恢复）";
        }
        if(state.tunActive)takeover="单核 TUN · "+(state.tunPath??"虚拟网卡")+" · PID "+state.pid;
        Get<TextBlock>("DiagTakeover").Text="接管方式："+(expired?"无法确认":ProxyWarning()!=""?ProxyWarning():takeover);
        Get<TextBlock>("DiagMode").Text=RedactForDiagnostics("普通模式："+(String.IsNullOrEmpty(state.modeLabel)?(state.mode??"规则"):state.modeLabel)+
            (String.IsNullOrEmpty(state.front)?"":" · "+state.front));
        StSub active=null;
        foreach(var sub in state.subscriptions??new StSub[0])if(sub!=null&&sub.active)active=sub;
        string subText="未选择订阅";
        if(active!=null){
            string name=RedactForDiagnostics(active.name);
            string type=active.kind=="https"?"HTTPS":"本地";
            subText=String.IsNullOrWhiteSpace(name)||name!=active.name?type:name+" · "+type;
        }
        Get<TextBlock>("DiagSub").Text="活动订阅："+RedactForDiagnostics(subText);
        Get<TextBlock>("DiagMode").ToolTip=String.IsNullOrEmpty(state.ruleDigest)?null:"规则摘要："+state.ruleDigest;
        OptionalText("DiagUsage",state.usage==null?"":"服务商额度："+FormatUsage(state.usage));
        string session=TrafficSessionText();
        Get<TextBlock>("DiagTraffic").Text=expired?"速率未知":"实时速率："+TrafficRealtimeText()+
            (session=="未知"?"":" · 会话累计："+session);
        var res=state.residential;
        string resLine;
        if(res==null)resLine="住宅：未知";
        else if(res.status=="error")resLine="住宅：配置异常，已按安全方式停用";
        else{
            string mode=String.IsNullOrEmpty(res.modeLabel)?(res.mode=="global"?"住宅全局":"住宅规则"):res.modeLabel;
            resLine="住宅："+(res.enabled?mode+(res.loaded?" · 已加载":" · 待加载")+
                (String.IsNullOrEmpty(res.front)?"":" · "+res.front):(res.configured?"已关闭":"未配置"));
        }
        Get<TextBlock>("DiagMode").Visibility=Show(res==null||!res.enabled);
        Get<TextBlock>("DiagResidential").Text=RedactForDiagnostics(resLine);
        var policyApps=state.apps??(res==null?null:res.apps);
        int missing=0;
        if(policyApps!=null)foreach(var a in policyApps)if(a!=null&&a.missing)missing++;
        Get<TextBlock>("DiagApps").Text="应用策略："+(policyApps==null?"未知":policyApps.Length+" 项")+
            (missing>0?" · 失效路径 "+missing+" 项":"");
        var ff=state.firefox;
        OptionalText("DiagFirefox",ff==null||!ff.bound?"":ff.blocked?"Firefox：阻断状态未确认":
            ff.verified?"Firefox：已核验":"Firefox：未核验");
        var cl=state.cleanup;
        OptionalText("DiagCleanup",cl!=null&&cl.status!="idle"&&cl.status!="ok"?
            "连接清理："+RedactForDiagnostics(String.IsNullOrEmpty(cl.message)?cl.status:cl.message):"");
        var rc=state.recovery;
        OptionalText("DiagRecovery",rc==null?"":RedactForDiagnostics(rc.required?
            "需要修复"+(rc.journal==null?"":" · "+rc.journal.phase)+
            (String.IsNullOrEmpty(rc.journalError)?"":" · "+rc.journalError):rc.notice));
        string error=state.error;
        if(String.IsNullOrEmpty(error)&&sp!=null)error=sp.error;
        Get<TextBlock>("DiagError").Foreground=BrushOf("#EF4444");
        OptionalText("DiagError",String.IsNullOrEmpty(error)?"":"最近错误："+RedactForDiagnostics(error));
    }
    string TrafficRealtimeText(){
        var traffic=state!=null?state.traffic:null;
        if(traffic!=null&&traffic.realtime!=null&&traffic.realtime.known)
            return "↑"+FormatBytes(traffic.realtime.up)+"/s ↓"+FormatBytes(traffic.realtime.down)+"/s";
        return "未知";
    }
    string TrafficSessionText(){
        var traffic=state!=null?state.traffic:null;
        if(traffic!=null&&traffic.session!=null&&traffic.session.known)
            return "↑"+FormatBytes(traffic.session.upload)+" ↓"+FormatBytes(traffic.session.download)+
                "（合计 "+FormatBytes(traffic.session.total)+"）";
        return "未知";
    }
    void UpdateSettings(){
        Get<TextBlock>("SettingsTray").Text=TrayAvailable?"关闭窗口后收至托盘":"托盘不可用，关闭窗口后最小化";
    }
    void UpdateResidential(){
        // Keep T08 compatibility placeholders hidden and permanently disabled;
        // the functional T09 controls live in the same page below them.
        Get<TextBlock>("ResidentialStatus").Text="未接入 · 兼容占位 · 不提供虚假成功状态";
        Get<Button>("ResidentialRule").IsEnabled=false;
        Get<Button>("ResidentialGlobal").IsEnabled=false;
        Get<Button>("ResidentialToggle").IsEnabled=false;
        Get<Button>("ResidentialFirefox").IsEnabled=false;
        UpdateFirefoxInfo();
        var res=state!=null?state.residential:null;
        if(res==null){
            Get<TextBlock>("ResInfo").Text="住宅状态未提供";
            OptionalText("ResMessage","");
            return;
        }
        RenderProfiles(res);
        var p=Editing?editingProfile:res.profile;
        string sig=(res.status??"")+"|"+(p==null?"none":((p.type??"")+"|"+(p.server??"")+"|"+p.port+"|"+(p.username??"")+"|"+(p.hasPassword?"1":"0")));
        sig+="|"+(p==null?"":p.engine)+"|"+res.xrayAvailable;
        OptionalText("ResEngineHint",res.xrayAvailable?"":"未找到 Xray 内核包。");
        sig+="|"+(p==null?"":p.id+"|"+p.name);
        if(sig!=resProfileSignature){
            resProfileSignature=sig;
            Get<TextBox>("ResName").Text=p==null?"":p.name??"";
            Get<TextBlock>("ResPasswordLabel").Text=p!=null&&p.hasPassword?"密码（留空保留）":"密码（可选）";
            // Non-HTTP profiles carry no HTTP preference. Older saved HTTP profiles use Mihomo.
            bool useXray=p!=null&&p.type=="http"?p.engine=="xray":res.xrayAvailable;
            Get<RadioButton>(useXray?"ResXray":"ResMihomo").IsChecked=true;
            if(p!=null){
                bool https=p.type=="https";
                bool socks=p.type=="socks5";
                Get<RadioButton>("ResTypeHttps").IsChecked=https;
                Get<RadioButton>("ResTypeSocks").IsChecked=socks;
                Get<RadioButton>("ResTypeHttp").IsChecked=!https&&!socks;
                if(!Get<TextBox>("ResServer").IsKeyboardFocusWithin)Get<TextBox>("ResServer").Text=p.server??"";
                if(!Get<TextBox>("ResPort").IsKeyboardFocusWithin)Get<TextBox>("ResPort").Text=p.port>0?p.port.ToString():"";
                if(!Get<TextBox>("ResUser").IsKeyboardFocusWithin)Get<TextBox>("ResUser").Text=p.username??"";
            }
        }
        string info=res.status=="error"?"住宅配置读取失败":
            res.enabled?(res.loaded?"住宅已开启":"住宅已开启 · 待加载"):
            res.configured?"住宅已关闭":"住宅未配置";
        Get<TextBlock>("ResInfo").Text=info;
        string warning=res.error;
        if(String.IsNullOrEmpty(warning)&&state.cleanup!=null&&state.cleanup.status=="error")
            warning="保护状态无法确认。"+state.cleanup.message;
        OptionalText("ResMessage",RedactForDiagnostics(warning));
        Get<Button>("EditResidential").ToolTip=res.enabled?"请先关闭住宅代理":null;
        ToolTipService.SetShowOnDisabled(Get<Button>("EditResidential"),true);
        updatingResMode=true;
        Get<RadioButton>("ResModeRule").IsChecked=res.mode!="global";
        Get<RadioButton>("ResModeGlobal").IsChecked=res.mode=="global";
        Get<RadioButton>("HeroRule").IsChecked=res.mode!="global";
        Get<RadioButton>("HeroGlobal").IsChecked=res.mode=="global";
        updatingResMode=false;
        Get<Button>("HomeResToggle").Content=Get<Button>("ResToggle").Content=res.enabled?"关闭住宅":"开启住宅";
        if(res.enabled&&!Editing)Get<PasswordBox>("ResPassword").Clear();
    }
    void SaveResidential(){
        string type=Get<RadioButton>("ResTypeHttps").IsChecked==true?"https":
            (Get<RadioButton>("ResTypeSocks").IsChecked==true?"socks5":"http");
        string server=(Get<TextBox>("ResServer").Text??"").Trim();
        string portText=(Get<TextBox>("ResPort").Text??"").Trim();
        int port;
        if(server.Length==0){ShowLocalError("请输入住宅代理服务器地址。");return;}
        if(!Int32.TryParse(portText,out port)||port<1||port>65535){
            ShowLocalError("住宅代理端口应为 1–65535。");return;
        }
        var cmd=Cmd("save_residential");
        if(Editing)cmd["profileId"]=editingProfile==null?"":editingProfile.id;
        cmd["name"]=Get<TextBox>("ResName").Text.Trim();
        bool useXray=type=="http"&&Get<RadioButton>("ResXray").IsChecked==true;
        if(useXray&&!state.residential.xrayAvailable){ShowLocalError("未找到 Xray 内核包，请安装内核或选择 Mihomo。");return;}
        cmd["engine"]=useXray?"xray":"mihomo";
        cmd["type"]=type;cmd["server"]=server;cmd["port"]=port;
        cmd["username"]=(Get<TextBox>("ResUser").Text??"").Trim();
        cmd["password"]=Get<PasswordBox>("ResPassword").Password??"";
        Get<PasswordBox>("ResPassword").Clear();
        Execute(cmd);
    }
    void ToggleResidential(){
        if(state==null||state.residential==null)return;
        var cmd=Cmd("set_residential");
        cmd["enabled"]=!state.residential.enabled;
        Get<PasswordBox>("ResPassword").Clear();
        Execute(cmd);
    }
    void SetResidentialMode(string mode){
        var cmd=Cmd("set_residential_mode");
        cmd["mode"]=mode;
        Execute(cmd);
    }
    void UpdateFirefoxInfo(){
        var ff=state!=null?state.firefox:null;
        string text;
        if(ff==null){
            text="Firefox 个人配置：状态未提供（兼容状态）。";
        }else if(!ff.bound){
            text="Firefox 个人配置：未绑定。";
        }else{
            text="Firefox 个人配置："+(ff.statusLabel??ff.status??"已绑定")+
                " · 已核验="+(ff.verified?"是":"否")+
                " · 已拒绝 "+ff.rejected+" 次"+
                (String.IsNullOrEmpty(ff.lastVerified)?"":(" · 最近核验 "+ff.lastVerified));
            if(!String.IsNullOrEmpty(ff.message))text+=" · "+ff.message;
        }
        text=RedactForDiagnostics(text);
        Get<TextBlock>("AppsFirefoxBinding").Text=text;
        OptionalText("ResFirefoxInfo",ff!=null&&ff.bound?
            RedactForDiagnostics("Firefox · "+(ff.statusLabel??(ff.verified?"已核验":"未核验"))):"");
        if(ff!=null&&ff.bound&&!String.IsNullOrEmpty(ff.directory)){
            string sig=(ff.directory??"")+"|"+(ff.status??"");
            if(sig!=firefoxDirSignature){
                firefoxDirSignature=sig;
                if(!Get<TextBox>("AppsFirefoxDir").IsKeyboardFocusWithin)
                    Get<TextBox>("AppsFirefoxDir").Text=ff.directory??"";
            }
        }
    }
    void UpdateAppsPolicies(){
        var apps=state!=null?state.apps:null;
        if(apps==null&&state!=null&&state.residential!=null)apps=state.residential.apps;
        var rows=new List<AppPolicyRow>();
        var sig=new StringBuilder();
        int missing=0;
        if(apps!=null){
            foreach(var a in apps){
                if(a==null)continue;
                if(a.missing)missing++;
                bool isFf=a.adapter=="firefox";
                string label=String.IsNullOrEmpty(a.policyLabel)?(a.policy=="residential"?"仅住宅 IP":"原订阅规则"):a.policyLabel;
                string display=(a.path??"")+" · "+label;
                if(isFf){
                    display+=" · Firefox 个人配置";
                    if(!String.IsNullOrEmpty(a.directory))display+=" · "+a.directory;
                }
                if(a.missing)display+=" · 路径失效，请恢复默认";
                rows.Add(new AppPolicyRow{Path=a.path??"",Policy=a.policy??"original",Badge=a.missing?"路径失效":label,
                    Display=display,Directory=a.directory??"",Adapter=a.adapter??""});
                sig.Append(a.path).Append('|').Append(a.policy).Append('|').Append(a.missing)
                   .Append('|').Append(a.adapter).Append('|').Append(a.directory).Append(';');
            }
        }
        string key=sig.ToString();
        if(key!=appsPolicySignature){
            appsPolicySignature=key;
            var list=Get<ListBox>("AppsPolicyList");
            string previous="";
            var selected=list.SelectedItem as AppPolicyRow;
            if(selected!=null)previous=selected.Path??"";
            AppPolicyRow target=null;
            foreach(var r in rows)if(String.Equals(r.Path,previous,StringComparison.OrdinalIgnoreCase))target=r;
            rebuildingPolicies=true;
            list.ItemsSource=rows;
            list.SelectedItem=target;
            rebuildingPolicies=false;
        }
        OptionalText("AppsPolicyInfo",missing>0?"有 "+missing+" 个路径失效，请重新选择应用。":"");
    }
    void SaveAppPolicy(){
        string path=(Get<TextBox>("AppsPath").Text??"").Trim().Trim('"');
        if(path.Length==0){ShowAppsProblem("请先选择应用并填写完整 EXE 路径。");return;}
        string policy=Get<RadioButton>("AppsPolicyResidential").IsChecked==true?"residential":"original";
        string directory=(Get<TextBox>("AppsFirefoxDir").Text??"").Trim().Trim('"');
        bool isFirefox=path.EndsWith("\\firefox.exe",StringComparison.OrdinalIgnoreCase)||
                       path.EndsWith("/firefox.exe",StringComparison.OrdinalIgnoreCase);
        if(isFirefox&&policy=="residential"&&directory.Length==0){
            ShowAppsProblem("Firefox 仅住宅 IP 请先选择个人配置目录（含 prefs.js），并完全退出该配置的 Firefox。");
            return;
        }
        var cmd=Cmd("save_app");cmd["path"]=path;cmd["policy"]=policy;
        if(isFirefox&&directory.Length>0)cmd["directory"]=directory;
        Execute(cmd);
    }
    void PickFirefoxDir(){
        try{
            var dlg=new Forms.FolderBrowserDialog();
            dlg.Description="选择 Firefox 个人配置目录（含 prefs.js）";
            dlg.ShowNewFolderButton=false;
            if(dlg.ShowDialog()==Forms.DialogResult.OK){
                Get<TextBox>("AppsFirefoxDir").Text=dlg.SelectedPath??"";
                ShowAppsProblem("");
                UpdateControls();
            }
        }catch(Exception){
            ShowAppsProblem("无法打开目录选择器，请手动输入包含 prefs.js 的完整配置目录。");
        }
    }
    void RemoveAppPolicy(){
        string path=null;
        var row=Get<ListBox>("AppsPolicyList").SelectedItem as AppPolicyRow;
        if(row!=null&&!String.IsNullOrEmpty(row.Path))path=row.Path;
        if(String.IsNullOrEmpty(path))path=(Get<TextBox>("AppsPath").Text??"").Trim().Trim('"');
        if(String.IsNullOrEmpty(path)){ShowAppsProblem("请先选中已保存策略的应用或填写完整 EXE 路径。");return;}
        var cmd=Cmd("remove_app");cmd["path"]=path;
        Execute(cmd);
    }
    void UpdateImportButton(){
        Get<Button>("PageAddHttps").IsEnabled=!busy&&!String.IsNullOrWhiteSpace(Get<TextBox>("PageHttpsUrl").Text);
    }
    void CardClicked(object sender,RoutedEventArgs e){
        var button=e.OriginalSource as Button;
        var row=button!=null?button.DataContext as SubRow:null;
        if(row==null||busy)return;
        string action=button.Tag as string;
        if(action=="more"){
            OpenCardMenu(button,row,false);
            return;
        }
        if(action=="refresh"||(action=="switch"&&!row.Active)){
            var cmd=Cmd(action);cmd["id"]=row.Id;
            Execute(cmd);
        }
    }
    void OpenCardMenu(FrameworkElement anchor,SubRow row,bool atPointer){
        if(busy||renameId!=null)return;
        var menu=new ContextMenu{PlacementTarget=anchor,MinWidth=130,
            Placement=atPointer?System.Windows.Controls.Primitives.PlacementMode.MousePoint:
                System.Windows.Controls.Primitives.PlacementMode.Bottom};
        var rename=new MenuItem{Header="重命名"};
        rename.Click+=(s,e)=>{
            renameId=row.Id;
            Get<Grid>("RenameOverlay").Visibility=Visibility.Visible;
            Get<Grid>("Workspace").IsEnabled=false;
            var field=Get<TextBox>("PageSubName");
            field.Text=row.Name;
            field.Focus();field.SelectAll();
        };
        var remove=new MenuItem{Header="删除订阅",Foreground=BrushOf("#B42318")};
        remove.Click+=(s,e)=>{
            string warning=row.Active&&state.connected?"删除当前订阅会先断开连接。":"";
            if(MessageBox.Show(Win,warning+"确定删除「"+row.Name+"」及本机缓存吗？",
                    "删除订阅",MessageBoxButton.YesNo,MessageBoxImage.Warning,MessageBoxResult.No)!=MessageBoxResult.Yes)return;
            var cmd=Cmd("delete");cmd["id"]=row.Id;
            Execute(cmd);
        };
        menu.Items.Add(rename);menu.Items.Add(new Separator());menu.Items.Add(remove);
        anchor.ContextMenu=menu;
        menu.Closed+=(s,e)=>anchor.ContextMenu=null;
        menu.IsOpen=true;
    }
    void OpenFrontChoice(StFrontChoice choice){
        if(choice==null||choice.nodes==null||choice.nodes.Length==0)return;
        choosingFront=choice;
        Get<TextBlock>("FrontTitle").Text="为 "+choice.name+" 选择住宅前置节点";
        Get<TextBlock>("FrontHint").Text=choice.live
            ?"确认后才切换订阅。取消会保留当前连接和节点。"
            :"已切换订阅，住宅配置已保留。选择一个具体节点即可连接，之后会记住你的选择。";
        Get<Button>("FrontConfirm").Content=choice.live?"选择并切换":"使用此节点";
        Get<Button>("FrontCancel").Content=choice.live?"取消":"稍后选择";
        Get<Grid>("Workspace").IsEnabled=false;
        Get<Grid>("FrontOverlay").Visibility=Visibility.Visible;
        var search=Get<TextBox>("FrontSearch");
        search.Clear();
        FilterFrontChoices();
        search.Focus();
    }
    void FilterFrontChoices(){
        if(choosingFront==null)return;
        var term=Get<TextBox>("FrontSearch").Text.Trim();
        var rows=new List<string>();
        foreach(string name in choosingFront.nodes)
            if(name.IndexOf(term,StringComparison.OrdinalIgnoreCase)>=0)rows.Add(name);
        var list=Get<ListBox>("FrontChoices");
        list.ItemsSource=rows;
        list.SelectedIndex=-1;
        Get<Button>("FrontConfirm").IsEnabled=false;
        Get<TextBlock>("FrontCount").Text=rows.Count+" 个节点";
        Get<TextBlock>("FrontEmpty").Visibility=rows.Count==0?Visibility.Visible:Visibility.Collapsed;
    }
    void CloseFrontChoice(){
        choosingFront=null;
        Get<Grid>("FrontOverlay").Visibility=Visibility.Collapsed;
        Get<Grid>("Workspace").IsEnabled=true;
        Get<ListBox>("FrontChoices").ItemsSource=null;
        Get<TextBox>("FrontSearch").Clear();
    }
    void ConfirmFrontChoice(){
        var request=choosingFront;
        var node=Get<ListBox>("FrontChoices").SelectedItem as string;
        if(request==null||node==null||busy)return;
        CloseFrontChoice();
        var cmd=Cmd(request.live?"switch":"set_front");
        if(request.live){
            cmd["id"]=request.id;cmd["front"]=node;cmd["frontRevision"]=request.revision;
        }else{
            cmd["node"]=node;cmd["atlasRevision"]=request.revision;
        }
        Execute(cmd);
    }
    void CloseRename(){
        renameId=null;
        Get<Grid>("RenameOverlay").Visibility=Visibility.Collapsed;
        Get<Grid>("Workspace").IsEnabled=true;
        Get<TextBox>("PageSubName").Clear();
        Get<TextBox>("PageHttpsUrl").Focus();
    }
    void SaveRename(){
        string name=Get<TextBox>("PageSubName").Text.Trim();
        if(renameId==null||busy||name.Length==0)return;
        var cmd=Cmd("rename");cmd["name"]=name;cmd["id"]=renameId;
        CloseRename();
        Execute(cmd);
    }
    void BrowsePageFile(){
        var dlg=new OpenFileDialog{Title="导入本地 Clash / Mihomo 配置",CheckFileExists=true,
            Filter="Clash 配置 (*.yaml;*.yml)|*.yaml;*.yml|所有文件 (*.*)|*.*"};
        if(dlg.ShowDialog(Win)!=true)return;
        var cmd=Cmd("import");cmd["source"]=dlg.FileName;
        Execute(cmd);
    }
    void AddPageHttps(){
        string url=(Get<TextBox>("PageHttpsUrl").Text??"").Trim();
        if(url.Length==0){ShowLocalError("请输入 HTTPS 订阅地址。");return;}
        var cmd=Cmd("add_https");cmd["url"]=url;
        Get<TextBox>("PageHttpsUrl").Clear();
        Execute(cmd);
    }
    StGroup PageSelectedGroupDef(){
        if(state==null||state.groups==null)return null;
        foreach(var g in state.groups)if(g.name==pageSelectedGroup)return g;
        return null;
    }
    NodeRow PageSelectedNodeRow(){
        return Get<ListBox>("PageNodes").SelectedItem as NodeRow;
    }
    void RebuildPageGroups(bool force){
        var rows=new List<GroupRow>();
        var sig=new StringBuilder();
        if(state!=null&&state.groups!=null){
            foreach(var g in state.groups){
                rows.Add(new GroupRow{Name=g.name,Detail=g.readOnly?"自动 · 只读":"手动选择",Display=g.name+(g.readOnly?"（自动·只读）":"")});
                sig.Append(g.name).Append('|').Append(g.readOnly).Append(';');
            }
        }
        var list=Get<ListBox>("PageGroups");
        string key=sig.ToString();
        bool changed=key!=pageGroupsSignature;
        if(changed){
            pageGroupsSignature=key;
            GroupRow target=null;
            foreach(var r in rows)if(r.Name==pageSelectedGroup)target=r;
            if(target==null&&rows.Count>0)target=rows[0];
            rebuildingPageGroups=true;
            list.ItemsSource=rows;
            list.SelectedItem=target;
            rebuildingPageGroups=false;
            pageSelectedGroup=target==null?"":target.Name;
            if(target==null)pageSelectedNode="";
        }
        RebuildPageNodes(changed||force);
    }
    void UpdatePageNodes(){
        if(Get<StackPanel>("NodesPage")!=null)RebuildPageGroups(false);
    }
    void RebuildPageNodes(bool force){
        var group=PageSelectedGroupDef();
        string query=Get<TextBox>("PageNodeFilter").Text.Trim();
        var rows=new List<NodeRow>();
        var sig=new StringBuilder();
        if(group!=null){
            sig.Append(group.name).Append('|').Append(group.readOnly).Append('|')
               .Append(group.now).Append('|').Append(state!=null&&state.connected).Append('|');
            if(group.members!=null){
                foreach(var node in group.members){
                    if(query.Length>0&&node.IndexOf(query,StringComparison.OrdinalIgnoreCase)<0)continue;
                    var delay=FindDelay(node);
                    if(speedPrefs.Hide&&Failed(delay)&&node!=group.now)continue;
                    string prefix=node==group.now?"● ":"○ ";
                    string text=prefix+node;
                    if(node==group.now)text+="  · 当前";
                    if(delay!=null&&!String.IsNullOrEmpty(delay.text))text+="  · "+delay.text;
                    var row=MakeNode(node,text,node==group.now,delay);
                    if(leavesForSpeed.Contains(node))row.Star=Favorite(node)?"★":"☆";
                    rows.Add(row);
                    sig.Append(node).Append(':').Append(delay==null?"":delay.state+delay.text).Append(';');
                }
            }
        }
        var list=Get<ListBox>("PageNodes");
        Get<TextBlock>("PageNoMatches").Visibility=Show(group!=null&&(query.Length>0||speedPrefs.Hide)&&rows.Count==0);
        string key=sig.ToString();
        OptionalText("PageDelayInfo",DelayProgress());
        if(!force&&key==pageNodesSignature)return;
        pageNodesSignature=key;
        rebuildingPageNodes=true;
        rows=OrderNodes(rows);
        list.ItemsSource=rows;
        rebuildingPageNodes=false;
        NodeRow target=null;
        foreach(var r in rows)if(r.Node==pageSelectedNode)target=r;
        if(target==null&&group!=null&&!String.IsNullOrEmpty(group.now)){
            foreach(var r in rows)if(r.Node==group.now){target=r;break;}
        }
        if(target==null&&rows.Count>0)target=rows[0];
        pageSelectedNode=target==null?"":target.Node;
        rebuildingPageNodes=true;
        list.SelectedItem=target;
        rebuildingPageNodes=false;
    }
    string DelayProgress(){
        if(state==null||state.delayRun==null||state.delayRun.total==0)return "";
        var run=state.delayRun;
        string count=run.done+"/"+run.total;
        if(run.active)return "正在测速 "+count;
        if(run.cancelled)return "测速已取消 · 已完成 "+count;
        if(run.done<run.total)return "";
        int ok=0,timeout=0,failed=0;
        foreach(var d in state.delays){
            if(d.state=="ok")ok++;
            else if(d.state=="timeout")timeout++;
            else if(d.state=="error")failed++;
        }
        return (run.speed?"节点测速":"测速完成")+" · 成功 "+ok+" · 超时 "+timeout+" · 失败 "+failed;
    }
    void ApplyPageNode(){
        var group=PageSelectedGroupDef();
        NodeRow row=PageSelectedNodeRow();
        if(group==null||group.readOnly||row==null||String.IsNullOrEmpty(pageSelectedNode))return;
        var cmd=Cmd("select");cmd["group"]=group.name;cmd["node"]=pageSelectedNode;
        if(state.atlas!=null)cmd["atlasRevision"]=state.atlas.revision;
        Execute(cmd);
    }
    void TestPageGroup(){
        var group=PageSelectedGroupDef();
        if(group==null)return;
        string url=(Get<TextBox>("PageDelayUrl").Text??"").Trim();
        if(!url.StartsWith("http://",StringComparison.OrdinalIgnoreCase)&&
           !url.StartsWith("https://",StringComparison.OrdinalIgnoreCase)){
            ShowLocalError("测速地址应为 http 或 https 地址。");
            return;
        }
        var cmd=Cmd("delay");cmd["group"]=group.name;cmd["url"]=url;
        Execute(cmd);
    }
    void DiscoverApps(){
        if(appsLoading)return;
        appsLoading=true;
        Get<TextBlock>("AppsCount").Text="正在读取应用…";
        UpdateControls();
        Thread worker=new Thread(new ThreadStart(delegate{
            List<AppEntry> found=null;
            Exception failure=null;
            try{found=discover()??new List<AppEntry>();}catch(Exception ex){failure=ex;}
            try{
                Win.Dispatcher.BeginInvoke(new Action(delegate{
                    if(closing)return;
                    appsLoading=false;
                    appsCatalog=DedupeApps(found??new List<AppEntry>());
                    ApplyAppsFilter();
                    if(failure!=null)ShowAppsProblem("读取本机应用失败，可使用「选择 EXE…」手动选择完整路径。");
                    else if(appsCatalog.Count==0)ShowAppsProblem("未找到应用，请手动选择 EXE。");
                    else ShowAppsProblem("");
                    UpdateHomeSummary();
                    UpdateControls();
                }));
            }catch(Exception){}
        }));
        worker.IsBackground=true;
        worker.Start();
    }
    static List<AppEntry> DedupeApps(List<AppEntry> input){
        var result=new List<AppEntry>();
        var seen=new Dictionary<string,AppEntry>(StringComparer.OrdinalIgnoreCase);
        foreach(var entry in input){
            if(entry==null)continue;
            string key;
            if(!String.IsNullOrEmpty(entry.Exe)){
                string normalized=entry.Exe;
                try{normalized=Path.GetFullPath(entry.Exe);}catch(Exception){}
                key="exe:"+normalized;
            }else{
                key="folder:"+(entry.Folder??"")+"|"+(entry.Name??"");
            }
            AppEntry existing;
            if(seen.TryGetValue(key,out existing)){
                // Merge aliases so every source spelling remains searchable.
                if(!String.IsNullOrEmpty(entry.Name)){
                    try{existing.aliases=(existing.aliases??"")+" "+entry.Name;}catch(Exception){}
                }
                continue;
            }
            seen[key]=entry;
            result.Add(entry);
        }
        return result;
    }
    void ApplyAppsFilter(){
        var list=Get<ListBox>("AppsList");
        if(list==null)return;
        string query=(Get<TextBox>("AppsSearch").Text??"").Trim();
        var rows=new List<AppEntry>();
        if(query.Length==0)rows.AddRange(appsCatalog);
        else{
            foreach(var entry in appsCatalog)if(entry!=null&&entry.Matches(query))rows.Add(entry);
            rows.Sort(delegate(AppEntry a,AppEntry b){
                int sa=a.Score(query), sb=b.Score(query);
                if(sa!=sb)return sb.CompareTo(sa);
                return StringComparer.CurrentCultureIgnoreCase.Compare(a.Name??"",b.Name??"");
            });
        }
        rebuildingApps=true;
        list.ItemsSource=rows;
        rebuildingApps=false;
        Get<TextBlock>("AppsCount").Text=query.Length==0
            ?("共 "+appsCatalog.Count+" 个应用")
            :("匹配 "+rows.Count+" / 共 "+appsCatalog.Count+" 个应用");
        UpdateControls();
    }
    void ShowAppsProblem(string text){
        var label=Get<TextBlock>("AppsProblem");
        label.Text=text??"";
        label.Visibility=String.IsNullOrEmpty(text)?Visibility.Collapsed:Visibility.Visible;
    }
    void SelectAppEntry(AppEntry entry){
        if(entry==null)return;
        if(!String.IsNullOrEmpty(entry.Exe)){
            if(File.Exists(entry.Exe)){
                Get<TextBox>("AppsPath").Text=entry.Exe;
                Get<TextBlock>("AppsSelectedPath").Text="已选择完整路径："+entry.Exe;
                Get<TextBlock>("AppsStatus").Text="来源："+(entry.Source??"本机应用");
                ShowAppsProblem("");
            }else{
                Get<TextBox>("AppsPath").Text=entry.Exe;
                Get<TextBlock>("AppsSelectedPath").Text="路径已失效："+entry.Exe;
                ShowAppsProblem("该应用路径不存在或已失效，请用「选择 EXE…」或「使用此路径」重新选择完整 EXE 路径。");
                Get<TextBlock>("AppsStatus").Text="";
            }
        }else{
            string folder=entry.Folder??"";
            Get<TextBox>("AppsPath").Text=folder;
            Get<TextBlock>("AppsSelectedPath").Text=String.IsNullOrEmpty(folder)?"该入口未提供可选择的 EXE":("目录："+folder+"（需手动选择 EXE）");
            ShowAppsProblem("该入口未提供唯一 EXE，请使用「选择 EXE…」或「使用此路径」选择完整路径。");
            Get<TextBlock>("AppsStatus").Text="";
        }
        UpdateControls();
    }
    void PickAppExe(){
        var dlg=new OpenFileDialog();
        dlg.Title="选择应用程序 EXE";
        dlg.Filter="应用程序 (*.exe)|*.exe|所有文件 (*.*)|*.*";
        dlg.CheckFileExists=true;
        if(dlg.ShowDialog(Win)==true){
            Get<TextBox>("AppsPath").Text=dlg.FileName;
            UseManualAppPath();
        }
    }
    void UseManualAppPath(){
        string raw=(Get<TextBox>("AppsPath").Text??"").Trim().Trim('"');
        if(raw.Length==0){ShowAppsProblem("请输入或选择应用 EXE 完整路径。");return;}
        if(!Regex.IsMatch(raw,@"^[A-Za-z]:[\\/]")){
            ShowAppsProblem("请选择本机 EXE 的完整路径。");
            return;
        }
        string full=null;
        try{
            full=Path.GetFullPath(raw);
            var drive=new DriveInfo(Path.GetPathRoot(full));
            if(drive.DriveType!=DriveType.Fixed&&drive.DriveType!=DriveType.Removable){
                ShowAppsProblem("请选择本机或移动存储中的 EXE 文件。");return;
            }
        }catch(Exception){ShowAppsProblem("应用路径格式无效。");return;}
        if(!full.EndsWith(".exe",StringComparison.OrdinalIgnoreCase)){
            ShowAppsProblem("应用路径必须是 .exe 文件。");
            Get<TextBlock>("AppsSelectedPath").Text="路径无效："+full;
            return;
        }
        if(!File.Exists(full)){
            ShowAppsProblem("该应用路径不存在或已失效，请重新选择完整 EXE 路径。");
            Get<TextBlock>("AppsSelectedPath").Text="路径已失效："+full;
            return;
        }
        Get<TextBox>("AppsPath").Text=full;
        Get<TextBlock>("AppsSelectedPath").Text="已选择完整路径："+full;
        Get<TextBlock>("AppsStatus").Text="手动选择";
        ShowAppsProblem("");
        UpdateControls();
    }
    public void OpenSource(string path){
        Get<TextBox>("SourcePath").Text=path??"";
    }
    public void ApplyState(StState next){
        snapshotAge.Restart();
        expired=false;
        if(next==null)next=new StState{error="本机后台返回空结果。",status="error"};
        state=next;
        if(state.groups==null)state.groups=new StGroup[0];
        if(state.delays==null)state.delays=new StDelay[0];
        if(state.delayRun==null)state.delayRun=new StDelayRun();
        if(state.subscriptions==null)state.subscriptions=new StSub[0];
        AcceptSpeeds();
        if(state.source!=null&&state.source.path!=null
                &&(state.source.kind==null||state.source.kind=="local")
                &&state.source.path!=lastSourcePath){
            lastSourcePath=state.source.path;
            Get<TextBox>("SourcePath").Text=lastSourcePath;
        }
        UpdateBanner();
        UpdateStatus();
        UpdateSource();
        UpdateListen();
        UpdateSystemProxy();
        UpdateSubscriptions(next.importedId);
        UpdateModes();
        UpdateUsageTraffic();
        UpdateHomeSummary();
        RebuildGroups();
        UpdatePageNodes();
        UpdateDiagnostics();
        UpdateSettings();
        UpdateSessionChanged();
        UpdateResidential();
        UpdateAppsPolicies();
        UpdateFirefoxInfo();
        UpdateTray();
        UpdateNav();
        UpdateControls();
        UpdateClock();
        RenderSpeed();
        if(state.source!=null&&state.atlas!=null&&state.atlas.revision!=lastSpeedRoute){
            lastSpeedRoute=state.atlas.revision;
            RequestVisibleSpeeds();
        }
    }
    string lastSpeedRoute;
    public void RefreshState(){
        if(!Busy)Execute(Cmd("read"));
    }
    public void Execute(Dictionary<string,object> cmd){
        if(closing||busy)return;
        string action=(string)cmd["action"];
        if(refreshing){
            // A timer read must never discard a user click or race its response.
            if(action!="read"){queued=cmd;busy=true;UpdateControls();}
            return;
        }
        if(autoRefresh){
            cmd["watch"]=new {ip=speedPrefs.MapIP,nodes=speedPrefs.Failover,subscriptions=speedPrefs.FailoverSubs};
        }
        if(action=="delay_cancel")pauseSpeedUntil=DateTime.UtcNow.AddMinutes(5);
        refreshing=action=="read"||(action=="speed"&&cmd.ContainsKey("auto")&&true.Equals(cmd["auto"]));
        busy=!refreshing;
        if(busy)UpdateControls();
        requests.Add(delegate {
            StState reply;
            try{reply=invoke(cmd);}
            catch(Exception){reply=new StState{error="无法调用本机后台。",status="error"};}
            Win.Dispatcher.BeginInvoke(new Action(delegate {
                if(closing)return;
                busy=refreshing=false;
                if(action=="switch"||action=="add_https"||action=="delete"){
                    if(reply!=null&&String.IsNullOrEmpty(reply.error)){
                        importFailed=false;
                        lastSourcePath="";
                    }
                }
                if(action=="import"){
                    importFailed=reply==null||!String.IsNullOrEmpty(reply.error);
                    if(!importFailed)lastSourcePath="";
                }
                if(action=="read"&&reply!=null&&reply.status!="error"&&String.IsNullOrEmpty(reply.error)
                    &&reply.systemProxy!=null&&reply.systemProxy.status!="unverified")
                    lastRead=DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss");
                if(action=="repair_recovery"||action=="repair_system_proxy"||action=="disconnect")networkSummary=null;
                if(reply!=null&&reply.connected&&String.IsNullOrEmpty(reply.error)&&
                   (action=="proxy_confirm"||((action=="connect"||action=="switch_takeover")&&cmd.ContainsKey("takeover")))){
                    string requested=action=="proxy_confirm"?"system":cmd["takeover"] as string;
                    if(requested==ActiveTakeover(reply))RememberTakeover(requested);
                }
                ApplyState(reply);
                if((action=="switch"||action=="connect")&&reply!=null&&reply.frontChoice!=null)
                    OpenFrontChoice(reply.frontChoice);
                if(action=="save_residential"&&Editing){
                    if(reply!=null&&String.IsNullOrEmpty(reply.error)&&reply.residential!=null&&reply.residential.configured)CloseEditor();
                    else Get<TextBlock>("FormError").Text=RedactForDiagnostics(state.error??"保存失败，请检查配置。");
                }
                bool cleanup=action=="disconnect"||action=="repair_system_proxy";
                bool unknown=cleanup&&(reply==null||reply.systemProxy==null||
                                      !String.IsNullOrEmpty(reply.error));
                if(trayDisconnectRequested&&cleanup){
                    trayDisconnectRequested=false;
                    bool blocked=state!=null&&(state.connected||
                        (state.systemProxy!=null&&(state.systemProxy.repairRequired||state.systemProxy.confirmRequired)));
                    if(blocked||unknown){
                        RestoreWindow(true);
                    }else if(TrayAvailable){
                        NotifyShell(NimModify,NifInfo,"已断开本机端口并保持运行。");
                    }
                }
                if(exitRequested){
                    bool blocked=state!=null&&(state.connected||
                        (state.systemProxy!=null&&(state.systemProxy.repairRequired||state.systemProxy.confirmRequired)));
                    if(!cleanup&&HasLiveSession()){
                        Execute(Cmd("disconnect"));
                    }else if(unknown||(cleanup&&blocked)){
                        exitRequested=false;
                        explicitExit=false;
                        CancelUpdateExit();
                        if(trayHidden||autoRefresh)RestoreWindow(true);
                    }else{
                        exitRequested=false;
                        Win.Close();
                    }
                    return;
                }
                var next=queued;queued=null;
                if(next!=null)Execute(next);
            }));
        });
    }
    void DismissNotice(){
        if(!noticeTimer.IsEnabled)return;
        noticeTimer.Stop();
        Get<Border>("Banner").Visibility=Visibility.Collapsed;
    }
    void ShowLocalError(string text){
        noticeTimer.Stop();
        if(Editing)Get<TextBlock>("FormError").Text=RedactForDiagnostics(text);
        var banner=Get<Border>("Banner");
        var label=Get<TextBlock>("BannerText");
        banner.Background=BrushOf("#FDECEA");
        label.Foreground=BrushOf("#AE3C2D");
        label.Text=text;
        banner.Visibility=Visibility.Visible;
    }
    void UpdateBanner(){
        var banner=Get<Border>("Banner");
        var label=Get<TextBlock>("BannerText");
        bool changed=lastNotice!=state.notice;
        lastNotice=state.notice;
        bool requiresAction=(state.systemProxy!=null&&(state.systemProxy.confirmRequired||state.systemProxy.repairRequired))
            ||(state.recovery!=null&&state.recovery.required);
        if(!String.IsNullOrEmpty(state.error)){
            noticeTimer.Stop();
            banner.Background=BrushOf("#FDECEA");
            label.Foreground=BrushOf("#AE3C2D");
            label.Text=RedactForDiagnostics(state.error);
            banner.Visibility=Visibility.Visible;
        }else if(!String.IsNullOrEmpty(state.notice)&&state.status!="idle"&&
                 (changed||noticeTimer.IsEnabled||requiresAction)){
            if(changed||requiresAction)noticeTimer.Stop();
            if(!requiresAction&&!noticeTimer.IsEnabled)noticeTimer.Start();
            banner.Background=BrushOf("#E8F6EF");
            label.Foreground=BrushOf("#1E7A55");
            label.Text=RedactForDiagnostics(state.notice);
            banner.Visibility=Visibility.Visible;
        }else{
            noticeTimer.Stop();
            banner.Visibility=Visibility.Collapsed;
        }
    }
    void UpdateStatus(){
        string text,color;
        if(expired){text="状态无法确认";color="#9C561E";}
        else if(state.connected){text=state.tunActive?"TUN 已连接":"已连接本机端口";color="#10B981";}
        else if(state.status=="error"){text="未连接 · 出错";color="#EF4444";}
        else if(state.status=="imported"){text="已导入 · 未连接";color="#2563EB";}
        else{text="未连接";color="#EF4444";}
        bool active=state.connected&&!expired;
        Get<Border>("StatusChip").Background=BrushOf(active?"#DDF7EF":expired||state.status=="error"?"#FFF1E9":"#EAF1FF");
        Get<TextBlock>("StatusText").Foreground=BrushOf(active?"#087561":expired||state.status=="error"?"#9C461E":"#466289");
        Get<System.Windows.Shapes.Ellipse>("StatusDot").Fill=BrushOf(!expired&&!active&&state.status!="error"?"#647B9B":color);
        Get<TextBlock>("StatusText").Text=text;
        RenderDashboard();
    }
    static string FormatBytes(double value,bool binaryUnits=false){
        if(value<1024)return ((long)value).ToString()+" B";
        if(value<1024*1024)return (value/1024.0).ToString("0.0")+(binaryUnits?" KiB":" KB");
        if(value<1024*1024*1024)return (value/(1024.0*1024.0)).ToString("0.0")+(binaryUnits?" MiB":" MB");
        return (value/(1024.0*1024.0*1024.0)).ToString("0.00")+(binaryUnits?" GiB":" GB");
    }
    void UpdateSource(){
        if(state.source!=null){
            var hash=state.source.sha256??"";
            if(hash.Length>12)hash=hash.Substring(0,12)+"…";
            string head=(state.source.kind=="https")
                ?("HTTPS 订阅："+(state.source.name??state.source.display??""))
                :("本地 YAML："+(state.source.name??""));
            Get<TextBlock>("SourceInfo").Text=head+" · "+
                state.source.size.ToString("N0")+" 字节 · SHA-256 "+hash;
        }else{
            Get<TextBlock>("SourceInfo").Text="尚未选择订阅";
        }
    }
    void BindSubscriptions(ListBox list,TextBox name,List<SubRow> rows,ref string selectedId,
                           ref bool rebuilding,string importedId){
        var previous=list.SelectedItem as SubRow;
        string wanted=String.IsNullOrEmpty(importedId)?selectedId:importedId;
        var target=rows.Find(r=>r.Id==wanted)??rows.Find(r=>r.Id==state.activeId)
            ??(rows.Count>0?rows[0]:null);
        selectedId=target!=null?target.Id:"";
        if(previous==null||previous.Id!=selectedId||name.Text==previous.Name||!String.IsNullOrEmpty(importedId))
            name.Text=target!=null?target.Name:"";
        rebuilding=true;
        try{
            list.ItemsSource=rows;
            list.SelectedItem=target;
            if(target!=null&&!String.IsNullOrEmpty(importedId))list.ScrollIntoView(target);
        }finally{rebuilding=false;}
    }
    void UpdateSubscriptions(string importedId=null){
        lastSubscriptionMinute=DateTime.UtcNow.Ticks/TimeSpan.TicksPerMinute;
        var subs=state.subscriptions??new StSub[0];
        var rows=new List<SubRow>();
        var sig=new StringBuilder();
        foreach(var sub in subs){
            if(sub==null)continue;
            string display=sub.name??"";
            if(sub.active)display+=" · 当前";
            if(sub.pending)display+=" · 刷新待重连";
            display+=" · "+((sub.kind=="https")?"HTTPS":"本地");
            if(sub.refreshStatus=="error")display+=" · 刷新失败";
            string usageLine=(sub.usage!=null)?FormatUsage(sub.usage):(sub.usageText??"");
            if(!String.IsNullOrEmpty(usageLine))display+=" · "+usageLine;
            var row=SubscriptionCard(sub,usageLine);
            row.Display=display;
            row.Detail=(sub.active?"当前 · ":"")+(sub.pending?"刷新待重连 · ":"")+(row.Failed?"刷新失败":usageLine);
            rows.Add(row);
            sig.Append(sub.id).Append('|').Append(sub.name).Append('|')
               .Append(sub.active).Append('|').Append(sub.pending).Append('|')
               .Append(sub.refreshStatus).Append('|').Append(row.Updated).Append('|').Append(row.Hint).Append(';');
        }
        var list=Get<ListBox>("Subscriptions");
        string key=sig.ToString();
        if(key!=subSignature||!String.IsNullOrEmpty(importedId)){
            subSignature=key;
            BindSubscriptions(list,Get<TextBox>("SubName"),rows,ref selectedSubId,ref rebuildingSubs,importedId);
            var cards=Get<ItemsControl>("PageSubscriptions");
            cards.ItemsSource=rows;
            if(!String.IsNullOrEmpty(importedId)&&page=="subscriptions"){
                int index=rows.FindIndex(r=>r.Id==importedId);
                if(index>=0)Win.Dispatcher.BeginInvoke(new Action(delegate{
                    var card=cards.ItemContainerGenerator.ContainerFromIndex(index) as FrameworkElement;
                    if(card!=null)card.BringIntoView();
                }),DispatcherPriority.Loaded);
            }
        }
        SubRow selected=null;
        foreach(var r in rows)if(r.Id==selectedSubId)selected=r;
        if(selected==null){
            Get<TextBlock>("SubInfo").Text="尚未选择订阅。";
        }else{
            StSub info=null;
            foreach(var foundSub in subs)if(foundSub!=null&&foundSub.id==selected.Id)info=foundSub;
            if(info!=null){
                string text="已选："+(info.name??"")+" · "+((info.kind=="https")?"HTTPS":"本地")+" · "+
                    ((info.updatedAt??"")==""?"尚未更新":"更新 "+(info.updatedAt??""));
                if(!String.IsNullOrEmpty(info.refreshError))text+=" · 最近失败："+info.refreshError;
                if(info.pending)text+=" · 已刷新，重新连接后生效";
                Get<TextBlock>("SubInfo").Text=text;
            }
        }
    }
    static SubRow SubscriptionCard(StSub sub,string usage){
        var u=sub.usage;
        bool known=u!=null&&u.known,hasTotal=known&&u.total>0;
        string origin=sub.kind=="https"?"HTTPS 订阅":"本地 YAML";
        Uri address;
        if(sub.kind=="https"&&Uri.TryCreate(sub.display,UriKind.Absolute,out address)&&
           address.Scheme=="https"&&!Regex.IsMatch(address.Host,@"[a-zA-Z0-9_-]{24,}"))
            origin=address.Host;
        string updated="尚未更新",exact="";
        DateTimeOffset stamp;
        if(DateTimeOffset.TryParse(sub.updatedAt,out stamp)){
            var age=DateTimeOffset.UtcNow-stamp;
            exact=stamp.ToLocalTime().ToString("yyyy-MM-dd HH:mm zzz");
            updated=age.TotalMinutes<1?"刚刚更新":age.TotalHours<1?((int)age.TotalMinutes)+" 分钟前":
                age.TotalDays<1?((int)age.TotalHours)+" 小时前":stamp.ToLocalTime().ToString("yyyy-MM-dd");
        }
        bool failed=sub.refreshStatus=="error";
        string expire=ExpiryLocal(u);
        return new SubRow{Id=sub.id??"",Name=sub.name??"",Active=sub.active,Failed=failed,
            Badge=sub.kind=="https"?"HTTPS":"YAML",Updated=updated,
            Origin=failed?"刷新失败 · 上次数据":sub.pending?"已刷新 · 待重连":origin,
            Quota=known?FormatQuota(u.used)+(hasTotal?" / "+FormatQuota(u.total):" 已用"):"额度未知",
            Expiry=expire.Length>=10?expire.Substring(0,10)+" 到期":"到期未知",
            Fraction=hasTotal?Math.Min(1.0,Math.Max(0.0,(double)u.used/u.total)):0,
            Hint=sub.name+" · "+origin+"\n"+usage+(exact==""?"":"\n更新于 "+exact)+
                 (failed?"\n"+RedactForDiagnostics(sub.refreshError):"")};
    }
    void UpdateModes(){
        string mode=state.mode??"rule";
        updatingMode=true;
        Get<RadioButton>("ModeRule").IsChecked=(mode=="rule");
        Get<RadioButton>("ModeGlobal").IsChecked=(mode=="global");
        Get<RadioButton>("ModeDirect").IsChecked=(mode=="direct");
        updatingMode=false;
        string front=String.IsNullOrEmpty(state.front)?"（未选择节点）":state.front;
        if(mode=="global"){
            Get<TextBlock>("ModeInfo").Text="TCP 请求经节点 "+front+"，本机回环与私网直连，其他流量拒绝。";
        }else if(mode=="direct"){
            Get<TextBlock>("ModeInfo").Text="直连：普通请求直接送往 DIRECT；内核始终保持 rule。";
        }else{
            Get<TextBlock>("ModeInfo").Text="规则：按当前订阅的规则分流；内核始终保持 rule。全局节点："+front+"。";
        }
        if(state.residential!=null&&state.residential.enabled)
            Get<TextBlock>("ModeInfo").Text=Get<TextBlock>("ModeInfo").Text+" 住宅已开启：普通模式已暂停，以上为保存的普通模式。";
    }
    static string FormatQuota(long bytes){
        return FormatBytes(bytes,true);
    }
    static string ExpiryLocal(StUsage usage){
        if(usage!=null&&usage.expire>0&&usage.expire<253402214400L)
            return new DateTime(1970,1,1,0,0,0,DateTimeKind.Utc).AddSeconds(usage.expire)
                .ToLocalTime().ToString("yyyy-MM-dd HH:mm zzz");
        return usage==null?"":usage.expireText??"";
    }
    static string FormatUsage(StUsage usage){
        string expiry=ExpiryLocal(usage);
        if(usage==null||!usage.known){
            return "未知"+(!String.IsNullOrEmpty(expiry)?" · 到期 "+expiry:"");
        }
        var parts=new List<string>();
        parts.Add("已用 "+FormatQuota(usage.used));
        parts.Add(usage.total>0?("总量 "+FormatQuota(usage.total)):"总量 未知");
        parts.Add(usage.remainingKnown?("剩余 "+FormatQuota(usage.remaining)):"剩余 未知");
        parts.Add("到期 "+(String.IsNullOrEmpty(expiry)?"未知":expiry));
        return String.Join(" · ",parts.ToArray());
    }
    void UpdateUsageTraffic(){
        Get<TextBlock>("UsageInfo").Text="服务商额度："+FormatUsage(state.usage);
        string realtime="实时流量：未知";
        string session="会话统计：未知";
        var traffic=state.traffic;
        if(traffic!=null&&traffic.realtime!=null&&traffic.realtime.known){
            realtime="实时流量：↑"+FormatBytes(traffic.realtime.up)+"/s ↓"+FormatBytes(traffic.realtime.down)+"/s";
        }
        if(traffic!=null&&traffic.session!=null&&traffic.session.known){
            session="会话统计：↑"+FormatBytes(traffic.session.upload)+" ↓"+FormatBytes(traffic.session.download)+
                "（合计 "+FormatBytes(traffic.session.total)+"）";
        }
        Get<TextBlock>("TrafficInfo").Text=realtime+" · "+session;
    }
    void UpdateListen(){
        if(state.connected){
            Get<TextBlock>("ListenInfo").Text=(state.message??"")+" 内核 "+(state.coreVersion??"")+" · PID "+state.pid+"。";
        }else{
            Get<TextBlock>("ListenInfo").Text=String.IsNullOrEmpty(state.message)?"未连接。":state.message;
        }
    }
    static bool NeedsProxyCheck(StSysProxy sp){
        return sp!=null&&(sp.status=="external_detected"||sp.status=="unverified");
    }
    static string ActiveTakeover(StState current){
        if(current.tunActive)return "tun";
        var sp=current.systemProxy;
        if(sp==null||sp.confirmRequired||sp.repairRequired||NeedsProxyCheck(sp))return "";
        return sp.applied?"system":"local";
    }
    void RememberTakeover(string mode){
        if(speedPrefs.Takeover==mode)return;
        speedPrefs.Takeover=mode;
        SaveSpeedSettings();
    }
    void UpdateSystemProxy(){
        var sp=state.systemProxy;
        bool applied=sp!=null&&sp.applied;
        bool confirm=sp!=null&&sp.confirmRequired;
        if(state.tunActive){
            Get<RadioButton>("TakeoverTun").IsChecked=true;
        }else if(applied||confirm||NeedsProxyCheck(sp)){
            Get<RadioButton>("TakeoverSystem").IsChecked=true;
        }else if(state.connected){
            Get<RadioButton>("TakeoverLocal").IsChecked=true;
        }else{
            string choice=speedPrefs.Takeover=="local"?"Local":
                speedPrefs.Takeover=="tun"&&state.supportsTun?"Tun":"System";
            Get<RadioButton>("Takeover"+choice).IsChecked=true;
        }
        string text;
        if(state.tunActive&&!confirm){
            text="TUN 已连接，未修改系统代理。";
        }else if(!state.connected&&(sp==null||sp.status=="idle")&&state.status!="error"){
            text="未连接，尚未接管系统代理。";
        }else if(sp==null){
            text=state.status=="error"?"无法确认系统代理状态，请刷新或检查恢复记录。":"系统代理：手动代理，未修改系统设置。";
        }else if(sp.applied){
            text="系统代理已接管："+(sp.plannedAddress??"")+"（原状态："+(sp.originalSummary??sp.existing??"")+"）。";
        }else if(sp.confirmRequired){
            text=String.IsNullOrEmpty(sp.message)?"确认后才会写入系统代理；取消不改动系统设置。":sp.message;
        }else if(sp.repairRequired||sp.status=="repair_required"||sp.status=="record_error"){
            text="系统代理需要修复："+(String.IsNullOrEmpty(sp.message)?(sp.error??""):sp.message)+
                " 请点击「修复系统代理」。";
        }else if(sp.external||sp.status=="external"||sp.status=="external_detected"){
            text=String.IsNullOrEmpty(sp.message)?"系统代理已被外部修改，外部值将保留。":sp.message;
        }else if(sp.status=="restricted"||sp.status=="unsupported"||sp.status=="unverified"){
            text=String.IsNullOrEmpty(sp.message)?(sp.error??"系统代理不可接管。"):sp.message;
        }else if(sp.status=="failed"){
            text=String.IsNullOrEmpty(sp.message)?(sp.error??"系统代理接管失败，原值已恢复。"):sp.message;
        }else if(sp.status=="restored"){
            text=String.IsNullOrEmpty(sp.message)?"已恢复系统代理原值。":sp.message;
        }else if(sp.status=="external"){
            text=String.IsNullOrEmpty(sp.message)?"外部系统代理已保留。":sp.message;
        }else if(sp.status=="cancelled"){
            text=String.IsNullOrEmpty(sp.message)?"已取消接管系统代理，仅保持本机端口。":sp.message;
        }else{
            text="系统代理：手动代理，未修改系统设置。";
        }
        if(state.connected&&NeedsProxyCheck(sp))text+=" 点击「系统代理」可重新核验并尝试接管。";
        Get<TextBlock>("ProxyInfo").Text=RedactForDiagnostics(text);
    }
    StGroup SelectedGroupDef(){
        if(state==null||state.groups==null)return null;
        foreach(var g in state.groups)if(g.name==selectedGroup)return g;
        return null;
    }
    NodeRow SelectedNodeRow(){
        return Get<ListBox>("Nodes").SelectedItem as NodeRow;
    }
    StDelay FindDelay(string node){
        StDelay value;
        return node!=null&&displayDelays.TryGetValue(node,out value)?value:null;
    }
    void RebuildGroups(){
        var rows=new List<GroupRow>();
        var sig=new StringBuilder();
        if(state.groups!=null){
            foreach(var g in state.groups){
                var readOnly=g.readOnly;
                rows.Add(new GroupRow{Name=g.name,Detail=g.readOnly?"自动 · 只读":"手动选择",Display=g.name+(readOnly?"（自动·只读）":"")});
                sig.Append(g.name).Append('|').Append(readOnly).Append(';');
            }
        }
        var list=Get<ListBox>("Groups");
        var key=sig.ToString();
        bool changed=key!=groupsSignature;
        if(changed){
            groupsSignature=key;
            GroupRow target=null;
            foreach(var r in rows)if(r.Name==selectedGroup)target=r;
            if(target==null&&rows.Count>0)target=rows[0];
            rebuildingGroups=true;
            list.ItemsSource=rows;
            list.SelectedItem=target;
            rebuildingGroups=false;
            selectedGroup=target==null?"":target.Name;
            if(target==null)selectedNode="";
        }
        Get<TextBlock>("NoGroups").Visibility=rows.Count==0?Visibility.Visible:Visibility.Collapsed;
        RebuildNodes(changed);
    }
    void RebuildNodes(bool force){
        var group=SelectedGroupDef();
        var rows=new List<NodeRow>();
        var sig=new StringBuilder();
        if(group!=null){
            sig.Append(group.name).Append('|').Append(group.readOnly).Append('|')
               .Append(group.now).Append('|').Append(state.connected).Append('|');
            if(group.members!=null){
                foreach(var node in group.members){
                    var delay=FindDelay(node);
                    string prefix=node==group.now?"● ":"○ ";
                    string text=prefix+node;
                    if(node==group.now)text+="  · 当前";
                    if(delay!=null&&!String.IsNullOrEmpty(delay.text))text+="  · "+delay.text;
                    rows.Add(MakeNode(node,text,node==group.now,delay));
                    sig.Append(node).Append(':').Append(delay==null?"":delay.state+delay.text).Append(';');
                }
            }
        }
        var list=Get<ListBox>("Nodes");
        var key=sig.ToString();
        if(!force&&key==nodesSignature)return;
        nodesSignature=key;
        rebuildingNodes=true;
        list.ItemsSource=rows;
        rebuildingNodes=false;
        NodeRow target=null;
        foreach(var r in rows)if(r.Node==selectedNode)target=r;
        if(target==null&&group!=null&&!String.IsNullOrEmpty(group.now)){
            foreach(var r in rows)if(r.Node==group.now){target=r;break;}
        }
        if(target==null&&rows.Count>0)target=rows[0];
        selectedNode=target==null?"":target.Node;
        rebuildingNodes=true;
        list.SelectedItem=target;
        rebuildingNodes=false;
        if(group==null){
            Get<TextBlock>("GroupTitle").Text="策略组与节点";
            Get<TextBlock>("GroupHint").Text="选择订阅后即可预选节点。";
        }else{
            Get<TextBlock>("GroupTitle").Text=group.name;
            string label=String.IsNullOrEmpty(group.typeLabel)?group.type:group.typeLabel;
            string now=String.IsNullOrEmpty(group.now)?"未应用":group.now;
            Get<TextBlock>("GroupHint").Text=group.readOnly
                ?(label+" · 自动策略组只读（当前 "+now+"）")
                :(label+" · 当前 "+now+" · 可手动切换");
        }
    }
    void UpdateControls(){
        bool connected=state!=null&&state.connected;
        bool hasSource=state!=null&&state.source!=null;
        bool delayActive=state!=null&&state.delayRun!=null&&state.delayRun.active;
        Get<Button>("Browse").IsEnabled=!busy&&!connected;
        Get<Button>("Import").IsEnabled=!busy&&!connected;
        Get<TextBox>("SourcePath").IsEnabled=!busy&&!connected;
        bool httpsSource=hasSource&&state.source.kind=="https";
        bool sourceMatches=hasSource&&(httpsSource||
            String.Equals(Get<TextBox>("SourcePath").Text.Trim(),state.source.path,StringComparison.OrdinalIgnoreCase));
        bool proxyRepair=state!=null&&state.systemProxy!=null&&
            (state.systemProxy.repairRequired||state.systemProxy.status=="repair_required"||
             state.systemProxy.status=="record_error");
        bool proxyConfirm=state!=null&&state.systemProxy!=null&&state.systemProxy.confirmRequired;
        Get<Button>("Connect").IsEnabled=!busy&&!connected&&hasSource&&!importFailed&&sourceMatches&&!proxyRepair;
        bool canSwitch=!busy&&!expired&&!proxyRepair&&!proxyConfirm;
        Get<RadioButton>("TakeoverLocal").IsEnabled=canSwitch;
        Get<RadioButton>("TakeoverSystem").IsEnabled=canSwitch;
        Get<RadioButton>("TakeoverTun").IsEnabled=canSwitch&&state!=null&&state.supportsTun;
        Get<Button>("ConfirmProxy").IsEnabled=!busy&&proxyConfirm;
        Get<Button>("CancelProxy").IsEnabled=!busy&&proxyConfirm;
        Get<Button>("RepairProxy").IsEnabled=!busy&&proxyRepair;
        Get<TextBox>("HttpsUrl").IsEnabled=!busy;
        Get<Button>("AddHttps").IsEnabled=!busy;
        Get<ListBox>("Subscriptions").IsEnabled=!busy;
        Get<TextBox>("SubName").IsEnabled=!busy&&!String.IsNullOrEmpty(selectedSubId);
        bool hasSub=!String.IsNullOrEmpty(selectedSubId);
        Get<Button>("RenameSub").IsEnabled=!busy&&hasSub;
        Get<Button>("RefreshSub").IsEnabled=!busy&&hasSub;
        Get<Button>("SwitchSub").IsEnabled=!busy&&hasSub;
        Get<Button>("DeleteSub").IsEnabled=!busy&&hasSub;
        Get<RadioButton>("ModeRule").IsEnabled=!busy;
        Get<RadioButton>("ModeGlobal").IsEnabled=!busy;
        Get<RadioButton>("ModeDirect").IsEnabled=!busy;
        Get<TextBox>("Port").IsEnabled=!busy&&!connected;
        Get<Button>("Disconnect").IsEnabled=!busy&&connected;
        Get<ListBox>("Groups").IsEnabled=!busy;
        Get<ListBox>("Nodes").IsEnabled=!busy;
        var group=SelectedGroupDef();
        var row=SelectedNodeRow();
        bool canTest=!busy&&!delayActive&&hasSource&&(state.recovery==null||!state.recovery.required);
        Get<Button>("TestGroup").IsEnabled=canTest&&group!=null;
        Get<Button>("CancelTest").IsEnabled=!busy&&delayActive;
        Get<TextBox>("DelayUrl").IsEnabled=!busy;
        var apply=Get<Button>("ApplyNode");
        if(group!=null&&group.readOnly){apply.IsEnabled=false;apply.Content="自动组只读";}
        else if(group==null||row==null){apply.IsEnabled=false;apply.Content=connected?"切换到此节点":"选择此节点";}
        else if(row.Node==group.now&&group.name==state.pickedGroup){apply.IsEnabled=false;apply.Content="当前节点";}
        else{apply.IsEnabled=!busy;apply.Content=connected?"切换到此节点":"选择此节点";}
        Get<TextBlock>("DelayInfo").Text=DelayProgress();
        // Navigation is UI-only and remains available during background work.
        foreach(string nav in new[]{"NavHome","NavSubscriptions","NavNodes","NavResidential",
                                   "NavApps","NavDiagnostics","NavSettings"})
            Get<Button>(nav).IsEnabled=!closing;
        // Dedicated subscriptions page.
        Get<TextBox>("PageHttpsUrl").IsEnabled=!busy;
        UpdateImportButton();
        Get<Button>("PageBrowse").IsEnabled=!busy&&!connected;
        Get<ItemsControl>("PageSubscriptions").IsEnabled=!busy;
        // Dedicated nodes page.
        var pageGroup=PageSelectedGroupDef();
        var pageRow=PageSelectedNodeRow();
        Get<ListBox>("PageGroups").IsEnabled=!busy;
        Get<ListBox>("PageNodes").IsEnabled=!busy;
        Get<TextBox>("PageDelayUrl").IsEnabled=!busy;
        Get<Button>("PageTestGroup").IsEnabled=canTest&&pageGroup!=null;
        Get<Button>("PageTestAll").IsEnabled=canTest&&leavesForSpeed.Count>0;
        Get<Button>("QuickSpeed").IsEnabled=!busy&&hasSource&&!expired&&(leavesForSpeed.Count>0||delayActive);
        Get<Button>("DropdownSpeed").IsEnabled=!busy&&hasSource&&!expired;
        Get<Button>("CopyLocal").IsEnabled=connected&&!expired&&state.port>0;
        Get<Button>("PageTestGroup").ToolTip=connected?"分别测试订阅节点，不经过住宅出口。完整线路请到诊断页测试。":"临时启动测速内核，不接管系统代理，完成后自动关闭";
        Get<Button>("PageCancelTest").IsEnabled=!busy&&delayActive;
        Get<Button>("PageCancelTest").Visibility=Show(delayActive);
        var pageApply=Get<Button>("PageApplyNode");
        if(pageGroup!=null&&pageGroup.readOnly){pageApply.IsEnabled=false;pageApply.Content="自动组只读";}
        else if(pageGroup==null||pageRow==null){pageApply.IsEnabled=false;pageApply.Content=connected?"切换到此节点":"选择此节点";}
        else if(pageRow.Node==pageGroup.now&&pageGroup.name==state.pickedGroup){pageApply.IsEnabled=false;pageApply.Content="当前节点";}
        else{pageApply.IsEnabled=!busy;pageApply.Content=connected?"切换到此节点":"选择此节点";}
        // Applications page.
        Get<ListBox>("AppsList").IsEnabled=true;
        Get<TextBox>("AppsSearch").IsEnabled=true;
        Get<Button>("AppsDiscover").IsEnabled=!appsLoading;
        Get<Button>("AppsPickExe").IsEnabled=!appsLoading;
        Get<TextBox>("AppsPath").IsEnabled=!appsLoading;
        Get<Button>("AppsUsePath").IsEnabled=!appsLoading;
        Get<Button>("AppsPolicyDisabled").IsEnabled=false;
        // Diagnostics and residential compatibility placeholders.
        Get<Button>("DiagRefresh").IsEnabled=!busy;
        var diag=state==null?null:state.diagnostics;
        Get<Button>("TraceStart").IsEnabled=!busy&&diag!=null&&!diag.active&&state.connected&&state.residential!=null&&state.residential.loaded;
        Get<Button>("TraceStop").IsEnabled=!busy&&diag!=null&&diag.active;
        Get<Button>("TraceStop").Visibility=Show(diag!=null&&diag.active);
        Get<Button>("TraceExport").IsEnabled=!busy&&diag!=null;
        Get<Button>("DiagRepairProxy").IsEnabled=!busy&&proxyRepair;
        Get<Button>("DiagRepairProxy").Visibility=Show(proxyRepair);
        Get<Button>("ResidentialRule").IsEnabled=false;
        Get<Button>("ResidentialGlobal").IsEnabled=false;
        Get<Button>("ResidentialToggle").IsEnabled=false;
        Get<Button>("ResidentialFirefox").IsEnabled=false;
        // T09 residential form and app policies.
        var res=state!=null?state.residential:null;
        bool resReady=res!=null;
        bool resEnabled=resReady&&res.enabled;
        bool resError=resReady&&(res.status=="error"||!String.IsNullOrEmpty(res.error));
        bool editingCurrent=!Editing||(editingProfile!=null&&resReady&&res.profile!=null&&res.profile.id==editingProfile.id);
        bool resLocked=busy||!resReady||(resEnabled&&editingCurrent)||resError;
        Get<TextBox>("ResName").IsEnabled=!resLocked;
        Get<Button>("AddResidential").IsEnabled=Get<ItemsControl>("OtherProfiles").IsEnabled=!busy&&resReady&&!resError&&!expired;
        Get<Button>("DeleteResidential").IsEnabled=!busy&&resReady&&!resError&&!resEnabled&&!expired;
        Get<RadioButton>("ResTypeHttp").IsEnabled=!resLocked;
        Get<RadioButton>("ResTypeHttps").IsEnabled=!resLocked;
        Get<RadioButton>("ResTypeSocks").IsEnabled=!resLocked;
        Get<RadioButton>("ResMihomo").IsEnabled=!resLocked;
        Get<RadioButton>("ResXray").IsEnabled=!resLocked&&res.xrayAvailable;
        Get<TextBox>("ResServer").IsEnabled=!resLocked;
        Get<TextBox>("ResPort").IsEnabled=!resLocked;
        Get<TextBox>("ResUser").IsEnabled=!resLocked;
        Get<PasswordBox>("ResPassword").IsEnabled=!resLocked;
        Get<Button>("ResSave").IsEnabled=!resLocked;
        bool canToggle=resReady&&!resError&&(resEnabled||res.configured);
        var homeToggle=Get<Button>("HomeResToggle");
        homeToggle.Visibility=Show(canToggle);
        homeToggle.IsEnabled=Get<Button>("ResToggle").IsEnabled=!busy&&canToggle;
        Get<RadioButton>("ResModeRule").IsEnabled=!busy&&resReady&&!resError;
        Get<RadioButton>("ResModeGlobal").IsEnabled=!busy&&resReady&&!resError;
        Get<RadioButton>("HeroRule").IsEnabled=Get<RadioButton>("HeroGlobal").IsEnabled=!busy&&resEnabled&&!resError;
        bool policyReady=state!=null&&(state.apps!=null||resReady);
        bool policyEnabled=!busy&&policyReady&&!resError;
        Get<RadioButton>("AppsPolicyOriginal").IsEnabled=policyEnabled;
        Get<RadioButton>("AppsPolicyResidential").IsEnabled=policyEnabled;
        Get<Button>("AppsApplyPolicy").IsEnabled=policyEnabled;
        Get<Button>("AppsRemovePolicy").IsEnabled=policyEnabled;
        Get<ListBox>("AppsPolicyList").IsEnabled=!busy;
        Get<TextBox>("AppsFirefoxDir").IsEnabled=!busy&&policyReady;
        Get<Button>("AppsPickFirefoxDir").IsEnabled=!busy&&policyReady;
        UpdateDashboardControls();
    }
    void UpdateClock(){
        if(!autoRefresh)return;
        if(state!=null&&state.delayRun!=null&&state.delayRun.active)
            clock.Interval=TimeSpan.FromMilliseconds(200);
        else if(state!=null&&state.connected)
            clock.Interval=TimeSpan.FromMilliseconds(1000);
        else
            clock.Interval=TimeSpan.FromMilliseconds(3000);
    }
    void AddHttps(){
        string url=(Get<TextBox>("HttpsUrl").Text??"").Trim();
        if(url.Length==0){ShowLocalError("请输入 HTTPS 订阅地址。");return;}
        var cmd=Cmd("add_https");cmd["url"]=url;
        Get<TextBox>("HttpsUrl").Clear();
        Execute(cmd);
    }
    void SubAction(string action){
        if(String.IsNullOrEmpty(selectedSubId)){ShowLocalError("请先在列表中选择订阅。");return;}
        var cmd=Cmd(action);cmd["id"]=selectedSubId;
        Execute(cmd);
    }
    void RenameSub(){
        if(String.IsNullOrEmpty(selectedSubId)){ShowLocalError("请先在列表中选择订阅。");return;}
        string name=(Get<TextBox>("SubName").Text??"").Trim();
        if(name.Length==0){ShowLocalError("订阅名称不能为空。");return;}
        var cmd=Cmd("rename");cmd["id"]=selectedSubId;cmd["name"]=name;
        Execute(cmd);
    }
    void SetMode(string mode){
        var cmd=Cmd("set_mode");cmd["mode"]=mode;
        Execute(cmd);
    }
    void BrowseFile(){
        var dlg=new OpenFileDialog();
        dlg.Title="选择本地 Clash Meta YAML";
        dlg.Filter="Clash 配置 (*.yaml;*.yml)|*.yaml;*.yml|所有文件 (*.*)|*.*";
        dlg.CheckFileExists=true;
        if(dlg.ShowDialog(Win)==true)Get<TextBox>("SourcePath").Text=dlg.FileName;
    }
    void ImportFile(){
        string path=(Get<TextBox>("SourcePath").Text??"").Trim();
        if(path.Length==0){ShowLocalError("请选择本地 Clash Meta YAML 文件。");return;}
        var cmd=Cmd("import");cmd["source"]=path;
        Execute(cmd);
    }
    static Dictionary<string,object> TakeoverCommand(string action,string mode){
        var cmd=Cmd(action);
        cmd["takeover"]=mode;
        if(mode=="system")cmd["applyIfIdle"]=true;
        return cmd;
    }
    void ConnectCore(){
        string raw=(Get<TextBox>("Port").Text??"").Trim();
        int port=0;
        if(raw.Length>0){
            if(!Int32.TryParse(raw,out port)||port<1||port>65535){
                ShowLocalError("端口应为 1 到 65535 之间的整数，或留空自动选择。");
                return;
            }
        }
        string mode=Get<RadioButton>("TakeoverTun").IsChecked==true?"tun":
            Get<RadioButton>("TakeoverLocal").IsChecked==true?"local":"system";
        var cmd=TakeoverCommand("connect",mode);
        cmd["port"]=port;
        Execute(cmd);
    }
    void ApplyNode(){
        if(String.IsNullOrEmpty(selectedGroup)||String.IsNullOrEmpty(selectedNode))return;
        var group=SelectedGroupDef();
        if(group==null||group.readOnly)return;
        var cmd=Cmd("select");cmd["group"]=selectedGroup;cmd["node"]=selectedNode;
        Execute(cmd);
    }
    void TestGroup(){
        if(String.IsNullOrEmpty(selectedGroup))return;
        string url=(Get<TextBox>("DelayUrl").Text??"").Trim();
        if(!url.StartsWith("http://",StringComparison.OrdinalIgnoreCase)&&
           !url.StartsWith("https://",StringComparison.OrdinalIgnoreCase)){
            ShowLocalError("测速地址应为 http 或 https 地址。");
            return;
        }
        var cmd=Cmd("delay");cmd["group"]=selectedGroup;cmd["url"]=url;
        Execute(cmd);
    }
 }

 public static class Program {
    static void RunCheck(bool compare){
        bool first;
        using(var held=new Mutex(true,@"Local\RelayHarbor.CheckHome",out first)){
            if(!first){MessageBox.Show("独立排查已在运行。");return;}
            var text=new TextBox{IsReadOnly=true,TextWrapping=TextWrapping.Wrap,FontSize=16,
                Padding=new Thickness(24),VerticalScrollBarVisibility=ScrollBarVisibility.Auto,
                Text=compare?"正在交错检查 XFLTD 和良心云的已保存节点，核对住宅代理入口 TLS 和六站连接。不会切换已有连接。":
                    "正在检查已保存的固定前置与 HTTP 住宅。临时内核不接管系统代理。请稍候…"};
            var win=new Window{Title=compare?"RelayHarbor · 双线路对照":"RelayHarbor · 六站完整排查",Width=compare?1020:900,Height=compare?620:550,
                WindowStartupLocation=WindowStartupLocation.CenterScreen,Content=text};
            bool running=true;
            win.Closing+=(s,e)=>{if(running)e.Cancel=true;};
            win.Loaded+=(s,e)=>ThreadPool.QueueUserWorkItem(delegate{
                string report;
                try{report=StandaloneBridge.CheckHome(compare);}
                catch(Exception ex){report="无法完成检查 · "+ex.GetType().Name;}
                win.Dispatcher.BeginInvoke(new Action(delegate{running=false;text.Text=report;}));
            });
            try{new Application().Run(win);}finally{held.ReleaseMutex();}
        }
    }
    [STAThread] public static void Main(string[] args){
        if(args.Length==1&&(args[0]=="--check-home"||args[0]=="--compare-home")){
            RunCheck(args[0]=="--compare-home");return;
        }
        bool first;
        // Keep one shared session lock. A separate build marker prevents a stale
        // instance from silently impersonating the executable just launched.
        string buildMarker=@"Local\RelayHarbor.Build."+typeof(Program).Module.ModuleVersionId.ToString("N");
        // Keep the previous instance ID so two versions cannot own the same proxy.
        using(var mutex=new Mutex(true,@"Local\RelayHarbor.Beta01",out first))
        using(var restore=new EventWaitHandle(false,EventResetMode.AutoReset,@"Local\RelayHarbor.Beta01.Restore")){
            if(!first){
                EventWaitHandle runningBuild;
                // The shared restore event works across builds, even if the
                // running build has lost its notification area icon.
                restore.Set();
                if(EventWaitHandle.TryOpenExisting(buildMarker,out runningBuild)){
                    runningBuild.Dispose();
                    return;
                }
                var choice=MessageBox.Show("已请求打开正在运行的版本。\n请右键点击任务栏 ∧ 中的 RelayHarbor 图标，选择“完全退出”，然后点击“确定”启动此版本。\n点击“取消”可继续使用原版本。",
                    "RelayHarbor · 切换版本",MessageBoxButton.OKCancel,MessageBoxImage.Information);
                if(choice!=MessageBoxResult.OK)return;
                try{
                    if(!mutex.WaitOne(3000)){
                        restore.Set();
                        MessageBox.Show("原版本尚未退出。请确认断开和系统代理恢复已完成，再启动此版本。",
                            "RelayHarbor · 正在运行",MessageBoxButton.OK,MessageBoxImage.Information);
                        return;
                    }
                }catch(AbandonedMutexException){ /* Earlier builds exit while owning the mutex. */ }
            }
            try{
                using(var marker=new EventWaitHandle(false,EventResetMode.ManualReset,buildMarker)){
                    RunClient(args,restore);
                }
            }finally{mutex.ReleaseMutex();}
        }
    }
    static void RunClient(string[] args,EventWaitHandle restore){
            var app=new Application();
            var ui=new StandaloneUi(StandaloneBridge.Run,true);
            if(args.Length==1&&args[0]=="--network-check")ui.ShowNetworkCheck=true;
            else if(args.Length==2&&args[0]=="--updated")ui.ExpectUpdate(args[1]);
            else if(args.Length>0&&args[0]=="--subscriptions")ui.ShowPage("subscriptions");
            else if(args.Length>0)ui.OpenSource(args[0]);
            var stopListener=new bool[1];
            var listener=new Thread(new ThreadStart(delegate{
                while(true){
                    try{
                        if(!restore.WaitOne())break;
                        if(stopListener[0])break;
                        try{ui.Win.Dispatcher.BeginInvoke(new Action(delegate{ui.RestoreWindow(true);}));}
                        catch(Exception){}
                    }catch(Exception){break;}
                }
            })){IsBackground=true,Name="RelayHarbor.Restore"};
            listener.Start();
            try{app.Run(ui.Win);}
            finally{
                stopListener[0]=true;
                try{restore.Set();}catch(Exception){}
                StandaloneUi.Shutdown();
                ui.FinishUpdate();
            }
    }
 }
}
