using System;
using System.IO;
using System.IO.Compression;
using System.Diagnostics;
using System.Reflection;
using System.Security.Cryptography;
using System.Threading;
using System.Windows.Forms;
using System.Collections.Generic;
using System.Web.Script.Serialization;
using System.Text.RegularExpressions;

namespace RelayHarbor.Updates {
internal static class Installer {
    internal static string Extract(Update item,string archive,string versions){
        string name="RelayHarbor-"+item.Version;
        string dest=Path.Combine(versions,name);
        Directory.CreateDirectory(versions);
        if(Directory.Exists(dest)||File.Exists(dest))throw new IOException("Version already installed");
        string stage=Path.Combine(versions,"stage-"+Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(stage);
        try{
            using(var input=File.OpenRead(archive)){
                Update.Verify(input,File.ReadAllBytes(archive+".sig"),null);
                using(var zip=new ZipArchive(input,ZipArchiveMode.Read)){
                    long total=0;
                    if(zip.Entries.Count>4096)throw new InvalidDataException();
                    foreach(var entry in zip.Entries){
                        if(!entry.FullName.StartsWith(name+"/",StringComparison.Ordinal))throw new InvalidDataException();
                        string rel=entry.FullName.Substring(name.Length+1);
                        foreach(string part in rel.Split('/')){
                            if(part.Length==0||part=="."||part==".."||part.EndsWith(".")||part.EndsWith(" ")||
                               part.IndexOfAny(Path.GetInvalidFileNameChars())>=0)throw new InvalidDataException();
                        }
                        string path=Path.GetFullPath(Path.Combine(stage,rel));
                        if(!path.StartsWith(stage+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase)||
                           entry.Length>Update.MaxSize||(total+=entry.Length)>512L*1024*1024)throw new InvalidDataException();
                        Directory.CreateDirectory(Path.GetDirectoryName(path));
                        using(var stream=entry.Open())
                        using(var file=new FileStream(path,FileMode.CreateNew,FileAccess.Write,FileShare.None)){
                            byte[] block=new byte[65536];
                            int count;
                            while((count=stream.Read(block,0,block.Length))>0){
                                if(file.Length+count>entry.Length)throw new InvalidDataException();
                                file.Write(block,0,count);
                            }
                            if(file.Length!=entry.Length)throw new InvalidDataException();
                        }
                    }
                }
            }
            foreach(string file in new[]{"RelayHarbor.exe","Updater.exe","runtime\\python.exe","standalone.py","RelayHarbor.Tun.exe"})
                if(!File.Exists(Path.Combine(stage,file)))throw new InvalidDataException();
            var info=new JavaScriptSerializer().Deserialize<Dictionary<string,object>>(File.ReadAllText(Path.Combine(stage,"package.json")));
            if((string)info["version"]!=item.Version||(string)info["edition"]!="windows-standalone"||
                FileVersionInfo.GetVersionInfo(Path.Combine(stage,"RelayHarbor.exe")).ProductVersion!=item.Version)
                throw new InvalidDataException();
            Directory.Move(stage,dest);
            return dest;
        }finally{
            if(Directory.Exists(stage))Directory.Delete(stage,true);
        }
    }

    internal static Process Launch(string dir,string args){
        return Process.Start(new ProcessStartInfo(Path.Combine(dir,"RelayHarbor.exe"),args){
            UseShellExecute=false,WorkingDirectory=dir});
    }
    internal static bool Healthy(string dir,int timeout){
        string id=Guid.NewGuid().ToString("N");
        using(var ready=new EventWaitHandle(false,EventResetMode.ManualReset,@"Local\RelayHarbor.Update."+id))
        using(var child=Launch(dir,"--updated "+id)){
            var clock=Stopwatch.StartNew();
            while(!child.HasExited&&clock.ElapsedMilliseconds<timeout){
                if(ready.WaitOne(150))return !child.WaitForExit(1800);
            }
            // Only the new instance is in startup mode. It cannot connect until
            // the backend acknowledges its version and the first state read.
            if(!child.HasExited){child.Kill();child.WaitForExit(5000);}
            return false;
        }
    }

    internal static void Shortcut(string desktop,string old,string next){
        dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
        string oldExe=Path.Combine(old,"RelayHarbor.exe");
        string target=Path.Combine(next,"RelayHarbor.exe");
        string version=FileVersionInfo.GetVersionInfo(target).ProductVersion;
        string path=Path.Combine(desktop,"RelayHarbor "+version+".lnk");
        string previous=null;
        foreach(string link in Directory.GetFiles(desktop,"RelayHarbor*.lnk")){
            dynamic existing=shell.CreateShortcut(link);
            if(String.Equals((string)existing.TargetPath,oldExe,StringComparison.OrdinalIgnoreCase)&&
               String.IsNullOrEmpty((string)existing.Arguments)){
                previous=link;break;
            }
        }
        if(File.Exists(path)&&path!=previous)throw new IOException("Shortcut exists");
        dynamic shortcut=shell.CreateShortcut(path);
        shortcut.TargetPath=target;
        shortcut.WorkingDirectory=next;
        shortcut.IconLocation=target+",0";
        shortcut.Description="RelayHarbor "+version;
        shortcut.Save();
        if(!String.Equals((string)shell.CreateShortcut(path).TargetPath,target,StringComparison.OrdinalIgnoreCase))
            throw new IOException("Shortcut failed");
        if(previous!=null&&previous!=path)File.Delete(previous);
    }
    // Remove only files from a prior managed installation that still match
    // the installation inventory. Never recurse into arbitrary user directories.
    internal static string Inventory(string dir){
        var entries=new SortedDictionary<string,string>(StringComparer.Ordinal);
        foreach(string path in Directory.GetFiles(dir,"*",SearchOption.AllDirectories))
            using(var input=File.OpenRead(path))using(var sha=SHA256.Create())
                entries.Add(path.Substring(dir.Length+1),Convert.ToBase64String(sha.ComputeHash(input)));
        return new JavaScriptSerializer().Serialize(entries);
    }
    static void Prune(string versions,string previous,string old,string next){
        if(previous==null||!Regex.IsMatch(previous,@"\ARelayHarbor-\d+\.\d+(\.\d+)?\z"))return;
        string dir=Path.Combine(versions,previous);
        if(String.Equals(dir,old,StringComparison.OrdinalIgnoreCase)||String.Equals(dir,next,StringComparison.OrdinalIgnoreCase))return;
        string index=Path.Combine(versions,previous+".inventory");
        if(!File.Exists(index)||!Directory.Exists(dir))return;
        var stack=new Stack<string>();
        stack.Push(dir);
        while(stack.Count!=0){
            string current=stack.Pop();
            if((File.GetAttributes(current)&FileAttributes.ReparsePoint)!=0)return;
            foreach(string sub in Directory.GetDirectories(current))stack.Push(sub);
        }
        if(File.ReadAllText(index)!=Inventory(dir))return;
        Directory.Delete(dir,true);
        File.Delete(index);
    }
    internal static void Remember(string versions,string old,string next){
        string record=Path.Combine(versions,"current.json"),previous=null;
        if(File.Exists(record)){
            var prior=new JavaScriptSerializer().Deserialize<Dictionary<string,string>>(File.ReadAllText(record));
            if(prior["current"]==old)previous=prior["previous"];
        }
        string parent=Path.GetDirectoryName(old);
        Update.Atomic(record,new JavaScriptSerializer().Serialize(new {
            current=next, previous=parent==versions?Path.GetFileName(old):null, rollback=old
        }));
        Prune(versions,previous,old,next);
    }
    internal static string Apply(Update item,string archive,string versions,string old,Func<string,int,bool> health){
        string next=null;
        try{
            next=Extract(item,archive,versions);
            Update.Atomic(next+".inventory",Inventory(next));
            if(!health(next,45000))throw new InvalidDataException();
            return next;
        }catch{
            try{
                if(next!=null)Directory.Move(next,next+".failed-"+Guid.NewGuid().ToString("N"));
            }catch{}
            Launch(old,"");
            return null;
        }
    }
    [STAThread] public static int Main(string[] args){
        int pid;
        if(args.Length!=2||!Int32.TryParse(args[0],out pid)||pid<=0||Update.Parse(args[1])==null)return 2;
        string old=AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
        string current=FileVersionInfo.GetVersionInfo(Path.Combine(old,"RelayHarbor.exe")).ProductVersion;
        if(Update.Parse(current)==null||Update.Parse(args[1])<=Update.Parse(current))return 2;
        var item=new Update{Version=args[1]};
        string versions=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"Programs","RelayHarbor","versions");
        using(var guard=new Mutex(false,@"Local\RelayHarbor.InstallUpdate")){
            if(!guard.WaitOne(0))return 2;
            try{
                try{using(var parent=Process.GetProcessById(pid)){
                    if(!parent.WaitForExit(30000))return 3;
                }}catch(ArgumentException){}
                string next=Apply(item,item.Archive,versions,old,Healthy);
                if(next==null){
                    MessageBox.Show("签名验证、解压或启动失败，已重新打开原版本。","RelayHarbor");
                    return 1;
                }
                try{
                    Shortcut(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),old,next);
                    Remember(versions,old,next);
                }catch{
                    MessageBox.Show("新版已启动，请检查桌面快捷方式。新版目录为 "+next,"RelayHarbor");
                }
                try{File.Delete(item.Archive);File.Delete(item.Archive+".sig");}catch{}
                return 0;
            }finally{guard.ReleaseMutex();}
        }
    }
}
}
