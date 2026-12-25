// One verified Mihomo owns the controller, subscriptions and native TUN.
// The launcher never transports network traffic or accepts a program path.
using System.IO.Pipes;
using System.Collections.Concurrent;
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
    // Only the ordinary launcher reads the user's cache. The elevated owner
    // accepts two bounded, hash-pinned blobs, never a path from the client.
    static readonly string[] GeoNames={"Country.mmdb","geosite.dat"};
    static readonly string[] GeoHashes={
        "c03dce77031b24ae3fe1aa1c2206cedf8cbbbd0b563002f6e83f71d72a8584aa",
        "346e6ea9fe56ad1d72d5b1b9a91cd849fdfae705c09c4c2619e283d53e7fbf4d"};
    const int MaxGeoSize=32*1024*1024;
    static bool ValidGeo(byte[] bytes,int index){
        using(var sha=SHA256.Create())
            return String.Equals(BitConverter.ToString(sha.ComputeHash(bytes)).Replace("-",""),
                GeoHashes[index],StringComparison.OrdinalIgnoreCase);
    }
    static byte[] ReadGeo(int index){
        try{
            var root=Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            if(String.IsNullOrEmpty(root))return null;
            var path=Path.Combine(root,"RelayHarbor","geo",GeoNames[index]);
            if((File.GetAttributes(path)&FileAttributes.ReparsePoint)!=0)return null;
            using(var input=new BinaryReader(File.OpenRead(path))){
                long size=input.BaseStream.Length;
                if(size<1||size>MaxGeoSize)return null;
                var bytes=input.ReadBytes((int)size);
                return bytes.Length==size&&ValidGeo(bytes,index)?bytes:null;
            }
        }catch(IOException){return null;}catch(UnauthorizedAccessException){return null;}
    }
    static byte ReceiveGeo(BinaryReader reader,string dir){
        byte mask=0;
        for(int i=0;i<GeoNames.Length;i++){
            int size=reader.ReadInt32();
            if(size==0)continue;
            Require(size>0&&size<=MaxGeoSize);
            var bytes=reader.ReadBytes(size);
            Require(bytes.Length==size&&ValidGeo(bytes,i));
            using(var output=File.Open(Path.Combine(dir,GeoNames[i]),FileMode.CreateNew,FileAccess.Write))
                output.Write(bytes,0,size);
            mask|=(byte)(1<<i);
        }
        return mask;
    }
    static string Policy(){
        return "tun:\n  enable: true\n  device: "+Device+"\n  stack: gvisor\n  mtu: 1400\n"+
            "  auto-route: true\n  auto-detect-interface: false\n  strict-route: false\n"+
            "  dns-mode: disabled\n  dns-hijack: []\n  inet6-address: [fdfe:dcba:9876::1/126]\n"+
            "  route-address: ["+Routes+"]\n";
    }
    static string Bootstrap(int port,int control,string secret){
        Require(port>=1024&&port<=65535&&control>=1024&&control<=65535&&port!=control);
        Require(System.Text.RegularExpressions.Regex.IsMatch(secret,@"\A[a-zA-Z0-9_-]{43}\z"));
        return "mode: rule\nallow-lan: false\nbind-address: 127.0.0.1\nmixed-port: "+port+
            "\nexternal-controller: 127.0.0.1:"+control+"\nsecret: '"+secret+"'\n"+
            "log-level: silent\ngeo-auto-update: false\ndns: {enable: false}\n"+
            "profile: {store-selected: false, store-fake-ip: false}\ntun: {enable: false}\nrules: [\"MATCH,REJECT\"]\n";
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
    [DllImport("kernel32.dll")] static extern bool GetNamedPipeClientProcessId(IntPtr pipe,out int pid);
    [DllImport("kernel32.dll")] static extern bool GetNamedPipeServerProcessId(IntPtr pipe,out int pid);
    static void Reply(string line){Console.WriteLine(line);Console.Out.Flush();}
    static PathState Inspect(int index,string token){
        var path=new PathState(Uplink());
        stage=36;
        Require(path.v4==index&&path.Token==token);
        return path;
    }
    static int Monitor(Process owner,int pid,int port,int control,BlockingCollection<string> lines){
        PathState path=null;
        bool watching=false;
        int misses=0;
        var timer=Stopwatch.StartNew();
        while(!owner.HasExited){
            string command;
            if(lines.TryTake(out command,400)){
                if(command=="EXIT")return 0;
                if(command.StartsWith("ARM ",StringComparison.Ordinal)){
                    var parts=command.Split(' ');
                    Require(path==null&&parts.Length==3);
                    path=Inspect(int.Parse(parts[1]),parts[2]);
                    timer.Restart();
                }else if(command=="ON"&&path!=null&&!watching){
                    stage=31;
                    bool valid=false;
                    for(int i=0;;i++){
                        int check=path.Check(false);
                        if(check==0){valid=true;break;}
                        if(i==70){Reply("ERROR "+check);break;}
                        if(owner.HasExited)return 7;
                        Thread.Sleep(100);
                    }
                    if(!valid)continue;
                    watching=true;misses=0;
                }else if(command=="PAUSE"&&path!=null){
                    watching=false;timer.Restart();
                }else if(command=="RESTORED"&&path!=null&&!watching){
                    if(!path.Restored()){Reply("ERROR 8");continue;}
                    path=null;
                }else return 31;
                Reply("READY");
            }
            if(path==null)continue;
            if(!watching){if(timer.ElapsedMilliseconds>30000)return 31;continue;}
            int status=path.Check(false);
            if(status==0&&(!Listener(port,pid)||!Listener(control,pid)))status=25;
            if(status==0)misses=0;
            else if(status==36||++misses>=3)return status;
        }
        return owner.ExitCode==0?7:owner.ExitCode;
    }
    static int Launch(){
        stage=11;
        string id=Guid.NewGuid().ToString("N");
        int parent=Process.GetCurrentProcess().Id;
        var lines=new BlockingCollection<string>();
        new Thread(delegate(){
            try{string line;while((line=Console.ReadLine())!=null)lines.Add(line);}
            finally{lines.Add("EXIT");}
        }){IsBackground=true}.Start();
        using(var pipe=new NamedPipeServerStream("RH-Core-"+id,PipeDirection.InOut,1,
            PipeTransmissionMode.Byte,PipeOptions.Asynchronous))
        using(var stop=new EventWaitHandle(false,EventResetMode.ManualReset,@"Local\RH-Stop-"+id)){
            var pending=pipe.BeginWaitForConnection(null,null);
            var info=new ProcessStartInfo(Image,"--own "+parent+" "+id){
                Verb="runas",UseShellExecute=true,WindowStyle=ProcessWindowStyle.Hidden,
                WorkingDirectory=Environment.SystemDirectory};
            stage=12;
            using(var owner=Process.Start(info)){
                try{
                    stage=13;
                    var timer=Stopwatch.StartNew();
                    while(!pending.AsyncWaitHandle.WaitOne(100)){
                        if(owner.HasExited)return owner.ExitCode;
                        if(timer.ElapsedMilliseconds>15000)return 6;
                    }
                    pipe.EndWaitForConnection(pending);
                    int remote;
                    Require(GetNamedPipeClientProcessId(pipe.SafePipeHandle.DangerousGetHandle(),out remote)&&remote==owner.Id);
                    var reader=new BinaryReader(pipe);
                    var writer=new BinaryWriter(pipe);
                    if(reader.ReadByte()!=1)return 6;
                    Reply("READY");
                    string line;
                    if(!lines.TryTake(out line,60000)||line=="EXIT")return 0;
                    var data=line.Split(' ');
                    Require(data.Length==3);
                    int port=int.Parse(data[0]),control=int.Parse(data[1]);
                    Bootstrap(port,control,data[2]);
                    writer.Write(port);writer.Write(control);writer.Write(Encoding.ASCII.GetBytes(data[2]));writer.Flush();
                    for(int i=0;i<GeoNames.Length;i++){
                        byte[] bytes=ReadGeo(i);
                        writer.Write(bytes==null?0:bytes.Length);
                        if(bytes!=null)writer.Write(bytes);
                    }
                    writer.Flush();
                    int pid=reader.ReadInt32();
                    byte geo=reader.ReadByte();
                    Require(pid>0&&geo<=3);
                    Reply("PID "+pid+" "+geo);
                    return Monitor(owner,pid,port,control,lines);
                }catch(EndOfStreamException){return owner.WaitForExit(3000)?owner.ExitCode:6;}
                finally{stop.Set();owner.WaitForExit(5500);}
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
    static int Own(int parent,string id){
        stage=20;
        Require(Admin()&&Environment.Is64BitProcess&&Guid.ParseExact(id,"N").ToString("N")==id);
        stage=21;
        using(var gate=new Mutex(false,@"Global\RelayHarbor-Tun-03"))
        using(var client=Process.GetProcessById(parent))
        using(var stop=EventWaitHandle.OpenExisting(@"Local\RH-Stop-"+id))
        using(var pipe=new NamedPipeClientStream(".","RH-Core-"+id,PipeDirection.InOut,
            PipeOptions.None,TokenImpersonationLevel.Identification)){
            stage=22;
            Require(gate.WaitOne(0)&&!stop.WaitOne(0));
            stage=23;
            int session=Process.GetCurrentProcess().SessionId;
            Require(session!=0&&client.SessionId==session&&String.Equals(client.MainModule.FileName,Image,StringComparison.OrdinalIgnoreCase));
            pipe.Connect(8000);
            int remote;
            Require(GetNamedPipeServerProcessId(pipe.SafePipeHandle.DangerousGetHandle(),out remote)&&remote==parent);
            stage=24;
            string source=Path.Combine(Path.GetDirectoryName(Image),"mihomo",Core);
            VerifyCore(source);
            stage=27;
            OwnJob();
            var writer=new BinaryWriter(pipe);
            var reader=new BinaryReader(pipe);
            writer.Write((byte)1);writer.Flush();
            int port=reader.ReadInt32(),control=reader.ReadInt32();
            string config=Bootstrap(port,control,Encoding.ASCII.GetString(reader.ReadBytes(43)));
            stage=28;
            var dir=PrivateFolder();
            var exe=Path.Combine(dir.FullName,Core);
            var yaml=Path.Combine(dir.FullName,"config.yaml");
            try{
                stage=42;
                byte geo=ReceiveGeo(reader,dir.FullName);
                stage=29;
                File.Copy(source,exe,false);
                VerifyCore(exe);
                File.WriteAllText(yaml,config,new UTF8Encoding(false));
                var info=new ProcessStartInfo(exe,"-d . -f config.yaml"){WorkingDirectory=dir.FullName,UseShellExecute=false};
                info.EnvironmentVariables.Clear();
#if RH_TUN_TEST
                info.EnvironmentVariables["SKIP_SYSTEM_IPV6_CHECK"]="true";
#endif
                info.EnvironmentVariables["SystemRoot"]=Environment.GetFolderPath(Environment.SpecialFolder.Windows);
                info.EnvironmentVariables["PATH"]=Environment.SystemDirectory;
                info.EnvironmentVariables["TEMP"]=info.EnvironmentVariables["TMP"]=dir.FullName;
                Require(!client.HasExited&&!stop.WaitOne(0));
                stage=30;
                Console.CancelKeyPress+=delegate(object s,ConsoleCancelEventArgs a){a.Cancel=true;};
                using(var child=Process.Start(info)){
                    try{
                        writer.Write(child.Id);writer.Write(geo);writer.Flush();
                        while(!stop.WaitOne(250)&&!client.HasExited)if(child.HasExited)return 7;
                    }finally{
                        if(!child.HasExited){
                            uint[] ids=new uint[3];
                            if(GetConsoleProcessList(ids,3)==2&&Array.IndexOf(ids,(uint)child.Id)>=0)
                                GenerateConsoleCtrlEvent(0,0);
                            if(!child.WaitForExit(2200)){child.Kill();child.WaitForExit(1500);}
                        }
                    }
                }
                return 0;
            }finally{
                foreach(var file in new[]{"cache.db","cache.db.lock","config.yaml",GeoNames[0],GeoNames[1],Core}){
                    try{File.Delete(Path.Combine(dir.FullName,file));}catch(IOException){}
                }
                try{dir.Delete(false);}catch(IOException){}
            }
        }
    }
    public static int Main(string[] args){
        try{
            if(args.Length==1&&args[0]=="--policy"){Console.Write(Policy());return 0;}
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
            if(args.Length==1&&args[0]=="--launch")return Launch();
            if(args.Length==3&&args[0]=="--own")return Own(int.Parse(args[1]),args[2]);
            if(args.Length==3&&args[0]=="--restored"){Inspect(int.Parse(args[1]),args[2]);return 0;}
        }catch(System.ComponentModel.Win32Exception e){return e.NativeErrorCode==1223?5:stage;}
        catch(Exception){return stage;}
        return 2;
    }
}
}
