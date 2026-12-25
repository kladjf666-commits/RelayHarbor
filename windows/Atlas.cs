using System;
using System.Linq;
using System.Collections.Generic;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Controls.Primitives;
using System.Windows.Input;

namespace RelayHarbor.Standalone {
 public sealed partial class StandaloneUi {
    static readonly string[] AtlasCells={"TakeoverCard","NodeCell","IPCell","TrafficCell"};
    static readonly string[] atlasTabs={"AtlasDefault","AtlasApps","AtlasLive"};
    readonly string[] quickRoutes=new string[3];
    readonly Dictionary<string,List<string>> buckets=new Dictionary<string,List<string>>();
    WorldMap world;
    int atlasTab;
    string scopeKey,appPath,atlasContext,atlasGroup,atlasCurrent,atlasAction,atlasKey;
    bool atlasLocked;
    List<string> atlasOptions;
    List<Pick> atlasChoices;
    sealed class Pick {
        internal string Key,Label;
        internal bool Node;
        internal Action Choose;
        public Pick(string key,string label,Action choose=null){Key=key;Label=label;Choose=choose;}
    }
    void InitAtlas(){
        var menu=Get<Popup>("NodeDropdown");
        var anchor=Get<Button>("OpenNodes");
        var filter=Get<TextBox>("NodeFilter");
        menu.PlacementTarget=anchor;
        anchor.Click+=(s,e)=>OpenNodeDropdown();
        filter.TextChanged+=(s,e)=>FilterDropdown();
        menu.Child.PreviewKeyDown+=(s,e)=>{
            if(e.Key==Key.Escape){menu.IsOpen=false;anchor.Focus();e.Handled=true;}
            if(e.Key==Key.Enter&&filter.IsKeyboardFocused){
                var first=Get<ListBox>("NodeChoices").Items.OfType<Button>().FirstOrDefault();
                if(first!=null)first.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
                e.Handled=true;
            }
        };
        world=new WorldMap(Get<Canvas>("World"),PickSite);
        Get<Grid>("AtlasLayout").SizeChanged+=(s,e)=>AlignAtlasPanels();
        for(int i=0;i<3;i++){
            int slot=i;
            Get<Button>("RoutePick"+slot).Click+=(s,e)=>UseRoute(quickRoutes[slot]);
            Get<Button>(atlasTabs[i]).Click+=(s,e)=>{
                CloseAtlasPicker(); atlasTab=slot; RefreshAtlas();
            };
        }
        Get<Button>("AtlasClose").Click+=(s,e)=>CloseAtlasPicker();
        Get<TextBox>("AtlasFilter").TextChanged+=(s,e)=>FilterAtlas();
        Get<Button>("ZoomIn").Click+=(s,e)=>world.Zoom(1.45);
        Get<Button>("ZoomOut").Click+=(s,e)=>world.Zoom(1/1.45);
        Get<Button>("ZoomFit").Click+=(s,e)=>world.Fit();
        Get<Button>("AtlasList").Click+=(s,e)=>{if(atlasLocked||atlasOptions==null||atlasOptions.Count==0)OpenNodeDropdown();else PickNodes(atlasOptions);};
        Get<Button>("AtlasScope").Click+=(s,e)=>OpenScope();
    }
    List<Pick> dropdownItems=new List<Pick>();
    void OpenNodeDropdown(){
        if(busy||expired||state==null)return;
        if(state.source==null){ShowPage("subscriptions");return;}
        var group=state.groups.FirstOrDefault(g=>g!=null&&!g.readOnly&&g.name==atlasGroup)
            ??state.groups.FirstOrDefault(g=>g!=null&&!g.readOnly&&g.name==state.pickedGroup)
            ??state.groups.FirstOrDefault(g=>g!=null&&!g.readOnly);
        bool home=state.residential!=null&&state.residential.enabled;
        bool global=home?state.residential.mode=="global":state.mode=="global";
        bool leaf=global||group==null||home;
        var members=leaf?(state.atlas==null?null:state.atlas.nodes):group.members;
        if(members==null||members.Length==0){ShowLocalError("订阅中没有可选节点。");return;}
        string current=leaf?(home?state.residential.front:state.front):group.now;
        var revision=state.atlas==null?null:state.atlas.revision;
        Get<TextBlock>("DropdownTitle").Text=(leaf?"选择节点":RedactForDiagnostics(group.name))+
            (state.connected?"":" · 连接时生效");
        dropdownItems=members.Distinct().OrderByDescending(Favorite).Select(n=>new Pick(n,
            (n==current?"✓  ":"")+(Favorite(n)?"★  ":"")+RedactForDiagnostics(n),()=>{
                bool inGroup=group!=null&&group.members!=null&&group.members.Contains(n);
                var cmd=Cmd(inGroup?"select":"set_front");
                if(inGroup)cmd["group"]=group.name;
                cmd["node"]=n;
                if(revision!=null)cmd["atlasRevision"]=revision;
                Execute(cmd);
            }){Node=true}).ToList();
        var filter=Get<TextBox>("NodeFilter");
        filter.Clear();FilterDropdown();
        Get<Popup>("NodeDropdown").IsOpen=true;filter.Focus();
        RequestVisibleSpeeds();
    }
    void FilterDropdown(){
        string query=Get<TextBox>("NodeFilter").Text.Trim();
        var list=Get<ListBox>("NodeChoices");list.Items.Clear();
        AddAtlasRows(list,dropdownItems.Where(x=>x.Label.IndexOf(query,StringComparison.OrdinalIgnoreCase)>=0).ToArray(),0);
        if(list.Items.Count==0)list.Items.Add("没有匹配结果");
    }
    void RefreshAtlas(){
        if(state!=null&&state.groups!=null)RenderRoutes(state.connected&&!expired,state.residential!=null&&state.residential.enabled);
    }
    bool CloseAtlasPicker(){
        var picker=Get<Border>("AtlasPicker");
        var menu=Get<Popup>("NodeDropdown");
        bool wasOpen=menu.IsOpen;menu.IsOpen=false;
        if(picker.Visibility!=Visibility.Visible)return wasOpen;
        picker.Visibility=Visibility.Collapsed;
        atlasChoices=null;
        Get<ListBox>("AtlasItems").Items.Clear();
        return true;
    }
    void ShowAtlasPicker(string title,List<Pick> choices){
        if(choices.Count==0)return;
        var search=Get<TextBox>("AtlasFilter");
        Get<TextBlock>("AtlasPickerTitle").Text=title;
        atlasChoices=choices;
        Get<Border>("AtlasPicker").Visibility=Visibility.Visible;
        search.Clear();FilterAtlas();search.Focus();
    }
    void FilterAtlas(){
        if(atlasChoices==null)return;
        string filter=Get<TextBox>("AtlasFilter").Text.Trim();
        var list=Get<ListBox>("AtlasItems");list.Items.Clear();
        var matches=atlasChoices.Where(x=>x.Label.IndexOf(filter,StringComparison.OrdinalIgnoreCase)>=0).ToArray();
        AddAtlasRows(list,matches,0);
        if(list.Items.Count==0)list.Items.Add("没有匹配结果");
    }
    void AddAtlasRows(ListBox list,Pick[] choices,int offset){
        const int batch=80;
        foreach(var option in choices.Skip(offset).Take(batch)){
            var item=option;
            var b=new Button{Style=(Style)Win.FindResource("Weak"),Height=34,HorizontalContentAlignment=HorizontalAlignment.Left,
                Background=BrushOf("#EEF4FF"),Foreground=BrushOf("#164FA7"),ToolTip=item.Label,
                Content=new TextBlock{Text=item.Label,TextTrimming=TextTrimming.CharacterEllipsis}};
            if(item.Node){
                var row=new DockPanel();
                var badge=new Border{CornerRadius=new CornerRadius(10),Padding=new Thickness(7,2,7,2),
                    Child=new TextBlock{FontSize=12,FontWeight=FontWeights.SemiBold}};
                DockPanel.SetDock(badge,Dock.Right);
                row.Children.Add(badge);
                row.Children.Add(new TextBlock{Text=item.Label,VerticalAlignment=VerticalAlignment.Center,
                    TextTrimming=TextTrimming.CharacterEllipsis,Margin=new Thickness(0,0,6,0)});
                b.HorizontalContentAlignment=HorizontalAlignment.Stretch;b.Tag=item;b.Content=row;
                UpdateSpeedRow(b);
            }
            b.Click+=(sender,e)=>{CloseAtlasPicker();item.Choose();};
            list.Items.Add(b);
        }
        if(choices.Length>offset+batch){
            var more=new Button{Style=(Style)Win.FindResource("Secondary"),Content="显示更多 · 剩余 "+(choices.Length-offset-batch)};
            more.Click+=(s,e)=>{list.Items.Remove(more);AddAtlasRows(list,choices,offset+batch);};
            list.Items.Add(more);
        }
    }
    void UpdateSpeedRows(ListBox list){
        foreach(var b in list.Items.OfType<Button>())if(b.Tag is Pick)UpdateSpeedRow(b);
    }
    void UpdateSpeedRow(Button button){
        var item=(Pick)button.Tag;
        var d=FindDelay(ResolveNode(item.Key));
        var badge=(Border)((DockPanel)button.Content).Children[0];
        var text=(TextBlock)badge.Child;
        text.Text=SpeedText(d);text.Foreground=BrushOf(SpeedInk(d));badge.Background=BrushOf(SpeedFill(d));
    }
    void PickSite(string city){
        List<string> nodes;
        if(!buckets.TryGetValue(city,out nodes)||nodes.Count==0)return;
        if(atlasLocked||nodes.Count==1)UseRoute(nodes[0]);else PickNodes(nodes);
    }
    void PickNodes(IEnumerable<string> nodes){
        ShowAtlasPicker("选择节点",nodes.Select(n=>new Pick(n,
            (n==atlasCurrent?"✓  ":"")+RedactForDiagnostics(n),()=>UseRoute(n)){Node=true}).ToList());
        RequestVisibleSpeeds();
    }
    void UseRoute(string target){
        if(busy||expired||state==null)return;
        if(String.IsNullOrEmpty(target)||atlasLocked){
            OpenNodeDropdown();return;
        }
        if(!atlasOptions.Contains(target))return;
        var cmd=Cmd(atlasAction);
        if(atlasAction=="select")cmd["group"]=atlasGroup;
        cmd["node"]=target;
        if(state.atlas!=null)cmd["atlasRevision"]=state.atlas.revision;
        Execute(cmd);
    }
    const double AtlasGap=14;
    void AlignAtlasPanels(){
        var board=Get<Grid>("AtlasLayout");
        var map=Get<Grid>("MapPanel");
        var console=Get<Border>("AtlasConsole");
        bool side=Grid.GetColumn(map)==1&&!speedPrefs.Fold;
        // Round down in physical pixels so any odd pixel stays in the gutter.
        double dpi=VisualTreeHelper.GetDpi(board).DpiScaleX;
        double width=side&&board.ActualWidth>AtlasGap?
            Math.Floor((board.ActualWidth*dpi-Math.Round(AtlasGap*dpi))/2)/dpi:Double.NaN;
        console.Width=map.Width=width;
        console.HorizontalAlignment=side?HorizontalAlignment.Left:HorizontalAlignment.Stretch;
        map.HorizontalAlignment=side?HorizontalAlignment.Right:HorizontalAlignment.Stretch;
    }
    void ResizeAtlas(double width){
        bool labels=width>=970,full=width>=1090,side=width>=1080&&!speedPrefs.Fold;
        double pad=width<660?10:width<970?16:22;
        double inner=Math.Min(1340,width)-pad*2-20;
        Get<TextBlock>("Wordmark").Visibility=Show(width>=730);
        Get<TextBlock>("StatusText").Visibility=Show(width>=610);
        Get<Border>("StatusChip").Padding=width>=610?new Thickness(10,6,10,6):new Thickness(0);
        Get<System.Windows.Shapes.Ellipse>("StatusDot").Margin=new Thickness(0,0,width>=610?7:0,0);
        Get<TextBlock>("StatusText").MaxWidth=full?162:118;
        foreach(string key in new[]{"Home","Subscriptions","Nodes","Residential","Apps","Diagnostics","Settings"}){
            Get<TextBlock>("Label"+key).Visibility=Show(labels);
            var nav=Get<Button>("Nav"+key);
            nav.Padding=new Thickness(width<520?7:full?12:9,0,width<520?7:full?12:9,0);
        }
        var header=Get<DockPanel>("Bar");
        header.Margin=new Thickness(pad,0,pad,0);
        header.Height=width<660?58:66;
        Get<StackPanel>("Pages").Margin=new Thickness(pad,14,pad,16);
        var board=Get<Grid>("AtlasLayout");
        var map=Get<Grid>("MapPanel");
        var console=Get<Border>("AtlasConsole");
        map.Visibility=Show(!speedPrefs.Fold);
        Get<Button>("MapToggle").Content=speedPrefs.Fold?"展开地图":"收起地图";
        double consoleWidth=side?(inner-AtlasGap)/2:inner;
        board.ColumnDefinitions[0].Width=new GridLength(1,GridUnitType.Star);
        board.ColumnDefinitions[1].Width=new GridLength(side?1:0,GridUnitType.Star);
        Grid.SetColumn(map,side?1:0);Grid.SetRow(map,side?0:1);
        map.Margin=side?new Thickness(0):new Thickness(0,12,0,0);
        AlignAtlasPanels();
        map.Height=side?Double.NaN:Math.Max(374,Math.Min(556,inner*.78+32));
        map.MinHeight=side?Math.Max(428,Math.Min(550,inner*.40)):0;
        var cells=Get<Grid>("Cells");
        bool narrow=consoleWidth<477;
        Get<Viewbox>("Beacon").Height=narrow?106:134;
        cells.ColumnDefinitions[1].Width=new GridLength(narrow?0:1,GridUnitType.Star);
        for(int i=0;i<AtlasCells.Length;i++){
            var cell=Get<Border>(AtlasCells[i]);
            Grid.SetColumn(cell,narrow?0:i%2);Grid.SetRow(cell,1+(narrow?i:i/2));
            cell.BorderThickness=new Thickness(narrow?0:i%2,i>=(narrow?1:2)?1:0,0,0);
            cell.Padding=new Thickness(consoleWidth<564?12:16,11,consoleWidth<564?12:16,11);
        }
        Get<TextBlock>("CurrentNode").MaxWidth=!narrow&&consoleWidth<560?82:110;
    }
    string RouteDelay(string name){
        var d=String.IsNullOrEmpty(name)?null:FindDelay(ResolveNode(name));
        return expired?"待核验":d!=null&&d.state=="error"?d.text:SpeedText(d);
    }

    readonly List<Pick> scopes=new List<Pick>();
    void OpenScope(){
        if(atlasTab==1){
            var choices=new List<Pick>();
            foreach(var app in (state.residential==null?null:state.residential.apps)??new StResApp[0]){
                var a=app;
                choices.Add(new Pick(a.path,AppLabel(a)+"   ·   "+(a.policy=="original"?"原订阅":"仅住宅 IP"),
                    ()=>{appPath=a.path;RefreshAtlas();}));
            }
            if(choices.Count==0)ShowPage("apps");else ShowAtlasPicker("选择应用",choices);
        }else if(atlasTab==0){
            if(scopes.Count>1)ShowAtlasPicker("选择线路",scopes);
            else if(!atlasLocked&&atlasOptions.Count>0)PickNodes(atlasOptions);
            else ShowPage("nodes");
        }
    }
    static string AppLabel(StResApp app){
        string name=app.name;
        if(String.IsNullOrEmpty(name))name=(app.path??"应用").Split('\\').Last();
        return RedactForDiagnostics(name);
    }
    void AddScope(string key,string label){
        scopes.Add(new Pick(key,RedactForDiagnostics(label),()=>{scopeKey=key;RefreshAtlas();}));
    }
    readonly HashSet<string> atlasGroupNames=new HashSet<string>();
    string ResolveNode(string name){
        if(!atlasGroupNames.Contains(name??""))return name;
        var seen=new HashSet<string>();
        while(!String.IsNullOrEmpty(name)){
            var group=state.groups.FirstOrDefault(g=>g!=null&&g.name==name);
            if(group==null)return name;
            if(!seen.Add(name))return null;
            name=group.now;
        }
        return null;
    }
    static bool Candidate(string n){
        return !String.IsNullOrWhiteSpace(n)&&n!="DIRECT"&&n!="REJECT"&&n!="REJECT-DROP"&&n!="PASS"&&n!="GLOBAL";
    }
    void RenderRoutes(bool active,bool residential){
        var res=state.residential;
        var data=state.atlas;
        string context=String.Join("\n",state.activeId,state.source==null?null:state.source.sha256,state.mode,
            residential?res.mode:"off",state.pickedGroup);
        if(context!=atlasContext){
            scopeKey=String.IsNullOrEmpty(state.pickedGroup)?null:"g"+state.pickedGroup;appPath=null;CloseAtlasPicker();atlasContext=context;
        }
        var groups=state.groups.Where(g=>g!=null&&g.members!=null&&g.members.Length>0).ToList();
        atlasGroupNames.Clear();foreach(var g in groups)atlasGroupNames.Add(g.name);
        var leaves=(data!=null&&data.nodes!=null?data.nodes:groups.SelectMany(g=>g.members)
            .Where(n=>!groups.Any(g=>g.name==n)).ToArray()).Where(Candidate).Distinct().ToList();
        var targets=data==null?null:data.ruleTargets;
        bool rule=residential?res.mode!="global":state.mode=="rule";
        bool direct=!residential&&state.mode=="direct";
        bool applied=active&&(!residential||res.loaded);
        var apps=res==null?new StResApp[0]:res.apps??new StResApp[0];
        var app=apps.FirstOrDefault(a=>a.path==appPath)??apps.FirstOrDefault();
        bool live=atlasTab==2,byApp=atlasTab==1;
        bool original=byApp&&app!=null&&app.policy=="original";
        bool home=residential&&!original;
        scopes.Clear();
        if(rule&&!direct){
            foreach(var g in groups.OrderBy(g=>g.readOnly)){
                AddScope("g"+g.name,(g.readOnly?"自动组 · ":"策略组 · ")+g.name);
            }
            if(residential&&targets!=null)foreach(string t in targets)
                if(leaves.Contains(t))AddScope("n"+t,"规则指定 · "+t);
        }
        if(!residential&&rule&&leaves.Count>0)AddScope("all","订阅全览 · 只读");
        if(!direct&&!rule)AddScope("f","全局节点");
        var scope=scopes.FirstOrDefault(c=>c.Key==scopeKey)??scopes.FirstOrDefault();
        string key=scope==null?"":scope.Key;
        var selected=byApp||live?null:groups.FirstOrDefault(g=>"g"+g.name==key);
        atlasGroup=selected==null?null:selected.name;
        bool front=key=="f"||byApp;
        atlasAction=front?"set_front":"select";
        atlasLocked=live||direct||expired||(active&&residential&&!res.loaded)||(!front&&(selected==null||selected.readOnly))||
                    (byApp&&(app==null||app.missing||original||!home));
        atlasCurrent=front?(home?res.front:state.front):selected!=null?selected.now:key.StartsWith("n")?key.Substring(1):null;
        string resolved=ResolveNode(atlasCurrent);
        string reason="";
        if(byApp){
            if(app==null)reason="尚未添加应用策略";
            else if(app.missing)reason="应用路径无效";
            else if(!String.IsNullOrEmpty(app.adapter)&&(!app.firefoxBound||state.firefox==null||!state.firefox.verified))
                reason="专用入口尚未核验";
            else if(original)reason="原订阅分流 · 按目标匹配";
            else if(!home)reason="住宅已关闭 · 仅住宅应用拒绝连接";
        }
        if(direct&&!byApp)reason="直连模式";
        if(!String.IsNullOrEmpty(reason)||live){atlasCurrent=resolved=null;atlasLocked=true;}
        atlasOptions=live||reason!=""?new List<string>():(front||key=="all")?leaves:selected==null?
            (Candidate(atlasCurrent)?new List<string>{atlasCurrent}:new List<string>()):
            selected.members.Where(Candidate).Distinct().ToList();
        if(key=="all"&&!byApp&&!live)reason="订阅节点全览 · 选择策略组后切换";
        string scopeLabel=live?"内核采样":byApp?(app==null?"管理应用":AppLabel(app)):
            direct?"直连":scope==null?"节点列表":scope.Label;
        var label=Get<TextBlock>("ScopeText");
        label.Text=scopeLabel+(live?"":"  ▾");label.ToolTip=scopeLabel;
        Get<Button>("AtlasScope").IsEnabled=!live&&!busy&&!expired;
        for(int j=0;j<3;j++){
            var tab=Get<Button>(atlasTabs[j]);
            tab.Background=BrushOf(atlasTab==j?"#E6EFFF":"#FFFFFF");
            tab.Foreground=BrushOf(atlasTab==j?"#1959D7":"#51627D");
        }
        string revision=data==null?"":data.revision;
        var newKey=String.Join("\n",revision,atlasTab.ToString(),scopeLabel,atlasCurrent,atlasLocked.ToString(),String.Join("\n",atlasOptions));
        if(newKey!=atlasKey){CloseAtlasPicker();atlasKey=newKey;}
        RenderQuick(expired?"待核验":live?"连接采样":reason!=""?reason:RedactForDiagnostics(atlasCurrent??"所有节点"));
        RenderMap(applied,home,resolved,reason,scopeLabel);
    }
    void RenderQuick(string display){
        if(state.residential!=null&&state.residential.enabled&&!expired)
            display=RedactForDiagnostics(state.residential.front??"");
        Get<TextBlock>("CurrentNode").Text=String.IsNullOrEmpty(display)?"选择节点":display;
        Get<Button>("OpenNodes").ToolTip=display+" · 点击选择节点";
        var options=atlasOptions.OrderByDescending(Favorite).Take(3).ToList();
        if(atlasOptions.Contains(atlasCurrent)&&!options.Contains(atlasCurrent))options.Insert(0,atlasCurrent);
        for(int i=0;i<3;i++){
            var n=quickRoutes[i]=i<options.Count?options[i]:null;
            var button=Get<Button>("RoutePick"+i);
            var caption=Get<TextBlock>("RouteName"+i);
            bool pick=n!=null&&n==atlasCurrent&&!expired;
            string safe=n==null?"":RedactForDiagnostics(n);
            caption.Text=n!=null?safe:i==0?"节点列表":"—";
            caption.MaxWidth=Get<Grid>("Cells").ColumnDefinitions[1].Width.Value==0?88:63;
            var timing=Get<TextBlock>("RouteDelay"+i);
            timing.Text=n==null?(i==0?"查看":""):RouteDelay(n);
            timing.FontSize=12;timing.FontWeight=FontWeights.SemiBold;
            var d=expired?null:FindDelay(ResolveNode(n));
            timing.Foreground=BrushOf(!dark&&!pick?SpeedInk(d):d==null||d.state=="pending"?"#BAD1F4":
                Failed(d)||d.ms>300?"#FF929D":d.ms>200?"#FFB879":d.ms>100?"#FFDD72":"#57DFB4");
            button.ToolTip=n==null?"查看节点":safe+" · "+RouteDelay(n)+(atlasLocked?" · 展开节点列表":"");
            button.Background=BrushOf(pick?"#153D9D":"#F3F7FE");
            button.Foreground=pick?Brushes.White:BrushOf("#415B81");
            button.IsEnabled=!busy&&!expired&&(n!=null||i==0);
        }
    }
    static Point? IPLocationPoint(StProbe sample){
        if(sample==null||sample.status!="ok"||sample.coords==null||sample.coords.Length!=2||
            !(Math.Abs(sample.coords[0])<=90&&Math.Abs(sample.coords[1])<=180))return null;
        return new Point(sample.coords[1],sample.coords[0]);
    }
    void RenderMap(bool applied,bool home,string resolved,string reason,string scope){
        var pins=new Dictionary<string,MapPin>();
        buckets.Clear();
        var flows=!applied||state.atlas==null?null:state.atlas.flows;
        bool live=atlasTab==2;
        string trail=reason;
        bool chain=applied&&home&&Candidate(resolved);
        string hint="按名称示意 · 非实测路径";
        if(live){
            int total=0,direct=0,other=0,houses=0;
            foreach(var flow in flows??new AtlasFlow[0]){
                total+=flow.count;
                if(flow.kind=="direct"){direct+=flow.count;continue;}
                if(flow.kind=="home")houses+=flow.count;
                var site=world.Lookup(flow.node);
                if(site==null){other+=flow.count;continue;}
                MapPin pin;
                if(!pins.TryGetValue(site.Name,out pin))pins[site.Name]=pin=new MapPin(site);
                pin.Count+=flow.count;pin.Selected=true;
                pin.Title=site.Name;pin.Detail=pin.Count+" 条连接";
            }
            trail=flows==null?"等待内核采样":total==0?"暂无活跃连接":
                total+" 条连接    ·    直连 "+direct+"    ·    住宅 "+houses+"    ·    未定位 "+other;
            hint="按内核链路汇总 · 不推测缺失前置";
            chain=houses>0;
        }else{
            foreach(var n in atlasOptions){
                var site=world.Lookup(ResolveNode(n));
                if(site==null)continue;
                MapPin pin;
                if(!pins.TryGetValue(site.Name,out pin)){
                    pins[site.Name]=pin=new MapPin(site);
                    buckets[site.Name]=new List<string>();
                }
                buckets[site.Name].Add(n);
                pin.Count++;
                if(pin.Count==1||n==atlasCurrent){
                    pin.Title=RedactForDiagnostics(n);pin.Detail=RouteDelay(n);
                    pin.Selected=applied&&n==atlasCurrent;
                }
            }
            foreach(var p in pins.Values)if(p.Count>1){
                p.Title=p.Site.Name+"  × "+p.Count;
                p.Detail=p.Selected?p.Detail:"选择节点";
            }
            if(trail==""){
                if(resolved=="DIRECT"||resolved=="REJECT"||resolved=="REJECT-DROP")trail=resolved=="DIRECT"?"本机  →  直连":"该规则拒绝连接";
                else if(!Candidate(resolved))trail="请选择策略组或节点";
                else trail="本机  →  "+RedactForDiagnostics(resolved)+(chain?"  →  住宅 IP":"");
            }
            if(atlasOptions.Count>0&&pins.Count==0)hint="位置未知 · 可用列表切换";
            else if(Candidate(resolved)&&world.Lookup(resolved)==null)hint="当前节点位置未知 · 线路示意";
            else if(atlasLocked&&applied&&reason=="")hint="只读策略 · 非实测路径";
            else if(home&&state.residential.mode=="rule"&&atlasAction=="set_front")hint="住宅 IP 跟随所选节点";
        }
        if(expired)trail="连接状态待核验";
        else if(!state.connected)trail=state.source==null?"添加订阅后查看线路":"尚未连接 · 节点位置预览";
        else if(!applied&&!live)trail="住宅策略尚未加载";
        StProbe probe=null;
        if(applied&&!live&&atlasTab==0&&state.dashboard!=null)state.dashboard.TryGetValue("ip",out probe);
        Point? exit=IPLocationPoint(probe);
        var watch=applied&&state.watch!=null&&state.watch.automatic?state.watch:null;
        var origin=watch==null?null:watch.origin;
        var previous=watch==null||atlasTab!=0?null:watch.previous;
        // A fixed residential dialer returns a leaf even when the displayed scope
        // is a selector. A different selector sharing this leaf is not evidence.
        bool verified=chain&&exit.HasValue&&probe.residential&&Candidate(probe.homeTarget)&&
            (probe.homeTarget==(atlasGroup??atlasCurrent)||
             (probe.homeTarget==resolved&&state.atlas!=null&&state.atlas.homeFront==resolved));
        if(chain&&!verified)hint=live?"仅绘制已知前置 · 住宅出口未定位":"住宅出口未定位 · 线路示意";
        if(exit.HasValue)hint=verified?"住宅查询出口 · "+IPProvider(probe)+" · 仅代表本次查询":
            chain?IPProvider(probe)+" 查询出口 · 未确认当前住宅链":"查询出口仅代表 "+IPProvider(probe)+" 请求";
        if(chain&&atlasTab==1)hint="住宅 IP 跟随所选节点";
        if(chain&&atlasTab==0&&probe!=null&&probe.status=="pending")hint="正在查询出口位置…";
        var text=Get<TextBlock>("AtlasTrail");text.Text=trail;text.ToolTip=scope+" · "+trail;
        text=Get<TextBlock>("AtlasNote");text.Text=hint;text.ToolTip=hint+(IPLocationPoint(origin).HasValue?
            "。起点按连接前 IP 近似定位，节点城市按名称匹配。":"。起点仅为示意，节点城市按名称匹配。")+"滚轮缩放，拖动平移，双击聚焦。";
        Get<Button>("AtlasList").Content=atlasOptions.Count==0||atlasLocked?"选择节点":"所有节点 · "+atlasOptions.Count;
        world.Update(pins.Values.ToList(),applied&&(!live||flows!=null),live,exit,verified,
            exit.HasValue?(String.IsNullOrWhiteSpace(probe.location)?IPProvider(probe):RedactForDiagnostics(probe.location)):"",!busy&&!expired,
            IPLocationPoint(origin),origin==null?"":origin.location,IPLocationPoint(previous),
            previous==null?"":previous.location);
    }
 }
}
