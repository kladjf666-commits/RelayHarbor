using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.IO.Pipes;
using System.Security.Principal;
using System.Threading;
using RelayHarbor.TunLab;

class TestTransport {
    // An ephemeral ordinary loopback peer for the non-TUN transport regression.
    static int Loopback(){
        var hits=new Broker.Hits{id=Guid.NewGuid().ToString("N")};
        var sink=new TcpListener(IPAddress.Loopback,0);
        using(var end=new ManualResetEvent(false))
        using(var broker=new Broker()){
            sink.Start(8);
            var threads=new System.Collections.Generic.List<Thread>();
            Console.WriteLine(((IPEndPoint)sink.LocalEndpoint).Port+" "+hits.id);
            new Thread(new ThreadStart(delegate{Console.ReadLine();end.Set();})){IsBackground=true}.Start();
            var watch=System.Diagnostics.Stopwatch.StartNew();
            while(!end.WaitOne(15)&&watch.ElapsedMilliseconds<18000){
                if(!sink.Pending())continue;
                var peer=sink.AcceptTcpClient();
                var t=new Thread(new ThreadStart(delegate{broker.Sink(peer,hits,end);})){IsBackground=true};
                t.Start();threads.Add(t);
            }
            sink.Stop();end.Set();
            foreach(var t in threads)t.Join(2500);
            Console.WriteLine("sink tcp4={0} tcp6={1} udp={2} dns={3} unexpected={4}",hits.v4,hits.v6,hits.udp,hits.dns,hits.unexpected);
            return hits.v4==1&&hits.v6==1&&hits.udp==1&&hits.dns==1&&hits.unexpected==0?0:1;
        }
    }
    static int Main(string[] args){
        if(args.Length==1&&args[0]=="--loopback-sink")return Loopback();
        for(int i=0;i<10;i++){
            string name="RH.TestOnly."+Guid.NewGuid().ToString("N");
            Exception clientError=null;
            using(var stop=new ManualResetEvent(false))
            using(var server=new NamedPipeServerStream(name,PipeDirection.InOut,1,PipeTransmissionMode.Message,PipeOptions.Asynchronous,256,256)){
                var t=new Thread(new ThreadStart(delegate{
                    try{
                        using(var client=new NamedPipeClientStream(".",name,PipeAccessRights.ReadWrite,PipeOptions.Asynchronous,TokenImpersonationLevel.Identification,HandleInheritability.None)){
                            client.Connect(2200);
                            client.ReadMode=PipeTransmissionMode.Message;
                            Protocol.Send(client,Protocol.Probe);
                            Protocol.Require(Protocol.Receive(client,2500)=="READY");
                            Protocol.Send(client,"DONE3");
                            Protocol.Require(Protocol.Receive(client,2500)=="PASS3");
                        }
                    }catch(Exception e){clientError=e;stop.Set();}
                })){IsBackground=true};
                t.Start();
                try{
                    Protocol.Require(Protocol.Accept(server,stop));
                    string command=Protocol.Receive(server,2500);
                    string sid=null;
                    server.RunAsClient(delegate{using(var id=WindowsIdentity.GetCurrent(true))sid=id.User.Value;});
                    int session=System.Diagnostics.Process.GetCurrentProcess().SessionId;
                    Protocol.Require(Protocol.Allowed(command,WindowsIdentity.GetCurrent().User.Value,sid,session,session));
                    Protocol.Send(server,"READY");
                    Protocol.Require(Protocol.Receive(server,2500)=="DONE3");
                    Protocol.Send(server,"PASS3");
                    Protocol.Require(t.Join(3200));
                    if(clientError!=null)throw clientError;
                }catch(Exception e){Console.WriteLine(e);return 1;}
            }
        }
        Console.WriteLine("10/10 pipe handshakes, caller SID readback, request/ack OK");
        return 0;
    }
}
