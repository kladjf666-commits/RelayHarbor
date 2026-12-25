using System;
using System.IO;
using System.Net;
using System.Text;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;
using System.Security.Cryptography;
using System.Threading;

namespace RelayHarbor.Updates {
internal sealed class Asset {
    public string name {get;set;}
    public long size {get;set;}
    public string digest {get;set;}
    public string state {get;set;}
}
internal sealed class Release {
    public string tag_name {get;set;}
    public bool draft {get;set;}
    public bool prerelease {get;set;}
    public string body {get;set;}
    public Asset[] assets {get;set;}
}
internal sealed class Update {
    internal const string Repo="kladjf666-commits/RelayHarbor";
    internal const string Feed="https://api.github.com/repos/"+Repo+"/releases?per_page=100";
    internal const long MaxSize=256L*1024*1024;
    internal string Version,Notes,Digest;
    internal long Size;
    internal bool Signed;
    internal string FileName {get{return "RelayHarbor-"+Version+"-Windows-x64.zip";}}
    internal string Link {get{return "https://github.com/"+Repo+"/releases/tag/windows-"+Version;}}
    internal string Url {get{return "https://github.com/"+Repo+"/releases/download/windows-"+Version+"/"+FileName;}}
    internal static string Root {get{return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"RelayHarbor","updates");}}
    internal string Archive {get{return Path.Combine(Root,"downloads",FileName);}}
    internal static Version Parse(string text){
        Version value;
        if(text==null||!Regex.IsMatch(text,@"\A(?:0|[1-9][0-9]{0,7})(?:\.(?:0|[1-9][0-9]{0,7})){1,2}\z")||
           !System.Version.TryParse(text,out value))return null;
        return new Version(value.Major,value.Minor,Math.Max(0,value.Build));
    }
    internal static Update Latest(string json,string current,bool preview){
        var best=Parse(current);
        if(best==null)throw new InvalidDataException();
        var releases=new JavaScriptSerializer{MaxJsonLength=4194304,RecursionLimit=30}.Deserialize<Release[]>(json);
        Update result=null;
        foreach(var r in releases){
            if(r==null||r.draft||(!preview&&r.prerelease)||r.tag_name==null||
               !r.tag_name.StartsWith("windows-",StringComparison.Ordinal)||r.assets==null)continue;
            string v=r.tag_name.Substring(8);
            var version=Parse(v);
            if(version==null||version<=best)continue;
            var candidate=new Update{Version=v};
            foreach(var a in r.assets){
                if(a==null||a.state!="uploaded")continue;
                if(a.name==candidate.FileName&&a.size>0&&a.size<=MaxSize){
                    candidate.Size=a.size;
                    if(Regex.IsMatch(a.digest??"",@"\Asha256:[a-f0-9]{64}\z"))candidate.Digest=a.digest.Substring(7);
                }
                if(a.name==candidate.FileName+".sig"&&a.size==384)candidate.Signed=true;
            }
            if(candidate.Size==0)continue;
            string notes=(r.body??"").Trim();
            candidate.Notes=notes.Substring(0,Math.Min(notes.Length,3500));
            best=version;
            result=candidate;
        }
        return result;
    }
    internal static void Verify(Stream stream,byte[] signature,string digest){
        if(signature.Length!=384||stream.Length>MaxSize)throw new InvalidDataException();
        using(var input=typeof(Update).Assembly.GetManifestResourceStream("update-public.xml"))
        using(var text=new StreamReader(input))
        using(var key=new RSACryptoServiceProvider(new CspParameters(24){Flags=CspProviderFlags.CreateEphemeralKey}))
        using(var hash=SHA256.Create()){
            key.FromXmlString(text.ReadToEnd());
            byte[] actual=hash.ComputeHash(stream);
            if((digest!=null&&BitConverter.ToString(actual).Replace("-","").ToLowerInvariant()!=digest)||
                !key.VerifyHash(actual,CryptoConfig.MapNameToOID("SHA256"),signature))
                throw new CryptographicException("更新包未通过签名校验。");
            stream.Position=0;
        }
    }
    internal static void Atomic(string path,string content){
        Directory.CreateDirectory(Path.GetDirectoryName(path));
        string temp=path+"."+Guid.NewGuid().ToString("N");
        try{
            File.WriteAllText(temp,content);
            if(File.Exists(path))File.Replace(temp,path,null);else File.Move(temp,path);
        }finally{if(File.Exists(temp))File.Delete(temp);}
    }
}

// Each transfer uses exactly one route. Never fall back to a direct connection
// when the loopback proxy is unavailable.
internal sealed class Transfer {
    readonly int port;
    volatile bool cancelled;
    volatile HttpWebRequest active;
    internal Transfer(int port){if(port<0||port>65535)throw new ArgumentException();this.port=port;}
    internal void Cancel(){
        cancelled=true;
        var request=active;
        if(request!=null)ThreadPool.QueueUserWorkItem(delegate{try{request.Abort();}catch{}});
    }
    void EnsureActive(){if(cancelled)throw new OperationCanceledException();}
    internal static bool Trusted(Uri url){
        if(!url.IsAbsoluteUri||url.Scheme!="https"||!url.IsDefaultPort||url.UserInfo.Length!=0)return false;
        switch(url.IdnHost){
            case "api.github.com":case "github.com":case "release-assets.githubusercontent.com":
            case "objects.githubusercontent.com":case "github-releases.githubusercontent.com":return true;
            default:return false;
        }
    }
    internal HttpWebRequest Request(Uri url,long offset,bool large){
        if(!Trusted(url))throw new InvalidDataException();
        // csc targets .NET Framework 4.0 compatibility defaults on some machines.
        ServicePointManager.SecurityProtocol=SecurityProtocolType.Tls12;
        var request=(HttpWebRequest)WebRequest.Create(url);
        request.Proxy=port==0?null:new WebProxy("http://127.0.0.1:"+port,false);
        request.AllowAutoRedirect=false;
        request.KeepAlive=false;
        request.UserAgent="RelayHarbor-Windows";
        request.Timeout=large?30000:12000;
        request.ReadWriteTimeout=large?30000:12000;
        if(offset>0)request.AddRange(offset);
        return request;
    }
    HttpWebResponse Open(string url,long offset,bool large){
        var uri=new Uri(url);
        for(int n=0;n<5;n++){
            active=Request(uri,offset,large);
            EnsureActive();
            HttpWebResponse response;
            try{response=(HttpWebResponse)active.GetResponse();}
            catch(WebException e){if(e.Response!=null)e.Response.Dispose();throw;}
            int status=(int)response.StatusCode;
            if(status==200||status==206)return response;
            using(response){
                string next=response.Headers["Location"];
                if(status<300||status>399||String.IsNullOrEmpty(next))throw new InvalidDataException();
                uri=new Uri(uri,next);
            }
        }
        throw new InvalidDataException();
    }
    byte[] Small(string url,int limit){
        using(var response=Open(url,0,false))
        using(var input=response.GetResponseStream())
        using(var buffer=new MemoryStream()){
            if(response.StatusCode!=HttpStatusCode.OK||response.ContentLength>limit)throw new InvalidDataException();
            var block=new byte[16384];
            int n;
            while((n=input.Read(block,0,block.Length))>0){
                EnsureActive();
                if(buffer.Length+n>limit)throw new InvalidDataException();
                buffer.Write(block,0,n);
            }
            return buffer.ToArray();
        }
    }
    internal Update Check(string version,bool preview){
        return Update.Latest(Encoding.UTF8.GetString(Small(Update.Feed,4194304)),version,preview);
    }
    internal static bool Append(int status,string range,long offset,long total){
        if(status==200)return false;
        if(status!=206||offset<=0||range!="bytes "+offset+"-"+(total-1)+"/"+total)throw new InvalidDataException();
        return true;
    }
    internal void Download(Update item,Action<int> progress){
        if(!item.Signed)throw new InvalidDataException();
        byte[] signature=Small(item.Url+".sig",384);
        if(signature.Length!=384)throw new InvalidDataException();
        string file=item.Archive,part=file+".part";
        Directory.CreateDirectory(Path.GetDirectoryName(file));
        long offset=File.Exists(part)?new FileInfo(part).Length:0;
        if(offset>=item.Size)offset=0;
        using(var response=Open(item.Url,offset,true)){
            bool append=Append((int)response.StatusCode,response.Headers["Content-Range"],offset,item.Size);
            if(!append)offset=0;
            if(response.ContentLength>=0&&response.ContentLength!=item.Size-offset)throw new InvalidDataException();
            using(var input=response.GetResponseStream())
            using(var output=new FileStream(part,append?FileMode.Append:FileMode.Create,FileAccess.Write,FileShare.None)){
                if(output.Length!=offset)throw new InvalidDataException();
                byte[] bytes=new byte[65536];
                int count,percent=-1;
                while((count=input.Read(bytes,0,bytes.Length))>0){
                    EnsureActive();
                    if(output.Length+count>item.Size)throw new InvalidDataException();
                    output.Write(bytes,0,count);
                    int now=(int)(output.Length*100/item.Size);
                    if(now!=percent)progress(percent=now);
                }
                if(output.Length!=item.Size)throw new EndOfStreamException();
            }
        }
        EnsureActive();
        try{using(var stream=File.OpenRead(part))Update.Verify(stream,signature,item.Digest);}
        catch(CryptographicException){File.Delete(part);throw;}
        if(File.Exists(file))File.Replace(part,file,null);else File.Move(part,file);
        File.WriteAllBytes(file+".sig",signature);
    }
}
}
