using System;
using System.Collections.Generic;
using System.IO;
using System.Diagnostics;
using System.Xml;
using System.Web.Script.Serialization;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;
using System.Text;
using Microsoft.Win32;

namespace RelayHarbor.V2 {
 public sealed class AppEntry {
    public string Name {get;set;}
    public string Exe {get;set;}
    public string Folder {get;set;}
    public string Source {get;set;}
    public bool Selectable {get{return !String.IsNullOrEmpty(Exe);}}
    public string Detail {get{return Exe??Folder??"Windows 未提供入口路径，请手动选择 EXE。";}}
    internal string aliases="";
    public string Label {
        get {
            if(!Selectable)return Name+"  ·  需选择 EXE";
            string file=Path.GetFileName(Exe);
            return String.Equals(Name,file,StringComparison.OrdinalIgnoreCase) ? Name : Name+"  ·  "+file;
        }
    }
    public static string Key(string input){
        var chars=new StringBuilder();
        foreach(char c in input??"") if(Char.IsLetterOrDigit(c))chars.Append(Char.ToLowerInvariant(c));
        return chars.ToString();
    }
    public int Score(string input){
        string query=Key(input);
        if(query.Length==0)return String.IsNullOrWhiteSpace(input)?0:-1;
        string name=Key(Name), file=Key(Path.GetFileNameWithoutExtension(Exe??""));
        if(name==query || file==query || (file.Length>0 && file+"exe"==query))return 100;
        if(name.StartsWith(query,StringComparison.Ordinal) || file.StartsWith(query,StringComparison.Ordinal))return 90;
        string alias="";
        switch(Path.GetFileName(Exe??"").ToLowerInvariant()){
            case "firefox.exe":alias="火狐浏览器";break;
            case "chrome.exe":alias="谷歌浏览器";break;
            case "msedge.exe":alias="微软浏览器";break;
        }
        if(name.Contains(query)||file.Contains(query)||alias.Contains(query))return 80;
        if(Key(aliases).Contains(query))return 70;
        if(Key(Exe??Folder).Contains(query))return 55;
        if(query.Length>=3){
            foreach(var candidate in new[]{name,file}){
                int pos=0;
                foreach(char c in candidate)if(c==query[pos] && ++pos==query.Length)return 35;
            }
        }
        return -1;
    }
    public bool Matches(string query){return Score(query)>=0;}
 }

 // Only the first IShellLinkW method is needed. Never call Resolve or invoke a shortcut.
 [ComImport, Guid("000214F9-0000-0000-C000-000000000046"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
 interface ILocalShortcut {
    [PreserveSig] int GetPath([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder text,
                              int capacity, IntPtr ignored, uint flags);
 }

 public sealed class AppCatalog {
    readonly Dictionary<string,AppEntry> items=new Dictionary<string,AppEntry>(StringComparer.OrdinalIgnoreCase);
    static bool Local(string path){
        if(String.IsNullOrEmpty(path) || path.Length<3 || path[1]!=':' || path[2]!='\\' ||
           !Char.IsLetter(path[0]))return false;
        return new DriveInfo(path.Substring(0,3)).DriveType==DriveType.Fixed;
    }
    public void Include(string target,string title,string source="本机应用"){
        try {
            if(String.IsNullOrEmpty(target))return;
            string path=Environment.ExpandEnvironmentVariables(target.Trim().Trim('"')).Replace('/','\\');
            if(!Local(path) || !path.EndsWith(".exe",StringComparison.OrdinalIgnoreCase)
               || path.IndexOfAny(new[]{',','?','*','"','\r','\n'})>=0)return;
            path=Path.GetFullPath(path);
            string file=Path.GetFileName(path);
            AppEntry known;
            if(items.TryGetValue(path,out known)){
                if(!String.IsNullOrWhiteSpace(title))known.aliases+=" "+title;
                return;
            }
            if(!File.Exists(path) ||
               (File.GetAttributes(path)&(FileAttributes.ReparsePoint|FileAttributes.Offline))!=0)return;
            items.Add(path,new AppEntry{Name=String.IsNullOrWhiteSpace(title)?file:title,Exe=path,Source=source});
        }catch(Exception){ /* Skip invalid or unavailable entries independently. */ }
    }
    void Registered(RegistryHive hive,RegistryView view){
        try{
            using(var root=RegistryKey.OpenBaseKey(hive,view))
            using(var paths=root.OpenSubKey(@"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths")){
                if(paths==null)return;
                foreach(string name in paths.GetSubKeyNames()){
                    if(!name.EndsWith(".exe",StringComparison.OrdinalIgnoreCase))continue;
                    try{
                        using(var key=paths.OpenSubKey(name)){
                            if(key!=null)Include(key.GetValue(null) as string,null);
                        }
                    }catch(Exception){}
                }
            }
        }catch(Exception){}
    }
    static string Shortcut(string file){
        object obj=Activator.CreateInstance(Type.GetTypeFromCLSID(new Guid("00021401-0000-0000-C000-000000000046")));
        try {
            ((IPersistFile)obj).Load(file,0);
            var text=new StringBuilder(32768);
            return ((ILocalShortcut)obj).GetPath(text,text.Capacity,IntPtr.Zero,4)==0?text.ToString():null;
        }finally{Marshal.FinalReleaseComObject(obj);}
    }
    void Menu(string folder,int depth){
        try{
            if(depth>6 || !Local(folder) || !Directory.Exists(folder) ||
               (File.GetAttributes(folder)&(FileAttributes.ReparsePoint|FileAttributes.Offline))!=0)return;
            foreach(string path in Directory.EnumerateFiles(folder,"*.lnk")){
                try{
                    if((File.GetAttributes(path)&(FileAttributes.ReparsePoint|FileAttributes.Offline))==0)
                        Include(Shortcut(path),Path.GetFileNameWithoutExtension(path));
                }catch(Exception){}
            }
            foreach(string child in Directory.EnumerateDirectories(folder)) Menu(child,depth+1);
        }catch(Exception){}
    }
    internal void Packaged(string name,string id,string root){
        if(String.IsNullOrWhiteSpace(name)||String.IsNullOrEmpty(id))return;
        int split=id.LastIndexOf('!');
        if(split<1)return;
        string folder=null;
        try{
            if(!Local(root)){
                items["app:"+id]=new AppEntry{Name=name,Source="Windows 应用"};
                return;
            }
            if(Directory.Exists(root))folder=root;
            string dir=Path.GetFullPath(root).TrimEnd('\\')+"\\";
            var config=new XmlReaderSettings{DtdProcessing=DtdProcessing.Prohibit,XmlResolver=null,MaxCharactersInDocument=4194304};
            using(var data=XmlReader.Create(Path.Combine(dir,"AppxManifest.xml"),config)){
                while(data.Read()){
                    if(data.NodeType!=XmlNodeType.Element || data.LocalName!="Application" ||
                       data.GetAttribute("Id")!=id.Substring(split+1))continue;
                    string exe=data.GetAttribute("Executable");
                    if(String.IsNullOrEmpty(exe) || Path.IsPathRooted(exe) || exe.Contains("%"))break;
                    string path=Path.GetFullPath(Path.Combine(dir,exe));
                    if(!path.StartsWith(dir,StringComparison.OrdinalIgnoreCase))break;
                    Include(path,name,"Windows 应用");
                    if(items.ContainsKey(path))return;
                    break;
                }
            }
        }catch(Exception){}
        items["app:"+id]=new AppEntry{Name=name,Folder=folder,Source="Windows 应用"};
    }
    void WindowsApps(){
        dynamic shell=null, folder=null, apps=null;
        try{
            shell=Activator.CreateInstance(Type.GetTypeFromProgID("Shell.Application"));
            folder=shell.NameSpace("shell:AppsFolder");
            apps=folder.Items();
            int count=apps.Count;
            for(int i=0;i<count;i++){
                dynamic item=null;
                try{
                    item=apps.Item(i);
                    string name=item.Name;
                    if(String.IsNullOrEmpty(name))continue;
                    string id=item.Path;
                    if(String.IsNullOrEmpty(id))continue;
                    if(id.IndexOf('!')>=0){
                        string dir=item.ExtendedProperty("System.AppUserModel.PackageInstallPath") as string;
                        Packaged(name,id,dir);
                    }else{
                        if(id.EndsWith(".exe",StringComparison.OrdinalIgnoreCase))Include(id,name);
                        else Include(item.ExtendedProperty("System.Link.TargetParsingPath") as string,name);
                    }
                }catch(Exception){}
                finally{Release(item);}
            }
        }catch(Exception){}
        finally{Release(apps);Release(folder);Release(shell);}
    }
    static void Release(object value){
        if(value!=null && Marshal.IsComObject(value))Marshal.ReleaseComObject(value);
    }
    // Only inspect the registered install directory. Never recurse or choose
    // an arbitrary helper when an installer registered several executables.
    internal void FromWinGet(string title,string folder){
        try{
            if(String.IsNullOrWhiteSpace(title)||!Local(folder))return;
            string dir=Path.GetFullPath(folder).TrimEnd('\\');
            if(dir.Split('\\').Length<3 || dir.IndexOf(@"\WindowsApps\",StringComparison.OrdinalIgnoreCase)>=0 ||
               !Directory.Exists(dir) || (File.GetAttributes(dir)&(FileAttributes.ReparsePoint|FileAttributes.Offline))!=0)return;
            string key=AppEntry.Key(title), leaf=AppEntry.Key(Path.GetFileName(dir));
            if(key.Length==0)return;
            int matches=0;
            AppEntry candidate=null;
            foreach(var known in items.Values){
                if(known.Selectable && String.Equals(Path.GetDirectoryName(known.Exe),dir,StringComparison.OrdinalIgnoreCase)){
                    if(AppEntry.Key(known.Name)==key || AppEntry.Key(Path.GetFileNameWithoutExtension(known.Exe))==key){
                        known.aliases+=" "+title;
                        return;
                    }
                    var stem=AppEntry.Key(Path.GetFileNameWithoutExtension(known.Exe));
                    if(stem.Length>=3 && key.Contains(stem)){
                        matches++;
                        candidate=known;
                    }
                }
            }
            string best=null;
            foreach(string path in Directory.EnumerateFiles(dir,"*.exe")){
                string exe=AppEntry.Key(Path.GetFileNameWithoutExtension(path));
                if(exe==key){best=path;break;}
                if(exe==leaf && key.StartsWith(leaf,StringComparison.Ordinal))best=path;
            }
            if(best!=null){
                Include(best,title,"WinGet");
                if(items.ContainsKey(best))return;
            }
            if(matches==1){
                candidate.aliases+=" "+title;
                return;
            }
            items["folder:"+dir+"|"+key]=new AppEntry{Name=title,Folder=dir,Source="WinGet"};
        }catch(Exception){}
    }
    void WinGet(){
        string location=Path.GetDirectoryName(typeof(AppCatalog).Assembly.Location);
        string exe=Path.Combine(location,@"WinGet\Catalog.exe");
        if(!File.Exists(exe))return;
        try{
            var info=new ProcessStartInfo(exe){WorkingDirectory=Path.GetDirectoryName(exe),
                CreateNoWindow=true,UseShellExecute=false,RedirectStandardOutput=true,StandardOutputEncoding=Encoding.UTF8};
            using(var child=Process.Start(info)){
                var task=child.StandardOutput.ReadToEndAsync();
                if(!child.WaitForExit(6000)){child.Kill();return;}
                if(child.ExitCode!=0)return;
                var rows=new JavaScriptSerializer().Deserialize<string[][]>(task.Result);
                foreach(var row in rows)if(row.Length==2)FromWinGet(row[0],row[1]);
            }
        }catch(Exception){}
    }
    static int Rank(AppEntry app){
        if(!app.Selectable)return 2;
        switch(Path.GetFileName(app.Exe).ToLowerInvariant()){
            case "firefox.exe":case "msedge.exe":case "chrome.exe":case "brave.exe":
            case "vivaldi.exe":case "opera.exe":return 0;
            default:return 1;
        }
    }
    public List<AppEntry> Sorted(){
        var result=new List<AppEntry>(items.Values);
        result.Sort((a,b)=>{
            int order=Rank(a).CompareTo(Rank(b));
            if(order==0)order=StringComparer.CurrentCultureIgnoreCase.Compare(a.Name,b.Name);
            return order!=0?order:StringComparer.OrdinalIgnoreCase.Compare(a.Exe,b.Exe);
        });
        return result;
    }
    public static List<AppEntry> Scan(){
        var catalog=new AppCatalog();
        catalog.WindowsApps();
        catalog.Menu(Environment.GetFolderPath(Environment.SpecialFolder.Programs),0);
        catalog.Menu(Environment.GetFolderPath(Environment.SpecialFolder.CommonPrograms),0);
        foreach(var hive in new[]{RegistryHive.CurrentUser,RegistryHive.LocalMachine}){
            catalog.Registered(hive,RegistryView.Registry32);
            if(Environment.Is64BitOperatingSystem)catalog.Registered(hive,RegistryView.Registry64);
        }
        foreach(var source in new[]{Environment.SpecialFolder.ProgramFiles,Environment.SpecialFolder.ProgramFilesX86,Environment.SpecialFolder.LocalApplicationData}){
            string root=Environment.GetFolderPath(source);
            if(String.IsNullOrEmpty(root))continue;
            catalog.Include(Path.Combine(root,@"Mozilla Firefox\firefox.exe"),"Firefox");
            catalog.Include(Path.Combine(root,@"Google\Chrome\Application\chrome.exe"),"Google Chrome");
            catalog.Include(Path.Combine(root,@"Microsoft\Edge\Application\msedge.exe"),"Microsoft Edge");
        }
        catalog.WinGet();
        return catalog.Sorted();
    }
 }
}
