// System audio capture for Cicada Blood: a private Core Audio process tap on everything the
// Mac plays, wrapped in a private aggregate device and driven by an IO proc block. The
// realtime callback mixes every channel to mono float32 into a lock-free ring buffer and
// keeps the level of the last block; the main thread drains it. ARC is enabled.

#import <Foundation/Foundation.h>
#import <CoreAudio/CoreAudio.h>
#import <CoreAudio/AudioHardwareTapping.h> // the process-tap calls live here, not in CoreAudio.h
#import <CoreAudio/CATapDescription.h>
#include <dlfcn.h>
#include <math.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <string.h>

// The meeting recorder's write entry point (native/record.m), called from the drain so the
// recording holds the same frames speech hears. Declared here rather than in a header because
// audio.m is the only caller; record.m's ABI is the one native.blood names.
uint64_t cicada_record_write(const float *frames, uint64_t count);

// 2^17 frames: 2.7 s at 48 kHz. A power of two lets the indices mask instead of divide. When
// the reader falls behind, the writer drops new samples rather than overwriting old ones.
#define CICADA_RING_CAP (1u << 17)
#define CICADA_RING_MASK (CICADA_RING_CAP - 1u)

// A failure of our own, not Core Audio's, for g_last_error. Four-char OSStatus codes are always
// positive and noErr is 0, so a negative value outside that space cannot be mistaken for one.
enum { kCicadaAudioUnsupportedFormat = -10001 };

// Stages reported by cicada_audio_stage. The first six are the contract; the format check runs
// between the tap UID and the aggregate, so it gets its own stage and a failure there is legible.
enum {
    kCicadaAudioStageNone = 0,
    kCicadaAudioStageTap = 1,
    kCicadaAudioStageUID = 2,
    kCicadaAudioStageAggregate = 3,
    kCicadaAudioStageIOProc = 4,
    kCicadaAudioStageStart = 5,
    kCicadaAudioStageRunning = 6,
    kCicadaAudioStageFormat = 7,
};

static float g_ring[CICADA_RING_CAP];
static _Atomic uint64_t g_write = 0; // samples ever pushed
static _Atomic uint64_t g_read = 0;  // samples ever drained
static _Atomic uint64_t g_samples = 0;
// Frames the ring had no room for. `g_samples` counts every frame the tap delivered, so without
// this a consumer that falls behind loses audio while the sample count keeps rising and nothing
// says so. A nonzero value is the only evidence that a drain is too slow for the rate.
static _Atomic uint64_t g_dropped = 0;
static _Atomic uint64_t g_blocks = 0;
static _Atomic double g_rms = 0.0;
static _Atomic double g_peak = 0.0;

static AudioObjectID g_tap = kAudioObjectUnknown;
static AudioObjectID g_device = kAudioObjectUnknown;
static AudioDeviceIOProcID g_proc = NULL;
static pthread_mutex_t g_lifecycle = PTHREAD_MUTEX_INITIALIZER;

static _Atomic int g_running = 0;
static _Atomic int g_stage = 0;
static _Atomic int g_last_error = 0;
static _Atomic double g_rate = 48000.0;
static _Atomic uint64_t g_channels = 2;

// Called on Core Audio's realtime thread: no locks, no allocation, no Objective-C.
static void cicada_capture(const AudioBufferList *input) {
    // Every callback counts as a block, even one carrying no data: that is how a caller tells
    // "the tap never fires" apart from "the tap fires and nothing is playing".
    atomic_fetch_add_explicit(&g_blocks, 1, memory_order_relaxed);
    if (input == NULL) return;
    const UInt32 nbuf = input->mNumberBuffers;
    if (nbuf == 0) return;

    // The longest buffer decides the frame count; shorter buffers are skipped for the tail.
    // Buffers are float32, interleaved or one channel per buffer, so bytes over channels works.
    UInt32 frames = 0;
    for (UInt32 b = 0; b < nbuf; b++) {
        const AudioBuffer *buf = &input->mBuffers[b];
        if (buf->mData == NULL || buf->mNumberChannels == 0) continue;
        const UInt32 nch = buf->mNumberChannels;
        const UInt32 f = (UInt32)(buf->mDataByteSize / (UInt32)(sizeof(float) * nch));
        if (f > frames) frames = f;
    }
    if (frames == 0) return;

    const uint64_t w = atomic_load_explicit(&g_write, memory_order_relaxed);
    const uint64_t r = atomic_load_explicit(&g_read, memory_order_acquire);
    const uint64_t used = w - r;
    const uint64_t room = used < CICADA_RING_CAP ? (uint64_t)CICADA_RING_CAP - used : 0;

    double sum_sq = 0.0;
    double peak = 0.0;
    uint64_t stored = 0;
    for (UInt32 f = 0; f < frames; f++) {
        double sum = 0.0;
        UInt32 ch = 0;
        for (UInt32 b = 0; b < nbuf; b++) {
            const AudioBuffer *buf = &input->mBuffers[b];
            if (buf->mData == NULL || buf->mNumberChannels == 0) continue;
            const UInt32 nch = buf->mNumberChannels;
            if (f >= (UInt32)(buf->mDataByteSize / (UInt32)(sizeof(float) * nch))) continue;
            const float *p = (const float *)buf->mData;
            for (UInt32 c = 0; c < nch; c++) sum += (double)p[f * nch + c];
            ch += nch;
        }
        float mono = ch > 0 ? (float)(sum / (double)ch) : 0.0f;
        // One NaN or inf sample must not poison the ring or reach the recognizer.
        if (!isfinite(mono)) mono = 0.0f;
        const double level = fabs((double)mono);
        if (level > peak) peak = level;
        sum_sq += (double)mono * (double)mono;
        if (stored < room) {
            g_ring[(w + stored) & CICADA_RING_MASK] = mono;
            stored++;
        }
    }
    // Counted here, where the decision was made: `frames - stored` is exactly what this block
    // could not fit. Counted even when zero is added, so the increment is one expression the
    // reader can check against the loop above.
    if (stored < frames) {
        atomic_fetch_add_explicit(&g_dropped, (uint64_t)(frames - stored), memory_order_relaxed);
    }
    if (stored > 0) atomic_store_explicit(&g_write, w + stored, memory_order_release);

    // The level of this block, dropped samples included: a full ring must not read as silence.
    atomic_store_explicit(&g_rms, sqrt(sum_sq / (double)frames), memory_order_relaxed);
    atomic_store_explicit(&g_peak, peak, memory_order_relaxed);
    atomic_fetch_add_explicit(&g_samples, (uint64_t)frames, memory_order_relaxed);
}

// TCCAccessPreflight("kTCCServiceAudioCapture"): 0 allowed, 1 denied, 2 not asked. Loaded at
// run time so a missing private framework is a status, not a link failure. dispatch_once keeps
// two threads' first calls from racing on the handle.
static int (*g_preflight)(CFStringRef, CFDictionaryRef) = NULL;

static void cicada_load_preflight(void) {
    void *lib = dlopen("/System/Library/PrivateFrameworks/TCC.framework/Versions/A/TCC", RTLD_LAZY);
    if (lib == NULL) lib = dlopen("/System/Library/PrivateFrameworks/TCC.framework/TCC", RTLD_LAZY);
    if (lib != NULL) *(void **)(&g_preflight) = dlsym(lib, "TCCAccessPreflight");
}

int32_t cicada_audio_permission(void) {
    static dispatch_once_t once;
    dispatch_once(&once, ^{ cicada_load_preflight(); });
    if (g_preflight == NULL) return 0;
    switch (g_preflight(CFSTR("kTCCServiceAudioCapture"), NULL)) {
        case 0: return 1;  // allowed
        case 1: return 2;  // denied
        case 2: return 3;  // not asked yet
        default: return 0; // unknown
    }
}

static OSStatus cicada_fail(int stage, OSStatus err) {
    atomic_store_explicit(&g_stage, stage, memory_order_relaxed);
    atomic_store_explicit(&g_last_error, err, memory_order_relaxed);
    return err;
}

static void cicada_reset_counters(void) {
    atomic_store(&g_write, 0);
    atomic_store(&g_read, 0);
    atomic_store(&g_samples, 0);
    atomic_store(&g_dropped, 0);
    atomic_store(&g_blocks, 0);
    atomic_store(&g_rms, 0.0);
    atomic_store(&g_peak, 0.0);
    atomic_store(&g_rate, 48000.0);
    atomic_store(&g_channels, 2);
}

// Whether cicada_capture may read this format as packed interleaved float32. It divides each
// buffer's byte size by its channel count, so anything else would be read as garbage or as the
// wrong number of frames.
static bool cicada_format_ok(const AudioStreamBasicDescription *fmt) {
    return fmt->mFormatID == kAudioFormatLinearPCM &&
           (fmt->mFormatFlags & kAudioFormatFlagIsFloat) != 0 &&
           fmt->mBitsPerChannel == 32 &&
           fmt->mChannelsPerFrame >= 1 && fmt->mChannelsPerFrame <= 64 &&
           fmt->mBytesPerFrame == 4 * fmt->mChannelsPerFrame &&
           fmt->mSampleRate >= 8000.0 && fmt->mSampleRate <= 384000.0;
}

// Releases whatever cicada_open created, newest first. Each piece is destroyed only if it was
// created, so one path serves every failure point. Caller holds g_lifecycle.
static void cicada_teardown(AudioObjectID tap, AudioObjectID device, AudioDeviceIOProcID proc) {
    if (proc != NULL) {
        AudioDeviceStop(device, proc); // best effort; status is read at the call sites that care
        AudioDeviceDestroyIOProcID(device, proc);
    }
    if (device != kAudioObjectUnknown) AudioHardwareDestroyAggregateDevice(device);
    if (tap != kAudioObjectUnknown) AudioHardwareDestroyProcessTap(tap);
}

// Builds the tap and its aggregate and starts IO. Caller holds g_lifecycle and has checked
// that nothing is running. On failure the globals are left as they were found.
static OSStatus cicada_open(void) {
    // Everything except nothing: a global tap that hears all processes. Private keeps it out
    // of other clients' device lists; the tap is unmuted, so playback still reaches the speakers.
    CATapDescription *desc = [[CATapDescription alloc] initStereoGlobalTapButExcludeProcesses:@[]];
    desc.privateTap = YES;
    desc.name = @"Cicada";

    AudioObjectID tap = kAudioObjectUnknown;
    OSStatus err = AudioHardwareCreateProcessTap(desc, &tap);
    if (err != noErr) return cicada_fail(kCicadaAudioStageTap, err);

    AudioObjectPropertyAddress uid_addr = {
        kAudioTapPropertyUID, kAudioObjectPropertyScopeGlobal, kAudioObjectPropertyElementMain
    };
    CFStringRef uid = NULL;
    UInt32 uid_size = (UInt32)sizeof(uid);
    err = AudioObjectGetPropertyData(tap, &uid_addr, 0, NULL, &uid_size, &uid);
    if (err != noErr || uid == NULL) {
        cicada_teardown(tap, kAudioObjectUnknown, NULL);
        return cicada_fail(kCicadaAudioStageUID, err != noErr ? err : kAudioHardwareUnspecifiedError);
    }

    // The tap's format is the format its data takes inside the aggregate, so it decides both the
    // rate the speech side uses and whether the IO block may read mData as interleaved float32.
    // It is fixed when the tap is created, so read it before the aggregate exists. A real tap
    // with an unusable format is a failure, never a default: guessing 48 kHz here would hand
    // speech audio at the wrong speed and label it correct.
    AudioStreamBasicDescription fmt;
    memset(&fmt, 0, sizeof(fmt));
    UInt32 fmt_size = (UInt32)sizeof(fmt);
    AudioObjectPropertyAddress fmt_addr = {
        kAudioTapPropertyFormat, kAudioObjectPropertyScopeGlobal, kAudioObjectPropertyElementMain
    };
    err = AudioObjectGetPropertyData(tap, &fmt_addr, 0, NULL, &fmt_size, &fmt);
    if (err != noErr || fmt_size != (UInt32)sizeof(fmt)) {
        CFRelease(uid);
        cicada_teardown(tap, kAudioObjectUnknown, NULL);
        return cicada_fail(kCicadaAudioStageFormat, err != noErr ? err : kAudioHardwareUnspecifiedError);
    }
    // cicada_capture reads float32 and divides byte size by channels, so a format that is not
    // packed 32-bit float PCM would be read as garbage or as the wrong frame count.
    if (!cicada_format_ok(&fmt)) {
        CFRelease(uid);
        cicada_teardown(tap, kAudioObjectUnknown, NULL);
        return cicada_fail(kCicadaAudioStageFormat, kCicadaAudioUnsupportedFormat);
    }
    atomic_store(&g_rate, fmt.mSampleRate);
    atomic_store(&g_channels, (uint64_t)fmt.mChannelsPerFrame);

    // A tap-only aggregate: no sub-devices, so its input streams are the tap and nothing else.
    // Adding the output device here would put its microphone in front of the tap.
    NSDictionary *sub = @{
        @kAudioSubTapUIDKey: (__bridge NSString *)uid,
        @kAudioSubTapDriftCompensationKey: @YES,
    };
    NSDictionary *agg = @{
        @kAudioAggregateDeviceUIDKey: [[NSUUID UUID] UUIDString],
        @kAudioAggregateDeviceNameKey: @"Cicada Tap",
        @kAudioAggregateDeviceIsPrivateKey: @YES,
        @kAudioAggregateDeviceTapListKey: @[sub],
    };
    AudioObjectID device = kAudioObjectUnknown;
    err = AudioHardwareCreateAggregateDevice((__bridge CFDictionaryRef)agg, &device);
    CFRelease(uid); // the dictionaries above retained what they need
    if (err != noErr) {
        cicada_teardown(tap, kAudioObjectUnknown, NULL);
        return cicada_fail(kCicadaAudioStageAggregate, err);
    }

    // Queue NULL: the block runs on Core Audio's realtime thread, so it must stay lock-free.
    AudioDeviceIOProcID proc = NULL;
    err = AudioDeviceCreateIOProcIDWithBlock(&proc, device, NULL,
        ^(const AudioTimeStamp *inNow, const AudioBufferList *inInputData, const AudioTimeStamp *inInputTime,
          AudioBufferList *outOutputData, const AudioTimeStamp *inOutputTime) {
            (void)inNow; (void)inInputTime; (void)outOutputData; (void)inOutputTime;
            cicada_capture(inInputData);
        });
    if (err != noErr) {
        cicada_teardown(tap, device, NULL);
        return cicada_fail(kCicadaAudioStageIOProc, err);
    }

    err = AudioDeviceStart(device, proc);
    if (err != noErr) {
        cicada_teardown(tap, device, proc);
        return cicada_fail(kCicadaAudioStageStart, err);
    }

    g_tap = tap;
    g_device = device;
    g_proc = proc;
    return noErr;
}

int32_t cicada_audio_start(void) {
    @autoreleasepool {
        pthread_mutex_lock(&g_lifecycle);
        if (atomic_load_explicit(&g_running, memory_order_relaxed)) {
            pthread_mutex_unlock(&g_lifecycle);
            return 0;
        }
        atomic_store(&g_last_error, 0);
        atomic_store(&g_stage, 0);
        cicada_reset_counters();

        const OSStatus err = cicada_open();
        if (err == noErr) {
            atomic_store(&g_stage, kCicadaAudioStageRunning);
            atomic_store(&g_running, 1);
        }
        pthread_mutex_unlock(&g_lifecycle);
        return (int32_t)err;
    }
}

void cicada_audio_stop(void) {
    pthread_mutex_lock(&g_lifecycle);
    // Stop first, then destroy: stopping the device is what ends the callbacks. The header does
    // not promise that Stop waits for an in-flight callback, but it does not need to: the block
    // only touches atomics and a fixed buffer, so it stays valid until the aggregate is gone.
    if (g_proc != NULL) {
        const OSStatus stopped = AudioDeviceStop(g_device, g_proc);
        if (stopped != noErr) atomic_store(&g_last_error, stopped);
        AudioDeviceDestroyIOProcID(g_device, g_proc);
        g_proc = NULL;
    }
    if (g_device != kAudioObjectUnknown) {
        AudioHardwareDestroyAggregateDevice(g_device);
        g_device = kAudioObjectUnknown;
    }
    if (g_tap != kAudioObjectUnknown) {
        AudioHardwareDestroyProcessTap(g_tap);
        g_tap = kAudioObjectUnknown;
    }
    atomic_store(&g_running, 0);
    atomic_store(&g_stage, kCicadaAudioStageNone);
    pthread_mutex_unlock(&g_lifecycle);
}

int32_t cicada_audio_running(void) { return atomic_load(&g_running); }
int32_t cicada_audio_stage(void) { return atomic_load(&g_stage); }
int32_t cicada_audio_last_error(void) { return atomic_load(&g_last_error); }
uint64_t cicada_audio_samples(void) { return atomic_load(&g_samples); }
/// Frames the ring had no room for since the counters were reset. Nonzero means a consumer
/// fell behind the tap and audio was discarded while `cicada_audio_samples` still counted it.
uint64_t cicada_audio_dropped(void) { return atomic_load(&g_dropped); }
uint64_t cicada_audio_blocks(void) { return atomic_load(&g_blocks); }
double cicada_audio_rms(void) { return atomic_load(&g_rms); }
double cicada_audio_peak(void) { return atomic_load(&g_peak); }
double cicada_audio_rate(void) { return atomic_load(&g_rate); }
uint64_t cicada_audio_channels(void) { return atomic_load(&g_channels); }

uint64_t cicada_audio_drain(float *out, uint64_t cap) {
    if (out == NULL || cap == 0) return 0;
    const uint64_t r = atomic_load_explicit(&g_read, memory_order_relaxed);
    const uint64_t w = atomic_load_explicit(&g_write, memory_order_acquire);
    if (w <= r) return 0;
    uint64_t n = w - r;
    if (n > cap) n = cap;
    for (uint64_t i = 0; i < n; i++) out[i] = g_ring[(r + i) & CICADA_RING_MASK];
    atomic_store_explicit(&g_read, r + n, memory_order_release);
    // The meeting recording rides the drain: these are exactly the frames the caller is about to
    // hand to speech, so the recording and the transcript describe the same audio. Forwarding
    // does not change the drain's contract (same count, same frames) and costs nothing while no
    // meeting is open: record.m answers 0 at once when it holds no file. The lock it takes is its
    // own, never the audio lifecycle lock, and this runs on the main thread's drain path, not on
    // Core Audio's realtime callback.
    (void)cicada_record_write(out, n);
    return n;
}
