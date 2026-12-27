#import <Cocoa/Cocoa.h>
#import <WebKit/WebKit.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <unistd.h>

static int FindFreePort(void) {
    int sock = socket(AF_INET, SOCK_STREAM, 0);
    if (sock < 0) return 5842;
    struct sockaddr_in addr;
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    addr.sin_port = 0;
    if (bind(sock, (struct sockaddr *)&addr, sizeof(addr)) < 0) {
        close(sock);
        return 5842;
    }
    socklen_t len = sizeof(addr);
    getsockname(sock, (struct sockaddr *)&addr, &len);
    int port = ntohs(addr.sin_port);
    close(sock);
    return port > 0 ? port : 5842;
}

@interface DotlineAppDelegate : NSObject <NSApplicationDelegate, NSWindowDelegate, WKUIDelegate, WKScriptMessageHandler>
@property (nonatomic, strong) NSWindow *window;
@property (nonatomic, strong) WKWebView *webView;
@property (nonatomic, strong) NSTask *serverTask;
@property (nonatomic, assign) int port;
@end

@implementation DotlineAppDelegate

- (NSString *)resolvePythonExecutable {
    NSArray<NSString *> *candidates = @[
        @"/Library/Frameworks/Python.framework/Versions/3.13/bin/python3",
        @"/opt/homebrew/bin/python3",
        @"/usr/local/bin/python3",
        @"/usr/bin/python3"
    ];
    NSFileManager *fm = [NSFileManager defaultManager];
    for (NSString *path in candidates) {
        if ([fm isExecutableFileAtPath:path]) return path;
    }
    return @"/usr/bin/env";
}

- (NSString *)resolveRepoRoot {
    NSString *bundlePath = [[NSBundle mainBundle] bundlePath];
    NSString *parentDir = [bundlePath stringByDeletingLastPathComponent];
    NSString *probe = [parentDir stringByAppendingPathComponent:@"dotline/__init__.py"];
    if ([[NSFileManager defaultManager] fileExistsAtPath:probe]) {
        return parentDir;
    }
    NSString *resPath = [[NSBundle mainBundle] resourcePath];
    if (resPath && [[NSFileManager defaultManager] fileExistsAtPath:[resPath stringByAppendingPathComponent:@"dotline/__init__.py"]]) {
        return resPath;
    }
    return parentDir;
}

- (void)startPythonBackend {
    self.port = FindFreePort();
    NSString *pythonPath = [self resolvePythonExecutable];
    NSString *repoRoot = [self resolveRepoRoot];

    NSTask *task = [[NSTask alloc] init];
    task.launchPath = pythonPath;
    if ([pythonPath isEqualToString:@"/usr/bin/env"]) {
        task.arguments = @[@"python3", @"-m", @"dotline", @"--headless", @"--port", [NSString stringWithFormat:@"%d", self.port]];
    } else {
        task.arguments = @[@"-m", @"dotline", @"--headless", @"--port", [NSString stringWithFormat:@"%d", self.port]];
    }
    task.currentDirectoryPath = repoRoot;

    NSMutableDictionary *env = [[[NSProcessInfo processInfo] environment] mutableCopy];
    env[@"PYTHONPATH"] = repoRoot;
    env[@"DOTLINE_EMBEDDED"] = @"1";
    task.environment = env;

    NSError *err = nil;
    if (![task launchAndReturnError:&err]) {
        NSLog(@"Failed to start Python CAD server: %@", err);
    } else {
        self.serverTask = task;
    }
}

- (void)waitForServerAndLoad {
    NSString *healthURL = [NSString stringWithFormat:@"http://127.0.0.1:%d/api/health", self.port];
    NSString *appURL = [NSString stringWithFormat:@"http://127.0.0.1:%d/", self.port];
    NSURL *checkURL = [NSURL URLWithString:healthURL];

    dispatch_async(dispatch_get_global_queue(DISPATCH_QUEUE_PRIORITY_DEFAULT, 0), ^{
        BOOL ready = NO;
        for (int i = 0; i < 60; i++) {
            NSURLRequest *req = [NSURLRequest requestWithURL:checkURL cachePolicy:NSURLRequestReloadIgnoringLocalCacheData timeoutInterval:0.5];
            dispatch_semaphore_t sem = dispatch_semaphore_create(0);
            __block BOOL ok = NO;
            [[[NSURLSession sharedSession] dataTaskWithRequest:req completionHandler:^(NSData *data, NSURLResponse *resp, NSError *error) {
                if (!error && [(NSHTTPURLResponse *)resp statusCode] == 200) ok = YES;
                dispatch_semaphore_signal(sem);
            }] resume];
            dispatch_semaphore_wait(sem, dispatch_time(DISPATCH_TIME_NOW, (int64_t)(0.6 * NSEC_PER_SEC)));
            if (ok) { ready = YES; break; }
            usleep(120000);
        }
        dispatch_async(dispatch_get_main_queue(), ^{
            if (ready) {
                [self.webView loadRequest:[NSURLRequest requestWithURL:[NSURL URLWithString:appURL]]];
            } else {
                [self.webView loadHTMLString:@"<h2 style='font-family:-apple-system;padding:40px;'>Unable to start Dotline Python backend.</h2>" baseURL:nil];
            }
        });
    });
}

- (void)applicationDidFinishLaunching:(NSNotification *)notification {
    [self startPythonBackend];

    NSRect frame = NSMakeRect(0, 0, 1440, 920);
    NSWindowStyleMask style = NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskMiniaturizable | NSWindowStyleMaskResizable;
    self.window = [[NSWindow alloc] initWithContentRect:frame styleMask:style backing:NSBackingStoreBuffered defer:NO];
    self.window.title = @"Dotline — Native CAD Saree Studio (1/2/3-Px & Hook Optimizer)";
    self.window.delegate = self;
    [self.window center];

    WKWebViewConfiguration *cfg = [[WKWebViewConfiguration alloc] init];
    [cfg.userContentController addScriptMessageHandler:self name:@"dotline"];

    self.webView = [[WKWebView alloc] initWithFrame:self.window.contentView.bounds configuration:cfg];
    self.webView.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
    self.webView.UIDelegate = self;
    [self.window.contentView addSubview:self.webView];

    [self.webView loadHTMLString:@"<html><body style='background:#f6f3ec;display:flex;align-items:center;justify-content:center;height:100vh;font-family:-apple-system;color:#0f5132;'><div><h2>Starting Dotline Studio…</h2></div></body></html>" baseURL:nil];

    [self.window makeKeyAndOrderFront:nil];
    [NSApp activateIgnoringOtherApps:YES];
    [self waitForServerAndLoad];
}

- (BOOL)applicationShouldTerminateAfterLastWindowClosed:(NSApplication *)sender {
    return YES;
}

- (void)applicationWillTerminate:(NSNotification *)notification {
    if (self.serverTask && self.serverTask.isRunning) {
        [self.serverTask terminate];
    }
}

#pragma mark - WKUIDelegate (Native File Upload Dialog)

- (void)webView:(WKWebView *)webView runOpenPanelWithParameters:(WKOpenPanelParameters *)parameters initiatedByFrame:(WKFrameInfo *)frame completionHandler:(void (^)(NSArray<NSURL *> * _Nullable))completionHandler {
    NSOpenPanel *panel = [NSOpenPanel openPanel];
    panel.canChooseFiles = YES;
    panel.canChooseDirectories = NO;
    panel.allowsMultipleSelection = parameters.allowsMultipleSelection;
    [panel beginSheetModalForWindow:self.window completionHandler:^(NSModalResponse result) {
        if (result == NSModalResponseOK) {
            completionHandler(panel.URLs);
        } else {
            completionHandler(nil);
        }
    }];
}

#pragma mark - WKScriptMessageHandler (Direct Save to Downloads + Save Dialog)

- (NSURL *)resolveDownloadsURL {
    NSFileManager *fm = [NSFileManager defaultManager];
    NSURL *url = [fm URLsForDirectory:NSDownloadsDirectory inDomains:NSUserDomainMask].firstObject;
    if (!url) {
        url = [[NSURL fileURLWithPath:NSHomeDirectory()] URLByAppendingPathComponent:@"Downloads" isDirectory:YES];
    }
    [fm createDirectoryAtURL:url withIntermediateDirectories:YES attributes:nil error:nil];
    return url;
}

- (void)openSavePanelWithData:(NSData *)data filename:(NSString *)filename directoryURL:(NSURL *)dirURL {
    NSSavePanel *panel = [NSSavePanel savePanel];
    panel.nameFieldStringValue = filename;
    if (dirURL) panel.directoryURL = dirURL;
    [panel beginSheetModalForWindow:self.window completionHandler:^(NSModalResponse result) {
        if (result == NSModalResponseOK && panel.URL) {
            [data writeToURL:panel.URL atomically:YES];
        }
    }];
}

- (void)userContentController:(WKUserContentController *)userContentController didReceiveScriptMessage:(WKScriptMessage *)message {
    if (![message.body isKindOfClass:[NSDictionary class]]) return;
    NSDictionary *dict = (NSDictionary *)message.body;
    NSString *action = [dict[@"action"] isKindOfClass:[NSString class]] ? dict[@"action"] : @"";
    if (![action isEqualToString:@"saveFile"] && ![action isEqualToString:@"saveToDownloads"]) return;

    NSString *rawName = [dict[@"filename"] isKindOfClass:[NSString class]] ? dict[@"filename"] : @"dotline_export.bmp";
    NSString *safeName = [rawName lastPathComponent];
    if (safeName.length == 0) safeName = @"dotline_export.bmp";

    NSString *b64 = dict[@"data_b64"];
    if (![b64 isKindOfClass:[NSString class]] || b64.length == 0) return;
    NSData *data = [[NSData alloc] initWithBase64EncodedString:b64 options:NSDataBase64DecodingIgnoreUnknownCharacters];
    if (!data) return;

    NSURL *downloadsDir = [self resolveDownloadsURL];
    if ([action isEqualToString:@"saveToDownloads"]) {
        NSFileManager *fm = [NSFileManager defaultManager];
        NSString *stem = [safeName stringByDeletingPathExtension];
        NSString *ext = [safeName pathExtension];
        NSURL *destURL = [downloadsDir URLByAppendingPathComponent:safeName];
        for (NSInteger i = 1; i < 1000 && [fm fileExistsAtPath:destURL.path]; i++) {
            NSString *candidate = ext.length > 0
                ? [NSString stringWithFormat:@"%@ (%ld).%@", stem, (long)i, ext]
                : [NSString stringWithFormat:@"%@ (%ld)", stem, (long)i];
            destURL = [downloadsDir URLByAppendingPathComponent:candidate];
        }

        NSError *writeErr = nil;
        if ([data writeToURL:destURL options:NSDataWritingAtomic error:&writeErr]) {
            NSData *jsonName = [NSJSONSerialization dataWithJSONObject:@[destURL.lastPathComponent ?: safeName] options:0 error:nil];
            NSString *arrLit = jsonName ? [[NSString alloc] initWithData:jsonName encoding:NSUTF8StringEncoding] : @"[]";
            NSString *js = [NSString stringWithFormat:@"window.DotlineOnePx?.onNativeSaved?.((%@)[0]);", arrLit];
            [self.webView evaluateJavaScript:js completionHandler:nil];
            return;
        }
    }

    [self openSavePanelWithData:data filename:safeName directoryURL:downloadsDir];
}

@end

int main(int argc, const char * argv[]) {
    @autoreleasepool {
        NSApplication *app = [NSApplication sharedApplication];
        [app setActivationPolicy:NSApplicationActivationPolicyRegular];
        DotlineAppDelegate *delegate = [[DotlineAppDelegate alloc] init];
        app.delegate = delegate;
        [app run];
    }
    return 0;
}
