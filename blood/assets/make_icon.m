// Renders assets/icon.png (1024x1024), the source for AppIcon.icns in scripts/bundle.sh.
//   clang -fobjc-arc -framework CoreGraphics -framework ImageIO -framework CoreFoundation \
//     assets/make_icon.m -o /tmp/make_icon && /tmp/make_icon assets/icon.png
// Deep-ink squircle with Cicada's orange: a dot sending sound arcs, so the Dock icon reads
// as "listening" at 16 px. No text, no AppKit.

#import <CoreFoundation/CoreFoundation.h>
#import <CoreGraphics/CoreGraphics.h>
#import <ImageIO/ImageIO.h>
#import <math.h>

static const CGFloat kSize = 1024;

static CGColorRef srgb(uint32_t hex, CGFloat alpha) {
  CGFloat c[4] = {(hex >> 16 & 0xFF) / 255.0, (hex >> 8 & 0xFF) / 255.0, (hex & 0xFF) / 255.0, alpha};
  static CGColorSpaceRef space;
  if (!space) space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
  return CGColorCreate(space, c);
}

// A stroke arc centred on `c`, opening to the right, from -span to +span degrees.
static void arc(CGContextRef ctx, CGPoint c, CGFloat r, CGFloat span, CGFloat width, CGColorRef color) {
  CGContextSetStrokeColorWithColor(ctx, color);
  CGContextSetLineWidth(ctx, width);
  CGContextSetLineCap(ctx, kCGLineCapRound);
  CGContextAddArc(ctx, c.x, c.y, r, -span * M_PI / 180, span * M_PI / 180, false);
  CGContextStrokePath(ctx);
}

int main(int argc, char **argv) {
  @autoreleasepool {
    const char *out = argc > 1 ? argv[1] : "assets/icon.png";
    CGColorSpaceRef space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGContextRef ctx = CGBitmapContextCreate(NULL, kSize, kSize, 8, 0, space,
                                             kCGImageAlphaPremultipliedLast | kCGBitmapByteOrder32Big);
    if (!ctx) { fprintf(stderr, "make_icon: no bitmap context\n"); return 1; }
    CGContextSetAllowsAntialiasing(ctx, true);
    CGContextSetInterpolationQuality(ctx, kCGInterpolationHigh);

    // macOS icon grid: an 824 pt body inset 100 pt with a 185 pt corner.
    CGRect body = CGRectMake(100, 100, 824, 824);
    CGPathRef squircle = CGPathCreateWithRoundedRect(body, 185, 185, NULL);

    // Drop shadow under the body, then the ink gradient (the flat colour is #15171C).
    CGContextSaveGState(ctx);
    CGContextSetShadowWithColor(ctx, CGSizeMake(0, -10), 22, srgb(0x000000, 0.35));
    CGContextAddPath(ctx, squircle);
    CGContextSetFillColorWithColor(ctx, srgb(0x15171C, 1));
    CGContextFillPath(ctx);
    CGContextRestoreGState(ctx);

    CGContextSaveGState(ctx);
    CGContextAddPath(ctx, squircle);
    CGContextClip(ctx);
    CGColorRef top = srgb(0x22262F, 1), bottom = srgb(0x0C0D11, 1);
    CFArrayRef stops = CFArrayCreate(NULL, (const void *[]){top, bottom}, 2, &kCFTypeArrayCallBacks);
    CGGradientRef ink = CGGradientCreateWithColors(space, stops, (CGFloat[]){0, 1});
    CGContextDrawLinearGradient(ctx, ink, CGPointMake(0, CGRectGetMaxY(body)), CGPointMake(0, 0), 0);

    // Sound: a warm glow, a solid dot, three arcs. 0xE8552B is Cicada's live accent.
    CGPoint c = CGPointMake(352, 512);
    CGColorRef glowIn = srgb(0xE8552B, 0.10), glowOut = srgb(0xE8552B, 0);
    CFArrayRef glowStops = CFArrayCreate(NULL, (const void *[]){glowIn, glowOut}, 2, &kCFTypeArrayCallBacks);
    CGGradientRef glow = CGGradientCreateWithColors(space, glowStops, (CGFloat[]){0, 1});
    CGContextDrawRadialGradient(ctx, glow, c, 0, c, 300, 0);

    arc(ctx, c, 366, 52, 52, srgb(0xE8552B, 0.42));
    arc(ctx, c, 258, 56, 54, srgb(0xE8552B, 0.70));
    arc(ctx, c, 150, 60, 58, srgb(0xE8552B, 1.0));

    CGContextSetFillColorWithColor(ctx, srgb(0xE8552B, 1));
    CGContextFillEllipseInRect(ctx, CGRectMake(c.x - 62, c.y - 62, 124, 124));
    CGContextRestoreGState(ctx);

    CGImageRef image = CGBitmapContextCreateImage(ctx);
    CFURLRef url = CFURLCreateFromFileSystemRepresentation(NULL, (const UInt8 *)out, strlen(out), false);
    CGImageDestinationRef dest = CGImageDestinationCreateWithURL(url, CFSTR("public.png"), 1, NULL);
    if (!dest) { fprintf(stderr, "make_icon: cannot write %s\n", out); return 1; }
    CGImageDestinationAddImage(dest, image, NULL);
    if (!CGImageDestinationFinalize(dest)) { fprintf(stderr, "make_icon: write failed\n"); return 1; }
    printf("%s 1024x1024\n", out);
    return 0;
  }
}
