using System;
using System.IO;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Controls;
using System.Windows.Threading;
using RelayHarbor.V2;
using Binding=RelayHarbor.V2.Binding;
class TestHarbor {
 static Harbor ui;
 static string root,bin;
 static void Check(bool pass, [System.Runtime.CompilerServices.CallerLineNumber] int line=0) {
    if (!pass) {Console.Error.WriteLine("UI assertion failed at line "+line);Environment.Exit(1);}
 }
 static void Draw(string name,int width,int height){
    var panel=(FrameworkElement)ui.Win.Content;
    panel.Width=width;panel.Height=height;
    panel.Measure(new Size(width,height));panel.Arrange(new Rect(0,0,width,height));panel.UpdateLayout();
    panel.Measure(new Size(width,height));panel.Arrange(new Rect(0,0,width,height));panel.UpdateLayout();
    var sheet=ui.Get<Border>("Sheet");
    Console.WriteLine("{0}  {1}x{2}  sheet={3}  viewport={4}",name,width,height,sheet.ActualHeight,ui.Get<ScrollViewer>("PageScroll").ScrollableHeight);
    if(ui.Get<Border>("Shade").Visibility==Visibility.Visible){
        var footer=ui.Get<Button>("Confirm");
        var position=footer.TranslatePoint(new Point(0,footer.ActualHeight),panel);
        Check(sheet.ActualHeight<=height*.85+1 && position.Y<=height-16);
        Check(ui.Get<ScrollViewer>("PageScroll").ComputedVerticalScrollBarVisibility!=Visibility.Visible);
        Check(ui.Get<ScrollViewer>("BodyScroll").ScrollableWidth==0);
        Check(ui.Get<Button>("Cancel").ActualWidth==36 && ui.Get<Button>("Cancel").ActualHeight==36);
        if(ui.Get<StackPanel>("Form").Visibility==Visibility.Visible){
            Check(ui.Get<TextBox>("Server").ActualHeight==40 && ui.Get<TextBox>("Port").ActualHeight==40);
            Check(ui.Get<TextBox>("Port").ActualWidth==96 && footer.ActualHeight==40);
            Check(Math.Abs(ui.Get<Button>("Socks").ActualWidth-ui.Get<Button>("Http").ActualWidth)<=1);
        }
    }
    Check(ui.Get<Button>("Rule").ActualWidth==ui.Get<Button>("Global").ActualWidth);
    Check(ui.Get<ScrollViewer>("PageScroll").ScrollableWidth==0);
    var image=new RenderTargetBitmap(width,height,96,96,PixelFormats.Pbgra32);
    var visual=new DrawingVisual();
    using(var dc=visual.RenderOpen()){
        dc.DrawRectangle(ui.Win.Background,null,new Rect(0,0,width,height));
        dc.DrawRectangle(new VisualBrush(panel){ViewboxUnits=BrushMappingMode.Absolute,Viewbox=new Rect(0,0,width,height),
            Stretch=Stretch.Fill,AutoLayoutContent=false},null,new Rect(0,0,width,height));
    }
    image.Render(visual);
    var encoder=new PngBitmapEncoder();
    encoder.Frames.Add(BitmapFrame.Create(image));
    using(var stream=File.Create(Path.Combine(root,name+".png")))encoder.Save(stream);
 }
 static void Press(string name){
    ui.Get<Button>(name).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
 }
 static void CheckBackend(){
    // Exercise the exact packaged Python/JSON/DPAPI bridge. Replace IPC in
    // the child before dispatch, and confine every write to a test directory.
    var temp=Directory.CreateDirectory(Path.Combine(root,"harbor-test-"+Guid.NewGuid().ToString("N")));
    try {
        foreach(var n in new[]{"engine.py","control.py","routing.py","python.path","browser_proxy.py","strict.py","firefox_binding.py","relay.py","guard.py"})
            File.Copy(Path.Combine(bin,n),Path.Combine(temp.FullName,n));
        File.AppendAllText(Path.Combine(temp.FullName,"control.py"),
            "\nos.environ['LOCALAPPDATA']=str(Path(__file__).parent)\ndef call(*args): raise OSError('offline fixture')\n");
        Bridge.Root=temp.FullName;
        var cmd=new System.Collections.Generic.Dictionary<string,object>{
            {"action","save"},{"type","https"},{"server","test.invalid"},{"port","8888"},
            {"username","离线测试"},{"password","test-only"},{"rev",0}};
        var result=Bridge.Run(cmd);
        Check(result.error==null && !result.ready && result.rev==1 && result.profile.hasPassword);
        result=Bridge.Run(new System.Collections.Generic.Dictionary<string,object>{{"action","read"}});
        Check(result.profile.username=="离线测试" && result.profile.port=="8888");
        var folder=temp.CreateSubdirectory(@"Profiles\FirefoxTest").FullName;
        var exe=Path.Combine(temp.FullName,"firefox.exe");
        File.WriteAllText(exe,"fixture");
        File.WriteAllText(Path.Combine(folder,"prefs.js"),"");
        File.WriteAllText(Path.Combine(temp.FullName,"installs.ini"),"[Local]\nDefault=Profiles/FirefoxTest\n");
        Check(Harbor.DefaultFirefox(temp.FullName)==folder);
        var add=new System.Collections.Generic.Dictionary<string,object>{{"action","add"},{"path",exe},
             {"directory",folder},{"policy","residential"},{"rev",result.rev}};
        result=Bridge.Run(add);
        Check(result.error==null && result.apps.Length==1 && result.firefoxStatus.Contains("阻断"));
        Bridge.Stop();
        result=Bridge.Run(new System.Collections.Generic.Dictionary<string,object>{{"action","read"}});
        Check(result.firefoxStatus.Contains("阻断"));
        add["action"]="change";add["policy"]="original";add["rev"]=result.rev;
        result=Bridge.Run(add);
        Check(result.error==null && result.apps[0].policy=="original" && !File.Exists(Path.Combine(folder,"user.js")));
        add["policy"]="residential";add["rev"]=result.rev;
        result=Bridge.Run(add);
        Check(result.error==null && result.firefoxStatus.Contains("阻断"));
        result=Bridge.Run(new System.Collections.Generic.Dictionary<string,object>{{"action","remove"},
             {"path",result.apps[0].path},{"rev",result.rev}});
        Check(result.error==null && result.apps.Length==0 && !File.Exists(Path.Combine(folder,"user.js")));
        string chatExe=Path.Combine(temp.CreateSubdirectory(@"OpenAI.Codex_fixture\app").FullName,"ChatGPT.exe");
        File.WriteAllText(chatExe,"fixture");
        result=Bridge.Run(new System.Collections.Generic.Dictionary<string,object>{{"action","add"},
             {"path",chatExe},{"policy","original"},{"rev",result.rev}});
        Check(result.error==null && result.apps.Length==1 && result.apps[0].path==chatExe);
    } finally {
        Bridge.Stop();Bridge.Root=bin;
        temp.Delete(true);
    }
 }
 static AppEntry CheckCatalog(){
    var apps=new AppCatalog();
    AppEntry chat;
    // Use the same isolated, writable output root as the backend fixture.
    var tmp=Directory.CreateDirectory(Path.Combine(root,"AppSearch-"+Guid.NewGuid().ToString("N")));
    try{
        string dir=tmp.FullName;
        File.WriteAllText(Path.Combine(dir,"Sample.exe"),"");
        File.WriteAllText(Path.Combine(dir,"Other.exe"),"");
        File.WriteAllText(Path.Combine(dir,"AppxManifest.xml"),
            "<Package xmlns='urn:fixture'><Applications><Application Id='Other' Executable='Other.exe'/>"+
            "<Application Id='Main' Executable='Sample.exe'/></Applications></Package>");
        apps.Packaged("Sample Player","Example_fixture!Main",dir);
        apps.FromWinGet("Sample",dir);
        apps.FromWinGet("Other",dir);
        apps.FromWinGet("Example Other (x64)",dir);
        apps.FromWinGet("Unknown program",dir);
        var list=apps.Sorted();
        Check(list.Count==3 && list[0].Source=="WinGet" && list[0].Exe==Path.Combine(dir,"Other.exe"));
        Check(list[0].Matches("example other") && list[0].Score("Other.exe")==100);
        Check(list[1].Name=="Sample Player" && list[1].Exe==Path.Combine(dir,"Sample.exe"));
        Check(list[2].Folder==dir && !list[2].Selectable);
        var package=tmp.CreateSubdirectory("OpenAI.Codex_fixture");
        var app=package.CreateSubdirectory("app");
        File.WriteAllText(Path.Combine(app.FullName,"ChatGPT.exe"),"");
        File.WriteAllText(Path.Combine(package.FullName,"AppxManifest.xml"),
            "<Package><Applications><Application Id='App' Executable='app/ChatGPT.exe'/></Applications></Package>");
        var store=new AppCatalog();
        store.Packaged("ChatGPT","OpenAI.Codex_fixture!App",package.FullName);
        store.Packaged("Missing","Example_fixture!Other",null);
        chat=store.Sorted()[0];
        Check(chat.Selectable && chat.Exe==Path.Combine(app.FullName,"ChatGPT.exe"));
        Check(chat.Matches("ChAt GPT") && chat.Matches("chgt"));
        Check(chat.Score("chat-gpt")>new AppEntry{Name="ChatGPT Companion"}.Score("chat-gpt"));
        Check(!store.Sorted()[1].Selectable && store.Sorted()[1].Folder==null);
    }finally{tmp.Delete(true);}
    return chat;
 }
 [STAThread] static void Main(string[] args){
    root=args[0];
    bin=args.Length>1?args[1]:Path.Combine(root,"RelayHarbor");
    CheckBackend();
    var chat=CheckCatalog();
    new Application();
    var s=new State{mode="rule",active="off",ready=true,synced=true,profile=new Endpoint(),apps=new Binding[0]};
    ui=new Harbor(cmd=>s,()=>new System.Collections.Generic.List<AppEntry>{
        new AppEntry{Name="Firefox",Exe=@"C:\Program Files\Mozilla Firefox\firefox.exe"},
        new AppEntry{Name="Google Chrome",Exe=@"C:\Program Files\Google\Chrome\Application\chrome.exe"},
        new AppEntry{Name="Microsoft Edge",Exe=@"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"},
        new AppEntry{Name="Example",Folder=@"C:\Program Files\Example"},chat,new AppEntry{Name="Missing"}
    });
    ui.Draw(s);
    Draw("home",810,716);
    Check(ui.Get<StackPanel>("Empty").Visibility==Visibility.Visible);
    Check(ui.Get<Button>("Refresh").ActualWidth==36 && ui.Get<Button>("Refresh").ActualHeight==36);
    Check(ui.Get<Button>("Add").ActualHeight==40 && ui.Get<Button>("Edit").ActualHeight==40);
    Press("Power");
    Check(ui.Get<StackPanel>("Form").IsVisible || ui.Get<StackPanel>("Form").Visibility==Visibility.Visible);
    ui.Get<PasswordBox>("Secret").Password="fixture";
    Press("Cancel");
    Check(ui.Get<PasswordBox>("Secret").Password=="");
    Press("Add");Press("Confirm");
    Check(ui.Get<TextBlock>("Problem").Text.Length!=0);
    ui.Get<Border>("Sheet").BeginAnimation(UIElement.OpacityProperty,null);
    Draw("add",810,716);
    var found=ui.Get<ListBox>("InstalledApps");
    var frame=new DispatcherFrame();
    var descriptor=System.ComponentModel.DependencyPropertyDescriptor.FromProperty(ItemsControl.ItemsSourceProperty,typeof(ListBox));
    EventHandler loaded=(sender,ev)=>{if(found.ItemsSource!=null)frame.Continue=false;};
    descriptor.AddValueChanged(found,loaded);
    System.Threading.SynchronizationContext.SetSynchronizationContext(new DispatcherSynchronizationContext());
    Press("Discover");
    Dispatcher.PushFrame(frame);
    descriptor.RemoveValueChanged(found,loaded);
    Check(found.Items.Count==6 && !ui.Get<Button>("Confirm").IsEnabled);
    Draw("catalog",810,716);
    double searchTop=ui.Get<TextBox>("SearchApps").TranslatePoint(new Point(),ui.Get<Grid>("Root")).Y;
    Draw("catalog-small",400,448);
    ui.Get<TextBox>("SearchApps").Text="Missing";
    found.SelectedIndex=0;
    Check(ui.Get<Button>("Confirm").IsEnabled && (string)ui.Get<Button>("Confirm").Content=="手动选择 EXE");
    ui.Get<TextBox>("SearchApps").Text="Example";
    found.SelectedIndex=0;
    Check(ui.Get<Button>("Confirm").IsEnabled && (string)ui.Get<Button>("Confirm").Content=="从目录选择 EXE");
    ui.Get<TextBox>("SearchApps").Text="ChatGPT";
    Check(found.Items.Count==1 && found.Items[0]==chat);
    found.SelectedIndex=0;
    Check(ui.Get<Button>("Confirm").IsEnabled);
    Draw("catalog-chatgpt-small",400,448);
    Draw("catalog-chatgpt",810,716);
    Press("Confirm");
    Check(ui.Get<TextBlock>("AppPath").Text=="ChatGPT.exe" && ui.Get<StackPanel>("Picker").Visibility==Visibility.Visible);
    Press("Discover");
    ui.Get<TextBox>("SearchApps").Text="没有这样的应用";
    Check(found.Items.Count==0 && ui.Get<TextBlock>("NoApps").Visibility==Visibility.Visible);
    ui.Get<TextBox>("SearchApps").Text="火狐";
    Check(found.Items.Count==1);
    found.SelectedIndex=0;
    Check(ui.Get<Button>("Confirm").IsEnabled);
    Draw("catalog-search",810,716);
    Check(ui.Get<TextBox>("SearchApps").TranslatePoint(new Point(),ui.Get<Grid>("Root")).Y==searchTop);
    Press("Confirm");
    Check(ui.Get<TextBlock>("AppPath").Text=="firefox.exe" && ui.Get<StackPanel>("Picker").Visibility==Visibility.Visible);
    Press("Discover");Press("BackToPicker");
    Check(ui.Get<TextBlock>("AppPath").Text=="firefox.exe");
    ui.ChooseApp(@"C:\Program Files\Mozilla Firefox\firefox.exe");
    ui.Get<RadioButton>("OnlyHome").IsChecked=true;
    Check(ui.Get<StackPanel>("ProfilePanel").Visibility==Visibility.Visible);
    Draw("firefox",810,760);
    Draw("firefox-small",400,448);
    Press("Confirm");
    Check(ui.Get<TextBlock>("Problem").Text.Contains("prefs.js"));
    Press("Cancel");
    var active=new State{mode="global",enabled=true,ready=true,active="global",synced=true,rev=1,
        profile=new Endpoint{server="gateway.example",port="8888",type="https"},
        apps=new[]{new Binding{path=@"C:\Tools\Sample.exe",policy="original"}}};
    ui.Draw(active);
    Check(!ui.Get<Button>("Edit").IsEnabled && ui.Get<StackPanel>("Rows").Children.Count==1);
    ui.Get<UIElement>("Knob").RenderTransform.SetValue(TranslateTransform.XProperty,28.0);
    ((TranslateTransform)ui.Get<UIElement>("Knob").RenderTransform).BeginAnimation(TranslateTransform.XProperty,null);
    Draw("active",810,716);
    Press("Details");
    Check((string)ui.Get<Button>("Confirm").Content=="重新应用");
    Press("Cancel");
    active.callbackReady=true;
    ui.Draw(active);
    Press("Details");
    Check(ui.Get<TextBlock>("Subtitle").Text.Contains("localhost 规则已加载"));
    Check((string)ui.Get<Button>("Confirm").Content=="知道了");
    Press("Cancel");
    var guard=new State{mode="rule",enabled=true,ready=true,active="off",locked=true,hasProcessGuard=true,guarded=true,
        message="已拒绝 Clash 识别到的仅住宅应用连接。请核对前置节点，在运行详情重新应用。",
        profile=active.profile,apps=new[]{new Binding{path=@"C:\Tools\Sample.exe",policy="residential",adapter="process"}}};
    ui.Draw(guard);
    Check(ui.Get<TextBlock>("Heading").Text=="已阻断");
    Draw("guard",610,760);
    Press("Details");
    Check((string)ui.Get<Button>("Confirm").Content=="重新应用");
    Draw("guard-details",400,448);
    Press("Cancel");
    guard.enabled=false;
    ui.Draw(guard);
    Press("Details");
    Check((string)ui.Get<Button>("Confirm").Content=="应用保护");
    Press("Cancel");
    ui.Draw(new State{mode="rule",active="off",hasProcessGuard=true,profile=active.profile,apps=guard.apps,
        message="无法确认阻断，请暂停仅住宅应用。请检查 Clash 控制接口。"});
    Check(ui.Get<TextBlock>("Heading").Text=="待确认");
    Draw("guard-unknown",400,650);
    ui.Draw(new State{mode="rule",enabled=true,ready=true,active="rule",synced=true,rev=3,
       profile=active.profile,firefoxStatus="最近核验 14:30:00",
       apps=new[]{new Binding{path=@"C:\Program Files\Mozilla Firefox\firefox.exe",directory=@"Profiles\example.default-release",adapter="firefox",policy="residential"}}});
    Draw("firefox-active",810,716);
    active.rev=2;active.profile.server="gateway-0123456789-12345678901234567890123456789.longname.example";
    active.apps[0].path=@"C:\Program Files\Test\Another folder\一个带非常长的文件名的测试应用程序.exe";
    ui.Draw(active);
    Draw("narrow",400,800);
    ui.Draw(s);
    Press("Edit");
    ui.Get<TextBox>("Server").Text="gateway.example";
    ui.Get<TextBox>("Port").Text="3128";
    ui.Get<TextBox>("User").Text="离线演示";
    ui.Get<PasswordBox>("Secret").Password="fixture";
    ui.Get<Border>("Sheet").BeginAnimation(UIElement.OpacityProperty,null);
    Draw("edit",810,760);
    Draw("config",710,518);
    Draw("small",400,448);
    var scroll=ui.Get<ScrollViewer>("BodyScroll");
    var caption=ui.Get<Button>("Cancel");
    var confirm=ui.Get<Button>("Confirm");
    Check(scroll.ScrollableHeight>0 && caption.Focusable && confirm.IsEnabled);
    var headerTop=caption.TranslatePoint(new Point(),ui.Get<Grid>("Root")).Y;
    var bottom=confirm.TranslatePoint(new Point(),ui.Get<Grid>("Root")).Y;
    scroll.ScrollToBottom();
    ui.Get<Grid>("Root").UpdateLayout();
    Draw("small-bottom",400,448);
    Check(scroll.VerticalOffset>0);
    Check(caption.TranslatePoint(new Point(),ui.Get<Grid>("Root")).Y==headerTop);
    Check(confirm.TranslatePoint(new Point(),ui.Get<Grid>("Root")).Y==bottom);
    Check(ui.Get<TextBox>("Server").TabIndex<ui.Get<TextBox>("Port").TabIndex);
    Check(ui.Get<PasswordBox>("Secret").TabIndex<confirm.TabIndex);
    Press("Cancel");
    Check(ui.Get<ScrollViewer>("PageScroll").VerticalScrollBarVisibility==ScrollBarVisibility.Auto);
    Console.WriteLine("WPF controls OK");
 }
}
