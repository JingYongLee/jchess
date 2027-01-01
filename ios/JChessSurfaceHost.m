#import "JChessSurfaceHost.h"
#import "JChessBridge.h"
#import "ui_abi.h"
#import <QuartzCore/CAMetalLayer.h>

// HostEvent kinds & reply bitflags matching Blood 0.0.26 ui.ios.Surface
enum { JcTick = 1, JcResize = 2, JcMove = 3, JcDown = 4, JcUp = 5, JcScroll = 6, JcKey = 7 };
enum { JcSelect = 256 };
enum { JcWantsFrame = 1, JcWantsKeyboard = 2, JcSnapshot = 4, JcDragging = 16 };

@interface JChessSurfaceView : UIView <UITextFieldDelegate>
@property(nonatomic) uint64_t handle;
@property(nonatomic) uint64_t field, mirrored;
@property(nonatomic, copy) NSString *fieldText;
@property(nonatomic) NSRange fieldSelection;
@property(nonatomic) UiMetal *renderer;
@property(nonatomic) NSURL *snapshotURL;
@property(nonatomic) NSURL *dbURL;
@property(nonatomic) NSURL *openingsURL;
@property(nonatomic) NSURL *assetsURL;
@property(nonatomic) CADisplayLink *link;
@property(nonatomic) UITextField *input;
@property(nonatomic) NSUInteger editorBytes;
@property(nonatomic) NSDictionary<NSNumber *, UIAccessibilityElement *> *elements;
@property(nonatomic, weak) UITouch *finger;
@property(nonatomic) CGPoint origin, previous;
@property(nonatomic) BOOL dragging, controlDrag, wantsKeyboard, mirroring, suspended, retry, inFlight, trapped;
@property(nonatomic) CGSize size;
@property(nonatomic) CGFloat scale;
@property(nonatomic) CGFloat imeBottomPt;
@property(nonatomic) uint64_t foldRevision;
@property(nonatomic, copy, nullable) BOOL (^onPumpInbound)(uint64_t handle);
@property(nonatomic, copy, nullable) BOOL (^onPumpEffects)(uint64_t handle);
@property(nonatomic, copy, nullable) void (^onFlushOutboundEffects)(uint64_t handle);
- (BOOL)send:(uint32_t)kind mods:(uint32_t)mods a:(int32_t)a b:(int32_t)b text:(NSData *)text;
- (void)pushFoldWindow;
@end

@interface JChessA11yElement : UIAccessibilityElement
@property(nonatomic) uint64_t node;
@end

static UIAccessibilityTraits jcA11yTraits(const UiA11yNode *node) {
    UIAccessibilityTraits traits = UIAccessibilityTraitStaticText;
    if (node->role == UI_A11Y_ROLE_BUTTON || node->role == UI_A11Y_ROLE_SWITCH) {
        traits = UIAccessibilityTraitButton;
        if (node->role == UI_A11Y_ROLE_SWITCH) {
            if (@available(iOS 17.0, *)) {
                traits |= UIAccessibilityTraitToggleButton;
            }
        }
    }
    if (node->flags & UI_A11Y_FLAG_DISABLED) traits |= UIAccessibilityTraitNotEnabled;
    if (node->flags & (UI_A11Y_FLAG_SELECTED | UI_A11Y_FLAG_CHECKED)) traits |= UIAccessibilityTraitSelected;
    return traits;
}

@implementation JChessA11yElement
- (BOOL)accessibilityActivate {
    if (!(self.accessibilityTraits & UIAccessibilityTraitButton) ||
        (self.accessibilityTraits & UIAccessibilityTraitNotEnabled)) return NO;
    JChessSurfaceView *surface = self.accessibilityContainer;
    if (surface.elements[@(_node)] != self) return NO;
    return [surface send:UI_EV_A11Y_ACTION mods:UI_A11Y_ACT_PRESS a:(int32_t)_node b:(int32_t)(_node >> 32) text:nil];
}
@end

static NSMapTable<NSNumber *, JChessSurfaceView *> *jcActiveSurfaces(void) {
    static NSMapTable<NSNumber *, JChessSurfaceView *> *table;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        table = [NSMapTable strongToWeakObjectsMapTable];
    });
    return table;
}

static JChessSurfaceView *jcSurface(uint64_t h) {
    if (!h || !NSThread.isMainThread) return nil;
    JChessSurfaceView *s = [jcActiveSurfaces() objectForKey:@(h)];
    return s && s.inFlight && s.handle == h ? s : nil;
}

static NSString *jcSpan(const uint8_t *p, uint64_t n, uint32_t start, uint32_t size) {
    if (!size || start > n || size > n - start) return nil;
    return [[NSString alloc] initWithBytes:p + start length:size encoding:NSUTF8StringEncoding];
}

// --- Blood WindowHost C symbols bridged to Blood Metal renderer (`metal_mac.m`) ---

float blood_ui_measure_text(uint64_t h, const uint8_t *p, uint64_t n, float pt, uint64_t weight,
                            const uint8_t *family, uint64_t len) {
    JChessSurfaceView *s = jcSurface(h);
    if (!s || !s.renderer) return 0.0f;
    return ui_metal_measure_text(s.renderer, p, n, pt, (uint32_t)weight, family, len);
}

uint64_t blood_ui_font_metrics(uint64_t h, float size_pt, uint64_t face, float *out, uint64_t out_cap) {
    JChessSurfaceView *s = jcSurface(h);
    if (!s || !s.renderer || !out || out_cap < 4u || face > UINT32_MAX) return 0;
    float m[4] = { 0 };
    if (!ui_metal_font_metrics(s.renderer, size_pt, (uint32_t)face, m)) return 0;
    memcpy(out, m, sizeof m);
    return 4;
}

uint64_t blood_ui_font(uint64_t h, uint64_t face, const uint8_t *spec, uint64_t spec_len, uint64_t weight) {
    JChessSurfaceView *s = jcSurface(h);
    if (!s || !s.renderer || face > 255u) return 0;
    bool ok = false;
    @autoreleasepool {
        ok = ui_metal_register_face(s.renderer, (uint32_t)face, spec, spec_len, (uint32_t)(weight > 3u ? 3u : weight));
    }
    return ok ? 1u : 0u;
}

uint64_t blood_ui_image(uint64_t h, uint64_t image, const uint8_t *rgba, uint64_t rgba_len, uint64_t w, uint64_t h_px) {
    JChessSurfaceView *s = jcSurface(h);
    if (!s || !s.renderer || image > UINT32_MAX || w > UINT32_MAX || h_px > UINT32_MAX) return 0;
    uint32_t got = 0;
    @autoreleasepool {
        got = ui_metal_upload_image(s.renderer, (uint32_t)image, rgba, rgba_len, (uint32_t)w, (uint32_t)h_px);
    }
    return got;
}

uint64_t blood_ui_image_release(uint64_t h, uint64_t image) {
    JChessSurfaceView *s = jcSurface(h);
    if (!s || !s.renderer || image == 0 || image > UINT32_MAX) return 0;
    ui_metal_release_image(s.renderer, (uint32_t)image);
    return 1;
}

uint64_t blood_ui_field_offsets(uint64_t h, const uint8_t *text, uint64_t len, float size,
                                uint64_t face, const uint64_t *bytes, uint64_t count,
                                float *out, uint64_t cap) {
    JChessSurfaceView *s = jcSurface(h);
    if (!s || !s.renderer) return 0;
    @autoreleasepool {
        return ui_metal_field_offsets(s.renderer, text, len, size, face, bytes, count, out, cap);
    }
}

uint64_t blood_ui_toggle_fullscreen(uint64_t h) { (void)h; return 0; }

uint64_t blood_ui_present_frame(uint64_t h, const QuadInst *q, uint64_t nq, const TriInst *tri, uint64_t nt,
    const IconRun *icons, uint64_t ni, const TextRun *runs, uint64_t nr, const uint8_t *bytes, uint64_t nb,
    const StrokeInst *lines, uint64_t nl, const ImageInst *images, uint64_t nm, const ClipRect *clips, uint64_t nc,
    uint64_t flags, uint64_t sidebar) {
    JChessSurfaceView *s = jcSurface(h);
    const uint64_t known_flags = 1uLL | 6uLL | (uint64_t)UI_PRESENT_OFFSCREEN | (uint64_t)UI_PRESENT_SYNC_TX;
    if (!s || !s.renderer || (flags & ~known_flags) != 0uLL || sidebar || (nq | nt | ni | nr | nl | nm | nc) > UINT32_MAX) return 0;
    bool offscreen = (flags & UI_PRESENT_OFFSCREEN) != 0uLL;
    bool sync_tx = ((flags & UI_PRESENT_SYNC_TX) != 0uLL) && [NSThread isMainThread];
    if (!offscreen && nq && q[0].fill[3] == 1 && q[0].rect[2] >= s.size.width && q[0].rect[3] >= s.size.height) {
        CGColorSpaceRef space = CGColorSpaceCreateWithName(kCGColorSpaceLinearSRGB);
        CGFloat rgba[] = {q[0].fill[0], q[0].fill[1], q[0].fill[2], 1};
        CGColorRef color = CGColorCreate(space, rgba);
        s.superview.backgroundColor = [UIColor colorWithCGColor:color];
        CGColorRelease(color);
        CGColorSpaceRelease(space);
    }
    uint64_t dropped = ui_metal_dropped_frames(s.renderer);
    uint64_t us = ui_metal_render_frame(s.renderer, q, (uint32_t)nq, tri, (uint32_t)nt, icons, (uint32_t)ni,
        runs, (uint32_t)nr, bytes, nb, lines, (uint32_t)nl, images, (uint32_t)nm, clips, (uint32_t)nc,
        0, (sync_tx ? UI_METAL_FRAME_SYNC : 0u) | (offscreen ? UI_METAL_FRAME_OFFSCREEN : 0u));
    if (sync_tx) ui_metal_trace_sync_tx(s.renderer, 8u, false, 0uLL);
    s.retry = ui_metal_dropped_frames(s.renderer) != dropped;
    return us;
}

uint64_t blood_ui_a11y_update(uint64_t h, const UiA11yNode *nodes, uint64_t count,
    const uint64_t *removed, uint64_t removedCount, const uint8_t *p, uint64_t n, uint64_t focus, uint64_t focusChanged) {
    (void)removed; (void)focus; (void)focusChanged;
    JChessSurfaceView *s = jcSurface(h);
    if (!s || count > UINT32_MAX || (count && !nodes) || (removedCount && !removed) || (n && !p)) return 0;
    BOOL editor = count == 1 && nodes[0].role == UI_A11Y_ROLE_TEXT_FIELD && nodes[0].w == 0.0f && nodes[0].h == 0.0f;
    if (editor) {
        s.field = nodes[0].id;
        s.fieldText = nodes[0].value_len ? (jcSpan(p, n, nodes[0].value_at, nodes[0].value_len) ?: @"") : @"";
        uint32_t lo = nodes[0].pos_in_set;
        uint32_t hi = nodes[0].set_size >= lo ? nodes[0].set_size : lo;
        s.fieldSelection = NSMakeRange(lo, hi - lo);
        return 1;
    }
    s.field = 0;
    s.fieldText = nil;
    s.fieldSelection = NSMakeRange(0, 0);
    NSArray *prevOrdered = s.accessibilityElements;
    BOOL layoutChanged = (prevOrdered == nil && count > 0) || (prevOrdered.count != count);
    NSMutableArray *ordered = [NSMutableArray arrayWithCapacity:(NSUInteger)count];
    NSMutableDictionary *next = [NSMutableDictionary dictionaryWithCapacity:(NSUInteger)count];
    for (uint64_t i = 0; i < count; i++) {
        const UiA11yNode *node = &nodes[i];
        NSNumber *key = @(node->id);
        JChessA11yElement *existing = (JChessA11yElement *)s.elements[key];
        JChessA11yElement *e = existing ?: [[JChessA11yElement alloc] initWithAccessibilityContainer:s];
        CGRect frame = CGRectMake(node->x, node->y, node->w, node->h);
        if (!layoutChanged && (!existing || prevOrdered[(NSUInteger)i] != e ||
            !CGRectEqualToRect(e.accessibilityFrameInContainerSpace, frame))) {
            layoutChanged = YES;
        }
        e.node = node->id;
        e.accessibilityLabel = jcSpan(p, n, node->label_at, node->label_len);
        e.accessibilityValue = jcSpan(p, n, node->value_at, node->value_len);
        e.accessibilityTraits = jcA11yTraits(node);
        e.accessibilityFrameInContainerSpace = frame;
        next[key] = e;
        [ordered addObject:e];
    }
    s.elements = next;
    s.accessibilityElements = ordered;
    if (layoutChanged) {
        UIAccessibilityPostNotification(UIAccessibilityLayoutChangedNotification, nil);
    }
    return 1;
}

uint64_t blood_ui_a11y_announce(uint64_t h, const uint8_t *p, uint64_t n, uint64_t polite) {
    JChessSurfaceView *s = jcSurface(h);
    if (!s || !p || !n || n > UINT32_MAX) return 0;
    NSString *msg = jcSpan(p, n, 0, (uint32_t)n);
    if (!msg.length) return 0;
    NSAttributedString *attr = [[NSAttributedString alloc]
        initWithString:msg
            attributes:@{UIAccessibilitySpeechAttributeQueueAnnouncement: @(polite != 0)}];
    UIAccessibilityPostNotification(UIAccessibilityAnnouncementNotification, attr);
    return 1;
}

uint64_t blood_ui_set_ime_cursor(uint64_t h, const UiImeCursor *cursor, uint64_t count) {
    JChessSurfaceView *s = jcSurface(h);
    if (!s || count != 1 || !cursor) return 0;
    if (cursor->active) {
        uint32_t lo = cursor->sel_start;
        uint32_t hi = cursor->sel_end >= lo ? cursor->sel_end : lo;
        s.fieldSelection = NSMakeRange(lo, hi - lo);
    }
    return 1;
}

static int32_t jcFixed(CGFloat x) { return (int32_t)lrint(x * 16.0); }

@implementation JChessSurfaceView
+ (Class)layerClass { return CAMetalLayer.class; }
- (BOOL)canBecomeFirstResponder { return YES; }

- (instancetype)initWithFrame:(CGRect)frame {
    if (!(self = [super initWithFrame:frame])) return nil;
    _input = [[UITextField alloc] initWithFrame:CGRectZero];
    _input.autocorrectionType = UITextAutocorrectionTypeNo;
    _input.isAccessibilityElement = NO;
    _input.autocapitalizationType = UITextAutocapitalizationTypeNone;
    _input.returnKeyType = UIReturnKeyDone;
    _input.delegate = self;
    [self addSubview:_input];
    [self addGestureRecognizer:[[UIHoverGestureRecognizer alloc] initWithTarget:self action:@selector(hover:)]];
    NSNotificationCenter *nc = NSNotificationCenter.defaultCenter;
    [nc addObserver:self selector:@selector(edited:) name:UITextFieldTextDidChangeNotification object:_input];
    [nc addObserver:self selector:@selector(suspend:) name:UIApplicationWillResignActiveNotification object:nil];
    [nc addObserver:self selector:@selector(suspend:) name:UIApplicationDidEnterBackgroundNotification object:nil];
    [nc addObserver:self selector:@selector(resume:) name:UIApplicationDidBecomeActiveNotification object:nil];
    [nc addObserver:self selector:@selector(kbChanged:) name:UIKeyboardWillChangeFrameNotification object:nil];
    [nc addObserver:self selector:@selector(kbHidden:) name:UIKeyboardWillHideNotification object:nil];
    return self;
}

- (void)dealloc {
    [[NSNotificationCenter defaultCenter] removeObserver:self];
    [_link invalidate];
    if (_handle && !_trapped) {
        (void)jchess_ios_close(_handle);
    }
    if (_renderer) ui_metal_destroy(_renderer);
}

- (void)didMoveToWindow {
    [super didMoveToWindow];
    [_link invalidate];
    _link = nil;
    if (!self.window) { [self suspend:nil]; return; }
    _link = [CADisplayLink displayLinkWithTarget:self selector:@selector(tick:)];
    if (@available(iOS 15.0, *)) {
        _link.preferredFrameRateRange = CAFrameRateRangeMake(60.0f, 120.0f, 120.0f);
    }
    _link.paused = YES;
    [_link addToRunLoop:NSRunLoop.mainRunLoop forMode:NSRunLoopCommonModes];
    [self resume:nil];
}

- (void)suspend:(NSNotification *)n {
    (void)n;
    if (_finger) {
        [self point:UI_EV_BLUR at:_origin];
    }
    _finger = nil;
    _controlDrag = NO;
    _dragging = NO;
    _suspended = YES;
    _link.paused = YES;
    if (_handle && !_trapped) {
        (void)jchess_ios_flush_lifecycle(_handle);
        // Dispatch pending lifecycle effects (such as UCI stop) synchronously BEFORE returning
        // from suspension so they reach native services without waiting for another display frame.
        if (_onFlushOutboundEffects) {
            _onFlushOutboundEffects(_handle);
        }
        if (_snapshotURL) {
            NSMutableData *data = [NSMutableData dataWithLength:8192];
            uint64_t nbytes = jchess_ios_snapshot(_handle, (uint8_t *)data.mutableBytes, data.length);
            if (nbytes > data.length) {
                data.length = (NSUInteger)nbytes;
                nbytes = jchess_ios_snapshot(_handle, (uint8_t *)data.mutableBytes, data.length);
            }
            if (nbytes && nbytes <= data.length) {
                data.length = (NSUInteger)nbytes;
                (void)[data writeToURL:_snapshotURL options:NSDataWritingAtomic error:nil];
            }
        }
    }
}

- (void)resume:(NSNotification *)n {
    (void)n;
    _suspended = NO;
    if (_handle && !_trapped) {
        (void)jchess_ios_resume_lifecycle(_handle);
    }
    [self setNeedsLayout];
    if (_link) _link.paused = NO;
}

- (void)kbChanged:(NSNotification *)n {
    NSValue *val = n.userInfo[UIKeyboardFrameEndUserInfoKey];
    if (!val) return;
    CGRect screenRect = val.CGRectValue;
    CGRect localRect = [self convertRect:screenRect fromView:nil];
    CGRect overlap = CGRectIntersection(self.bounds, localRect);
    // Ignore floating/undocked iPad keyboards that do not span full width or dock to bottom
    BOOL isFloating = !CGRectIsEmpty(overlap) &&
        (overlap.size.width < self.bounds.size.width * 0.88 ||
         CGRectGetMaxY(localRect) < self.bounds.size.height - 2.0);
    _imeBottomPt = (CGRectIsEmpty(overlap) || isFloating) ? 0.0 : MAX(0.0, self.bounds.size.height - overlap.origin.y);
    [self pushFoldWindow];
}

- (void)kbHidden:(NSNotification *)n {
    (void)n;
    _imeBottomPt = 0.0;
    [self pushFoldWindow];
}

- (void)pushFoldWindow {
    if (!_handle || _trapped) return;
    CGSize sz = _size;
    if (sz.width < 1 || sz.height < 1) {
        sz = CGSizeMake(floor(self.bounds.size.width), floor(self.bounds.size.height));
    }
    if (sz.width < 1 || sz.height < 1) return;
    UIEdgeInsets ins = self.safeAreaInsets;
    float wPt = (float)sz.width;
    float hPt = (float)sz.height;
    float top = (float)ins.top;
    float bot = (float)ins.bottom;
    float left = (float)ins.left;
    float right = (float)ins.right;
    float ime = (float)_imeBottomPt;
    uint8_t posture = 0, axis = 0, occ = 0;
    float hx = 0.0f, hy = 0.0f, hw = 0.0f, hh = 0.0f;

#if DEBUG
    NSString *fixture = NSProcessInfo.processInfo.environment[@"JCHESS_IOS_FOLD_FIXTURE"];
    if (fixture.length > 0) {
        if ([fixture isEqualToString:@"book"]) {
            posture = 1; axis = 1; occ = 2;
            hw = 24.0f; hh = hPt; hx = (wPt - hw) * 0.5f; hy = 0.0f;
        } else if ([fixture isEqualToString:@"tabletop"]) {
            posture = 2; axis = 2; occ = 2;
            hw = wPt; hh = 24.0f; hx = 0.0f; hy = (hPt - hh) * 0.5f;
        }
    }
#endif

    _foldRevision += 1;
    (void)jchess_ios_set_fold_window(
        _handle, _foldRevision,
        wPt, hPt, top, bot, left, right, ime,
        posture, axis, occ, hx, hy, hw, hh,
        (uint64_t)(CACurrentMediaTime() * 1e9)
    );
    uint32_t tc = blood_last_trap_code();
    if (tc != 0) {
        const char *msg = blood_last_trap_msg();
        NSLog(@"jchess iOS FFI trap in jchess_ios_set_fold_window: code=%u msg=%s", tc, msg ? msg : "");
        _trapped = YES;
        _link.paused = YES;
        return;
    }
    if (_link) _link.paused = NO;
}

- (void)safeAreaInsetsDidChange {
    [super safeAreaInsetsDidChange];
    [self pushFoldWindow];
}

- (void)layoutSubviews {
    [super layoutSubviews];
    CGSize size = CGSizeMake(floor(self.bounds.size.width), floor(self.bounds.size.height));
    CGFloat scale = self.traitCollection.displayScale;
    if (scale <= 0) scale = self.window.screen.scale;
    if (scale <= 0) scale = 2.0;
    if (_suspended || _trapped || !self.window || size.width < 1 || size.height < 1) return;
    if (_handle && _renderer && CGSizeEqualToSize(_size, size) && _scale == scale) return;
    if (_finger) {
        [self point:UI_EV_BLUR at:_origin];
    }
    _finger = nil;
    _controlDrag = NO;
    _dragging = NO;
    if (!_handle) {
        NSData *data = _snapshotURL ? [NSData dataWithContentsOfURL:_snapshotURL] : nil;
        _handle = jchess_ios_open((const uint8_t *)data.bytes, data.length);
        uint32_t tc = blood_last_trap_code();
        if (!_handle || tc != 0) {
            const char *msg = blood_last_trap_msg();
            NSLog(@"jchess iOS open failed: code=%u msg=%s", tc, msg ? msg : "");
            _trapped = YES;
            return;
        }
        NSData *dbData = [(_dbURL.path ?: @"jchess.db") dataUsingEncoding:NSUTF8StringEncoding];
        NSData *opData = [(_openingsURL.path ?: @"") dataUsingEncoding:NSUTF8StringEncoding];
        NSData *asData = [(_assetsURL.path ?: @"assets") dataUsingEncoding:NSUTF8StringEncoding];
        (void)jchess_ios_configure_paths(
            _handle,
            (const uint8_t *)dbData.bytes, dbData.length,
            (const uint8_t *)opData.bytes, opData.length,
            (const uint8_t *)asData.bytes, asData.length
        );
#ifdef DEBUG
        NSString *btStr = @"debug";
#else
        NSString *btStr = @"release";
#endif
#ifdef JCHESS_FLAVOR_SIDELOAD_FULL
        NSString *flavorStr = @"SideloadFull";
#else
        NSString *flavorStr = @"AppStoreMIT";
#endif
#if TARGET_OS_SIMULATOR
        NSString *platStr = @"iOS Simulator";
#else
        NSString *platStr = @"iOS arm64";
#endif
        NSString *autoStr = @"0";
#ifdef DEBUG
        NSDictionary<NSString *, NSString *> *env = NSProcessInfo.processInfo.environment;
        if ([env[@"JCHESS_AUTOMATION"] isEqualToString:@"1"] || env[@"JCHESS_VRT_STATE"].length > 0) {
            autoStr = @"1";
        }
#endif
        NSString *biPayload = [NSString stringWithFormat:@"%@|0|%@||arm64-ios|Metal|%@||%@", btStr, platStr, flavorStr, autoStr];
        NSData *biData = [biPayload dataUsingEncoding:NSUTF8StringEncoding];
        (void)jchess_ios_set_build_info(_handle, (const uint8_t *)biData.bytes, biData.length);
        tc = blood_last_trap_code();
        if (tc != 0) {
            const char *msg = blood_last_trap_msg();
            NSLog(@"jchess iOS configure_paths trap: code=%u msg=%s", tc, msg ? msg : "");
            _trapped = YES;
            return;
        }
    }
    if (!_renderer) {
        _renderer = ui_metal_create((__bridge void *)self.layer, size.width, size.height, scale, false);
        if (!_renderer) { NSLog(@"jchess iOS: cannot initialize Metal renderer"); return; }
    } else {
        ui_metal_resize(_renderer, size.width, size.height, scale);
    }
    _size = size;
    _scale = scale;
    [self pushFoldWindow];
    [self send:JcResize mods:0 a:jcFixed(size.width) b:jcFixed(size.height) text:nil];
    [self send:JcTick mods:0 a:jcFixed(size.width) b:jcFixed(size.height) text:nil];
}

- (void)tick:(CADisplayLink *)link {
    (void)link;
    [self send:JcTick mods:0 a:jcFixed(_size.width) b:jcFixed(_size.height) text:nil];
}

- (void)wakeDisplayLink {
    if (!_suspended && !_trapped && _link) {
        _link.paused = NO;
    }
}

- (NSRange)selection {
    NSString *current = _input.text ?: @"";
    UITextRange *r = _input.selectedTextRange;
    if (!r) return NSMakeRange(current.length, 0);
    NSInteger start = [_input offsetFromPosition:_input.beginningOfDocument toPosition:r.start];
    NSInteger len = [_input offsetFromPosition:r.start toPosition:r.end];
    if (start < 0) start = 0;
    if (len < 0) len = 0;
    NSUInteger uStart = MIN((NSUInteger)start, current.length);
    NSUInteger uLen = MIN((NSUInteger)len, current.length - uStart);
    return NSMakeRange(uStart, uLen);
}

- (void)mirror:(BOOL)edited {
    if (!_fieldText) return;
    BOOL switched = _mirrored != _field;
    if (!switched && _input.markedTextRange) return;
    NSString *current = _input.text ?: @"";
    NSRange at = _fieldSelection;
    if (edited && !switched) {
        at = [self selection];
        if (![current isEqualToString:_fieldText]) {
            NSUInteger tail = current.length >= NSMaxRange(at) ? current.length - NSMaxRange(at) : 0;
            at = NSMakeRange(_fieldText.length > tail ? _fieldText.length - tail : 0, 0);
        }
    }
    BOOL replaced = switched || ![current isEqualToString:_fieldText];
    if (replaced) _input.text = _fieldText;
    _mirrored = _field;
    NSUInteger n = _fieldText.length;
    NSUInteger start = MIN(at.location, n);
    NSUInteger end = MIN(NSMaxRange(at), n);
    NSRange clamped = NSMakeRange(start, end >= start ? end - start : 0);
    if (!replaced && NSEqualRanges(clamped, [self selection])) return;
    UITextPosition *a = [_input positionFromPosition:_input.beginningOfDocument offset:(NSInteger)clamped.location];
    UITextPosition *b = [_input positionFromPosition:_input.beginningOfDocument offset:(NSInteger)NSMaxRange(clamped)];
    if (a && b) _input.selectedTextRange = [_input textRangeFromPosition:a toPosition:b];
}

- (void)syncKeyboard:(BOOL)edited {
    if (_wantsKeyboard) {
        _mirroring = YES;
        if (_input.isFirstResponder) {
            [self mirror:edited];
        } else if (!_finger) {
            [self mirror:NO];
            if ([_input becomeFirstResponder]) [self mirror:NO];
        }
        _mirroring = NO;
    } else if (!_finger && (_input.isFirstResponder || _input.hasText || _mirrored)) {
        _mirroring = YES;
        if (_input.isFirstResponder) [_input resignFirstResponder];
        _input.text = @"";
        _mirrored = 0;
        _mirroring = NO;
    }
}

- (BOOL)send:(uint32_t)kind mods:(uint32_t)mods a:(int32_t)a b:(int32_t)b text:(NSData *)text {
    if (_suspended || _trapped || !_renderer || !_handle || _inFlight || !NSThread.isMainThread) return NO;
    uint64_t handle = _handle;
    NSNumber *key = @(handle);
    NSMapTable<NSNumber *, JChessSurfaceView *> *active = jcActiveSurfaces();
    if ([active objectForKey:key]) return NO;
    // Pump Swift inbound service replies BEFORE dispatching the Blood event so lone replies
    // arriving on an idle surface are consumed and rendered immediately on this frame.
    if (_onPumpInbound && !_trapped) {
        (void)_onPumpInbound(handle);
    }
    _inFlight = YES;
    [active setObject:self forKey:key];
    uint32_t requests = jchess_ios_event(
        handle, kind, mods, a, b,
        (uint64_t)(CACurrentMediaTime() * 1e9),
        UIAccessibilityIsReduceMotionEnabled(),
        (const uint8_t *)text.bytes, text.length
    );
    if ([active objectForKey:key] == self) [active removeObjectForKey:key];
    _inFlight = NO;
    uint32_t tc = blood_last_trap_code();
    if (tc != 0) {
        const char *msg = blood_last_trap_msg();
        NSLog(@"jchess iOS FFI trap in jchess_ios_event(%u): code=%u msg=%s", kind, tc, msg ? msg : "");
        _trapped = YES;
        _link.paused = YES;
        return NO;
    }
    _link.paused = !_retry && !(requests & JcWantsFrame);
    if (kind == JcDown && _finger) _controlDrag = (requests & JcDragging) != 0;
    else if (!_finger) _controlDrag = NO;
    if ((requests & JcSnapshot) && _snapshotURL) {
        NSMutableData *data = [NSMutableData dataWithLength:8192];
        uint64_t n = jchess_ios_snapshot(_handle, (uint8_t *)data.mutableBytes, data.length);
        if (n > data.length) {
            data.length = (NSUInteger)n;
            n = jchess_ios_snapshot(_handle, (uint8_t *)data.mutableBytes, data.length);
        }
        if (n && n <= data.length) {
            data.length = (NSUInteger)n;
            NSError *err = nil;
            if (![data writeToURL:_snapshotURL options:NSDataWritingAtomic error:&err]) {
                NSLog(@"jchess iOS snapshot save failed: %@", err);
            }
        }
    }
    _editorBytes = requests >> 8;
    _wantsKeyboard = (requests & JcWantsKeyboard) != 0;
    [self syncKeyboard:kind == UI_EV_COMMIT || kind == UI_EV_PREEDIT];
    if (_onPumpEffects && !_trapped) {
        BOOL needsAnotherFrame = _onPumpEffects(handle);
        if (needsAnotherFrame && !_suspended && !_trapped && _link) {
            _link.paused = NO;
        }
    }
    return YES;
}

- (void)point:(uint32_t)kind at:(CGPoint)p {
    [self send:kind mods:0 a:jcFixed(p.x) b:jcFixed(p.y) text:nil];
}

- (void)hover:(UIHoverGestureRecognizer *)r {
    if (!_finger) [self point:JcMove at:r.state == UIGestureRecognizerStateEnded ? CGPointMake(-1, -1) : [r locationInView:self]];
}

- (void)touchesBegan:(NSSet<UITouch *> *)touches withEvent:(UIEvent *)event {
    (void)event;
    _finger = touches.anyObject;
    _origin = _previous = [_finger locationInView:self];
    _dragging = _controlDrag = NO;
    [self point:JcDown at:_origin];
}

- (void)track:(UITouch *)touch {
    CGPoint p = [touch locationInView:self];
    if (_controlDrag) {
        if (!CGPointEqualToPoint(p, _previous)) {
            _previous = p;
            [self point:JcMove at:p];
        }
        return;
    }
    if (!_dragging && hypot(p.x - _origin.x, p.y - _origin.y) > 7.0) {
        _dragging = YES;
        [self point:UI_EV_BLUR at:_origin];
    }
    if (_dragging) {
        [self send:JcScroll mods:0 a:0 b:jcFixed(p.y - _previous.y) text:nil];
        _previous = p;
    }
}

- (void)touchesMoved:(NSSet<UITouch *> *)touches withEvent:(UIEvent *)event {
    (void)event;
    if (_finger && [touches containsObject:_finger]) [self track:_finger];
}

- (void)touchesEnded:(NSSet<UITouch *> *)touches withEvent:(UIEvent *)event {
    (void)event;
    if (!_finger || ![touches containsObject:_finger]) return;
    UITouch *touch = _finger;
    [self track:touch];
    BOOL wasDragging = _dragging;
    _finger = nil;
    _controlDrag = NO;
    _dragging = NO;
    if (!wasDragging) [self point:JcUp at:[touch locationInView:self]];
    else [self syncKeyboard:NO];
}

- (void)touchesCancelled:(NSSet<UITouch *> *)touches withEvent:(UIEvent *)event {
    (void)event;
    if (!_finger || (touches && ![touches containsObject:_finger])) return;
    _finger = nil;
    _controlDrag = NO;
    _dragging = NO;
    [self point:UI_EV_BLUR at:_origin];
}

- (void)textFieldDidChangeSelection:(UITextField *)field {
    if (_mirroring || _inFlight || !_wantsKeyboard || _mirrored != _field || !_fieldText || field.markedTextRange) return;
    NSString *current = field.text ?: @"";
    if (![current isEqualToString:_fieldText]) return;
    NSRange r = [self selection];
    if (!NSEqualRanges(r, _fieldSelection)) {
        _fieldSelection = r;
        [self send:JcSelect mods:0 a:(int32_t)r.location b:(int32_t)NSMaxRange(r) text:nil];
    }
}

- (void)edited:(NSNotification *)n {
    (void)n;
    if (_mirroring || !_wantsKeyboard) return;
    NSData *text = [(_input.text ?: @"") dataUsingEncoding:NSUTF8StringEncoding];
    [self send:_input.markedTextRange ? UI_EV_PREEDIT : UI_EV_COMMIT mods:0 a:0 b:0 text:text];
    [self textFieldDidChangeSelection:_input];
}

- (BOOL)textField:(UITextField *)field shouldChangeCharactersInRange:(NSRange)range replacementString:(NSString *)replacement {
    NSString *current = field.text ?: @"";
    if (NSMaxRange(range) > current.length) return NO;
    NSString *value = [current stringByReplacingCharactersInRange:range withString:replacement];
    NSUInteger oldBytes = [current lengthOfBytesUsingEncoding:NSUTF8StringEncoding];
    NSUInteger newBytes = [value lengthOfBytesUsingEncoding:NSUTF8StringEncoding];
    return (newBytes <= _editorBytes || newBytes < oldBytes) &&
           [value rangeOfCharacterFromSet:NSCharacterSet.newlineCharacterSet].location == NSNotFound;
}

- (BOOL)textFieldShouldReturn:(UITextField *)field {
    if (!field.markedTextRange) [self send:JcKey mods:0 a:UI_KEY_ENTER b:0 text:nil];
    return NO;
}

- (BOOL)accessibilityScroll:(UIAccessibilityScrollDirection)direction {
    if (direction != UIAccessibilityScrollDirectionDown && direction != UIAccessibilityScrollDirectionUp) return NO;
    [self point:JcMove at:CGPointMake(_size.width / 2.0, _size.height / 2.0)];
    CGFloat delta = (_size.height / 3.0) * (direction == UIAccessibilityScrollDirectionDown ? -1.0 : 1.0);
    [self send:JcScroll mods:0 a:0 b:jcFixed(delta) text:nil];
    UIAccessibilityPostNotification(UIAccessibilityPageScrolledNotification, nil);
    return YES;
}

- (void)pressesBegan:(NSSet<UIPress *> *)presses withEvent:(UIPressesEvent *)event {
    UIKey *key = presses.anyObject.key;
    if (key) {
        int code = 0;
        switch (key.keyCode) {
            case UIKeyboardHIDUsageKeyboardEscape: code = UI_KEY_ESCAPE; break;
            case UIKeyboardHIDUsageKeyboardTab: code = UI_KEY_TAB; break;
            case UIKeyboardHIDUsageKeyboardReturnOrEnter: code = UI_KEY_ENTER; break;
            case UIKeyboardHIDUsageKeyboardLeftArrow: code = UI_KEY_LEFT; break;
            case UIKeyboardHIDUsageKeyboardRightArrow: code = UI_KEY_RIGHT; break;
            case UIKeyboardHIDUsageKeyboardUpArrow: code = UI_KEY_UP; break;
            case UIKeyboardHIDUsageKeyboardDownArrow: code = UI_KEY_DOWN; break;
            case UIKeyboardHIDUsageKeyboardHome: code = UI_KEY_HOME; break;
            case UIKeyboardHIDUsageKeyboardEnd: code = UI_KEY_END; break;
            default: break;
        }
        if (code != 0) {
            uint32_t m = (key.modifierFlags & UIKeyModifierShift) ? 2u : 0u;
            [self send:JcKey mods:m a:code b:0 text:nil];
            return;
        }
    }
    [super pressesBegan:presses withEvent:event];
}
@end

@implementation JChessSurfaceViewController {
    NSURL *_snapshotURL;
    NSURL *_dbURL;
    NSURL *_openingsURL;
    NSURL *_assetsURL;
}

- (instancetype)initWithSnapshotURL:(NSURL *)snapshotURL
                              dbURL:(NSURL *)dbURL
                        openingsURL:(nullable NSURL *)openingsURL
                          assetsURL:(NSURL *)assetsURL {
    if ((self = [super initWithNibName:nil bundle:nil])) {
        _snapshotURL = snapshotURL;
        _dbURL = dbURL;
        _openingsURL = openingsURL;
        _assetsURL = assetsURL;
    }
    return self;
}

- (UIInterfaceOrientationMask)supportedInterfaceOrientations {
    if (UIDevice.currentDevice.userInterfaceIdiom == UIUserInterfaceIdiomPad) {
        return UIInterfaceOrientationMaskAll;
    }
    return UIInterfaceOrientationMaskAllButUpsideDown;
}

- (void)viewWillTransitionToSize:(CGSize)size withTransitionCoordinator:(id<UIViewControllerTransitionCoordinator>)coordinator {
    [super viewWillTransitionToSize:size withTransitionCoordinator:coordinator];
    [coordinator animateAlongsideTransition:^(id<UIViewControllerTransitionCoordinatorContext> _Nonnull ctx) {
        (void)ctx;
        [CATransaction begin];
        [CATransaction setDisableActions:YES];
        [self.view setNeedsLayout];
        [self.view layoutIfNeeded];
        [CATransaction commit];
    } completion:nil];
}

- (void)wakeDisplayLink {
    for (UIView *sub in self.view.subviews) {
        if ([sub isKindOfClass:[JChessSurfaceView class]]) {
            [(JChessSurfaceView *)sub wakeDisplayLink];
        }
    }
}

- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor = [UIColor colorWithRed:0.051 green:0.059 blue:0.075 alpha:1.0];
    JChessSurfaceView *surface = [[JChessSurfaceView alloc] initWithFrame:CGRectZero];
    surface.snapshotURL = _snapshotURL;
    surface.dbURL = _dbURL;
    surface.openingsURL = _openingsURL;
    surface.assetsURL = _assetsURL;
    surface.onPumpInbound = _onPumpInbound;
    surface.onPumpEffects = _onPumpEffects;
    surface.onFlushOutboundEffects = _onFlushOutboundEffects;
    surface.translatesAutoresizingMaskIntoConstraints = NO;
    [self.view addSubview:surface];
    [NSLayoutConstraint activateConstraints:@[
        [surface.topAnchor constraintEqualToAnchor:self.view.topAnchor],
        [surface.leadingAnchor constraintEqualToAnchor:self.view.leadingAnchor],
        [surface.trailingAnchor constraintEqualToAnchor:self.view.trailingAnchor],
        [surface.bottomAnchor constraintEqualToAnchor:self.view.bottomAnchor],
    ]];
}
@end
