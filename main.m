#import <Cocoa/Cocoa.h>
#include <arpa/inet.h>
#include <sys/stat.h>
@interface Panel:NSObject<NSApplicationDelegate,NSTextFieldDelegate>{
 NSString *policyPath; NSPopUpButton *policy; NSTextField *explain,*binfo;
 NSWindow *win; NSSwitch *toggle; NSPopUpButton *kind;
 NSTextField *host,*port,*user,*pass,*status,*note;
 NSString *file,*state; NSDictionary *saved; BOOL dirty,busy;
}
@end
@implementation Panel
-(NSTextField*)label:(NSString*)s at:(int)x y:(int)y size:(int)size {
 NSTextField *t=[NSTextField labelWithString:s];t.frame=NSMakeRect(x,y,494-x,24);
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
 NSString *generated=[NSHomeDirectory() stringByAppendingPathComponent:@"Library/Application Support/io.github.clash-verge-rev.clash-verge-rev/clash-verge.yaml"];
 BOOL pending=![[NSString stringWithContentsOfFile:generated encoding:NSUTF8StringEncoding error:nil] containsString:@"residential-global"];
 BOOL global=[state hasPrefix:@"global_"];
 BOOL on=[state isEqual:@"on"]||[state isEqual:@"global_on"];
 BOOL ready=on||[state isEqual:@"off"]||[state isEqual:@"global_off"];
 toggle.state=on?NSControlStateValueOn:NSControlStateValueOff;
 toggle.enabled=!busy&&ready&&(on||(!dirty&&saved!=nil));
 status.stringValue=on?@"已开启   ·   代理规则 → Clash 节点 → 住宅 IP":@"已关闭   ·   使用订阅原有节点";
 if(global)status.stringValue=on?@"已开启（全局） · Clash 接管的 TCP 走住宅 IP":@"已关闭（全局） · 使用 Clash 的 GLOBAL 选择";
 if(!ready)status.stringValue=[state isEqual:@"mode"]?@"请在 Clash Verge 选择「规则」或「全局」模式":@"请在 Clash Verge 重新加载订阅配置";
 if(pending&&ready)status.stringValue=on?@"住宅已开启 · 请重载 Clash 配置以启用新版出口控制":@"住宅已关闭 · 请重载 Clash 配置以启用新版出口控制";
 status.textColor=ready&&!pending?(on?NSColor.systemBlueColor:NSColor.secondaryLabelColor):NSColor.systemOrangeColor;
}
-(void)sync:(NSString*)action {
 if(busy){if(![action isEqual:@"read"]){dispatch_after(dispatch_time(DISPATCH_TIME_NOW,200*NSEC_PER_MSEC),dispatch_get_main_queue(),^{[self sync:action];});toggle.enabled=NO;}return;}
 busy=YES;
 BOOL change=![action isEqual:@"read"];
 if(change){toggle.enabled=NO;status.stringValue=@"正在切换 Clash 出口…";}
 dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0),^{
   NSTask *task=[NSTask new];task.executableURL=[NSURL fileURLWithPath:@"/usr/bin/python3"];
   task.arguments=@[@"-I",[[NSBundle mainBundle] pathForResource:@"control" ofType:@"py"],action];
   NSPipe *pipe=[NSPipe pipe];task.standardOutput=pipe;
   NSString *result=@"missing";
   if([task launchAndReturnError:nil]){
      NSData *data=[pipe.fileHandleForReading readDataToEndOfFile];[task waitUntilExit];
      result=[[[NSString alloc]initWithData:data encoding:NSUTF8StringEncoding] stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
   }
   dispatch_async(dispatch_get_main_queue(),^{
      self->busy=NO;self->state=result;[self render];
      if(change&&![action isEqual:result]&&![result isEqual:[@"global_" stringByAppendingString:action]]){self->note.stringValue=@"切换未完成，请检查 Clash 配置后重试。";self->note.textColor=NSColor.systemRedColor;}
   });
 });
}
-(void)change:(id)sender {
 [self sync:toggle.state==NSControlStateValueOn?@"on":@"off"];
}
-(void)edit:(id)sender {
 dirty=YES;
 if(sender==host||sender==port||sender==kind||sender==user)pass.stringValue=@"";
 note.stringValue=@"尚未保存。保存后对新连接生效。";note.textColor=NSColor.systemOrangeColor;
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
-(void)save:(id)sender {
 NSString *h=[host.stringValue stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
 NSString *u=user.stringValue,*p=pass.stringValue,*type=kind.titleOfSelectedItem.lowercaseString;
 NSInteger n=port.integerValue;
 note.textColor=NSColor.systemRedColor;
 struct in6_addr v6;
 if([h hasPrefix:@"["]&&[h hasSuffix:@"]"])h=[h substringWithRange:NSMakeRange(1,h.length-2)];
 if(!h.length||h.length>253||(![[NSPredicate predicateWithFormat:@"SELF MATCHES %@",@"[A-Za-z0-9-]+(\\.[A-Za-z0-9-]+)*"] evaluateWithObject:h]&&inet_pton(AF_INET6,h.UTF8String,&v6)!=1)){
 note.stringValue=@"请填写 IP 或域名，不要包含协议和端口。";return;}
 if(n<1||n>65535||![[NSPredicate predicateWithFormat:@"SELF MATCHES %@",@"[0-9]{1,5}"] evaluateWithObject:port.stringValue]){
 note.stringValue=@"端口应为 1 至 65535 的整数。";return;}
 if((u.length==0)!=(p.length==0)){note.stringValue=@"账号和密码请同时填写，免认证时两项都留空。";return;}
 if([type isEqual:@"socks5"]?([u lengthOfBytesUsingEncoding:NSUTF8StringEncoding]>255||[p lengthOfBytesUsingEncoding:NSUTF8StringEncoding]>255):[u containsString:@":"]){
 note.stringValue=@"请检查账号格式或密码长度。";return;}
 NSDictionary *obj=@{@"type":type,@"server":h,@"port":@(n),@"username":u,@"password":p};
 NSError *err=nil;
 NSData *data=[NSJSONSerialization dataWithJSONObject:obj options:0 error:&err];
 if(!data||![data writeToFile:file options:NSDataWritingAtomic error:&err]){[NSApp presentError:err];return;}
 saved=obj;[self restore:nil];note.textColor=NSColor.systemGreenColor;note.stringValue=@"已保存到本机，开关状态保持不变。";
}
-(void)showPolicy {
 NSString *v=[NSString stringWithContentsOfFile:policyPath encoding:NSUTF8StringEncoding error:nil];
 BOOL strict=![[v stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet] isEqual:@"auto"];
 [policy selectItemAtIndex:strict?1:0];
 explain.stringValue=strict?@"遵循 Clash 当前模式。Clash 不可用时停止访问。":@"遵循 Clash 当前模式。仅本地入口不可用时直连，可能暴露 IP。";
}
-(void)policyChanged:(id)sender {
 NSString *value=policy.indexOfSelectedItem==1?@"strict":@"auto";
 NSError *err=nil;
 if(![value writeToFile:policyPath atomically:YES encoding:NSUTF8StringEncoding error:&err])[NSApp presentError:err];
 [self showPolicy];
 binfo.stringValue=err?@"保存失败":@"已保存。两款浏览器通过 18758 接入的旧连接将断开。";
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
-(BOOL)configureFirefox:(NSString*)profile {
 NSString *path=[profile stringByAppendingPathComponent:@"user.js"];
 NSFileManager *fm=NSFileManager.defaultManager;
 NSError *err=nil;
 NSString *s=@"";
 if([fm fileExistsAtPath:path]){
    if(![[fm attributesOfItemAtPath:path error:nil][NSFileType] isEqual:NSFileTypeRegular])return NO;
    s=[NSString stringWithContentsOfFile:path encoding:NSUTF8StringEncoding error:&err];
    if(!s){[NSApp presentError:err];return NO;}
 }
 NSString *begin=@"// BEGIN ResidentialHelper managed proxy",*end=@"// END ResidentialHelper managed proxy";
 NSRange start=[s rangeOfString:begin],finish=[s rangeOfString:end];
 if(start.location!=NSNotFound){
   if(finish.location==NSNotFound||finish.location<start.location)return NO;
   s=[s stringByReplacingCharactersInRange:NSMakeRange(start.location,NSMaxRange(finish)-start.location) withString:@""];
 }
 NSString *prefs=@"user_pref(\"network.proxy.type\", 1);\n"
 "user_pref(\"network.proxy.http\", \"127.0.0.1\");\n"
 "user_pref(\"network.proxy.http_port\", 18758);\n"
 "user_pref(\"network.proxy.ssl\", \"127.0.0.1\");\n"
 "user_pref(\"network.proxy.ssl_port\", 18758);\n"
 "user_pref(\"network.proxy.no_proxies_on\", \"localhost, 127.0.0.1, ::1\");\n"
 "user_pref(\"network.proxy.failover_direct\", false);\n"
 "user_pref(\"network.dns.disablePrefetch\", true);\n"
 "user_pref(\"network.dns.disablePrefetchFromHTTPS\", true);\n"
 "user_pref(\"network.trr.mode\", 5);\n"
 "user_pref(\"media.peerconnection.ice.proxy_only\", true);\n";
 NSString *out=[NSString stringWithFormat:@"%@\n%@\n%@%@\n",[s stringByTrimmingCharactersInSet:NSCharacterSet.newlineCharacterSet],begin,prefs,end];
 NSString *bak=[path stringByAppendingString:@".before-residential-helper"];
 if([fm fileExistsAtPath:path]&&![fm fileExistsAtPath:bak]&&![fm copyItemAtPath:path toPath:bak error:&err]){[NSApp presentError:err];return NO;}
 if(![out writeToFile:path atomically:YES encoding:NSUTF8StringEncoding error:&err]){[NSApp presentError:err];return NO;}
 return YES;
}
-(void)startBrowser:(NSButton*)sender {
 BOOL ff=sender.tag==2;
 NSString *bid=ff?@"org.mozilla.firefox":@"com.google.Chrome";
 NSURL *app=[NSWorkspace.sharedWorkspace URLForApplicationWithBundleIdentifier:bid];
 if(!app){binfo.stringValue=@"未找到浏览器，请确认已安装。";return;}
 if([NSRunningApplication runningApplicationsWithBundleIdentifier:bid].count){
   binfo.stringValue=ff?@"请先用 ⌘Q 退出 Firefox，再点击配置并启动。":@"请先用 ⌘Q 退出 Chrome，再点击配置并启动。";return;
 }
 NSWorkspaceOpenConfiguration *c=[NSWorkspaceOpenConfiguration configuration];
 if(ff){
   NSString *profile=[self firefoxProfile];
   if(!profile||![self configureFirefox:profile]){binfo.stringValue=@"未写入 Firefox 配置，请检查目录和访问权限。";return;}
   c.arguments=@[@"-profile",profile];
 }else{
   c.arguments=@[@"--proxy-server=http://127.0.0.1:18758",@"--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",@"--force-webrtc-ip-handling-policy=disable_non_proxied_udp",@"--restore-last-session"];
 }
 [NSWorkspace.sharedWorkspace openApplicationAtURL:app configuration:c completionHandler:^(NSRunningApplication *running,NSError *err){
   dispatch_async(dispatch_get_main_queue(),^{
    self->binfo.stringValue=err?@"启动失败，请检查应用权限。":ff?@"Firefox 已配置。代理设置保存在所选的用户目录。":@"Chrome 已按专用参数启动。完全退出后请从此处再次启动。";
   });
 }];
}
-(void)addBrowserSettings {
 for(NSView *view in win.contentView.subviews){
   NSRect f=view.frame;f.origin.y+=213;view.frame=f;
 }
 NSBox *sep=[NSBox new];sep.boxType=NSBoxSeparator;sep.frame=NSMakeRect(28,215,458,1);[win.contentView addSubview:sep];
 [self label:@"浏览器代理" at:28 y:169 size:17];
 policy=[[NSPopUpButton alloc]initWithFrame:NSMakeRect(226,165,264,32) pullsDown:NO];
 [policy addItemsWithTitles:@[@"Clash 离线 → 自动直连",@"Clash 离线 → 同步断网"]];
 policy.target=self;policy.action=@selector(policyChanged:);[policy setAccessibilityLabel:@"浏览器断网策略"];[win.contentView addSubview:policy];
 explain=[self label:@"" at:28 y:130 size:13];[self showPolicy];
 for(int i=0;i<2;i++){
   NSButton *button=[NSButton buttonWithTitle:i?@"配置并启动 Firefox":@"配置并启动 Chrome" target:self action:@selector(startBrowser:)];
   button.frame=NSMakeRect(22+i*236,85,234,37);button.tag=i+1;[win.contentView addSubview:button];
 }
 binfo=[self label:@"两款浏览器共用此策略。首次配置前请用 ⌘Q 退出对应浏览器。" at:28 y:48 size:12];
 [self label:@"Chrome 每次从这里启动。Firefox 配置会写入当前用户的 user.js。" at:28 y:23 size:12];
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
 win=[[NSWindow alloc]initWithContentRect:NSMakeRect(0,0,516,703) styleMask:NSWindowStyleMaskTitled|NSWindowStyleMaskClosable|NSWindowStyleMaskMiniaturizable backing:NSBackingStoreBuffered defer:NO];
 win.title=@"住宅 IP 助手";win.releasedWhenClosed=NO;
 [self label:@"使用住宅 IP" at:28 y:438 size:20];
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
 [self label:@"规则模式沿用订阅分流，全局模式统一出口。住宅代理仅支持 TCP。" at:28 y:46 size:12];
 [self label:@"密码保存在当前用户的本地文件中。关闭窗口后，开关仍然有效。" at:28 y:22 size:12];
 [self addBrowserSettings];[self restore:nil];[self sync:@"read"];
 [NSTimer scheduledTimerWithTimeInterval:5 repeats:YES block:^(NSTimer*t){
    if((self->win.occlusionState&NSWindowOcclusionStateVisible)&&!self->busy)[self sync:@"read"];
 }];
 [win center];[win makeKeyAndOrderFront:nil];[NSApp activateIgnoringOtherApps:YES];
}
-(BOOL)applicationShouldTerminateAfterLastWindowClosed:(NSApplication*)app{return YES;}
@end
int main(void){@autoreleasepool{umask(0077);[NSApplication sharedApplication];Panel *p=[Panel new];NSApp.delegate=p;[NSApp setActivationPolicy:NSApplicationActivationPolicyRegular];[NSApp run];}return 0;}
