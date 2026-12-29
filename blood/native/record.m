// Audio recording for Cicada Blood: the system tap's mono float32 frames are encoded to AAC and
// written to an ADTS `system.aac` while a meeting runs, then rewrapped into `system.m4a` when it
// ends. ADTS is what makes a killed app survivable: every complete frame stands on its own, while
// an .m4a keeps its index at the end and stays unreadable until the file is closed.
//
// ExtAudioFile does the encoding: the client format is the tap's mono float32, the file format is
// AAC-LC at 32 kbps mono, so the encoder converts float to the codec's own samples and the write
// path is one call per drained buffer with no PCM staging buffer of ours to bound. Writes are
// synchronous, which is what puts each frame on disk before the next drain, and costs a few
// hundred microseconds of the main thread per 85 ms of audio. ARC is enabled (see package.blood
// c_flags).

#import <AVFoundation/AVFoundation.h>
#import <AudioToolbox/AudioToolbox.h>
#import <Foundation/Foundation.h>

#include <math.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>

// 32 kbps mono, the rate the Mac app writes (AudioFiles.swift). A meeting costs a few megabytes
// an hour, which is what makes keeping the audio next to the text affordable.
#define CICADA_RECORD_BITRATE 32000u

// A failure is reported as text. This is the longest message kept, and the ring size that lets a
// reader one call behind still find a whole message rather than a half-written one.
#define CICADA_RECORD_ERROR_CAP 256
#define CICADA_RECORD_ERROR_SLOTS 4

// How long the rewrap may take before it is abandoned. Passthrough copies packets, so even a long
// meeting finishes in seconds; the limit only catches an exporter that has wedged.
#define CICADA_RECORD_EXPORT_TIMEOUT 120.0

static char g_errors[CICADA_RECORD_ERROR_SLOTS][CICADA_RECORD_ERROR_CAP];
static _Atomic uint32_t g_error_seq = 0;
static _Atomic uint32_t g_error_slot = 0;
// Its own lock, never g_lock: failures are reported from paths that hold g_lock, and a second
// lock keeps a report from one thread off a message being formatted by another.
static pthread_mutex_t g_error_lock = PTHREAD_MUTEX_INITIALIZER;

// Records why the last call failed. The message goes into the next slot of the ring and the slot
// index is published only once it is complete, so the pointer last_error hands out is always a
// live static buffer and never NULL, even when several failures land in a row.
static void cicada_record_error(const char *message) {
    pthread_mutex_lock(&g_error_lock);
    const uint32_t seq = atomic_load_explicit(&g_error_seq, memory_order_relaxed);
    atomic_store_explicit(&g_error_seq, seq + 1, memory_order_relaxed);
    const uint32_t slot = seq % CICADA_RECORD_ERROR_SLOTS;
    snprintf(g_errors[slot], CICADA_RECORD_ERROR_CAP, "%s", message != NULL ? message : "");
    atomic_store_explicit(&g_error_slot, slot, memory_order_release);
    pthread_mutex_unlock(&g_error_lock);
}

// The same, with the OSStatus that caused it: the number is what an engineer greps for, and the
// four-char code AudioToolbox documents it as is not printable often enough to be worth decoding.
static void cicada_record_error_status(const char *message, OSStatus status) {
    pthread_mutex_lock(&g_error_lock);
    const uint32_t seq = atomic_load_explicit(&g_error_seq, memory_order_relaxed);
    atomic_store_explicit(&g_error_seq, seq + 1, memory_order_relaxed);
    const uint32_t slot = seq % CICADA_RECORD_ERROR_SLOTS;
    snprintf(g_errors[slot], CICADA_RECORD_ERROR_CAP, "%s (OSStatus %d)", message, (int)status);
    atomic_store_explicit(&g_error_slot, slot, memory_order_release);
    pthread_mutex_unlock(&g_error_lock);
}

static pthread_mutex_t g_lock = PTHREAD_MUTEX_INITIALIZER;
static ExtAudioFileRef g_file = NULL; // non-NULL exactly while a meeting records
static NSString *g_aac = nil;         // the file being written, for the byte count
static int g_failed = 0;              // a write failed: the file takes no more frames
static _Atomic uint64_t g_frames = 0;
static _Atomic uint64_t g_bytes = 0;

// The folder as an NSString, or nil when the bytes are empty or not UTF-8.
static NSString *cicada_record_dir(const uint8_t *bytes, uint64_t len) {
    if (bytes == NULL || len == 0) return nil;
    return [[NSString alloc] initWithBytes:bytes length:(NSUInteger)len encoding:NSUTF8StringEncoding];
}

// The size of `path` in bytes, or 0 when it cannot be read. The size on disk is what the app
// reports and what says whether a file is worth rewrapping, so it is measured, never assumed.
static uint64_t cicada_record_size(NSString *path) {
    if (path == nil) return 0;
    struct stat info;
    if (stat(path.fileSystemRepresentation, &info) != 0) return 0;
    return (uint64_t)info.st_size;
}

// Frames in an audio file as ExtAudioFile reads it, or 0 when it cannot be read as audio. Used on
// the rewrap's output: a container that exists but holds no audio is not a saved meeting.
static int64_t cicada_record_audio_frames(NSString *path) {
    ExtAudioFileRef file = NULL;
    if (ExtAudioFileOpenURL((__bridge CFURLRef)[NSURL fileURLWithPath:path], &file) != noErr) return 0;
    SInt64 frames = 0;
    UInt32 size = (UInt32)sizeof(frames);
    const OSStatus err = ExtAudioFileGetProperty(file, kExtAudioFileProperty_FileLengthFrames, &size, &frames);
    ExtAudioFileDispose(file);
    return err == noErr ? (int64_t)frames : 0;
}

// Opens `dir/system.aac` for writing at `sample_rate`. The file is AAC-LC, mono, 32 kbps, ADTS:
// ADTS because a frame is readable on its own, so a killed app leaves a playable file.
int32_t cicada_record_start(const uint8_t *dir_bytes, uint64_t dir_len, double sample_rate) {
    @autoreleasepool {
        NSString *dir = cicada_record_dir(dir_bytes, dir_len);
        if (dir == nil || dir.length == 0) {
            cicada_record_error(dir_bytes == NULL || dir_len == 0 ? "dir is empty" : "dir is not valid UTF-8");
            return -1;
        }
        // ADTS carries the rate in a 4-bit index, so a rate outside this range is either a bug in
        // the caller or a tap no AAC file can describe. Either way, guessing would mislabel audio.
        if (!isfinite(sample_rate) || sample_rate < 8000.0 || sample_rate > 192000.0) {
            cicada_record_error("invalid sample rate");
            return -1;
        }

        pthread_mutex_lock(&g_lock);
        if (g_file != NULL) {
            pthread_mutex_unlock(&g_lock);
            cicada_record_error("already recording");
            return -1;
        }

        NSFileManager *fm = [NSFileManager defaultManager];
        NSError *error = nil;
        if (![fm createDirectoryAtPath:dir withIntermediateDirectories:YES attributes:nil error:&error]) {
            pthread_mutex_unlock(&g_lock);
            cicada_record_error("could not create the meeting folder");
            return -1;
        }
        NSString *aac = [dir stringByAppendingPathComponent:@"system.aac"];
        // A partial left by a killed run belongs to a meeting that is over. Creating over it
        // would truncate it anyway; removing it first makes a permissions failure say so.
        if ([fm fileExistsAtPath:aac] && ![fm removeItemAtPath:aac error:&error]) {
            pthread_mutex_unlock(&g_lock);
            cicada_record_error("could not remove the stale system.aac");
            return -1;
        }

        // The file's format: variable packet size, 1024 frames per AAC-LC frame. The encoder fills
        // in the rest; setting bytes-per-packet here would describe a fixed-rate stream instead.
        AudioStreamBasicDescription destination;
        memset(&destination, 0, sizeof(destination));
        destination.mSampleRate = sample_rate;
        destination.mFormatID = kAudioFormatMPEG4AAC;
        destination.mChannelsPerFrame = 1;
        destination.mFramesPerPacket = 1024;

        // What the write path hands over: the tap's own mono float32, one frame per packet.
        AudioStreamBasicDescription source;
        memset(&source, 0, sizeof(source));
        source.mSampleRate = sample_rate;
        source.mFormatID = kAudioFormatLinearPCM;
        source.mFormatFlags = kAudioFormatFlagIsFloat | kAudioFormatFlagIsPacked;
        source.mChannelsPerFrame = 1;
        source.mFramesPerPacket = 1;
        source.mBitsPerChannel = 32;
        source.mBytesPerFrame = 4;
        source.mBytesPerPacket = 4;

        ExtAudioFileRef file = NULL;
        OSStatus err = ExtAudioFileCreateWithURL((__bridge CFURLRef)[NSURL fileURLWithPath:aac],
                                                 kAudioFileAAC_ADTSType, &destination, NULL,
                                                 kAudioFileFlags_EraseFile, &file);
        if (err != noErr) {
            pthread_mutex_unlock(&g_lock);
            cicada_record_error_status("could not create system.aac", err);
            return -1;
        }

        // Setting the client format is what builds the encoder, so the bit rate is set after it,
        // and the file's description is then resynced to what the encoder will produce.
        err = ExtAudioFileSetProperty(file, kExtAudioFileProperty_ClientDataFormat, (UInt32)sizeof(source), &source);
        if (err != noErr) {
            ExtAudioFileDispose(file);
            [fm removeItemAtPath:aac error:NULL];
            pthread_mutex_unlock(&g_lock);
            cicada_record_error_status("could not set the AAC client format", err);
            return -1;
        }
        AudioConverterRef converter = NULL;
        UInt32 converter_size = (UInt32)sizeof(converter);
        err = ExtAudioFileGetProperty(file, kExtAudioFileProperty_AudioConverter, &converter_size, &converter);
        if (err == noErr && converter != NULL) {
            UInt32 bitrate = CICADA_RECORD_BITRATE;
            err = AudioConverterSetProperty(converter, kAudioConverterEncodeBitRate, (UInt32)sizeof(bitrate), &bitrate);
        }
        // A NULL config is what tells ExtAudioFile to re-read the converter's output format, which
        // the bit rate just changed. Without it the file would describe the old rate.
        if (err == noErr) {
            CFArrayRef config = NULL;
            err = ExtAudioFileSetProperty(file, kExtAudioFileProperty_ConverterConfig, (UInt32)sizeof(config), &config);
        }
        if (err != noErr) {
            ExtAudioFileDispose(file);
            [fm removeItemAtPath:aac error:NULL];
            pthread_mutex_unlock(&g_lock);
            cicada_record_error_status("could not set the AAC bit rate", err);
            return -1;
        }

        g_file = file;
        g_aac = aac;
        g_failed = 0;
        atomic_store(&g_frames, 0);
        atomic_store(&g_bytes, 0);
        cicada_record_error(""); // a new meeting starts with no failure to report
        pthread_mutex_unlock(&g_lock);
        return 0;
    }
}

// Appends `count` mono float32 frames. Called from the drain path on the main thread, never from
// the realtime callback, so encoding here blocks nothing that must stay lock-free.
uint64_t cicada_record_write(const float *frames, uint64_t count) {
    if (frames == NULL || count == 0) return 0;
    // ExtAudioFileWrite counts frames in a UInt32 and the buffer's byte size must fit one too.
    if (count > UINT32_MAX / (uint64_t)sizeof(float)) count = UINT32_MAX / (uint64_t)sizeof(float);

    pthread_mutex_lock(&g_lock);
    // No meeting records: the drain path calls this every frame and must not read that as a fault.
    if (g_file == NULL || g_failed) {
        pthread_mutex_unlock(&g_lock);
        return 0;
    }
    AudioBufferList list;
    memset(&list, 0, sizeof(list));
    list.mNumberBuffers = 1;
    list.mBuffers[0].mNumberChannels = 1;
    list.mBuffers[0].mDataByteSize = (UInt32)(count * sizeof(float));
    list.mBuffers[0].mData = (void *)frames;
    const OSStatus err = ExtAudioFileWrite(g_file, (UInt32)count, &list);
    if (err != noErr) {
        // The encoder took nothing. A file with a hole where the frames were is worse than a
        // shorter one, so this recording accepts no more frames until the next start.
        g_failed = 1;
        pthread_mutex_unlock(&g_lock);
        cicada_record_error_status("write to system.aac failed", err);
        return 0;
    }
    atomic_fetch_add_explicit(&g_frames, count, memory_order_relaxed);
    atomic_store_explicit(&g_bytes, cicada_record_size(g_aac), memory_order_relaxed);
    pthread_mutex_unlock(&g_lock);
    return count;
}

// Closes the ADTS file, flushing the encoder's last partial frame. After this the .aac is complete
// up to its last packet, and finish() can rewrap it.
void cicada_record_stop(void) {
    pthread_mutex_lock(&g_lock);
    ExtAudioFileRef file = g_file;
    g_file = NULL;
    if (file != NULL) {
        const OSStatus err = ExtAudioFileDispose(file);
        if (err != noErr) cicada_record_error_status("closing system.aac failed", err);
        atomic_store(&g_bytes, cicada_record_size(g_aac));
    }
    pthread_mutex_unlock(&g_lock);
}

// Rewraps `dir/system.aac` into `dir/system.m4a` without re-encoding, then removes the .aac. On
// any failure the .aac stays where it is: it is playable up to its last packet, and leaving it is
// what makes a failed rewrap recoverable rather than lost audio.
int32_t cicada_record_finish(const uint8_t *dir_bytes, uint64_t dir_len) {
    @autoreleasepool {
        NSString *dir = cicada_record_dir(dir_bytes, dir_len);
        if (dir == nil || dir.length == 0) {
            cicada_record_error(dir_bytes == NULL || dir_len == 0 ? "dir is empty" : "dir is not valid UTF-8");
            return -1;
        }

        pthread_mutex_lock(&g_lock);
        const int recording = g_file != NULL;
        pthread_mutex_unlock(&g_lock);
        // finish() rewraps a closed file. Doing it under an open one would export a stream the
        // encoder has not flushed, and silently closing it here would hide the missing stop().
        if (recording) {
            cicada_record_error("finish called while still recording");
            return -1;
        }

        NSFileManager *fm = [NSFileManager defaultManager];
        NSString *aac = [dir stringByAppendingPathComponent:@"system.aac"];
        NSString *m4a = [dir stringByAppendingPathComponent:@"system.m4a"];
        if (![fm fileExistsAtPath:aac]) {
            // Nothing to rewrap. That is a normal sweep over a meeting that already finished, but
            // it is a fault when it is the file this process just wrote: then the audio is gone.
            pthread_mutex_lock(&g_lock);
            const BOOL ours = g_aac != nil && [g_aac isEqualToString:aac];
            pthread_mutex_unlock(&g_lock);
            if (ours) {
                cicada_record_error("system.aac is missing after recording");
                return -1;
            }
            // A folder that is gone, or one with neither file, is a caller pointing at a meeting
            // that has no audio. Saying so beats reporting a success that produced nothing.
            if (![fm fileExistsAtPath:dir]) {
                cicada_record_error("meeting folder does not exist");
                return -1;
            }
            if (![fm fileExistsAtPath:m4a]) {
                cicada_record_error("no recording to finish");
                return -1;
            }
            cicada_record_error(""); // already finished: the .m4a is there and the .aac is gone
            return 0;
        }
        if (cicada_record_size(aac) == 0) {
            cicada_record_error("system.aac is empty");
            return -1;
        }

        NSError *error = nil;
        // The exporter refuses to write over an existing file, and a leftover .m4a next to a .aac
        // is a rewrap that did not finish: the .aac is the newer, longer truth.
        if ([fm fileExistsAtPath:m4a] && ![fm removeItemAtPath:m4a error:&error]) {
            cicada_record_error("could not replace the old system.m4a");
            return -1;
        }

        // Precise timing makes AVFoundation parse the whole ADTS stream instead of estimating its
        // length from the bit rate, which is what keeps a rewrap from cutting the tail.
        AVURLAsset *asset = [AVURLAsset URLAssetWithURL:[NSURL fileURLWithPath:aac]
                                                options:@{AVURLAssetPreferPreciseDurationAndTimingKey: @YES}];
        AVAssetExportSession *session = [[AVAssetExportSession alloc] initWithAsset:asset
                                                                        presetName:AVAssetExportPresetPassthrough];
        if (session == nil) {
            cicada_record_error("no passthrough exporter for system.aac");
            return -1;
        }
        // Passthrough copies the AAC packets as recorded: no second encode, no generation loss.
        session.outputURL = [NSURL fileURLWithPath:m4a];
        session.outputFileType = AVFileTypeAppleM4A;

        dispatch_semaphore_t done = dispatch_semaphore_create(0);
        [session exportAsynchronouslyWithCompletionHandler:^{
            dispatch_semaphore_signal(done);
        }];
        if (dispatch_semaphore_wait(done, dispatch_time(DISPATCH_TIME_NOW,
                                                        (int64_t)(CICADA_RECORD_EXPORT_TIMEOUT * NSEC_PER_SEC))) != 0) {
            // Cancel, then give the exporter a moment to stop touching the output before it is
            // removed; whatever it leaves behind is not a meeting and must not be mistaken for one.
            [session cancelExport];
            dispatch_semaphore_wait(done, dispatch_time(DISPATCH_TIME_NOW, 2 * NSEC_PER_SEC));
            [fm removeItemAtPath:m4a error:NULL];
            cicada_record_error("rewrap timed out; system.aac kept");
            return -1;
        }
        if (session.status != AVAssetExportSessionStatusCompleted) {
            NSString *detail = session.error.localizedDescription;
            char message[CICADA_RECORD_ERROR_CAP];
            snprintf(message, sizeof(message), "rewrap failed (status %d): %s", (int)session.status,
                     detail != nil ? detail.UTF8String : "no error reported");
            [fm removeItemAtPath:m4a error:NULL];
            cicada_record_error(message);
            return -1;
        }

        // The exporter's word is not the proof: the output has to read back as audio with frames
        // in it, or the meeting is still only in the .aac and that is what must survive.
        if (cicada_record_audio_frames(m4a) <= 0) {
            [fm removeItemAtPath:m4a error:NULL];
            cicada_record_error("rewrap produced no audio; system.aac kept");
            return -1;
        }
        // Only now, with a readable .m4a, does the partial go: a .aac left next to an .m4a can
        // then only ever mean a rewrap that did not finish.
        if (![fm removeItemAtPath:aac error:&error]) {
            cicada_record_error("system.m4a is written but system.aac could not be removed");
            return -1;
        }

        atomic_store(&g_bytes, cicada_record_size(m4a));
        pthread_mutex_lock(&g_lock);
        g_aac = nil;
        pthread_mutex_unlock(&g_lock);
        cicada_record_error("");
        return 0;
    }
}

uint64_t cicada_record_bytes(void) { return atomic_load(&g_bytes); }

uint64_t cicada_record_frames(void) { return atomic_load(&g_frames); }

const char *cicada_record_last_error(void) {
    return g_errors[atomic_load_explicit(&g_error_slot, memory_order_acquire)];
}
