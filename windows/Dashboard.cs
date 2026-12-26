using System;
using System.Collections.Generic;
using System.Linq;
using System.Net;
using System.Net.NetworkInformation;
using System.Net.Sockets;
using Microsoft.Win32;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Shapes;

namespace RelayHarbor.Standalone {
 public class BadgeRow {
    public string Badge {get;set;}
    public string BadgeFill {get;set;}
    public string BadgeInk {get;set;}
    public BadgeRow(){BadgeFill="#F2F5F9";BadgeInk="#475569";}
 }
 public sealed partial class StandaloneUi {
    static NodeRow MakeNode(string name,string display,bool current,StDelay delay) {
        var row=new NodeRow {Node=name, Display=display, Detail=current?"当前节点":"可用选项", Badge="未测速"};
        if(delay==null)return row;
        row.Badge=SpeedText(delay);
        row.BadgeFill=SpeedFill(delay);
        row.BadgeInk=SpeedInk(delay);
        return row;
    }
    static Visibility Show(bool yes){return yes?Visibility.Visible:Visibility.Collapsed;}
    bool Editing { get { return Get<Grid>("Overlay").Visibility==Visibility.Visible; } }
    static readonly string[] SiteNames={"ChatGPT","Claude","Gemini","YouTube"};
    string revealedIP;
    bool CanProbe {get{return state!=null&&state.connected&&!expired&&!busy&&
        (state.residential==null||!state.residential.enabled||state.residential.loaded);}}
    StProbe Result(string key){
        StProbe value;
        return state!=null&&state.connected&&!expired&&state.dashboard!=null&&
            state.dashboard.TryGetValue(key,out value)?value:null;
    }
    void RunTest(string target){
        if(!CanProbe)return;
        var cmd=Cmd("dashboard_probe");
        cmd["target"]=target;
        if(target=="http"||target=="ws")cmd["url"]=Get<TextBox>(target=="http"?"HttpUrl":"WsUrl").Text.Trim();
        Execute(cmd);
    }
    static string ProbeText(StProbe item){
        switch(item.status){
            case "pending":return item.queued?"排队中":"检测中…";
            case "redirect":return "重定向";
            case "limited":return item.http>0?"HTTP "+item.http:"探测请求被拒绝";
            case "ip_rate_limit":return "查询限流";
            case "ip_http":return "查询站 HTTP "+item.http;
            case "ip_invalid":return "查询响应异常";
            case "ip_route_changed":return "出口路径不一致";
            case "ok":return item.ms+" ms";
            case "response":return "HTTP "+item.http;
            case "timeout":return "超时";
            case "proxy_auth":return "代理认证失败";
            case "proxy_cert":return "代理证书异常";
            case "proxy_protocol":return "代理协议不符";
            case "proxy_timeout":return "住宅链路超时";
            case "proxy_response":return "代理响应异常";
            case "proxy_dns":return "住宅链路解析失败";
            case "proxy_closed":return "住宅链路断开";
            case "proxy_refused":return "住宅链路拒绝连接";
            case "certificate":return "证书不受信任";
            case "expired":return "证书已过期";
            case "hostname":return "证书域名不符";
            case "closed":return "连接被中断";
            case "local_closed":return "本机隧道中断";
            case "tls_closed":return "握手时断开";
            case "rule_reject":return "本机规则拒绝";
            case "http_closed":return "握手后断开";
            case "tls":return "TLS 握手失败";
            case "invalid":return "请检查协议、主机和端口，地址不能含账号、空格或片段";
            case "handshake":return "WebSocket 握手失败";
            case "busy":return "稍后重试";
            default:return "检测失败";
        }
    }
    static string ProxyHint(string status){
        switch(status){
            case "local_closed":return "本机代理尚未确认 CONNECT 请求，连接已关闭";
            case "tls_closed":return "本机代理已接受 CONNECT，目标站 TLS 握手未完成。尚不能确认是哪一跳断开";
            case "rule_reject":return "本次测试命中内核 REJECT 规则，请检查订阅分流。未发送到住宅入口";
            case "http_closed":return "目标站 TLS 握手已完成，未收到完整的 HTTP 响应";
            case "proxy_auth":return "核对住宅账号、密码和服务商 IP 白名单";
            case "proxy_protocol":return "核对代理端口是否支持 TLS";
            case "proxy_cert":return "核对代理服务器域名和证书有效期";
            case "proxy_response":return "未收到有效的 HTTP 代理响应，请核对入口和端口，或更换前置节点复测";
            case "proxy_dns":return "请检查前置节点或住宅入口的域名解析";
            case "proxy_timeout":case "proxy_closed":case "proxy_refused":
                return "本次请求命中住宅链路，建连失败。节点延迟只代表第一跳，请用同一节点对比普通和住宅线路";
            default:return "";
        }
    }
    readonly HashSet<string> editedResults=new HashSet<string>();
    void RenderLinks(){
        bool ready=state!=null&&state.connected&&!expired;
        bool home=ready&&state.residential!=null&&state.residential.loaded;
        foreach(string name in new[]{"Http","Ws"}){
            var item=Result(name.ToLowerInvariant());
            bool running=item!=null&&item.status=="pending";
            var field=Get<TextBox>(name+"Url");
            field.IsEnabled=!running&&!busy;
            Get<Button>("Test"+name).IsEnabled=CanProbe&&!running&&!String.IsNullOrWhiteSpace(field.Text);
            var output=Get<TextBlock>(name+"Result");
            bool edited=editedResults.Contains(name);
            string message="";
            if(item!=null&&!edited){
                message=ProbeText(item);
                if(item.http>0)message="HTTP "+item.http+" · "+item.ms+" ms"+
                    (name=="Ws"?(item.status=="ok"?" · WebSocket 握手成功":" · 握手失败"):"");
                if(home&&(item.status=="closed"||item.status=="timeout"||item.status=="failed"))
                    message+=" · 请核对住宅代理协议、端口和认证，并检查所选节点延迟";
                string hint=ProxyHint(item.status);
                if(hint.Length>0)message+=" · "+hint;
            }
            OptionalText(name+"Result",message);
            output.Foreground=BrushOf(item==null||edited||running?"#64748B":item.status=="ok"?"#047857":"#B45309");
        }
    }
    static string SiteResponseHint(StProbe item){
        string why;
        switch(item.http){
            case 401:why="探测请求需要身份验证。";break;
            case 403:why="服务器拒绝了这次 HEAD 请求。";break;
            case 405:why="此地址不允许 HEAD 请求。";break;
            case 429:why="本次请求触发了频率限制。";break;
            case 451:why="本次请求收到法律限制响应。";break;
            default:why=item.http>=300&&item.http<400?"服务端要求跳转，探测没有跟随。":
                item.http>=500?"本次请求收到服务器错误。":"已收到 HTTP 响应。";break;
        }
        return "首页 HEAD /  ·  HTTP "+item.http+"  ·  "+item.ms+" ms\n"+why+
            "\n浏览器通常使用 GET，可能访问不同路径或携带登录信息。\n本次结果无法判断网页登录或聊天是否可用。";
    }
    static string IPProvider(StProbe ip){
        return ip!=null&&ip.ipSource=="ipwho.is"?"ipwho.is":"IPinfo";
    }
    void RenderProbes(){
        RenderLinks();
        bool connected=state!=null&&state.connected&&!expired;
        var ip=Result("ip");
        bool valid=ip!=null&&ip.status=="ok"&&!String.IsNullOrEmpty(ip.address);
        bool pending=ip!=null&&ip.status=="pending";
        if(!valid||revealedIP!=ip.address)revealedIP=null;
        var refresh=Get<Button>("ProbeIP");
        refresh.IsEnabled=CanProbe&&!pending;
        refresh.Content=pending?"查询中":valid?"刷新 IP":ip==null?"查询 IP":"重试";
        var show=Get<Button>("RevealIP");
        show.Visibility=Show(valid);
        show.Content=revealedIP==null?"显示":"隐藏";
        var address=Get<TextBlock>("IPValue");
        address.Text=valid?(revealedIP??"•••   •••   •••   •••"):!connected?"尚未连接":
            ip==null?"尚未查询":pending?"正在查询出口…":ProbeText(ip);
        address.ToolTip=revealedIP;
        address.FontSize=revealedIP!=null&&revealedIP.Length>18?15:19;
        var loc=Get<TextBlock>("IPLocation");
        string source=IPProvider(ip);
        loc.Text=valid?(ip.version+"   "+(String.IsNullOrEmpty(ip.location)?"位置未知":ip.location)):
            ip!=null&&ip.status=="ip_rate_limit"?source+" 限流，请稍后重试":
            ip!=null&&ip.status=="ip_route_changed"?"备用查询与原路径不符，未采用":
            ip!=null&&(ip.status=="ip_http"||ip.status=="ip_invalid")?source+" 未返回有效出口信息":
            connected?"通过当前代理端口查询，结果取决于分流规则":"连接代理后可手动查询出口地址";
        loc.ToolTip=valid?loc.Text+(String.IsNullOrEmpty(ip.timezone)?"":" · "+ip.timezone)+
            (source=="ipwho.is"?"\nIPinfo 限流，已通过当前代理改用 ipwho.is":"\n数据来源 · IPinfo"):loc.Text;
        Get<TextBlock>("IPOrg").Text=valid?(String.IsNullOrEmpty(ip.organization)?"服务商未知":ip.organization):"数据来源  ·  "+source;
        bool automatic=state!=null&&state.watch!=null&&state.watch.automatic;
        var previous=automatic&&connected?state.watch.previous:null;
        var origin=automatic&&connected?state.watch.origin:null;
        var org=Get<TextBlock>("IPOrg");
        org.ToolTip=null;
        if(previous!=null){
            bool ok=previous.status=="ok"&&!String.IsNullOrEmpty(previous.address);
            bool waiting=previous.status=="pending";
            string context=ok?(previous.location??""):waiting?"查询中":"未取得";
            string beforeIP=ok&&revealedIP!=null?previous.address:context;
            string change=ok&&valid?(previous.address==ip.address?"IP 未变":"IP 已变"):"对比中";
            string provider=org.Text;
            org.Text=waiting?"正在查询连接前 IP…":ok?(valid?change+" · ":"")+"之前 "+beforeIP:"未取得切换前 IP";
            org.TextTrimming=TextTrimming.CharacterEllipsis;
            org.ToolTip="连接前 · "+(origin!=null&&origin.status=="ok"?
                (revealedIP!=null?origin.address+"  ":"")+origin.location:origin!=null&&origin.status=="pending"?"查询中":"未取得")+
                "\n切换前 · "+beforeIP+"  "+previous.at+"\n当前 · "+provider;
        }
        Get<TextBlock>("IPTime").Text=valid?ip.at:automatic?"自动查询":"仅手动查询";
        bool any=false;
        foreach(string name in SiteNames){
            var item=Result(name.ToLowerInvariant());
            bool running=item!=null&&item.status=="pending";
            any|=running;
            var button=Get<Button>("Probe"+name);
            button.IsEnabled=CanProbe&&!running;
            var label=Get<TextBlock>("Result"+name);
            bool responded=item!=null&&item.http>0;
            var statusLine=Get<TextBlock>("Http"+name);
            statusLine.Visibility=Show(responded);
            statusLine.Text=responded?"HEAD "+item.http+(item.status=="redirect"?" · 跳转":""):"";
            statusLine.Foreground=BrushOf(responded&&item.http>=400?(dark?"#FFC078":"#A3470A"):(dark?"#A6BDE0":"#586D8D"));
            label.Text=item==null?(connected?"测试":"未连接"):responded&&item.ms>0?item.ms+" ms":ProbeText(item);
            if(item!=null&&item.residential&&item.http>0)label.Text="住宅 · "+label.Text;
            else if(item!=null&&item.http==0){
                if(item.route=="home")label.Text="住宅选路 · "+label.Text;
                if(item.route=="direct")label.Text="直连 · "+label.Text;
            }
            label.Foreground=BrushOf(!connected?"#64748B":item==null||running?(dark?"#8CBAFF":"#2563EB"):
                responded?(item.http<400?(dark?"#5DE4BA":"#047857"):(dark?"#D0DFF8":"#354968")):(dark?"#FE9C9C":"#DC2626"));
            string detail=item==null?"":ProxyHint(item.status);
            if(responded){
                detail=SiteResponseHint(item);
                if(item.residential)detail+="\n本次请求命中住宅链路。";
                else if(state.residential!=null&&state.residential.loaded)detail+="\n未确认本次请求经过住宅。";
            }else if(item!=null&&item.route=="home")detail="规则选中了住宅链，未确认住宅入口是否接受请求。"+detail;
            else if(item!=null&&item.route=="direct")detail="本次请求命中 DIRECT 规则，未走住宅。"+detail;
            button.ToolTip=detail.Length>0?detail:"测试 "+name+" 首页的 HTTPS HEAD 响应，不验证登录或地区权限";
        }
        Get<Button>("ProbeAll").ToolTip=state!=null&&state.residential!=null&&state.residential.loaded?
            "通过当前代理逐站测试，避免同时占用多个住宅连接。不查询 IP。":"并行测试四个站点的 HTTPS 响应，不包含 IP 查询";
        Get<Button>("ProbeAll").IsEnabled=CanProbe&&!any;
        Get<Button>("ProbeAll").Content=any?"测试中":"全部测试";
    }
    void InitDashboard(){
        InitAtlas();
        foreach(string kind in new[]{"Http","Ws"}){
            string name=kind;
            Get<Button>("Test"+name).Click+=(s,e)=>{editedResults.Remove(name);RunTest(name.ToLowerInvariant());};
            Get<TextBox>(name+"Url").TextChanged+=(s,e)=>{editedResults.Add(name);RenderLinks();};
        }
        Get<Button>("ProbeIP").Click+=(s,e)=>RunTest("ip");
        Get<Button>("RevealIP").Click+=(s,e)=>{
            var ip=Result("ip");
            revealedIP=ip!=null&&revealedIP==null?ip.address:null;
            RenderProbes();
        };
        Get<Button>("ProbeAll").Click+=(s,e)=>RunTest("all");
        foreach(string name in SiteNames){
            string key=name.ToLowerInvariant();
            Get<Button>("Probe"+name).Click+=(s,e)=>RunTest(key);
        }
        Get<Grid>("Root").SizeChanged+=(s,e)=>ResizeDashboard(e.NewSize);
        Get<Button>("RefreshTop").Click+=(s,e)=>{networkSummary=null;RefreshState();};
        if(autoRefresh){
            Win.Loaded+=(s,e)=>NetworkChange.NetworkAddressChanged+=NetworkChanged;
            Win.Closed+=(s,e)=>NetworkChange.NetworkAddressChanged-=NetworkChanged;
        }
        Get<Button>("StartupRestore").Click+=(s,e)=>{
            if(!Get<Button>("StartupRestore").IsEnabled)return;
            if(MessageBox.Show(Win,"将按本程序保存的记录恢复系统代理，并清理核验过的遗留内核。仅住宅应用恢复连接前可能直接联网，请先关闭这些应用。继续吗？",
                "恢复联网",MessageBoxButton.YesNo,MessageBoxImage.Warning,MessageBoxResult.No)!=MessageBoxResult.Yes)return;
            RestoreNetwork();
        };
        Get<Button>("OpenSub").Click+=(s,e)=>ShowPage("subscriptions");
        foreach(string kind in new[]{"Local","System","Tun"}){
            string mode=kind.ToLowerInvariant();
            Get<RadioButton>("Takeover"+kind).Click+=(s,e)=>{
                if(busy||expired)return;
                if(state==null||!state.connected){RememberTakeover(mode);return;}
                if(mode==ActiveTakeover(state)){RememberTakeover(mode);return;}
                Execute(TakeoverCommand("switch_takeover",mode));
            };
        }
        Get<Button>("GoResidential").Click+=(s,e)=>ShowPage("residential");
        Get<Button>("GoApps").Click+=(s,e)=>ShowPage("apps");
        Get<Button>("Power").Click+=(s,e)=>{
            if(busy||state==null)return;
            if(state.connected)Execute(Cmd("disconnect"));
            else if(state.source==null)ShowPage("subscriptions");
            else if(Get<Button>("Connect").IsEnabled)ConnectCore();
        };
        Get<RadioButton>("TakeoverSystem").Checked+=(s,e)=>AccessHint();
        Get<RadioButton>("TakeoverLocal").Checked+=(s,e)=>AccessHint();
        Get<RadioButton>("TakeoverTun").Checked+=(s,e)=>AccessHint();
        Get<Button>("EditResidential").Click+=(s,e)=>OpenProfile(state.residential.profile);
        Get<Button>("AddResidential").Click+=(s,e)=>OpenProfile(null);
        Get<Button>("DeleteResidential").Click+=(s,e)=>RemoveProfile(state.residential.profile);
        Get<ItemsControl>("OtherProfiles").AddHandler(Button.ClickEvent,new RoutedEventHandler(ProfileAction));
        Get<Button>("CloseSheet").Click+=(s,e)=>CloseEditor();
        Get<Button>("CancelSheet").Click+=(s,e)=>CloseEditor();
        Win.Loaded+=(s,e)=>{if(autoRefresh)CheckService();};
        Get<Button>("Power").IsEnabled=false;
    }
    StResProfile editingProfile;
    string renderedProfiles;
    void RenderProfiles(StResidential res){
        bool any=res.profile!=null;
        Get<Border>("CurrentProfileBadge").Visibility=Get<Button>("DeleteResidential").Visibility=
            Get<Button>("EditResidential").Visibility=Show(any);
        var others=(res.profiles??new StResProfile[0]).Where(p=>any&&p.id!=res.profile.id).ToArray();
        string signature=String.Join("\n",others.Select(p=>p.id+"\t"+p.Title+"\t"+p.Detail+"\t"+p.username+"\t"+p.hasPassword));
        if(renderedProfiles==signature)return;
        renderedProfiles=signature;
        Get<ItemsControl>("OtherProfiles").ItemsSource=others;
    }
    void ProfileAction(object sender,RoutedEventArgs e){
        var button=e.OriginalSource as Button;
        var entry=button==null?null:button.DataContext as StResProfile;
        if(entry==null||busy||expired)return;
        switch(button.Tag as string){
            case "edit":OpenProfile(entry);break;
            case "delete":RemoveProfile(entry);break;
            case "switch":
                var cmd=Cmd("switch_residential");
                cmd["profileId"]=entry.id;
                Execute(cmd);
                break;
        }
    }
    void RemoveProfile(StResProfile entry){
        if(entry==null||busy||expired)return;
        var res=state.residential;
        var prompt="删除住宅配置「"+entry.Title+"」及其保存的凭据？";
        if(res.profile.id==entry.id&&res.profiles!=null&&res.profiles.Length>1)
            prompt+="\n删除后将选中「"+res.profiles[1].Title+"」，住宅保持关闭。";
        if(MessageBox.Show(Win,prompt,"删除住宅配置",MessageBoxButton.YesNo,
                MessageBoxImage.Warning,MessageBoxResult.No)!=MessageBoxResult.Yes)return;
        var cmd=Cmd("remove_residential");
        cmd["profileId"]=entry.id;
        Execute(cmd);
    }
    void OpenProfile(StResProfile entry){
        editingProfile=entry;
        Get<TextBlock>("ProfileHeading").Text=entry==null?"新增住宅配置":"编辑住宅配置";
        Get<TextBlock>("FormError").Text="";
        Get<Grid>("Workspace").IsEnabled=false;
        Get<Grid>("Overlay").Visibility=Visibility.Visible;
        Get<PasswordBox>("ResPassword").Clear();
        Get<TextBox>("ResServer").Clear();Get<TextBox>("ResPort").Clear();Get<TextBox>("ResUser").Clear();
        Get<RadioButton>("ResTypeHttp").IsChecked=true;
        resProfileSignature="";
        UpdateResidential();UpdateControls();
        Get<ScrollViewer>("SheetScroll").ScrollToTop();
        Get<TextBox>("ResName").Focus();
    }
    void CloseEditor(){
        editingProfile=null;
        Get<PasswordBox>("ResPassword").Clear();
        Get<Grid>("Overlay").Visibility=Visibility.Collapsed;
        Get<Grid>("Workspace").IsEnabled=true;
        Get<Button>("EditResidential").Focus();
        Get<TextBox>("ResServer").Clear();Get<TextBox>("ResPort").Clear();Get<TextBox>("ResUser").Clear();
        Get<RadioButton>("ResTypeHttp").IsChecked=true;
        resProfileSignature="";
        if(state!=null)UpdateResidential();
    }
    void ResizeDashboard(Size size){
        ResizeAtlas(size.Width);
        double content=size.Width-32;
        bool single=content<700;
        Dock profileDock=content<560?Dock.Bottom:Dock.Right;
        DockPanel.SetDock(Get<WrapPanel>("CurrentProfileActions"),profileDock);
        Get<ItemsControl>("OtherProfiles").Tag=profileDock;
        Get<UniformGrid>("DiagnosticsGrid").Columns=Get<UniformGrid>("Shortcuts").Columns=single?1:2;
        bool stacked=content<960;
        var latency=Get<Border>("LatencyTile");
        latency.Width=stacked?Double.NaN:260;
        Grid.SetColumnSpan(latency,stacked?2:1);
        latency.Margin=stacked?new Thickness(0,0,0,12):new Thickness(0,0,14,0);
        var platform=Get<Border>("PlatformTile");
        Grid.SetRow(platform,stacked?1:0);
        Grid.SetColumn(platform,stacked?0:1);
        Grid.SetColumnSpan(platform,stacked?2:1);
        Get<UniformGrid>("SiteGrid").Columns=content>=700?4:content>=340?2:1;
        Get<TextBlock>("PortLabel").Text=content<430?"端口":"本机端口";
        Get<TextBox>("Port").Width=content<430?74:90;
        Get<ItemsControl>("PageSubscriptions").Tag=content>=960?3:content>=630?2:1;
        foreach(var key in new[]{"AppsSearch","SourcePath"}){
            var field=Get<TextBox>(key);
            var row=(Grid)field.Parent;
            if(row.RowDefinitions.Count==0){
                row.RowDefinitions.Add(new RowDefinition{Height=GridLength.Auto});
                row.RowDefinitions.Add(new RowDefinition{Height=GridLength.Auto});
            }
            bool stack=content<570;
            Grid.SetColumnSpan(field,stack?3:1);
            field.Margin=stack?new Thickness(0,0,0,8):new Thickness(0,0,8,0);
            foreach(UIElement child in row.Children)if(child!=field)Grid.SetRow(child,stack?1:0);
        }
        Get<Border>("Sheet").MaxHeight=size.Height*.85;
        var grid=Get<Grid>("NodeGrid");
        var pane=Get<StackPanel>("NodePane");
        grid.ColumnDefinitions[0].Width=single?new GridLength(1,GridUnitType.Star):new GridLength(220);
        grid.ColumnDefinitions[1].Width=new GridLength(single?0:12);
        grid.ColumnDefinitions[2].Width=single?new GridLength(0):new GridLength(1,GridUnitType.Star);
        if(grid.RowDefinitions.Count==2){
            grid.RowDefinitions.Add(new RowDefinition{Height=GridLength.Auto});
            Grid.SetRow((UIElement)grid.Children[2],2);
        }
        Grid.SetColumn(pane,single?0:2);
        Grid.SetRow(pane,single?1:0);
        Get<ListBox>("PageGroups").MaxHeight=single?156:340;
    }
    void AccessHint(){
        bool system=Get<RadioButton>("TakeoverSystem").IsChecked==true;
        var sp=state==null?null:state.systemProxy;
        Get<TextBlock>("AccessHint").Text=expired?"正在等待后台回读，请稍候。":
            sp!=null&&sp.applied?"系统代理已接管，断开后恢复原设置。":
            sp!=null&&sp.confirmRequired?"系统代理尚未更改，请核对现有设置。":
            NeedsProxyCheck(sp)?"点击「系统代理」重新核验并尝试接管。":
            state!=null&&state.tunActive?"TUN 正在接管，断开时将关闭虚拟网卡。":
            Get<RadioButton>("TakeoverTun").IsChecked==true?"首次启用需管理员授权，切换时可能短暂重连。":

            system?"连接时启用系统代理，断开时恢复原设置。":
            state!=null&&state.connected?"在应用的 HTTP 或 SOCKS5 代理设置中填入 "+state.address+"，其他应用不受影响。":
            "连接后将代理地址填入应用的 HTTP 或 SOCKS5 设置。其他应用不受影响。";
    }
    public bool ShowNetworkCheck;
    string networkSummary;
    bool networkWarning;
    void NetworkChanged(object sender,EventArgs args){
        if(closing||Win.Dispatcher.HasShutdownStarted)return;
        Win.Dispatcher.BeginInvoke(new Action(()=>{
            if(closing)return;
            networkSummary=null;
            RenderStartupNetwork();
        }));
    }
    // Offline observation only. Never rewrite a proxy based on its port or listener status.
    static string InspectLocalNetwork(out bool warning){
        warning=false;
        string adapter="未发现有 IPv4 网关的活动网卡";
        bool address=false, linkLocal=false, gateway=false;
        string duplicate=null;
        foreach(var nic in NetworkInterface.GetAllNetworkInterfaces()){
            if(nic.OperationalStatus!=OperationalStatus.Up||nic.NetworkInterfaceType==NetworkInterfaceType.Loopback)continue;
            var props=nic.GetIPProperties();
            foreach(var row in props.UnicastAddresses){
                var ip=row.Address;
                if(ip.AddressFamily!=AddressFamily.InterNetwork||IPAddress.IsLoopback(ip))continue;
                if(row.DuplicateAddressDetectionState==DuplicateAddressDetectionState.Duplicate){
                    duplicate=ip.ToString();
                    continue;
                }
                if(row.DuplicateAddressDetectionState!=DuplicateAddressDetectionState.Preferred&&
                   row.DuplicateAddressDetectionState!=DuplicateAddressDetectionState.Deprecated)continue;
                var octets=ip.GetAddressBytes();
                if(octets[0]==169&&octets[1]==254){linkLocal=true;continue;}
                address=true;
                var gw=props.GatewayAddresses.FirstOrDefault(g=>g.Address.AddressFamily==AddressFamily.InterNetwork&&!g.Address.Equals(IPAddress.Any));
                if(gw==null)continue;
                gateway=true;
                adapter=nic.Name+"  "+ip+"  ·  网关 "+gw.Address+"  ·  DNS "+props.DnsAddresses.Count+" 项";
                break;
            }
            if(gateway)break;
        }
        if(!address)adapter=linkLocal?"仅有自动分配的本地地址，请检查 DHCP":"没有可用的 IPv4 地址";
        if(duplicate!=null)adapter="检测到 IPv4 地址冲突 "+duplicate+"  ·  "+adapter;
        warning=!gateway||duplicate!=null;
        string proxy="手动代理未开启";
        using(var key=Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Internet Settings")){
            if(key!=null&&Convert.ToInt32(key.GetValue("ProxyEnable",0))!=0){
                proxy="已配置手动代理";
                string value=Convert.ToString(key.GetValue("ProxyServer","")).Trim();
                int port;
                if(value.StartsWith("127.0.0.1:",StringComparison.Ordinal)&&Int32.TryParse(value.Substring(10),out port)&&port>0&&port<=65535){
                    bool listening=IPGlobalProperties.GetIPGlobalProperties().GetActiveTcpListeners().Any(
                        p=>p.Port==port&&(p.Address.Equals(IPAddress.Loopback)||p.Address.Equals(IPAddress.Any)));
                    proxy="本地代理 "+port+(listening?" 正在监听":" 无程序监听，使用此代理的应用可能断网");
                    warning|=!listening;
                }
            }
        }
        return adapter+"  ·  "+proxy;
    }
    void RestoreNetwork(){
        if(!Get<Button>("StartupRestore").IsEnabled)return;
        var cmd=Cmd("repair_recovery");cmd["mode"]="restore_network";cmd["confirm"]=true;Execute(cmd);
    }
    void RenderStartupNetwork(){
        var panel=Get<Border>("StartupNetwork");
        var rec=state==null?null:state.recovery;
        bool repair=rec!=null&&!state.connected&&(rec.required||rec.journalPresent||
            rec.proxyRepairRequired||!String.IsNullOrEmpty(rec.proxyRecordError));
        Get<WrapPanel>("RecoveryActions").Visibility=Show(repair);
        Get<Button>("StartupRestore").IsEnabled=Get<Button>("RecoveryContinue").IsEnabled=repair&&!busy;
        if(state==null||state.connected){panel.Visibility=Visibility.Collapsed;return;}
        if(autoRefresh&&networkSummary==null){
            try{networkSummary=InspectLocalNetwork(out networkWarning);}
            catch(Exception){networkSummary="无法读取本机网络状态";networkWarning=false;}
        }
        panel.Visibility=Show(repair||networkWarning||ShowNetworkCheck);
        string network=networkWarning||ShowNetworkCheck?networkSummary:"";
        Get<TextBlock>("StartupNetworkText").Text=network+(repair?
            (String.IsNullOrEmpty(network)?"":"\n")+"检测到未完成的连接。恢复联网前请先关闭仅住宅应用。":"");
    }
    void UpdateDashboardControls(){
        RenderStartupNetwork();
        RenderProbes();
        bool connected=state!=null&&state.connected;
        var sp=state==null?null:state.systemProxy;
        bool confirm=sp!=null&&sp.confirmRequired;
        bool repair=Get<Button>("RepairProxy").IsEnabled;
        Get<Button>("Power").IsEnabled=state!=null&&!busy&&(connected||(!repair&&(state.source==null||Get<Button>("Connect").IsEnabled)));
        Get<Button>("Power").ToolTip=connected?"断开连接":state!=null&&state.source!=null?"连接代理":"先添加订阅";
        Get<Button>("RefreshTop").IsEnabled=!busy;
        Get<Button>("EditResidential").IsEnabled=Get<Button>("DeleteResidential").IsEnabled;
        Get<Button>("CloseSheet").IsEnabled=Get<Button>("CancelSheet").IsEnabled=!busy;
        Get<StackPanel>("ProxyActions").Visibility=Show(confirm||repair||(state!=null&&ProxyWarning()!=""));
        Get<Button>("ConfirmProxy").Visibility=Get<Button>("CancelProxy").Visibility=Show(confirm);
        Get<Button>("RepairProxy").Visibility=Show(repair);
        AccessHint();
        Get<RadioButton>("TakeoverLocal").ToolTip=connected?"应用内设置 HTTP 或 SOCKS5 代理为 127.0.0.1:"+state.port:
            "只代理手动填写了本机代理地址的应用，不修改系统代理。";
        Get<Border>("TakeoverCard").ToolTip=Get<TextBlock>("AccessHint").Text;
        if(state!=null&&state.groups!=null)RenderRoutes(connected&&!expired,state.residential!=null&&state.residential.enabled);
    }
    bool switched;
    void RenderDashboard(){
        bool active=state.connected&&!expired;
        var res=state.residential;
        bool residential=res!=null&&res.enabled;
        var sp=state.systemProxy;
        bool pending=sp!=null&&sp.confirmRequired;
        string label=state.tunActive?"TUN 虚拟网卡":sp!=null&&sp.applied?"系统代理":pending?"系统代理待确认":
            NeedsProxyCheck(sp)?ProxyWarning():"手动代理";
        Get<TextBlock>("HeroTitle").Text=expired?"待核验":active?"已连接":"未连接";
        Get<TextBlock>("HeroCaption").Text=active?label:"";
        if(active&&!String.IsNullOrEmpty(state.modeLabel))Get<TextBlock>("StatusText").Text=(pending||NeedsProxyCheck(sp))&&!state.tunActive?label:label+"已连接";
        string detail=state.source==null?"添加订阅后即可连接":active?(residential?(res.loaded?"住宅策略已加载":"住宅策略未加载"):"Mihomo "+state.coreVersion):"已准备就绪，打开开关即可连接";
        if(!active&&state.source!=null&&Get<RadioButton>("TakeoverLocal").IsChecked==true)
            detail="需在应用内手动填写代理地址";
        if(pending)detail=state.tunActive?"TUN 仍在运行，系统代理等待确认":"本机端口已就绪，尚未更改系统代理";
        if(state.status=="error")detail="连接异常，请查看诊断";
        if(state.recovery!=null&&state.recovery.required)detail="上次操作未完成，请在设置中恢复";
        if(ProxyWarning()!="")detail=ProxyWarning();
        if(detail=="住宅策略已加载"&&res.profile!=null&&res.profile.engine=="xray")detail="Xray 住宅已加载";
        bool local=active&&!expired&&state.port>0;
        if(local)detail="127.0.0.1:"+state.port+"    ·    "+detail;
        var description=Get<TextBlock>("HeroDetail");
        description.Text=expired?"连接状态暂时无法确认":RedactForDiagnostics(detail);
        description.ToolTip=description.Text;
        Get<Border>("Track").Background=BrushOf(active?"#0DB398":"#5374AF");
        Get<UniformGrid>("NormalSegments").Visibility=Show(!residential);
        Get<UniformGrid>("HomeSegments").Visibility=Show(residential);
        if(switched!=active){
            switched=active;
            var knob=(TranslateTransform)Get<Ellipse>("Knob").RenderTransform;
            if(!autoRefresh)knob.X=active?26:0;
            else knob.BeginAnimation(TranslateTransform.XProperty,new DoubleAnimation(active?26:0,TimeSpan.FromMilliseconds(autoRefresh?150:0)));
        }
        StSub sub=null;
        foreach(var s in state.subscriptions)if(s!=null&&s.active)sub=s;
        Get<Button>("OpenSub").Content=sub==null?"添加订阅":"管理订阅";
        Get<TextBlock>("SubTitle").Text=sub!=null?RedactForDiagnostics(sub.name):state.source!=null?RedactForDiagnostics(state.source.name):"尚未选择订阅";
        var usage=sub==null?null:sub.usage;
        bool hasTotal=usage!=null&&usage.known&&usage.total>0;
        double fraction=hasTotal?Math.Max(0,Math.Min(1,(double)usage.used/usage.total)):0;
        Get<TextBlock>("SubDetail").Text=hasTotal?(sub.refreshStatus=="error"?"上次已用 ":"已用 ")+FormatQuota(usage.used)+" / "+FormatQuota(usage.total)+"    "+fraction.ToString("P0"):state.source==null?"支持本地 YAML 和 HTTPS 地址":"服务商未提供流量额度";
        ((ScaleTransform)Get<Border>("UsedBar").RenderTransform).ScaleX=fraction;
        var p=res==null?null:res.profile;
        Get<TextBlock>("Endpoint").Text=p==null?"尚未配置住宅代理":p.Title;
        OptionalText("Protocol",p==null?"":p.Detail);
        if(expired)RenderRoutes(false,residential);
        ShowTunStatus();
        DrawTraffic(active&&state.traffic!=null?state.traffic.realtime:null,DateTime.UtcNow);
    }
    sealed class Sample { public DateTime Time; public double Up,Down; }
    readonly List<Sample> history=new List<Sample>();
    int chartPid;
    internal void DrawTraffic(StTrafficRealtime rate,DateTime now){
        bool known=rate!=null&&rate.known;
        if(chartPid!=state.pid||!state.connected||expired)history.Clear();
        chartPid=state.pid;
        history.RemoveAll(p=>p.Time>now||(now-p.Time).TotalSeconds>60);
        if(known&&history.Count>0&&(now-history[history.Count-1].Time).TotalSeconds>5)history.Clear();
        if(known){
            var sample=new Sample {Time=now,Up=Math.Max(0,rate.up),Down=Math.Max(0,rate.down)};
            if(history.Count>0&&(now-history[history.Count-1].Time).TotalSeconds<.75){sample.Time=history[history.Count-1].Time;history[history.Count-1]=sample;}
            else history.Add(sample);
        }
        Get<TextBlock>("SpeedDown").Text=known?FormatBytes(rate.down)+"/s":"—";
        Get<TextBlock>("SpeedUp").Text=known?FormatBytes(rate.up)+"/s":"—";
        double peak=1;
        foreach(var p in history)peak=Math.Max(peak,Math.Max(p.Up,p.Down));
        var up=new PointCollection();var down=new PointCollection();
        if(known)foreach(var p in history){
            double x=400*(1-(now-p.Time).TotalSeconds/60);
            up.Add(new Point(x,97-91*p.Up/peak));
            down.Add(new Point(x,97-91*p.Down/peak));
        }
        var area=down.Clone();
        if(area.Count>0){area.Add(new Point(400,100));area.Add(new Point(area[0].X,100));}
        Get<Polyline>("MiniUp").Points=up;
        Get<Polyline>("MiniDown").Points=down;
        Get<Polygon>("MiniFill").Points=area;
    }
 }
}
