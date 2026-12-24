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
    static string Config(int port){
        Require(port>=1024&&port<=65535);
        return "mode: rule\nallow-lan: false\nipv6: true\nlog-level: silent\ngeo-auto-update: false\n"+
            "profile: {store-selected: false, store-fake-ip: false}\ndns: {enable: false}\n"+
            "tun:\n  enable: true\n  device: "+Device+"\n  stack: gvisor\n  mtu: 1400\n"+
            "  auto-route: true\n  auto-detect-interface: false\n  strict-route: false\n"+
            "  dns-mode: disabled\n  dns-hijack: []\n  inet6-address: [fdfe:dcba:9876::1/126]\n"+
            "  route-address: [0.0.0.0/1, 128.0.0.0/1, '::/1', '8000::/1']\n"+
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
        int index=Best("1.1.1.1");
        Require(index==Best("200.1.1.1"));
        NetworkInterface found=null;
        foreach(var n in NetworkInterface.GetAllNetworkInterfaces()){
            if(n.Name==Device)throw new InvalidOperationException();
            if(n.OperationalStatus!=OperationalStatus.Up)continue;
            var type=n.NetworkInterfaceType;
            if(type==NetworkInterfaceType.Tunnel||type==NetworkInterfaceType.Ppp||
                System.Text.RegularExpressions.Regex.IsMatch(n.Description+" "+n.Name,
                    @"(?i)wintun|wireguard|tap-windows|clash|tailscale|sing-box|mihomo|\bmeta\b|\bvpn\b"))
                throw new InvalidOperationException();
            if(n.Supports(NetworkInterfaceComponent.IPv4)&&n.GetIPProperties().GetIPv4Properties().Index==index)
                found=n;
        }
        Require(found!=null && found.NetworkInterfaceType!=NetworkInterfaceType.Loopback);
        return found;
    }
    static bool Routed(int uplink){
        try{
            int own=0;bool up=false;
            foreach(var n in NetworkInterface.GetAllNetworkInterfaces()){
                if(n.OperationalStatus!=OperationalStatus.Up||!n.Supports(NetworkInterfaceComponent.IPv4))continue;
                int index=n.GetIPProperties().GetIPv4Properties().Index;
                if(n.Name==Device)own=index;
                else if(index==uplink)up=true;
            }
            return up&&own!=0&&own!=uplink&&Best("1.1.1.1")==own&&Best("200.1.1.1")==own;
        }catch{return false;}
    }
    // The foreground launcher creates two unpredictable local events. Neither
    // direction carries data, configuration, paths or a command interpreter.
    static string Event(string id,string suffix){return @"Local\RelayHarbor-"+id+suffix;}
    static int Start(int pid,int port,int index){
        stage=11;
        var id=Guid.NewGuid().ToString("N");
        using(var ready=new EventWaitHandle(false,EventResetMode.ManualReset,Event(id,"-ready")))
        using(var stop=new EventWaitHandle(false,EventResetMode.ManualReset,Event(id,"-stop"))){
            var parent=Process.GetCurrentProcess().Id;
            var info=new ProcessStartInfo(Image,"--capture "+pid+" "+port+" "+index+" "+parent+" "+id){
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
                    while(!eof.WaitOne(250))if(child.HasExited)return 7;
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
    static int Capture(int pid,int port,int index,int owner,string id){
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
            var uplink=Uplink();
            Require(uplink.GetIPProperties().GetIPv4Properties().Index==index);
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
                info.EnvironmentVariables["SystemRoot"]=Environment.GetFolderPath(Environment.SpecialFolder.Windows);
                info.EnvironmentVariables["PATH"]=Environment.SystemDirectory;
                info.EnvironmentVariables["TEMP"]=info.EnvironmentVariables["TMP"]=dir.FullName;
                Require(!client.HasExited&&!core.HasExited&&!stop.WaitOne(0)&&Listener(port,pid));
                stage=30;
                Console.CancelKeyPress+=delegate(object s,ConsoleCancelEventArgs a){a.Cancel=true;};
                using(var child=Process.Start(info)){
                    try{
                        stage=31;
                        var sw=Stopwatch.StartNew();
                        while(!Routed(index)){
                            if(child.HasExited||core.HasExited||client.HasExited||stop.WaitOne(200)||sw.ElapsedMilliseconds>12000)return 6;
                        }
                        Require(Listener(port,pid)&&!child.HasExited&&!stop.WaitOne(0));
                        ready.Set();
                        while(!stop.WaitOne(1200)){
                            if(core.HasExited||client.HasExited||child.HasExited||!Routed(index)||!Listener(port,pid))return 7;
                        }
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
                for(int i=0;i<20&&Routed(index);i++)Thread.Sleep(100);
                if(Best("1.1.1.1")!=index||Best("200.1.1.1")!=index)return 8;
                return 0;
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
            if(args.Length==1&&args[0]=="--inspect"){
                var link=Uplink();
                Console.WriteLine(link.GetIPProperties().GetIPv4Properties().Index+" "+
                    Convert.ToBase64String(Encoding.UTF8.GetBytes(link.Name)));return 0;
            }
            if(args.Length==4&&args[0]=="--start")return Start(int.Parse(args[1]),int.Parse(args[2]),int.Parse(args[3]));
            if(args.Length==6&&args[0]=="--capture")return Capture(int.Parse(args[1]),int.Parse(args[2]),int.Parse(args[3]),int.Parse(args[4]),args[5]);
        }catch(System.ComponentModel.Win32Exception e){return e.NativeErrorCode==1223?5:stage;}
        catch(Exception){return stage;}
        return 2;
    }
}
}
