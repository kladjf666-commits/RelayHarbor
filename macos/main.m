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

// Only pass Chromium switches to browsers with a known launch interface.
// Launch Services can also list URL handlers that aren't full browsers.
static NSString *const firefoxID=@"org.mozilla.firefox";
static NSString *const chromeID=@"com.google.Chrome";
static NSArray *chromiumIDs(void) {
 return @[chromeID,@"com.microsoft.edgemac",@"com.brave.Browser",@"com.vivaldi.Vivaldi",
          @"org.chromium.Chromium",@"com.google.chrome.for.testing",@"com.google.Chrome.beta",@"com.google.Chrome.canary",
          @"com.microsoft.edgemac.Beta",@"com.microsoft.edgemac.Dev"];
}
static BOOL configurable(NSString *bid) {
 return [bid isEqual:firefoxID] || [chromiumIDs() containsObject:bid];
}
static NSArray *modeKeys(void) {return @[@"gateway",@"direct",@"original"];}
static NSString *browserMode(NSDictionary *choices,NSString *bid) {
 if(!configurable(bid))return @"original";
 NSString *choice=choices[bid];
 if(choice)return [modeKeys() containsObject:choice]?choice:nil;
 // Retain previous entry points. Other browsers require explicit opt-in.
 return ([bid isEqual:chromeID]||[bid isEqual:firefoxID])?@"gateway":@"original";
}
static NSArray *launchFlags(NSString *mode) {
 if([mode isEqual:@"gateway"])return chromeArguments();
 if([mode isEqual:@"direct"])return @[@"--no-proxy-server"];
 if([mode isEqual:@"original"])return @[];
 return nil;
}
static NSDictionary *readChoices(NSString *path) {
 if(![NSFileManager.defaultManager fileExistsAtPath:path])return @{};
 NSData *data=[NSData dataWithContentsOfFile:path];
 NSDictionary *choices=data?[NSJSONSerialization JSONObjectWithData:data options:0 error:nil]:nil;
 if(![choices isKindOfClass:NSDictionary.class])return nil;
 for(NSString *bid in choices)if(![modeKeys() containsObject:choices[bid]])return nil;
 return choices;
}
static BOOL saveChoice(NSString *path,NSString *bid,NSString *choice) {
 if(!configurable(bid)||![modeKeys() containsObject:choice])return NO;
 NSMutableDictionary *choices=[readChoices(path) mutableCopy];
 if(!choices)return NO;
 choices[bid]=choice;
 NSData *data=[NSJSONSerialization dataWithJSONObject:choices options:0 error:nil];
 return [data writeToFile:path options:NSDataWritingAtomic error:nil];
}

// Keep the user's profile selection independent of both proxy mode and
// firefox-managed.json (the latter is cleared when restoring preferences).
static NSNumber *profileIdentity(NSString *folder) {
 if(![folder isKindOfClass:NSString.class]||!folder.isAbsolutePath)return nil;
 struct stat dir,prefs;
 NSString *file=[folder stringByAppendingPathComponent:@"prefs.js"];
 if(lstat(folder.fileSystemRepresentation,&dir)||!S_ISDIR(dir.st_mode)||
    lstat(file.fileSystemRepresentation,&prefs)||!S_ISREG(prefs.st_mode))return nil;
 // The Python helper performs the actual read/write. A separate process's
 // access(R_OK) cannot establish its macOS privacy authorization.
 return @(dir.st_ino);
}
static BOOL rememberProfile(NSString *path,NSString *folder) {
 NSNumber *identity=profileIdentity(folder);
 if(!identity)return NO;
 NSURL *url=[NSURL fileURLWithPath:folder isDirectory:YES];
 NSData *bookmark=[url bookmarkDataWithOptions:0 includingResourceValuesForKeys:nil relativeToURL:nil error:nil];
 NSMutableDictionary *selection=[@{@"folder":folder,@"identity":identity} mutableCopy];
 if(bookmark)selection[@"bookmark"]=bookmark;
 NSData *data=[NSPropertyListSerialization dataWithPropertyList:selection format:NSPropertyListBinaryFormat_v1_0 options:0 error:nil];
 return [data writeToFile:path options:NSDataWritingAtomic error:nil];
}
static NSString *rememberedProfile(NSString *path) {
 NSDictionary *selection=[NSDictionary dictionaryWithContentsOfFile:path];
 NSString *folder=selection[@"folder"];
 NSNumber *identity=selection[@"identity"];
 if(![identity isKindOfClass:NSNumber.class]||![folder isKindOfClass:NSString.class])return nil;
 NSData *bookmark=selection[@"bookmark"];
 if([bookmark isKindOfClass:NSData.class]){
    NSURL *resolved=[NSURL URLByResolvingBookmarkData:bookmark
        options:NSURLBookmarkResolutionWithoutUI|NSURLBookmarkResolutionWithoutMounting
        relativeToURL:nil bookmarkDataIsStale:NULL error:nil];
    if(resolved && ![resolved.path.stringByResolvingSymlinksInPath isEqual:folder.stringByResolvingSymlinksInPath])return nil;
 }
 // Never apply a saved route to a replacement folder at the old path.
 return [identity isEqual:profileIdentity(folder)]?folder:nil;
}

@interface BrowserRows:NSView
@end
@implementation BrowserRows
-(BOOL)isFlipped{return YES;}
@end

@interface Panel:NSObject<NSApplicationDelegate,NSTextFieldDelegate>{
 NSScrollView *browserList; NSMutableSet *starting; NSTextField *browserCount;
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
 else if(!enabled)message=@"独立代理已关 · 独立项跟随 Clash，本地直连不受影响。";
 else if(!available)message=@"等待住宅入口，接入的请求核验失败时会被阻断。";
 else message=@"独立项仅走住宅 · 入口已监听，核验失败即断网。未确认窗口。";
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
}
-(BOOL)configureFirefox:(NSString*)profile action:(NSString*)action {
 NSString *script=[NSBundle.mainBundle pathForResource:@"firefox_prefs" ofType:@"py"];
 if(!script)return NO;
 NSTask *task=[NSTask new];task.executableURL=[NSURL fileURLWithPath:@"/usr/bin/python3"];
 task.arguments=@[@"-I",@"-B",script,@"--mac",action,profile];
 task.standardError=NSFileHandle.fileHandleWithNullDevice;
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
}
-(NSString*)profileRecord {
 return [policyPath.stringByDeletingLastPathComponent stringByAppendingPathComponent:@"mac-firefox-profile.plist"];
}
-(NSString*)firefoxBase {
 return [NSHomeDirectory() stringByAppendingPathComponent:@"Library/Application Support/Firefox"];
}
-(NSString*)chooseFirefoxProfile {
 NSOpenPanel *chooser=[NSOpenPanel openPanel];chooser.canChooseFiles=NO;chooser.canChooseDirectories=YES;
 chooser.allowsMultipleSelection=NO;chooser.prompt=@"记住此目录";
 chooser.message=@"请选择含 prefs.js 的 Firefox 用户目录。助手会记住它，下次启动时自动使用。";
 chooser.directoryURL=[NSURL fileURLWithPath:[self.firefoxBase stringByAppendingPathComponent:@"Profiles"] isDirectory:YES];
 if([chooser runModal]!=NSModalResponseOK)return nil;
 NSString *selected=chooser.URL.path;
 if(!profileIdentity(selected)){
    binfo.stringValue=@"未找到 prefs.js。请在 Profiles 内选择具体用户目录。";return nil;
 }
 return selected;
}
-(void)changeFirefoxProfile:(id)sender {
 if([starting containsObject:firefoxID])return;
 NSString *profile=[self chooseFirefoxProfile];
 if(!profile)return;
 if(!rememberProfile(self.profileRecord,profile)){
    binfo.stringValue=@"保存目录失败，已保留原选择。";return;
 }
 [self reloadBrowsers:nil];
 binfo.stringValue=[@"已记住，下次从助手启动 Firefox 时使用 " stringByAppendingString:profile.lastPathComponent];
}
-(NSString*)firefoxProfile {
 NSFileManager *fm=NSFileManager.defaultManager;
 if([fm fileExistsAtPath:self.profileRecord]){
    // An invalidated explicit choice must not silently select another profile.
    return rememberedProfile(self.profileRecord)?:[self chooseFirefoxProfile];
 }
 // Migrate an unambiguous profile from a previous version.
 NSString *track=[policyPath.stringByDeletingLastPathComponent stringByAppendingPathComponent:@"firefox-managed.json"];
 if([fm fileExistsAtPath:track]){
    NSData *data=[NSData dataWithContentsOfFile:track];
    NSDictionary *old=data?[NSJSONSerialization JSONObjectWithData:data options:0 error:nil]:nil;
    if(![old isKindOfClass:NSDictionary.class]||old.count>1)return [self chooseFirefoxProfile];
    if(old.count==1){
       NSString *folder=old.allKeys.firstObject;
       return profileIdentity(folder)?folder:[self chooseFirefoxProfile];
    }
 }
 NSString *base=self.firefoxBase;
 NSString *ini=[NSString stringWithContentsOfFile:[base stringByAppendingPathComponent:@"installs.ini"] encoding:NSUTF8StringEncoding error:nil];
 NSMutableSet *found=[NSMutableSet set];
 for(NSString *s in [ini componentsSeparatedByCharactersInSet:NSCharacterSet.newlineCharacterSet]){
    if(![s hasPrefix:@"Default="])continue;
    NSString *p=[s substringFromIndex:8];
    if(!p.length)continue;
    if(!p.isAbsolutePath)p=[base stringByAppendingPathComponent:p];
    if(profileIdentity(p))[found addObject:p];
 }
 return found.count==1?found.anyObject:[self chooseFirefoxProfile];
}
-(NSString*)choicesPath {
 return [policyPath.stringByDeletingLastPathComponent stringByAppendingPathComponent:@"mac-browser-modes.json"];
}
-(NSArray<NSDictionary*>*)installedBrowsers {
 NSWorkspace *ws=NSWorkspace.sharedWorkspace;
 NSMutableOrderedSet *ids=[NSMutableOrderedSet orderedSetWithObjects:chromeID,firefoxID,nil];
 [ids addObjectsFromArray:chromiumIDs()];
 [ids addObject:@"com.apple.Safari"];
 if(@available(macOS 12.0,*)){
    // Local Launch Services lookup only. No URL is opened.
    for(NSURL *url in [ws URLsForApplicationsToOpenURL:[NSURL URLWithString:@"https://example.invalid/"]]){
       NSString *bid=[NSBundle bundleWithURL:url].bundleIdentifier;
       if(bid.length)[ids addObject:bid];
    }
 }
 NSMutableArray *result=[NSMutableArray array];
 for(NSString *bid in ids){
    NSURL *url=[ws URLForApplicationWithBundleIdentifier:bid];
    if(!url || ![[NSBundle bundleWithURL:url].bundleIdentifier isEqual:bid])continue;
    NSString *name=url.lastPathComponent.stringByDeletingPathExtension;
    [result addObject:@{@"id":bid,@"name":name,@"url":url}];
 }
 return result;
}
-(void)browserChanged:(NSPopUpButton*)menu {
 NSString *bid=menu.identifier;
 if(menu.indexOfSelectedItem<0||menu.indexOfSelectedItem>=(NSInteger)modeKeys().count)return;
 NSString *key=modeKeys()[menu.indexOfSelectedItem];
 if(![starting containsObject:bid]&&saveChoice(self.choicesPath,bid,key)){
    if([bid isEqual:firefoxID]&&[key isEqual:@"direct"]){
       binfo.stringValue=@"从此处重启后直连并跟随系统 DNS，网站可能看到本地 IP。";
       return;
    }
    binfo.stringValue=[key isEqual:@"direct"]?@"已保存。重新启动后直连，网站可能看到本地公网 IP。":@"已保存。请用 ⌘Q 退出该浏览器，再点该行的「启动」。";
    return;
 }
 binfo.stringValue=@"保存失败，未切换。请检查设置文件或等待浏览器启动。";
 [self reloadBrowsers:nil];
}
-(void)reloadBrowsers:(id)sender {
 NSArray *apps=[self installedBrowsers];
 browserCount.stringValue=[NSString stringWithFormat:apps.count>3?@"共 %lu 个 · 可滚动查看":@"共 %lu 个浏览器",(unsigned long)apps.count];
 NSDictionary *choices=readChoices(self.choicesPath);
 CGFloat width=browserList.contentSize.width;
 BrowserRows *rows=[[BrowserRows alloc]initWithFrame:NSMakeRect(0,0,width,MAX(1,apps.count)*34)];
 NSInteger i=0;
 for(NSDictionary *app in apps){
    NSString *bid=app[@"id"],*name=app[@"name"];
    BOOL supported=configurable(bid);
    CGFloat y=i++*34;
    NSImageView *icon=[[NSImageView alloc]initWithFrame:NSMakeRect(2,y+5,24,24)];
    icon.imageScaling=NSImageScaleProportionallyUpOrDown;
    icon.image=[NSWorkspace.sharedWorkspace iconForFile:[app[@"url"] path]];
    [rows addSubview:icon];
    NSTextField *label=[NSTextField labelWithString:name];
    label.frame=NSMakeRect(34,y+6,width-288,22);
    label.font=[NSFont systemFontOfSize:14 weight:NSFontWeightMedium];
    label.cell.usesSingleLineMode=YES;label.lineBreakMode=NSLineBreakByTruncatingTail;
    label.toolTip=[app[@"url"] path];
    [rows addSubview:label];
    if([bid isEqual:firefoxID]){
       label.frame=NSMakeRect(34,y+6,width-368,22);
       NSButton *change=[NSButton buttonWithTitle:@"换目录" target:self action:@selector(changeFirefoxProfile:)];
       change.frame=NSMakeRect(width-332,y+1,77,31);
       change.enabled=![starting containsObject:bid];
       [change setAccessibilityLabel:@"更换 Firefox 配置目录"];
       change.toolTip=@"更换下次启动使用的 Firefox 配置目录，不改动当前窗口。";
       [rows addSubview:change];
    }
    if(!supported){
       NSTextField *unavailable=[NSTextField labelWithString:@"仅原有设置 · 暂不支持单独配置"];
       unavailable.textColor=NSColor.secondaryLabelColor;
       unavailable.frame=NSMakeRect(width-247,y+6,245,22);
       [rows addSubview:unavailable];continue;
    }
    NSPopUpButton *menu=[[NSPopUpButton alloc]initWithFrame:NSMakeRect(width-252,y+2,156,29) pullsDown:NO];
    [menu addItemsWithTitles:@[@"独立代理",@"本地直连",@"原有设置"]];
    menu.identifier=bid;
    menu.toolTip=@"独立代理受上方开关控制，关闭时跟随 Clash。本地直连忽略浏览器代理。原有设置保留浏览器自己的联网方式。";
    if([bid isEqual:firefoxID])
       menu.toolTip=@"本地直连会关闭 Firefox 代理和独立加密 DNS，改用系统 DNS。选择原有设置后再从助手启动，可恢复之前的配置。";
    [menu setAccessibilityLabel:[name stringByAppendingString:@" 联网方式"]];
    menu.target=self;menu.action=@selector(browserChanged:);
    if(choices)[menu selectItemAtIndex:[modeKeys() indexOfObject:browserMode(choices,bid)]];
    else [menu selectItemAtIndex:-1];
    menu.enabled=choices!=nil&&![starting containsObject:bid];
    [rows addSubview:menu];
    NSButton *launch=[NSButton buttonWithTitle:@"启动" target:self action:@selector(startBrowser:)];
    launch.frame=NSMakeRect(width-88,y,85,33);launch.identifier=bid;
    launch.enabled=menu.enabled;
    [launch setAccessibilityLabel:[@"启动 " stringByAppendingString:name]];
    [rows addSubview:launch];
 }
 if(!apps.count){
    NSTextField *empty=[NSTextField labelWithString:@"未找到浏览器，请安装后刷新列表。"];
    empty.frame=NSMakeRect(6,6,width-12,22);[rows addSubview:empty];
 }
 browserList.documentView=rows;
 [rows scrollPoint:NSZeroPoint];
 if(!choices)binfo.stringValue=@"浏览器设置文件无法读取。已暂停启动，未覆盖原文件。";
 else if(sender)binfo.stringValue=@"列表已刷新。更换联网方式后请退出浏览器，再从这里启动。";
}
-(NSString*)launchError:(NSString*)mode {
 if(![modeKeys() containsObject:mode?:@""])return @"请先核对联网方式。";
 if(![mode isEqual:@"gateway"])return nil;
 if(!knownPolicy || ![gatewayStatus(policyPath.stringByDeletingLastPathComponent) isEqual:@"ready"])
    return @"独立代理入口不可用，未启动浏览器。";
 if(independent.state==NSControlStateValueOn&&(!saved||dirty))return @"请先保存住宅代理配置。";
 return nil;
}
-(void)startBrowser:(NSButton*)sender {
 NSString *bid=sender.identifier;
 if(!configurable(bid)||[starting containsObject:bid])return;
 [self showPolicy];
 NSDictionary *choices=readChoices(self.choicesPath);
 NSString *mode=choices?browserMode(choices,bid):nil;
 NSPopUpButton *menu=nil;
 for(NSView *view in browserList.documentView.subviews){
    if([view isKindOfClass:NSPopUpButton.class]&&[view.identifier isEqual:bid])menu=(NSPopUpButton*)view;
 }
 if(!mode||!menu||menu.indexOfSelectedItem!=(NSInteger)[modeKeys() indexOfObject:mode]){
    [self reloadBrowsers:nil];binfo.stringValue=@"联网设置有变化，请核对后再启动。";return;
 }
 BOOL gateway=[mode isEqual:@"gateway"],ff=[bid isEqual:firefoxID];
 NSString *reason=[self launchError:mode];
 if(reason){binfo.stringValue=reason;return;}
 NSURL *app=[NSWorkspace.sharedWorkspace URLForApplicationWithBundleIdentifier:bid];
 if(!app||![[NSBundle bundleWithURL:app].bundleIdentifier isEqual:bid]){
    binfo.stringValue=@"未找到原浏览器，请刷新列表。";return;
 }
 if([NSRunningApplication runningApplicationsWithBundleIdentifier:bid].count){
    binfo.stringValue=@"该浏览器正在运行。请保存工作，用 ⌘Q 退出后再启动。";return;
 }
 NSWorkspaceOpenConfiguration *c=[NSWorkspaceOpenConfiguration configuration];
 BOOL profileSaved=YES;
 if(ff){
   NSString *profile=[self firefoxProfile];
   if(!profile)return;
   if([NSRunningApplication runningApplicationsWithBundleIdentifier:bid].count||
      ![self configureFirefox:profile action:gateway?@"on":[mode isEqual:@"direct"]?@"direct":@"off"]){
      binfo.stringValue=@"Firefox 配置未完成。请确认已退出，点「换目录」重新授权。";return;
   }
   if(![rememberedProfile(self.profileRecord) isEqual:profile])
      profileSaved=rememberProfile(self.profileRecord,profile);
   c.arguments=@[@"-profile",profile];
 }else c.arguments=launchFlags(mode);
 [starting addObject:bid];sender.enabled=NO;menu.enabled=NO;
 binfo.stringValue=@"正在请求启动浏览器…";
 [NSWorkspace.sharedWorkspace openApplicationAtURL:app configuration:c completionHandler:^(NSRunningApplication *running,NSError *err){
   dispatch_async(dispatch_get_main_queue(),^{
    [self->starting removeObject:bid];[self reloadBrowsers:nil];
    if(err||!running)self->binfo.stringValue=ff?@"启动失败。Firefox 配置已写入，可选原有设置后再启动。":@"启动失败，请检查应用权限。";
    else if(!profileSaved)self->binfo.stringValue=@"已请求启动 Firefox，但目录保存失败，下次可能需要重新选择。";
    else if(ff&&[mode isEqual:@"direct"])self->binfo.stringValue=@"已配置 Firefox 直连和系统 DNS。VPN 或 TUN 仍可能接管。";
    else if([mode isEqual:@"direct"])self->binfo.stringValue=@"已请求本地直连，未验证出口。系统 VPN 或 TUN 仍可接管。";
    else if(!gateway)self->binfo.stringValue=@"已按原有设置请求启动，仍可能使用系统或浏览器自身的代理。";
    else self->binfo.stringValue=@"已请求接入。请核对代理参数，关闭独立开关后跟随 Clash。";
   });
 }];
}
-(void)addBrowserSettings {
 for(NSView *view in win.contentView.subviews){
   NSRect f=view.frame;f.origin.y+=213;view.frame=f;
 }
 NSBox *sep=[NSBox new];sep.boxType=NSBoxSeparator;sep.frame=NSMakeRect(28,215,458,1);[win.contentView addSubview:sep];
 [self label:@"浏览器独立代理" at:28 y:179 size:17];
 independent=[[NSSwitch alloc]initWithFrame:NSMakeRect(165,175,50,30)];
 independent.target=self;independent.action=@selector(policyChanged:);
 [independent setAccessibilityLabel:@"浏览器独立代理"];[win.contentView addSubview:independent];
 browserCount=[self label:@"" at:230 y:178 size:13];
 NSButton *refresh=[NSButton buttonWithTitle:@"刷新列表" target:self action:@selector(reloadBrowsers:)];
 refresh.frame=NSMakeRect(396,175,95,32);[win.contentView addSubview:refresh];
 explain=[self label:@"" at:28 y:153 size:13];
 starting=[NSMutableSet set];
 browserList=[[NSScrollView alloc]initWithFrame:NSMakeRect(28,54,460,102)];
 browserList.drawsBackground=NO;browserList.hasVerticalScroller=YES;
 browserList.autohidesScrollers=YES;browserList.scrollerStyle=NSScrollerStyleOverlay;
 [win.contentView addSubview:browserList];
 binfo=[self label:@"选择后自动保存。请用 ⌘Q 退出对应浏览器，再从这里启动。" at:28 y:27 size:12];
 [self label:@"直连使用本地网络，仍可能受 TUN 或 VPN 影响。Firefox 会记住设置。" at:28 y:5 size:12];
 [self showPolicy];[self reloadBrowsers:nil];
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
 [NSTimer scheduledTimerWithTimeInterval:5 repeats:YES block:^(NSTimer* __unused t){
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
