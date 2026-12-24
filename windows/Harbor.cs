using System;
using System.IO;
using System.Linq;
using System.Text;
using System.Diagnostics;
using System.Net.NetworkInformation;
using System.Net.Sockets;
using System.Collections.Generic;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Media.Imaging;
using System.Windows.Markup;
using System.Windows.Threading;
using System.Windows.Input;
using System.Web.Script.Serialization;
using System.Reflection;
using Forms = System.Windows.Forms;

namespace RelayHarbor.V2 {
 public sealed class Endpoint {
    public string server, port, username, type;
    public bool hasPassword;
 }
 public sealed class Binding {
    public string path, policy, directory, adapter;
 }
 public sealed class State {
    public string error, mode, active, message, firefoxStatus;
    public bool enabled, ready, synced, tun, pending;
    public bool locked, guarded, hasProcessGuard, callbackReady;
    public int rev;
    public Endpoint profile;
    public Binding[] apps;
 }

 public static class Bridge {
    public static string Root = AppDomain.CurrentDomain.BaseDirectory;
    static IEnumerable<string> LocalNets() {
        foreach (var card in NetworkInterface.GetAllNetworkInterfaces()) {
            if (card.OperationalStatus != OperationalStatus.Up ||
                (card.NetworkInterfaceType != NetworkInterfaceType.Ethernet &&
                 card.NetworkInterfaceType != NetworkInterfaceType.Wireless80211)) continue;
            foreach (var addr in card.GetIPProperties().UnicastAddresses) {
                if (addr.Address.AddressFamily != AddressFamily.InterNetwork) continue;
                var mask = addr.IPv4Mask;
                if (mask != null) yield return addr.Address + "/" + mask;
            }
        }
    }
    static Process child;
    public static void Stop(){
        var old=child;
        child=null;
        if(old==null)return;
        using(old){
            try{
                old.StandardInput.Close();
                if(!old.WaitForExit(1800)){old.Kill();old.WaitForExit(1500);}
            }catch(Exception){try{if(!old.HasExited)old.Kill();}catch(Exception){}}
        }
    }
    public static State Run(Dictionary<string,object> cmd) {
        try {
            var js = new JavaScriptSerializer();
            if ((string)cmd["action"] != "read") cmd["networks"] = new List<string>(LocalNets());
            var python = File.ReadAllText(Path.Combine(Root,"python.path")).Trim();
            if (!File.Exists(python)) return new State {error="未找到本地 Python，请重新构建。"};
            var start = new ProcessStartInfo(python,"-I -B -S -X utf8 relay.py") {
                WorkingDirectory=Root, UseShellExecute=false, CreateNoWindow=true,
                RedirectStandardInput=true, RedirectStandardOutput=true,
                StandardOutputEncoding=Encoding.UTF8
            };
            if(child==null || child.HasExited){Stop();child=Process.Start(start);}
            var bytes=Encoding.UTF8.GetBytes(js.Serialize(cmd)+"\n");
            var pipe=child.StandardInput.BaseStream;
            pipe.Write(bytes,0,bytes.Length);
            pipe.Flush();
            var read=child.StandardOutput.ReadLineAsync();
            if (!read.Wait(15000)) {
                Stop();
                return new State{error="控制接口超时，本机入口已断开。请刷新检查路由。"};
            }
            var state=js.Deserialize<State>(read.Result);
            if (state != null) return state;
        } catch (Exception) {Stop();}
        return new State{error="无法读取本地控制器结果，请检查程序文件。"};
    }
 }

 public class Harbor {
    public readonly Window Win;
    readonly Func<Dictionary<string,object>,State> invoke;
    State state;
    string dialog="", protocol, selected="", directory="";
    Binding editing;
    List<AppEntry> catalog;
    int scanId;
    readonly Func<List<AppEntry>> scan;
    ListBox Installed {get{return Get<ListBox>("InstalledApps");}}
    static string FirefoxRoot {get{return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),@"Mozilla\Firefox");}}
    bool IsFirefox {get{return String.Equals(Path.GetFileName(selected),"firefox.exe",StringComparison.OrdinalIgnoreCase);}}
    bool Residential {get{return Get<RadioButton>("OnlyHome").IsChecked==true;}}
    bool busy, initialized, checkAgain, compact;
    readonly DispatcherTimer toastClock = new DispatcherTimer{Interval=TimeSpan.FromSeconds(2.7)};
    readonly DispatcherTimer clock = new DispatcherTimer{Interval=TimeSpan.FromSeconds(16)};
    readonly Dictionary<string, Brush> colors = new Dictionary<string,Brush>();
    public T Get<T>(string name) where T:class { return (T)Win.FindName(name); }
    Button Btn(string n) {return Get<Button>(n);}
    TextBlock Label(string n) {return Get<TextBlock>(n);}
    TextBox Field(string n) {return Get<TextBox>(n);}
    void Show(string n,bool on) {Get<UIElement>(n).Visibility=on?Visibility.Visible:Visibility.Collapsed;}
    Brush ColorOf(string html) {
        if(!colors.ContainsKey(html)) colors[html]=(Brush)new BrushConverter().ConvertFromString(html);
        return colors[html];
    }
    void Click(string name, Action action) {Btn(name).Click+=(s,e)=>action();}
    public Harbor(Func<Dictionary<string,object>,State> controller, Func<List<AppEntry>> discover=null) {
        invoke=controller;
        scan=discover??AppCatalog.Scan;
        using(var x=Assembly.GetExecutingAssembly().GetManifestResourceStream("Harbor.xaml"))
            Win=(Window)XamlReader.Load(x);
        Win.Width=Math.Min(Win.Width,SystemParameters.WorkArea.Width-32);
        Win.Height=Math.Min(Win.Height,SystemParameters.WorkArea.Height-32);
        using(var ico=System.Drawing.Icon.ExtractAssociatedIcon(Assembly.GetExecutingAssembly().Location)) {
            if(ico!=null) {
                Win.Icon=System.Windows.Interop.Imaging.CreateBitmapSourceFromHIcon(ico.Handle,Int32Rect.Empty,BitmapSizeOptions.FromEmptyOptions());
                Get<Image>("Logo").Source=Win.Icon;
            }
        }
        Click("Refresh",()=>Send("read",true));
        Click("Dismiss",()=>Show("Notice",false));
        Click("Rule",()=>SelectMode("rule"));
        Click("Global",()=>SelectMode("global"));
        Click("Power",Power);
        Click("Edit",()=>Open("save"));
        Click("Add",()=>{selected="";Open("add");});
        Click("Details",()=>Open("details"));
        Click("Http",()=>Protocol("http"));Click("Tls",()=>Protocol("https"));Click("Socks",()=>Protocol("socks5"));
        Click("Browse",Browse);
        Click("Discover",()=>ReadApps(false));
        Click("Rescan",()=>ReadApps(true));
        Click("BackToPicker",BackToPicker);
        Field("SearchApps").TextChanged+=(s,e)=>FilterApps();
        Field("SearchApps").KeyDown+=(s,e)=>{
            if(e.Key==Key.Down && Installed.Items.Count>0){
                e.Handled=true;Installed.SelectedIndex=0;Installed.Focus();
                var row=Installed.ItemContainerGenerator.ContainerFromIndex(0) as ListBoxItem;
                if(row!=null)row.Focus();
            }else if(e.Key==Key.Enter && Installed.Items.Count==1){
                e.Handled=true;Installed.SelectedIndex=0;Commit();
            }
        };
        Installed.SelectionChanged+=(s,e)=>{
            if(dialog!="catalog")return;
            var item=Installed.SelectedItem as AppEntry;
            Btn("Confirm").IsEnabled=item!=null;
            Btn("Confirm").Content=item==null || item.Selectable?"使用所选应用":
                item.Folder!=null?"从目录选择 EXE":"手动选择 EXE";
        };
        Installed.MouseDoubleClick+=(s,e)=>{
            if(ItemsControl.ContainerFromElement(Installed,e.OriginalSource as DependencyObject)!=null){
                e.Handled=true;Commit();
            }
        };
        Installed.KeyDown+=(s,e)=>{if(e.Key==Key.Enter){e.Handled=true;Commit();}};
        Click("Profile",ChooseProfile);
        Get<RadioButton>("OnlyHome").Checked+=(s,e)=>UpdateOptions();
        Get<RadioButton>("Original").Checked+=(s,e)=>UpdateOptions();
        Click("Cancel",CloseDialog);
        Click("Confirm",Commit);
        Get<Grid>("Root").SizeChanged+=(s,e)=>Resize(e.NewSize);
        Get<ScrollViewer>("BodyScroll").ScrollChanged+=(s,e)=>{
            var body=Get<ScrollViewer>("BodyScroll");
            Get<StackPanel>("BodyContent").Margin=body.ComputedVerticalScrollBarVisibility==Visibility.Visible?
                new Thickness(0,0,12,0):new Thickness(0);
        };
        Win.PreviewKeyDown+=(s,e)=>{
            if(e.Key==Key.Escape && dialog!=""){e.Handled=true;if(dialog=="catalog")BackToPicker();else CloseDialog();}
            if(e.Key==Key.F5 && dialog==""){e.Handled=true;Send("read",true);}
        };
        toastClock.Tick+=(s,e)=>{toastClock.Stop();Show("Toast",false);};
        clock.Tick+=(s,e)=>{if(!busy && dialog=="" && (Win.IsVisible || (state!=null && (state.enabled || state.hasProcessGuard)))) Send("read",false);};
        Win.Loaded+=(s,e)=>{Send("read",false);clock.Start();};
    }
    void Resize(Size size) {
        Get<Border>("Sheet").MaxHeight=Math.Floor(size.Height*.85);
        Get<Grid>("ResultsViewport").Height=Math.Max(80,Math.Min(352,Math.Floor(size.Height*.85)-252));
        bool narrow=size.Width<640;
        Get<DockPanel>("Surface").Margin=new Thickness(narrow?16:24,0,narrow?16:24,0);
        Show("Separator",!narrow);Show("Tagline",!narrow);
        Show("EndpointIcon",!narrow);
        Get<StackPanel>("EndpointGroup").Margin=new Thickness(narrow?0:12,0,12,0);
        var coast=Get<Canvas>("Coast");
        double scale=Math.Max(.48,Math.Min(1.0,(size.Width-330)/430));
        coast.RenderTransformOrigin=new Point(1,1);
        coast.RenderTransform=new ScaleTransform(scale,scale);
        coast.Opacity=size.Width<560?.18:1;
        if(compact!=narrow){
            compact=narrow;
            if(state!=null)DrawRows();
        }
    }
    void Problem(string text) {
        Label("Problem").Text=text;
        Show("Problem",!String.IsNullOrEmpty(text));
    }
    void Toast(string msg) {
        Label("ToastText").Text=msg; Show("Toast",true);
        Get<Border>("Toast").BeginAnimation(UIElement.OpacityProperty,new DoubleAnimation(0,1,TimeSpan.FromMilliseconds(160)));
        toastClock.Stop();toastClock.Start();
    }
    void SelectMode(string name) {
        if(state!=null && state.mode!=name) Send("mode",true,name);
    }
    void Power() {
        if(state==null)return;
        if(state.pending || state.enabled || state.active!="off"){ Send("off",true);return;}
        if(String.IsNullOrEmpty(state.profile.server)){Open("save");return;}
        Send("on",true);
    }
    void Protocol(string value) {
        protocol=value;
        foreach(var n in new[]{"Http","Tls","Socks"}) {
            bool on=n==(value=="socks5"?"Socks":value=="https"?"Tls":"Http");
            Btn(n).Foreground=on?Brushes.White:ColorOf("#465976");
            Btn(n).Background=ColorOf(on?"#2664E8":"#EDF2FA");
        }
    }
    void UpdateOptions(){
        Show("ProfilePanel",Residential && IsFirefox);
        Btn("Confirm").IsEnabled=editing==null || Residential!=(editing.policy=="residential");
        Btn("Profile").IsEnabled=editing==null || editing.adapter!="firefox";
        Label("PolicyHelp").Text=IsFirefox?"所选配置的网页请求只走住宅，关闭或核验失败时阻断。":
            "Clash 识别到的此应用请求只走住宅，关闭时拒绝新请求。";
        Label("Folder").Text=directory==""?"选择 Firefox 的 prefs.js 文件":directory;
        Btn("Profile").Content=directory==""?"选择配置":"更换配置";
        Label("Scope").Text=Residential?(IsFirefox?
           "先完全退出此配置。助手将修改 user.js，移除时恢复。生效期间请保留助手在托盘运行。":
           "将拒绝规则写入 Verge 默认全局脚本和运行配置。仅保护 Clash 识别到的 EXE 路径，无法阻断绕行。"):
           editing!=null && editing.adapter=="firefox"?
           "请先退出此配置的 Firefox。保存后将恢复原网络偏好，网页可能直连。":
           "仅影响进入 Clash 且能识别应用路径的请求。";
    }
    void ChooseProfile(){
        var d=new Microsoft.Win32.OpenFileDialog{Filter="Firefox 配置 (prefs.js)|prefs.js",
            Title="选择 Firefox 配置目录中的 prefs.js",CheckFileExists=true,
            InitialDirectory=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),@"Mozilla\Firefox\Profiles")};
        if(d.ShowDialog(Win)==true){
            directory=Path.GetDirectoryName(d.FileName);
            UpdateOptions();Problem("");
        }
    }
    public static string DefaultFirefox(string root){
        try{
            var choices=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            var profiles=Path.GetFullPath(Path.Combine(root,"Profiles"))+Path.DirectorySeparatorChar;
            foreach(string line in File.ReadAllLines(Path.Combine(root,"installs.ini"))){
                if(!line.StartsWith("Default=",StringComparison.OrdinalIgnoreCase))continue;
                var relative=line.Substring(8).Trim();
                if(Path.IsPathRooted(relative))return "";
                string folder=Path.GetFullPath(Path.Combine(root,relative));
                if(!folder.StartsWith(profiles,StringComparison.OrdinalIgnoreCase))return "";
                if(File.Exists(Path.Combine(folder,"prefs.js")))choices.Add(folder);
            }
            if(choices.Count==1)foreach(string folder in choices)return folder;
        }catch(Exception){}
        return "";
    }
    public void ChooseApp(string path,string firefoxRoot=null){
        selected=path;directory="";
        if(IsFirefox && firefoxRoot!=null)directory=DefaultFirefox(firefoxRoot);
        Label("AppPath").Text=Path.GetFileName(selected);Label("AppPath").ToolTip=selected;
        UpdateOptions();Problem("");
    }
    async void ReadApps(bool refresh){
        int id=++scanId;
        dialog="catalog";Problem("");
        Show("BodyScroll",false);Show("Catalog",true);
        Label("DialogTitle").Text="选择本机应用";
        Btn("Confirm").Content="使用所选应用";
        Btn("Confirm").IsEnabled=false;
        if(!refresh)Field("SearchApps").Clear();
        Field("SearchApps").Focus();
        if(refresh || catalog==null){
            catalog=null;
            Installed.ItemsSource=null;
            Label("FoundCount").Text="正在读取应用…";
            Show("NoApps",false);Btn("Rescan").IsEnabled=false;
            List<AppEntry> entries;
            try{entries=await Task.Run(scan);}
            catch(Exception){entries=new List<AppEntry>();}
            if(id!=scanId || dialog!="catalog")return;
            catalog=entries;
        }
        Btn("Rescan").IsEnabled=true;
        FilterApps();
    }
    void FilterApps(){
        string query=Field("SearchApps").Text.Trim();
        Show("SearchHint",query.Length==0);
        if(dialog!="catalog" || catalog==null)return;
        var matches=query.Length==0?catalog:catalog.Select(a=>new {Entry=a,Score=a.Score(query)})
            .Where(m=>m.Score>=0).OrderByDescending(m=>m.Score).Select(m=>m.Entry).ToList();
        Installed.SelectedIndex=-1;
        Installed.ItemsSource=matches;
        Btn("Confirm").IsEnabled=false;
        if(matches.Count>0)Installed.ScrollIntoView(matches[0]);
        Label("FoundCount").Text="找到 "+matches.Count+" 个应用";
        Show("NoApps",matches.Count==0);
        Label("NoApps").Text="未找到应用，请换个关键词或返回手动选择 EXE。";
    }
    void BackToPicker(){
        scanId++;dialog="add";
        Show("Catalog",false);Show("BodyScroll",true);
        Label("DialogTitle").Text="添加应用";
        Btn("Confirm").Content="添加到列表";Btn("Confirm").IsEnabled=true;
        Get<ScrollViewer>("BodyScroll").ScrollToTop();
        Btn("Discover").Focus();
    }
    void Browse(){Browse(null);}
    void Browse(string folder){
        var d=new Microsoft.Win32.OpenFileDialog { Filter="应用程序 (*.exe)|*.exe",CheckFileExists=true,Title="选择需要单独设置的应用" };
        if(folder!=null)d.InitialDirectory=folder;
        if(d.ShowDialog(Win)==true){
            if(dialog=="catalog")BackToPicker();
            ChooseApp(d.FileName,FirefoxRoot);
        }
    }
    public void Open(string kind){
        if(busy || state==null)return;
        Show("Toast",false);
        dialog=kind;
        Btn("Confirm").IsEnabled=true;
        if(kind!="change")editing=null;
        Get<UIElement>("Surface").IsEnabled=false;
        Get<ScrollViewer>("PageScroll").VerticalScrollBarVisibility=ScrollBarVisibility.Hidden;
        Get<ScrollViewer>("BodyScroll").ScrollToTop();
        Show("Catalog",false);Show("BodyScroll",true);
        Show("Shade",true);Show("Picker",kind=="add" || kind=="change");Show("AppSource",kind=="add");Show("Form",kind=="save");
        Problem("");
        var p=state.profile;
        string title,info,verb;
        if(kind=="save"){
            title="住宅代理配置";verb="保存配置";
            info="由当前 Windows 账户加密保存。保存后可在主界面开启住宅。";
            Field("Server").Text=p.server??"";Field("Port").Text=p.port??"";
            Field("User").Text=p.username??""; Get<PasswordBox>("Secret").Clear();
            Protocol(p.type??"http");
            Label("SecretHint").Text=p.hasPassword?"入口和用户名不变时，留空保留原密码。":"不需要认证时，用户名和密码同时留空。";
        }else if(kind=="add"){
            title="添加应用";verb="添加到列表";
            info="从本机应用列表中搜索，或手动选择程序文件。";
            directory="";Get<RadioButton>("Original").IsChecked=true;UpdateOptions();
            Label("AppPath").Text="未选择应用";Label("AppPath").ToolTip=null;
        }else if(kind=="change"){
            title="修改应用策略";verb="保存更改";
            info="更改将影响此应用接下来的连接。";
            ChooseApp(editing.path,FirefoxRoot);
            if(editing.directory!=null)directory=editing.directory;
            Get<RadioButton>(editing.policy=="residential"?"OnlyHome":"Original").IsChecked=true;
            UpdateOptions();
        }else if(kind=="remove"){
            title="移除独立设置？";verb="确认移除";
            info=Path.GetFileName(selected)+" 将恢复顶部设置，可能改为直连。其他应用不受影响。";
            foreach(var a in state.apps) if(a.path==selected && a.adapter=="firefox")
                info="请先退出使用此配置的 Firefox。移除后将恢复原网络偏好，网页可能直连。\n\n"+a.directory;
        }else{
            title="运行详情";verb=CanReapply()?(state.enabled?"重新应用":"应用保护"):"知道了";
            info=Label("Connection").Text+"    ·    TUN "+(!state.ready?"未知":state.tun?"已开启":"已关闭")+
              "\n住宅开关   "+(state.enabled?"开启":"关闭")+"     默认模式   "+(state.mode=="global"?"全局":"规则")+
              "\n内核回读   "+(state.locked?"仅住宅应用拒绝规则生效":!state.ready?"未知":state.active=="off"?"原订阅":state.active=="rule"?"规则住宅":"全局住宅")+
              (state.hasProcessGuard?"\n重载保护   "+(state.guarded?"拒绝规则已写入":"未确认。应用时将更新 Verge 默认全局 Script.js 和运行配置。"):"")+
              (state.enabled?"\n本机回调   "+(state.synced && state.callbackReady?"localhost 规则已加载":"未确认"):"")+
              "\n独立应用   "+state.apps.Length+" 个     设置版本   "+state.rev+
              "\n\n规则模式保留订阅的直连和拦截。全局模式下，默认公网 TCP 请求经住宅出口。两者只影响进入 Clash 的请求。"+
              "\n\n“原 Clash 规则”只匹配内核可识别路径的连接。未核实应用是否接入，也未检测公网 IP。仅住宅按进程路径或指定 Firefox 配置生效，不保证系统级断网。"+
              "\n\n"+state.message;
        }
        Label("DialogTitle").Text=title;Label("Subtitle").Text=info;
        Btn("Confirm").Content=verb;
        Get<Border>("Sheet").BeginAnimation(UIElement.OpacityProperty,new DoubleAnimation(.45,1,TimeSpan.FromMilliseconds(155)));
        if(kind=="save")Field("Server").Focus();else Btn("Cancel").Focus();
    }
    void CloseDialog(){
        if(busy)return;
        Get<PasswordBox>("Secret").Clear();dialog="";Show("Shade",false);
        Get<ScrollViewer>("PageScroll").VerticalScrollBarVisibility=ScrollBarVisibility.Auto;
        Get<UIElement>("Surface").IsEnabled=true;
        Btn("Refresh").Focus();
        if(checkAgain){checkAgain=false;Send("read",false);}
    }
    bool CanReapply(){return state.ready && (state.enabled && !state.callbackReady ||
        (state.enabled || state.hasProcessGuard) && !state.synced);}
    void Commit(){
        if(dialog=="catalog"){
            var chosen=Installed.SelectedItem as AppEntry;
            if(chosen==null)return;
            if(!chosen.Selectable){Browse(chosen.Folder);return;}
            BackToPicker();
            ChooseApp(chosen.Exe,FirefoxRoot);
            return;
        }
        if(dialog=="details"){
            bool apply=CanReapply();
            CloseDialog();if(apply)Send(state.enabled?"on":"off",true);return;
        }
        if(dialog=="add" && selected==""){Problem("请先选择一个 EXE 文件。");return;}
        if((dialog=="add" || dialog=="change") && IsFirefox && Residential && directory==""){Problem("请选择 Firefox 配置目录中的 prefs.js。");return;}
        Send(dialog,true);
    }

    public async void Send(string action,bool feedback,string mode=null) {
        if(busy)return;
        var cmd=new Dictionary<string,object>{{"action",action},{"rev",state==null?0:state.rev}};
        if(mode!=null)cmd["mode"]=mode;
        if(action=="save"){
            cmd["type"]=protocol; cmd["server"]=Field("Server").Text;
            cmd["port"]=Field("Port").Text; cmd["username"]=Field("User").Text;
            cmd["password"]=Get<PasswordBox>("Secret").Password;
        }
        if(action=="add" || action=="change" || action=="remove"){cmd["path"]=selected;cmd["policy"]=Residential?"residential":"original";cmd["directory"]=directory;}
        busy=true;
        var page=Get<UIElement>("Surface");
        if(feedback || !initialized)page.IsEnabled=false;
        Get<StackPanel>("BodyContent").IsEnabled=false;
        Btn("Confirm").IsEnabled=false; Btn("Cancel").IsEnabled=false;
        var before=Btn("Confirm").Content;
        if(dialog!="")Btn("Confirm").Content="正在保存…";
        if(action!="read") Label("Heading").Text=action=="off"?"正在断开":"正在应用";
        if(feedback)Label("Foot").Text="正在核对本地配置…";
        var next=await Task.Run(()=>invoke(cmd));
        busy=false;
        page.IsEnabled=dialog=="";
        Get<StackPanel>("BodyContent").IsEnabled=true;
        Btn("Confirm").IsEnabled=true;Btn("Confirm").Content=before;Btn("Cancel").IsEnabled=true;
        if(!String.IsNullOrEmpty(next.error)){
            if(state!=null && state.hasProcessGuard){
                state.synced=state.guarded=state.locked=state.ready=false;
                state.message="无法确认阻断，请暂停仅住宅应用。";
                Draw(state);
                DrawRows();
            }
            if(dialog!="") {
                Problem(next.error);
                Draw(state);
                checkAgain=true;
                return;
            }
            else {Label("NoticeText").Text=next.error;Show("Notice",true);}
            Label("Heading").Text="待确认";
            Label("Connection").Text="状态未知";
            Label("Foot").Text="请刷新后核对实际状态";
            Get<System.Windows.Shapes.Ellipse>("Dot").Fill=ColorOf("#DF912C");
            if(action!="read") Send("read",false);
            return;
        }
        checkAgain=false;
        if(dialog!="") CloseDialog();
        Draw(next);
        if(feedback && next.synced)Toast(action=="change"?"已更新应用策略":action=="add"?"已添加应用规则":action=="remove"?"已恢复默认设置":
              action=="save"?"代理配置已加密保存":action=="mode"?"已切换默认模式":
              action=="off"?"住宅已关闭":action=="on"?"已应用住宅路由":"已刷新本机状态");
    }
    public void Draw(State value){
        var old=state; state=value;
        bool configured=!String.IsNullOrEmpty(state.profile.server);
        bool on=state.enabled || state.active!="off" || state.pending;
        bool global=state.mode=="global";
        bool verified=on && state.synced;
        bool risk=state.hasProcessGuard && !state.synced;
        clock.Interval=TimeSpan.FromSeconds(state.hasProcessGuard?3:16);
        Label("Connection").Text=state.ready?"Clash 已连接":"Clash 未就绪";
        Label("Connection").ToolTip=state.message;
        Get<System.Windows.Shapes.Ellipse>("Dot").Fill=ColorOf(state.ready?"#10AD8C":"#DC902D");
        Label("Heading").Text=state.locked?"已阻断":risk?"待确认":on?(verified?"已开启":"待确认"):"已关闭";
        Label("Hint").Text=state.locked?"仅住宅应用已被 Clash 拦截，查看运行详情":
            risk?"无法确认阻断，请暂停仅住宅应用":on&&!verified?"实际路由尚未确认，查看运行详情":
            !on && !configured?"配置住宅代理，选择默认联网方式":
            !on?(global?"开启后，默认公网 TCP 请求经住宅出口":"开启后，保留原订阅的直连与拦截"):
            global?"默认公网 TCP 请求统一经住宅出口":"保留直连与拦截，代理请求经住宅出口";
        var tr=(TranslateTransform)Get<UIElement>("Knob").RenderTransform;
        tr.BeginAnimation(TranslateTransform.XProperty,new DoubleAnimation(on?28:0,TimeSpan.FromMilliseconds(190)){
            EasingFunction=new CubicEase{EasingMode=EasingMode.EaseOut}});
        Get<Border>("Track").Background=ColorOf(verified?"#18C7AA":risk&&!state.locked?"#D94848":on||risk?"#E29A36":"#7796C4");
        if(old==null || (old.enabled && old.synced)!=verified){
            Get<UIElement>("Beam").BeginAnimation(UIElement.OpacityProperty,verified?
                new DoubleAnimation(.4,1,TimeSpan.FromSeconds(1.9)){AutoReverse=true,RepeatBehavior=RepeatBehavior.Forever}:null);
        }
        foreach(string n in new[]{"Global","Rule"}){
            bool chosen=global==(n=="Global");
            Btn(n).Background=chosen?Brushes.White:Brushes.Transparent;
            Btn(n).Foreground=chosen?ColorOf("#174DAA"):ColorOf("#D9E9FF");
            Btn(n).FontWeight=chosen?FontWeights.DemiBold:FontWeights.Normal;
        }
        Label("Endpoint").Text=configured?state.profile.server+"  ·  "+state.profile.port:"住宅代理";
        Label("EndpointHint").Text=configured?state.profile.type.ToUpperInvariant()+"    ·    Windows 账户加密保存":"支持 HTTP、HTTPS 和 SOCKS5";
        Btn("Edit").Content=configured?"编辑配置":"配置代理";
        Btn("Edit").IsEnabled=!on;
        Btn("Edit").ToolTip=on?"关闭住宅后可修改配置":"编辑住宅代理";
        ToolTipService.SetShowOnDisabled(Btn("Edit"),true);
        Btn("Power").ToolTip=on?"关闭住宅":configured?"开启住宅":"先配置住宅代理";
        Label("Foot").Text=state.ready?"默认模式只影响已接入 Clash 的请求":"Clash 未就绪，点击运行详情查看原因";
        if(!initialized || old.rev!=state.rev || old.ready!=state.ready || old.synced!=state.synced || old.locked!=state.locked || old.guarded!=state.guarded || old.message!=state.message || old.firefoxStatus!=state.firefoxStatus){
            DrawRows();
            Show("Notice",!String.IsNullOrEmpty(state.message) && (state.ready||on||risk));
            Label("NoticeText").Text=state.message;
        }
        initialized=true;
    }
    void DrawRows(){
        var rows=Get<StackPanel>("Rows");rows.Children.Clear();
        foreach(var app in state.apps)rows.Children.Add(Row(app));
        Show("Empty",state.apps.Length==0);
    }
    FrameworkElement Row(Binding app){
        var row=new DockPanel();
        var actions=new DockPanel {Margin=compact?new Thickness(0,12,0,0):new Thickness(12,0,0,0)};
        var remove=new Button{Content="移除",Foreground=ColorOf("#536780"),Background=ColorOf("#EDF2FA")};
        remove.Click+=(s,e)=>{selected=app.path;Open("remove");};
        DockPanel.SetDock(remove,Dock.Right);actions.Children.Add(remove);
        bool strict=app.policy=="residential";
        var badge=new Button{
          Content=(strict?"仅住宅 IP":"原 Clash 规则")+"  ›",Margin=new Thickness(0,0,12,0),
          HorizontalAlignment=HorizontalAlignment.Left,
          ToolTip="修改应用策略"};
        badge.Click+=(s,e)=>{editing=app;Open("change");};
        actions.Children.Add(badge);
        DockPanel.SetDock(actions,compact?Dock.Bottom:Dock.Right);row.Children.Add(actions);
        string name=Path.GetFileName(app.path);
        var icon=new Border{Width=40,Height=40,CornerRadius=new CornerRadius(12),Background=ColorOf("#EAF1FF"),Margin=new Thickness(0,0,12,0),
          Child=new TextBlock{Text=System.Globalization.StringInfo.GetNextTextElement(name).ToUpperInvariant(),FontSize=18,
             Foreground=(Brush)Win.FindResource("Brand"),HorizontalAlignment=HorizontalAlignment.Center,VerticalAlignment=VerticalAlignment.Center}};
        row.Children.Add(icon);
        var text=new StackPanel{ToolTip=app.path,VerticalAlignment=VerticalAlignment.Center};
        text.Children.Add(new TextBlock{Text=name,FontWeight=FontWeights.DemiBold,TextWrapping=TextWrapping.Wrap});
        string status=app.adapter=="firefox"?(state.firefoxStatus??"入口未确认"):
           strict && !state.synced?(state.locked?"已阻断 · 等待重新应用":"无法确认阻断 · 请暂停使用"):
           !state.synced?"已保存 · 路由待确认":strict?(state.enabled?"住宅规则已加载":"住宅关闭 · 拒绝新请求"):
           state.enabled?"规则已加载，接入待核验":"已保存";
        text.Children.Add(new TextBlock{Text=status+"  ·  "+(app.directory??app.path),
           Style=(Style)Win.FindResource("Meta"),Margin=new Thickness(0,4,0,0)});
        row.Children.Add(text);
        return new Border{Style=(Style)Win.FindResource("AppRow"),Child=row};
    }
    [STAThread] public static void Main(){
        bool first;
        using(var mutex=new Mutex(true,@"Local\RelayHarbor.Windows.v2",out first)){
            if(!first){MessageBox.Show("住宅 IP 助手已打开，请从任务栏切换。");return;}
            var app=new Application();
            var host=new Harbor(Bridge.Run);
            using(var tray=new Forms.NotifyIcon())
            using(var icon=System.Drawing.Icon.ExtractAssociatedIcon(Assembly.GetExecutingAssembly().Location))
            using(var menu=new Forms.ContextMenuStrip()){
                tray.Icon=icon;
                tray.Text="RelayHarbor · 住宅 IP 助手";
                tray.ContextMenuStrip=menu;
                Action restore=()=>{
                    tray.Visible=false;host.Win.Show();host.Win.WindowState=WindowState.Normal;
                    host.Win.Activate();host.Send("read",false);
                };
                tray.DoubleClick+=(s,e)=>restore();
                menu.Items.Add("打开住宅 IP 助手",null,(s,e)=>restore());
                menu.Items.Add("退出（停止监控并断开 Firefox 入口）",null,(s,e)=>app.Shutdown());
                host.Win.Closing+=(s,e)=>{
                    if(host.busy){e.Cancel=true;host.Toast("正在核对状态，请稍候");return;}
                    if(host.state!=null && (host.state.enabled || host.state.active!="off" || host.state.pending || host.state.hasProcessGuard || host.state.firefoxStatus!=null)){
                        e.Cancel=true;host.CloseDialog();host.Win.Hide();tray.Visible=true;
                        tray.ShowBalloonTip(2500,"RelayHarbor","已收至托盘，当前路由仍保留。",Forms.ToolTipIcon.Info);
                    }
                };
                try {app.Run(host.Win);} finally {Bridge.Stop();}
            }
        }
    }
 }
}
