using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Threading;
using RelayHarbor.Updates;

namespace RelayHarbor.Standalone {
internal sealed class UpdateSettings {
    public bool Disabled, Preview;
    public string Skip;
}
public sealed partial class StandaloneUi {
    UpdateSettings updatePrefs;
    string updatePrefsFile, installedVersion, installVersion, readyEvent;
    Update offered;
    Transfer transfer;
    bool downloading, downloaded, updateVisible, updateStarted;
    int updateRoute=-1;
    readonly DateTime[] due={DateTime.MinValue,DateTime.MinValue};
    readonly DispatcherTimer updateTimer=new DispatcherTimer{Interval=TimeSpan.FromMinutes(1)};
    void InitUpdates(){
        installedVersion=typeof(StandaloneUi).Assembly.GetCustomAttribute<AssemblyInformationalVersionAttribute>().InformationalVersion;
        Get<TextBlock>("UpdateVersion").Text="v"+installedVersion;
        string root=Environment.GetEnvironmentVariable("RH_STANDALONE_DATA");
        updatePrefsFile=Path.Combine(String.IsNullOrEmpty(root)?Update.Root:root,"update-settings.json");
        updatePrefs=new UpdateSettings();
        try{
            if(autoRefresh&&File.Exists(updatePrefsFile)&&new FileInfo(updatePrefsFile).Length<4096)
                updatePrefs=new JavaScriptSerializer().Deserialize<UpdateSettings>(File.ReadAllText(updatePrefsFile))??updatePrefs;
        }catch{}
        var automatic=Get<CheckBox>("AutoUpdate");
        var preview=Get<CheckBox>("PreviewUpdate");
        automatic.IsChecked=!updatePrefs.Disabled;
        preview.IsChecked=updatePrefs.Preview;
        automatic.Click+=(s,e)=>{
            updatePrefs.Disabled=automatic.IsChecked!=true;
            StoreUpdatePrefs();
            if(updatePrefs.Disabled&&!downloading){StopTransfer();UpdateMessage("自动检查已关闭");}
            else if(!updatePrefs.Disabled)CheckUpdate(false);
        };
        preview.Click+=(s,e)=>{
            updatePrefs.Preview=preview.IsChecked==true;
            updatePrefs.Skip=null;StoreUpdatePrefs();
            StopTransfer();offered=null;downloaded=false;
            due[0]=due[1]=DateTime.MinValue;
            UpdateMessage("已切换更新频道");CheckUpdate(false);
        };
        Get<Button>("CheckUpdates").Click+=(s,e)=>CheckUpdate(true);
        Get<Button>("UpdateBadge").Click+=(s,e)=>{
            updateVisible=true;RenderUpdate();ShowPage("settings");viewport.ScrollToTop();
        };
        Get<Button>("SkipUpdate").Click+=(s,e)=>{
            if(offered==null)return;
            updatePrefs.Skip=offered.Version;StoreUpdatePrefs();offered=null;downloaded=false;
            UpdateMessage("已跳过此版本，手动检查可重新查看");
        };
        Get<Button>("LaterUpdate").Click+=(s,e)=>{updateVisible=false;RenderUpdate();ShowPage("home");};
        Get<Button>("InstallUpdate").Click+=(s,e)=>InstallClick();
        updateTimer.Tick+=(s,e)=>CheckUpdate(false);
        Win.Loaded+=(s,e)=>{
            if(!autoRefresh||ShowNetworkCheck||Environment.GetEnvironmentVariable("RH_NO_UPDATE_CHECK")=="1")return;
            updateStarted=true;
            updateTimer.Start();
            UpdateSessionChanged();
        };
        Win.Closed+=(s,e)=>{updateTimer.Stop();updateStarted=false;StopTransfer();};
        UpdateMessage(updatePrefs.Disabled?"自动检查已关闭":"启动时直连检查，连接后通过代理检查");
    }
    void StoreUpdatePrefs(){
        if(!autoRefresh)return;
        try{Update.Atomic(updatePrefsFile,new JavaScriptSerializer().Serialize(updatePrefs));}
        catch{UpdateMessage("无法保存更新设置");}
    }
    void StopTransfer(){
        var task=transfer;
        transfer=null;
        downloading=false;
        if(task!=null)task.Cancel();
    }
    void UpdateMessage(string text){
        Get<TextBlock>("UpdateStatus").Text=text;
        RenderUpdate();
    }
    void RenderUpdate(){
        bool show=offered!=null;
        Get<Button>("UpdateBadge").Visibility=Show(show);
        Get<Button>("CheckUpdates").IsEnabled=transfer==null;
        Get<CheckBox>("PreviewUpdate").IsEnabled=!downloading;
        Get<StackPanel>("UpdateDetails").Visibility=Show(show&&updateVisible);
        if(!show)return;
        Get<Button>("UpdateBadge").ToolTip="发现新版本 "+offered.Version;
        Get<TextBlock>("UpdateTitle").Text="v"+installedVersion+" → v"+offered.Version+"   ·   "+(offered.Size/1048576.0).ToString("0.0")+" MB";
        Get<TextBlock>("UpdateNotes").Text=offered.Notes;
        Get<ProgressBar>("UpdateProgress").Visibility=Show(downloading);
        Get<Button>("SkipUpdate").IsEnabled=Get<Button>("LaterUpdate").IsEnabled=transfer==null;
        var action=Get<Button>("InstallUpdate");
        action.IsEnabled=downloading||transfer==null;
        action.Content=downloading?"暂停下载":downloaded?"重启更新":!offered.Signed?"查看发布页":
            File.Exists(offered.Archive+".part")?"继续下载":"下载更新";
    }
    internal void ExpectUpdate(string id){
        Guid parsed;
        if(Guid.TryParseExact(id,"N",out parsed)){Win.IsEnabled=false;readyEvent=@"Local\RelayHarbor.Update."+parsed.ToString("N");}
    }
    void UpdateSessionChanged(){
        if(readyEvent!=null&&state!=null&&state.systemProxy!=null&&state.status!="error"&&
           state.betaVersion==installedVersion&&Win.IsLoaded){
            try{
                using(var signal=EventWaitHandle.OpenExisting(readyEvent))signal.Set();
                readyEvent=null;Win.IsEnabled=true;
            }catch(WaitHandleCannotBeOpenedException){readyEvent=null;Win.IsEnabled=true;}
        }
        if(!updateStarted||closing||exitRequested||state==null)return;
        // An unknown backend state is not evidence that the user is offline.
        int route=state.systemProxy==null||state.status=="error"||state.systemProxy.repairRequired?-1:
            state.connected?(state.port>0?state.port:-1):0;
        if(route==updateRoute)return;
        updateRoute=route;
        if(transfer!=null){
            bool paused=downloading;
            StopTransfer();
            UpdateMessage(paused?"线路已变化，下载已暂停":"线路已变化");
            if(paused)return;
        }
        CheckUpdate(false);
    }
    void QueueUpdateWork(Transfer task,Action work,Action complete,string failure){
        transfer=task;
        ThreadPool.QueueUserWorkItem(delegate{
            bool ok=false;
            try{work();ok=true;}catch{}
            if(Win.Dispatcher.HasShutdownStarted)return;
            Win.Dispatcher.BeginInvoke(new Action(delegate{
                if(closing||task!=transfer)return;
                transfer=null;
                downloading=false;
                if(ok)complete();else UpdateMessage(failure);
            }));
        });
    }
    void CheckUpdate(bool manual){
        if(!updateStarted||closing||exitRequested||transfer!=null||updateRoute<0||expired||installVersion!=null)return;
        int channel=updateRoute==0?0:1;
        if(!manual&&(updatePrefs.Disabled||DateTime.UtcNow<due[channel]))return;
        if(downloaded){if(manual){updateVisible=true;RenderUpdate();}return;}
        due[channel]=DateTime.UtcNow.AddMinutes(30);
        string route=channel==0?"直连":"代理";
        var task=new Transfer(updateRoute);
        bool preview=updatePrefs.Preview;
        Update result=null;
        QueueUpdateWork(task,()=>{result=task.Check(installedVersion,preview);},delegate{
            due[channel]=DateTime.UtcNow.AddHours(24);
            offered=result!=null&&(manual||result.Version!=updatePrefs.Skip)?result:null;
            updateVisible=offered!=null;
            string status=result==null?"已是最新版本":offered==null?"已跳过此版本":
                offered.Signed?"发现新版本":"此版本缺少发布签名，仅可查看发布页";
            UpdateMessage(status+"  ·  "+route+"  "+DateTime.Now.ToString("HH:mm"));
        },route+"检查失败，可稍后重试");
        UpdateMessage("正在检查更新  ·  "+route);
    }
    bool SafeToExitForUpdate(){
        return !expired&&state!=null&&state.systemProxy!=null&&!state.systemProxy.repairRequired&&
               !state.systemProxy.confirmRequired&&(state.recovery==null||!state.recovery.required);
    }
    void InstallClick(){
        if(offered==null||closing)return;
        if(downloading){StopTransfer();UpdateMessage("下载已暂停");return;}
        if(!offered.Signed){
            try{Process.Start(new ProcessStartInfo(offered.Link){UseShellExecute=true});}
            catch{UpdateMessage("无法打开发布页");}
            return;
        }
        if(downloaded){
            if(Busy||!SafeToExitForUpdate()){UpdateMessage("请先完成当前操作或修复网络设置");return;}
            if(!File.Exists(Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"Updater.exe"))){
                UpdateMessage("缺少更新程序，请重新解压完整安装包");return;
            }
            installVersion=offered.Version;
            RequestExit();return;
        }
        if(transfer!=null||updateRoute<0||expired){UpdateMessage("请先确认网络状态");return;}
        var item=offered;
        var task=new Transfer(updateRoute);
        downloading=true;
        Get<ProgressBar>("UpdateProgress").Value=0;
        QueueUpdateWork(task,()=>task.Download(item,percent=>{
            if(!Win.Dispatcher.HasShutdownStarted)Win.Dispatcher.BeginInvoke(new Action(delegate{
                if(transfer==task)Get<ProgressBar>("UpdateProgress").Value=percent;
            }));
        }),delegate{
            downloaded=true;
            UpdateMessage("签名校验通过，重启将断开代理并恢复网络设置");
        },"下载或签名校验失败，未安装。请重试");
        UpdateMessage("正在下载  ·  "+(updateRoute==0?"直连":"代理"));
    }
    void CancelUpdateExit(){
        if(installVersion==null)return;
        installVersion=null;
        UpdateMessage("网络恢复未确认，已取消更新");
    }
    internal void FinishUpdate(){
        if(installVersion==null||!SafeToExitForUpdate()||HasLiveSession()||state.tunActive)return;
        try{
            var dir=AppDomain.CurrentDomain.BaseDirectory;
            var args=Process.GetCurrentProcess().Id+" "+installVersion;
            Process.Start(new ProcessStartInfo(Path.Combine(dir,"Updater.exe"),args){UseShellExecute=false,WorkingDirectory=dir});
        }catch{MessageBox.Show("更新程序无法启动，旧版本已保留。","RelayHarbor");}
    }
}
}
