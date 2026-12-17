// Optional WinGet COM adapter. Never use a remote or composite catalog.
using System;
using System.Collections.Generic;
using System.Text;
using System.Web.Script.Serialization;
using Microsoft.Management.Deployment;

internal static class WinGetCatalog {
    [MTAThread]
    static int Main(){
        try { return Query(); }
        catch(Exception) { return 1; } // The catalog still works without WinGet.
    }
    static int Query(){
        var manager=(PackageManager)Activator.CreateInstance(Type.GetTypeFromCLSID(
            new Guid("C53A4F16-787E-42A4-B304-29EFFB4BF597")));
        var options=(FindPackagesOptions)Activator.CreateInstance(Type.GetTypeFromCLSID(
            new Guid("572DED96-9C60-4526-8F92-EE7D91D38C1A")));
        var local=manager.GetLocalPackageCatalog(LocalPackageCatalog.InstalledPackages);
        var result=local.Connect().PackageCatalog.FindPackages(options);
        if(result.Status!=FindPackagesResultStatus.Ok)return 2;
        var rows=new List<string[]>();
        var matches=result.Matches;
        int count=matches.Count;
        for(int i=0;i<count;i++){
            try{
                var package=matches[i].CatalogPackage;
                var name=package.Name;
                if(String.IsNullOrWhiteSpace(name))continue;
                var version=package.InstalledVersion;
                if(version==null)continue;
                var folder=version.GetMetadata(PackageVersionMetadataField.InstalledLocation);
                if(!String.IsNullOrWhiteSpace(folder))rows.Add(new[]{name,folder});
            }catch(Exception){ /* A broken registration must not discard other rows. */ }
        }
        Console.OutputEncoding=new UTF8Encoding(false);
        Console.Write(new JavaScriptSerializer().Serialize(rows));
        return 0;
    }
}
