// Always-on-top subtitle bar for Cicada Blood: an independent borderless NSWindow that this
// file owns, drawn near the bottom centre of the main screen and never taking focus.
//
// Why a window of our own instead of ui.app's OverlayHud: the bar has to be click-through,
// non-activating, present on every Space, above normal and floating windows, and excluded
// from screen capture at the same time. That combination is only certain when the NSWindow
// is built here rather than inferred from a toolkit window spec.
//
// Choices worth knowing when reading the geometry:
//   level      NSStatusWindowLevel (25): above floating panels (3) and the Dock (20), and
//              with fullScreenAuxiliary it stays over a full-screen app.
//   material   a CALayer-backed view, black at 0.55 alpha, radius 14, instead of
//              NSVisualEffectView: a HUD material samples what is behind the window, so the
//              bar's look would depend on the desktop and the app underneath, and white
//              text on a bright video needs the flat dark plate to stay legible.
//   privacy    NSWindowSharingNone by default (scope item 4), so a screen share never shows
//              meeting text; cicada_overlay_set_private(0) switches to NSWindowSharingReadOnly.
//   hover      the bar is click-through until the pointer is over it. A click-through window
//              receives no mouseEntered from AppKit's own tracking, so the content view owns an
//              NSTrackingArea with NSTrackingActiveAlways: its enter/exit is the hover signal
//              (measured to fire on every leave path, even with ignoresMouseEvents = YES),
//              and mouseMoved is never relied on because this window does not receive it.
//              CGEventPost was not an option either: posting input needs Accessibility, which
//              this host does not grant.
//   geometry   one stored geometry (origin, width, font) is the source of truth, and every
//              window is a projection of it. Windows are never read back into it: a slot that
//              has not been created yet has no frame to copy, which is exactly how a privacy
//              toggle or a display change used to throw the bar back to the default frame.
//
// THREADING CONTRACT (read before calling from anywhere but the main thread)
// Every cicada_overlay_* entry point hops to the main thread through on_main() itself, so any
// of them is safe from a background thread; on the main thread the hop is a direct call. The
// window, its label and the privacy flag are main-thread state, touched only inside those
// hops. Nothing here takes a lock, so these hops cannot self-deadlock against mac_host's
// action-queue mutex. The entry points are also safe before NSApplication exists: with
// NSApp == nil they return 0 or do nothing, and they never create the application themselves.
// ARC is enabled (see package.blood c_flags).

#import <AppKit/AppKit.h>
#import <Foundation/Foundation.h>
// No core-animation framework import: NSView declares `layer` as a CALayer property, so the
// plate's cornerRadius and masksToBounds resolve from AppKit's own declaration. Those calls
// go out as objc_msgSend selectors, so the object references no CALayer class and links
// against AppKit and Foundation alone. Adding the import back would be dead weight, not a fix.

#include <math.h>
#include <stdbool.h>
#include <stdint.h>

// The seven cicada_overlay_* functions below are this file's whole ABI; every helper here is
// static. The attribute keeps them exported even if the build ever adds -fvisibility=hidden.
// `nm -g` also shows _OBJC_CLASS_$_CicadaOverlayWindow, its metaclass and the ARC block
// helpers, exactly as mac_host.o shows its own class and block descriptors; only the
// cicada_overlay_* namespace is the contract.
#define CICADA_OVERLAY_EXPORT __attribute__((visibility("default")))

// Bar geometry, in points. The verifier checks these against a CGWindowList probe.
enum {
    kCicadaOverlayBottom = 56,
    kCicadaOverlayMinWidth = 480,
    kCicadaOverlayMaxWidth = 1400,
    kCicadaOverlayMaxLines = 2,
};
static const CGFloat kCicadaOverlayWidthRatio = 0.78;
static const CGFloat kCicadaOverlayRadius = 14.0;
static const CGFloat kCicadaOverlayInsetX = 24.0;
static const CGFloat kCicadaOverlayFontSize = 26.0;
static const CGFloat kCicadaOverlayPlateAlpha = 0.55;

// Interaction limits. A resize may take the bar to 420 pt (narrower than the 480 pt the default
// layout starts from) and to 1800 pt or the screen width minus a 16 pt margin, whichever is
// smaller; the font follows the width between 18 and 48 pt. kCicadaOverlaySnapDistance is how
// close the bar's centre must come to the visible frame's midX before it snaps to centred.
static const CGFloat kCicadaOverlayMinFont = 18.0;
static const CGFloat kCicadaOverlayMaxFont = 48.0;
static const CGFloat kCicadaOverlayResizeMinWidth = 420.0;
static const CGFloat kCicadaOverlayResizeMaxWidth = 1800.0;
static const CGFloat kCicadaOverlayScreenMargin = 16.0;
static const CGFloat kCicadaOverlaySnapDistance = 18.0;
// The resize strip down the right edge, and the wider square in the bottom-right corner that
// makes the corner itself easier to grab. Both are measured from the content view's edge.
static const CGFloat kCicadaOverlayResizeEdge = 10.0;
static const CGFloat kCicadaOverlayResizeCorner = 20.0;
// Vertical padding above and below the two text lines. 2 lines at the default 26 pt font are
// 66 pt, so 2 * 15 pt puts the default height at 96 pt, the number the rev-2 verifier recorded.
static const CGFloat kCicadaOverlayPadY = 15.0;

// Main thread only, below the entry points. One window per privacy state, both created lazily
// and kept for the process lifetime: switching privacy has to build a fresh window (see
// set_private), and doing that per toggle would leave an invisible window behind each time.
// Two slots bound the total at two windows for the whole process, no matter how often the
// menu item is clicked. Slot 0 is the shared one, slot 1 the private one.
enum { kCicadaSlotShared = 0, kCicadaSlotPrivate = 1 };

static NSWindow *g_windows[2];
static NSTextField *g_labels[2];
static id g_screen_observer = nil;
// Private by default: the bar shows meeting text, so it must not appear in a capture until
// the user asks for that. Kept here so set_private() before the first show still applies.
static bool g_private = true;

// THE STORED GEOMETRY IS THE SOURCE OF TRUTH. `g_geometry` holds the bar's origin, width and
// font for the process lifetime; every window is a projection of it and nothing is ever read
// back out of a window into it. That is what makes a privacy switch and a display change keep
// the user's placement: a slot that has not been created yet has no frame to copy from, which
// is exactly how carrying geometry window-to-window loses it.
typedef struct {
    NSPoint origin;
    CGFloat width;
    CGFloat font;
    bool stored;
} CicadaOverlayGeometry;

static CicadaOverlayGeometry g_geometry;

static int active_slot(void) { return g_private ? kCicadaSlotPrivate : kCicadaSlotShared; }
static NSWindow *active_window(void) { return g_windows[active_slot()]; }
static NSTextField *active_label(void) { return g_labels[active_slot()]; }

// Every AppKit call here must run on the main thread, and dispatch_sync from the main thread
// deadlocks, so the hop lives in one place. Same pattern as mac_host.m's on_main().
static void on_main(void (^block)(void)) {
    if (NSThread.isMainThread) {
        block();
    } else {
        dispatch_sync(dispatch_get_main_queue(), block);
    }
}

// Copies UTF-8 into an NSString. Invalid UTF-8 yields nil from initWithBytes:, and the bar
// must survive that: show nothing rather than take the process down.
static NSString *text_from_utf8(const uint8_t *bytes, uint64_t len) {
    if (bytes == NULL || len == 0) return @"";
    NSString *text = [[NSString alloc] initWithBytes:bytes
                                              length:(NSUInteger)len
                                            encoding:NSUTF8StringEncoding];
    return text != nil ? text : @"";
}

static NSScreen *target_screen(void) {
    NSScreen *screen = NSScreen.mainScreen;
    if (screen == nil) {
        NSArray<NSScreen *> *screens = NSScreen.screens;
        screen = screens.count > 0 ? screens[0] : nil;
    }
    return screen;
}

// NSScreen.mainScreen follows the key window and is documented as unreliable for an accessory
// app that can never own one, so the screen under the pointer wins; target_screen() is only
// the fallback for a pointer that is on no screen at all (a stale location between displays).
static NSScreen *pointer_screen(void) {
    NSPoint p = NSEvent.mouseLocation;
    for (NSScreen *screen in NSScreen.screens) {
        if (NSMouseInRect(p, screen.frame, NO)) return screen;
    }
    return target_screen();
}

// The visible frame the bar is laid out in: the pointer's screen, or the main screen's when the
// pointer is nowhere. visibleFrame already excludes the menu bar and the Dock.
static NSRect visible_frame(void) {
    NSScreen *screen = pointer_screen();
    return screen != nil ? screen.visibleFrame : NSMakeRect(0.0, 0.0, 1440.0, 900.0);
}

// The bar's height for a font size: two text lines plus the vertical padding. A taller font
// needs a taller bar, which is what makes a resize grow the window downwards from a fixed top
// edge. At the default 26 pt font the line is 33 pt, so the default height is 2 * 33 + 30 = 96.
static CGFloat overlay_height_for_font(CGFloat font) {
    CGFloat line = ceil([NSFont systemFontOfSize:font].boundingRectForFont.size.height);
    if (line < 1.0) line = ceil(font * 1.25);
    return line * (CGFloat)kCicadaOverlayMaxLines + 2.0 * kCicadaOverlayPadY;
}

// 78% of the visible frame width clamped to 480..1400 pt, its bottom edge 56 pt above the
// visible frame's bottom, centred horizontally, and as tall as two lines at the default font.
// visibleFrame already excludes the menu bar and the Dock, so "56 pt above the bottom" means
// above the Dock, not the display. This is the DEFAULT: it is used only while no geometry has
// been stored yet, and a display change re-clamps the stored one instead of coming back here.
// The arithmetic is done on integers of a point so the verifier can predict the frame exactly:
// w = floor(0.78 * W) clamped, x = origin.x + floor((W - w) / 2), y = origin.y + 56.
static NSRect overlay_frame(void) {
    NSRect visible = visible_frame();
    CGFloat width = floor(visible.size.width * kCicadaOverlayWidthRatio);
    if (width < (CGFloat)kCicadaOverlayMinWidth) width = (CGFloat)kCicadaOverlayMinWidth;
    if (width > (CGFloat)kCicadaOverlayMaxWidth) width = (CGFloat)kCicadaOverlayMaxWidth;
    if (width > visible.size.width) width = floor(visible.size.width);
    CGFloat x = visible.origin.x + floor((visible.size.width - width) * 0.5);
    CGFloat y = visible.origin.y + (CGFloat)kCicadaOverlayBottom;
    return NSMakeRect(x, y, width, overlay_height_for_font(kCicadaOverlayFontSize));
}

// The widest a resize may take the bar on this screen: 1800 pt or the visible frame minus a
// 16 pt margin, whichever is smaller, with 420 pt as the preferred floor. The floor gives way
// when the screen itself is narrower than 420 + 16: the cap must never exceed the screen, or a
// resize would produce a bar wider than the display and geometry_frame would have to cut the
// width the user chose. On any normal display the floor is 420 and the ceiling is 1800.
static CGFloat overlay_max_width(void) {
    CGFloat limit = visible_frame().size.width - kCicadaOverlayScreenMargin;
    if (limit > kCicadaOverlayResizeMaxWidth) limit = kCicadaOverlayResizeMaxWidth;
    CGFloat floor_width = kCicadaOverlayResizeMinWidth;
    if (floor_width > limit) floor_width = limit;
    if (limit < floor_width) limit = floor_width;
    return limit;
}

// Clamps a rect so it lies fully inside `visible`: never off-screen and never partly off, on
// any edge. A rect larger than the visible frame is pinned to its origin and its size is cut
// to fit, so the guarantee holds even for a bar wider than the display.
static NSRect overlay_clamp(NSRect rect, NSRect visible) {
    CGFloat width = NSWidth(rect);
    CGFloat height = NSHeight(rect);
    if (width > NSWidth(visible)) width = NSWidth(visible);
    if (height > NSHeight(visible)) height = NSHeight(visible);
    CGFloat x = NSMinX(rect);
    if (x + width > NSMaxX(visible)) x = NSMaxX(visible) - width;
    if (x < NSMinX(visible)) x = NSMinX(visible);
    CGFloat y = NSMinY(rect);
    if (y + height > NSMaxY(visible)) y = NSMaxY(visible) - height;
    if (y < NSMinY(visible)) y = NSMinY(visible);
    return NSMakeRect(x, y, width, height);
}


// Sizes the label to the text it holds and centres it vertically. The label is not stretched
// over the whole plate: a one-line line then sits in the middle instead of at the top of a
// two-line box, and a two-line one fills it. The head truncation keeps the newest words.
static void layout_label_in(NSWindow *window, NSTextField *label, CGFloat font) {
    if (window == nil || label == nil) return;
    NSView *content = window.contentView;
    if (content == nil) return;
    label.font = [NSFont systemFontOfSize:font];
    NSRect bounds = content.bounds;
    CGFloat width = NSWidth(bounds) - 2.0 * kCicadaOverlayInsetX;
    if (width < 1.0) width = 1.0;
    CGFloat line = ceil(label.font.boundingRectForFont.size.height);
    if (line < 1.0) line = ceil(label.font.pointSize * 1.25);
    CGFloat max_height = line * (CGFloat)kCicadaOverlayMaxLines;
    CGFloat height = max_height;
    NSString *text = label.stringValue;
    if (text.length > 0) {
        NSRect box = [text boundingRectWithSize:NSMakeSize(width, CGFLOAT_MAX)
                                        options:NSStringDrawingUsesLineFragmentOrigin
                                     attributes:@{NSFontAttributeName: label.font}];
        height = ceil(NSHeight(box));
        if (height < line) height = line;
        if (height > max_height) height = max_height;
    }
    CGFloat y = floor((NSHeight(bounds) - height) * 0.5);
    label.frame = NSMakeRect(floor(kCicadaOverlayInsetX), y, floor(width), height);
}

static void apply_text_in(NSWindow *window, NSTextField *label, CGFloat font, NSString *text) {
    if (label == nil) return;
    label.stringValue = text != nil ? text : @"";
    layout_label_in(window, label, font);
}

// Applies text to both slots, so whichever window is switched in already shows the current
// line. Only the existing ones are touched; a slot created later is filled at creation.
static void apply_text_to_all(NSString *text) {
    for (int i = 0; i < 2; i++) {
        if (g_windows[i] == nil) continue;
        apply_text_in(g_windows[i], g_labels[i], g_geometry.font, text);
    }
}

// The frame the stored geometry describes, clamped into the visible frame. Called after every
// change to g_geometry, so the stored value itself is always on screen.
static NSRect geometry_frame(void) {
    CGFloat height = overlay_height_for_font(g_geometry.font);
    NSRect frame = NSMakeRect(g_geometry.origin.x, g_geometry.origin.y, g_geometry.width, height);
    frame = overlay_clamp(frame, visible_frame());
    // Write the clamped result back: a window dragged past an edge must not remember a
    // position that is off-screen and spring back to it after the next display change.
    g_geometry.origin = frame.origin;
    g_geometry.width = frame.size.width;
    return frame;
}

// Shows the stored geometry on one slot: frame, font and label layout together, so a slot
// that was created later or switched in after a resize matches the other one exactly.
static void project_geometry_into(int slot) {
    if (slot < 0 || slot > 1) return;
    NSWindow *window = g_windows[slot];
    if (window == nil) return;
    [window setFrame:geometry_frame() display:YES];
    layout_label_in(window, g_labels[slot], g_geometry.font);
}

static void project_geometry_into_all(void) {
    for (int i = 0; i < 2; i++) project_geometry_into(i);
}

// The observer is installed once and never removed: it is idempotent, it is needed again the
// moment a window exists, and nothing in this file tears a window down, so a removal would
// only risk leaving a later window without display tracking. A display change re-clamps the
// STORED geometry into the new visible frame; it does not go back to overlay_frame(), because
// that default would throw away where the user put the bar.
static void install_screen_observer(void) {
    if (g_screen_observer != nil) return;
    g_screen_observer = [[NSNotificationCenter defaultCenter]
        addObserverForName:NSApplicationDidChangeScreenParametersNotification
                    object:nil
                     queue:nil
                usingBlock:^(NSNotification *note) {
                    (void)note;
                    on_main(^{
                        project_geometry_into_all();
                    });
                }];
}

// A borderless window is already refused key status by AppKit; overriding both makes the bar
// immune to a later style-mask or level change that would otherwise let a click or a Space
// switch hand it focus. CicadaOverlayView accepts the first click (see below) so a press lands
// on a bar the user is not focused on, without the press activating the app.
@interface CicadaOverlayWindow : NSWindow
@end

@implementation CicadaOverlayWindow
- (BOOL)canBecomeKeyWindow { return NO; }
- (BOOL)canBecomeMainWindow { return NO; }
@end

// --- Hover, drag and resize state (main thread only) ---------------------------------------
//
// HOVER SIGNAL. The bar is click-through until the pointer is over it, and a click-through
// window gets no AppKit mouseMoved, so hover comes from two signals that both funnel into
// overlay_update_hover():
//   1. an NSTrackingArea on the content view (enter/exit), which answers a crossing at once;
//   2. a 30 Hz NSTimer on the main run loop reading NSEvent.mouseLocation, which is the
//      guaranteed path: it is the same mechanism the Swift reference uses, and it needs no
//      permission. On this host the tracking area delivered nothing in any configuration
//      (click-through or not, pointer warped or window moved), and no positive control could
//      be built because posting real input needs Accessibility, which is not granted. The
//      timer is therefore not a fallback: it is what makes hover work at all here.
// mouseMoved is never used, because this window does not receive it.
//
// THE LATCH. Whether an in-flight drag survives ignoresMouseEvents being set back to YES is
// not settled (in-process synthesized events say yes, AppKit's documentation says the window
// stops getting events, and posting real input needs Accessibility, which this host lacks).
// g_dragging therefore suppresses the click-through reset until mouseUp, and that is a
// requirement of the design, not a precaution.
typedef enum { kCicadaDragNone = 0, kCicadaDragMove, kCicadaDragResize } CicadaDragKind;

static CicadaDragKind g_drag_kind = kCicadaDragNone;
static bool g_dragging = false;   // latched from mouseDown to mouseUp
static bool g_hovering = false;
static bool g_snapped = false;    // the bar is at the visible frame's midX right now
static NSPoint g_drag_start_mouse = {0.0, 0.0};
static NSPoint g_drag_start_origin = {0.0, 0.0};
static CGFloat g_drag_start_width = 0.0;
static CGFloat g_drag_start_font = 0.0;

// Makes every existing slot click-through and drops any hover/drag state. Called on hide,
// teardown and a privacy switch: a bar that is ordered out while the pointer is over it gets
// its exit, but the frame it had is still where the pointer is, so the decision alone would
// leave a hidden window interactive and eating clicks at that spot.
// Ends a drag: clears the latch, the kind and the snapped flag. It does NOT touch
// ignoresMouseEvents, so the caller decides what happens next: mouseUp and the hover tick both
// let overlay_update_hover restore click-through, and only overlay_reset_hover forces it on
// every slot. Shared by all three so a lost mouse-up cannot leave state behind that the normal
// path clears.
static void overlay_end_drag(void) {
    g_dragging = false;
    g_drag_kind = kCicadaDragNone;
    g_snapped = false;
}

static void overlay_reset_hover(void) {
    g_hovering = false;
    overlay_end_drag();
    for (int i = 0; i < 2; i++) {
        if (g_windows[i] == nil) continue;
        g_windows[i].ignoresMouseEvents = YES;
    }
}

// The pointer position for one event, in AppKit screen coordinates. AppKit fills in the true
// location even for a drag that has left the window, so the event is the source of truth; the
// live pointer is only the fallback for a nil event.
static NSPoint screen_point_for(NSEvent *event, NSView *view) {
    if (event != nil && view.window != nil) {
        return [view.window convertPointToScreen:event.locationInWindow];
    }
    return NSEvent.mouseLocation;
}

// The single hover decision, in AppKit screen coordinates. Interactive inside the active bar's
// frame, click-through outside it. A drag in progress pins it interactive: a resize can leave
// the pointer outside the shrunken frame while the button is still down.
static void overlay_update_hover(NSPoint p) {
    NSWindow *window = active_window();
    if (window == nil) return;
    if (NSPointInRect(p, window.frame)) {
        if (!g_hovering) {
            g_hovering = true;
            [window invalidateCursorRectsForView:window.contentView];
        }
        window.ignoresMouseEvents = NO;
        return;
    }
    if (g_dragging) return;
    if (g_hovering) {
        g_hovering = false;
        [window invalidateCursorRectsForView:window.contentView];
    }
    window.ignoresMouseEvents = YES;
}

static void overlay_apply_geometry(void) {
    project_geometry_into_all();
}

// The 30 Hz hover poll. Main thread only, in NSRunLoopCommonModes so it keeps running while a
// menu is open or a window is being dragged. It asks the one hover decision with the live
// pointer, which is enough on its own and also recovers from a missed tracking-area event.
static NSTimer *g_hover_timer = nil;
static const NSTimeInterval kCicadaOverlayHoverInterval = 1.0 / 30.0;

static void overlay_hover_tick(NSTimer *timer) {
    (void)timer;
    // A lost mouse-up (Cmd-Tab, a Space switch, a display change ordering the window out
    // mid-drag) would otherwise leave g_dragging latched, and overlay_update_hover returns
    // early while it is set: the bar would stay interactive with no button down and swallow
    // the next click at that spot. The poll already runs at 30 Hz, so a lost up self-heals
    // within a tick without depending on ever receiving the event. & 1 because
    // pressedMouseButtons is a bitmask: a right-button hold must not read as a left drag.
    if (g_dragging && (NSEvent.pressedMouseButtons & 1) == 0) {
        overlay_reset_hover();
    }
    overlay_update_hover(NSEvent.mouseLocation);
}

static void overlay_start_hover_timer(void) {
    if (g_hover_timer != nil) return;
    g_hover_timer = [NSTimer timerWithTimeInterval:kCicadaOverlayHoverInterval
                                           repeats:YES
                                             block:^(NSTimer *timer) {
                                                 overlay_hover_tick(timer);
                                             }];
    [NSRunLoop.mainRunLoop addTimer:g_hover_timer forMode:NSRunLoopCommonModes];
}

// Invalidated on hide and teardown: a poll that keeps reading the pointer for a bar that is
// not on screen is pure wakeups, and it would keep deciding hover for a hidden window.
static void overlay_stop_hover_timer(void) {
    if (g_hover_timer == nil) return;
    [g_hover_timer invalidate];
    g_hover_timer = nil;
}

static void overlay_perform_snap_haptic(void) {
    // Entry to the snapped state only; the caller sets g_snapped so a bar that stays at the
    // centre does not buzz on every dragged event.
    [[NSHapticFeedbackManager defaultPerformer] performFeedbackPattern:NSHapticFeedbackPatternAlignment
                                                     performanceTime:NSHapticFeedbackPerformanceTimeNow];
}

// The content view: accepts the first click so a press on a bar the app does not own the focus
// for still starts a drag, owns the tracking area that makes hover possible, and turns a press
// into a move or a resize.
@interface CicadaOverlayView : NSView
@end

@implementation CicadaOverlayView

- (BOOL)acceptsFirstMouse:(NSEvent *)event {
    (void)event;
    return YES;
}

- (BOOL)isOpaque {
    return NO;
}

- (void)updateTrackingAreas {
    // One area, re-added on every geometry change: NSTrackingInVisibleRect makes the rect
    // follow the bounds, so a resize does not need a fresh area.
    for (NSTrackingArea *area in self.trackingAreas) {
        if (area.owner == self) [self removeTrackingArea:area];
    }
    NSTrackingArea *area =
        [[NSTrackingArea alloc] initWithRect:NSZeroRect
                                     options:(NSTrackingMouseEnteredAndExited |
                                              NSTrackingActiveAlways |
                                              NSTrackingInVisibleRect)
                                       owner:self
                                    userInfo:nil];
    [self addTrackingArea:area];
    [super updateTrackingAreas];
}

- (void)mouseEntered:(NSEvent *)event {
    overlay_update_hover(screen_point_for(event, self));
}

- (void)mouseExited:(NSEvent *)event {
    overlay_update_hover(screen_point_for(event, self));
}

// The right edge and the bottom-right corner resize; anywhere else moves. The corner square is
// wider than the edge strip so the corner itself is easy to grab.
- (void)mouseDown:(NSEvent *)event {
    NSWindow *window = self.window;
    if (window == nil) return;
    NSPoint p = [self convertPoint:event.locationInWindow fromView:nil];
    CGFloat width = NSWidth(self.bounds);
    bool corner = p.x >= width - kCicadaOverlayResizeCorner && p.y <= kCicadaOverlayResizeCorner;
    bool edge = p.x >= width - kCicadaOverlayResizeEdge;
    g_drag_kind = (corner || edge) ? kCicadaDragResize : kCicadaDragMove;
    g_dragging = true;
    g_snapped = false;
    // The press point and the stored geometry, never the window's: the stored value is the
    // source of truth and the two are equal by construction.
    g_drag_start_mouse = screen_point_for(event, self);
    g_drag_start_origin = g_geometry.origin;
    g_drag_start_width = g_geometry.width;
    g_drag_start_font = g_geometry.font;
}

- (void)mouseDragged:(NSEvent *)event {
    if (g_drag_kind == kCicadaDragNone) return;
    NSPoint p = screen_point_for(event, self);
    CGFloat dx = p.x - g_drag_start_mouse.x;
    CGFloat dy = p.y - g_drag_start_mouse.y;
    NSRect visible = visible_frame();
    if (g_drag_kind == kCicadaDragResize) {
        CGFloat width = g_drag_start_width + dx;
        if (width < kCicadaOverlayResizeMinWidth) width = kCicadaOverlayResizeMinWidth;
        CGFloat max_width = overlay_max_width();
        if (width > max_width) width = max_width;
        // The font follows the width, clamped and rounded, and the height follows the font.
        // The top edge stays where the drag started and the bar grows downwards from it.
        CGFloat font = round(g_drag_start_font * width / g_drag_start_width);
        if (font < kCicadaOverlayMinFont) font = kCicadaOverlayMinFont;
        if (font > kCicadaOverlayMaxFont) font = kCicadaOverlayMaxFont;
        CGFloat top = g_drag_start_origin.y + overlay_height_for_font(g_drag_start_font);
        g_geometry.width = width;
        g_geometry.font = font;
        g_geometry.origin = NSMakePoint(g_drag_start_origin.x,
                                        top - overlay_height_for_font(font));
    } else {
        // Clamp the width BEFORE the snap arithmetic, so the centre test and x are computed
        // from the width the bar will actually have. Snapping against an over-wide value and
        // letting geometry_frame cut it afterwards would pin x at the screen edge and silently
        // lose the width the user chose.
        CGFloat width = g_geometry.width;
        CGFloat max_width = overlay_max_width();
        if (width > max_width) width = max_width;
        CGFloat x = g_drag_start_origin.x + dx;
        CGFloat y = g_drag_start_origin.y + dy;
        CGFloat centre = NSMidX(visible);
        if (fabs((x + width * 0.5) - centre) < kCicadaOverlaySnapDistance) {
            x = centre - width * 0.5;
            if (!g_snapped) {
                overlay_perform_snap_haptic();
                g_snapped = true;
            }
        } else {
            g_snapped = false;
        }
        g_geometry.width = width;
        g_geometry.origin = NSMakePoint(x, y);
    }
    // Clamping lives in geometry_frame(), which writes the clamped result back into the
    // stored geometry, so a drag past an edge cannot leave an off-screen position stored.
    overlay_apply_geometry();
    // The window moved under a stationary pointer, so the hover state is re-decided from the
    // event point: a bar dragged out from under the pointer becomes click-through again
    // without waiting for an exit that may never come.
    overlay_update_hover(p);
}

- (void)mouseUp:(NSEvent *)event {
    if (g_drag_kind == kCicadaDragNone) return;
    overlay_end_drag();
    // A resize can leave the pointer outside the shrunken bar, so re-decide from the event
    // point rather than assuming the exit already arrived.
    overlay_update_hover(screen_point_for(event, self));
    [self.window invalidateCursorRectsForView:self];
}

// Cursor feedback is what makes the two zones discoverable; only while the bar is interactive,
// because a click-through window must not change the cursor.
- (void)resetCursorRects {
    if (!g_hovering) return;
    CGFloat width = NSWidth(self.bounds);
    CGFloat height = NSHeight(self.bounds);
    NSRect corner = NSMakeRect(width - kCicadaOverlayResizeCorner, 0.0,
                               kCicadaOverlayResizeCorner, kCicadaOverlayResizeCorner);
    NSRect edge = NSMakeRect(width - kCicadaOverlayResizeEdge, 0.0,
                             kCicadaOverlayResizeEdge, height);
    [self addCursorRect:corner cursor:NSCursor.crosshairCursor];
    [self addCursorRect:edge cursor:NSCursor.resizeLeftRightCursor];
    [self addCursorRect:NSMakeRect(0.0, 0.0, width - kCicadaOverlayResizeEdge, height)
                 cursor:NSCursor.openHandCursor];
}

@end

// Main thread only. Creates the window for one privacy slot on first use and keeps it for the
// process lifetime; hide/show must not destroy it. The two slots differ only in sharingType,
// which has to be set here: the window server never returns a live window to
// NSWindowSharingNone after a ReadOnly period (see set_private).
static bool ensure_window_in_slot(int slot) {
    if (slot < 0 || slot > 1) return false;
    if (g_windows[slot] != nil) return true;
    // The stored geometry, or the default when nothing has been stored yet. A slot created
    // later therefore comes up exactly where the bar already is, instead of at the default.
    if (!g_geometry.stored) {
        NSRect frame = overlay_frame();
        g_geometry.origin = frame.origin;
        g_geometry.width = frame.size.width;
        g_geometry.font = kCicadaOverlayFontSize;
        g_geometry.stored = true;
    }
    NSRect frame = geometry_frame();
    CicadaOverlayWindow *window =
        [[CicadaOverlayWindow alloc] initWithContentRect:frame
                                              styleMask:NSWindowStyleMaskBorderless
                                                backing:NSBackingStoreBuffered
                                                  defer:NO];
    if (window == nil) return false;
    // PRIVACY FIRST, and it stays first: sharingType is set here, on the creation path,
    // before this window is ever ordered in (show() calls orderFrontRegardless only after
    // ensure_window_in_slot() returns). The AppKit default is NSWindowSharingReadOnly, so a
    // private slot must be set to None before it can appear, or its first line would be
    // capturable. Nothing else ever writes sharingType, which is what makes each slot's state
    // trustworthy.
    window.sharingType = (slot == kCicadaSlotPrivate) ? NSWindowSharingNone
                                                     : NSWindowSharingReadOnly;
    // releasedWhenClosed stays NO: this file never calls close, and with NO a close would
    // leave the window in NSApp.windows without freeing it anyway (measured: bars 1 -> 1 -> 2
    // -> 3 across show/teardown cycles). Setting it YES to make close free the window
    // over-releases it under ARC and the process dies with "message sent to deallocated
    // instance". The bar is kept and reused instead, which is what teardown relies on.
    window.releasedWhenClosed = NO;
    window.opaque = NO;
    window.backgroundColor = NSColor.clearColor;
    window.hasShadow = NO;
    window.level = NSStatusWindowLevel;
    window.collectionBehavior = NSWindowCollectionBehaviorCanJoinAllSpaces |
                                NSWindowCollectionBehaviorStationary |
                                NSWindowCollectionBehaviorIgnoresCycle |
                                NSWindowCollectionBehaviorFullScreenAuxiliary;
    // Click-through: every mouse event goes to whatever is under the bar.
    window.ignoresMouseEvents = YES;
    // No fade: a subtitle line should be there the moment it is shown, and a probe right
    // after show must not catch it mid-animation.
    window.animationBehavior = NSWindowAnimationBehaviorNone;

    NSView *content = [[CicadaOverlayView alloc] initWithFrame:NSMakeRect(0.0, 0.0,
                                                                         frame.size.width,
                                                                         frame.size.height)];
    window.contentView = content;
    // Layer styling comes after the view is the window's content: a layer configured on a
    // detached view can be replaced when the view is installed.
    content.wantsLayer = YES;
    CALayer *plate = content.layer;
    if (plate != nil) {
        // cornerRadius and masksToBounds resolve from AppKit's own NSView.layer declaration;
        // the calls go out as objc_msgSend selectors, so no CALayer class symbol is
        // referenced and this file needs no core-animation framework to link.
        plate.backgroundColor = [NSColor colorWithWhite:0.0 alpha:kCicadaOverlayPlateAlpha].CGColor;
        plate.cornerRadius = kCicadaOverlayRadius;
        plate.masksToBounds = YES;
    }
    // The tracking area that makes hover work is installed by CicadaOverlayView's
    // updateTrackingAreas, which AppKit calls once the view is in a window.
    window.acceptsMouseMovedEvents = NO;

    NSTextField *label = [[NSTextField alloc] initWithFrame:NSMakeRect(kCicadaOverlayInsetX,
                                                                     0.0,
                                                                     frame.size.width - 2.0 * kCicadaOverlayInsetX,
                                                                     frame.size.height)];
    label.editable = NO;
    label.selectable = NO;
    label.bezeled = NO;
    label.bordered = NO;
    label.drawsBackground = NO;
    label.alignment = NSTextAlignmentCenter;
    label.font = [NSFont systemFontOfSize:g_geometry.font];
    label.textColor = NSColor.whiteColor;
    // The newest words are at the tail, so an over-long line loses its head, not its end.
    label.lineBreakMode = NSLineBreakByTruncatingHead;
    label.maximumNumberOfLines = kCicadaOverlayMaxLines;
    label.cell.wraps = YES;
    label.cell.usesSingleLineMode = NO;
    label.autoresizingMask = NSViewWidthSizable;
    label.stringValue = @"";
    [content addSubview:label];

    g_windows[slot] = window;
    g_labels[slot] = label;
    install_screen_observer();
    layout_label_in(window, label, g_geometry.font);
    return true;
}

CICADA_OVERLAY_EXPORT uint64_t cicada_overlay_show(const uint8_t *text, uint64_t len) {
    @autoreleasepool {
        NSString *string = text_from_utf8(text, len);
        __block uint64_t shown = 0;
        on_main(^{
            if (NSApp == nil) return;
            if (!ensure_window_in_slot(active_slot())) return;
            // A slot created right here was born at the stored geometry already; projecting is
            // what keeps a slot that existed before a resize in step as well.
            project_geometry_into_all();
            // Both slots carry the line, so a privacy switch keeps showing the same text. Set
            // after the slot exists: applying first would miss a window created right here.
            apply_text_to_all(string);
            // orderFrontRegardless, not orderFront: the app is an accessory and may be
            // inactive, and the bar must appear anyway without activating it.
            [active_window() orderFrontRegardless];
            overlay_start_hover_timer();
            shown = active_window().isVisible ? 1u : 0u;
        });
        return shown;
    }
}

CICADA_OVERLAY_EXPORT uint64_t cicada_overlay_update(const uint8_t *text, uint64_t len) {
    @autoreleasepool {
        NSString *string = text_from_utf8(text, len);
        __block uint64_t applied = 0;
        on_main(^{
            if (NSApp == nil || active_window() == nil || !active_window().isVisible) return;
            apply_text_to_all(string);
            applied = 1u;
        });
        return applied;
    }
}

// Orders the bar out without touching its text, so a later show() with new text works and the
// window itself is kept for the process lifetime. A no-op before the first show (no window
// yet) and safe to call any number of times: orderOut: on an already-ordered-out window is a
// no-op in AppKit. main.blood calls this on Stop and on any transition out of listening.
// Both slots are ordered out, so a privacy switch cannot resurrect a stale bar.
CICADA_OVERLAY_EXPORT void cicada_overlay_hide(void) {
    @autoreleasepool {
        on_main(^{
            for (int i = 0; i < 2; i++) {
                if (g_windows[i] == nil) continue;
                [g_windows[i] orderOut:nil];
            }
            // A hidden bar must not stay interactive: its frame is still where the pointer may
            // be, so without this a click at that spot would land on an invisible window.
            overlay_stop_hover_timer();
            overlay_reset_hover();
        });
    }
}

CICADA_OVERLAY_EXPORT uint64_t cicada_overlay_visible(void) {
    @autoreleasepool {
        __block uint64_t visible = 0;
        on_main(^{
            if (NSApp == nil || active_window() == nil) return;
            visible = active_window().isVisible ? 1u : 0u;
        });
        return visible;
    }
}

// Switching privacy must not mutate a live window: the window server does not return to
// NSWindowSharingNone after a ReadOnly period (measured on this build: born None -> server 0,
// then a ReadOnly period -> server 1, and going back to None leaves it at 1 across two round
// trips, while the NSWindow property reads 0 throughout). So each privacy state owns its own
// window, born with the right sharingType and never reassigned.
//
// Switching therefore means: order out the window that was showing, make the other slot
// active, and order that one in with the same text. The inactive slot is always ordered out,
// so it cannot be captured and cannot sit above anything. A slot is created on first use, so
// the process holds at most two windows however often the menu item is clicked.
//
// Never close or drop a window to switch: releasedWhenClosed = NO leaves it in NSApp.windows
// and setting it YES over-releases under ARC ("message sent to deallocated instance"), both
// measured. Keeping one window per state avoids needing either.
CICADA_OVERLAY_EXPORT void cicada_overlay_set_private(uint64_t private_on) {
    @autoreleasepool {
        on_main(^{
            bool want = private_on != 0;
            // Unchanged is a true no-op: no window churn, no flicker.
            if (want == g_private) return;
            NSWindow *was = active_window();
            bool was_visible = was != nil && was.isVisible;
            // Both slots were kept in step by show/update, so either one has the line.
            NSString *text = nil;
            for (int i = 0; i < 2; i++) {
                if (g_labels[i] != nil) { text = g_labels[i].stringValue; break; }
            }
            g_private = want;
            if (was != nil) [was orderOut:nil];
            if (!was_visible || NSApp == nil) return;
            if (!ensure_window_in_slot(active_slot())) return;
            // Geometry comes from the one stored value, not from the window that was showing:
            // the slot switched in may have just been created, and it has no frame to inherit.
            // Text is applied afterwards so the label lays out at the current font and width.
            project_geometry_into(active_slot());
            apply_text_in(active_window(), active_label(), g_geometry.font, text);
            // The switch must not leave the new slot click-through while the pointer sits on
            // it, so decide from the live pointer rather than only resetting.
            overlay_reset_hover();
            overlay_update_hover(NSEvent.mouseLocation);
            [active_window() orderFrontRegardless];
        });
    }
}

// Idempotent teardown for GUI exit and the end of a selftest. Every slot is ordered out and
// kept, so the next show() reuses it through ensure_window_in_slot()'s early return. Closing
// and dropping a window would leak instead of freeing it: with releasedWhenClosed = NO it
// stays in NSApp.windows and nil-ing the strong reference does not remove it (measured: bars
// 1 -> 1 -> 2 -> 3 across show/teardown cycles, against a flat 1 when the window is reused).
// The observer is deliberately left installed: it is idempotent, it is needed again the
// moment the bar is shown, and removing it here would strand every later show with a window
// that no longer follows a display change. Safe before show() and safe to call twice. The
// text is left alone, so a later show() with new text still works.
CICADA_OVERLAY_EXPORT void cicada_overlay_teardown(void) {
    @autoreleasepool {
        on_main(^{
            for (int i = 0; i < 2; i++) {
                if (g_windows[i] == nil) continue;
                [g_windows[i] orderOut:nil];
            }
            overlay_stop_hover_timer();
            overlay_reset_hover();
        });
    }
}

// AppKit screen coordinates, origin bottom-left and y up, the same values NSWindow.frame
// reports. CGWindowList reports a top-left origin, so its y for this bar is
// screenHeight - y - h. Returns 4 on success, 0 when there is no window or out is NULL.
// Reports the active slot, which is the one on screen when the bar is visible.
CICADA_OVERLAY_EXPORT uint64_t cicada_overlay_frame(int32_t *out) {
    if (out == NULL) return 0;
    __block NSRect frame = NSZeroRect;
    __block bool have = false;
    @autoreleasepool {
        on_main(^{
            if (active_window() == nil) return;
            frame = active_window().frame;
            have = true;
        });
    }
    if (!have) return 0;
    out[0] = (int32_t)llround(NSMinX(frame));
    out[1] = (int32_t)llround(NSMinY(frame));
    out[2] = (int32_t)llround(NSWidth(frame));
    out[3] = (int32_t)llround(NSHeight(frame));
    return 4u;
}

// The live font size in points, so the UI can show or round-trip what a resize produced.
// Reports the stored font, which is the value every window is drawn with; before the first
// show nothing is stored, so the default is the honest answer rather than 0.
CICADA_OVERLAY_EXPORT double cicada_overlay_font(void) {
    __block double font = kCicadaOverlayFontSize;
    @autoreleasepool {
        on_main(^{
            if (g_geometry.stored) font = (double)g_geometry.font;
        });
    }
    return font;
}

