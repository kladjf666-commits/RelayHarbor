// T12 isolated Hyper-V experiment. No general-purpose privileged launcher.
using System;
using System.IO;
using System.IO.Pipes;
using System.Diagnostics;
using System.Net;
using System.Net.NetworkInformation;
using System.Net.Sockets;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Cryptography;
using System.Security.Principal;
using System.ServiceProcess;
using System.Text;
using System.Threading;
using Microsoft.Win32;
using Microsoft.Win32.SafeHandles;

namespace RelayHarbor.TunLab {
 internal static class Protocol {
    internal const string Service="RelayHarborTunLab03", Pipe="RelayHarbor.TunLab.03";
    internal const string Probe="RH03P", Status="RH03S";
    internal const string Host6="2001:db8::77";
    internal static byte[] Query(string id){
        Require(id.Length==32);
        var b=new System.Collections.Generic.List<byte>(new byte[]{0x12,0x34,1,0,0,1,0,0,0,0,0,0,32});
        b.AddRange(Encoding.ASCII.GetBytes(id));
        b.Add(7);b.AddRange(Encoding.ASCII.GetBytes("invalid"));
        b.AddRange(new byte[]{0,0,1,0,1});return b.ToArray();
    }
    internal const string Host="192.0.2.77", Device="RH-Lab03";
    internal static readonly string Apps=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),Service+"-Apps");
    internal static string App(bool first){return Path.Combine(Apps,first?"A":"B","RhProbe.exe");}
    internal const string CoreHash="91252a65f22b21fe9185872f38b58e793c994bd2a3749df2327612c827eef292";
    internal static readonly string Root=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),"RelayHarborTunLab03");
    internal static readonly string Core=Path.Combine(Root,"mihomo-windows-amd64-v1.exe");
    internal static readonly string Image=Path.Combine(Root,"RelayHarbor.TunLab.exe");
    internal static bool Allowed(string command,string expected,string observed,int console,int session){
        return (command==Status||command==Probe)&&!String.IsNullOrEmpty(expected)&&expected==observed&&console>0&&console==session;
    }
    internal static void Require(bool ok){if(!ok)throw new InvalidOperationException("precondition");}
    internal static bool IsVM(){
        const string key=@"HKEY_LOCAL_MACHINE\HARDWARE\DESCRIPTION\System\BIOS";
        return (string)Registry.GetValue(key,"SystemManufacturer","")=="Microsoft Corporation"
            && (string)Registry.GetValue(key,"SystemProductName","")=="Virtual Machine";
    }
    internal static bool Offline(bool own){
        foreach(var n in NetworkInterface.GetAllNetworkInterfaces()){
            if(n.NetworkInterfaceType==NetworkInterfaceType.Loopback)continue;
            if(n.Name==Device){if(!own)return false;continue;}
            if(n.OperationalStatus==OperationalStatus.Up)return false;
        }
        return true;
    }
    internal static string Hash(string path){
        using(var file=File.OpenRead(path))using(var sha=SHA256.Create())
            return BitConverter.ToString(sha.ComputeHash(file)).Replace("-","").ToLowerInvariant();
    }
    internal static void Protected(string path){
        var attr=File.GetAttributes(path);
        Require((attr&FileAttributes.ReparsePoint)==0);
        FileSystemSecurity security=(attr&FileAttributes.Directory)!=0
            ?(FileSystemSecurity)Directory.GetAccessControl(path):File.GetAccessControl(path);
        Func<IdentityReference,bool> trusted=id=>id.Value=="S-1-5-18"||id.Value=="S-1-5-32-544";
        Require(trusted(security.GetOwner(typeof(SecurityIdentifier))));
        foreach(FileSystemAccessRule r in security.GetAccessRules(true,true,typeof(SecurityIdentifier)))
            if(r.AccessControlType==AccessControlType.Allow&&!trusted(r.IdentityReference))
                Require((r.FileSystemRights&(FileSystemRights.Write|FileSystemRights.Delete|FileSystemRights.ChangePermissions|
                    FileSystemRights.TakeOwnership|FileSystemRights.DeleteSubdirectoriesAndFiles))==0);
    }
    internal static void Verify(){
        Require(Environment.Is64BitProcess&&IsVM()&&WindowsIdentity.GetCurrent().IsSystem);
        Require(String.Equals(Assembly.GetExecutingAssembly().Location,Image,StringComparison.OrdinalIgnoreCase));
        Protected(Root);Protected(Image);Protected(Core);
        Require(Hash(Core)==CoreHash);
        using(var file=new BinaryReader(File.OpenRead(Core))){
            Require(file.ReadUInt16()==0x5a4d);
            file.BaseStream.Position=60;
            file.BaseStream.Position=file.ReadUInt32();
            Require(file.ReadUInt32()==0x4550&&file.ReadUInt16()==0x8664);
        }
    }
    // No subscription fields, persistent listeners, DNS forwarding, default route or arbitrary destinations.
    internal static string Policy(int sink){
        Require(sink>=1024&&sink<=65535);
        Require(System.Text.RegularExpressions.Regex.IsMatch(App(true),@"^[A-Za-z]:[\\A-Za-z0-9 ._-]+$"));
        return "mode: rule\nfind-process-mode: always\nallow-lan: false\nipv6: true\nlog-level: info\ngeo-auto-update: false\n"+
            "profile: {store-selected: false, store-fake-ip: false}\ndns: {enable: false}\n"+
            "tun:\n  enable: true\n  device: "+Device+"\n  stack: gvisor\n  auto-route: true\n"+
            "  auto-detect-interface: false\n  strict-route: false\n  dns-hijack: []\n  dns-mode: disabled\n"+
            "  inet6-address: [fdfe:dcba:9876::1/126]\n  route-address: ["+Host+"/32, "+Host6+"/128]\n"+
            "proxies:\n  - {name: Sink, type: socks5, server: 127.0.0.1, port: "+sink+", udp: true}\n"+
            "rules:\n  - DST-PORT,18081,REJECT\n"+
            "  - 'AND,((DST-PORT,18082),(PROCESS-PATH,"+App(true)+")),Sink'\n"+
            "  - DST-PORT,18082,REJECT\n  - IP-CIDR,"+Host+"/32,Sink,no-resolve\n  - IP-CIDR6,"+Host6+"/128,Sink,no-resolve\n  - MATCH,REJECT\n";
    }
    internal static byte[] Read(Stream stream,int n){
        Require(n>0&&n<=256);
        byte[] data=new byte[n];
        for(int i=0;i<n;){
            int got=stream.Read(data,i,n-i);
            if(got<=0)throw new EndOfStreamException();
            i+=got;
        }
        return data;
    }
    internal static void Send(Stream stream,string value){
        var data=Encoding.ASCII.GetBytes(value);
        stream.Write(data,0,data.Length);
    }
    internal static bool Accept(NamedPipeServerStream pipe,WaitHandle stop){
        var connect=pipe.BeginWaitForConnection(null,null);
        // Framework End* methods may wait on the same handle, even when signaled.
        using(var ready=connect.AsyncWaitHandle){
            if(WaitHandle.WaitAny(new WaitHandle[]{stop,ready})==0)return false;
            pipe.EndWaitForConnection(connect);
        }
        return true;
    }
    internal static string Receive(PipeStream channel,int timeout){
        var buffer=new byte[6];
        var read=channel.BeginRead(buffer,0,buffer.Length,null,null);
        int count;
        using(var done=read.AsyncWaitHandle){
            Require(done.WaitOne(timeout));
            count=channel.EndRead(read);
        }
        Require(count==5&&channel.IsMessageComplete);
        return Encoding.ASCII.GetString(buffer,0,count);
    }
 }
 // One job contains this dedicated service and all of its descendants. The
 // handle is non-inheritable. Closing the service process reaps the lab core.
 internal static class Lifetime {
    [StructLayout(LayoutKind.Sequential)]
    struct Limits {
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
    internal static void Own(){
        var handle=CreateJobObject(IntPtr.Zero,null);
        var limits=new Limits{flags=0x2000};
        Protocol.Require(handle!=IntPtr.Zero&&SetInformationJobObject(handle,9,ref limits,Marshal.SizeOf(limits))&&
            AssignProcessToJobObject(handle,Process.GetCurrentProcess().Handle));
    }
 }
 internal sealed class Broker:ServiceBase {
    [DllImport("kernel32.dll")] static extern int WTSGetActiveConsoleSessionId();
    [DllImport("kernel32.dll")] static extern bool GetNamedPipeClientSessionId(SafePipeHandle pipe,out int session);
    readonly ManualResetEvent stop=new ManualResetEvent(false);
    Thread worker;
    SecurityIdentifier user;
    bool repair;
    internal Broker(){ServiceName=Protocol.Service;AutoLog=false;CanStop=true;CanShutdown=true;}
    protected override void OnStart(string[] args){
        Protocol.Verify();
        Lifetime.Own();
        string sid=Path.Combine(Protocol.Root,"owner.sid");
        Protocol.Protected(sid);
        user=new SecurityIdentifier(File.ReadAllText(sid).Trim());
        Protocol.Require(user.IsAccountSid()&&Protocol.Offline(false));
        repair=File.Exists(Path.Combine(Protocol.Root,"pending"));
        Trace("SERVICE_READY");
        worker=new Thread(Serve){IsBackground=true};
        worker.Start();
    }
    protected override void OnStop(){
        stop.Set();
        if(worker!=null&&!worker.Join(9000))Environment.Exit(2);
    }
    protected override void OnShutdown(){OnStop();}
    void Serve(){
        var acl=new PipeSecurity();
        acl.SetAccessRuleProtection(true,false);
        acl.AddAccessRule(new PipeAccessRule(new SecurityIdentifier(WellKnownSidType.NetworkSid,null),PipeAccessRights.FullControl,AccessControlType.Deny));
        acl.AddAccessRule(new PipeAccessRule(new SecurityIdentifier(WellKnownSidType.LocalSystemSid,null),PipeAccessRights.FullControl,AccessControlType.Allow));
        acl.AddAccessRule(new PipeAccessRule(user,PipeAccessRights.ReadWrite,AccessControlType.Allow));
        while(!stop.WaitOne(0)){
            try{
                using(var pipe=new NamedPipeServerStream(Protocol.Pipe,PipeDirection.InOut,1,PipeTransmissionMode.Message,
                    PipeOptions.Asynchronous,256,256,acl)){
                    if(!Protocol.Accept(pipe,stop))return;
                    string cmd=Protocol.Receive(pipe,1500);
                    string sid=null;
                    pipe.RunAsClient(delegate{using(var id=WindowsIdentity.GetCurrent(true)){if(id!=null)sid=id.User.Value;}});
                    int session;
                    if(!GetNamedPipeClientSessionId(pipe.SafePipeHandle,out session)||
                        !Protocol.Allowed(cmd,user.Value,sid,WTSGetActiveConsoleSessionId(),session))continue;
                    Trace("AUTH_OK "+cmd);
                    if(repair){Protocol.Send(pipe,"FIX03");continue;}
                    if(!Protocol.Offline(false)){Protocol.Send(pipe,"BUSY3");continue;}
                    if(cmd==Protocol.Status){Protocol.Send(pipe,"LAB03");continue;}
                    RunProbe(pipe,session);
                }
            }catch(Exception e){Trace("IPC_ERROR "+e.GetType().Name+" "+e.HResult);stop.WaitOne(250);}
        }
    }
    // The in-memory sink accepts only synthetic, fixed destinations and returns
    // an echo. No DNS resolver, relay to the internet or arbitrary destinations.
    static int ReadPort(Stream stream,out IPAddress address){
        int type=stream.ReadByte();
        Protocol.Require(type==1||type==4);
        address=new IPAddress(Protocol.Read(stream,type==1?4:16));
        var port=Protocol.Read(stream,2);
        return (port[0]<<8)+port[1];
    }
    internal sealed class Hits {
        internal volatile int v4,v6,udp,dns,unexpected,app;
        internal string id;
    }
    internal void Sink(TcpClient peer,Hits hits,ManualResetEvent end){
        try{
            using(peer){
                peer.ReceiveTimeout=peer.SendTimeout=2000;
                var stream=peer.GetStream();
                var greeting=Protocol.Read(stream,2);
                Protocol.Require(greeting[0]==5&&Array.IndexOf(Protocol.Read(stream,greeting[1]),(byte)0)>=0);
                stream.Write(new byte[]{5,0},0,2);
                var request=Protocol.Read(stream,3);
                Protocol.Require(request[0]==5&&request[2]==0);
                IPAddress address;
                int port=ReadPort(stream,out address);
                if(request[1]==3){
                    using(var udp=new UdpClient(new IPEndPoint(IPAddress.Loopback,0))){
                        int local=((IPEndPoint)udp.Client.LocalEndPoint).Port;
                        udp.Client.ReceiveTimeout=500;
                        stream.Write(new byte[]{5,0,0,1,127,0,0,1,(byte)(local>>8),(byte)local},0,10);
                        while(!end.WaitOne(0)&&!stop.WaitOne(0)){
                            IPEndPoint src=null;
                            byte[] packet;
                            try{packet=udp.Receive(ref src);}catch(SocketException e){if(e.SocketErrorCode==SocketError.TimedOut)continue;throw;}
                            if(packet.Length<10||packet.Length>512||packet[2]!=0||!IPAddress.IsLoopback(src.Address))continue;
                            using(var reader=new MemoryStream(packet)){
                                reader.Position=3;
                                port=ReadPort(reader,out address);
                                if(!address.Equals(IPAddress.Parse(Protocol.Host))){hits.unexpected++;continue;}
                                int offset=(int)reader.Position;
                                byte[] body=Protocol.Read(reader,packet.Length-offset);
                                if(port==18080&&Encoding.ASCII.GetString(body)==hits.id){
                                    hits.udp++;Trace("SINK_UDP "+hits.id);
                                }else if(port==53&&Convert.ToBase64String(body)==Convert.ToBase64String(Protocol.Query(hits.id))){
                                    hits.dns++;Trace("SINK_DNS "+hits.id);
                                    // Reply with a fixture-only NXDOMAIN for a unique .invalid name.
                                    packet[offset+2]=0x81;packet[offset+3]=0x83;
                                }else{hits.unexpected++;continue;}
                                udp.Send(packet,packet.Length,src);
                            }
                        }
                    }
                    return;
                }
                bool v4=address.Equals(IPAddress.Parse(Protocol.Host));
                if(request[1]!=1||(port!=18080&&!(v4&&port==18082))||(!v4&&!address.Equals(IPAddress.Parse(Protocol.Host6)))){
                    hits.unexpected++;return;
                }
                stream.Write(new byte[]{5,0,0,1,127,0,0,1,0,0},0,10);
                Protocol.Require(Encoding.ASCII.GetString(Protocol.Read(stream,32))==hits.id);
                if(port==18082){hits.app++;Trace("SINK_APP "+hits.id);}
                else{
                    if(v4)hits.v4++;else hits.v6++;
                    Trace((v4?"SINK_TCP4 ":"SINK_TCP6 ")+hits.id);
                }
                Protocol.Send(stream,hits.id);
            }
        }catch(Exception e){Trace("SINK_ERROR "+e.GetType().Name);}
    }
    void RunProbe(NamedPipeServerStream pipe,int session){
        Protocol.Verify();
        string marker=Path.Combine(Protocol.Root,"pending");
        string work=Path.Combine(Protocol.Root,"run-"+Guid.NewGuid().ToString("N"));
        var sink=new TcpListener(IPAddress.Loopback,0);
        Process child=null;
        var hits=new Hits{id=Guid.NewGuid().ToString("N")};
        bool complete=false,ownerLost=false,apps=false,interrupted=false;
        var end=new ManualResetEvent(false);
        var workers=new System.Collections.Generic.List<Thread>();
        using(var f=new FileStream(marker,FileMode.CreateNew,FileAccess.Write,FileShare.None)){
            var record=Encoding.ASCII.GetBytes(Path.GetFileName(work));
            f.Write(record,0,record.Length);f.Flush(true);
        }
        repair=true;
        try{
            Directory.CreateDirectory(work);
            Protocol.Protected(work);
            sink.Start(8);
            File.WriteAllText(Path.Combine(work,"config.yaml"),Protocol.Policy(((IPEndPoint)sink.LocalEndpoint).Port),new UTF8Encoding(false));
            var start=new ProcessStartInfo(Protocol.Core,"-d . -f config.yaml"){WorkingDirectory=work,UseShellExecute=false,CreateNoWindow=true,RedirectStandardOutput=true,RedirectStandardError=true};
            // The disconnected Hyper-V lab has no uplink global IPv6 address.
            // Only this child gets the opt-in for the fixed documentation /128.
            start.EnvironmentVariables["SKIP_SYSTEM_IPV6_CHECK"]="true";
            child=new Process{StartInfo=start};
            child.OutputDataReceived+=CoreLine; child.ErrorDataReceived+=CoreLine;
            Protocol.Require(child.Start());child.BeginOutputReadLine();child.BeginErrorReadLine();
            Trace("CORE_STARTED pid="+child.Id);
            var watch=Stopwatch.StartNew();
            bool signaled=false;
            IAsyncResult done=null;
            var ack=new byte[6];
            while(!stop.WaitOne(50)&&watch.ElapsedMilliseconds<27000&&!child.HasExited){
                if(!Protocol.Offline(true)||WTSGetActiveConsoleSessionId()!=session){Trace("CONFLICT");break;}
                if(!signaled&&HasAdapter()&&watch.ElapsedMilliseconds>1800){
                    Trace("ADAPTER_UP "+hits.id);
                    foreach(var nic in NetworkInterface.GetAllNetworkInterfaces())if(nic.Name==Protocol.Device){
                        bool address4=false,address6=false;
                        foreach(var addr in nic.GetIPProperties().UnicastAddresses){
                            if(addr.Address.AddressFamily==AddressFamily.InterNetwork)address4=true;
                            if(addr.Address.Equals(IPAddress.Parse("fdfe:dcba:9876::1")))address6=true;
                        }
                        Trace("TUN_ADDRESSES v4="+address4+" v6="+address6);
                    }
                    Protocol.Send(pipe,"READY");Protocol.Send(pipe,hits.id);signaled=true;
                    done=pipe.BeginRead(ack,0,ack.Length,null,null);
                }
                if(signaled&&sink.Pending()&&workers.Count<12){
                    var peer=sink.AcceptTcpClient();
                    var t=new Thread(new ThreadStart(delegate{Sink(peer,hits,end);})){IsBackground=true};
                    workers.Add(t);t.Start();
                }
                if(done!=null&&done.IsCompleted){
                    int n;
                    try{n=pipe.EndRead(done);}catch(IOException){n=0;}
                    if(n==0){ownerLost=true;Trace("OWNER_LOST "+hits.id);break;}
                    string action=n==5&&pipe.IsMessageComplete?Encoding.ASCII.GetString(ack,0,5):"";
                    if(action=="HOLD3"&&hits.v4==1&&hits.unexpected==0){
                        // Signal the elevated test harness. Only SCM may request a stop.
                        Trace("LIVE_TCP_CONFIRMED "+hits.id);
                        string signal=Path.Combine(Protocol.Root,"test-held");
                        using(File.Open(signal,FileMode.CreateNew,FileAccess.Write,FileShare.Read)){}
                        try{interrupted=stop.WaitOne(20000);}
                        finally{File.Delete(signal);}
                        Trace((interrupted?"SERVICE_STOP_LIVE ":"STOP_TIMEOUT ")+hits.id);
                        break;
                    }
                    apps=action=="APPS3";
                    complete=action=="DONE3"||apps;
                    if(apps)Trace("PATH_MATCHES "+hits.app);
                    Trace("CLIENT_ACK="+complete+" v4="+hits.v4+" v6="+hits.v6+" udp="+hits.udp+" dns="+hits.dns+" unexpected="+hits.unexpected);
                    break;
                }
            }
            if(!signaled)Trace(child.HasExited?"CORE_EXIT="+child.ExitCode:"ADAPTER_NOT_READY");
        }catch(Exception e){Trace("RUN_ERROR "+e.GetType().Name+" "+e.HResult);}
        finally{
            end.Set();sink.Stop();
            if(child!=null){
                using(child){
                    if(!child.HasExited)child.Kill();
                    Protocol.Require(child.WaitForExit(3000));
                }
            }
            foreach(var t in workers)Protocol.Require(t.Join(2500));
            end.Dispose();
            var wait=Stopwatch.StartNew();
            while(!Protocol.Offline(false)&&wait.ElapsedMilliseconds<5000)Thread.Sleep(100);
            if(!HasAdapter()&&Protocol.Offline(false)){
                foreach(string name in new[]{"config.yaml","cache.db"})File.Delete(Path.Combine(work,name));
                Directory.Delete(work,false);
                File.Delete(marker);repair=false;
            }
            Trace(repair?"REPAIR_REQUIRED":"OWNED_CORE_STOPPED");
        }
        if(ownerLost)return;
        if(interrupted){Protocol.Send(pipe,repair?"FIX03":"HALT3");return;}
        bool ok=complete&&hits.unexpected==0&&(apps?
            hits.v4==3&&hits.app==2&&hits.v6==0&&hits.udp==0&&hits.dns==0:
            hits.v4==1&&hits.v6==1&&hits.udp==1&&hits.dns==1&&hits.app==0);
        Protocol.Send(pipe,repair?"FIX03":ok?"PASS3":"FAIL3");
    }
    static readonly object sync=new object();
    static void Trace(string message){
        if(Environment.UserInteractive)return;
        lock(sync){
            try{
                string file=Path.Combine(Protocol.Root,"lab.log");
                if(File.Exists(file)&&new FileInfo(file).Length>65536)return;
                File.AppendAllText(file,DateTime.UtcNow.ToString("o")+" "+message+Environment.NewLine);
            }catch(IOException){}
        }
    }
    static void CoreLine(object sender,DataReceivedEventArgs e){
        // The child has only the hard-coded lab policy. Never log packet metadata or user data.
        string s=e.Data;
        if(s==null||s.Length>1024||s.Contains("://")||s.Contains("[TCP]")||s.Contains("[UDP]"))return;
        if(s.Contains("level=error")||s.Contains("level=fatal")||s.Contains("TUN stack")||s.Contains("level=warning"))
            Trace("CORE "+s.Replace(Protocol.Root,"[lab]"));
    }
    static bool HasAdapter(){
        foreach(var n in NetworkInterface.GetAllNetworkInterfaces())
            if(n.Name==Protocol.Device&&n.OperationalStatus==OperationalStatus.Up)return true;
        return false;
    }
 }
 internal static class Entry {
    [DllImport("kernel32.dll")] static extern bool GetNamedPipeServerSessionId(SafePipeHandle pipe,out int session);
    static void Check(){
        Protocol.Require(Protocol.Allowed("RH03S","x","x",1,1));
        Protocol.Require(Protocol.Allowed("RH03P","x","x",4,4));
        foreach(var op in new[]{"RH03P\n","RH04P","shell","start","stop","",null})
            Protocol.Require(!Protocol.Allowed(op,"x","x",1,1));
        Protocol.Require(!Protocol.Allowed("RH03P","x","y",1,1));
        Protocol.Require(!Protocol.Allowed("RH03P","x","x",2,1));
        Protocol.Require(!Protocol.Allowed("RH03P","x","x",0,0));
        Protocol.Require(Protocol.Policy(15000).Contains("192.0.2.77/32"));
        foreach(var bad in new[]{0,1023,65536}){
            bool denied=false;
            try{Protocol.Policy(bad);}catch(InvalidOperationException){denied=true;}
            Protocol.Require(denied);
        }
        Console.WriteLine("T12 lab protocol negative tests OK");
    }
    static bool Tcp(string host,int port,byte[] nonce){
        try{
            var dest=IPAddress.Parse(host);
            using(var client=new TcpClient(dest.AddressFamily)){
                var ar=client.BeginConnect(dest,port,null,null);
                using(var ready=ar.AsyncWaitHandle){
                    if(!ready.WaitOne(1600))return false;
                    client.EndConnect(ar);
                }
                client.ReceiveTimeout=client.SendTimeout=1800;
                var stream=client.GetStream();
                stream.Write(nonce,0,nonce.Length);
                return BitConverter.ToString(Protocol.Read(stream,32))==BitConverter.ToString(nonce);
            }
        }catch(SocketException){return false;}catch(IOException){return false;}
    }
    static bool Datagram(int port,byte[] nonce){
        try{
            using(var client=new UdpClient(AddressFamily.InterNetwork)){
                client.Client.ReceiveTimeout=2000;
                client.Connect(IPAddress.Parse(Protocol.Host),port);
                client.Send(nonce,nonce.Length);
                IPEndPoint other=null;
                var reply=client.Receive(ref other);
                if(port==53){nonce[2]=0x81;nonce[3]=0x83;}
                return BitConverter.ToString(reply)==BitConverter.ToString(nonce);
            }
        }catch(SocketException){return false;}
    }
    // Both programs have identical bytes and basename. Require a positive
    // control from each before checking the path-specific port.
    static int PathClient(string id){
        Protocol.Require(Protocol.IsVM()&&Protocol.Offline(true)&&
            !new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator));
        string path=Assembly.GetExecutingAssembly().Location;
        bool first=path==Protocol.App(true);
        Protocol.Require((first||path==Protocol.App(false))&&System.Text.RegularExpressions.Regex.IsMatch(id,"^[0-9a-f]{32}$"));
        byte[] token=Encoding.ASCII.GetBytes(id);
        Protocol.Require(Tcp(Protocol.Host,18080,token));
        Protocol.Require(Tcp(Protocol.Host,18082,token)==first);
        return 0;
    }
    static void PathTriplet(string id){
        string hash=Protocol.Hash(Assembly.GetExecutingAssembly().Location);
        foreach(bool first in new[]{true,false,true}){
            string path=Protocol.App(first);
            Protocol.Require(Protocol.Hash(path)==hash);
            using(var child=Process.Start(new ProcessStartInfo(path,"--path-client "+id){
                WorkingDirectory=Path.GetDirectoryName(path),UseShellExecute=false,CreateNoWindow=true})){
                Protocol.Require(child.WaitForExit(6500)&&child.ExitCode==0);
            }
        }
    }
    static int Probe(bool test,bool drop=false,string scenario=""){
        Protocol.Require(Protocol.IsVM()&&!new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator));
        using(var pipe=new NamedPipeClientStream(".",Protocol.Pipe,PipeAccessRights.ReadWrite,PipeOptions.Asynchronous,
            TokenImpersonationLevel.Identification,HandleInheritability.None)){
            pipe.Connect(3000);
            int session;
            Protocol.Require(GetNamedPipeServerSessionId(pipe.SafePipeHandle,out session)&&session==0);
            pipe.ReadMode=PipeTransmissionMode.Message;
            Protocol.Send(pipe,test?Protocol.Probe:Protocol.Status);
            string result=Protocol.Receive(pipe,32000);
            if(!test){Console.WriteLine(result=="LAB03"?"LAB03":result=="FIX03"?"FIX03":"BUSY3");return result=="LAB03"?0:2;}
            Protocol.Require(result=="READY"&&Protocol.Offline(true));
            var nonce=Protocol.Read(pipe,32);
            string id=Encoding.ASCII.GetString(nonce);
            if(scenario=="apps"){
                PathTriplet(id);
                Protocol.Send(pipe,"APPS3");
                Protocol.Require(Protocol.Receive(pipe,12000)=="PASS3");return 0;
            }
            bool verify=Tcp(Protocol.Host,18080,nonce);
            if(scenario=="hold"){
                Protocol.Require(verify);
                Protocol.Send(pipe,"HOLD3");
                Protocol.Require(Protocol.Receive(pipe,30000)=="HALT3");return 0;
            }
            if(drop){
                Protocol.Require(verify);
                Console.WriteLine("TEST_CLIENT_DISCONNECT "+id);
                return 0; // Deliberately disappear before the final acknowledgement.
            }
            bool v6=Tcp(Protocol.Host6,18080,nonce);
            bool udp=Datagram(18080,nonce);
            bool dns=Datagram(53,Protocol.Query(id));
            bool denied=!Tcp(Protocol.Host,18081,nonce);
            Console.WriteLine("CLIENT "+id+" v4="+verify+" v6="+v6+" udp="+udp+" dns="+dns+" denied="+denied);
            Protocol.Send(pipe,verify&&v6&&udp&&dns&&denied?"DONE3":"PART3");
            Protocol.Require(Protocol.Receive(pipe,12000)=="PASS3");
            Console.WriteLine("LAB_FLOW_OK id="+id+"; inspect network diff separately");
            return 0;
        }
    }
    // Lab only. A guest signed in as the built-in administrator still needs a
    // non-administrator sender. Only the same executable with a fixed argument
    // can be started. Never use a service token or run an arbitrary command.
    [StructLayout(LayoutKind.Sequential)]
    struct StartInfo {
        public int size;
        public IntPtr reserved,desktop,title;
        public int x,y,cx,cy,cols,rows,fill,flags;
        public short show,reservedSize;
        public IntPtr reserved2,input,output,error;
    }
    [StructLayout(LayoutKind.Sequential)]
    struct Child {public IntPtr process,thread; public int pid,tid;}
    [DllImport("advapi32.dll",SetLastError=true)] static extern bool SaferCreateLevel(uint scope,uint id,uint flags,out IntPtr level,IntPtr reserved);
    [DllImport("advapi32.dll",SetLastError=true)] static extern bool SaferComputeTokenFromLevel(IntPtr level,IntPtr input,out IntPtr token,uint flags,IntPtr reserved);
    [DllImport("advapi32.dll")] static extern bool SaferCloseLevel(IntPtr level);
    [DllImport("advapi32.dll",CharSet=CharSet.Unicode,SetLastError=true)]
    static extern bool CreateProcessAsUser(IntPtr token,string application,StringBuilder args,IntPtr pa,IntPtr ta,bool inherit,
        uint flags,IntPtr env,string wd,ref StartInfo si,out Child child);
    [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr handle);
    [DllImport("kernel32.dll")] static extern uint WaitForSingleObject(IntPtr handle,uint ms);
    [DllImport("kernel32.dll")] static extern bool GetExitCodeProcess(IntPtr process,out int code);
    static void Native(bool ok){if(!ok)throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());}
    static int Limited(bool localCheck,bool drop=false,bool status=false,string scenario=""){
        string path=Assembly.GetExecutingAssembly().Location;
        string dir=Path.GetDirectoryName(path);
        Protocol.Require(Environment.UserInteractive&&!WindowsIdentity.GetCurrent().IsSystem);
        if(!localCheck){
            Protocol.Require(Protocol.IsVM()&&Protocol.Offline(false)&&
                Path.GetDirectoryName(dir)==Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles)
                &&System.Text.RegularExpressions.Regex.IsMatch(Path.GetFileName(dir),"^RH-T12-[a-f0-9]{8}$"));
        }
        var info=new StartInfo{size=Marshal.SizeOf(typeof(StartInfo))};
        Child child=new Child();
        IntPtr level=IntPtr.Zero,token=IntPtr.Zero;
        try{
            Native(SaferCreateLevel(1,0x20000,1,out level,IntPtr.Zero));
            Native(SaferComputeTokenFromLevel(level,IntPtr.Zero,out token,0,IntPtr.Zero));
            Protocol.Require(token!=IntPtr.Zero);
            using(var id=new WindowsIdentity(token)){
                Protocol.Require(!new WindowsPrincipal(id).IsInRole(WindowsBuiltInRole.Administrator));
                Protocol.Require(id.User.Value==WindowsIdentity.GetCurrent().User.Value);
            }
            var command=new StringBuilder("\""+path+"\" "+(localCheck?"--assert-limited":drop?"--drop-after-tcp":status?"--status":scenario=="hold"?"--hold":scenario=="apps"?"--apps":"--offline-tcp-proof"));
            Native(CreateProcessAsUser(token,path,command,IntPtr.Zero,IntPtr.Zero,false,0,IntPtr.Zero,dir,ref info,out child));
            Protocol.Require(WaitForSingleObject(child.process,55000)==0);
            int code;Native(GetExitCodeProcess(child.process,out code));return code;
        }finally{
            if(child.thread!=IntPtr.Zero)CloseHandle(child.thread);
            if(child.process!=IntPtr.Zero)CloseHandle(child.process);
            if(token!=IntPtr.Zero)CloseHandle(token);
            if(level!=IntPtr.Zero)SaferCloseLevel(level);
        }
    }
    static int Main(string[] args){
        try{
            if(args.Length==0&&!Environment.UserInteractive){ServiceBase.Run(new Broker());return 0;}
            if(args.Length==2&&args[0]=="--path-client")return PathClient(args[1]);
            if(args.Length==1){
                if(args[0]=="--limited-hold")return Limited(false,false,false,"hold");
                if(args[0]=="--limited-apps")return Limited(false,false,false,"apps");
                if(args[0]=="--hold")return Probe(true,false,"hold");
                if(args[0]=="--apps")return Probe(true,false,"apps");
                if(args[0]=="--limited-drop")return Limited(false,true);
                if(args[0]=="--limited-status")return Limited(false,false,true);
                if(args[0]=="--drop-after-tcp")return Probe(true,true);
                if(args[0]=="--limited-proof")return Limited(false);
                if(args[0]=="--check-limited")return Limited(true);
                if(args[0]=="--assert-limited"){
                    Protocol.Require(!new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator));
                    Console.WriteLine("NON_ADMIN_CHECK_OK");return 0;
                }
                if(args[0]=="--self-test"){Check();return 0;}
                if(args[0]=="--show-policy"){Console.Write(Protocol.Policy(23000));return 0;}
                if(args[0]=="--status")return Probe(false);
                if(args[0]=="--offline-tcp-proof")return Probe(true);
            }
        }catch(Exception e){Console.Error.WriteLine("LAB_UNAVAILABLE "+e.GetType().Name+" "+e.HResult+" "+e.Message+" "+e.StackTrace);}
        return 2;
    }
 }
}
