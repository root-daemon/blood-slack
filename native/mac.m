// What Blood's window toolkit does not offer on the Mac: right clicks, dropped files, the window's
// place on screen, and hiding instead of quitting when the window is closed.
#import <AppKit/AppKit.h>
#import <QuartzCore/CAMetalLayer.h>
#import <Network/Network.h>
#import <UserNotifications/UserNotifications.h>
#import <objc/runtime.h>
#include <notify.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

enum { EV_RIGHT = 1, EV_DROP = 2, EV_DRAG_IN = 3, EV_DRAG_OUT = 4 };

static NSMutableArray<NSDictionary *> *g_events; // main thread only
static _Atomic uint64_t g_woken; // when the window was last woken
static __weak NSWindow *g_window;
static atomic_bool g_denied;

static void wake_window(void) {
    @autoreleasepool {
        atomic_store(&g_woken, clock_gettime_nsec_np(CLOCK_UPTIME_RAW));
        [NSApp postEvent:[NSEvent otherEventWithType:NSEventTypeApplicationDefined location:NSZeroPoint modifierFlags:0 timestamp:0
                                        windowNumber:0 context:nil subtype:0 data1:0 data2:0] atStart:NO];
    }
}

static _Atomic uint64_t g_due; // when the next wake is planned, or 0

static void wake_if_due(uint64_t due) {
    if (atomic_compare_exchange_strong(&g_due, &due, 0)) wake_window();
}

// Lets the window loop run once, at most `ms` from now. News that arrives in a burst shares one
// wake, because every wake that finds news costs a redraw. Safe from any thread.
void bs_mac_wake(uint32_t ms) {
    uint64_t now = clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
    uint64_t want = now + ms * NSEC_PER_MSEC, next_frame = atomic_load(&g_woken) + 16 * NSEC_PER_MSEC;
    if (want < next_frame) want = next_frame;
    uint64_t due = atomic_load(&g_due);
    while (due == 0 || want < due) {
        if (!atomic_compare_exchange_weak(&g_due, &due, want)) continue;
        if (want <= now) wake_if_due(want);
        else dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(want - now)), dispatch_get_main_queue(), ^{ wake_if_due(want); });
        return;
    }
}

static void push(int kind, NSView *view, NSPoint in_window, NSArray<NSString *> *paths) {
    NSPoint p = [view convertPoint:in_window fromView:nil];
    double y = view.isFlipped ? p.y : view.bounds.size.height - p.y;
    if (g_events.count > 64) [g_events removeObjectAtIndex:0];
    [g_events addObject:@{@"k": @(kind), @"x": @(p.x), @"y": @(y), @"p": paths ?: @[]}];
    wake_window();
}

static void right_down(NSView *self, SEL _cmd, NSEvent *e) {
    (void)_cmd;
    push(EV_RIGHT, self, e.locationInWindow, nil);
}

static NSArray<NSString *> *file_paths(id<NSDraggingInfo> info) {
    NSArray<NSURL *> *urls = [info.draggingPasteboard readObjectsForClasses:@[NSURL.class]
                                                                    options:@{NSPasteboardURLReadingFileURLsOnlyKey: @YES}];
    NSMutableArray *out = [NSMutableArray array];
    for (NSURL *u in urls) {
        BOOL dir = NO;
        if (u.path && [NSFileManager.defaultManager fileExistsAtPath:u.path isDirectory:&dir] && !dir) [out addObject:u.path];
    }
    return out;
}

static NSDragOperation drag_in(NSView *self, SEL _cmd, id<NSDraggingInfo> info) {
    (void)_cmd;
    if (file_paths(info).count == 0) return NSDragOperationNone;
    push(EV_DRAG_IN, self, info.draggingLocation, nil);
    return NSDragOperationCopy;
}

static void drag_out(NSView *self, SEL _cmd, id<NSDraggingInfo> info) {
    (void)_cmd;
    push(EV_DRAG_OUT, self, info ? info.draggingLocation : NSZeroPoint, nil);
}

static BOOL drop(NSView *self, SEL _cmd, id<NSDraggingInfo> info) {
    (void)_cmd;
    NSArray *paths = file_paths(info);
    push(paths.count ? EV_DROP : EV_DRAG_OUT, self, info.draggingLocation, paths);
    return paths.count > 0;
}

// Closing hides the app, so notifications keep coming. Command+Q still quits.
static BOOL should_close(id self, SEL _cmd, NSWindow *w) {
    (void)self; (void)_cmd; (void)w;
    [NSApp hide:nil];
    return NO;
}

static NSView *drawing_view(NSView *v) {
    if ([NSStringFromClass(v.class) isEqualToString:@"UiMetalView"]) return v;
    for (NSView *s in v.subviews) { NSView *hit = drawing_view(s); if (hit) return hit; }
    return nil;
}

// Returns 1 once the window is found and set up. Call from the main thread after it opens.
int32_t bs_mac_attach(void) {
    @autoreleasepool {
        if (g_window) return 1;
        for (NSWindow *w in NSApp.windows) {
            NSView *view = w.contentView ? drawing_view(w.contentView) : nil;
            if (!view) continue;
            g_events = [NSMutableArray array];
            g_window = w;
            Class c = view.class;
            class_replaceMethod(c, @selector(rightMouseDown:), (IMP)right_down, "v@:@");
            class_replaceMethod(c, @selector(draggingEntered:), (IMP)drag_in, "Q@:@");
            class_replaceMethod(c, @selector(draggingExited:), (IMP)drag_out, "v@:@");
            class_replaceMethod(c, @selector(performDragOperation:), (IMP)drop, "c@:@");
            // Two full-size buffers are enough; the toolkit asks for three.
            if ([view.layer isKindOfClass:CAMetalLayer.class]) ((CAMetalLayer *)view.layer).maximumDrawableCount = 2;
            [NSNotificationCenter.defaultCenter addObserverForName:NSWindowDidChangeOcclusionStateNotification object:w queue:nil
                                                        usingBlock:^(NSNotification *n) { (void)n; bs_mac_wake(0); }];
            [view registerForDraggedTypes:@[NSPasteboardTypeFileURL]];
            if (w.delegate) class_replaceMethod([(NSObject *)w.delegate class], @selector(windowShouldClose:), (IMP)should_close, "c@:@");
            if (NSBundle.mainBundle.bundleIdentifier) {
                [UNUserNotificationCenter.currentNotificationCenter getNotificationSettingsWithCompletionHandler:^(UNNotificationSettings *s) {
                    atomic_store(&g_denied, s.authorizationStatus == UNAuthorizationStatusDenied);
                }];
            }
            return 1;
        }
        return 0;
    }
}

// Takes the oldest event. Paths are separated by newlines. Returns its kind, or 0 for none.
int32_t bs_mac_next(double *x, double *y, uint8_t *buf, size_t cap, uint64_t *len) {
    @autoreleasepool {
        *len = 0;
        NSDictionary *e = g_events.firstObject;
        if (!e) return 0;
        [g_events removeObjectAtIndex:0];
        *x = [e[@"x"] doubleValue];
        *y = [e[@"y"] doubleValue];
        NSData *d = [[(NSArray *)e[@"p"] componentsJoinedByString:@"\n"] dataUsingEncoding:NSUTF8StringEncoding];
        if (d.length <= cap) { memcpy(buf, d.bytes, d.length); *len = d.length; }
        return [e[@"k"] intValue];
    }
}

static NSString *screen_id(NSScreen *s) {
    CFUUIDRef u = CGDisplayCreateUUIDFromDisplayID([s.deviceDescription[@"NSScreenNumber"] unsignedIntValue]);
    if (!u) return @"";
    NSString *out = CFBridgingRelease(CFUUIDCreateString(NULL, u));
    CFRelease(u);
    return out;
}

// Where the window is, relative to its display. Returns the length of the display's id, or 0.
int32_t bs_mac_frame(double *x, double *y, double *w, double *h, uint8_t *buf, size_t cap) {
    @autoreleasepool {
        NSWindow *win = g_window;
        if (!win.screen || (win.styleMask & NSWindowStyleMaskFullScreen)) return 0;
        NSData *d = [screen_id(win.screen) dataUsingEncoding:NSUTF8StringEncoding];
        if (d.length == 0 || d.length > cap) return 0;
        NSRect f = win.frame, s = win.screen.frame;
        *x = f.origin.x - s.origin.x; *y = f.origin.y - s.origin.y; *w = f.size.width; *h = f.size.height;
        memcpy(buf, d.bytes, d.length);
        return (int32_t)d.length;
    }
}

// Where to open the window so it is back in its old place. Returns 0 when its display is gone or
// that place is off screen.
int32_t bs_mac_origin(double *x, double *y, double h, const uint8_t *display, size_t len) {
    @autoreleasepool {
        NSString *want = [[NSString alloc] initWithBytes:display length:len encoding:NSUTF8StringEncoding];
        for (NSScreen *s in NSScreen.screens) {
            if (![screen_id(s) isEqualToString:want]) continue;
            NSPoint at = NSMakePoint(s.frame.origin.x + *x, s.frame.origin.y + *y);
            // The title bar has to stay reachable.
            if (!NSPointInRect(NSMakePoint(at.x + 60, at.y + h - 20), s.frame)) return 0;
            *x = at.x; *y = at.y;
            return 1;
        }
        return 0;
    }
}

// 0 while the window is hidden or completely covered, when drawing it would be wasted.
int32_t bs_mac_visible(void) {
    NSWindow *w = g_window;
    return !w || (w.occlusionState & NSWindowOcclusionStateVisible) ? 1 : 0;
}

int32_t bs_mac_notifications_denied(void) { return atomic_load(&g_denied) ? 1 : 0; }

void bs_mac_activate(void) { [NSApp activateIgnoringOtherApps:YES]; [g_window makeKeyAndOrderFront:nil]; }

// Slack's web huddles run in Chrome and Firefox but not Safari. Returns the browser to use instead
// of the default one, as 1 (Chrome) or 2 (Firefox), or 0 to keep the default.
int32_t bs_mac_huddle_browser(void) {
    @autoreleasepool {
        NSURL *app = [NSWorkspace.sharedWorkspace URLForApplicationToOpenURL:[NSURL URLWithString:@"https://slack.com"]];
        if (![[NSBundle bundleWithURL:app].bundleIdentifier isEqualToString:@"com.apple.Safari"]) return 0;
        if ([NSWorkspace.sharedWorkspace URLForApplicationWithBundleIdentifier:@"com.google.Chrome"]) return 1;
        return [NSWorkspace.sharedWorkspace URLForApplicationWithBundleIdentifier:@"org.mozilla.firefox"] ? 2 : 0;
    }
}

// Runs one `security` command, sent over stdin so a token never shows up in the process list.
int32_t bs_mac_keychain(const uint8_t *command, size_t len) {
    FILE *p = popen("/usr/bin/security -i >/dev/null 2>&1", "w");
    if (!p) return -1;
    fwrite(command, 1, len, p);
    return pclose(p) == 0 ? 0 : -1;
}

// Hides or shows what is typed in the terminal.
void bs_mac_echo(int32_t on) {
    struct termios t;
    if (tcgetattr(STDIN_FILENO, &t) != 0) return;
    if (on) t.c_lflag |= ECHO; else t.c_lflag &= ~(tcflag_t)ECHO;
    tcsetattr(STDIN_FILENO, TCSANOW, &t);
}

// Test only: drops a file on the window the way AppKit would.
@interface BsDrop : NSObject
@property NSPasteboard *draggingPasteboard;
@property NSPoint draggingLocation;
@end
@implementation BsDrop
@end

void bs_mac_test_drop(double x, double y, const uint8_t *path, size_t len) {
    @autoreleasepool {
        id v = drawing_view(g_window.contentView);
        BsDrop *d = [BsDrop new];
        d.draggingPasteboard = [NSPasteboard pasteboardWithUniqueName];
        d.draggingLocation = NSMakePoint(x, ((NSView *)v).bounds.size.height - y);
        NSString *p = [[NSString alloc] initWithBytes:path length:len encoding:NSUTF8StringEncoding];
        [d.draggingPasteboard writeObjects:@[[NSURL fileURLWithPath:p]]];
        if ([v draggingEntered:(id)d] != NSDragOperationNone) [v performDragOperation:(id)d];
        [d.draggingPasteboard releaseGlobally];
    }
}

// Test only: a real right click, sent through AppKit.
void bs_mac_test_right(double x, double y) {
    @autoreleasepool {
        NSWindow *w = g_window;
        NSView *v = drawing_view(w.contentView);
        for (int i = 0; i < 2; i++)
            [NSApp postEvent:[NSEvent mouseEventWithType:i ? NSEventTypeRightMouseUp : NSEventTypeRightMouseDown
                                                location:NSMakePoint(x, v.bounds.size.height - y) modifierFlags:0
                                               timestamp:NSProcessInfo.processInfo.systemUptime windowNumber:w.windowNumber
                                                 context:nil eventNumber:0 clickCount:1 pressure:1] atStart:NO];
    }
}

// -- The network --------------------------------------------------------------------------------

static _Atomic uint64_t g_network_changes; // times the Mac joined or switched networks
static nw_path_monitor_t g_monitor;

// Starts counting the times the Mac gets onto a network, so waiting retries can go at once. The
// first report is the network the app started on, which is no change. With `test`, the test
// notification counts too, because the fake server's network going away is not the Mac's.
void bs_mac_network_watch(int32_t test) {
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        dispatch_queue_t queue = dispatch_queue_create("local.blood-slack.network", DISPATCH_QUEUE_SERIAL);
        g_monitor = nw_path_monitor_create();
        __block nw_path_t last = nil;
        nw_path_monitor_set_update_handler(g_monitor, ^(nw_path_t path) {
            bool up = nw_path_get_status(path) == nw_path_status_satisfied;
            bool was_up = last && nw_path_get_status(last) == nw_path_status_satisfied;
            if (last && up && (!was_up || !nw_path_is_equal(last, path))) atomic_fetch_add(&g_network_changes, 1);
            last = path;
        });
        nw_path_monitor_set_queue(g_monitor, queue);
        nw_path_monitor_start(g_monitor);
        if (test) {
            int token;
            notify_register_dispatch("local.blood-slack.test.network", &token, queue, ^(int t) { (void)t; atomic_fetch_add(&g_network_changes, 1); });
        }
    });
}

uint64_t bs_mac_network_changes(void) { return atomic_load(&g_network_changes); }
