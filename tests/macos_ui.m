// Use the real controls off screen. No app delegate, controller or browser launch.
#define main relayHarborMain
#import "../main.m"
#undef main

@interface FixturePanel : Panel
@property(copy) NSString *requested;
@end
@implementation FixturePanel
-(void)sync:(NSString*)action { self.requested=action; }
-(BOOL)configureFirefox:(NSString*)profile { abort(); }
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
    NSString *path=[dir stringByAppendingPathComponent:@"browser-mode"];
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
    CHECK([chromeArguments() containsObject:@"--proxy-server=http://127.0.0.1:18758"]);
    CHECK([chromeArguments() containsObject:@"--disable-quic"]);
    CHECK([chromeArguments() containsObject:@"--force-webrtc-ip-handling-policy=disable_non_proxied_udp"]);
 }
 return 0;
}
