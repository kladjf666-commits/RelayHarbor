using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using RelayHarbor.Standalone;

class TestT11 {
    static string root, bin;
    static void Check(bool pass, string message, [System.Runtime.CompilerServices.CallerLineNumber] int line=0) {
        if(!pass){Console.Error.WriteLine("T11 UI assertion failed at line "+line+": "+message);Environment.Exit(1);}
    }
    static StState BaseState() {
        return new StState {
            status="idle", connected=false, error="", notice="", message="尚未选择订阅。",
            address="", port=0, hostPort=0, pid=0, coreVersion="v1.19.35", betaVersion="0.2",
            source=null, groups=new StGroup[0], delays=new StDelay[0], delayRun=new StDelayRun{},
            mode="rule", modeLabel="规则", front="", ruleDigest="", activeId="",
            subscriptions=new StSub[0], usage=new StUsage{known=false}, usageText="",
            traffic=new StTraffic{realtime=new StTrafficRealtime{},session=new StTrafficSession{}},
            systemProxy=new StSysProxy{adapterAvailable=true,takeover="local",status="idle"},
            residential=new StResidential{configured=false,enabled=false,loaded=false,status="off",
                mode="rule",modeLabel="住宅规则",apps=new StResApp[0],profile=null,message="",error=""},
            apps=new StResApp[0],
            firefox=new StFirefox{bound=false,status="off",statusLabel="未绑定",message=""},
            cleanup=new StCleanup{status="idle",message=""},
            migration=new StMigration{ok=false,available=false,already_migrated=false,can_apply=false,
                can_rollback=false,status="none",plan_id="",blockers=new string[0],
                warnings=new StMigrationNote[0],
                target=new StMigrationTarget{apps=new StResApp[0],apps_count=0,normal_mode="rule",
                    residential=new StMigrationRes{enabled=false,mode="rule"},
                    firefox=new StMigrationFirefox{bound=false}},
                legacy_deny=new StLegacyDeny{@checked=false,detected=false,files=new string[0]},
                marker=new StMigrationMarker{status="none"}},
            recovery=new StRecovery{required=false,journalPresent=false,proxyRepairRequired=false,
                mutationBlocked=false,journalError="",proxyRecordError="",notice="",journal=null,last=null,
                options=new string[]{"restore_network","continue_protection"}}
        };
    }
    static StState PreviewState() {
        var s=BaseState();
        s.migration=new StMigration{ok=true,available=true,already_migrated=false,can_apply=true,
            can_rollback=false,status="none",plan_id="aabbccddeeff00112233445566778899aabbccddeeff00112233445566778899",
            blockers=new string[0],
            warnings=new StMigrationNote[0],
            target=new StMigrationTarget{apps=new StResApp[0],apps_count=3,normal_mode="rule",
                residential=new StMigrationRes{enabled=true,mode="global"},
                firefox=new StMigrationFirefox{bound=true,directoryName="profile.default",port=23456}},
            legacy_deny=new StLegacyDeny{@checked=true,detected=true,files=new string[]{"Script.js"}},
            marker=new StMigrationMarker{status="none"}};
        return s;
    }
    static StState RecoveryState() {
        var s=BaseState();
        s.status="error"; s.error="检测到上次事务未正常完成，需要恢复检查。";
        s.recovery=new StRecovery{required=true,journalPresent=true,proxyRepairRequired=true,
            mutationBlocked=true,journalError="",proxyRecordError="",notice="",
            journal=new StRecoveryJournal{version=1,phase="applying",operation="connect",
                updatedAt="2026-12-19T00:00:00+00:00",error="",
                host=new StRecoveryHost{pid=43210,port=17890,instanceId="fixture",directoryName="rh-core-fixture"}},
            last=null,options=new string[]{"restore_network","continue_protection"}};
        return s;
    }
    static void Click(StandaloneUi ui, string name) {
        ui.Get<Button>(name).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    }
    static void DrainOnce(StandaloneUi ui) {
        if(!ui.Busy)return;
        var frame=new DispatcherFrame();
        var timeout=Stopwatch.StartNew();
        var timer=new DispatcherTimer(DispatcherPriority.Normal);
        timer.Interval=TimeSpan.FromMilliseconds(8);
        timer.Tick+=delegate{if(!ui.Busy||timeout.ElapsedMilliseconds>=20000)frame.Continue=false;};
        timer.Start();
        try{Dispatcher.PushFrame(frame);}finally{timer.Stop();}
        Check(!ui.Busy,"UI dispatcher timeout");
    }
    static void DrawScaled(StandaloneUi ui, string name, int width, int height) {
        var panel=(FrameworkElement)ui.Win.Content;
        panel.Width=width; panel.Height=height;
        panel.Measure(new Size(width,height)); panel.Arrange(new Rect(0,0,width,height)); panel.UpdateLayout();
        panel.Measure(new Size(width,height)); panel.Arrange(new Rect(0,0,width,height)); panel.UpdateLayout();
        var image=new RenderTargetBitmap(width,height,96,96,PixelFormats.Pbgra32);
        var visual=new DrawingVisual();
        using(var dc=visual.RenderOpen()){
            dc.DrawRectangle(ui.Win.Background,null,new Rect(0,0,width,height));
            dc.DrawRectangle(new VisualBrush(panel){ViewboxUnits=BrushMappingMode.Absolute,
                Viewbox=new Rect(0,0,width,height),Stretch=Stretch.Fill,AutoLayoutContent=false},
                null,new Rect(0,0,width,height));
        }
        image.Render(visual);
        var encoder=new PngBitmapEncoder(); encoder.Frames.Add(BitmapFrame.Create(image));
        using(var stream=File.Create(Path.Combine(root,name+".png")))encoder.Save(stream);
    }
    static void CheckNoHorizontalOverflow(StandaloneUi ui, string label) {
        var scroll=ui.Get<ScrollViewer>("Viewport");
        Check(scroll.ScrollableWidth<=1.0,label+" horizontal overflow");
        Check(scroll.ViewportWidth>100,label+" viewport width");
    }
    static void MigrationHidden() {
        var state=PreviewState();
        int writes=0;
        var ui=new StandaloneUi(delegate(Dictionary<string,object> cmd){
            if((string)cmd["action"]!="read")writes++;
            return state;
        },false);
        ui.ApplyState(state);
        ui.ShowPage("settings");
        foreach(var old in new[]{"MigrationInfo","MigratePreview","MigrateApply","MigrateRollback","DiagMigration"})
            Check(ui.Win.FindName(old)==null,"removed legacy control "+old);
        DrawScaled(ui,"t11-settings",960,900);
        CheckNoHorizontalOverflow(ui,"settings");
        DrawScaled(ui,"t11-settings-narrow",420,620);
        CheckNoHorizontalOverflow(ui,"settings narrow");
        Check(writes==0,"migration state never triggers a write");
        ui.Win.Close();
    }
    static void RecoveryAndDiagnostics() {
        var state=RecoveryState();
        var last=new Dictionary<string,object>();
        int writes=0;
        var ui=new StandaloneUi(delegate(Dictionary<string,object> cmd){
            string action=(string)cmd["action"];
            if(action=="read")return state;
            writes++; last=cmd;
            if(action=="repair_recovery"){
                var changed=BaseState();
                if((string)cmd["mode"]=="restore_network"){
                    changed.recovery.notice="已恢复/保留系统代理并清除事务记录。";
                    changed.recovery.last=new StRecoveryLast{mode="restore_network",
                        network_restored=true,recovery_complete=true,protection_preserved=true,
                        message="已恢复",warning="已结束受保护连接。"};
                }else{
                    changed.status="error";
                    changed.error="已保留保护配置与事务恢复记录，未恢复系统代理。";
                    changed.recovery.required=true;
                    changed.recovery.journalPresent=true;
                    changed.recovery.mutationBlocked=true;
                    changed.recovery.notice="已保留保护配置与事务恢复记录，未恢复系统代理。";
                    changed.recovery.last=new StRecoveryLast{mode="continue_protection",
                        network_restored=false,recovery_complete=false,protection_preserved=true,
                        message="已保留保护配置",warning="未恢复系统网络"};
                }
                state=changed;
            }
            return state;
        },false,null,delegate{return new System.Windows.Forms.ContextMenuStrip();});
        ui.ApplyState(state);
        Check(ui.Get<TextBlock>("HomeConnState").Text.Contains("恢复"),"home shows recovery needed");
        Check(ui.TrayTooltip.Contains("需要恢复修复"),"tray shows recovery needed");
        ui.ShowPage("diagnostics");
        Check(ui.Get<TextBlock>("DiagRecovery").Text.Contains("需要修复"),"diag recovery phase");
        Check(ui.Get<TextBlock>("DiagRecovery").Text.Contains("applying"),"diag recovery journal phase");
        ui.ShowPage("settings");
        Check(ui.Get<WrapPanel>("RecoveryActions").Visibility==Visibility.Visible,"recovery actions available");
        Check(ui.Get<Button>("StartupRestore").IsEnabled,"restore button enabled");
        Check(ui.Get<Button>("RecoveryContinue").IsEnabled,"continue button enabled");
        DrawScaled(ui,"t11-settings-recovery",960,900);
        CheckNoHorizontalOverflow(ui,"settings recovery");
        // Test the command after confirmation, without opening a real modal window.
        typeof(StandaloneUi).GetMethod("RestoreNetwork",System.Reflection.BindingFlags.Instance|System.Reflection.BindingFlags.NonPublic).Invoke(ui,null);
        DrainOnce(ui);
        Check((string)last["action"]=="repair_recovery"&&
              (string)last["mode"]=="restore_network"&&(bool)last["confirm"]==true,
              "restore recovery payload");
        Check(!ui.Get<Button>("StartupRestore").IsEnabled,"buttons disabled after recovery");
        Check(ui.Get<TextBlock>("DiagRecovery").Text.Contains("已恢复"),"recovery notice displayed");
        ui.Win.Close();
        var state2=RecoveryState();
        var last2=new Dictionary<string,object>();
        var ui2=new StandaloneUi(delegate(Dictionary<string,object> cmd){
            if((string)cmd["action"]=="read")return state2;
            last2=cmd;
            if((string)cmd["action"]=="repair_recovery"){
                var changed=RecoveryState();
                changed.recovery.notice="已保留保护配置与事务恢复记录，未恢复系统代理。";
                changed.error="已保留保护配置与事务恢复记录，未恢复系统代理。";
                state2=changed;
            }
            return state2;
        },false);
        ui2.ApplyState(state2);
        ui2.ShowPage("settings");
        Click(ui2,"RecoveryContinue");
        DrainOnce(ui2);
        Check((string)last2["mode"]=="continue_protection"&&!last2.ContainsKey("confirm"),
            "continue protection payload");
        Check(ui2.Get<TextBlock>("DiagError").Text.Contains("保留保护配置"),"continue notice");
        ui2.Win.Close();
        // Connected state disables recovery/migration mutations.
        var live=PreviewState(); live.connected=true; live.status="connected";
        var ui3=new StandaloneUi(delegate(Dictionary<string,object> cmd){return live;},false);
        ui3.ApplyState(live);
        ui3.ShowPage("settings");
        Check(ui3.Get<WrapPanel>("RecoveryActions").Visibility==Visibility.Collapsed,"no recovery while connected");
        ui3.Win.Close();
        // Null compatibility state from old fake tests.
        var legacy=BaseState(); legacy.migration=null; legacy.recovery=null;
        var ui4=new StandaloneUi(delegate(Dictionary<string,object> cmd){return legacy;},false);
        ui4.ApplyState(legacy);
        ui4.ShowPage("settings");
        Check(!ui4.Get<Button>("StartupRestore").IsEnabled&&!ui4.Get<Button>("RecoveryContinue").IsEnabled,
            "legacy state controls disabled");
        ui4.Win.Close();
        Console.WriteLine("T11 recovery/diagnostics UI checks OK");
    }
    [STAThread]
    static void Main(string[] args) {
        root=args[0];
        bin=args.Length>1?args[1]:Path.Combine(root,"RelayHarbor-1.2.3");
        try {
            var packaged=System.Reflection.Assembly.Load(File.ReadAllBytes(Path.Combine(bin,"RelayHarbor.exe")));
            AppDomain.CurrentDomain.AssemblyResolve+=delegate(object sender, ResolveEventArgs e){
                return e.Name==packaged.FullName?packaged:null;
            };
            MigrationHidden();
            RecoveryAndDiagnostics();
            Console.WriteLine("T11 UI tests passed.");
        } catch(Exception ex) {
            Console.Error.WriteLine(ex); Environment.ExitCode=1;
        }
    }
}
