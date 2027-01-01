#import <UIKit/UIKit.h>

NS_ASSUME_NONNULL_BEGIN

/// CAMetalLayer-backed UIViewController hosting Blood `ui.ios.Surface` + Metal renderer (`metal_mac.m`).
@interface JChessSurfaceViewController : UIViewController
@property(nonatomic, copy, nullable) BOOL (^onPumpInbound)(uint64_t handle);
@property(nonatomic, copy, nullable) BOOL (^onPumpEffects)(uint64_t handle);
@property(nonatomic, copy, nullable) void (^onFlushOutboundEffects)(uint64_t handle);
- (void)wakeDisplayLink;
- (instancetype)initWithSnapshotURL:(NSURL *)snapshotURL
                              dbURL:(NSURL *)dbURL
                        openingsURL:(nullable NSURL *)openingsURL
                          assetsURL:(NSURL *)assetsURL NS_DESIGNATED_INITIALIZER;
- (instancetype)initWithNibName:(nullable NSString *)nibNameOrNil bundle:(nullable NSBundle *)nibBundleOrNil NS_UNAVAILABLE;
- (nullable instancetype)initWithCoder:(NSCoder *)coder NS_UNAVAILABLE;
@end

NS_ASSUME_NONNULL_END
