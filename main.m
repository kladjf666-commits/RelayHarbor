#import <Cocoa/Cocoa.h>
#include <arpa/inet.h>
#include <sys/stat.h>
#include <sys/file.h>
#include <fcntl.h>
#include <unistd.h>
#include <errno.h>

static NSString *gatewayStatus(NSString *directory) {
 NSString *path=[directory stringByAppendingPathComponent:@"gateway.lock"];
 int fd=open(path.fileSystemRepresentation,O_RDONLY|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC);
 if(fd<0)return @"offline";
 struct stat info;
 char buf[16]={0};
 if(fstat(fd,&info)==0 && S_ISREG(info.st_mode) && info.st_uid==getuid()
     && flock(fd,LOCK_SH|LOCK_NB)<0 && errno==EWOULDBLOCK) {
     if(read(fd,buf,sizeof(buf)-1)<0)buf[0]=0;
 }
 close(fd);
 if(strcmp(buf,"ready")==0)return @"ready";
 return strcmp(buf,"conflict")==0?@"conflict":@"offline";
}

static NSArray<NSString*> *chromeArguments(void) {
 return @[@"--disable-quic",@"--proxy-server=http://127.0.0.1:18758",
          @"--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
          @"--force-webrtc-ip-handling-policy=disable_non_proxied_udp",@"--restore-last-session"];
}

@interface Panel:NSObject<NSApplicationDelegate,NSTextFieldDelegate>{
 NSString *policyPath; NSTextField *explain,*binfo;
 NSWindow *win; NSSwitch *toggle,*independent; NSPopUpButton *kind,*route;
 NSString *front,*queuedAction;
 NSTextField *host,*port,*user,*pass,*status,*note;
 NSString *file,*state; NSDictionary *saved; BOOL dirty,busy,knownPolicy;
}
@end
@implementation Panel
-(NSTextField*)label:(NSString*)s at:(int)x y:(int)y size:(int)size {
 NSTextField *t=[NSTextField labelWithString:s];t.frame=NSMakeRect(x,y,494-x,24);
 t.cell.usesSingleLineMode=YES;
 t.lineBreakMode=NSLineBreakByTruncatingTail;
 t.font=[NSFont systemFontOfSize:size weight:size>16?NSFontWeightSemibold:NSFontWeightRegular];
 if(size<14)t.textColor=NSColor.secondaryLabelColor;
 [win.contentView addSubview:t];return t;
}
-(NSTextField*)field:(NSString*)title y:(int)y hint:(NSString*)hint secure:(BOOL)secure {
 [self label:title at:28 y:y+1 size:14];
 NSTextField *f=secure?[NSSecureTextField new]:[NSTextField new];
 f.frame=NSMakeRect(127,y,360,29);f.font=[NSFont systemFontOfSize:15];f.placeholderString=hint;
 f.delegate=self;f.cell.usesSingleLineMode=YES;f.cell.scrollable=YES;
 [f setAccessibilityLabel:title];[win.contentView addSubview:f];return f;
}
-(void)render {
 BOOL global=[state isEqual:@"global_on"];
 BOOL on=global||[state isEqual:@"on"];
 BOOL pending=[state isEqual:@"pending"]||[state isEqual:@"bypass"];
 BOOL ready=on||[state isEqual:@"off"]||[state isEqual:@"browser_only"];
 toggle.state=(on||pending)?NSControlStateValueOn:NSControlStateValueOff;
 toggle.enabled=!busy&&(on||pending||(ready&&!dirty&&saved!=nil));
 route.enabled=!busy&&ready&&!dirty;
 if(on)[route selectItemAtIndex:global?1:0];
 status.stringValue=on?@"已启用规则分流 · 各代理策略沿用原节点，直连和拦截不变":@"已关闭 · 使用 Clash 原有模式和节点";
 if([state isEqual:@"browser_only"])status.stringValue=@"已关闭 · 其他应用按原规则联网，保留浏览器住宅入口";
 if(global)status.stringValue=[@"已启用全局代理 · 前置为 " stringByAppendingString:front?:@""];
 if(!ready)status.stringValue=@"无法读取状态，请检查 Clash 和本机控制接口";
 if([state isEqual:@"mode"])status.stringValue=@"请将 Clash 切回「规则」模式，在助手中选择分流方式";
 if([state isEqual:@"legacy"])status.stringValue=@"检测到旧版住宅出口，请重载 Clash 本地配置";
 if([state isEqual:@"unsupported"])status.stringValue=@"无法识别订阅目标，请检查记忆选择和住宅配置";
 if([state isEqual:@"stale"])status.stringValue=@"订阅正在更新，请稍后重试";
 if([state isEqual:@"pending"])status.stringValue=@"住宅未生效 · 正在等待订阅适配，可关闭开关取消";
 if([state isEqual:@"bypass"])status.stringValue=@"住宅未生效 · 请将 Clash 切回规则模式";
 status.toolTip=status.stringValue;
 [self updateBrowserStatus];
 status.textColor=ready?(on?NSColor.systemBlueColor:NSColor.secondaryLabelColor):NSColor.systemOrangeColor;
}
-(void)sync:(NSString*)action {
 BOOL change=![action isEqual:@"read"];
 if(busy){
    if(change){queuedAction=[action copy];toggle.enabled=NO;route.enabled=NO;}
    return;
 }
 busy=YES;
 if(change){toggle.enabled=NO;route.enabled=NO;status.stringValue=@"正在切换住宅出口…";}
 dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0),^{
   NSTask *task=[NSTask new];task.executableURL=[NSURL fileURLWithPath:@"/usr/bin/python3"];
   NSString *script=[[NSBundle mainBundle] pathForResource:@"control" ofType:@"py"];
   if(script)task.arguments=@[@"-I",script,change?action:@"panel"];
   NSPipe *pipe=[NSPipe pipe];task.standardOutput=pipe;
   NSString *result=@"missing";
   if(script&&[task launchAndReturnError:nil]){
      NSData *data=[pipe.fileHandleForReading readDataToEndOfFile];[task waitUntilExit];
      if(task.terminationStatus==0)result=[[[NSString alloc]initWithData:data encoding:NSUTF8StringEncoding] stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
   }
   if(!result.length)result=@"missing";
   dispatch_async(dispatch_get_main_queue(),^{
      NSRange sep=[result rangeOfString:@"|"];
      self->front=sep.location==NSNotFound?@"":[result substringFromIndex:sep.location+1];
      self->state=sep.location==NSNotFound?result:[result substringToIndex:sep.location];
      self->busy=NO;
      if(self->queuedAction){
         NSString *next=self->queuedAction;self->queuedAction=nil;
         [self sync:next];return;
      }
      [self showPolicy];[self render];
      NSString *expected=[action isEqual:@"global"]?@"global_on":([action isEqual:@"rule"]?@"on":@"off");
      if(change&&!self->dirty){self->note.stringValue=@"已更新出口设置。已有连接可能需要刷新。";self->note.textColor=NSColor.secondaryLabelColor;}
      if(change&&![self->state isEqual:expected]&&!([action isEqual:@"off"]&&[self->state isEqual:@"browser_only"])){self->note.stringValue=@"切换未完成，请检查 Clash 配置后重试。";self->note.textColor=NSColor.systemRedColor;}
   });
 });
}
-(void)change:(id)sender {
 if(sender==route&&toggle.state!=NSControlStateValueOn)return;
 [self sync:toggle.state==NSControlStateValueOn?(route.indexOfSelectedItem==1?@"global":@"rule"):@"off"];
}
-(void)edit:(id)sender {
 dirty=YES;
 if(sender==host||sender==port||sender==kind||sender==user)pass.stringValue=@"";
 note.stringValue=@"尚未保存。请先关闭两个开关，再保存并按需重开。";note.textColor=NSColor.systemOrangeColor;
 [self render];
}
-(void)controlTextDidChange:(NSNotification*)n {[self edit:n.object];}
-(void)restore:(id)sender {
 [kind selectItemWithTitle:[saved[@"type"] uppercaseString]?:@"HTTP"];
 host.stringValue=saved[@"server"]?:@"";port.stringValue=[saved[@"port"] stringValue]?:@"";
 user.stringValue=saved[@"username"]?:@"";pass.stringValue=saved[@"password"]?:@"";
 dirty=NO;note.stringValue=saved?@"已载入本机配置。更换服务器后请重新填写密码。":@"请先填写并保存住宅代理信息。";
 note.textColor=NSColor.secondaryLabelColor;[self render];
}
-(BOOL)canSave {
 return !busy&&independent.state==NSControlStateValueOff&&
     ![@[@"legacy",@"on",@"global_on",@"pending",@"bypass",@"browser_only"] containsObject:state?:@""];
}
-(void)save:(id)sender {
 NSString *h=[host.stringValue stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
 NSString *u=user.stringValue,*p=pass.stringValue,*type=kind.titleOfSelectedItem.lowercaseString;
 NSInteger n=port.integerValue;
 note.textColor=NSColor.systemRedColor;
 struct in6_addr v6;
 if([h hasPrefix:@"["]&&[h hasSuffix:@"]"])h=[h substringWithRange:NSMakeRange(1,h.length-2)];
 if(!h.length||h.length>253||(![[NSPredicate predicateWithFormat:@"SELF MATCHES %@",@"[A-Za-z0-9-]+(\\.[A-Za-z0-9-]+)*"] evaluateWithObject:h]&&inet_pton(AF_INET6,h.UTF8String,&v6)!=1)){
 note.stringValue=@"请填写 IP 或域名，不要包含协议和端口。";return;}
 if(busy){note.stringValue=@"正在同步状态，请稍后再保存。";return;}
 if(![self canSave]){note.stringValue=@"请先关闭两个开关，等旧住宅出口停止后再保存。";return;}
 if(n<1||n>65535||![[NSPredicate predicateWithFormat:@"SELF MATCHES %@",@"[0-9]{1,5}"] evaluateWithObject:port.stringValue]){
 note.stringValue=@"端口应为 1 至 65535 的整数。";return;}
 if((u.length==0)!=(p.length==0)){note.stringValue=@"账号和密码请同时填写，免认证时两项都留空。";return;}
 if([type isEqual:@"socks5"]?([u lengthOfBytesUsingEncoding:NSUTF8StringEncoding]>255||[p lengthOfBytesUsingEncoding:NSUTF8StringEncoding]>255):[u containsString:@":"]){
 note.stringValue=@"请检查账号格式或密码长度。";return;}
 NSDictionary *obj=@{@"type":type,@"server":h,@"port":@(n),@"username":u,@"password":p};
 NSError *err=nil;
 NSData *data=[NSJSONSerialization dataWithJSONObject:obj options:0 error:&err];
 if(!data||![data writeToFile:file options:NSDataWritingAtomic error:&err]){
    note.stringValue=@"保存失败，请检查本机配置目录和写入权限。原设置未替换。";return;
 }
 saved=obj;[self restore:nil];note.textColor=NSColor.systemGreenColor;note.stringValue=@"已保存。请按需开启住宅出口或浏览器独立代理。";
}
-(void)updateBrowserStatus {
 BOOL enabled=independent.state==NSControlStateValueOn;
 NSString *service=gatewayStatus(policyPath.stringByDeletingLastPathComponent);
 BOOL ready=[service isEqual:@"ready"];
 BOOL available=[@[@"global_on",@"on",@"browser_only"] containsObject:state?:@""];
 NSString *message;
 BOOL migrating=[state isEqual:@"legacy"]&&[NSFileManager.defaultManager fileExistsAtPath:
    [policyPath.stringByDeletingLastPathComponent stringByAppendingPathComponent:@"legacy-gateway.pid"]];
 independent.enabled=!migrating;
 if(migrating)message=@"旧版中转仍在使用。请重载 Clash 本地配置后再开启新版。";
 else if(!knownPolicy)message=@"策略文件缺失或无效，浏览器请求将被阻断。";
 else if(!ready)message=[service isEqual:@"conflict"]?@"18758 端口被占用，无法接入。请暂停浏览器访问。":@"浏览器后台未就绪，无法确认接入。请检查后台服务。";
 else if(!enabled)message=@"独立代理已关闭。已接入的浏览器跟随 Clash，可能直连。";
 else if(!available)message=@"等待住宅入口，接入的请求核验失败时会被阻断。";
 else message=@"本机入口已监听。仅接入的请求逐条核验，未确认当前窗口。";
 explain.stringValue=message;explain.toolTip=message;
 explain.textColor=(!knownPolicy||!ready||(enabled&&!available))?NSColor.systemOrangeColor:NSColor.secondaryLabelColor;
}
-(void)showPolicy {
 NSString *v=[NSString stringWithContentsOfFile:policyPath encoding:NSUTF8StringEncoding error:nil];
 v=[v stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
 BOOL enabled=[v isEqual:@"home-auto"]||[v isEqual:@"home-strict"]||[v isEqual:@"strict-clash"];
 knownPolicy=enabled||[@[@"off",@"strict",@"auto"] containsObject:v?:@""];
 independent.state=enabled?NSControlStateValueOn:NSControlStateValueOff;
 [self updateBrowserStatus];

 for(NSView *view in win.contentView.subviews){
  if(![view isKindOfClass:NSButton.class]||view.tag<101||view.tag>102)continue;
  ((NSButton*)view).title=view.tag==102?(enabled?@"独立启动 Firefox":@"正常启动 Firefox"):@"接入 Chrome";
 }
}
-(BOOL)configureFirefox:(NSString*)profile {
 NSString *script=[[policyPath stringByDeletingLastPathComponent] stringByAppendingPathComponent:@"firefox_prefs.py"];
 NSTask *task=[NSTask new];task.executableURL=[NSURL fileURLWithPath:@"/usr/bin/python3"];
 NSString *action=independent.state==NSControlStateValueOn?@"on":@"off";
 task.arguments=profile?@[@"-I",script,action,profile]:@[@"-I",script,@"restore"];
 if(![task launchAndReturnError:nil])return NO;
 [task waitUntilExit];return task.terminationStatus==0;
}
-(void)policyChanged:(id)sender {
 BOOL enabled=independent.state==NSControlStateValueOn;
 if(enabled&&(!saved||dirty)){[self showPolicy];binfo.stringValue=@"请先填写并保存住宅代理。";return;}
 NSString *value=enabled?@"strict-clash":@"off";
 NSError *err=nil;
 [value writeToFile:policyPath atomically:YES encoding:NSUTF8StringEncoding error:&err];
 [self showPolicy];
 binfo.stringValue=err?@"策略保存失败，已恢复上次设置。":enabled?@"已申请独立代理。请确认浏览器从此处接入，并等待入口就绪。":@"已关闭独立代理，请刷新已接入的页面。";
 if(!err&&!enabled&&![NSRunningApplication runningApplicationsWithBundleIdentifier:@"org.mozilla.firefox"].count&&![self configureFirefox:nil])
  binfo.stringValue=@"请彻底退出 Firefox，再点击正常启动以恢复原配置。";
}
-(NSString*)firefoxProfile {
 NSFileManager *fm=NSFileManager.defaultManager;
 NSString *base=[NSHomeDirectory() stringByAppendingPathComponent:@"Library/Application Support/Firefox"];
 NSString *ini=[NSString stringWithContentsOfFile:[base stringByAppendingPathComponent:@"installs.ini"] encoding:NSUTF8StringEncoding error:nil];
 NSMutableSet *found=[NSMutableSet set];
 for(NSString *s in [ini componentsSeparatedByCharactersInSet:NSCharacterSet.newlineCharacterSet]){
    if(![s hasPrefix:@"Default="])continue;
    NSString *p=[s substringFromIndex:8];
    if(!p.isAbsolutePath)p=[base stringByAppendingPathComponent:p];
    if([fm fileExistsAtPath:[p stringByAppendingPathComponent:@"prefs.js"]])[found addObject:p];
 }
 if(found.count==1)return found.anyObject;
 NSOpenPanel *chooser=[NSOpenPanel openPanel];chooser.canChooseFiles=NO;chooser.canChooseDirectories=YES;
 chooser.allowsMultipleSelection=NO;chooser.prompt=@"配置此用户目录";
 chooser.message=@"请选择 Firefox 当前配置目录（含 prefs.js，一般以 .default-release 结尾）。";
 chooser.directoryURL=[NSURL fileURLWithPath:[base stringByAppendingPathComponent:@"Profiles"] isDirectory:YES];
 if([chooser runModal]!=NSModalResponseOK)return nil;
 NSString *selected=chooser.URL.path;
 if(![fm fileExistsAtPath:[selected stringByAppendingPathComponent:@"prefs.js"]])return nil;
 return selected;
}
-(void)startBrowser:(NSButton*)sender {
 [self showPolicy];
 BOOL enabled=independent.state==NSControlStateValueOn;
 if(enabled&&(!saved||dirty)){binfo.stringValue=@"请先保存住宅代理配置。";return;}
 BOOL ff=sender.tag==102;
 NSString *bid=ff?@"org.mozilla.firefox":@"com.google.Chrome";
 if(!knownPolicy||((enabled||!ff)&&![gatewayStatus(policyPath.stringByDeletingLastPathComponent) isEqual:@"ready"])){
   binfo.stringValue=@"本机入口不可用，未启动浏览器。";return;
 }
 NSURL *app=[NSWorkspace.sharedWorkspace URLForApplicationWithBundleIdentifier:bid];
 if(!app){binfo.stringValue=@"未找到浏览器，请确认已安装。";return;}
 if([NSRunningApplication runningApplicationsWithBundleIdentifier:bid].count){
   binfo.stringValue=ff?@"请先用 ⌘Q 退出 Firefox，再启动。":@"请先用 ⌘Q 退出 Chrome，再启动。";return;
 }
 NSWorkspaceOpenConfiguration *c=[NSWorkspaceOpenConfiguration configuration];
 if(ff){
   NSString *profile=[self firefoxProfile];
   if(!profile||![self configureFirefox:profile]){binfo.stringValue=@"未写入 Firefox 配置，请检查目录和访问权限。";return;}
   c.arguments=@[@"-profile",profile];
 }else{
   c.arguments=chromeArguments();
 }
 [NSWorkspace.sharedWorkspace openApplicationAtURL:app configuration:c completionHandler:^(NSRunningApplication *running,NSError *err){
   dispatch_async(dispatch_get_main_queue(),^{
    self->binfo.stringValue=err?@"启动失败，请检查应用权限。":(!enabled&&ff)?@"已按原有设置启动，断网策略不生效。":ff?@"Firefox 已配置。代理设置保存在所选的用户目录。":@"已请求启动 Chrome，请在 chrome://version 核对代理参数。";
   });
 }];
}
-(void)addBrowserSettings {
 for(NSView *view in win.contentView.subviews){
   NSRect f=view.frame;f.origin.y+=213;view.frame=f;
 }
 NSBox *sep=[NSBox new];sep.boxType=NSBoxSeparator;sep.frame=NSMakeRect(28,215,458,1);[win.contentView addSubview:sep];
 [self label:@"浏览器独立代理" at:28 y:169 size:17];
 independent=[[NSSwitch alloc]initWithFrame:NSMakeRect(165,165,50,30)];
 independent.target=self;independent.action=@selector(policyChanged:);
 [independent setAccessibilityLabel:@"浏览器独立代理"];[win.contentView addSubview:independent];
 [self label:@"仅住宅出口 · 失败即断网" at:240 y:169 size:14];
 explain=[self label:@"" at:28 y:130 size:13];
 for(int i=0;i<2;i++){
   NSButton *button=[NSButton buttonWithTitle:i?@"正常启动 Firefox":@"正常启动 Chrome" target:self action:@selector(startBrowser:)];
   button.frame=NSMakeRect(22+i*236,85,234,37);button.tag=i+101;[win.contentView addSubview:button];
 }
 [self showPolicy];
 binfo=[self label:@"首次接入请用 ⌘Q 退出浏览器后从这里启动。切开关无需重启。" at:28 y:48 size:12];
 [self label:@"保持 Clash 规则模式。独立开关只管已接入的浏览器，不改变其他应用。" at:28 y:23 size:12];
}
-(void)applicationDidFinishLaunching:(NSNotification*)n {
 NSString *root=[NSHomeDirectory() stringByAppendingPathComponent:@"Library/Application Support/"];
 NSString *dir=[root stringByAppendingPathComponent:@"Firefox Oregon Relay/browser-switch/"];
 policyPath=[dir stringByAppendingPathComponent:@"browser-mode"];
 file=[dir stringByAppendingPathComponent:@"residential.json"];
 NSData *d=[NSData dataWithContentsOfFile:file];
 if(d)saved=[NSJSONSerialization JSONObjectWithData:d options:0 error:nil];
 else {
 d=[NSData dataWithContentsOfFile:[root stringByAppendingPathComponent:@"io.github.clash-verge-rev.clash-verge-rev/oregon-private/node.yaml"]];
 if(d)saved=[[[NSJSONSerialization JSONObjectWithData:d options:0 error:nil]objectForKey:@"proxies"]firstObject];
 }
 NSMenu *bar=[NSMenu new]; NSMenu *m=[NSMenu new];
 [bar addItemWithTitle:@"助手" action:nil keyEquivalent:@""].submenu=m;
 [m addItemWithTitle:@"退出住宅 IP 助手" action:@selector(terminate:) keyEquivalent:@"q"];
 NSMenu *e=[[NSMenu alloc]initWithTitle:@"编辑"];[bar addItemWithTitle:@"编辑" action:nil keyEquivalent:@""].submenu=e;
 [e addItemWithTitle:@"撤销" action:@selector(undo:) keyEquivalent:@"z"];
 [e addItemWithTitle:@"剪切" action:@selector(cut:) keyEquivalent:@"x"];
 [e addItemWithTitle:@"复制" action:@selector(copy:) keyEquivalent:@"c"];
 [e addItemWithTitle:@"粘贴" action:@selector(paste:) keyEquivalent:@"v"];
 [e addItemWithTitle:@"全选" action:@selector(selectAll:) keyEquivalent:@"a"];NSApp.mainMenu=bar;
 [self buildWindow];
 [self sync:@"read"];
 [NSTimer scheduledTimerWithTimeInterval:5 repeats:YES block:^(NSTimer*t){
    if((self->win.occlusionState&NSWindowOcclusionStateVisible)&&!self->busy)[self sync:@"read"];
 }];
 [win center];[win makeKeyAndOrderFront:nil];[NSApp activateIgnoringOtherApps:YES];
}
-(void)buildWindow {
 win=[[NSWindow alloc]initWithContentRect:NSMakeRect(0,0,516,703) styleMask:NSWindowStyleMaskTitled|NSWindowStyleMaskClosable|NSWindowStyleMaskMiniaturizable backing:NSBackingStoreBuffered defer:NO];
 win.title=@"住宅 IP 助手";win.releasedWhenClosed=NO;
 [self label:@"使用住宅 IP" at:28 y:438 size:20];
 route=[[NSPopUpButton alloc]initWithFrame:NSMakeRect(223,434,195,30) pullsDown:NO];
 [route addItemsWithTitles:@[@"遵循 Clash 规则",@"全局代理"]];route.target=self;route.action=@selector(change:);
 [route setAccessibilityLabel:@"住宅出口分流方式"];[win.contentView addSubview:route];
 toggle=[[NSSwitch alloc]initWithFrame:NSMakeRect(436,433,52,30)];toggle.target=self;toggle.action=@selector(change:);[toggle setAccessibilityLabel:@"使用住宅 IP"];[win.contentView addSubview:toggle];
 status=[self label:@"" at:28 y:405 size:14];
 NSBox *line=[NSBox new];line.boxType=NSBoxSeparator;line.frame=NSMakeRect(28,388,458,1);[win.contentView addSubview:line];
 [self label:@"代理协议" at:28 y:343 size:14];
 kind=[[NSPopUpButton alloc]initWithFrame:NSMakeRect(123,340,368,31) pullsDown:NO];
 [kind addItemsWithTitles:@[@"HTTP",@"HTTPS",@"SOCKS5"]];kind.target=self;kind.action=@selector(edit:);[win.contentView addSubview:kind];
 host=[self field:@"服务器" y:297 hint:@"住宅代理 IP 或域名" secure:NO];
 port=[self field:@"端口" y:254 hint:@"代理商提供的端口" secure:NO];
 user=[self field:@"用户名" y:211 hint:@"免认证时留空" secure:NO];
 pass=[self field:@"密码" y:168 hint:@"免认证时留空" secure:YES];
 note=[self label:@"" at:28 y:131 size:13];
 NSButton *reset=[NSButton buttonWithTitle:@"撤销修改" target:self action:@selector(restore:)];
 reset.frame=NSMakeRect(259,89,110,34);[win.contentView addSubview:reset];
 NSButton *save=[NSButton buttonWithTitle:@"保存配置" target:self action:@selector(save:)];
 save.frame=NSMakeRect(374,89,117,34);save.keyEquivalent=@"\r";[win.contentView addSubview:save];
 [self label:@"在 Clash 选节点，开启后保持规则模式。在此切换分流，住宅仅支持 TCP。" at:28 y:46 size:12];
 [self label:@"切换订阅后后台会重新适配，确认状态前请暂停敏感访问。" at:28 y:22 size:12];
 [self addBrowserSettings];[self restore:nil];
}
-(BOOL)applicationShouldTerminateAfterLastWindowClosed:(NSApplication*)app{return YES;}
@end
int main(void){@autoreleasepool{umask(0077);[NSApplication sharedApplication];Panel *p=[Panel new];NSApp.delegate=p;[NSApp setActivationPolicy:NSApplicationActivationPolicyRegular];[NSApp run];}return 0;}
