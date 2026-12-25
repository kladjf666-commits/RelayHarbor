using System;
using System.Collections.Generic;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Reflection;
using System.Threading;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Threading;
using RelayHarbor.Standalone;
class UpdateUiChecks {
    static void Check(bool ok,string reason){if(!ok)throw new Exception(reason);}
    static void Pump(Func<bool> until){
        DateTime end=DateTime.UtcNow.AddSeconds(20);
        while(!until()){
            if(DateTime.UtcNow>end)throw new Exception("dispatcher timed out");
            Dispatcher.CurrentDispatcher.Invoke(DispatcherPriority.Background,new Action(delegate{}));
            Thread.Sleep(30);
        }
    }
    static object Field(object target,string name){
        return target.GetType().GetField(name,BindingFlags.NonPublic|BindingFlags.Instance).GetValue(target);
    }
    static void Set(object target,string name,object value){
        target.GetType().GetField(name,BindingFlags.NonPublic|BindingFlags.Public|BindingFlags.Instance).SetValue(target,value);
    }
    [STAThread] static int Main(string[] args){
        try{
            var assembly=Assembly.Load(File.ReadAllBytes(Path.Combine(args[0],"RelayHarbor.exe")));
            AppDomain.CurrentDomain.AssemblyResolve+=(s,e)=>e.Name==assembly.FullName?assembly:null;
            Run(assembly,args.Length>1&&args[1]=="--public");
            return 0;
        }catch(Exception ex){Console.Error.WriteLine(ex);return 1;}
    }
    [System.Runtime.CompilerServices.MethodImpl(System.Runtime.CompilerServices.MethodImplOptions.NoInlining)]
    static void Run(Assembly assembly,bool live){
        var app=new Application();
        var state=new StState{betaVersion="1.2.1",status="idle",mode="rule",modeLabel="规则",
            systemProxy=new StSysProxy{status="idle",adapterAvailable=true},
            residential=new StResidential{mode="rule",status="idle",apps=new StResApp[0]}};
        var ui=new StandaloneUi(cmd=>state,false);
        var id=Guid.NewGuid().ToString("N");
        using(var ready=new EventWaitHandle(false,EventResetMode.ManualReset,@"Local\RelayHarbor.Update."+id)){
            typeof(StandaloneUi).GetMethod("ExpectUpdate",BindingFlags.NonPublic|BindingFlags.Instance).Invoke(ui,new object[]{id});
            ui.Win.ShowInTaskbar=false;ui.Win.ShowActivated=false;ui.Win.Opacity=0;ui.Win.Show();
            Pump(()=>ui.Win.IsLoaded);
            ui.ApplyState(state);
            Check(ready.WaitOne(250)&&ui.Win.IsEnabled,"packaged WPF health");
        }
        ui.ShowPage("settings");
        Check(ui.Get<TextBlock>("UpdateVersion").Text=="v1.2.1","current version");
        Check(ui.Get<CheckBox>("AutoUpdate").IsChecked==true&&ui.Get<CheckBox>("PreviewUpdate").IsChecked==false,"defaults");
        var auto=ui.Get<CheckBox>("AutoUpdate");
        auto.IsChecked=false;auto.RaiseEvent(new RoutedEventArgs(CheckBox.ClickEvent));
        Set(ui,"updateStarted",true);
        ui.ApplyState(state);
        var due=(DateTime[])Field(ui,"due");
        Check(due[0]==DateTime.MinValue&&due[1]==DateTime.MinValue,"disabled update");
        if(live){
            auto.IsChecked=true;auto.RaiseEvent(new RoutedEventArgs(CheckBox.ClickEvent));
            Pump(()=>Field(ui,"transfer")==null);
            Check(due[0]>DateTime.UtcNow.AddHours(23)&&due[1]==DateTime.MinValue,"cold direct check "+ui.Get<TextBlock>("UpdateStatus").Text);
            Console.WriteLine(ui.Get<TextBlock>("UpdateStatus").Text);
        }else{
            Set(Field(ui,"updatePrefs"),"Disabled",false);
        }
        var listener=new TcpListener(IPAddress.Loopback,0);
        listener.Start();
        try{
            state.status="connected";state.connected=true;state.port=((IPEndPoint)listener.LocalEndpoint).Port;
            ui.ApplyState(state);
            Check(listener.Server.Poll(5000000,SelectMode.SelectRead),"connection triggers independent check");
            using(var peer=listener.AcceptTcpClient()){
                var stream=peer.GetStream();
                Check(new StreamReader(stream).ReadLine().StartsWith("CONNECT api.github.com:443 "),"connected proxy target");
                var error=System.Text.Encoding.ASCII.GetBytes("HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n");
                stream.Write(error,0,error.Length);
            }
            Pump(()=>Field(ui,"transfer")==null);
            Check(ui.Get<TextBlock>("UpdateStatus").Text.Contains("代理检查失败"),"failure in settings");
            ui.ApplyState(state);
            Check(Field(ui,"transfer")==null,"no repeated polling");
            Console.WriteLine("WPF startup handshake, controls, proxy transition and cooldown OK");
        }finally{listener.Stop();}
        Set(ui,"updateStarted",false);
        state.status="idle";state.connected=false;ui.ApplyState(state);
        var type=assembly.GetType("RelayHarbor.Updates.Update");
        var candidate=Activator.CreateInstance(type,true);
        Set(candidate,"Version","1.3");Set(candidate,"Size",55555555L);Set(candidate,"Signed",true);
        Set(ui,"offered",candidate);
        typeof(StandaloneUi).GetMethod("RenderUpdate",BindingFlags.NonPublic|BindingFlags.Instance).Invoke(ui,null);
        ui.Get<Button>("UpdateBadge").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        Check(ui.Get<StackPanel>("UpdateDetails").Visibility==Visibility.Visible&&ui.Get<TextBlock>("UpdateTitle").Text.Contains("1.3"),"available version");
        ui.Get<Button>("SkipUpdate").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        Check(ui.Get<Button>("UpdateBadge").Visibility==Visibility.Collapsed,"skip");
        ui.RequestExit();
    }
}
