// A session-scoped TUN bridge. Only the fixed loopback SOCKS handoff runs
// elevated. Subscription parsing, policy and controller stay in the user core.
using System;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.NetworkInformation;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using System.Threading;

namespace RelayHarbor.Tun {
internal static class Bridge {
    const string Device="RelayHarborTUN";
    const string Core="mihomo-windows-amd64-v1.exe";
    const string Digest="91252A65F22B21FE9185872F38B58E793C994BD2A3749DF2327612C827EEF292";
    static readonly string Image=typeof(Bridge).Assembly.Location;
    // Return a bounded stage number, never a raw exception, path or request.
    static int stage=10;
    static void Require(bool ok){if(!ok)throw new InvalidOperationException();}
    static bool Admin(){return new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator);}
    static void VerifyCore(string file){
        using(var sha=SHA256.Create())using(var input=File.OpenRead(file))
            Require(BitConverter.ToString(sha.ComputeHash(input)).Replace("-","")==Digest);
    }
#if RH_TUN_TEST
    const string Routes="192.0.2.77/32, '2001:db8::77/128'";
    const string V4a="192.0.2.77",V4b=V4a,V6="2001:db8::77";
#else
    const string Routes="0.0.0.0/1, 128.0.0.0/1, '::/1', '8000::/1'";
    const string V4a="1.1.1.1",V4b="200.1.1.1",V6="2606:4700:4700::1111";
#endif
    static string Config(int port){
        Require(port>=1024&&port<=65535);
        return "mode: rule\nallow-lan: false\nipv6: true\nlog-level: silent\ngeo-auto-update: false\n"+
            "profile: {store-selected: false, store-fake-ip: false}\ndns: {enable: false}\n"+
            "tun:\n  enable: true\n  device: "+Device+"\n  stack: gvisor\n  mtu: 1400\n"+
            "  auto-route: true\n  auto-detect-interface: false\n  strict-route: false\n"+
            "  dns-mode: disabled\n  dns-hijack: []\n  inet6-address: [fdfe:dcba:9876::1/126]\n"+
            "  route-address: ["+Routes+"]\n"+
            "proxies:\n  - {name: LocalRelay, type: socks5, server: 127.0.0.1, port: "+port+", udp: true}\n"+
            "rules:\n  - MATCH,LocalRelay\n";
    }
    [DllImport("iphlpapi.dll")] static extern int GetBestInterface(uint dest,out int index);
    [DllImport("iphlpapi.dll")] static extern int GetExtendedTcpTable(IntPtr table,ref int size,bool sort,int family,int kind,int reserved);
    static int Best(string address){
        int index;
        Require(GetBestInterface(BitConverter.ToUInt32(IPAddress.Parse(address).GetAddressBytes(),0),out index)==0);
        return index;
    }
    // Route lookups are local. Do not send packets to the sample destinations.
    [DllImport("iphlpapi.dll")] static extern int GetBestInterfaceEx(byte[] dest,out int index);
    static int Best6(){
        if(!System.Net.Sockets.Socket.OSSupportsIPv6)return 0;
        var sockaddr=new byte[28];
        sockaddr[0]=23; // AF_INET6, network-order address at offset 8
        Buffer.BlockCopy(IPAddress.Parse(V6).GetAddressBytes(),0,sockaddr,8,16);
        int index;
        int rc=GetBestInterfaceEx(sockaddr,out index);
        if(rc==1168||rc==1231||rc==10051||rc==50)return 0;
        Require(rc==0);
        return index;
    }
    static bool Listener(int port,int pid){
        int size=0;
        GetExtendedTcpTable(IntPtr.Zero,ref size,false,2,3,0);
        Require(size>=4&&size<16777216);
        IntPtr buffer=Marshal.AllocHGlobal(size);
        try{
            if(GetExtendedTcpTable(buffer,ref size,false,2,3,0)!=0)return false;
            int count=Marshal.ReadInt32(buffer);
            Require(count>=0&&count<=(size-4)/24);
            for(int i=0;i<count;i++){
                int row=4+24*i;
                if(Marshal.ReadInt32(buffer,row+4)==0x0100007f &&
                   Marshal.ReadByte(buffer,row+8)*256+Marshal.ReadByte(buffer,row+9)==port &&
                   Marshal.ReadInt32(buffer,row+20)==pid)return true;
            }
            return false;
        }finally{Marshal.FreeHGlobal(buffer);}
    }
    static NetworkInterface Uplink(){
        stage=32;
        int index=Best(V4a);
#if RH_TUN_TEST
        Require(index==Best("1.1.1.1")&&index==Best("200.1.1.1"));
#endif
        Require(index==Best(V4b));
        NetworkInterface found=null;
        foreach(var n in NetworkInterface.GetAllNetworkInterfaces()){
            if(n.Name==Device){stage=33;throw new InvalidOperationException();}
            if(n.OperationalStatus!=OperationalStatus.Up)continue;
            var type=n.NetworkInterfaceType;
            if(type==NetworkInterfaceType.Tunnel||type==NetworkInterfaceType.Ppp||
                System.Text.RegularExpressions.Regex.IsMatch(n.Description+" "+n.Name,
                    @"(?i)wintun|wireguard|tap-windows|clash|tailscale|sing-box|mihomo|\bmeta\b|\bvpn\b"))
                {stage=34;throw new InvalidOperationException();}
            if(n.Supports(NetworkInterfaceComponent.IPv4)&&n.GetIPProperties().GetIPv4Properties().Index==index)
                found=n;
        }
        Require(found!=null && found.NetworkInterfaceType!=NetworkInterfaceType.Loopback);
        return found;
    }
    sealed class PathState {
        internal readonly int v4,v6;
        internal readonly string fingerprint;
        internal PathState(NetworkInterface link){
            var props=link.GetIPProperties();
            v4=props.GetIPv4Properties().Index;
            stage=35;
            v6=Best6();
            if(v6>0)Require(link.Supports(NetworkInterfaceComponent.IPv6)&&props.GetIPv6Properties().Index==v6);
            fingerprint=Identity(link);
        }
        static string Identity(NetworkInterface link){
            var items=new System.Collections.Generic.List<string>();
            var p=link.GetIPProperties();
            foreach(var a in p.GatewayAddresses)items.Add("g"+a.Address);
            foreach(var a in p.UnicastAddresses)if(a.Address.AddressFamily==System.Net.Sockets.AddressFamily.InterNetwork)
                items.Add("a"+a.Address);
            items.Sort(StringComparer.Ordinal);
            using(var sha=SHA256.Create())return BitConverter.ToString(sha.ComputeHash(Encoding.UTF8.GetBytes(
                link.Id+"|"+link.Name+"|"+String.Join("|",items)))).Replace("-","");
        }
        internal string Token { get{return fingerprint+(v6>0?"6":"4");} }
        internal int Check(bool restored){
            try{
                int own=0,own6=0;
                bool up=false;
                foreach(var n in NetworkInterface.GetAllNetworkInterfaces()){
                    if(n.OperationalStatus!=OperationalStatus.Up)continue;
                    var ip=n.GetIPProperties();
                    if(n.Name==Device){
                        if(restored)return 8;
                        if(n.Supports(NetworkInterfaceComponent.IPv4))own=ip.GetIPv4Properties().Index;
                        if(n.Supports(NetworkInterfaceComponent.IPv6))own6=ip.GetIPv6Properties().Index;
                    }else if(n.Supports(NetworkInterfaceComponent.IPv4)&&ip.GetIPv4Properties().Index==v4){
                        up=Identity(n)==fingerprint;
                    }
                }
                if(!up)return 36;
                if(restored)return Best(V4a)==v4&&Best(V4b)==v4&&Best6()==v6?0:8;
                if(own==0||own==v4||Best(V4a)!=own||Best(V4b)!=own)return 37;
                int current6=Best6();
                if((v6>0||current6>0)&&(own6==0||current6!=own6||current6==v6))return 38;
#if RH_TUN_TEST
                if(own6==0||current6!=own6)return 38;
                if(Best("1.1.1.1")!=v4||Best("200.1.1.1")!=v4)return 39;
#endif
                return 0;
            }catch{return restored?8:40;}
        }
        internal bool Restored(){
            for(int i=0;i<35;i++){
                if(Check(true)==0)return true;
                Thread.Sleep(100);
            }
            return false;
        }
    }
    // The foreground launcher creates two unpredictable local events. Neither
    // direction carries data, configuration, paths or a command interpreter.
    static string Event(string id,string suffix){return @"Local\RelayHarbor-"+id+suffix;}
    static int Start(int pid,int port,int index,string token){
        Require(System.Text.RegularExpressions.Regex.IsMatch(token,@"\A[A-F0-9]{64}[46]\z"));
        stage=11;
        var id=Guid.NewGuid().ToString("N");
        using(var ready=new EventWaitHandle(false,EventResetMode.ManualReset,Event(id,"-ready")))
        using(var stop=new EventWaitHandle(false,EventResetMode.ManualReset,Event(id,"-stop"))){
            var parent=Process.GetCurrentProcess().Id;
            var info=new ProcessStartInfo(Image,"--capture "+pid+" "+port+" "+index+" "+parent+" "+id+" "+token){
                Verb="runas",UseShellExecute=true,WindowStyle=ProcessWindowStyle.Hidden,
                WorkingDirectory=Environment.SystemDirectory};
            var eof=new ManualResetEvent(false);
            new Thread(delegate(){try{Console.ReadLine();}finally{eof.Set();}}){IsBackground=true}.Start();
            stage=12;
            using(var child=Process.Start(info)){
                stage=13;
                try{
                    var elapsed=Stopwatch.StartNew();
                    while(!ready.WaitOne(150)){
                        if(child.HasExited)return child.ExitCode;
                        if(eof.WaitOne(0)||elapsed.ElapsedMilliseconds>18000)return 6;
                    }
                    Console.WriteLine("READY");Console.Out.Flush();
                    while(!eof.WaitOne(250))if(child.HasExited)return child.ExitCode==0?7:child.ExitCode;
                }finally{
                    stop.Set();
                    child.WaitForExit(8000);
                }
                return child.HasExited?child.ExitCode:8;
            }
        }
    }
    [StructLayout(LayoutKind.Sequential)]
    struct Limits{
        internal long user,job;
        internal uint flags;
        internal UIntPtr min,max;
        internal uint processes;
        internal UIntPtr affinity;
        internal uint priority,schedule;
        internal ulong ro,wo,oo,rb,wb,ob;
        internal UIntPtr procMemory,jobMemory,peakProc,peakJob;
    }
    [DllImport("kernel32.dll")] static extern IntPtr CreateJobObject(IntPtr security,string name);
    [DllImport("kernel32.dll")] static extern bool SetInformationJobObject(IntPtr job,int kind,ref Limits limits,int size);
    [DllImport("kernel32.dll")] static extern bool AssignProcessToJobObject(IntPtr job,IntPtr process);
    [DllImport("kernel32.dll")] static extern bool GenerateConsoleCtrlEvent(int signal,int group);
    [DllImport("kernel32.dll")] static extern uint GetConsoleProcessList([Out] uint[] ids,uint count);
    static void OwnJob(){
        IntPtr job=CreateJobObject(IntPtr.Zero,null);
        var limits=new Limits{flags=0x2000};
        Require(job!=IntPtr.Zero&&SetInformationJobObject(job,9,ref limits,Marshal.SizeOf(limits))&&
            AssignProcessToJobObject(job,Process.GetCurrentProcess().Handle));
    }
    static DirectoryInfo PrivateFolder(){
        var acl=new DirectorySecurity();
        acl.SetAccessRuleProtection(true,false);
        var admins=new SecurityIdentifier(WellKnownSidType.BuiltinAdministratorsSid,null);
        acl.SetOwner(admins);
        foreach(var sid in new[]{admins,new SecurityIdentifier(WellKnownSidType.LocalSystemSid,null)})
            acl.AddAccessRule(new FileSystemAccessRule(sid,FileSystemRights.FullControl,
                InheritanceFlags.ContainerInherit|InheritanceFlags.ObjectInherit,PropagationFlags.None,AccessControlType.Allow));
        var root=Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles);
        var dir=Directory.CreateDirectory(Path.Combine(root,"RelayHarbor-Tun-"+Guid.NewGuid().ToString("N")),acl);
        Require((dir.Attributes&FileAttributes.ReparsePoint)==0&&dir.GetAccessControl().AreAccessRulesProtected);
        return dir;
    }
    static int Capture(int pid,int port,int index,int owner,string id,string token){
        stage=20;
        Require(Admin()&&Environment.Is64BitProcess&&Guid.ParseExact(id,"N").ToString("N")==id);
        Require(port>=1024&&port<=65535&&index>0);
        stage=21;
        using(var gate=new Mutex(false,@"Global\RelayHarbor-Tun-03"))
        using(var client=Process.GetProcessById(owner))
        using(var core=Process.GetProcessById(pid))
        using(var ready=EventWaitHandle.OpenExisting(Event(id,"-ready")))
        using(var stop=EventWaitHandle.OpenExisting(Event(id,"-stop"))){
            stage=22;
            Require(gate.WaitOne(0)&&!stop.WaitOne(0));
            stage=23;
            var session=Process.GetCurrentProcess().SessionId;
            Require(session!=0&&client.SessionId==session&&core.SessionId==session&&
                String.Equals(client.MainModule.FileName,Image,StringComparison.OrdinalIgnoreCase));
            stage=24;
            var source=Path.Combine(Path.GetDirectoryName(Image),"mihomo",Core);
            Require(String.Equals(core.MainModule.FileName,source,StringComparison.OrdinalIgnoreCase));
            VerifyCore(source);
            stage=25;
            Require(Listener(port,pid));
            stage=26;
            var path=new PathState(Uplink());
            stage=36;
            Require(path.v4==index&&path.Token==token);
            stage=27;
            OwnJob();
            stage=28;
            var dir=PrivateFolder();
            var exe=Path.Combine(dir.FullName,"RelayHarbor-Capture.exe");
            var yaml=Path.Combine(dir.FullName,"config.yaml");
            try{
                stage=29;
                File.Copy(source,exe,false);
                VerifyCore(exe);
                File.WriteAllText(yaml,Config(port),new UTF8Encoding(false));
                var info=new ProcessStartInfo(exe,"-d . -f config.yaml"){WorkingDirectory=dir.FullName,UseShellExecute=false};
                info.EnvironmentVariables.Clear();
#if RH_TUN_TEST
                // The fixture exclusively routes the two documentation addresses.
                info.EnvironmentVariables["SKIP_SYSTEM_IPV6_CHECK"]="true";
#endif
                info.EnvironmentVariables["SystemRoot"]=Environment.GetFolderPath(Environment.SpecialFolder.Windows);
                info.EnvironmentVariables["PATH"]=Environment.SystemDirectory;
                info.EnvironmentVariables["TEMP"]=info.EnvironmentVariables["TMP"]=dir.FullName;
                Require(!client.HasExited&&!core.HasExited&&!stop.WaitOne(0)&&Listener(port,pid));
                stage=30;
                Console.CancelKeyPress+=delegate(object s,ConsoleCancelEventArgs a){a.Cancel=true;};
                int outcome=0;
                using(var child=Process.Start(info)){
                    try{
                        stage=31;
                        var sw=Stopwatch.StartNew();
                        while(true){
                            int check=path.Check(false);
                            if(client.HasExited||core.HasExited||child.HasExited||stop.WaitOne(0)){outcome=6;break;}
                            if(check==0&&Listener(port,pid)){ready.Set();break;}
                            if(sw.ElapsedMilliseconds>12000){outcome=check==0?25:check;break;}
                            stop.WaitOne(160);
                        }
                        while(outcome==0&&!stop.WaitOne(1000)){
                            if(core.HasExited||client.HasExited||child.HasExited){outcome=7;break;}
                            outcome=path.Check(false);
                            if(outcome==0&&!Listener(port,pid))outcome=25;
                        }
                    }catch{
                        outcome=stage;
                    }finally{
                        if(!child.HasExited){
                            // Never send a control event to a shared console.
                            uint[] ids=new uint[3];
                            if(GetConsoleProcessList(ids,3)==2&&Array.IndexOf(ids,(uint)child.Id)>=0)
                                GenerateConsoleCtrlEvent(0,0);
                            if(!child.WaitForExit(2200)){child.Kill();child.WaitForExit(1500);}
                        }
                    }
                }
                // Check cleanup even after a timeout, a crashed core, or lost routes.
                // Only these explicit status ranges prove the cleanup check ran.
                if(!path.Restored())return outcome==0?8:800+outcome;
                return outcome==0?0:700+outcome;
            }finally{
                foreach(var name in new[]{"cache.db","cache.db.lock","config.yaml","RelayHarbor-Capture.exe"}){
                    try{File.Delete(Path.Combine(dir.FullName,name));}catch(IOException){}
                }
                try{dir.Delete(false);}catch(IOException){}
            }
        }
    }
    public static int Main(string[] args){
        try{
            if(args.Length==1&&args[0]=="--policy"){Console.Write(Config(17890));return 0;}
#if RH_TUN_TEST
            var guest=Microsoft.Win32.Registry.GetValue(@"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Virtual Machine\Guest\Parameters","VirtualMachineId","");
            Guid vm;
            if(!Guid.TryParse(Convert.ToString(guest),out vm)||vm!=new Guid(TestTarget.Id))return 41;
            if(args.Length==1&&args[0]=="--probe-route"){
                foreach(var nic in NetworkInterface.GetAllNetworkInterfaces()){
                    if(nic.Name!=Device||nic.OperationalStatus!=OperationalStatus.Up)continue;
                    var ip=nic.GetIPProperties();
                    if(Best(V4a)==ip.GetIPv4Properties().Index&&Best6()==ip.GetIPv6Properties().Index&&
                       Best("1.1.1.1")!=Best(V4a)&&Best("200.1.1.1")!=Best(V4a))return 0;
                }
                return 39;
            }
#endif
            if(args.Length==1&&args[0]=="--inspect"){
                var link=Uplink();
                var path=new PathState(link);
                Console.WriteLine(link.GetIPProperties().GetIPv4Properties().Index+" "+
                    Convert.ToBase64String(Encoding.UTF8.GetBytes(link.Name))+" "+path.Token);return 0;
            }
            if(args.Length==5&&args[0]=="--start")return Start(int.Parse(args[1]),int.Parse(args[2]),int.Parse(args[3]),args[4]);
            if(args.Length==7&&args[0]=="--capture")return Capture(int.Parse(args[1]),int.Parse(args[2]),int.Parse(args[3]),int.Parse(args[4]),args[5],args[6]);
        }catch(System.ComponentModel.Win32Exception e){return e.NativeErrorCode==1223?5:stage;}
        catch(Exception){return stage;}
        return 2;
    }
}
}
