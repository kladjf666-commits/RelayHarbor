// Use the real controls off screen. No app delegate, controller or browser launch.
#define main relayHarborMain
#import "../macos/legacy/main.m"
#undef main

@interface FixturePanel : Panel
@property(copy) NSString *requested;
@property(copy) NSString *choice;
@property(copy) NSString *base;
@property NSInteger prompts;
@end
@implementation FixturePanel
-(NSString*)firefoxBase { return self.base; }
-(NSString*)chooseFirefoxProfile { self.prompts++;return self.choice; }
-(void)sync:(NSString*)action { self.requested=action; }
-(BOOL)configureFirefox:(NSString*)profile action:(NSString*)action { abort(); }
-(NSArray*)installedBrowsers {
    NSMutableArray *apps=[NSMutableArray array];
    for(NSString *bid in @[chromeID,firefoxID,@"com.apple.Safari"]){
        [apps addObject:@{@"id":bid,@"name":bid,@"url":[NSURL fileURLWithPath:@"/tmp/test.app"]}];
    }
    return apps;
}
-(void)startBrowser:(NSButton*)sender { abort(); }
@end

#define CHECK(condition) do { if(!(condition)){fprintf(stderr,"Failed at line %d\n",__LINE__);return 1;} } while(0)
int main(int argc, const char **argv) {
 @autoreleasepool {
    CHECK(argc==3);
    umask(0077);
    NSString *dir=[NSString stringWithUTF8String:argv[1]];
    NSString *expected=[NSString stringWithUTF8String:argv[2]];
    CHECK([gatewayStatus(dir) isEqual:expected]);
    [NSApplication sharedApplication];
    [NSApp setActivationPolicy:NSApplicationActivationPolicyProhibited];
    FixturePanel *p=[FixturePanel new];
    NSString *fixture=[dir stringByAppendingPathComponent:expected];
    CHECK([NSFileManager.defaultManager createDirectoryAtPath:fixture withIntermediateDirectories:YES attributes:nil error:nil]);
    CHECK([NSFileManager.defaultManager linkItemAtPath:[dir stringByAppendingPathComponent:@"gateway.lock"] toPath:[fixture stringByAppendingPathComponent:@"gateway.lock"] error:nil]);
    NSString *path=[fixture stringByAppendingPathComponent:@"browser-mode"];
    CHECK([@"strict-clash" writeToFile:path atomically:YES encoding:NSUTF8StringEncoding error:nil]);
    [p setValue:path forKey:@"policyPath"];
    [p setValue:@"browser_only" forKey:@"state"];
    [p setValue:@{@"type":@"http",@"server":@"fixture.invalid",@"port":@8080} forKey:@"saved"];
    [p buildWindow];
    NSWindow *win=[p valueForKey:@"win"];
    CHECK(!win.visible);
    for(NSView *view in win.contentView.subviews){
        CHECK(NSContainsRect(win.contentView.bounds,view.frame));
    }
    NSSwitch *top=[p valueForKey:@"toggle"], *browser=[p valueForKey:@"independent"];
    NSTextField *status=[p valueForKey:@"status"], *explain=[p valueForKey:@"explain"];
    NSPopUpButton *route=[p valueForKey:@"route"];
    CHECK(!top.state && browser.state && ![p canSave]);
    CHECK(![p launchError:@"direct"] && ![p launchError:@"original"]);
    CHECK(([p launchError:@"gateway"]==nil)==[expected isEqual:@"ready"]);
    CHECK([p launchError:@"bogus"]!=nil);
    [p setValue:@YES forKey:@"dirty"];
    CHECK([p launchError:@"gateway"]!=nil && ![p launchError:@"direct"]);
    [p setValue:@NO forKey:@"dirty"];
    NSScrollView *list=[p valueForKey:@"browserList"];
    CHECK(list.documentView.subviews.count==12);
    NSButton *change=nil;
    for(NSView *v in list.documentView.subviews){
        if([v isKindOfClass:NSButton.class] && [(NSButton*)v action]==@selector(changeFirefoxProfile:))change=(NSButton*)v;
    }
    CHECK(change.enabled);
    p.base=fixture;
    NSString *first=[fixture stringByAppendingPathComponent:@"旧目录.default-release"];
    NSString *second=[fixture stringByAppendingPathComponent:@"other profile"];
    NSString *track=[fixture stringByAppendingPathComponent:@"firefox-managed.json"];
    NSFileManager *fm=NSFileManager.defaultManager;
    for(NSString *dirName in @[first,second]){
        CHECK([fm createDirectoryAtPath:dirName withIntermediateDirectories:NO attributes:nil error:nil]);
        CHECK([@"// fixture" writeToFile:[dirName stringByAppendingPathComponent:@"prefs.js"]
              atomically:YES encoding:NSUTF8StringEncoding error:nil]);
    }
    NSString *ini=[fixture stringByAppendingPathComponent:@"installs.ini"];
    CHECK([@"Default=other profile" writeToFile:ini atomically:YES encoding:NSUTF8StringEncoding error:nil]);
    CHECK([p.firefoxProfile isEqual:second] && !p.prompts);
    NSData *multiple=[NSJSONSerialization dataWithJSONObject:@{first:@{},second:@{}} options:0 error:nil];
    CHECK([multiple writeToFile:track atomically:YES]);
    CHECK(!p.firefoxProfile && p.prompts==1);
    NSData *one=[NSJSONSerialization dataWithJSONObject:@{first:@{}} options:0 error:nil];
    CHECK([one writeToFile:track atomically:YES]);
    CHECK([p.firefoxProfile isEqual:first] && p.prompts==1);
    CHECK(rememberProfile(p.profileRecord,first));
    CHECK([fm removeItemAtPath:track error:nil]);
    FixturePanel *again=[FixturePanel new];
    [again setValue:path forKey:@"policyPath"];again.base=fixture;
    CHECK([again.firefoxProfile isEqual:first] && !again.prompts);
    [p changeFirefoxProfile:change]; // Cancel preserves the previous selection.
    CHECK([again.firefoxProfile isEqual:first]);
    p.choice=second;[p changeFirefoxProfile:change];
    CHECK([again.firefoxProfile isEqual:second] && !again.prompts);
    CHECK(!rememberProfile(p.profileRecord,fixture));
    CHECK([again.firefoxProfile isEqual:second]);
    CHECK([fm moveItemAtPath:second toPath:[second stringByAppendingString:@"-moved"] error:nil]);
    CHECK([fm createDirectoryAtPath:second withIntermediateDirectories:NO attributes:nil error:nil]);
    CHECK([fm copyItemAtPath:[first stringByAppendingPathComponent:@"prefs.js"]
        toPath:[second stringByAppendingPathComponent:@"prefs.js"] error:nil]);
    CHECK(!again.firefoxProfile && again.prompts==1);
    CHECK([@"broken" writeToFile:p.profileRecord atomically:YES encoding:NSUTF8StringEncoding error:nil]);
    CHECK(!again.firefoxProfile && again.prompts==2);
    CHECK(rememberProfile(p.profileRecord,first));
    CHECK([fm removeItemAtPath:[first stringByAppendingPathComponent:@"prefs.js"] error:nil]);
    CHECK(!again.firefoxProfile && again.prompts==3);

    NSMutableDictionary *menus=[NSMutableDictionary dictionary];
    for(NSView *v in list.documentView.subviews){
        if(!NSContainsRect(list.documentView.bounds,v.frame))NSLog(@"%@ %@ %@",v.class,NSStringFromRect(list.documentView.bounds),NSStringFromRect(v.frame));
        CHECK(NSContainsRect(list.documentView.bounds,v.frame));
        if([v isKindOfClass:NSPopUpButton.class])menus[v.identifier]=v;
    }
    CHECK(menus.count==2 && !menus[@"com.apple.Safari"]);
    NSPopUpButton *chrome=menus[chromeID], *ff=menus[firefoxID];
    CHECK(chrome.indexOfSelectedItem==0 && ff.indexOfSelectedItem==0);
    CHECK([launchFlags(@"direct") isEqual:@[@"--no-proxy-server"]]);
    CHECK([launchFlags(@"original") count]==0 && launchFlags(@"invalid")==nil);
    CHECK([launchFlags(@"gateway") isEqual:chromeArguments()]);
    CHECK([browserMode(@{},@"com.microsoft.edgemac") isEqual:@"original"]);
    CHECK([browserMode(@{},@"com.apple.Safari") isEqual:@"original"]);
    NSString *modeFile=p.choicesPath;
    CHECK(!saveChoice(modeFile,@"com.apple.Safari",@"direct"));
    CHECK(!saveChoice(modeFile,chromeID,@"bad"));
    [chrome selectItemAtIndex:1];[p browserChanged:chrome];
    CHECK([ff.toolTip containsString:@"系统 DNS"] && ![chrome.toolTip containsString:@"系统 DNS"]);
    [ff selectItemAtIndex:1];[p browserChanged:ff];
    CHECK([[[p valueForKey:@"binfo"] stringValue] containsString:@"系统 DNS"]);
    [ff selectItemAtIndex:2];[p browserChanged:ff];
    CHECK([browserMode(readChoices(modeFile),chromeID) isEqual:@"direct"]);
    CHECK([browserMode(readChoices(modeFile),firefoxID) isEqual:@"original"]);
    [p reloadBrowsers:nil];
    for(NSView *v in list.documentView.subviews){
        if(![v isKindOfClass:NSPopUpButton.class])continue;
        CHECK([(NSPopUpButton*)v indexOfSelectedItem]==([v.identifier isEqual:chromeID]?1:2));
    }
    [p showPolicy];CHECK(browser.state==NSControlStateValueOn);
    browser.state=NSControlStateValueOff;[p policyChanged:browser];
    CHECK([browserMode(readChoices(modeFile),chromeID) isEqual:@"direct"]);
    browser.state=NSControlStateValueOn;[p policyChanged:browser];
    CHECK([browserMode(readChoices(modeFile),firefoxID) isEqual:@"original"]);
    CHECK([@"not-json" writeToFile:modeFile atomically:YES encoding:NSUTF8StringEncoding error:nil]);
    CHECK(!saveChoice(modeFile,firefoxID,@"direct"));
    CHECK(readChoices(modeFile)==nil);
    [p reloadBrowsers:nil];
    for(NSView *v in list.documentView.subviews)
        if([v isKindOfClass:NSButton.class] && [(NSButton*)v action]!=@selector(changeFirefoxProfile:))CHECK(![(NSButton*)v isEnabled]);

    CHECK([status.stringValue containsString:@"保留浏览器"]);
    NSString *message=[expected isEqual:@"ready"]?@"已监听":[expected isEqual:@"conflict"]?@"被占用":@"未就绪";
    CHECK([explain.stringValue containsString:message]);
    CHECK([explain.stringValue sizeWithAttributes:@{NSFontAttributeName:explain.font}].width < explain.frame.size.width);
    NSString *name=[@"超长中文前置节点名称" stringByPaddingToLength:120 withString:@"节点" startingAtIndex:0];
    [p setValue:name forKey:@"front"];
    [p setValue:@"global_on" forKey:@"state"];[p render];
    CHECK(top.state && route.indexOfSelectedItem==1 && [status.toolTip hasSuffix:name]);
    top.state=NSControlStateValueOff;[p change:top];CHECK([p.requested isEqual:@"off"]);
    top.state=NSControlStateValueOn;[p change:top];CHECK([p.requested isEqual:@"global"]);
    [route selectItemAtIndex:0];[p change:route];CHECK([p.requested isEqual:@"rule"]);
    [p setValue:@"pending" forKey:@"state"];[p render];
    CHECK(top.state && top.enabled && !route.enabled && ![p canSave]);
    [p setValue:@"off" forKey:@"state"];
    CHECK([@"off" writeToFile:path atomically:YES encoding:NSUTF8StringEncoding error:nil]);
    [p showPolicy];[p render];CHECK(!top.state && !browser.state && [p canSave]);
    [p setValue:[dir stringByAppendingPathComponent:@"absent/file"] forKey:@"file"];
    [p save:nil];
    NSTextField *note=[p valueForKey:@"note"];
    CHECK([note.stringValue containsString:@"保存失败"]);
    [p setValue:[dir stringByAppendingPathComponent:@"test.json"] forKey:@"file"];
    [p save:nil];CHECK([note.stringValue containsString:@"已保存"]);
    CHECK([@"bad" writeToFile:path atomically:YES encoding:NSUTF8StringEncoding error:nil]);
    [p showPolicy];CHECK([explain.stringValue containsString:@"无效"]);
    CHECK([p launchError:@"gateway"]!=nil && ![p launchError:@"direct"]);
    CHECK([chromeArguments() containsObject:@"--proxy-server=http://127.0.0.1:18758"]);
    CHECK([chromeArguments() containsObject:@"--disable-quic"]);
    CHECK([chromeArguments() containsObject:@"--force-webrtc-ip-handling-policy=disable_non_proxied_udp"]);
 }
 return 0;
}
