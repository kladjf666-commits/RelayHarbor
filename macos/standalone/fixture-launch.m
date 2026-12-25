// Exercise Launch Services without changing a default handler or opening a browser.
#import <AppKit/AppKit.h>
#include <curl/curl.h>

@interface FixtureDelegate : NSObject <NSApplicationDelegate>
@property(nonatomic) BOOL receivedURL;
@end

@implementation FixtureDelegate
- (void)application:(NSApplication *)app openURLs:(NSArray<NSURL *> *)urls {
    self.receivedURL = [urls.firstObject.absoluteString isEqualToString:@"relayharbor-test://local/proof"];
}
- (void)applicationDidFinishLaunching:(NSNotification *)notification {
    NSString *folder = NSBundle.mainBundle.bundlePath.stringByDeletingLastPathComponent;
    NSString *port = [NSString stringWithContentsOfFile:[folder stringByAppendingPathComponent:@"port"]
                                               encoding:NSUTF8StringEncoding error:nil];
    if (port.intValue < 1024 || port.intValue > 65535) exit(2);
    NSString *proxy = [NSString stringWithFormat:@"http://127.0.0.1:%d", port.intValue];
    FILE *proof = fopen([folder stringByAppendingPathComponent:@"result"].fileSystemRepresentation, "wb");
    CURL *client = curl_easy_init();
    if (!client || !proof) exit(3);
    fprintf(proof, "%s ", self.receivedURL ? "URL" : "launch");
    curl_easy_setopt(client, CURLOPT_PROXY, proxy.UTF8String);
    curl_easy_setopt(client, CURLOPT_NOPROXY, "");
    curl_easy_setopt(client, CURLOPT_URL, "http://192.0.2.12:48900/proof");
    curl_easy_setopt(client, CURLOPT_TIMEOUT, 4L);
    curl_easy_setopt(client, CURLOPT_WRITEDATA, proof);
    curl_easy_perform(client);
    curl_easy_cleanup(client);
    fclose(proof);
    [NSApp terminate:nil];
}
@end

int main(void) {
    @autoreleasepool {
        NSApplication *app = NSApplication.sharedApplication;
        FixtureDelegate *delegate = [FixtureDelegate new];
        app.delegate = delegate;
        [app run];
    }
    return 0;
}
