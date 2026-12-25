using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Security.Cryptography;
using RelayHarbor.Updates;

internal static class UpdateChecks {
    static void Check(bool ok,string reason){if(!ok)throw new Exception(reason);}
    static Release Fixture(string version,bool preview=false,bool draft=false){
        var u=new Update{Version=version};
        return new Release{tag_name="windows-"+version,prerelease=preview,draft=draft,assets=new[]{
            new Asset{name=u.FileName,size=200,state="uploaded"},
            new Asset{name=u.FileName+".sig",size=384,state="uploaded"}}};
    }
    static void Feed(){
        var other=Fixture("98.0");other.tag_name="android-98.0";
        var noZip=Fixture("88.0");noZip.assets[0].name="Untrusted.exe";
        string json=new JavaScriptSerializer().Serialize(new[]{other,noZip,Fixture("1.2"),Fixture("1.10"),
            Fixture("1.9"),Fixture("9.0",false,true),Fixture("2.0",true),Fixture("1.3.5"),
            Fixture("..\\bad"),Fixture("2.3/../evil")});
        var next=Update.Latest(json,"1.2",false);
        Check(next.Version=="1.10"&&next.Signed&&next.Url.EndsWith("windows-1.10/RelayHarbor-1.10-Windows-x64.zip"),"version order");
        Check(Update.Latest(json,"1.10.0",false)==null,"no downgrade");
        Check(Update.Latest(json,"1.2",true).Version=="2.0","preview opt-in");
        Check(Update.Parse("1.2")==Update.Parse("1.2.0"),"equivalent version");
        Check(!Transfer.Trusted(new Uri("http://github.com/a"))&&!Transfer.Trusted(new Uri("https://github.com.example.org/"))&&
              !Transfer.Trusted(new Uri("https://github.com@localhost/"))&&Transfer.Trusted(new Uri("https://release-assets.githubusercontent.com/file")),"asset allowlist");
        Check(Transfer.Append(206,"bytes 100-199/200",100,200)&&!Transfer.Append(200,null,100,200),"range");
        try{Transfer.Append(206,"bytes 101-199/200",100,200);throw new Exception("bad range accepted");}catch(InvalidDataException){}
        Console.WriteLine("Feed, platform, versions, preview, redirect, range OK");
    }
    static void Routes(){
        var address=new Uri(Update.Feed);
        var direct=new Transfer(0).Request(address,0,false);
        Check(direct.Proxy==null&&!direct.AllowAutoRedirect,"direct");
        var local=new TcpListener(IPAddress.Loopback,0);
        local.Start();
        try{
            var task=new Transfer(((IPEndPoint)local.LocalEndpoint).Port);
            var request=task.Request(address,1234,true);
            Check(request.Headers["Range"]=="bytes=1234-","resume header");
            var worker=new Thread(new ThreadStart(delegate{
                try{task.Check("1.2",false);}catch(WebException){}
            })){IsBackground=true};
            worker.Start();
            Check(local.Server.Poll(5000000,SelectMode.SelectRead),"proxy request");
            using(var c=local.AcceptTcpClient()){
                c.ReceiveTimeout=4000;
                var stream=c.GetStream();
                var line=new StreamReader(stream).ReadLine();
                Check(line.StartsWith("CONNECT api.github.com:443 "),"proxy target");
                byte[] denied=Encoding.ASCII.GetBytes("HTTP/1.1 403 Forbidden\r\nConnection: close\r\nContent-Length: 0\r\n\r\n");
                stream.Write(denied,0,denied.Length);
            }
            Check(worker.Join(4000),"proxy failure");
        }finally{local.Stop();}
        Console.WriteLine("Direct settings, local proxy CONNECT, no direct retry OK");
    }
    [STAThread] static int Main(string[] args){
        try{
            if(args.Length==0){File.WriteAllText("rollback-ok","restored");return 0;}
            if(args[0]=="--updated"){
                if(File.Exists("fail-start"))return 3;
                using(var ready=EventWaitHandle.OpenExisting(@"Local\RelayHarbor.Update."+args[1]))ready.Set();
                Thread.Sleep(2100);return 0;
            }
            Feed();
            Routes();
            if(args.Length==1&&args[0]=="--public"){
                var result=new Transfer(0).Check("0.0",false);
                Console.WriteLine("Public Windows release "+result.Version);return 0;
            }
            string zip=args[0],root=args[1],version=args[2];
            var signature=File.ReadAllBytes(zip+".sig");
            var bytes=File.ReadAllBytes(zip);
            bytes[20]^=1;
            try{Update.Verify(new MemoryStream(bytes),signature,null);throw new Exception("accepted tamper");}catch(CryptographicException){}
            var item=new Update{Version=version};
            string dest=Installer.Extract(item,zip,root);
            Check(File.Exists(Path.Combine(dest,"RelayHarbor.exe")),"staged");
            try{Installer.Extract(new Update{Version="76.38"},zip,root);throw new Exception("accepted renamed ZIP");}catch(InvalidDataException){}
            string desktop=Directory.CreateDirectory(Path.Combine(root,"desktop")).FullName;
            Installer.Shortcut(desktop,root,dest);
            Check(File.Exists(Path.Combine(desktop,"RelayHarbor "+version+".lnk")),"shortcut");
            Console.WriteLine("Tampered archive rejected, signed stage, version binding, shortcut OK");
            string old=Directory.CreateDirectory(Path.Combine(root,"old")).FullName;
            File.Copy(typeof(UpdateChecks).Assembly.Location,Path.Combine(old,"RelayHarbor.exe"));
            Check(Installer.Healthy(old,4000),"child handshake");
            File.WriteAllText(Path.Combine(old,"fail-start"),"");
            bool tried=false;
            string failed=Installer.Apply(item,zip,Path.Combine(root,"trial"),old,delegate(string dir,int timeout){
                tried=true;
                return Installer.Healthy(old,4000);
            });
            Check(failed==null&&tried,"failed startup");
            Check(SpinWait.SpinUntil(()=>File.Exists(Path.Combine(old,"rollback-ok")),3000),"rollback process");
            Check(!Directory.Exists(Path.Combine(root,"trial","RelayHarbor-"+version)),"failed install out of way");
            Console.WriteLine("Health handshake, failed startup and rollback executable OK");
            return 0;
        }catch(Exception e){Console.Error.WriteLine(e);return 1;}
    }
}
