using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using RelayHarbor.Standalone;

// Disposable WPF host for the real packaged bridge, no normal shutdown handler.
class T11Exit {
    [STAThread] public static int Main(string[] args) {
        string root=Environment.GetEnvironmentVariable("RH_STANDALONE_DATA");
        if(args.Length!=1 || String.IsNullOrEmpty(root) || Directory.Exists(root))return 2;
        Directory.CreateDirectory(root);
        StandaloneBridge.Root=Path.GetFullPath(args[0]);
        var ui=new StandaloneUi(StandaloneBridge.Run,false);
        var source=Path.Combine(root,"fixture.yaml");
        File.WriteAllText(source,"proxies:\n- {name: A, type: http, server: 127.0.0.1, port: 39002}\nrules:\n- MATCH,REJECT\n");
        var imported=StandaloneBridge.Run(new Dictionary<string,object>{{"action","import"},{"source",source}});
        if(imported.status!="imported")return 3;
        var state=StandaloneBridge.Run(new Dictionary<string,object>{{"action","connect"},{"port",0}});
        ui.ApplyState(state);
        if(!state.connected || state.betaVersion!="1.2.1" || !ui.Win.Title.Contains("1.2.1"))return 4;
        var backend=(Process)typeof(StandaloneBridge).GetField("child",BindingFlags.NonPublic|BindingFlags.Static).GetValue(null);
        using(var core=Process.GetProcessById(state.pid)) {
            if(!String.Equals(core.MainModule.FileName,Path.Combine(StandaloneBridge.Root,@"mihomo\mihomo-windows-amd64-v1.exe"),StringComparison.OrdinalIgnoreCase))return 5;
            Console.WriteLine("{0} {1} {2}",backend.Id,core.Id,state.port);
            Console.Out.Flush();
            Console.ReadLine();
        }
        return 6;
    }
}
