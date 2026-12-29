// Speech recognition for Cicada Blood: a client for Cicada's local Qwen3-ASR daemon
// (cicada-src/tools/local_asr_service.py), which replaces SFSpeechRecognizer entirely. Blood
// hands over mono float32 audio at whatever rate the tap runs at; this file resamples it to
// 16 kHz, wraps it in a WAV and posts it as multipart to POST /audio/transcriptions, then hands
// the JSON `text` back one segment at a time.
//
// THREADING CONTRACT
// Nothing here blocks the main thread. submit copies the samples, appends a job and returns a
// ticket; resampling, the multipart body and the POST all run on a background queue. poll and the
// counter getters never block: they take g_lock, which is held only long enough to touch an array.
// start probes /health synchronously because its return value is that probe's answer; a refused
// connection answers in microseconds, and a wedged daemon costs the 2 s the probe is allowed.
//
// ONE REQUEST AT A TIME
// The daemon runs one model behind its own lock, so parallel requests would only queue inside it,
// and their results could come back in another order than the audio, which would scramble a
// transcript. g_in_flight plus the serial g_work queue make submission order the completion order.
//
// LIFECYCLE
// The daemon exits by itself when the last process registered as its owner is gone (see
// asr_service/owners.py). This client never posts /unload: that would kill a daemon another app may
// own. It does register itself with claim() and unregister with release(), because a daemon whose
// owner list was never populated never exits on its own. start and stop are the transcription
// session; claim and release are the daemon's life. ARC is enabled (see package.blood c_flags).

#import <Foundation/Foundation.h>

#include <math.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

// This file's public ABI is the cicada_asr_* namespace; every helper above is static. The
// attribute keeps the exports visible even if the build ever adds -fvisibility=hidden.
#define CICADA_ASR_EXPORT __attribute__((visibility("default")))

// The daemon's model rate. Everything submitted is resampled to this, and the WAV header says so.
#define CICADA_ASR_RATE 16000.0

// Segments in total, queued plus the one in flight. Eight is about forty seconds of speech at the
// segment length the app uses, and bounds the float samples held in memory (8 x 60 s x 48 kHz x 4 B
// = 92 MB in the absurd worst case, 8 x 5 s = 7.7 MB in the real one). The bound counts the
// in-flight segment too, so cicada_asr_pending never exceeds it.
#define CICADA_ASR_QUEUE_CAP 8
// Completed text waiting to be polled. Larger than the submission queue because text is small, but
// still bounded: an app that stops polling must not grow this file's memory for an hour.
#define CICADA_ASR_RESULT_CAP 256
// Longest clip accepted. A segment is seconds; anything near a minute is a caller that stopped
// segmenting, and accepting it would put a whole meeting's audio in one job.
#define CICADA_ASR_MAX_SECONDS 60.0

#define CICADA_ASR_PROBE_TIMEOUT 2.0
#define CICADA_ASR_REQUEST_TIMEOUT 20.0
#define CICADA_ASR_RESOURCE_TIMEOUT 30.0
// /owner is a two-word answer from a local process; 2 s is generous and keeps the caller's main
// thread bounded when the daemon is wedged.
#define CICADA_ASR_OWNER_TIMEOUT 2.0

// A failure is reported as text. The ring lets a reader one call behind still find a whole message
// rather than a half-written one, and never hands out NULL.
#define CICADA_ASR_ERROR_CAP 256
#define CICADA_ASR_ERROR_SLOTS 4

static char g_errors[CICADA_ASR_ERROR_SLOTS][CICADA_ASR_ERROR_CAP];
static _Atomic uint32_t g_error_seq = 0;
static _Atomic uint32_t g_error_slot = 0;
// Its own lock, never g_lock: failures are reported from paths that hold g_lock, and a second lock
// keeps a report from one thread off a message being formatted by another.
static pthread_mutex_t g_error_lock = PTHREAD_MUTEX_INITIALIZER;

// Records why the last call failed. The message goes into the next slot of the ring and the slot
// index is published only once it is complete, so the pointer last_error hands out is always a live
// static buffer.
static void asr_error(const char *message) {
    pthread_mutex_lock(&g_error_lock);
    const uint32_t seq = atomic_load_explicit(&g_error_seq, memory_order_relaxed);
    atomic_store_explicit(&g_error_seq, seq + 1, memory_order_relaxed);
    const uint32_t slot = seq % CICADA_ASR_ERROR_SLOTS;
    snprintf(g_errors[slot], CICADA_ASR_ERROR_CAP, "%s", message != NULL ? message : "");
    atomic_store_explicit(&g_error_slot, slot, memory_order_release);
    pthread_mutex_unlock(&g_error_lock);
}

static void asr_error_format(const char *format, ...) __attribute__((format(printf, 1, 2)));

static void asr_error_format(const char *format, ...) {
    char message[CICADA_ASR_ERROR_CAP];
    va_list args;
    va_start(args, format);
    vsnprintf(message, sizeof(message), format, args);
    va_end(args);
    asr_error(message);
}

// One submitted segment, from the copy of the caller's samples to the moment it is popped for the
// POST. The samples are an NSData so ARC owns them: the caller's pointer is only valid during
// submit, and a WAV built on the caller's thread would be the one piece of work submit must not do.
@interface CicadaASRJob : NSObject
@property (nonatomic, copy) NSData *samples;   // mono float32
@property (nonatomic, assign) double rate;
@property (nonatomic, copy) NSString *language;
@end

@implementation CicadaASRJob
@end

// Guards everything below: the job queue, the result queue, the session pointer and g_in_flight.
static pthread_mutex_t g_lock = PTHREAD_MUTEX_INITIALIZER;
static NSURLSession *g_session = nil;
static NSURL *g_base = nil;
static NSMutableArray<CicadaASRJob *> *g_jobs = nil;
static NSMutableArray<NSString *> *g_results = nil;
static int g_in_flight = 0;
// Bumped by every teardown and every successful start. A completion that arrives after its session
// was torn down carries the old value and is dropped, so a cancelled request cannot decrement the
// new session's in-flight count or land its text in the new session's results.
static uint64_t g_generation = 0;

// The queue that resamples, builds the body and starts the task. Serial, so two pumps can never
// both pop a job; utility QoS because nothing waits on it.
static dispatch_queue_t g_work = nil;
static dispatch_once_t g_work_once = 0;

static _Atomic uint64_t g_ok = 0;
static _Atomic uint64_t g_fail = 0;
static _Atomic uint64_t g_dropped = 0;
// Failures the caller has not been told about yet. poll turns each into one -1, so a failure is
// reported exactly once and a caller that polls in a loop cannot miss it by having no result.
static _Atomic uint64_t g_unpolled_failures = 0;
static _Atomic uint64_t g_last_ms = 0;
static _Atomic uint64_t g_next_ticket = 0;

static uint64_t asr_now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000u + (uint64_t)ts.tv_nsec / 1000000u;
}

static void asr_prepare_work_queue(void) {
    dispatch_once(&g_work_once, ^{
        dispatch_queue_attr_t attr = dispatch_queue_attr_make_with_qos_class(DISPATCH_QUEUE_SERIAL,
                                                                             QOS_CLASS_UTILITY, 0);
        g_work = dispatch_queue_create("cicada.asr", attr);
    });
}

// Copies UTF-8 into out, NUL-terminated and cut on a character boundary, and returns the bytes
// written without the terminator. A cut inside a multi-byte sequence would hand Blood a string that
// is not valid UTF-8, so continuation bytes (10xxxxxx) are backed out of.
static uint64_t asr_copy_text(NSString *text, char *out, uint64_t cap) {
    if (out == NULL || cap == 0) return 0;
    out[0] = '\0';
    if (text == nil) return 0;
    const char *utf8 = text.UTF8String;
    if (utf8 == NULL) return 0;
    size_t bytes = strlen(utf8);
    const size_t room = (size_t)(cap - 1);
    if (bytes > room) {
        bytes = room;
        while (bytes > 0 && ((unsigned char)utf8[bytes] & 0xC0) == 0x80) bytes--;
    }
    memcpy(out, utf8, bytes);
    out[bytes] = '\0';
    return (uint64_t)bytes;
}

// One string field of a JSON object, or NO when the body is not JSON, is not an object, or the key
// is missing or not a string. Foundation's parser is used rather than a scan for "text": it already
// handles \" \\ \n \uXXXX and multi-byte UTF-8 by construction, and a hand parser would be more
// code with more ways to be wrong on exactly the audio that contains a quote.
static BOOL asr_json_string(NSData *body, NSString *key, NSString **out) {
    if (body == nil || body.length == 0) return NO;
    id root = [NSJSONSerialization JSONObjectWithData:body options:0 error:NULL];
    if (![root isKindOfClass:NSDictionary.class]) return NO;
    id value = ((NSDictionary *)root)[key];
    if (![value isKindOfClass:NSString.class]) return NO;
    if (out != NULL) *out = value;
    return YES;
}

// A float sample as 16-bit PCM: clamp first, because a tap can hand over a value just past 1.0 and
// wrapping it would turn a click into a full-scale spike. NaN and infinity become silence: lrint of
// a non-finite value is undefined, and one bad frame must not corrupt the segment around it.
static int16_t asr_pcm16(double value) {
    if (!isfinite(value)) value = 0.0;
    if (value > 1.0) value = 1.0;
    if (value < -1.0) value = -1.0;
    return (int16_t)lrint(value * 32767.0);
}

// Resamples mono float32 at `rate` to 16 kHz and builds a 44-byte-header canonical WAV in memory.
//
// The resampler treats the input as piecewise constant and averages over the source interval each
// output frame covers: output j covers [j*step, (j+1)*step) with step = rate/16000, and every input
// sample overlapping that interval contributes in proportion to the overlap. That is exactly the
// box filter the sample rates call for, without a special case per rate:
//   48 kHz    -> step 3, three samples with weight 1 each: the average of 3.
//   44.1 kHz  -> step 2.75625, the ~2.75 samples in the window with fractional edge weights.
//   16 kHz    -> step 1, one sample with weight 1: the sample unchanged (handled by the fast path
//                above so the value is bit-identical, not just mathematically equal).
// A plain 2.75 decimation would skip a quarter of the audio and alias the rest into the model's
// band; averaging is what keeps the words the model hears the words that were played.
static NSData *asr_wav(NSData *samples, double rate) {
    const float *in = (const float *)samples.bytes;
    const uint64_t count = (uint64_t)(samples.length / sizeof(float));
    if (in == NULL || count == 0) return nil;

    uint64_t frames = 0;
    int16_t *pcm = NULL;
    if (rate == CICADA_ASR_RATE) {
        frames = count;
        pcm = malloc((size_t)frames * sizeof(int16_t));
        if (pcm == NULL) return nil;
        for (uint64_t i = 0; i < count; i++) pcm[i] = asr_pcm16((double)in[i]);
    } else {
        const double step = rate / CICADA_ASR_RATE;
        if (!isfinite(step) || step <= 0.0) return nil;
        frames = (uint64_t)llround((double)count / step);
        if (frames == 0) return nil;
        pcm = malloc((size_t)frames * sizeof(int16_t));
        if (pcm == NULL) return nil;
        for (uint64_t j = 0; j < frames; j++) {
            const double start = (double)j * step;
            const double end = start + step;
            // floor(start) and ceil(end): the samples the window can touch. start is never
            // negative and end never exceeds count by more than the rounding of one step.
            uint64_t first = (uint64_t)start;
            uint64_t last = (uint64_t)ceil(end);
            if (first >= count) first = count - 1;
            if (last > count) last = count;
            double sum = 0.0;
            double weight = 0.0;
            for (uint64_t k = first; k < last; k++) {
                const double low = (double)k > start ? (double)k : start;
                const double high = (double)(k + 1) < end ? (double)(k + 1) : end;
                const double w = high - low;
                if (w <= 0.0) continue;
                sum += (double)in[k] * w;
                weight += w;
            }
            // A window narrower than one sample (only when upsampling from below 16 kHz) can fall
            // between two sample centres; the nearest input sample is the honest answer then.
            pcm[j] = asr_pcm16(weight > 0.0 ? sum / weight : (double)in[first]);
        }
    }

    const uint64_t data_bytes = frames * sizeof(int16_t);
    if (data_bytes > UINT32_MAX - 44) {
        free(pcm);
        return nil;
    }
    NSMutableData *wav = [NSMutableData dataWithLength:(NSUInteger)(44 + data_bytes)];
    if (wav == nil) {
        free(pcm);
        return nil;
    }
    uint8_t *bytes = wav.mutableBytes;
    memcpy(bytes + 0, "RIFF", 4);
    uint32_t riff = (uint32_t)(36 + data_bytes);
    bytes[4] = (uint8_t)(riff & 0xFF);
    bytes[5] = (uint8_t)((riff >> 8) & 0xFF);
    bytes[6] = (uint8_t)((riff >> 16) & 0xFF);
    bytes[7] = (uint8_t)((riff >> 24) & 0xFF);
    memcpy(bytes + 8, "WAVEfmt ", 8);
    bytes[16] = 16; // PCM fmt chunk size, little-endian
    bytes[17] = 0;
    bytes[18] = 0;
    bytes[19] = 0;
    bytes[20] = 1; // format 1: PCM
    bytes[21] = 0;
    bytes[22] = 1; // channels: mono
    bytes[23] = 0;
    const uint32_t rate_hz = (uint32_t)CICADA_ASR_RATE;
    bytes[24] = (uint8_t)(rate_hz & 0xFF);
    bytes[25] = (uint8_t)((rate_hz >> 8) & 0xFF);
    bytes[26] = (uint8_t)((rate_hz >> 16) & 0xFF);
    bytes[27] = (uint8_t)((rate_hz >> 24) & 0xFF);
    const uint32_t byte_rate = rate_hz * 2; // mono, 2 bytes per frame
    bytes[28] = (uint8_t)(byte_rate & 0xFF);
    bytes[29] = (uint8_t)((byte_rate >> 8) & 0xFF);
    bytes[30] = (uint8_t)((byte_rate >> 16) & 0xFF);
    bytes[31] = (uint8_t)((byte_rate >> 24) & 0xFF);
    bytes[32] = 2; // block align
    bytes[33] = 0;
    bytes[34] = 16; // bits per sample
    bytes[35] = 0;
    memcpy(bytes + 36, "data", 4);
    bytes[40] = (uint8_t)(data_bytes & 0xFF);
    bytes[41] = (uint8_t)((data_bytes >> 8) & 0xFF);
    bytes[42] = (uint8_t)((data_bytes >> 16) & 0xFF);
    bytes[43] = (uint8_t)((data_bytes >> 24) & 0xFF);
    memcpy(bytes + 44, pcm, (size_t)data_bytes);
    free(pcm);
    return wav;
}

// The request body: `file` (the WAV), `language` and `prompt`, which the daemon declares as forms.
// `prompt` is always present and always empty: the vocabulary hint is the app's to send later, and
// an absent field and an empty one are the same to the daemon (vocabulary.context returns None).
static NSData *asr_multipart(NSData *wav, NSString *language) {
    static const char *boundary = "cicada-asr-6b1d4f0a9c";
    NSMutableData *body = [NSMutableData data];
    if (body == nil) return nil;
    NSString *head = [NSString stringWithFormat:
        @"--%s\r\n"
        @"Content-Disposition: form-data; name=\"file\"; filename=\"segment.wav\"\r\n"
        @"Content-Type: audio/wav\r\n\r\n",
        boundary];
    NSString *middle = [NSString stringWithFormat:
        @"\r\n--%s\r\n"
        @"Content-Disposition: form-data; name=\"language\"\r\n\r\n%@\r\n"
        @"--%s\r\n"
        @"Content-Disposition: form-data; name=\"prompt\"\r\n\r\n"
        @"\r\n"
        @"--%s--\r\n",
        boundary, language != nil ? language : @"", boundary, boundary];
    if (head == nil || middle == nil) return nil;
    [body appendData:[head dataUsingEncoding:NSUTF8StringEncoding]];
    [body appendData:wav];
    [body appendData:[middle dataUsingEncoding:NSUTF8StringEncoding]];
    return body;
}

static NSString *asr_boundary_header(void) {
    return @"multipart/form-data; boundary=cicada-asr-6b1d4f0a9c";
}

// Sends the next job if nothing is in flight. Runs on g_work only, which is what keeps two pumps
// from popping the same head; the check and the pop happen under g_lock so submit's append cannot
// slip between them.
static void asr_pump(void);

// A completed request, from the session's completion queue. `generation` is the one the task was
// started under: a task cancelled by stop or by a restart lands here with a stale value and is
// dropped, so a torn-down session can neither fail the new one nor consume its in-flight slot.
static void asr_finish(uint64_t generation, BOOL ok, NSString *text, NSString *reason, uint64_t elapsed_ms) {
    pthread_mutex_lock(&g_lock);
    if (generation != g_generation || g_session == nil) {
        pthread_mutex_unlock(&g_lock);
        return;
    }
    g_in_flight = 0;
    if (ok) {
        if (g_results.count >= CICADA_ASR_RESULT_CAP) {
            // Same discipline as the submission queue: drop the oldest rather than grow without
            // limit. A poller that stopped for 256 segments has abandoned this transcript anyway.
            [g_results removeObjectAtIndex:0];
            atomic_fetch_add_explicit(&g_dropped, 1, memory_order_relaxed);
        }
        [g_results addObject:text != nil ? text : @""];
        atomic_fetch_add_explicit(&g_ok, 1, memory_order_relaxed);
        atomic_store_explicit(&g_last_ms, elapsed_ms, memory_order_relaxed);
        pthread_mutex_unlock(&g_lock);
    } else {
        // One failure, one -1 from poll. Counted before the message is published so a caller that
        // sees -1 can rely on cicada_asr_fail_count having moved.
        atomic_fetch_add_explicit(&g_fail, 1, memory_order_relaxed);
        atomic_fetch_add_explicit(&g_unpolled_failures, 1, memory_order_relaxed);
        pthread_mutex_unlock(&g_lock);
        // Not cleared by the next success: the reason is what explains the -1 the caller is about
        // to read, and only start or the poll that consumes the failure resets it.
        asr_error(reason.UTF8String != NULL ? reason.UTF8String : "transcription failed");
    }
    dispatch_async(g_work, ^{ asr_pump(); });
}

static void asr_pump(void) {
    CicadaASRJob *job = nil;
    NSURLSession *session = nil;
    NSURL *base = nil;
    uint64_t generation = 0;
    pthread_mutex_lock(&g_lock);
    if (g_session != nil && !g_in_flight && g_jobs.count > 0) {
        job = g_jobs.firstObject;
        [g_jobs removeObjectAtIndex:0];
        g_in_flight = 1;
        session = g_session;
        base = g_base;
        generation = g_generation;
    }
    pthread_mutex_unlock(&g_lock);
    if (job == nil) return;

    NSData *wav = asr_wav(job.samples, job.rate);
    NSData *body = wav != nil ? asr_multipart(wav, job.language) : nil;
    if (body == nil) {
        asr_finish(generation, NO, nil, @"could not build the WAV for a segment", 0);
        return;
    }
    NSURL *url = [NSURL URLWithString:[base.absoluteString stringByAppendingString:@"/audio/transcriptions"]];
    if (url == nil) {
        asr_finish(generation, NO, nil, @"could not build the transcription URL", 0);
        return;
    }
    NSMutableURLRequest *request = [NSMutableURLRequest requestWithURL:url];
    request.HTTPMethod = @"POST";
    request.timeoutInterval = CICADA_ASR_REQUEST_TIMEOUT;
    [request setValue:asr_boundary_header() forHTTPHeaderField:@"Content-Type"];
    [request setValue:@"application/json" forHTTPHeaderField:@"Accept"];
    request.HTTPBody = body;

    const uint64_t started = asr_now_ms();
    NSURLSessionDataTask *task = [session dataTaskWithRequest:request
                                            completionHandler:^(NSData *data, NSURLResponse *response, NSError *error) {
        const uint64_t elapsed = asr_now_ms() - started;
        if (error != nil) {
            // A cancelled task is stop()'s doing, and its generation is already stale; formatting a
            // reason for it would only overwrite the error a real failure had just written.
            if (error.code == NSURLErrorCancelled) return;
            asr_finish(generation, NO, nil,
                       [NSString stringWithFormat:@"POST failed: %@", error.localizedDescription], elapsed);
            return;
        }
        NSInteger status = 0;
        if ([response isKindOfClass:NSHTTPURLResponse.class]) status = ((NSHTTPURLResponse *)response).statusCode;
        if (status != 200) {
            // The daemon answers a failed decode with 500 and {"error": "..."}. That string is the
            // reason worth showing, so it is preferred over the bare status code.
            NSString *detail = nil;
            if (asr_json_string(data, @"error", &detail) && detail.length > 0) {
                asr_finish(generation, NO, nil,
                           [NSString stringWithFormat:@"HTTP %ld: %@", (long)status, detail], elapsed);
            } else {
                asr_finish(generation, NO, nil,
                           [NSString stringWithFormat:@"HTTP %ld from the daemon", (long)status], elapsed);
            }
            return;
        }
        // 200 with {"text": ""} is a silent clip, not a failure, and `language` may be absent
        // entirely. Only a missing or non-string `text` is a malformed answer.
        NSString *text = nil;
        if (!asr_json_string(data, @"text", &text)) {
            asr_finish(generation, NO, nil, @"200 response had no text field", elapsed);
            return;
        }
        asr_finish(generation, YES, text, nil, elapsed);
    }];
    [task resume];
}

// GET /health and check that the body is this daemon's. Waiting here is the one synchronous wait in
// the file, and it is bounded: a refused connection returns at once, a wedged one costs 2 s.
static BOOL asr_probe(NSURLSession *session, NSURL *base, NSString **why) {
    NSURL *url = [NSURL URLWithString:[base.absoluteString stringByAppendingString:@"/health"]];
    if (url == nil) {
        *why = @"could not build the /health URL";
        return NO;
    }
    NSMutableURLRequest *request = [NSMutableURLRequest requestWithURL:url];
    request.HTTPMethod = @"GET";
    request.timeoutInterval = CICADA_ASR_PROBE_TIMEOUT;

    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    __block NSData *body = nil;
    __block NSInteger status = 0;
    __block NSError *failure = nil;
    [[session dataTaskWithRequest:request
               completionHandler:^(NSData *data, NSURLResponse *response, NSError *error) {
        body = data;
        failure = error;
        if ([response isKindOfClass:NSHTTPURLResponse.class]) status = ((NSHTTPURLResponse *)response).statusCode;
        dispatch_semaphore_signal(done);
    }] resume];

    if (dispatch_semaphore_wait(done, dispatch_time(DISPATCH_TIME_NOW,
                                                   (int64_t)(CICADA_ASR_PROBE_TIMEOUT * NSEC_PER_SEC))) != 0) {
        // The task is left to the caller, which invalidates the session and cancels it.
        *why = [NSString stringWithFormat:@"no answer from /health within %.0f s", CICADA_ASR_PROBE_TIMEOUT];
        return NO;
    }
    if (failure != nil) {
        *why = [NSString stringWithFormat:@"could not reach %@: %@", base.absoluteString,
                                          failure.localizedDescription];
        return NO;
    }
    if (status != 200) {
        *why = [NSString stringWithFormat:@"%@ answered /health with HTTP %ld", base.absoluteString, (long)status];
        return NO;
    }
    NSString *service = nil;
    if (!asr_json_string(body, @"service", &service)) {
        *why = [NSString stringWithFormat:@"%@ answered /health with something that is not a health report",
                                          base.absoluteString];
        return NO;
    }
    // A port can be held by anything. Another program's 200 is not a healthy daemon, and calling it
    // one would send every segment into a server that does not transcribe.
    if (![service isEqualToString:@"cicada-local-asr"]) {
        *why = [NSString stringWithFormat:@"%@ is not Cicada's ASR daemon (service is \"%@\")",
                                          base.absoluteString, service];
        return NO;
    }
    NSString *state = nil;
    if (asr_json_string(body, @"status", &state) && ![state isEqualToString:@"ok"]) {
        *why = [NSString stringWithFormat:@"the daemon reports status \"%@\"", state];
        return NO;
    }
    return YES;
}

// Cancels everything and forgets the session. Called by stop and by start (a second start is a
// restart), and safe when nothing is running: the nil checks make it a no-op then.
static void asr_teardown(void) {
    NSURLSession *session = nil;
    pthread_mutex_lock(&g_lock);
    session = g_session;
    g_session = nil;
    g_base = nil;
    g_generation += 1;
    g_in_flight = 0;
    [g_jobs removeAllObjects];
    [g_results removeAllObjects];
    pthread_mutex_unlock(&g_lock);
    if (session != nil) [session invalidateAndCancel];
}

CICADA_ASR_EXPORT int32_t cicada_asr_start(int32_t port) {
    @autoreleasepool {
        if (port <= 0 || port > 65535) {
            asr_error("invalid port");
            return -1;
        }
        asr_prepare_work_queue();
        asr_teardown();

        NSURLSessionConfiguration *configuration = [NSURLSessionConfiguration ephemeralSessionConfiguration];
        configuration.timeoutIntervalForRequest = CICADA_ASR_REQUEST_TIMEOUT;
        configuration.timeoutIntervalForResource = CICADA_ASR_RESOURCE_TIMEOUT;
        // One connection to the one daemon: the serialisation is the daemon's anyway, and this
        // keeps a retry from opening a second socket behind the in-flight check.
        configuration.HTTPMaximumConnectionsPerHost = 1;
        configuration.waitsForConnectivity = NO;
        NSURLSession *session = [NSURLSession sessionWithConfiguration:configuration];

        NSString *root = [NSString stringWithFormat:@"http://127.0.0.1:%d", (int)port];
        NSURL *base = [NSURL URLWithString:root];
        if (session == nil || base == nil) {
            [session invalidateAndCancel];
            asr_error("could not create the URL session");
            return -1;
        }
        NSString *why = nil;
        if (!asr_probe(session, base, &why)) {
            [session invalidateAndCancel];
            asr_error(why.UTF8String != NULL ? why.UTF8String : "the daemon did not answer /health");
            return -1;
        }

        pthread_mutex_lock(&g_lock);
        g_jobs = [NSMutableArray array];
        g_results = [NSMutableArray array];
        g_session = session;
        g_base = base;
        g_generation += 1;
        g_in_flight = 0;
        pthread_mutex_unlock(&g_lock);

        // A new session's totals start at zero; the ticket counter does not, so a ticket is never
        // reused across a restart and an old id cannot be mistaken for a new segment.
        atomic_store(&g_ok, 0);
        atomic_store(&g_fail, 0);
        atomic_store(&g_dropped, 0);
        atomic_store(&g_unpolled_failures, 0);
        atomic_store(&g_last_ms, 0);
        asr_error("");
        return 0;
    }
}

CICADA_ASR_EXPORT void cicada_asr_stop(void) {
    @autoreleasepool {
        pthread_mutex_lock(&g_lock);
        const int running = g_session != nil;
        pthread_mutex_unlock(&g_lock);
        // Already stopped, or never started: stopping twice is not an error, and the reason the
        // last session failed with is kept so the caller can still read it.
        if (!running) return;
        asr_teardown();
    }
}

CICADA_ASR_EXPORT uint64_t cicada_asr_submit(const float *samples, uint64_t n, double rate,
                                             const char *lang, uint64_t lang_len) {
    @autoreleasepool {
        if (samples == NULL || n == 0) {
            asr_error("no samples");
            return 0;
        }
        if (!isfinite(rate) || rate <= 0.0) {
            asr_error("invalid sample rate");
            return 0;
        }
        const double seconds = (double)n / rate;
        if (seconds > CICADA_ASR_MAX_SECONDS) {
            asr_error_format("segment is %.0f s; the limit is %.0f s", seconds, CICADA_ASR_MAX_SECONDS);
            return 0;
        }
        NSString *language = @"";
        if (lang != NULL && lang_len > 0) {
            NSString *decoded = [[NSString alloc] initWithBytes:lang length:(NSUInteger)lang_len
                                                       encoding:NSUTF8StringEncoding];
            if (decoded == nil) {
                asr_error("language is not valid UTF-8");
                return 0;
            }
            language = decoded;
        }

        // The caller's buffer is only valid during this call, so the samples are copied here; the
        // resample and the body happen on g_work. NSData of a float array keeps the bytes ARC-owned
        // and removes a malloc/free pair from every path out of this function.
        NSData *copy = [NSData dataWithBytes:samples length:(NSUInteger)(n * sizeof(float))];
        if (copy == nil) {
            asr_error("could not copy the samples");
            return 0;
        }
        CicadaASRJob *job = [[CicadaASRJob alloc] init];
        job.samples = copy;
        job.rate = rate;
        job.language = language;
        const uint64_t ticket = atomic_fetch_add_explicit(&g_next_ticket, 1, memory_order_relaxed) + 1;

        pthread_mutex_lock(&g_lock);
        if (g_session == nil || g_jobs == nil) {
            pthread_mutex_unlock(&g_lock);
            asr_error("not started");
            return 0;
        }
        // The oldest queued segment goes, not the in-flight one: that one is already on the wire
        // and dropping it would waste the model run it is about to cause. The newest audio is what
        // a live transcript needs, and the drop is counted rather than silent. The swap happens
        // under g_lock, so no pump can see a queue that briefly holds nine.
        uint64_t dropped = 0;
        if (g_in_flight + (uint64_t)g_jobs.count >= CICADA_ASR_QUEUE_CAP && g_jobs.count > 0) {
            [g_jobs removeObjectAtIndex:0];
            dropped = atomic_fetch_add_explicit(&g_dropped, 1, memory_order_relaxed) + 1;
            // A dropped segment produced no text and no request, so it is a failure like any other
            // and poll reports it as -1. ok + fail then equals everything ever submitted, which is
            // the identity the selftest line relies on. The count is not exported: it reaches a
            // reader through this error string, which the refusal path logs, so a separate accessor
            // would be a second name for a number nobody could read.
            atomic_fetch_add_explicit(&g_fail, 1, memory_order_relaxed);
            atomic_fetch_add_explicit(&g_unpolled_failures, 1, memory_order_relaxed);
        }
        [g_jobs addObject:job];
        pthread_mutex_unlock(&g_lock);
        if (dropped > 0) {
            asr_error_format("queue full: dropped the oldest segment (%llu dropped so far)",
                             (unsigned long long)dropped);
        }
        dispatch_async(g_work, ^{ asr_pump(); });
        return ticket;
    }
}

CICADA_ASR_EXPORT int32_t cicada_asr_poll(char *out_text, uint64_t cap) {
    @autoreleasepool {
        if (out_text == NULL) return -1;
        if (cap == 0) return 0;
        out_text[0] = '\0';
        NSString *text = nil;
        int failed = 0;
        pthread_mutex_lock(&g_lock);
        // Text first, then the failure: a failure is surfaced only when nothing finished before it
        // is left to report, which keeps the caller's order the order the segments were submitted
        // in. One failure, one -1, so a polling loop cannot spin on the same dead segment.
        if (g_results.count > 0) {
            text = g_results.firstObject;
            [g_results removeObjectAtIndex:0];
        } else if (atomic_load_explicit(&g_unpolled_failures, memory_order_relaxed) > 0) {
            atomic_fetch_sub_explicit(&g_unpolled_failures, 1, memory_order_relaxed);
            failed = 1;
        }
        pthread_mutex_unlock(&g_lock);
        if (failed) {
            // The reason stays readable until the next start: it is the explanation of this -1.
            return -1;
        }
        if (text == nil) return 0;
        // An empty segment (a silent clip) is still a completion: 1 is what tells the caller the
        // segment is done, and the empty string is what it hears. A text longer than cap-1 is
        // truncated on a character boundary and the return still says 1; the caller learns how much
        // fit from the byte count, so a truncated segment is detectable rather than silent. Size
        // `cap` for the longest sentence you expect: 4096 bytes holds about 1300 Chinese characters.
        asr_copy_text(text, out_text, cap);
        return 1;
    }
}

CICADA_ASR_EXPORT const char *cicada_asr_error(void) {
    // The ring slot is 4 deep and is written under g_error_lock; a reader that copied from it
    // unlocked could catch a half-written message. The copy goes into a thread-local buffer, so the
    // pointer is still valid until this thread's next call and never NULL.
    static _Thread_local char message[CICADA_ASR_ERROR_CAP];
    pthread_mutex_lock(&g_error_lock);
    const uint32_t slot = atomic_load_explicit(&g_error_slot, memory_order_acquire);
    memcpy(message, g_errors[slot], CICADA_ASR_ERROR_CAP);
    pthread_mutex_unlock(&g_error_lock);
    message[CICADA_ASR_ERROR_CAP - 1] = '\0';
    return message;
}

CICADA_ASR_EXPORT uint64_t cicada_asr_pending(void) {
    pthread_mutex_lock(&g_lock);
    const uint64_t pending = (uint64_t)g_jobs.count + (g_in_flight ? 1u : 0u);
    pthread_mutex_unlock(&g_lock);
    return pending;
}

CICADA_ASR_EXPORT uint64_t cicada_asr_last_ms(void) { return atomic_load(&g_last_ms); }

CICADA_ASR_EXPORT uint64_t cicada_asr_ok_count(void) { return atomic_load(&g_ok); }

CICADA_ASR_EXPORT uint64_t cicada_asr_fail_count(void) { return atomic_load(&g_fail); }

// POST or DELETE /owner?pid=<pid>: the daemon's owner list is what keeps its watchdog alive for a
// running app and what lets it exit once the app is gone. A daemon whose owner list was never
// populated has its watchdog disabled forever (asr_service/owners.py: `_had_owner` stays false), so
// a client that starts the daemon and never claims it leaves a process holding the port and the
// model for good. Claiming is therefore the app's job, and this is the only place it can be done.
//
// claim is a bounded wait on the start path; release is fire and forget on the quit path.
//
// `claim` runs while the app is starting, before it can do anything useful, so a 2 s bound on a
// wedged daemon is the right price, and its return has to be the daemon's answer: a claim that did
// not land is exactly the state that leaves an orphan process holding the port and the model.
//
// `release` runs on the quit path. Waiting there would freeze the menu-bar app for up to 2 s as it
// closes, and the answer is not needed: the daemon's own watchdog notices the owner pid is gone
// within 2 s and exits on its own (owners.py `_watch`), so a lost DELETE costs nothing but a
// two-second delay in the daemon's exit, while a blocked quit costs the user a frozen app.
static int32_t asr_owner(int32_t port, uint64_t pid, BOOL add) {
    if (port <= 0 || port > 65535) {
        asr_error("invalid port");
        return -1;
    }
    if (pid == 0) {
        asr_error("invalid pid");
        return -1;
    }
    NSString *root = [NSString stringWithFormat:@"http://127.0.0.1:%d/owner?pid=%llu", (int)port,
                                                (unsigned long long)pid];
    NSURL *url = [NSURL URLWithString:root];
    if (url == nil) {
        asr_error("could not build the /owner URL");
        return -1;
    }
    NSMutableURLRequest *request = [NSMutableURLRequest requestWithURL:url];
    request.HTTPMethod = add ? @"POST" : @"DELETE";
    request.timeoutInterval = CICADA_ASR_OWNER_TIMEOUT;

    // Its own ephemeral session, not g_session: this has to work before start and after stop, and
    // must not touch the transcription session's generation or in-flight bookkeeping.
    NSURLSessionConfiguration *configuration = [NSURLSessionConfiguration ephemeralSessionConfiguration];
    configuration.timeoutIntervalForRequest = CICADA_ASR_OWNER_TIMEOUT;
    configuration.timeoutIntervalForResource = CICADA_ASR_OWNER_TIMEOUT;
    configuration.waitsForConnectivity = NO;
    NSURLSession *session = [NSURLSession sessionWithConfiguration:configuration];
    if (session == nil) {
        asr_error("could not create a session for /owner");
        return -1;
    }

    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    __block NSData *body = nil;
    __block NSInteger status = 0;
    __block NSError *failure = nil;
    [[session dataTaskWithRequest:request
               completionHandler:^(NSData *data, NSURLResponse *response, NSError *error) {
        body = data;
        failure = error;
        if ([response isKindOfClass:NSHTTPURLResponse.class]) status = ((NSHTTPURLResponse *)response).statusCode;
        dispatch_semaphore_signal(done);
    }] resume];

    int32_t result = -1;
    if (dispatch_semaphore_wait(done, dispatch_time(DISPATCH_TIME_NOW,
                                                   (int64_t)(CICADA_ASR_OWNER_TIMEOUT * NSEC_PER_SEC))) != 0) {
        asr_error_format("%s /owner did not answer within %.0f s", add ? "POST" : "DELETE",
                         CICADA_ASR_OWNER_TIMEOUT);
    } else if (failure != nil) {
        asr_error_format("could not reach %s /owner on port %d: %s", add ? "POST" : "DELETE", (int)port,
                         failure.localizedDescription.UTF8String != NULL
                             ? failure.localizedDescription.UTF8String
                             : "no reason reported");
    } else if (status < 200 || status > 299) {
        // Never swallowed: a failed claim is exactly the state that leaves an orphan daemon behind,
        // so the app has to be able to see it and say so.
        NSString *detail = nil;
        NSString *message = nil;
        if (asr_json_string(body, @"detail", &detail) && detail.length > 0) {
            // %@ is not a printf conversion; the detail is flattened to UTF-8 and passed as %s.
            message = [NSString stringWithFormat:@"%@ /owner answered HTTP %ld: %@",
                                                 add ? @"POST" : @"DELETE", (long)status, detail];
        } else {
            message = [NSString stringWithFormat:@"%@ /owner answered HTTP %ld",
                                                 add ? @"POST" : @"DELETE", (long)status];
        }
        asr_error(message.UTF8String);
    } else {
        asr_error("");
        result = 0;
    }
    [session invalidateAndCancel];
    return result;
}

CICADA_ASR_EXPORT int32_t cicada_asr_claim(int32_t port, uint64_t pid) { return asr_owner(port, pid, YES); }

// 0 means the DELETE was queued, not that the daemon confirmed it: see the comment on asr_owner.
// A non-zero return is an argument the request could not even be formed with (bad port or pid),
// which is a caller bug worth reporting; a failure that only shows up on the wire is dropped
// because nothing can act on it during a quit.
CICADA_ASR_EXPORT int32_t cicada_asr_release(int32_t port, uint64_t pid) {
    if (port <= 0 || port > 65535) {
        asr_error("invalid port");
        return -1;
    }
    if (pid == 0) {
        asr_error("invalid pid");
        return -1;
    }
    asr_prepare_work_queue();
    // A process that is already quitting can exit before a queued block runs, and then the DELETE
    // is never sent at all. Holding a short work item keeps the process alive for at most the owner
    // timeout while the request goes out; it is not a wait on the daemon's answer.
    dispatch_semaphore_t sent = dispatch_semaphore_create(0);
    dispatch_async(g_work, ^{
        @autoreleasepool {
            // The result is deliberately discarded: the daemon's watchdog is the shutdown authority
            // and does the exiting, so a lost DELETE only delays the exit by the watchdog's 2 s.
            (void)asr_owner(port, pid, NO);
            dispatch_semaphore_signal(sent);
        }
    });
    dispatch_semaphore_wait(sent, dispatch_time(DISPATCH_TIME_NOW,
                                                (int64_t)(CICADA_ASR_OWNER_TIMEOUT * NSEC_PER_SEC)));
    return 0;
}
