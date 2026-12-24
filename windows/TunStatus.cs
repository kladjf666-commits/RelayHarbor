using System;
using System.Net.NetworkInformation;
using System.Threading;
using System.Windows.Controls;

namespace RelayHarbor.Standalone {
 public sealed partial class StandaloneUi {
    string networkHint="";
    int scanGeneration;
    static string InspectTun(){
        foreach(var n in NetworkInterface.GetAllNetworkInterfaces()){
            if(n.Name=="RelayHarborTUN")return "检测到 RelayHarbor 网卡，请确认上次连接已断开。";
            if(n.OperationalStatus!=OperationalStatus.Up)continue;
            if(n.NetworkInterfaceType==NetworkInterfaceType.Tunnel||n.NetworkInterfaceType==NetworkInterfaceType.Ppp||
               System.Text.RegularExpressions.Regex.IsMatch(n.Description+" "+n.Name,
                    @"(?i)wintun|wireguard|tap-windows|clash|tailscale|sing-box|mihomo|\bmeta\b|\bvpn\b"))
                return "检测到活动 VPN 或虚拟网卡，请先断开其他接管。";
        }
        return "未发现常见虚拟网卡冲突，连接时将核验实际出口。";
    }
    void ShowTunStatus(){
        bool active=state!=null&&state.tunActive;
        string text=active?"TUN 已连接 · "+state.tunPath+"。DNS 沿用系统设置，断开后核验路由。":
            state==null||!state.supportsTun?"当前客户端缺少 TUN 组件。":
            "每次连接需要管理员授权，不改系统代理或系统 DNS。不支持按原应用识别流量。 "+networkHint;
        Get<RadioButton>("TakeoverTun").ToolTip=text;
        ToolTipService.SetShowOnDisabled(Get<RadioButton>("TakeoverTun"),true);
    }
    void CheckService(){
        int generation=++scanGeneration;
        networkHint="正在检查网卡。";ShowTunStatus();
        ThreadPool.QueueUserWorkItem(delegate{
            string status;
            try{status=InspectTun();}catch(Exception){status="无法核验网卡状态。";}
            Win.Dispatcher.BeginInvoke(new Action(delegate{
                if(closing||generation!=scanGeneration)return;
                networkHint=status;ShowTunStatus();
            }));
        });
    }
 }
}
