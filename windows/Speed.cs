using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Security.Cryptography;
using System.Text;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Media;
using Forms=System.Windows.Forms;

namespace RelayHarbor.Standalone {
 public sealed class SpeedEntry {
    public StDelay Value;
    public long At;
    public bool Fresh(long now){
        return Value!=null&&At<=now&&now-At<TimeSpan.FromMinutes(Value.state=="ok"?5:1).Ticks;
    }
 }
 public sealed class SpeedSettings {
    public bool Auto=true,Hide,Fold,Refresh,MapIP=true,Failover,FailoverSubs;
    public double Width,Height;
    public int Order,Theme;
    public string Snapshot;
    public string Takeover="system";
    public Dictionary<string,SpeedEntry> Cache=new Dictionary<string,SpeedEntry>();
    public List<string> Stars=new List<string>();
 }
 public sealed partial class StandaloneUi {
    SpeedSettings speedPrefs=new SpeedSettings();
    readonly HashSet<string> leavesForSpeed=new HashSet<string>();
    readonly Dictionary<string,StDelay> displayDelays=new Dictionary<string,StDelay>();
    readonly HashSet<string> accepted=new HashSet<string>();
    int seenRun=-1;
    string prefsFile,currentSource,homeRevision;
    DateTime pauseSpeedUntil,nextAutomatic,homeUntil,nextRefresh,copyUntil;
    bool wasOnline,holdOffline;
    static bool Failed(StDelay d){return d!=null&&(d.state=="timeout"||d.state=="error");}
    static string SpeedInk(StDelay d){
        if(d==null)return "#5A708F";
        if(d.state=="pending")return "#205AD3";
        if(Failed(d))return "#B42334";
        if(d.ms<=0&&d.state!="ok")return "#5A708F";
        return d.ms<=100?"#007858":d.ms<=200?"#946500":d.ms<=300?"#BB4A00":"#BD2334";
    }
    static string SpeedFill(StDelay d){
        if(d==null)return "#E7EFFB";
        if(d.state=="pending")return "#DFEAFF";
        if(Failed(d))return "#FDE6EB";
        if(d.ms<=0&&d.state!="ok")return "#E7EFFB";
        return d.ms<=100?"#D5F7EA":d.ms<=200?"#FFF2BD":d.ms<=300?"#FFE6D2":"#FDE6EB";
    }
    static string SpeedText(StDelay d){
        return d==null?"未测速":d.state=="error"?"失败":d.state=="pending"?"测速中":d.text;
    }
    static int SpeedRank(StDelay d){
        return d==null?int.MaxValue-1:Failed(d)?int.MaxValue:d.ms>0?d.ms:int.MaxValue-2;
    }
    string StarKey(string node){return (state.activeId??"")+"\n"+node;}
    bool Favorite(string node){return speedPrefs.Stars.Contains(StarKey(node));}
    List<NodeRow> OrderNodes(List<NodeRow> rows){
        switch(speedPrefs.Order){
            case 1:return rows.OrderBy(x=>SpeedRank(FindDelay(x.Node))).ToList();
            case 2:return rows.OrderBy(x=>{var s=AtlasGeography.Lookup(x.Node);return s==null?"\uffff":s.Name;}).ToList();
            case 3:return rows.OrderByDescending(x=>Favorite(x.Node)).ThenBy(x=>SpeedRank(FindDelay(x.Node))).ToList();
            default:return rows;
        }
    }
    void LoadSpeedSettings(){
        if(!autoRefresh)return;
        var root=Environment.GetEnvironmentVariable("RH_STANDALONE_DATA");
        if(String.IsNullOrEmpty(root))root=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"RelayHarbor","v3");
        prefsFile=Path.Combine(root,"desktop-speed.bin");
        try{
            if(!File.Exists(prefsFile)||new FileInfo(prefsFile).Length>4000000)return;
            var bytes=ProtectedData.Unprotect(File.ReadAllBytes(prefsFile),null,DataProtectionScope.CurrentUser);
            var prefs=new JavaScriptSerializer{MaxJsonLength=4000000}.Deserialize<SpeedSettings>(Encoding.UTF8.GetString(bytes));
            if(prefs==null||prefs.Cache==null||prefs.Stars==null)return;
            speedPrefs=prefs;
            if(prefs.Width>=Win.MinWidth&&prefs.Height>=Win.MinHeight){
                Win.Width=Math.Min(prefs.Width,SystemParameters.WorkArea.Width);
                Win.Height=Math.Min(prefs.Height,SystemParameters.WorkArea.Height);
            }
        }catch(Exception){speedPrefs.Auto=false;}
    }
    void SaveSpeedSettings(){
        if(!autoRefresh||prefsFile==null)return;
        var temp=prefsFile+"."+Guid.NewGuid().ToString("N");
        try{
            if(Win.WindowState==WindowState.Normal){speedPrefs.Width=Win.Width;speedPrefs.Height=Win.Height;}
            Directory.CreateDirectory(Path.GetDirectoryName(prefsFile));
            var bytes=Encoding.UTF8.GetBytes(new JavaScriptSerializer{MaxJsonLength=4000000}.Serialize(speedPrefs));
            File.WriteAllBytes(temp,ProtectedData.Protect(bytes,null,DataProtectionScope.CurrentUser));
            if(File.Exists(prefsFile))File.Replace(temp,prefsFile,null);else File.Move(temp,prefsFile);
        }catch(Exception){try{File.Delete(temp);}catch(Exception){}}
    }
    void InitSpeed(){
        LoadSpeedSettings();
        var auto=Get<CheckBox>("AutoSpeed");auto.IsChecked=speedPrefs.Auto;
        auto.Click+=(s,e)=>{
            speedPrefs.Auto=auto.IsChecked==true;SaveSpeedSettings();
            pauseSpeedUntil=DateTime.MinValue;holdOffline=false;
            if(!speedPrefs.Auto&&state!=null&&state.delayRun.active&&state.delayRun.quiet)Execute(Cmd("delay_cancel"));
        };
        var map=Get<CheckBox>("AutoMapIP");
        var nodes=Get<CheckBox>("AutoNodeFailover");
        var subs=Get<CheckBox>("AutoSubFailover");
        map.IsChecked=speedPrefs.MapIP;
        nodes.IsChecked=speedPrefs.Failover;
        subs.IsEnabled=speedPrefs.Failover;
        subs.IsChecked=speedPrefs.Failover&&speedPrefs.FailoverSubs;
        RoutedEventHandler change=(s,e)=>{
            speedPrefs.MapIP=map.IsChecked==true;
            subs.IsEnabled=speedPrefs.Failover=nodes.IsChecked==true;
            if(!subs.IsEnabled)subs.IsChecked=false;
            speedPrefs.FailoverSubs=subs.IsChecked==true;
            SaveSpeedSettings();
            if(autoRefresh)RefreshState();
        };
        map.Click+=change;nodes.Click+=change;subs.Click+=change;
        var refresh=Get<CheckBox>("AutoSubscribe");refresh.IsChecked=speedPrefs.Refresh;
        refresh.Click+=(s,e)=>{speedPrefs.Refresh=refresh.IsChecked==true;SaveSpeedSettings();};
        var order=Get<ComboBox>("SpeedOrder");order.SelectedIndex=speedPrefs.Order;
        order.SelectionChanged+=(s,e)=>{speedPrefs.Order=order.SelectedIndex;ReorderSpeed();};
        var hide=Get<CheckBox>("HideFailed");hide.IsChecked=speedPrefs.Hide;
        hide.Click+=(s,e)=>{speedPrefs.Hide=hide.IsChecked==true;ReorderSpeed();};
        Get<ListBox>("PageNodes").AddHandler(Button.ClickEvent,new RoutedEventHandler((s,e)=>{
            var b=e.OriginalSource as Button;
            var row=b==null?null:b.DataContext as NodeRow;
            if(row==null||(string)b.Tag!="favorite"||!leavesForSpeed.Contains(row.Node))return;
            e.Handled=true;
            var key=StarKey(row.Node);
            if(!speedPrefs.Stars.Remove(key))speedPrefs.Stars.Insert(0,key);
            ReorderSpeed();
        }));
        Get<Button>("MapToggle").Click+=(s,e)=>{
            speedPrefs.Fold=!speedPrefs.Fold;ResizeAtlas(Get<Grid>("Root").ActualWidth);SaveSpeedSettings();
        };
        Get<Button>("CopyLocal").Click+=(s,e)=>{
            if(state==null||!state.connected||expired)return;
            try{Clipboard.SetText("127.0.0.1:"+state.port);copyUntil=DateTime.UtcNow.AddSeconds(2);RenderSpeed();}
            catch(Exception){ShowLocalError("剪贴板正忙，请重试。");}
        };
        Get<Button>("QuickSpeed").Click+=(s,e)=>ManualSpeed(QuickNodes(),true);
        Get<Button>("PageTestAll").Click+=(s,e)=>ManualSpeed(leavesForSpeed,true);
        Get<Button>("DropdownSpeed").Click+=(s,e)=>ManualSpeed(dropdownItems.Select(x=>x.Key),false);
    }
    void ReorderSpeed(){
        SaveSpeedSettings();
        if(state==null)return;
        RebuildPageNodes(true);RefreshAtlas();UpdateControls();
    }
    void AcceptSpeeds(){
        var atlas=state.atlas;
        string source=state.activeId??"";
        string snapshot=source+"|"+(atlas==null?"":atlas.snapshot)+"|"+(state.source==null?"":state.source.sha256);
        if(currentSource!=snapshot){
            currentSource=snapshot;holdOffline=false;pauseSpeedUntil=DateTime.MinValue;
            if(speedPrefs.Snapshot!=snapshot){speedPrefs.Cache.Clear();speedPrefs.Snapshot=snapshot;}
        }else if(wasOnline&&!state.connected)holdOffline=true;
        wasOnline=state.connected;
        if(wasOnline)holdOffline=false;
        leavesForSpeed.Clear();
        if(atlas!=null&&atlas.nodes!=null)leavesForSpeed.UnionWith(atlas.nodes);
        displayDelays.Clear();
        var now=DateTime.UtcNow;
        foreach(var entry in speedPrefs.Cache.ToArray()){
            if(entry.Value==null||!entry.Value.Fresh(now.Ticks)||!leavesForSpeed.Contains(entry.Key))speedPrefs.Cache.Remove(entry.Key);
            else displayDelays[entry.Key]=entry.Value.Value;
        }
        if(seenRun!=state.delayRun.id){accepted.Clear();seenRun=state.delayRun.id;}
        bool changed=false;
        foreach(var d in state.delays){
            if(d==null||String.IsNullOrEmpty(d.node)||d.state=="cancelled")continue;
            if(state.delayRun.speed&&d.state!="pending"&&leavesForSpeed.Contains(d.node)&&accepted.Add(d.node)){
                speedPrefs.Cache[d.node]=new SpeedEntry{At=now.Ticks,Value=d};
                changed=true;
            }
            if(!state.delayRun.speed||d.state=="pending"||speedPrefs.Cache.ContainsKey(d.node))displayDelays[d.node]=d;
        }
        string currentHome=atlas==null?null:atlas.homeRevision??atlas.revision;
        if(atlas==null||currentHome!=homeRevision){lastHome=null;homeUntil=DateTime.MinValue;}
        if(atlas!=null&&atlas.homeDelay!=null&&atlas.homeDelay.state!="pending"&&atlas.homeDelay.state!="cancelled"&&accepted.Add("\0home")){
            homeRevision=currentHome;homeUntil=now.AddMinutes(Failed(atlas.homeDelay)?1:5);
            lastHome=atlas.homeDelay;
        }
        if(!state.delayRun.active&&(changed||saveAfterBatch)){SaveSpeedSettings();saveAfterBatch=false;}
        else if(changed)saveAfterBatch=true;
    }
    bool saveAfterBatch;
    StDelay lastHome;
    string CurrentFront(){
        string n=state.atlas==null?null:state.atlas.homeFront;
        if(String.IsNullOrEmpty(n))n=atlasCurrent;
        return ResolveNode(n);
    }
    IEnumerable<string> QuickNodes(){
        return new[]{CurrentFront()}.Concat(quickRoutes).Select(ResolveNode).Where(n=>n!=null&&leavesForSpeed.Contains(n)).Distinct();
    }
    void ManualSpeed(IEnumerable<string> nodes,bool home){
        if(state==null||state.atlas==null||busy||expired)return;
        if(state.delayRun.active){Execute(Cmd("delay_cancel"));return;}
        StartSpeed(nodes,home,false);
    }
    void RequestVisibleSpeeds(){
        if(autoRefresh&&speedPrefs.Auto)Win.Dispatcher.BeginInvoke(new Action(()=>{
            if(!Busy&&!closing)SpeedTick();
        }));
    }
    void StartSpeed(IEnumerable<string> nodes,bool home,bool automatic){
        var cmd=Cmd("speed");
        cmd["nodes"]=nodes.Select(ResolveNode).Where(n=>n!=null&&leavesForSpeed.Contains(n)).Distinct().ToArray();
        cmd["atlasRevision"]=state.atlas.revision;cmd["auto"]=automatic;cmd["home"]=home;
        if(home)cmd["homeRevision"]=state.atlas.homeRevision;
        Execute(cmd);
    }
    bool SpeedTick(){
        // Only the live window starts the dispatcher clock.
        if(state==null||closing||expired||Editing||renameId!=null||choosingFront!=null||state.delayRun.active||
            (state.diagnostics!=null&&state.diagnostics.active)||
            (state.recovery!=null&&state.recovery.required)||state.status=="error"||
            (state.systemProxy!=null&&(state.systemProxy.confirmRequired||state.systemProxy.repairRequired)))return false;
        var now=DateTime.UtcNow;
        if(speedPrefs.Refresh&&!state.connected&&now>=nextRefresh){
            nextRefresh=now.AddMinutes(15);
            var entry=state.subscriptions.FirstOrDefault(s=>s!=null&&s.kind=="https"&&s.active&&!s.pending);
            DateTimeOffset stamp;
            if(entry!=null&&DateTimeOffset.TryParse(String.IsNullOrEmpty(entry.lastAttemptAt)?entry.updatedAt:entry.lastAttemptAt,out stamp)
                &&stamp.UtcDateTime<=now.AddDays(-1)){
                var cmd=Cmd("refresh");cmd["id"]=entry.id;Execute(cmd);return true;
            }
        }
        if(!speedPrefs.Auto||state.atlas==null||leavesForSpeed.Count==0||trayHidden||
           now<pauseSpeedUntil||now<nextAutomatic||!String.IsNullOrEmpty(state.error))return false;
        if(state.residential!=null&&state.residential.loaded&&state.dashboard!=null&&
           state.dashboard.Values.Any(d=>d!=null&&d.status=="pending"))return false;
        var group=PageSelectedGroupDef();
        bool dropdown=Get<Popup>("NodeDropdown").IsOpen;
        bool listing=page=="nodes"||dropdown||atlasChoices!=null;
        if(holdOffline&&!listing)return false;
        if(page!="home"&&!listing&&page!="residential")return false;
        IEnumerable<string> nodes=QuickNodes();
        if(dropdown)nodes=nodes.Concat(dropdownItems.Select(x=>x.Key));
        else if(atlasChoices!=null)nodes=nodes.Concat(atlasChoices.Where(c=>c.Node).Select(x=>x.Key));
        else if(page=="nodes"&&group!=null&&group.members!=null)nodes=nodes.Concat(group.members);
        var wanted=nodes.Select(ResolveNode).Where(n=>n!=null&&leavesForSpeed.Contains(n))
            .Distinct().Where(n=>!speedPrefs.Cache.ContainsKey(n)||!speedPrefs.Cache[n].Fresh(now.Ticks)).Take(80).ToArray();
        bool home=state.connected&&!String.IsNullOrEmpty(state.atlas.homeFront)&&homeUntil<=now;
        if(wanted.Length==0&&!home)return false;
        nextAutomatic=now.AddSeconds(2);
        StartSpeed(wanted,home,true);
        return true;
    }
    void RenderBadge(string key,StDelay d,string fallback){
        var label=Get<TextBlock>(key+"Time");
        label.Text=d==null?fallback:SpeedText(d);
        label.Foreground=BrushOf(!dark?SpeedInk(d):d==null||d.state=="pending"?"#B4C9E8":
            Failed(d)||d.ms>300?"#FF899B":d.ms>200?"#FFAF76":d.ms>100?"#FFE079":"#5DE4BA");
    }
    void RenderSpeed(){
        var status=Get<TextBlock>("WatchStatus");
        status.Visibility=Show(speedPrefs.Failover);
        status.Text=!speedPrefs.Failover?"自动切换已关闭":!state.connected?"连接后开始检测":
            state.systemProxy!=null&&state.systemProxy.confirmRequired?"等待确认或取消系统代理":
            state.watch!=null&&state.watch.checking?"正在检测前置节点…":
            state.watch==null||String.IsNullOrEmpty(state.watch.message)?"正在监测前置节点":state.watch.message;
        var front=CurrentFront();
        var d=FindDelay(front);
        var atlas=state.atlas;
        bool enabled=state.residential!=null&&state.residential.enabled;
        var home=atlas==null?null:atlas.homeDelay;
        if(home==null||home.state!="pending")home=DateTime.UtcNow<homeUntil?lastHome:null;
        Get<StackPanel>("HomeHop").Visibility=Show(enabled);
        Grid.SetColumnSpan(Get<StackPanel>("FrontHop"),enabled?1:3);
        RenderBadge("Front",d,leavesForSpeed.Contains(front)?"未测速":"未选定");
        Get<Border>("FrontBadge").ToolTip=RedactForDiagnostics(front??"未选择节点");
        RenderBadge("Home",home,!state.connected?"未连接":atlas==null||String.IsNullOrEmpty(atlas.homeFront)?"需固定节点":"未测速");
        var problem=Get<TextBlock>("SpeedTrouble");
        string why="";
        if(enabled&&state.connected&&Failed(home)){
            why=Failed(d)?"前置节点和住宅测速都未通过，请先检查节点。":
                d!=null&&d.state=="ok"?"前置节点可用，住宅访问 Cloudflare 失败。请在下方测试具体网站。":
                "住宅测速未通过，请检查前置节点。";
        }
        problem.Text=why;problem.Visibility=Show(why!="");
        Get<Border>("HomeBadge").ToolTip=why!=""?why:"经住宅代理访问 Cloudflare 204 的内核测速值。各网站首次连接耗时请看平台连通性。";
        Get<Button>("QuickSpeed").Content=state.delayRun.active?"取消 "+state.delayRun.done+"/"+state.delayRun.total:"测速";
        Get<Button>("DropdownSpeed").Content=state.delayRun.active?"取消":"测速";
        bool copied=DateTime.UtcNow<copyUntil;
        Get<Button>("CopyLocal").Content=copied?"已复制":"复制地址";
        Get<Button>("CopyLocal").ToolTip=copied?"已复制":"复制本机混合代理地址";
        var usage=state.usage;
        string warning="";
        if(usage!=null&&usage.known&&usage.total>0&&usage.used>=.9*usage.total)warning="流量已用 "+((double)usage.used/usage.total).ToString("P0");
        if(usage!=null&&usage.expire>0){
            double days=(usage.expire-(DateTime.UtcNow-new DateTime(1970,1,1)).TotalSeconds)/86400;
            if(days<=3)warning+=(warning==""?"":" · ")+(days<=0?"订阅已到期":"订阅将在 "+Math.Ceiling(days)+" 天内到期");
        }
        Get<TextBlock>("QuotaWarning").Text=warning;Get<TextBlock>("QuotaWarning").Visibility=Show(warning!="");
        UpdateSpeedRows(Get<ListBox>("NodeChoices"));UpdateSpeedRows(Get<ListBox>("AtlasItems"));
    }
    void AddTrayNodes(){
        var menu=new Forms.ToolStripMenuItem("切换节点");
        trayMenu.Items.Add(menu);
        trayMenu.Opening+=(s,e)=>{
            menu.DropDownItems.Clear();
            menu.Enabled=state!=null&&!Busy&&!expired&&state.atlas!=null&&leavesForSpeed.Count>0;
            if(!menu.Enabled)return;
            var revision=state.atlas.revision;
            var group=state.groups.FirstOrDefault(g=>!g.readOnly&&g.name==state.pickedGroup)
                    ??state.groups.FirstOrDefault(g=>!g.readOnly);
            bool useGroup=group!=null&&state.mode!="global"&&(state.residential==null||!state.residential.enabled);
            var options=useGroup?(group.members??new string[0]):state.atlas.nodes;
            foreach(var n in options.Where(leavesForSpeed.Contains).OrderByDescending(Favorite).ThenBy(n=>SpeedRank(FindDelay(n))).Take(15)){
                var node=n;
                var item=new Forms.ToolStripMenuItem(RedactForDiagnostics(node).Replace("&","&&")+"    "+RouteDelay(node));
                item.Checked=node==CurrentFront();
                item.Click+=(sender,args)=>{
                    if(state==null||expired||busy)return;
                    var cmd=Cmd(useGroup?"select":"set_front");
                    if(useGroup)cmd["group"]=group.name;
                    cmd["node"]=node;cmd["atlasRevision"]=revision;Execute(cmd);
                };
                menu.DropDownItems.Add(item);
            }
            menu.DropDownItems.Add("所有节点…",null,(sender,args)=>{RestoreWindow(true);ShowPage("nodes");});
        };
    }
 }
}
