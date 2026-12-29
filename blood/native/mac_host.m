// Native macOS host for Cicada Blood: menu bar status item, menu action queue with a
// wakeup pipe for ui.app.Shell.fd, preferred-locale lookup, and a small run-loop pump
// for the headless --selftest path. ARC is enabled (see package.blood c_flags).
//
// THREADING CONTRACT (read before calling from anywhere but the main thread)
// These touch AppKit and must be called on the main thread: cicada_host_start,
// cicada_host_prepare_accessory, cicada_host_set_status, cicada_host_set_subtitle_shown,
// cicada_host_set_capture_shown, cicada_host_open_folder, cicada_host_teardown. start,
// set_status, the two shown setters, open_folder and teardown hop through on_main()
// themselves, so a background call is safe and becomes a no-op hop on the main thread;
// prepare_accessory calls AppKit directly and has no hop, so it must be called on the main
// thread.
// These take g_queue_lock, which the main thread can be holding while blocked in
// on_main()'s dispatch_sync: cicada_host_wake_fd, cicada_host_poll_action. They must be
// called from the main thread; calling them from a background thread while the main
// thread is inside one of the AppKit entry points above can self-deadlock on that mutex.
// cicada_host_quit_requested and cicada_host_pump are safe anywhere.

#import <AppKit/AppKit.h>
#import <CoreFoundation/CoreFoundation.h>
#import <Foundation/Foundation.h>
#import <stdatomic.h>
#import <stdbool.h>
#import <stdint.h>
#import <stdlib.h>
#import <string.h>
#import <unistd.h>
#import <fcntl.h>
#import <objc/runtime.h>
#import <pthread.h>

enum {
    CICADA_ACTION_NONE = 0,
    CICADA_ACTION_OPEN_PANEL = 1,
    CICADA_ACTION_START = 2,
    CICADA_ACTION_STOP = 3,
    CICADA_ACTION_QUIT = 4,
    CICADA_ACTION_TOGGLE_SUBTITLE = 5,
    CICADA_ACTION_TOGGLE_CAPTURE = 6,
    CICADA_ACTION_EXPORT = 7,
    // Show the current meeting's folder in Finder. Blood owns the path, so the menu only
    // reports the click; a missing folder is Blood's failure to report, not a silent no-op.
    CICADA_ACTION_OPEN_RECORD_FOLDER = 8,
};

// This file's public ABI is the cicada_host_* namespace; every helper above is static. The
// attribute keeps an export visible even if the build ever adds -fvisibility=hidden. The
// older exports predate it and keep their exact signatures.
#define CICADA_HOST_EXPORT __attribute__((visibility("default")))

#define CICADA_QUEUE_CAP 32
// Longest single sleep inside cicada_host_pump, so a wakeup or signal is noticed promptly
// while the deadline itself is measured, not guessed from run-loop coalescing.
#define CICADA_PUMP_SLICE 0.002

static pthread_mutex_t g_queue_lock = PTHREAD_MUTEX_INITIALIZER;
static uint64_t g_queue[CICADA_QUEUE_CAP];
static uint32_t g_q_head = 0;
static uint32_t g_q_tail = 0;
static uint32_t g_q_count = 0;
static int g_wake_pipe[2] = {-1, -1};
static atomic_bool g_quit_requested = false;
// Set by teardown so a later poll_action cannot silently reopen fds; start() re-arms it.
static atomic_bool g_torn_down = false;
static atomic_bool g_wake_pipe_failed = false;

@class CicadaMenuTarget;

static NSStatusItem *g_status_item = nil;
static NSStatusBar *g_status_bar = nil;
static NSMenuItem *g_start_item = nil;
static NSMenuItem *g_stop_item = nil;
static NSMenuItem *g_subtitle_item = nil;
static NSMenuItem *g_capture_item = nil;
static NSMenuItem *g_export_item = nil;
static NSMenuItem *g_record_folder_item = nil;
static CicadaMenuTarget *g_menu_target = nil;
static id g_policy_observer = nil;
static id g_terminate_observer = nil;
static NSString *g_app_label = nil;
// Last requested status, so a set_status before start() is not lost. Main thread only.
static uint64_t g_status = 0;
// Last requested checkmark states, for the same reason: a setter can run before start()
// creates the items. Main thread only.
// Both default to 0 (unchecked). Blood's own defaults live in logic.blood and are pushed
// by sync_menu on the first frame, so hard-coding the subtitle default here would be a
// second source of truth that goes stale if Blood's default ever flips.
static uint64_t g_subtitle_shown = 0;
static uint64_t g_capture_shown = 0;

// Every AppKit call here must run on the main thread, and dispatch_sync from the main
// thread deadlocks, so the hop lives in one place.
static void on_main(void (^block)(void)) {
    if (NSThread.isMainThread) {
        block();
    } else {
        dispatch_sync(dispatch_get_main_queue(), block);
    }
}

@interface CicadaMenuTarget : NSObject
- (void)onOpenPanel:(id)sender;
- (void)onStart:(id)sender;
- (void)onStop:(id)sender;
- (void)onToggleSubtitle:(id)sender;
- (void)onToggleCapture:(id)sender;
- (void)onExport:(id)sender;
- (void)onOpenRecordFolder:(id)sender;
- (void)onQuit:(id)sender;
@end

// Defined below; onQuit: uses it, so it is declared before the implementation.
static void note_quit_request(void);

static bool ensure_wake_pipe(void) {
    pthread_mutex_lock(&g_queue_lock);
    if (atomic_load(&g_torn_down)) {
        pthread_mutex_unlock(&g_queue_lock);
        return false;
    }
    if (g_wake_pipe[0] < 0) {
        if (pipe(g_wake_pipe) == 0) {
            for (int i = 0; i < 2; i++) {
                int fl = fcntl(g_wake_pipe[i], F_GETFL, 0);
                if (fl >= 0) (void)fcntl(g_wake_pipe[i], F_SETFL, fl | O_NONBLOCK);
                (void)fcntl(g_wake_pipe[i], F_SETFD, FD_CLOEXEC);
            }
        } else {
            // Without the pipe the ui host degrades to its 250 ms poll; say so once.
            if (!atomic_exchange(&g_wake_pipe_failed, true)) {
                fprintf(stderr, "cicada_host: wake pipe() failed (errno %d); menu actions "
                                "will arrive on the next poll\n", errno);
            }
        }
    }
    bool ok = g_wake_pipe[0] >= 0 && g_wake_pipe[1] >= 0;
    pthread_mutex_unlock(&g_queue_lock);
    return ok;
}

static void enqueue_action(uint64_t action) {
    ensure_wake_pipe();
    // The byte is written under the same lock that guards the queue, so poll_action can
    // tell "queue empty" and "pipe drained" apart without losing a wakeup in between.
    // Both pipe ends are O_NONBLOCK, so this write never blocks.
    pthread_mutex_lock(&g_queue_lock);
    bool pushed = false;
    if (g_q_count < CICADA_QUEUE_CAP) {
        g_queue[g_q_tail] = action;
        g_q_tail = (g_q_tail + 1u) % CICADA_QUEUE_CAP;
        g_q_count++;
        pushed = true;
    }
    if (pushed && g_wake_pipe[1] >= 0) {
        uint8_t byte = 1;
        (void)write(g_wake_pipe[1], &byte, 1);
    }
    pthread_mutex_unlock(&g_queue_lock);
}

@implementation CicadaMenuTarget
- (void)onOpenPanel:(id)sender {
    (void)sender;
    // No forced activation: the panel is a non-activating floating window, and
    // activateIgnoringOtherApps: would steal focus and duplicate the ui package's own
    // activation.
    enqueue_action(CICADA_ACTION_OPEN_PANEL);
}
- (void)onStart:(id)sender {
    (void)sender;
    enqueue_action(CICADA_ACTION_START);
}
- (void)onStop:(id)sender {
    (void)sender;
    enqueue_action(CICADA_ACTION_STOP);
}
// The checkmark is Blood's decision, not the click's: the item stays as it was until
// cicada_host_set_subtitle_shown reports what actually happened.
- (void)onToggleSubtitle:(id)sender {
    (void)sender;
    enqueue_action(CICADA_ACTION_TOGGLE_SUBTITLE);
}
- (void)onToggleCapture:(id)sender {
    (void)sender;
    enqueue_action(CICADA_ACTION_TOGGLE_CAPTURE);
}
// One-shot, no checkmark. The transcript lives in Blood, so the item cannot know whether
// there is anything to export; Blood answers "nothing to export" in the panel and log.
- (void)onExport:(id)sender {
    (void)sender;
    enqueue_action(CICADA_ACTION_EXPORT);
}
// Same one-shot shape: whether a meeting folder exists is Blood's knowledge, so the item is
// always enabled and the click only reports the request.
- (void)onOpenRecordFolder:(id)sender {
    (void)sender;
    enqueue_action(CICADA_ACTION_OPEN_RECORD_FOLDER);
}
- (void)onQuit:(id)sender {
    (void)sender;
    // Belt and braces: the flag alone would leave the tap and speech running, because
    // ui.app's QuitPolicy.Explicit ignores terminate. Route through AppKit so the menu
    // item and Cmd+Q take one path, and let the delegate hooks set the flag.
    note_quit_request();
    enqueue_action(CICADA_ACTION_QUIT);
    [NSApp terminate:nil];
}
@end

static void apply_status_icon(uint64_t status) {
    g_status = status;
    if (g_status_item == nil || g_status_item.button == nil) return;
    NSString *symbol = @"waveform";
    NSString *tip = @"知了 — 空闲";
    if (status == 1) {
        symbol = @"waveform.circle.fill";
        tip = @"知了 — 正在听";
    } else if (status == 2) {
        symbol = @"exclamationmark.triangle";
        tip = @"知了 — 错误";
    }
    NSImage *image = nil;
    if ([NSImage respondsToSelector:@selector(imageWithSystemSymbolName:accessibilityDescription:)]) {
        image = [NSImage imageWithSystemSymbolName:symbol
                           accessibilityDescription:(g_app_label != nil ? g_app_label : @"知了")];
    }
    if (image != nil) {
        image.template = YES;
        g_status_item.button.image = image;
        g_status_item.button.title = @"";
    } else if (g_status_item.button.image == nil) {
        // No SF Symbols (macOS 10.15 or older): show a glyph so the item stays clickable.
        g_status_item.button.title = @"◎";
    }
    g_status_item.button.toolTip = tip;
    // VoiceOver reads the state too; the plain app name would drop it.
    g_status_item.button.accessibilityLabel = tip;
    if (g_start_item != nil) g_start_item.enabled = (status != 1);
    if (g_stop_item != nil) g_stop_item.enabled = (status == 1);
}

// The two toggles are not gated on the listening state, so only the checkmark changes
// here. They are independent: the subtitle bar and the capture override each keep their
// own state. The cache is updated even when the item does not exist yet, so a setter
// that runs before start() is applied when setup_status_item creates the item.
static uint64_t apply_checkmark(uint64_t *cache, NSMenuItem *item, uint64_t on) {
    uint64_t state = on ? 1u : 0u;
    *cache = state;
    if (item != nil) {
        item.state = (state ? NSControlStateValueOn : NSControlStateValueOff);
    }
    return state;
}

static uint64_t apply_subtitle_shown(uint64_t on) {
    return apply_checkmark(&g_subtitle_shown, g_subtitle_item, on);
}

static uint64_t apply_capture_shown(uint64_t on) {
    return apply_checkmark(&g_capture_shown, g_capture_item, on);
}

static void setup_status_item(void) {
    if (g_status_item != nil) return;
    if (!g_menu_target) g_menu_target = [CicadaMenuTarget new];

    NSStatusBar *bar = [NSStatusBar systemStatusBar];
    NSStatusItem *item = [bar statusItemWithLength:NSVariableStatusItemLength];
    if (item == nil) return;
    g_status_bar = bar;

    NSMenu *menu = [[NSMenu alloc] initWithTitle:@"知了"];
    // AppKit would otherwise recompute enabled state through validation and undo the
    // start/stop gating below.
    menu.autoenablesItems = NO;
    NSMenuItem *openItem = [[NSMenuItem alloc] initWithTitle:@"打开面板"
                                                      action:@selector(onOpenPanel:)
                                               keyEquivalent:@""];
    openItem.target = g_menu_target;
    [menu addItem:openItem];

    [menu addItem:[NSMenuItem separatorItem]];

    NSMenuItem *startItem = [[NSMenuItem alloc] initWithTitle:@"开始听"
                                                       action:@selector(onStart:)
                                                keyEquivalent:@""];
    startItem.target = g_menu_target;
    g_start_item = startItem;
    [menu addItem:startItem];

    NSMenuItem *stopItem = [[NSMenuItem alloc] initWithTitle:@"停止"
                                                      action:@selector(onStop:)
                                               keyEquivalent:@""];
    stopItem.target = g_menu_target;
    g_stop_item = stopItem;
    [menu addItem:stopItem];

    // Two toggles, below start/stop and above the separator before quit. They are never
    // disabled by the listening state: the subtitle bar and the capture override work
    // whether or not the app is listening.
    NSMenuItem *subtitleItem = [[NSMenuItem alloc] initWithTitle:@"字幕条"
                                                         action:@selector(onToggleSubtitle:)
                                                  keyEquivalent:@""];
    subtitleItem.target = g_menu_target;
    g_subtitle_item = subtitleItem;
    [menu addItem:subtitleItem];

    NSMenuItem *captureItem = [[NSMenuItem alloc] initWithTitle:@"共享屏幕时让对方看到"
                                                        action:@selector(onToggleCapture:)
                                                 keyEquivalent:@""];
    captureItem.target = g_menu_target;
    g_capture_item = captureItem;
    [menu addItem:captureItem];

    // One-shot export, always enabled: whether there is a transcript is Blood's knowledge,
    // and exporting a partial one is legitimate.
    NSMenuItem *exportItem = [[NSMenuItem alloc] initWithTitle:@"导出富文本"
                                                        action:@selector(onExport:)
                                                 keyEquivalent:@""];
    exportItem.target = g_menu_target;
    g_export_item = exportItem;
    [menu addItem:exportItem];

    // One-shot, always enabled, directly below the export: the meeting folder may not exist
    // yet, and the app decides what to say about that. Creating or substituting a parent here
    // would hide a real failure from the Blood side that reports it.
    NSMenuItem *recordFolderItem = [[NSMenuItem alloc] initWithTitle:@"打开录制文件夹"
                                                             action:@selector(onOpenRecordFolder:)
                                                      keyEquivalent:@""];
    recordFolderItem.target = g_menu_target;
    g_record_folder_item = recordFolderItem;
    [menu addItem:recordFolderItem];

    [menu addItem:[NSMenuItem separatorItem]];

    NSMenuItem *quitItem = [[NSMenuItem alloc] initWithTitle:@"退出"
                                                      action:@selector(onQuit:)
                                               keyEquivalent:@"q"];
    quitItem.target = g_menu_target;
    [menu addItem:quitItem];

    item.menu = menu;
    g_status_item = item;
    apply_status_icon(g_status);
    // Same cached-state pattern as the status icon above: a setter that ran before the
    // menu existed is replayed onto the fresh items here.
    apply_subtitle_shown(g_subtitle_shown);
    apply_capture_shown(g_capture_shown);
}

// NSStatusBar talks to the window server through CGSConnectionByID, which asserts
// (CGAtomicGet(&is_initialized)) unless NSApplication exists. Blood calls start() before
// ui.app.Runner.open creates the app object, so the app must be materialized here first.
// Creating it is enough: the ui host still owns finishLaunching and the run loop.
static NSApplication *ensure_app_on_main(void) {
    NSApplication *app = [NSApplication sharedApplication];
    if (app != nil && app.activationPolicy == NSApplicationActivationPolicyRegular) {
        [app setActivationPolicy:NSApplicationActivationPolicyAccessory];
    }
    return app;
}

// ARC treats a bare `id *` parameter as __autoreleasing, which cannot point at a global;
// the explicit __strong qualifier lets this write the global back to nil.
static void remove_observer(id __strong *slot) {
    if (*slot != nil) {
        [NSNotificationCenter.defaultCenter removeObserver:*slot];
        *slot = nil;
    }
}

// Ask the ui host to leave its blocking poll now. The runner watches the wake fd, so a
// byte there returns its poll_window at once and the GUI loop sees the quit flag on the
// next turn instead of after its 60 s idle timeout.
static void request_host_wakeup(void) {
    pthread_mutex_lock(&g_queue_lock);
    if (g_wake_pipe[1] >= 0) {
        uint8_t byte = 1;
        (void)write(g_wake_pipe[1], &byte, 1);
    }
    pthread_mutex_unlock(&g_queue_lock);
}

static void note_quit_request(void) {
    atomic_store(&g_quit_requested, true);
    request_host_wakeup();
}

// One observer owns the quit flag. NSApplicationWillTerminateNotification alone is not
// enough: the ui host's delegate answers applicationShouldTerminate: with
// NSTerminateCancel so Blood can unwind, which means willTerminate never fires for Cmd+Q
// or an AppleScript quit. Worse, both of the host's own quit entries (the cmdQuit: menu
// action and handleQuitAppleEvent:withReplyEvent:) push EV_QUIT and never call terminate:
// at all, so the decision point is only half the story. All three are hooked: whatever
// path the user takes, the flag is set and the blocked runner is woken.
static NSInteger cicada_should_terminate(id self, SEL _cmd, NSApplication *sender);

static IMP g_orig_should_terminate = NULL;
static BOOL g_should_terminate_hooked = NO;
static IMP g_orig_cmd_quit = NULL;
static BOOL g_cmd_quit_hooked = NO;
static IMP g_orig_quit_apple_event = NULL;
static BOOL g_quit_apple_event_hooked = NO;

static NSInteger cicada_should_terminate(id self, SEL _cmd, NSApplication *sender) {
    note_quit_request();
    // An IMP is a plain C function pointer, not a block: call it through a matching
    // function type.
    if (g_orig_should_terminate != NULL) {
        NSInteger (*orig)(id, SEL, NSApplication *) =
            (NSInteger (*)(id, SEL, NSApplication *))(void *)g_orig_should_terminate;
        return orig(self, _cmd, sender);
    }
    return NSTerminateCancel;  // a host that unwinds on its own
}

static void cicada_cmd_quit(id self, SEL _cmd, id sender) {
    note_quit_request();
    if (g_orig_cmd_quit != NULL) {
        void (*orig)(id, SEL, id) = (void (*)(id, SEL, id))(void *)g_orig_cmd_quit;
        orig(self, _cmd, sender);
    }
}

static void cicada_quit_apple_event(id self, SEL _cmd, id event, id reply) {
    note_quit_request();
    if (g_orig_quit_apple_event != NULL) {
        void (*orig)(id, SEL, id, id) = (void (*)(id, SEL, id, id))(void *)g_orig_quit_apple_event;
        orig(self, _cmd, event, reply);
    }
}

static void hook_method_on_delegate(Class cls, SEL sel, IMP replacement,
                                    IMP *saved, BOOL *installed) {
    if (*installed) return;
    Method m = class_getInstanceMethod(cls, sel);
    if (m == NULL) return;
    *saved = method_setImplementation(m, replacement);
    *installed = YES;
}

// Hook whatever class the ui host installed as NSApp.delegate. The class name is not
// API, so it is discovered from the live delegate rather than hard-coded.
static void install_terminate_hook(void) {
    id delegate = NSApp.delegate;
    if (delegate == nil) return;
    Class cls = object_getClass(delegate);
    hook_method_on_delegate(cls, @selector(applicationShouldTerminate:),
                            (IMP)cicada_should_terminate,
                            &g_orig_should_terminate, &g_should_terminate_hooked);
    hook_method_on_delegate(cls, @selector(cmdQuit:),
                            (IMP)cicada_cmd_quit,
                            &g_orig_cmd_quit, &g_cmd_quit_hooked);
    hook_method_on_delegate(cls, @selector(handleQuitAppleEvent:withReplyEvent:),
                            (IMP)cicada_quit_apple_event,
                            &g_orig_quit_apple_event, &g_quit_apple_event_hooked);
}

static void install_terminate_observer(void) {
    install_terminate_hook();
    if (g_terminate_observer != nil) return;
    g_terminate_observer = [NSNotificationCenter.defaultCenter
        addObserverForName:NSApplicationWillTerminateNotification
                    object:nil
                     queue:nil
                usingBlock:^(NSNotification *note) {
                    (void)note;
                    atomic_store(&g_quit_requested, true);
                }];
}

// Blood's window host selects Regular just before finishLaunching, even for an LSUIElement
// bundle. Force the accessory policy back before AppKit presents the first window.
uint64_t cicada_host_prepare_accessory(void) {
    @autoreleasepool {
        remove_observer(&g_policy_observer);
        g_policy_observer = [NSNotificationCenter.defaultCenter
            addObserverForName:NSApplicationWillFinishLaunchingNotification
                        object:nil
                         queue:nil
                    usingBlock:^(NSNotification *note) {
                        NSApplication *app = note.object;
                        if (app.activationPolicy == NSApplicationActivationPolicyRegular) {
                            [app setActivationPolicy:NSApplicationActivationPolicyAccessory];
                        }
                    }];
        install_terminate_observer();
        // Already launched: the notification will never fire, so correct the policy now.
        // isRunning is not a usable test here, it is still 0 before [NSApp run].
        NSApplication *app = NSApp;
        if (app != nil && app.activationPolicy == NSApplicationActivationPolicyRegular) {
            [app setActivationPolicy:NSApplicationActivationPolicyAccessory];
        }
        return 1;
    }
}

uint64_t cicada_host_start(const uint8_t *title, uint64_t len) {
    @autoreleasepool {
        NSString *label = nil;
        if (title != NULL && len > 0) {
            label = [[NSString alloc] initWithBytes:title
                                             length:(NSUInteger)len
                                           encoding:NSUTF8StringEncoding];
            if (label.length == 0) label = nil;
        }
        __block uint64_t ok = 0;
        // Order matters and cannot regress: NSApplication, accessory policy, status item.
        on_main(^{
            if (label != nil) g_app_label = label;
            atomic_store(&g_torn_down, false);
            // A start is a clean slate: a quit request left over from a previous run must
            // not make the new one exit on its first turn.
            atomic_store(&g_quit_requested, false);
            (void)ensure_app_on_main();
            install_terminate_observer();
            setup_status_item();
            // Without the wake pipe the ui host still works, only at its 250 ms poll
            // cadence, so report the degraded setup instead of claiming success.
            ok = (g_status_item != nil && ensure_wake_pipe()) ? 1u : 0u;
        });
        return ok;
    }
}

int32_t cicada_host_wake_fd(void) {
    (void)ensure_wake_pipe();
    return (int32_t)g_wake_pipe[0];
}

uint64_t cicada_host_poll_action(void) {
    ensure_wake_pipe();
    uint64_t act = CICADA_ACTION_NONE;
    pthread_mutex_lock(&g_queue_lock);
    if (g_q_count > 0) {
        act = g_queue[g_q_head];
        g_q_head = (g_q_head + 1u) % CICADA_QUEUE_CAP;
        g_q_count--;
    }
    // Drain the wakeup bytes only while the queue is empty, under the queue lock: a
    // pending action keeps its byte, so the fd stays readable and the action is not
    // stranded between the drain and the pop.
    if (g_q_count == 0 && g_wake_pipe[0] >= 0) {
        uint8_t sink[64];
        while (read(g_wake_pipe[0], sink, sizeof(sink)) > 0) {}
    }
    pthread_mutex_unlock(&g_queue_lock);
    return act;
}

uint64_t cicada_host_quit_requested(void) {
    return atomic_load(&g_quit_requested) ? 1u : 0u;
}

uint64_t cicada_host_set_status(uint64_t status) {
    @autoreleasepool {
        on_main(^{ apply_status_icon(status); });
        return 1u;
    }
}

// Drives the 字幕条 checkmark from Blood's actual bar state, so the menu cannot drift from
// what is on screen. 1 -> NSControlStateValueOn, anything else -> Off; returns what was
// applied. Safe before start(): the value is cached and applied when the item is created.
uint64_t cicada_host_set_subtitle_shown(uint64_t on) {
    @autoreleasepool {
        __block uint64_t applied = 0;
        on_main(^{ applied = apply_subtitle_shown(on); });
        return applied;
    }
}

// Same shape for 共享屏幕时让对方看到: the checkmark means "show my windows in captures".
uint64_t cicada_host_set_capture_shown(uint64_t on) {
    @autoreleasepool {
        __block uint64_t applied = 0;
        on_main(^{ applied = apply_capture_shown(on); });
        return applied;
    }
}

// Opens a meeting folder in Finder. The path arrives as UTF-8 bytes from Blood. This is the
// one native call that is cleaner than the process service: a GUI app opening a folder is
// exactly NSWorkspace's job. Nothing is created and no parent is substituted, because Blood
// reports "the folder does not exist" itself; opening the nearest existing ancestor would turn
// that real failure into a silent surprise. The return is 1 once the URL was handed to the
// workspace, not the workspace's own BOOL: that BOOL only says LaunchServices accepted the
// launch, and the meaningful failure (a missing folder) surfaces afterwards on Blood's side.
CICADA_HOST_EXPORT uint64_t cicada_host_open_folder(const uint8_t *path, uint64_t len) {
    @autoreleasepool {
        if (path == NULL || len == 0) return 0;
        NSString *folder = [[NSString alloc] initWithBytes:path
                                                    length:(NSUInteger)len
                                                  encoding:NSUTF8StringEncoding];
        if (folder.length == 0) return 0;
        __block uint64_t ok = 0;
        on_main(^{
            if (NSApp == nil) return;
            NSURL *url = [NSURL fileURLWithPath:folder isDirectory:YES];
            (void)[NSWorkspace.sharedWorkspace openURL:url];
            ok = 1u;
        });
        return ok;
    }
}

// Idempotent teardown for GUI exit and the end of a selftest: drop the status item and
// its menu, stop observing, and close the wake fds so nothing outlives the run. Safe
// before start() and safe to call twice.
void cicada_host_teardown(void) {
    @autoreleasepool {
        on_main(^{
            if (g_status_item != nil) {
                g_status_item.menu = nil;
                // Remove through the bar that created it; a fresh systemStatusBar would
                // still work, but this keeps the ownership explicit.
                [(g_status_bar != nil ? g_status_bar : NSStatusBar.systemStatusBar)
                    removeStatusItem:g_status_item];
                g_status_item = nil;
            }
            g_status_bar = nil;
            g_start_item = nil;
            g_stop_item = nil;
            g_subtitle_item = nil;
            g_capture_item = nil;
            g_export_item = nil;
            g_record_folder_item = nil;
            g_menu_target = nil;
            remove_observer(&g_policy_observer);
            remove_observer(&g_terminate_observer);
            // Hand the delegate its own implementations back, so the hooks do not outlive
            // the run or stack up if a later start() re-installs them.
            id delegate = NSApp.delegate;
            if (delegate != nil) {
                Class cls = object_getClass(delegate);
                IMP *saved[3] = {&g_orig_should_terminate, &g_orig_cmd_quit, &g_orig_quit_apple_event};
                IMP mine[3] = {(IMP)cicada_should_terminate, (IMP)cicada_cmd_quit,
                               (IMP)cicada_quit_apple_event};
                SEL sels[3] = {@selector(applicationShouldTerminate:), @selector(cmdQuit:),
                               @selector(handleQuitAppleEvent:withReplyEvent:)};
                BOOL *flags[3] = {&g_should_terminate_hooked, &g_cmd_quit_hooked,
                                  &g_quit_apple_event_hooked};
                for (int i = 0; i < 3; i++) {
                    if (!*flags[i]) continue;
                    Method m = class_getInstanceMethod(cls, sels[i]);
                    if (m != NULL && method_getImplementation(m) == mine[i] && *saved[i] != NULL) {
                        method_setImplementation(m, *saved[i]);
                    }
                    *saved[i] = NULL;
                    *flags[i] = NO;
                }
            }
        });
        // Pipe and queue state are cross-thread, so they are closed outside the hop.
        pthread_mutex_lock(&g_queue_lock);
        for (int i = 0; i < 2; i++) {
            if (g_wake_pipe[i] >= 0) {
                (void)close(g_wake_pipe[i]);
                g_wake_pipe[i] = -1;
            }
        }
        g_q_head = 0;
        g_q_tail = 0;
        g_q_count = 0;
        pthread_mutex_unlock(&g_queue_lock);
        atomic_store(&g_torn_down, true);
    }
}

static NSString *normalized_locale(NSString *preferred) {
    if (preferred == nil || preferred.length == 0) return @"en-US";
    NSString *tag = [preferred stringByReplacingOccurrencesOfString:@"_" withString:@"-"];
    NSArray<NSString *> *parts = [tag componentsSeparatedByString:@"-"];
    if (parts.count == 0 || parts[0].length == 0) return @"en-US";
    // Compare whole subtags, not prefixes: "kok" is Konkani, not Korean.
    NSString *lang = parts[0].lowercaseString;
    if ([lang isEqualToString:@"zh"]) {
        for (NSUInteger i = 1; i < parts.count; i++) {
            NSString *sub = parts[i].lowercaseString;
            if ([sub isEqualToString:@"hant"] || [sub isEqualToString:@"tw"] ||
                [sub isEqualToString:@"hk"] || [sub isEqualToString:@"mo"]) {
                return @"zh-TW";
            }
        }
        return @"zh-CN";
    }
    if ([lang isEqualToString:@"ja"]) return @"ja-JP";
    if ([lang isEqualToString:@"ko"]) return @"ko-KR";
    if ([lang isEqualToString:@"en"]) return @"en-US";
    if (parts.count >= 2) return tag;
    return [tag stringByAppendingString:@"-US"];
}

// Copies UTF-8 into out, NUL-terminated and cut on a character boundary, and returns the
// bytes written without the terminator. Never leave a partial scalar behind, or the Blood
// side rejects the tag as invalid UTF-8 and silently falls back to zh-CN.
static uint64_t copy_utf8_bounded(NSString *text, char *out, uint64_t cap) {
    if (out == NULL || cap == 0) return 0;
    out[0] = '\0';
    if (text == nil) return 0;
    const char *utf8 = text.UTF8String;
    if (utf8 == NULL) return 0;
    size_t bytes = strlen(utf8);
    size_t room = (size_t)(cap - 1);
    if (bytes > room) {
        bytes = room;
        while (bytes > 0 && ((unsigned char)utf8[bytes] & 0xC0) == 0x80) bytes--;
    }
    memcpy(out, utf8, bytes);
    out[bytes] = '\0';
    return (uint64_t)bytes;
}

uint64_t cicada_host_preferred_locale(char *out, uint64_t cap) {
    @autoreleasepool {
        if (out == NULL || cap == 0) return 0;
        NSArray<NSString *> *langs = [NSLocale preferredLanguages];
        NSString *picked = normalized_locale(langs.count > 0 ? langs[0] : nil);
        return copy_utf8_bounded(picked, out, cap);
    }
}

void cicada_host_pump(double seconds) {
    if (!(seconds > 0.0)) return;
    @autoreleasepool {
        // Service the run loop with a zero timeout and sleep the remaining time in short
        // slices. CFRunLoopRunInMode's own timeout coalesces (~100 ms of slop per call), so
        // it must not be used as the clock; the deadline comes from CFAbsoluteTimeGetCurrent.
        // A run loop with no sources must not end the pump early: only the deadline does.
        CFAbsoluteTime deadline = CFAbsoluteTimeGetCurrent() + seconds;
        for (;;) {
            (void)CFRunLoopRunInMode(kCFRunLoopDefaultMode, 0.0, true);
            double remaining = deadline - CFAbsoluteTimeGetCurrent();
            if (remaining <= 0.0) break;
            double slice = remaining < CICADA_PUMP_SLICE ? remaining : CICADA_PUMP_SLICE;
            struct timespec ts = {0, (long)(slice * 1e9)};
            (void)nanosleep(&ts, NULL);
        }
    }
}
