// ============================================================================
// BASS_HRTF Addon v6.0 - Studio Warmth, Zero-Click & Master Lookahead Edition
// Zero-<windows.h> Cross-Platform HRTF & SteamAudio FX Engine
// Hỗ trợ: Windows (x86/x64/ARM64), Linux, Android, macOS, iOS
// ============================================================================
// Nâng cấp toàn diện v6.0 (Khắc phục triệt để lách cách & phục hồi độ ấm phòng thu):
// 1. ZERO-CLICK DSP & SEAMLESS STREAM SYNC:
//    - Fix lỗi zero-cut EOF ở chunk lẻ cuối file trong HRTF_DSPProc (zero-pad
//      frame cuối cho cả Mono và Stereo thay vì khởi tạo FIFO rỗng chèn 0.0).
//    - Seqlock lock-free đồng bộ trọn bộ tọa độ 3D + Audio-Thread Direction
//      Slerp/Nlerp & SpatialBlend smoothing; giữ nguyên mode interpolation.
//    - Per-Sample-Rate IPLHRTF Cache (44.1k/48k/32k khớp đúng HRIR gốc).
//    - Fade-out 1 frame mượt khi volume về 0 thay vì cắt ngang.
// 2. PHỤC HỒI ĐỘ ẤM TỰ NHIÊN & SỬA SUB-BASS KEMAR:
//    - Phase-Coherent Sub-Bass (<160Hz) M/S ILD Fix (sửa lỗi KEMAR đảo ngược
//      trầm sang tai xa, không gây lệch pha hay hụt bass).
//    - Cascaded Biquad Warmth + Near-Field Proximity + De-Harsh (CS2-style
//      Tone Profiles: Warm / Natural / Crisp / Raw).
// 3. MASTER LOOKAHEAD TRUE-PEAK LIMITER:
//    - BASS_HRTF_AttachMasterLimiter (3ms lookahead, soft-knee 0.72C..1.28C,
//      zero overshoot <= ceiling) chặn tuyệt đối hard-clip ra WASAPI.
// ============================================================================

#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <math.h>

#ifdef __cplusplus
extern "C" {
#endif

// ============================================================================
// CẤU HÌNH ĐA NỀN TẢNG & ATOMIC PRIMITIVES (ZERO <windows.h>)
// ============================================================================
typedef uint32_t DWORD;
typedef uint64_t QWORD;
typedef int32_t  BOOL;

#ifndef TRUE
    #define TRUE  1
    #define FALSE 0
#endif

#if defined(_WIN32) || defined(_WIN64) || defined(__CYGWIN__)
    #define EXPORT __declspec(dllexport)
    #define B_CALLBACK __stdcall
    #define P_CALL __stdcall

    __declspec(dllimport) void* __stdcall LoadLibraryA(const char* lpLibFileName);
    __declspec(dllimport) void* __stdcall GetProcAddress(void* hModule, const char* lpProcName);

    #define LOAD_LIB(name) LoadLibraryA(name)
    #define GET_SYM(lib, sym) ((void*)GetProcAddress((void*)(lib), (sym)))
    #define BASS_LIB_NAME   "bass.dll"
    #define PHONON_LIB_NAME "phonon.dll"

    #if defined(_MSC_VER) && !defined(__clang__)
        #include <intrin.h>
        #define ATOMIC_INC(ptr)                  _InterlockedIncrement((volatile long*)(ptr))
        #define ATOMIC_DEC(ptr)                  _InterlockedDecrement((volatile long*)(ptr))
        #define ATOMIC_XCHG_LONG(ptr, val)       _InterlockedExchange((volatile long*)(ptr), (long)(val))
        #define ATOMIC_OR_LONG(ptr, mask)        _InterlockedOr((volatile long*)(ptr), (long)(mask))
        #define ATOMIC_CAS_LONG(dest, exch, cmp) (_InterlockedCompareExchange((volatile long*)(dest), (long)(exch), (long)(cmp)) == (long)(cmp))
        #define ATOMIC_CAS_PTR(dest, exch, comp) (_InterlockedCompareExchangePointer((void* volatile*)(dest), (void*)(exch), (void*)(comp)) == (void*)(comp))
        #define ATOMIC_XCHG_PTR(dest, val)       _InterlockedExchangePointer((void* volatile*)(dest), (void*)(val))
        #define MEMORY_BARRIER()                 _ReadWriteBarrier()
        #if defined(_M_IX86) || defined(_M_X64)
            #define CPU_PAUSE()                  _mm_pause()
        #else
            #define CPU_PAUSE()                  ((void)0)
        #endif
    #else
        #define ATOMIC_INC(ptr)                  __atomic_add_fetch((ptr), 1, __ATOMIC_SEQ_CST)
        #define ATOMIC_DEC(ptr)                  __atomic_sub_fetch((ptr), 1, __ATOMIC_SEQ_CST)
        #define ATOMIC_XCHG_LONG(ptr, val)       __atomic_exchange_n((ptr), (long)(val), __ATOMIC_SEQ_CST)
        #define ATOMIC_OR_LONG(ptr, mask)        __atomic_fetch_or((ptr), (long)(mask), __ATOMIC_SEQ_CST)
        #define ATOMIC_CAS_LONG(dest, exch, cmp) __sync_bool_compare_and_swap((dest), (long)(cmp), (long)(exch))
        #define ATOMIC_CAS_PTR(dest, exch, comp) __sync_bool_compare_and_swap((dest), (comp), (exch))
        #define ATOMIC_XCHG_PTR(dest, val)       __atomic_exchange_n((dest), (val), __ATOMIC_SEQ_CST)
        #define MEMORY_BARRIER()                 __atomic_thread_fence(__ATOMIC_SEQ_CST)
        #if defined(__i386__) || defined(__x86_64__)
            #define CPU_PAUSE()                  __builtin_ia32_pause()
        #else
            #define CPU_PAUSE()                  ((void)0)
        #endif
    #endif
#else
    #define EXPORT __attribute__((visibility("default")))
    #define B_CALLBACK
    #define P_CALL

    extern void* dlopen(const char* filename, int flag);
    extern void* dlsym(void* handle, const char* symbol);

    #if defined(__APPLE__)
        #define HRTF_RTLD_NOW    0x2
        #define HRTF_RTLD_GLOBAL 0x8
        #define HRTF_RTLD_DEFAULT ((void*)-2)
        #if defined(IS_IOS_PLATFORM) || defined(__ENVIRONMENT_IPHONE_OS_VERSION_MIN_REQUIRED__) || (defined(TARGET_OS_IPHONE) && TARGET_OS_IPHONE) || (defined(TARGET_OS_SIMULATOR) && TARGET_OS_SIMULATOR)
            #ifndef IS_IOS_PLATFORM
                #define IS_IOS_PLATFORM 1
            #endif
            #define BASS_LIB_NAME   "@rpath/bass.framework/bass"
            #define PHONON_LIB_NAME "@rpath/phonon.framework/phonon"
            #define BASS_LIB_ALT    "libbass.dylib"
            #define PHONON_LIB_ALT  "libphonon.dylib"
        #else
            #define BASS_LIB_NAME   "libbass.dylib"
            #define PHONON_LIB_NAME "libphonon.dylib"
        #endif
    #elif defined(__ANDROID__) && !defined(__LP64__)
        #define HRTF_RTLD_NOW     0x00000
        #define HRTF_RTLD_GLOBAL  0x00002
        #define HRTF_RTLD_DEFAULT ((void*)0xffffffff)
        #define BASS_LIB_NAME     "libbass.so"
        #define PHONON_LIB_NAME   "libphonon.so"
    #else
        #define HRTF_RTLD_NOW     0x00002
        #define HRTF_RTLD_GLOBAL  0x00100
        #define HRTF_RTLD_DEFAULT ((void*)0)
        #define BASS_LIB_NAME     "libbass.so"
        #define PHONON_LIB_NAME   "libphonon.so"
    #endif

    #define LOAD_LIB(name) dlopen((name), HRTF_RTLD_NOW | HRTF_RTLD_GLOBAL)
    #define GET_SYM(lib, sym) dlsym((lib), (sym))

    #define ATOMIC_INC(ptr)                  __atomic_add_fetch((ptr), 1, __ATOMIC_SEQ_CST)
    #define ATOMIC_DEC(ptr)                  __atomic_sub_fetch((ptr), 1, __ATOMIC_SEQ_CST)
    #define ATOMIC_XCHG_LONG(ptr, val)       __atomic_exchange_n((ptr), (long)(val), __ATOMIC_SEQ_CST)
    #define ATOMIC_OR_LONG(ptr, mask)        __atomic_fetch_or((ptr), (long)(mask), __ATOMIC_SEQ_CST)
    #define ATOMIC_CAS_LONG(dest, exch, cmp) __sync_bool_compare_and_swap((dest), (long)(cmp), (long)(exch))
    #define ATOMIC_CAS_PTR(dest, exch, comp) __sync_bool_compare_and_swap((dest), (comp), (exch))
    #define ATOMIC_XCHG_PTR(dest, val)       __atomic_exchange_n((dest), (val), __ATOMIC_SEQ_CST)
    #define MEMORY_BARRIER()                 __atomic_thread_fence(__ATOMIC_SEQ_CST)
    #if defined(__i386__) || defined(__x86_64__)
        #define CPU_PAUSE()                  __builtin_ia32_pause()
    #else
        #define CPU_PAUSE()                  ((void)0)
    #endif
#endif

typedef DWORD HSTREAM;
typedef DWORD HSYNC;
typedef DWORD HDSP;
typedef DWORD HSAMPLE;
typedef DWORD HCHANNEL;

// Chuẩn hằng số BASS 2.4
#define BASS_SAMPLE_LOOP        4
#define BASS_SAMPLE_FLOAT       0x100
#define BASS_STREAM_AUTOFREE    0x40000
#define BASS_STREAM_DECODE      0x200000
#define BASS_STREAMPROC_END     0x80000000
#define BASS_SYNC_END           2
#define BASS_SYNC_FREE          8
#define BASS_SYNC_SETPOS        11
#define BASS_CONFIG_FLOATDSP    9
#define BASS_ATTRIB_VOL         2
#define BASS_ATTRIB_GRANULE     14
#define BASS_DATA_AVAILABLE     0
#define BASS_DATA_FLOAT         0x40000000
#define BASS_ACTIVE_STOPPED     0
#define BASS_ACTIVE_PLAYING     1
#define BASS_ACTIVE_STALLED     2
#define BASS_ACTIVE_PAUSED      3
#define BASS_CTYPE_SAMPLE       1
#define BASS_CTYPE_RECORD       2
#define BASS_CTYPE_STREAM       0x10000
#define BASS_CTYPE_MUSIC_MOD    0x20000
#define BASS_SAMCHAN_NEW        1
#define BASS_SAMCHAN_STREAM     2

typedef struct {
    DWORD freq;
    DWORD chans;
    DWORD flags;
    DWORD ctype;
    DWORD origres;
    DWORD plugin;
    DWORD sample;
    const char *filename;
} BASS_CHANNELINFO;

typedef struct {
    DWORD freq;
    float volume;
    float pan;
    DWORD flags;
    DWORD length;
    DWORD max;
    DWORD origres;
    DWORD chans;
    DWORD mingap;
    DWORD mode3d;
    float mindist;
    float maxdist;
    DWORD iangle;
    DWORD oangle;
    float outvol;
    DWORD vam;
    DWORD priority;
} BASS_SAMPLE_INFO;

typedef DWORD (B_CALLBACK *STREAMPROC)(HSTREAM handle, void *buffer, DWORD length, void *user);
typedef void  (B_CALLBACK *DSPPROC)(HDSP handle, DWORD channel, void *buffer, DWORD length, void *user);
typedef void  (B_CALLBACK *SYNCPROC)(HSYNC handle, DWORD channel, DWORD data, void *user);

static BOOL     (B_CALLBACK *fn_BASS_SetConfig)(DWORD option, DWORD value) = NULL;
static int      (B_CALLBACK *fn_BASS_ErrorGetCode)(void) = NULL;
static BOOL     (B_CALLBACK *fn_BASS_ChannelGetInfo)(DWORD handle, BASS_CHANNELINFO *info) = NULL;
static DWORD    (B_CALLBACK *fn_BASS_ChannelIsActive)(DWORD handle) = NULL;
static DWORD    (B_CALLBACK *fn_BASS_ChannelFlags)(DWORD handle, DWORD flags, DWORD mask) = NULL;
static HSTREAM  (B_CALLBACK *fn_BASS_StreamCreate)(DWORD freq, DWORD chans, DWORD flags, STREAMPROC proc, void *user) = NULL;
static BOOL     (B_CALLBACK *fn_BASS_StreamFree)(HSTREAM handle) = NULL;
static DWORD    (B_CALLBACK *fn_BASS_StreamPutData)(HSTREAM handle, const void *buffer, DWORD length) = NULL;
static DWORD    (B_CALLBACK *fn_BASS_ChannelGetData)(DWORD handle, void *buffer, DWORD length) = NULL;
static HSYNC    (B_CALLBACK *fn_BASS_ChannelSetSync)(DWORD handle, DWORD type, QWORD param, SYNCPROC proc, void *user) = NULL;
static BOOL     (B_CALLBACK *fn_BASS_ChannelRemoveSync)(DWORD handle, HSYNC sync) = NULL;
static HDSP     (B_CALLBACK *fn_BASS_ChannelSetDSP)(DWORD handle, DSPPROC proc, void *user, int priority) = NULL;
static BOOL     (B_CALLBACK *fn_BASS_ChannelRemoveDSP)(DWORD handle, HDSP dsp) = NULL;
static BOOL     (B_CALLBACK *fn_BASS_ChannelSetAttribute)(DWORD handle, DWORD attrib, float value) = NULL;
static BOOL     (B_CALLBACK *fn_BASS_ChannelGetAttribute)(DWORD handle, DWORD attrib, float *value) = NULL;
static BOOL     (B_CALLBACK *fn_BASS_SampleGetInfo)(HSAMPLE handle, BASS_SAMPLE_INFO *info) = NULL;
static HCHANNEL (B_CALLBACK *fn_BASS_SampleGetChannel)(HSAMPLE handle, DWORD flags) = NULL;

// ============================================================================
// STEAMAUDIO (PHONON) DEFINITIONS & TYPES
// ============================================================================
#define DEFAULT_STEAMAUDIO_VERSION 0x00040500
#define DEFAULT_HRTF_FRAME_SIZE    512
#define MIN_HRTF_FRAME_SIZE        64
#define MAX_HRTF_FRAME_SIZE        2048
#define MAX_AMBI_CHANNELS          16
#define MAX_SURROUND_CHANNELS      8

#define IPL_STATUS_SUCCESS 0
#define IPL_FALSE 0
#define IPL_TRUE  1

#define IPL_DIRECTEFFECTFLAGS_APPLYDISTANCEATTENUATION (1 << 0)
#define IPL_DIRECTEFFECTFLAGS_APPLYAIRABSORPTION       (1 << 1)
#define IPL_DIRECTEFFECTFLAGS_APPLYDIRECTIVITY         (1 << 2)
#define IPL_DIRECTEFFECTFLAGS_APPLYOCCLUSION           (1 << 3)
#define IPL_DIRECTEFFECTFLAGS_APPLYTRANSMISSION        (1 << 4)
#define IPL_TRANSMISSIONTYPE_FREQINDEPENDENT           0
#define IPL_TRANSMISSIONTYPE_FREQDEPENDENT             1

#define IPL_REFLECTIONEFFECTTYPE_CONVOLUTION           0
#define IPL_REFLECTIONEFFECTTYPE_PARAMETRIC            1
#define IPL_REFLECTIONEFFECTTYPE_HYBRID                2
#define IPL_REFLECTIONEFFECTTYPE_TAN                   3

#define IPL_SPEAKERLAYOUTTYPE_MONO                     0
#define IPL_SPEAKERLAYOUTTYPE_STEREO                   1
#define IPL_SPEAKERLAYOUTTYPE_QUADRAPHONIC             2
#define IPL_SPEAKERLAYOUTTYPE_SURROUND_5_1             3
#define IPL_SPEAKERLAYOUTTYPE_SURROUND_7_1             4
#define IPL_SPEAKERLAYOUTTYPE_CUSTOM                   5

#define BASS_HRTF_MODE_BINAURAL                        0
#define BASS_HRTF_MODE_PANNING                         1
#define BASS_HRTF_MODE_AMBISONICS                      2
#define BASS_HRTF_MODE_VIRTUAL_SURROUND                3

#define BASS_HRTF_SLIDE_ONCE                           0
#define BASS_HRTF_SLIDE_LOOP                           1
#define BASS_HRTF_SLIDE_PINGPONG                       2

#define BASS_HRTF_FX_DIRECT                            1
#define BASS_HRTF_FX_REFLECTION                        2
#define BASS_HRTF_FX_PATHING                           3
#define BASS_HRTF_FX_VIRTUAL_SURROUND                  4
#define BASS_HRTF_FX_AMBISONICS                        5
#define BASS_HRTF_FX_PANNING                           6

#define BASS_HRTF_PARAM_OCCLUSION                      1
#define BASS_HRTF_PARAM_SPATIAL_BLEND                  2
#define BASS_HRTF_PARAM_GAIN                           3
#define BASS_HRTF_PARAM_AIR_ABSORPTION                 4
#define BASS_HRTF_PARAM_DIRECTIVITY                    5
#define BASS_HRTF_PARAM_DIRECTIVITY_WEIGHT             6
#define BASS_HRTF_PARAM_DIRECTIVITY_POWER              7
#define BASS_HRTF_PARAM_SOURCE_RADIUS                  8
#define BASS_HRTF_PARAM_TRANS_LOW                      9
#define BASS_HRTF_PARAM_TRANS_MID                      10
#define BASS_HRTF_PARAM_TRANS_HIGH                     11
#define BASS_HRTF_PARAM_REVERB_LOW                     12
#define BASS_HRTF_PARAM_REVERB_MID                     13
#define BASS_HRTF_PARAM_REVERB_HIGH                    14
#define BASS_HRTF_PARAM_REVERB_EQ_LOW                  15
#define BASS_HRTF_PARAM_REVERB_EQ_MID                  16
#define BASS_HRTF_PARAM_REVERB_EQ_HIGH                 17
#define BASS_HRTF_PARAM_REVERB_DELAY_MS                18
#define BASS_HRTF_PARAM_REVERB_WET                     19
#define BASS_HRTF_PARAM_PATH_EQ_LOW                    20
#define BASS_HRTF_PARAM_PATH_EQ_MID                    21
#define BASS_HRTF_PARAM_PATH_EQ_HIGH                   22
#define BASS_HRTF_PARAM_PATH_WET                       23
#define BASS_HRTF_PARAM_AMBI_ORDER                     24
#define BASS_HRTF_PARAM_SURROUND_LAYOUT                25
#define BASS_HRTF_PARAM_INTERPOLATION                  26
#define BASS_HRTF_PARAM_LOW_LATENCY_FLUSH              27

// CS2-style Tone Profiles cho HRTF (Mac dinh: WARM)
#define BASS_HRTF_TONE_WARM                            0
#define BASS_HRTF_TONE_NATURAL                         1
#define BASS_HRTF_TONE_CRISP                           2
#define BASS_HRTF_TONE_RAW                             3

// Bitmask hoan lenh Reset ve dung Audio Thread (100% tranh xung dot phonon.dll)
#define RESET_BIT_DIRECT       (1 << 0)
#define RESET_BIT_REFLECTION   (1 << 1)
#define RESET_BIT_PATH         (1 << 2)
#define RESET_BIT_SURROUND     (1 << 3)
#define RESET_BIT_AMBISONICS   (1 << 4)
#define RESET_BIT_PANNING      (1 << 5)
#define RESET_BIT_BINAURAL     (1 << 6)
#define RESET_BIT_FIFO         (1 << 7)
#define RESET_MASK_ALL_FX      (RESET_BIT_DIRECT | RESET_BIT_REFLECTION | RESET_BIT_PATH | RESET_BIT_SURROUND | RESET_BIT_AMBISONICS | RESET_BIT_PANNING | RESET_BIT_BINAURAL)
#define RESET_MASK_FULL        (RESET_MASK_ALL_FX | RESET_BIT_FIFO)

typedef void* IPLContext;
typedef void* IPLHRTF;
typedef void* IPLBinauralEffect;
typedef void* IPLDirectEffect;
typedef void* IPLReflectionEffect;
typedef void* IPLPathEffect;
typedef void* IPLVirtualSurroundEffect;
typedef void* IPLPanningEffect;
typedef void* IPLAmbisonicsEncodeEffect;
typedef void* IPLAmbisonicsRotationEffect;
typedef void* IPLAmbisonicsBinauralEffect;
typedef void* IPLAmbisonicsPanningEffect;
typedef void* IPLAmbisonicsDecodeEffect;
typedef int32_t IPLerror;

typedef struct { float x, y, z; } IPLVector3;

typedef struct {
    IPLVector3 right;
    IPLVector3 up;
    IPLVector3 ahead;
    IPLVector3 origin;
} IPLCoordinateSpace3;

typedef struct {
    uint32_t version;
    void* logCallback;
    void* allocateCallback;
    void* freeCallback;
    int32_t simdLevel;
    uint32_t flags;
} IPLContextSettings;

typedef struct {
    int32_t samplingRate;
    int32_t frameSize;
} IPLAudioSettings;

typedef struct {
    int32_t type;
    const char* sofaFileName;
    const uint8_t* sofaData;
    int32_t sofaDataSize;
    float volume;
    int32_t normType;
} IPLHRTFSettings;

typedef struct {
    int32_t type;
    int32_t numSpeakers;
    IPLVector3* speakers;
} IPLSpeakerLayout;

typedef struct { IPLHRTF hrtf; } IPLBinauralEffectSettings;
typedef struct { int32_t numChannels; } IPLDirectEffectSettings;

typedef struct {
    IPLVector3 direction;
    int32_t interpolation;
    float spatialBlend;
    IPLHRTF hrtf;
    float* peakDelays;
} IPLBinauralEffectParams;

typedef struct {
    int32_t flags;
    int32_t transmissionType;
    float distanceAttenuation;
    float airAbsorption[3];
    float directivity;
    float occlusion;
    float transmission[3];
} IPLDirectEffectParams;

typedef struct {
    int32_t type;
    int32_t irSize;
    int32_t numChannels;
} IPLReflectionEffectSettings;

typedef struct {
    int32_t type;
    void* ir;
    float reverbTimes[3];
    float eq[3];
    int32_t delay;
    int32_t irSize;
    int32_t numChannels;
    void* tanDevice;
    int32_t tanSlot;
} IPLReflectionEffectParams;

typedef struct {
    int32_t maxOrder;
    int32_t spatialize;
    IPLSpeakerLayout speakerLayout;
    IPLHRTF hrtf;
} IPLPathEffectSettings;

typedef struct {
    float eqCoeffs[3];
    float* shCoeffs;
    int32_t order;
    int32_t binaural;
    IPLHRTF hrtf;
    IPLCoordinateSpace3 listener;
} IPLPathEffectParams;

typedef struct {
    IPLSpeakerLayout speakerLayout;
    IPLHRTF hrtf;
} IPLVirtualSurroundEffectSettings;

typedef struct {
    IPLHRTF hrtf;
} IPLVirtualSurroundEffectParams;

typedef struct {
    IPLSpeakerLayout speakerLayout;
} IPLPanningEffectSettings;

typedef struct {
    IPLVector3 direction;
} IPLPanningEffectParams;

typedef struct { int32_t maxOrder; } IPLAmbisonicsEncodeEffectSettings;
typedef struct {
    IPLVector3 direction;
    int32_t order;
} IPLAmbisonicsEncodeEffectParams;

typedef struct { int32_t maxOrder; } IPLAmbisonicsRotationEffectSettings;
typedef struct {
    IPLCoordinateSpace3 orientation;
    int32_t order;
} IPLAmbisonicsRotationEffectParams;

typedef struct {
    IPLHRTF hrtf;
    int32_t maxOrder;
} IPLAmbisonicsBinauralEffectSettings;

typedef struct {
    IPLHRTF hrtf;
    int32_t order;
} IPLAmbisonicsBinauralEffectParams;

typedef struct {
    int32_t type;
    float minDistance;
    void* callback;
    void* userData;
    int32_t dirty;
} IPLDistanceAttenuationModel;

typedef struct {
    int32_t type;
    float coefficients[3];
    void* callback;
    void* userData;
    int32_t dirty;
} IPLAirAbsorptionModel;

typedef struct {
    float dipoleWeight;
    float dipolePower;
    void* callback;
    void* userData;
} IPLDirectivity;

typedef struct {
    int32_t numChannels;
    int32_t numSamples;
    float** data;
} IPLAudioBuffer;

typedef struct {
    float absorption[3];
    float scattering;
    float transmission[3];
} IPLMaterial;

// Con trỏ hàm SteamAudio cốt lõi
static IPLerror (P_CALL *fn_iplContextCreate)(IPLContextSettings*, IPLContext*) = NULL;
static void     (P_CALL *fn_iplContextRelease)(IPLContext*) = NULL;
static IPLerror (P_CALL *fn_iplHRTFCreate)(IPLContext, IPLAudioSettings*, IPLHRTFSettings*, IPLHRTF*) = NULL;
static void     (P_CALL *fn_iplHRTFRelease)(IPLHRTF*) = NULL;

static IPLerror (P_CALL *fn_iplBinauralEffectCreate)(IPLContext, IPLAudioSettings*, IPLBinauralEffectSettings*, IPLBinauralEffect*) = NULL;
static void     (P_CALL *fn_iplBinauralEffectRelease)(IPLBinauralEffect*) = NULL;
static void     (P_CALL *fn_iplBinauralEffectReset)(IPLBinauralEffect) = NULL;
static int32_t  (P_CALL *fn_iplBinauralEffectApply)(IPLBinauralEffect, IPLBinauralEffectParams*, IPLAudioBuffer*, IPLAudioBuffer*) = NULL;

static IPLerror (P_CALL *fn_iplDirectEffectCreate)(IPLContext, IPLAudioSettings*, IPLDirectEffectSettings*, IPLDirectEffect*) = NULL;
static void     (P_CALL *fn_iplDirectEffectRelease)(IPLDirectEffect*) = NULL;
static void     (P_CALL *fn_iplDirectEffectReset)(IPLDirectEffect) = NULL;
static int32_t  (P_CALL *fn_iplDirectEffectApply)(IPLDirectEffect, IPLDirectEffectParams*, IPLAudioBuffer*, IPLAudioBuffer*) = NULL;

static IPLerror (P_CALL *fn_iplReflectionEffectCreate)(IPLContext, IPLAudioSettings*, IPLReflectionEffectSettings*, IPLReflectionEffect*) = NULL;
static void     (P_CALL *fn_iplReflectionEffectRelease)(IPLReflectionEffect*) = NULL;
static void     (P_CALL *fn_iplReflectionEffectReset)(IPLReflectionEffect) = NULL;
static int32_t  (P_CALL *fn_iplReflectionEffectApply)(IPLReflectionEffect, IPLReflectionEffectParams*, IPLAudioBuffer*, IPLAudioBuffer*, void*) = NULL;

static IPLerror (P_CALL *fn_iplPathEffectCreate)(IPLContext, IPLAudioSettings*, IPLPathEffectSettings*, IPLPathEffect*) = NULL;
static void     (P_CALL *fn_iplPathEffectRelease)(IPLPathEffect*) = NULL;
static void     (P_CALL *fn_iplPathEffectReset)(IPLPathEffect) = NULL;
static int32_t  (P_CALL *fn_iplPathEffectApply)(IPLPathEffect, IPLPathEffectParams*, IPLAudioBuffer*, IPLAudioBuffer*) = NULL;

static IPLerror (P_CALL *fn_iplVirtualSurroundEffectCreate)(IPLContext, IPLAudioSettings*, IPLVirtualSurroundEffectSettings*, IPLVirtualSurroundEffect*) = NULL;
static void     (P_CALL *fn_iplVirtualSurroundEffectRelease)(IPLVirtualSurroundEffect*) = NULL;
static void     (P_CALL *fn_iplVirtualSurroundEffectReset)(IPLVirtualSurroundEffect) = NULL;
static int32_t  (P_CALL *fn_iplVirtualSurroundEffectApply)(IPLVirtualSurroundEffect, IPLVirtualSurroundEffectParams*, IPLAudioBuffer*, IPLAudioBuffer*) = NULL;

static IPLerror (P_CALL *fn_iplPanningEffectCreate)(IPLContext, IPLAudioSettings*, IPLPanningEffectSettings*, IPLPanningEffect*) = NULL;
static void     (P_CALL *fn_iplPanningEffectRelease)(IPLPanningEffect*) = NULL;
static void     (P_CALL *fn_iplPanningEffectReset)(IPLPanningEffect) = NULL;
static int32_t  (P_CALL *fn_iplPanningEffectApply)(IPLPanningEffect, IPLPanningEffectParams*, IPLAudioBuffer*, IPLAudioBuffer*) = NULL;

static IPLerror (P_CALL *fn_iplAmbisonicsEncodeEffectCreate)(IPLContext, IPLAudioSettings*, IPLAmbisonicsEncodeEffectSettings*, IPLAmbisonicsEncodeEffect*) = NULL;
static void     (P_CALL *fn_iplAmbisonicsEncodeEffectRelease)(IPLAmbisonicsEncodeEffect*) = NULL;
static void     (P_CALL *fn_iplAmbisonicsEncodeEffectReset)(IPLAmbisonicsEncodeEffect) = NULL;
static int32_t  (P_CALL *fn_iplAmbisonicsEncodeEffectApply)(IPLAmbisonicsEncodeEffect, IPLAmbisonicsEncodeEffectParams*, IPLAudioBuffer*, IPLAudioBuffer*) = NULL;

static IPLerror (P_CALL *fn_iplAmbisonicsRotationEffectCreate)(IPLContext, IPLAudioSettings*, IPLAmbisonicsRotationEffectSettings*, IPLAmbisonicsRotationEffect*) = NULL;
static void     (P_CALL *fn_iplAmbisonicsRotationEffectRelease)(IPLAmbisonicsRotationEffect*) = NULL;
static void     (P_CALL *fn_iplAmbisonicsRotationEffectReset)(IPLAmbisonicsRotationEffect) = NULL;
static int32_t  (P_CALL *fn_iplAmbisonicsRotationEffectApply)(IPLAmbisonicsRotationEffect, IPLAmbisonicsRotationEffectParams*, IPLAudioBuffer*, IPLAudioBuffer*) = NULL;

static IPLerror (P_CALL *fn_iplAmbisonicsBinauralEffectCreate)(IPLContext, IPLAudioSettings*, IPLAmbisonicsBinauralEffectSettings*, IPLAmbisonicsBinauralEffect*) = NULL;
static void     (P_CALL *fn_iplAmbisonicsBinauralEffectRelease)(IPLAmbisonicsBinauralEffect*) = NULL;
static void     (P_CALL *fn_iplAmbisonicsBinauralEffectReset)(IPLAmbisonicsBinauralEffect) = NULL;
static int32_t  (P_CALL *fn_iplAmbisonicsBinauralEffectApply)(IPLAmbisonicsBinauralEffect, IPLAmbisonicsBinauralEffectParams*, IPLAudioBuffer*, IPLAudioBuffer*) = NULL;

static void       (P_CALL *fn_iplAudioBufferDeinterleave)(IPLContext, float*, IPLAudioBuffer*) = NULL;
static void       (P_CALL *fn_iplAudioBufferInterleave)(IPLContext, IPLAudioBuffer*, float*) = NULL;
static void       (P_CALL *fn_iplAudioBufferDownmix)(IPLContext, IPLAudioBuffer*, IPLAudioBuffer*) = NULL;
static void       (P_CALL *fn_iplAudioBufferMix)(IPLContext, IPLAudioBuffer*, IPLAudioBuffer*) = NULL;
static IPLVector3 (P_CALL *fn_iplCalculateRelativeDirection)(IPLContext, IPLVector3, IPLVector3, IPLVector3, IPLVector3) = NULL;
static float      (P_CALL *fn_iplDistanceAttenuationCalculate)(IPLContext, IPLVector3, IPLVector3, IPLDistanceAttenuationModel*) = NULL;
static void       (P_CALL *fn_iplAirAbsorptionCalculate)(IPLContext, IPLVector3, IPLVector3, IPLAirAbsorptionModel*, float*) = NULL;
static float      (P_CALL *fn_iplDirectivityCalculate)(IPLContext, IPLCoordinateSpace3, IPLVector3, IPLDirectivity*) = NULL;

// ============================================================================
// TRẠNG THÁI TOÀN CỤC & HỆ THỐNG PRESET VẬT LIỆU / REVERB
// ============================================================================
static void* g_BassLib = NULL;
static void* g_PhononLib = NULL;
static IPLContext g_Context = NULL;
static IPLHRTF g_HRTF = NULL;
static IPLHRTF g_RetiredHRTFs[64] = {0};
static int g_RetiredHRTFCount = 0;
static int g_SampleRate = 44100;
static volatile int g_FrameSize = DEFAULT_HRTF_FRAME_SIZE;
static char g_SofaPath[512] = {0};
static volatile int g_ToneProfile = BASS_HRTF_TONE_WARM;

typedef struct {
    int sampleRate;
    int frameSize;
    IPLHRTF hrtf;
} RateHRTFEntry;

#define MAX_RATE_HRTF_CACHE 8
static RateHRTFEntry g_RateHRTFs[MAX_RATE_HRTF_CACHE] = {{0, 0, NULL}};
static volatile long g_HrtfInitLock = 0;

static float g_DefaultMinDist   = 1.0f;
static float g_DefaultMaxDist   = 50.0f;
static float g_DefaultRolloff   = 0.12f;
static float g_DefaultBlendStep = 0.25f;

static volatile float g_ListenerX     = 0.0f;
static volatile float g_ListenerY     = 0.0f;
static volatile float g_ListenerZ     = 0.0f;
static volatile float g_ListenerYaw   = 0.0f;
static volatile float g_ListenerPitch = 0.0f;
static volatile float g_ListenerRoll  = 0.0f;

static const IPLMaterial g_PresetMaterials[12] = {
    {{0.00f, 0.00f, 0.00f}, 0.00f, {1.000f, 1.000f, 1.000f}}, // 0: Air
    {{0.10f, 0.20f, 0.30f}, 0.05f, {0.100f, 0.050f, 0.030f}}, // 1: Generic
    {{0.03f, 0.04f, 0.07f}, 0.05f, {0.015f, 0.015f, 0.015f}}, // 2: Brick
    {{0.05f, 0.07f, 0.08f}, 0.05f, {0.015f, 0.002f, 0.001f}}, // 3: Concrete
    {{0.01f, 0.02f, 0.02f}, 0.05f, {0.060f, 0.044f, 0.011f}}, // 4: Ceramic
    {{0.60f, 0.70f, 0.80f}, 0.05f, {0.031f, 0.012f, 0.008f}}, // 5: Gravel
    {{0.24f, 0.69f, 0.73f}, 0.05f, {0.020f, 0.005f, 0.003f}}, // 6: Carpet
    {{0.06f, 0.03f, 0.02f}, 0.05f, {0.060f, 0.044f, 0.011f}}, // 7: Glass
    {{0.12f, 0.06f, 0.04f}, 0.05f, {0.056f, 0.056f, 0.004f}}, // 8: Plaster
    {{0.11f, 0.07f, 0.06f}, 0.05f, {0.070f, 0.014f, 0.005f}}, // 9: Wood
    {{0.20f, 0.07f, 0.06f}, 0.05f, {0.200f, 0.025f, 0.010f}}, // 10: Metal
    {{0.13f, 0.20f, 0.24f}, 0.05f, {0.015f, 0.002f, 0.001f}}  // 11: Rock
};

typedef struct {
    float reverbTimes[3];
    float eq[3];
    float delayMs;
    float defaultWet;
} SteamReverbPreset;

static const SteamReverbPreset g_ReverbPresets[16] = {
    {{0.45f, 0.38f, 0.25f}, {1.00f, 0.95f, 0.82f},  8.0f, 0.22f}, // 0: Small Room
    {{0.85f, 0.72f, 0.48f}, {1.00f, 0.92f, 0.75f}, 14.0f, 0.28f}, // 1: Medium Room
    {{1.45f, 1.25f, 0.85f}, {1.00f, 0.90f, 0.70f}, 24.0f, 0.34f}, // 2: Large Room
    {{2.40f, 2.10f, 1.35f}, {1.00f, 0.94f, 0.72f}, 35.0f, 0.42f}, // 3: Concert Hall
    {{1.90f, 1.75f, 1.15f}, {0.95f, 1.00f, 0.80f}, 18.0f, 0.38f}, // 4: Long Hallway
    {{3.20f, 2.85f, 1.60f}, {1.00f, 0.88f, 0.55f}, 45.0f, 0.52f}, // 5: Cave
    {{3.80f, 3.10f, 1.40f}, {0.92f, 0.85f, 0.48f}, 85.0f, 0.45f}, // 6: Canyon
    {{0.95f, 1.05f, 0.88f}, {0.90f, 1.00f, 0.96f},  6.0f, 0.36f}, // 7: Bathroom
    {{2.60f, 2.20f, 1.30f}, {1.00f, 0.90f, 0.68f}, 32.0f, 0.40f}, // 8: Warehouse
    {{2.20f, 2.00f, 1.45f}, {0.95f, 1.00f, 0.85f}, 22.0f, 0.44f}, // 9: Tunnel / Sewer
    {{1.10f, 0.85f, 0.35f}, {0.90f, 0.82f, 0.45f}, 40.0f, 0.24f}, // 10: Forest
    {{1.35f, 1.10f, 0.65f}, {0.95f, 0.90f, 0.65f}, 50.0f, 0.26f}, // 11: City Street
    {{1.80f, 0.90f, 0.15f}, {1.00f, 0.45f, 0.08f}, 12.0f, 0.58f}, // 12: Underwater
    {{1.65f, 1.50f, 1.10f}, {1.00f, 0.96f, 0.85f}, 16.0f, 0.40f}, // 13: Concrete Bunker
    {{0.22f, 0.18f, 0.12f}, {1.00f, 0.98f, 0.92f},  4.0f, 0.12f}, // 14: Studio Vocal Booth
    {{4.20f, 3.60f, 2.10f}, {1.00f, 0.92f, 0.68f}, 55.0f, 0.50f}  // 15: Cathedral / Arena
};

#define MAX_ENV_BOXES 512
typedef struct {
    int active;
    float minX, maxX, minY, maxY, minZ, maxZ;
    IPLMaterial mat;
} EnvBox;

static EnvBox g_EnvBoxes[MAX_ENV_BOXES];
static volatile int g_EnvBoxCount = 0;
static volatile int g_AutoEnvRaycast = 0;

#define REVERB_DELAY_LINE_MASK 4095
#define REVERB_DELAY_LINE_SIZE 4096
#define SUB_DELAY_SIZE         1024
#define SUB_DELAY_MASK         1023

// ============================================================================
// BỘ ĐỆM SCRATCH DÙNG CHUNG CHO AUDIO THREAD (GIỮ NÓNG TRONG L1/L2 CPU CACHE)
// ============================================================================
#define SCRATCH_POOL_SLOTS 8

typedef struct {
    volatile long inUse;
    int isHeapFallback;

    float inLeftFrame[MAX_HRTF_FRAME_SIZE];
    float inRightFrame[MAX_HRTF_FRAME_SIZE];
    float inMonoFrame[MAX_HRTF_FRAME_SIZE];
    float processedMonoFrame[MAX_HRTF_FRAME_SIZE];
    float processedLeftFrame[MAX_HRTF_FRAME_SIZE];
    float processedRightFrame[MAX_HRTF_FRAME_SIZE];
    float reverbMonoFrame[MAX_HRTF_FRAME_SIZE];
    float outLeftFrame[MAX_HRTF_FRAME_SIZE];
    float outRightFrame[MAX_HRTF_FRAME_SIZE];
    float auxLeftFrame[MAX_HRTF_FRAME_SIZE];
    float auxRightFrame[MAX_HRTF_FRAME_SIZE];
    float subLowL[MAX_HRTF_FRAME_SIZE];
    float subLowR[MAX_HRTF_FRAME_SIZE];
    float streamDecodeTemp[MAX_HRTF_FRAME_SIZE * 8];
    float ambiMem[2 * MAX_AMBI_CHANNELS * MAX_HRTF_FRAME_SIZE];

    float* inStereoPtrs[2];
    float* inMonoPtrs[1];
    float* procPtrs[1];
    float* procStereoPtrs[2];
    float* revPtrs[1];
    float* outPtrs[2];
    float* auxPtrs[2];
    float* ambiPtrs[MAX_AMBI_CHANNELS];
    float* ambiRotPtrs[MAX_AMBI_CHANNELS];

    IPLAudioBuffer inStereoBuf;
    IPLAudioBuffer inMonoBuf;
    IPLAudioBuffer procBuf;
    IPLAudioBuffer procStereoBuf;
    IPLAudioBuffer revBuf;
    IPLAudioBuffer outBuf;
    IPLAudioBuffer auxBuf;
    IPLAudioBuffer ambiBuf;
    IPLAudioBuffer ambiRotBuf;
} HRTF_ScratchBuf;

static HRTF_ScratchBuf* volatile g_ScratchPool[SCRATCH_POOL_SLOTS] = {0};

static void Scratch_BindPointers(HRTF_ScratchBuf *sc) {
    sc->inStereoPtrs[0]    = sc->inLeftFrame;
    sc->inStereoPtrs[1]    = sc->inRightFrame;
    sc->inStereoBuf.data   = sc->inStereoPtrs;

    sc->inMonoPtrs[0]      = sc->inMonoFrame;
    sc->inMonoBuf.data     = sc->inMonoPtrs;

    sc->procPtrs[0]        = sc->processedMonoFrame;
    sc->procBuf.data       = sc->procPtrs;

    sc->procStereoPtrs[0]  = sc->processedLeftFrame;
    sc->procStereoPtrs[1]  = sc->processedRightFrame;
    sc->procStereoBuf.data = sc->procStereoPtrs;

    sc->revPtrs[0]         = sc->reverbMonoFrame;
    sc->revBuf.data        = sc->revPtrs;

    sc->outPtrs[0]         = sc->outLeftFrame;
    sc->outPtrs[1]         = sc->outRightFrame;
    sc->outBuf.data        = sc->outPtrs;

    sc->auxPtrs[0]         = sc->auxLeftFrame;
    sc->auxPtrs[1]         = sc->auxRightFrame;
    sc->auxBuf.data        = sc->auxPtrs;

    float *base = sc->ambiMem;
    float *rotBase = base + (MAX_AMBI_CHANNELS * MAX_HRTF_FRAME_SIZE);
    for (int c = 0; c < MAX_AMBI_CHANNELS; ++c) {
        sc->ambiPtrs[c]    = base    + (c * MAX_HRTF_FRAME_SIZE);
        sc->ambiRotPtrs[c] = rotBase + (c * MAX_HRTF_FRAME_SIZE);
    }
    sc->ambiBuf.data    = sc->ambiPtrs;
    sc->ambiRotBuf.data = sc->ambiRotPtrs;
}

static void Scratch_UpdateSizes(HRTF_ScratchBuf *sc, int fs, int ambiOrder) {
    sc->inStereoBuf.numChannels   = 2;
    sc->inStereoBuf.numSamples    = fs;
    sc->inMonoBuf.numChannels     = 1;
    sc->inMonoBuf.numSamples      = fs;
    sc->procBuf.numChannels       = 1;
    sc->procBuf.numSamples        = fs;
    sc->procStereoBuf.numChannels = 2;
    sc->procStereoBuf.numSamples  = fs;
    sc->revBuf.numChannels        = 1;
    sc->revBuf.numSamples         = fs;
    sc->outBuf.numChannels        = 2;
    sc->outBuf.numSamples         = fs;
    sc->auxBuf.numChannels        = 2;
    sc->auxBuf.numSamples         = fs;
    int ambiChans = (ambiOrder + 1) * (ambiOrder + 1);
    if (ambiChans < 4) ambiChans = 4;
    if (ambiChans > MAX_AMBI_CHANNELS) ambiChans = MAX_AMBI_CHANNELS;
    sc->ambiBuf.numChannels       = ambiChans;
    sc->ambiBuf.numSamples        = fs;
    sc->ambiRotBuf.numChannels    = ambiChans;
    sc->ambiRotBuf.numSamples     = fs;
}

static HRTF_ScratchBuf* AcquireScratch(void) {
    for (int i = 0; i < SCRATCH_POOL_SLOTS; ++i) {
        HRTF_ScratchBuf *slot = g_ScratchPool[i];
        if (!slot) {
            HRTF_ScratchBuf *created = (HRTF_ScratchBuf*)calloc(1, sizeof(HRTF_ScratchBuf));
            if (!created) return NULL;
            Scratch_BindPointers(created);
            created->inUse = 1;
            MEMORY_BARRIER();
            if (ATOMIC_CAS_PTR(&g_ScratchPool[i], created, NULL)) {
                return created;
            }
            free(created);
            slot = g_ScratchPool[i];
        }
        if (slot && slot->inUse == 0) {
            if (ATOMIC_XCHG_LONG(&slot->inUse, 1) == 0) {
                return slot;
            }
        }
    }
    HRTF_ScratchBuf *fallback = (HRTF_ScratchBuf*)calloc(1, sizeof(HRTF_ScratchBuf));
    if (fallback) {
        Scratch_BindPointers(fallback);
        fallback->inUse = 1;
        fallback->isHeapFallback = 1;
    }
    return fallback;
}

static void ReleaseScratch(HRTF_ScratchBuf *sc) {
    if (!sc) return;
    if (sc->isHeapFallback) {
        free(sc);
        return;
    }
    ATOMIC_XCHG_LONG(&sc->inUse, 0);
}

static void FreeAllScratch(void) {
    for (int i = 0; i < SCRATCH_POOL_SLOTS; ++i) {
        HRTF_ScratchBuf *sc = (HRTF_ScratchBuf*)ATOMIC_XCHG_PTR(&g_ScratchPool[i], NULL);
        if (sc) free(sc);
    }
}

// ============================================================================
// CẤU TRÚC NODE HRTF SIÊU GỌN (~14 KB THAY VÌ 270 KB)
// ============================================================================
typedef struct {
    float b0, b1, b2, a1, a2;
    float z1L, z2L, z1R, z2R;
} StereoBiquad;

typedef struct {
    volatile long refCount;
    volatile int isAlive;
    int slotIndex;
    volatile long fxInitLock;
    volatile long pendingResetMask;
    volatile long isAudibleActive;
    volatile long paramSeq;

    DWORD handleKey;
    DWORD sourceChan;
    DWORD ownedSampleChan;
    HDSP dspHandle;
    HSYNC freeSync;
    HSYNC posSync;
    DWORD sampleRate;
    int sourceChans;
    int isDSPMode;
    int isDecodeStream;
    int isLiveSource;
    int isFloatStream;
    volatile int lowLatencyFlush;

    int frameSize;
    volatile int targetFrameSize;
    IPLHRTF nodeHrtf;

    // Cac doi tuong hieu ung SteamAudio (Lazy-allocated)
    IPLBinauralEffect           binauralEffect;
    IPLDirectEffect             directEffect;
    IPLDirectEffect             directEffectStereo;
    IPLReflectionEffect         reflectionEffect;
    IPLPathEffect               pathEffect;
    IPLVirtualSurroundEffect    virtualSurroundEffect;
    IPLPanningEffect            panningEffect;
    IPLAmbisonicsEncodeEffect   ambiEncodeEffect;
    IPLAmbisonicsRotationEffect ambiRotateEffect;
    IPLAmbisonicsBinauralEffect ambiBinauralEffect;

    volatile int enabled;
    volatile int panningMode;
    volatile int useDirectFilter;
    volatile int useReflectionEffect;
    volatile int usePathEffect;
    volatile int useVirtualSurround;
    volatile int useAmbisonics;
    volatile int useStereoInput;

    volatile int ambiOrder;
    volatile int surroundLayoutType;

    volatile float dirX, dirY, dirZ;
    volatile float relX, relY, relZ;
    volatile float worldX, worldY, worldZ;
    volatile int useWorldPos;
    float smoothDirX, smoothDirY, smoothDirZ;
    float smoothSpatialBlend;

    volatile float srcAheadX, srcAheadY, srcAheadZ;
    volatile float dipoleWeight, dipolePower;
    volatile int useDipoleCalc;

    volatile float spatialBlend;
    volatile float maxSpatialBlend;
    volatile float distAtten;
    volatile float userGain;
    volatile float manualAtten;      // >= 0.0f khi Set3D truc tiep quan ly suy hao
    volatile int   useManualAtten;   // 1 = dung manualAtten, 0 = dung mo hinh khoang cach C
    volatile float gainAtten;
    float prevGain;
    float smoothedHeadroom;
    int firstFrame;
    int silentFrames;
    int dspBlocksProcessed;

    // Bo loc phuc hoi do am & Sub-Bass M/S ILD Fix (khong delay, zero-click)
    float bassMidLp, bassSideLp;
    StereoBiquad eqLowShelf;
    StereoBiquad eqMidBody;
    StereoBiquad eqHighShelf;
    int   lastToneProfile;
    float lastProxBoost;
    DWORD lastEqRate;
    StereoBiquad subLp1, subLp2;
    StereoBiquad subHp1, subHp2;
    DWORD subXoverRate;
    int   subDelayPos;
    float subDelayL[SUB_DELAY_SIZE];
    float subDelayR[SUB_DELAY_SIZE];
    float lastEqBlend;

    volatile float distanceUnits;
    volatile float effectiveDist;
    volatile float occlusion;
    volatile float airAbsorption;
    volatile float airAbsCoeffLow, airAbsCoeffMid, airAbsCoeffHigh;
    volatile float transLow, transMid, transHigh;
    volatile float baseTransLow, baseTransMid, baseTransHigh;
    volatile float directivity;
    volatile float sourceRadius;
    volatile int interpolation;
    int wasCulled;

    // Tham số Reflection / Parametric Reverb
    volatile float reverbTimes[3];
    volatile float reverbEq[3];
    volatile float reverbDelayMs;
    volatile float reverbWetMix;
    float *erDelayMem;
    int erWriteIdx;
    float erLpStateL, erLpStateR;

    // Tham số Pathing Effect
    volatile float pathEq[3];
    volatile float pathSh[MAX_AMBI_CHANNELS];
    volatile float pathWetMix;

    float minDist;
    float maxDist;
    float rolloff;
    float blendStep;

    // Slide 3D & Attribute state tracking (Hỗ trợ Once, Loop, PingPong + Volume Step)
    volatile int slidePosActive;
    int slidePosMode;                // 0=once, 1=loop, 2=pingpong
    float slideStartX, slideStartY, slideStartZ;
    float slideTargetX, slideTargetY, slideTargetZ;
    float slidePosElapsedMs, slidePosTotalMs;
    float slideLinearVolStep;        // > 0: tính atten tuyến tính giống sound_pool; < 0: dùng model C
    float slideStartAtten, slideEndAtten;

    volatile int slideAttrActive;
    int slideAttrType;
    float slideAttrStart, slideAttrTarget;
    float slideAttrElapsedMs, slideAttrTotalMs;

    // Ring Buffer kích thước động theo frameSize (mặc định 512 -> tổng cộng chỉ 12 KB!)
    int ringCapFrames;
    float *ringInStereo;   // [ringCapFrames * 2]
    float *ringOutStereo;  // [ringCapFrames * 4]
    int ringInFrames;
    int ringOutReadPos;
    int ringOutWritePos;
    int dspFifoPrimed;
    int tailFlushed;
} BASS_HRTF_Node;

#define MAX_HRTF_CHANNELS 2048
#define MAX_NODE_POOL     256
#define HANDLE_HASH_SIZE  8192
#define HANDLE_HASH_MASK  (HANDLE_HASH_SIZE - 1)

typedef struct {
    DWORD key;
    BASS_HRTF_Node *node;
} HandleHashEntry;

static volatile long g_TableLock = 0;
static BASS_HRTF_Node* volatile g_Nodes[MAX_HRTF_CHANNELS] = {0};
static HandleHashEntry g_HandleMap[HANDLE_HASH_SIZE] = {{0, NULL}};
static BASS_HRTF_Node* volatile g_NodePool[MAX_NODE_POOL] = {0};
static volatile int g_MaxNodeLimit = 0;
static volatile long g_ActiveNodeCount = 0;
static volatile long g_AudibleNodeCount = 0;
static volatile int g_AutoHeadroom = 1; // Bật mặc định chế độ Smart Combat Headroom (<= 4 kênh = 100% nguyên bản, > 4 kênh nén mượt chống bể tiếng)

// ============================================================================
// SPINLOCK SIÊU NHẸ (~15ns) & BẢNG BĂM HANDLE O(1) KHÔNG TOMBSTONE
// ============================================================================
static inline void Table_Lock(void) {
    while (ATOMIC_XCHG_LONG(&g_TableLock, 1) != 0) {
        CPU_PAUSE();
    }
}

static inline void Table_Unlock(void) {
    MEMORY_BARRIER();
    ATOMIC_XCHG_LONG(&g_TableLock, 0);
}

static inline void HrtfInit_Lock(void) {
    while (ATOMIC_XCHG_LONG(&g_HrtfInitLock, 1) != 0) {
        CPU_PAUSE();
    }
}

static inline void HrtfInit_Unlock(void) {
    MEMORY_BARRIER();
    ATOMIC_XCHG_LONG(&g_HrtfInitLock, 0);
}

static inline void Node_SeqBegin(BASS_HRTF_Node *node) {
    ATOMIC_INC(&node->paramSeq);
    MEMORY_BARRIER();
}

static inline void Node_SeqEnd(BASS_HRTF_Node *node) {
    MEMORY_BARRIER();
    ATOMIC_INC(&node->paramSeq);
}

static IPLHRTF CreateHRTFForRate(int rate, int fs) {
    if (!g_Context || !fn_iplHRTFCreate) return NULL;
    if (rate <= 0) rate = g_SampleRate > 0 ? g_SampleRate : 44100;
    if (fs <= 0) fs = DEFAULT_HRTF_FRAME_SIZE;
    IPLAudioSettings audioSettings = { (int32_t)rate, (int32_t)fs };
    IPLHRTFSettings hrtfSettings;
    memset(&hrtfSettings, 0, sizeof(hrtfSettings));
    if (g_SofaPath[0] != '\0') {
        hrtfSettings.type = 1;
        hrtfSettings.sofaFileName = g_SofaPath;
    } else {
        hrtfSettings.type = 0;
    }
    hrtfSettings.normType = 1; // IPL_HRTFNORMTYPE_RMS: dong deu am luong moi huong
    hrtfSettings.volume   = 1.00f; // Unity RMS chuan sach, tranh kich dinh gain gay vo tieng
    IPLHRTF newHrtf = NULL;
    if (fn_iplHRTFCreate(g_Context, &audioSettings, &hrtfSettings, &newHrtf) != IPL_STATUS_SUCCESS) {
        return NULL;
    }
    return newHrtf;
}

static IPLHRTF GetOrCreateHRTFForRate(int rate, int fs) {
    if (!g_Context) return NULL;
    if (rate <= 0) rate = g_SampleRate > 0 ? g_SampleRate : 44100;
    if (fs <= 0) fs = g_FrameSize > 0 ? g_FrameSize : DEFAULT_HRTF_FRAME_SIZE;
    if (rate == g_SampleRate && fs == g_FrameSize && g_HRTF != NULL) {
        return g_HRTF;
    }
    HrtfInit_Lock();
    for (int i = 0; i < MAX_RATE_HRTF_CACHE; ++i) {
        if (g_RateHRTFs[i].hrtf && g_RateHRTFs[i].sampleRate == rate && g_RateHRTFs[i].frameSize == fs) {
            IPLHRTF found = g_RateHRTFs[i].hrtf;
            HrtfInit_Unlock();
            return found;
        }
    }
    IPLHRTF created = CreateHRTFForRate(rate, fs);
    if (created) {
        int placed = 0;
        for (int i = 0; i < MAX_RATE_HRTF_CACHE; ++i) {
            if (g_RateHRTFs[i].hrtf == NULL) {
                g_RateHRTFs[i].sampleRate = rate;
                g_RateHRTFs[i].frameSize  = fs;
                g_RateHRTFs[i].hrtf       = created;
                placed = 1;
                break;
            }
        }
        if (!placed && g_RetiredHRTFCount < 64) {
            g_RetiredHRTFs[g_RetiredHRTFCount++] = g_RateHRTFs[0].hrtf;
            g_RateHRTFs[0].sampleRate = rate;
            g_RateHRTFs[0].frameSize  = fs;
            g_RateHRTFs[0].hrtf       = created;
        }
        HrtfInit_Unlock();
        return created;
    }
    HrtfInit_Unlock();
    return g_HRTF;
}

static void ResetBiquadStates(BASS_HRTF_Node *node) {
    if (!node) return;
    node->bassMidLp  = 0.0f;
    node->bassSideLp = 0.0f;
    node->eqLowShelf.z1L  = node->eqLowShelf.z2L  = node->eqLowShelf.z1R  = node->eqLowShelf.z2R  = 0.0f;
    node->eqMidBody.z1L   = node->eqMidBody.z2L   = node->eqMidBody.z1R   = node->eqMidBody.z2R   = 0.0f;
    node->eqHighShelf.z1L = node->eqHighShelf.z2L = node->eqHighShelf.z1R = node->eqHighShelf.z2R = 0.0f;
    node->subLp1.z1L = node->subLp1.z2L = node->subLp1.z1R = node->subLp1.z2R = 0.0f;
    node->subLp2.z1L = node->subLp2.z2L = node->subLp2.z1R = node->subLp2.z2R = 0.0f;
    node->subHp1.z1L = node->subHp1.z2L = node->subHp1.z1R = node->subHp1.z2R = 0.0f;
    node->subHp2.z1L = node->subHp2.z2L = node->subHp2.z1R = node->subHp2.z2R = 0.0f;
    node->subDelayPos = 0;
    memset(node->subDelayL, 0, sizeof(node->subDelayL));
    memset(node->subDelayR, 0, sizeof(node->subDelayR));
}

static inline void Node_LockInit(BASS_HRTF_Node *node) {
    while (ATOMIC_XCHG_LONG(&node->fxInitLock, 1) != 0) {
        CPU_PAUSE();
    }
}

static inline void Node_UnlockInit(BASS_HRTF_Node *node) {
    MEMORY_BARRIER();
    ATOMIC_XCHG_LONG(&node->fxInitLock, 0);
}

static inline void Node_MarkAudible(BASS_HRTF_Node *node) {
    if (node && !node->isAudibleActive) {
        if (ATOMIC_XCHG_LONG(&node->isAudibleActive, 1) == 0) {
            ATOMIC_INC(&g_AudibleNodeCount);
        }
    }
}

static inline void Node_UnmarkAudible(BASS_HRTF_Node *node) {
    if (node && node->isAudibleActive) {
        if (ATOMIC_XCHG_LONG(&node->isAudibleActive, 0) == 1) {
            ATOMIC_DEC(&g_AudibleNodeCount);
        }
    }
}

static inline uint32_t HashHandle(DWORD h) {
    h ^= h >> 16;
    h *= 0x7feb352dU;
    h ^= h >> 15;
    h *= 0x846ca68bU;
    h ^= h >> 16;
    return h & HANDLE_HASH_MASK;
}

static void HashInsertLocked(DWORD key, BASS_HRTF_Node *node) {
    if (!key || !node) return;
    uint32_t idx = HashHandle(key);
    for (uint32_t step = 0; step < HANDLE_HASH_SIZE; ++step) {
        if (g_HandleMap[idx].key == 0 || (g_HandleMap[idx].key == key && g_HandleMap[idx].node == node)) {
            g_HandleMap[idx].key = key;
            g_HandleMap[idx].node = node;
            return;
        }
        idx = (idx + 1) & HANDLE_HASH_MASK;
    }
}

static void HashRemoveLocked(DWORD key, BASS_HRTF_Node *node) {
    if (!key) return;
    uint32_t i = HashHandle(key);
    for (uint32_t step = 0; step < HANDLE_HASH_SIZE; ++step) {
        if (g_HandleMap[i].key == 0) return;
        if (g_HandleMap[i].key == key && g_HandleMap[i].node == node) {
            uint32_t j = i;
            while (1) {
                j = (j + 1) & HANDLE_HASH_MASK;
                if (g_HandleMap[j].key == 0) break;
                uint32_t k = HashHandle(g_HandleMap[j].key);
                if ((i <= j) ? (k <= i || k > j) : (k <= i && k > j)) {
                    g_HandleMap[i] = g_HandleMap[j];
                    i = j;
                }
            }
            g_HandleMap[i].key = 0;
            g_HandleMap[i].node = NULL;
            return;
        }
        i = (i + 1) & HANDLE_HASH_MASK;
    }
}

// ============================================================================
// QUẢN LÝ VÒNG ĐỜI NODE & POOL 256 KÊNH AN TOÀN TUYỆT ĐỐI
// ============================================================================
static int SanitizeFrameSize(int fs) {
    if (fs <= 0) return g_FrameSize > 0 ? g_FrameSize : DEFAULT_HRTF_FRAME_SIZE;
    if (fs < MIN_HRTF_FRAME_SIZE) fs = MIN_HRTF_FRAME_SIZE;
    if (fs > MAX_HRTF_FRAME_SIZE) fs = MAX_HRTF_FRAME_SIZE;
    fs = (fs + 15) & ~15;
    if (fs > MAX_HRTF_FRAME_SIZE) fs = MAX_HRTF_FRAME_SIZE;
    return fs;
}

static BOOL EnsureNodeRingCapacity(BASS_HRTF_Node *node, int reqFrames) {
    if (reqFrames < DEFAULT_HRTF_FRAME_SIZE) reqFrames = DEFAULT_HRTF_FRAME_SIZE;
    if (node->ringInStereo && node->ringOutStereo && node->ringCapFrames >= reqFrames) {
        return TRUE;
    }
    float *newIn  = (float*)calloc((size_t)(reqFrames * 2), sizeof(float));
    float *newOut = (float*)calloc((size_t)(reqFrames * 4), sizeof(float));
    if (!newIn || !newOut) {
        if (newIn) free(newIn);
        if (newOut) free(newOut);
        return FALSE;
    }
    if (node->ringInStereo) free(node->ringInStereo);
    if (node->ringOutStereo) free(node->ringOutStereo);
    node->ringInStereo    = newIn;
    node->ringOutStereo   = newOut;
    node->ringCapFrames   = reqFrames;
    node->ringInFrames    = 0;
    node->ringOutReadPos  = 0;
    node->ringOutWritePos = 0;
    node->dspFifoPrimed   = 0;
    return TRUE;
}

static void Node_ReleaseOptionalEffects(BASS_HRTF_Node *node) {
    if (!node) return;
    node->useDirectFilter     = 0;
    node->useReflectionEffect = 0;
    node->usePathEffect       = 0;
    node->useVirtualSurround  = 0;
    node->useAmbisonics       = 0;
    if (node->directEffect && fn_iplDirectEffectRelease) fn_iplDirectEffectRelease(&node->directEffect);
    if (node->directEffectStereo && fn_iplDirectEffectRelease) fn_iplDirectEffectRelease(&node->directEffectStereo);
    if (node->reflectionEffect && fn_iplReflectionEffectRelease) fn_iplReflectionEffectRelease(&node->reflectionEffect);
    if (node->pathEffect && fn_iplPathEffectRelease) fn_iplPathEffectRelease(&node->pathEffect);
    if (node->virtualSurroundEffect && fn_iplVirtualSurroundEffectRelease) fn_iplVirtualSurroundEffectRelease(&node->virtualSurroundEffect);
    if (node->panningEffect && fn_iplPanningEffectRelease) fn_iplPanningEffectRelease(&node->panningEffect);
    if (node->ambiEncodeEffect && fn_iplAmbisonicsEncodeEffectRelease) fn_iplAmbisonicsEncodeEffectRelease(&node->ambiEncodeEffect);
    if (node->ambiRotateEffect && fn_iplAmbisonicsRotationEffectRelease) fn_iplAmbisonicsRotationEffectRelease(&node->ambiRotateEffect);
    if (node->ambiBinauralEffect && fn_iplAmbisonicsBinauralEffectRelease) fn_iplAmbisonicsBinauralEffectRelease(&node->ambiBinauralEffect);
}

static void Node_ReleaseEffects(BASS_HRTF_Node *node) {
    if (!node) return;
    if (node->binauralEffect && fn_iplBinauralEffectRelease) fn_iplBinauralEffectRelease(&node->binauralEffect);
    Node_ReleaseOptionalEffects(node);
}

static void Node_DestroyNow(BASS_HRTF_Node *node) {
    if (!node) return;
    Node_UnmarkAudible(node);
    Node_ReleaseEffects(node);
    if (node->ownedSampleChan && fn_BASS_StreamFree) {
        fn_BASS_StreamFree(node->ownedSampleChan);
        node->ownedSampleChan = 0;
    }
    if (node->erDelayMem) { free(node->erDelayMem); node->erDelayMem = NULL; }
    if (node->ringInStereo) { free(node->ringInStereo); node->ringInStereo = NULL; }
    if (node->ringOutStereo) { free(node->ringOutStereo); node->ringOutStereo = NULL; }
    free(node);
}

static void DrainNodePool(void) {
    for (int i = 0; i < MAX_NODE_POOL; ++i) {
        BASS_HRTF_Node *pooled = (BASS_HRTF_Node*)ATOMIC_XCHG_PTR(&g_NodePool[i], NULL);
        if (pooled) {
            Node_DestroyNow(pooled);
        }
    }
}

static void Node_Release(BASS_HRTF_Node *node) {
    if (!node) return;
    if (ATOMIC_DEC(&node->refCount) == 0) {
        Node_UnmarkAudible(node);
        if (node->ownedSampleChan && fn_BASS_StreamFree) {
            fn_BASS_StreamFree(node->ownedSampleChan);
            node->ownedSampleChan = 0;
        }
        // Tái chế node + binauralEffect + ring buffers vào pool 256 kênh (không memset con trỏ!)
        if (g_Context && g_HRTF && node->binauralEffect && node->frameSize == g_FrameSize) {
            Node_ReleaseOptionalEffects(node);
            node->isAlive        = 0;
            node->slotIndex      = -1;
            node->handleKey      = 0;
            node->sourceChan     = 0;
            node->dspHandle      = 0;
            node->freeSync       = 0;
            node->posSync        = 0;
            node->pendingResetMask = RESET_MASK_FULL;
            MEMORY_BARRIER();
            for (int i = 0; i < MAX_NODE_POOL; ++i) {
                if (g_NodePool[i] == NULL && ATOMIC_CAS_PTR(&g_NodePool[i], node, NULL)) {
                    return;
                }
            }
        }
        Node_DestroyNow(node);
    }
}

// Lấy tham chiếu an toàn trong Audio Callback từ con trỏ user (100% chống UAF)
static BASS_HRTF_Node* AcquireNodeFromUserPtr(void *userPtr) {
    if (!userPtr) return NULL;
    BASS_HRTF_Node *node = (BASS_HRTF_Node*)userPtr;
    Table_Lock();
    int slot = node->slotIndex;
    if (slot < 0 || slot >= MAX_HRTF_CHANNELS || g_Nodes[slot] != node || !node->isAlive || node->refCount <= 0) {
        Table_Unlock();
        return NULL;
    }
    ATOMIC_INC(&node->refCount);
    Table_Unlock();
    return node;
}

// Tra cứu O(1) theo handle và tăng refCount nguyên tử trong cùng khóa
static BASS_HRTF_Node* AcquireNode(DWORD handle) {
    if (!handle) return NULL;
    Table_Lock();
    uint32_t idx = HashHandle(handle);
    for (uint32_t step = 0; step < HANDLE_HASH_SIZE; ++step) {
        DWORD k = g_HandleMap[idx].key;
        if (k == 0) break;
        if (k == handle) {
            BASS_HRTF_Node *n = g_HandleMap[idx].node;
            if (n && n->isAlive && n->refCount > 0) {
                ATOMIC_INC(&n->refCount);
                Table_Unlock();
                return n;
            }
        }
        idx = (idx + 1) & HANDLE_HASH_MASK;
    }
    Table_Unlock();
    return NULL;
}

static BOOL RegisterNodeSafe(BASS_HRTF_Node *node) {
    Table_Lock();
    for (int i = 0; i < MAX_HRTF_CHANNELS; ++i) {
        if (g_Nodes[i] == NULL) {
            node->slotIndex = i;
            node->isAlive   = 1;
            g_Nodes[i]      = node;
            if (node->handleKey)       HashInsertLocked(node->handleKey, node);
            if (node->sourceChan)      HashInsertLocked(node->sourceChan, node);
            if (node->dspHandle)       HashInsertLocked(node->dspHandle, node);
            if (node->ownedSampleChan) HashInsertLocked(node->ownedSampleChan, node);
            ATOMIC_INC(&g_ActiveNodeCount);
            if (i + 1 > g_MaxNodeLimit) {
                g_MaxNodeLimit = i + 1;
            }
            Table_Unlock();
            return TRUE;
        }
    }
    node->isAlive = 0;
    node->slotIndex = -1;
    Table_Unlock();
    return FALSE;
}

static void BindNodeKeySafe(BASS_HRTF_Node *node, DWORD extraKey, int isHandleKey, int isDspHandle) {
    if (!node || !extraKey) return;
    Table_Lock();
    if (node->isAlive) {
        if (isHandleKey) node->handleKey = extraKey;
        if (isDspHandle) node->dspHandle = extraKey;
        HashInsertLocked(extraKey, node);
    }
    Table_Unlock();
}

static void UnregisterNodeSafe(BASS_HRTF_Node *node) {
    if (!node) return;
    int shouldRelease = 0;
    Table_Lock();
    int slot = node->slotIndex;
    if (slot >= 0 && slot < MAX_HRTF_CHANNELS && g_Nodes[slot] == node) {
        node->isAlive = 0;
        node->slotIndex = -1;
        g_Nodes[slot] = NULL;
        if (node->handleKey)       HashRemoveLocked(node->handleKey, node);
        if (node->sourceChan)      HashRemoveLocked(node->sourceChan, node);
        if (node->dspHandle)       HashRemoveLocked(node->dspHandle, node);
        if (node->ownedSampleChan) HashRemoveLocked(node->ownedSampleChan, node);
        ATOMIC_DEC(&g_ActiveNodeCount);
        // Thu gọn g_MaxNodeLimit khi đuôi mảng trống để vòng lặp UpdateListener luôn ngắn nhất!
        while (g_MaxNodeLimit > 0 && g_Nodes[g_MaxNodeLimit - 1] == NULL) {
            g_MaxNodeLimit--;
        }
        shouldRelease = 1;
    }
    Table_Unlock();

    Node_UnmarkAudible(node);
    if (shouldRelease) {
        Node_Release(node);
    }
}

// ============================================================================
// TẢI THƯ VIỆN ĐỘNG ĐA NỀN TẢNG
// ============================================================================
static BOOL LoadAllSymbols(const char* customBassPath, const char* customPhononPath) {
    if (!g_BassLib) {
        g_BassLib = LOAD_LIB(customBassPath ? customBassPath : BASS_LIB_NAME);
#if defined(IS_IOS_PLATFORM)
        if (!g_BassLib && !customBassPath) g_BassLib = LOAD_LIB(BASS_LIB_ALT);
#endif
#if !defined(_WIN32) && !defined(_WIN64) && !defined(__CYGWIN__)
        if (!g_BassLib && GET_SYM(HRTF_RTLD_DEFAULT, "BASS_StreamCreate")) {
            g_BassLib = HRTF_RTLD_DEFAULT;
        }
#endif
    }
    if (!g_PhononLib) {
        g_PhononLib = LOAD_LIB(customPhononPath ? customPhononPath : PHONON_LIB_NAME);
#if defined(IS_IOS_PLATFORM)
        if (!g_PhononLib && !customPhononPath) g_PhononLib = LOAD_LIB(PHONON_LIB_ALT);
#endif
#if !defined(_WIN32) && !defined(_WIN64) && !defined(__CYGWIN__)
        if (!g_PhononLib && GET_SYM(HRTF_RTLD_DEFAULT, "iplBinauralEffectApply")) {
            g_PhononLib = HRTF_RTLD_DEFAULT;
        }
#endif
    }
    if (!g_BassLib || !g_PhononLib) return FALSE;

    #define BIND_SYM(target, lib, sym) *(void**)(&(target)) = GET_SYM(lib, sym)

    BIND_SYM(fn_BASS_SetConfig,           g_BassLib, "BASS_SetConfig");
    BIND_SYM(fn_BASS_ErrorGetCode,        g_BassLib, "BASS_ErrorGetCode");
    BIND_SYM(fn_BASS_ChannelGetInfo,      g_BassLib, "BASS_ChannelGetInfo");
    BIND_SYM(fn_BASS_ChannelIsActive,     g_BassLib, "BASS_ChannelIsActive");
    BIND_SYM(fn_BASS_ChannelFlags,        g_BassLib, "BASS_ChannelFlags");
    BIND_SYM(fn_BASS_StreamCreate,        g_BassLib, "BASS_StreamCreate");
    BIND_SYM(fn_BASS_StreamFree,          g_BassLib, "BASS_StreamFree");
    BIND_SYM(fn_BASS_StreamPutData,       g_BassLib, "BASS_StreamPutData");
    BIND_SYM(fn_BASS_ChannelGetData,      g_BassLib, "BASS_ChannelGetData");
    BIND_SYM(fn_BASS_ChannelSetSync,      g_BassLib, "BASS_ChannelSetSync");
    BIND_SYM(fn_BASS_ChannelRemoveSync,   g_BassLib, "BASS_ChannelRemoveSync");
    BIND_SYM(fn_BASS_ChannelSetDSP,       g_BassLib, "BASS_ChannelSetDSP");
    BIND_SYM(fn_BASS_ChannelRemoveDSP,    g_BassLib, "BASS_ChannelRemoveDSP");
    BIND_SYM(fn_BASS_ChannelSetAttribute, g_BassLib, "BASS_ChannelSetAttribute");
    BIND_SYM(fn_BASS_ChannelGetAttribute, g_BassLib, "BASS_ChannelGetAttribute");
    BIND_SYM(fn_BASS_SampleGetInfo,       g_BassLib, "BASS_SampleGetInfo");
    BIND_SYM(fn_BASS_SampleGetChannel,    g_BassLib, "BASS_SampleGetChannel");

    BIND_SYM(fn_iplContextCreate,                   g_PhononLib, "iplContextCreate");
    BIND_SYM(fn_iplContextRelease,                  g_PhononLib, "iplContextRelease");
    BIND_SYM(fn_iplHRTFCreate,                      g_PhononLib, "iplHRTFCreate");
    BIND_SYM(fn_iplHRTFRelease,                     g_PhononLib, "iplHRTFRelease");
    BIND_SYM(fn_iplBinauralEffectCreate,            g_PhononLib, "iplBinauralEffectCreate");
    BIND_SYM(fn_iplBinauralEffectRelease,           g_PhononLib, "iplBinauralEffectRelease");
    BIND_SYM(fn_iplBinauralEffectReset,             g_PhononLib, "iplBinauralEffectReset");
    BIND_SYM(fn_iplBinauralEffectApply,             g_PhononLib, "iplBinauralEffectApply");
    BIND_SYM(fn_iplDirectEffectCreate,              g_PhononLib, "iplDirectEffectCreate");
    BIND_SYM(fn_iplDirectEffectRelease,             g_PhononLib, "iplDirectEffectRelease");
    BIND_SYM(fn_iplDirectEffectReset,               g_PhononLib, "iplDirectEffectReset");
    BIND_SYM(fn_iplDirectEffectApply,               g_PhononLib, "iplDirectEffectApply");
    BIND_SYM(fn_iplReflectionEffectCreate,          g_PhononLib, "iplReflectionEffectCreate");
    BIND_SYM(fn_iplReflectionEffectRelease,         g_PhononLib, "iplReflectionEffectRelease");
    BIND_SYM(fn_iplReflectionEffectReset,           g_PhononLib, "iplReflectionEffectReset");
    BIND_SYM(fn_iplReflectionEffectApply,           g_PhononLib, "iplReflectionEffectApply");
    BIND_SYM(fn_iplPathEffectCreate,                g_PhononLib, "iplPathEffectCreate");
    BIND_SYM(fn_iplPathEffectRelease,               g_PhononLib, "iplPathEffectRelease");
    BIND_SYM(fn_iplPathEffectReset,                 g_PhononLib, "iplPathEffectReset");
    BIND_SYM(fn_iplPathEffectApply,                 g_PhononLib, "iplPathEffectApply");
    BIND_SYM(fn_iplVirtualSurroundEffectCreate,     g_PhononLib, "iplVirtualSurroundEffectCreate");
    BIND_SYM(fn_iplVirtualSurroundEffectRelease,    g_PhononLib, "iplVirtualSurroundEffectRelease");
    BIND_SYM(fn_iplVirtualSurroundEffectReset,      g_PhononLib, "iplVirtualSurroundEffectReset");
    BIND_SYM(fn_iplVirtualSurroundEffectApply,      g_PhononLib, "iplVirtualSurroundEffectApply");
    BIND_SYM(fn_iplPanningEffectCreate,             g_PhononLib, "iplPanningEffectCreate");
    BIND_SYM(fn_iplPanningEffectRelease,            g_PhononLib, "iplPanningEffectRelease");
    BIND_SYM(fn_iplPanningEffectReset,              g_PhononLib, "iplPanningEffectReset");
    BIND_SYM(fn_iplPanningEffectApply,              g_PhononLib, "iplPanningEffectApply");
    BIND_SYM(fn_iplAmbisonicsEncodeEffectCreate,    g_PhononLib, "iplAmbisonicsEncodeEffectCreate");
    BIND_SYM(fn_iplAmbisonicsEncodeEffectRelease,   g_PhononLib, "iplAmbisonicsEncodeEffectRelease");
    BIND_SYM(fn_iplAmbisonicsEncodeEffectReset,     g_PhononLib, "iplAmbisonicsEncodeEffectReset");
    BIND_SYM(fn_iplAmbisonicsEncodeEffectApply,     g_PhononLib, "iplAmbisonicsEncodeEffectApply");
    BIND_SYM(fn_iplAmbisonicsRotationEffectCreate,  g_PhononLib, "iplAmbisonicsRotationEffectCreate");
    BIND_SYM(fn_iplAmbisonicsRotationEffectRelease, g_PhononLib, "iplAmbisonicsRotationEffectRelease");
    BIND_SYM(fn_iplAmbisonicsRotationEffectReset,   g_PhononLib, "iplAmbisonicsRotationEffectReset");
    BIND_SYM(fn_iplAmbisonicsRotationEffectApply,   g_PhononLib, "iplAmbisonicsRotationEffectApply");
    BIND_SYM(fn_iplAmbisonicsBinauralEffectCreate,  g_PhononLib, "iplAmbisonicsBinauralEffectCreate");
    BIND_SYM(fn_iplAmbisonicsBinauralEffectRelease, g_PhononLib, "iplAmbisonicsBinauralEffectRelease");
    BIND_SYM(fn_iplAmbisonicsBinauralEffectReset,   g_PhononLib, "iplAmbisonicsBinauralEffectReset");
    BIND_SYM(fn_iplAmbisonicsBinauralEffectApply,   g_PhononLib, "iplAmbisonicsBinauralEffectApply");

    BIND_SYM(fn_iplAudioBufferDeinterleave,         g_PhononLib, "iplAudioBufferDeinterleave");
    BIND_SYM(fn_iplAudioBufferInterleave,           g_PhononLib, "iplAudioBufferInterleave");
    BIND_SYM(fn_iplAudioBufferDownmix,              g_PhononLib, "iplAudioBufferDownmix");
    BIND_SYM(fn_iplAudioBufferMix,                  g_PhononLib, "iplAudioBufferMix");
    BIND_SYM(fn_iplCalculateRelativeDirection,      g_PhononLib, "iplCalculateRelativeDirection");
    BIND_SYM(fn_iplDistanceAttenuationCalculate,    g_PhononLib, "iplDistanceAttenuationCalculate");
    BIND_SYM(fn_iplAirAbsorptionCalculate,          g_PhononLib, "iplAirAbsorptionCalculate");
    BIND_SYM(fn_iplDirectivityCalculate,            g_PhononLib, "iplDirectivityCalculate");

    return (fn_BASS_StreamCreate && fn_BASS_ChannelSetDSP && fn_iplBinauralEffectApply);
}

// ============================================================================
// RAYCAST AABB SIÊU NHANH (Occlusion & Material Transmission)
// ============================================================================
static int RayIntersectsAABB(float ox, float oy, float oz, float dx, float dy, float dz, float maxDist,
                             float minX, float maxX, float minY, float maxY, float minZ, float maxZ) {
    float tmin = 0.0f;
    float tmax = maxDist;
    float invD, t0, t1, tmp;

    if (fabsf(dx) < 1e-6f) {
        if (ox < minX || ox > maxX) return 0;
    } else {
        invD = 1.0f / dx;
        t0 = (minX - ox) * invD;
        t1 = (maxX - ox) * invD;
        if (invD < 0.0f) { tmp = t0; t0 = t1; t1 = tmp; }
        if (t0 > tmin) tmin = t0;
        if (t1 < tmax) tmax = t1;
        if (tmax <= tmin) return 0;
    }
    if (fabsf(dy) < 1e-6f) {
        if (oy < minY || oy > maxY) return 0;
    } else {
        invD = 1.0f / dy;
        t0 = (minY - oy) * invD;
        t1 = (maxY - oy) * invD;
        if (invD < 0.0f) { tmp = t0; t0 = t1; t1 = tmp; }
        if (t0 > tmin) tmin = t0;
        if (t1 < tmax) tmax = t1;
        if (tmax <= tmin) return 0;
    }
    if (fabsf(dz) < 1e-6f) {
        if (oz < minZ || oz > maxZ) return 0;
    } else {
        invD = 1.0f / dz;
        t0 = (minZ - oz) * invD;
        t1 = (maxZ - oz) * invD;
        if (invD < 0.0f) { tmp = t0; t0 = t1; t1 = tmp; }
        if (t0 > tmin) tmin = t0;
        if (t1 < tmax) tmax = t1;
        if (tmax <= tmin) return 0;
    }
    return 1;
}

static void ComputeEnvRaycastForNode(BASS_HRTF_Node *node, float srcX, float srcY, float srcZ, float lstX, float lstY, float lstZ) {
    int count = g_EnvBoxCount;
    if (count <= 0) return;

    float dx = srcX - lstX;
    float dy = srcY - lstY;
    float dz = srcZ - lstZ;
    float dist = sqrtf(dx * dx + dy * dy + dz * dz);
    if (dist < 0.001f) {
        node->occlusion = 0.0f;
        return;
    }

    float invDist = 1.0f / dist;
    dx *= invDist; dy *= invDist; dz *= invDist;

    int hits = 0;
    float transL = 1.0f, transM = 1.0f, transH = 1.0f;

    for (int i = 0; i < count; ++i) {
        if (!g_EnvBoxes[i].active) continue;
        if (RayIntersectsAABB(lstX, lstY, lstZ, dx, dy, dz, dist,
                              g_EnvBoxes[i].minX, g_EnvBoxes[i].maxX,
                              g_EnvBoxes[i].minY, g_EnvBoxes[i].maxY,
                              g_EnvBoxes[i].minZ, g_EnvBoxes[i].maxZ)) {
            hits++;
            transL *= g_EnvBoxes[i].mat.transmission[0];
            transM *= g_EnvBoxes[i].mat.transmission[1];
            transH *= g_EnvBoxes[i].mat.transmission[2];
        }
    }

    if (hits > 0) {
        node->occlusion = (hits >= 3) ? 1.0f : (0.4f + 0.3f * (float)(hits - 1));
        node->transLow  = transL;
        node->transMid  = transM;
        node->transHigh = transH;
    } else {
        node->occlusion = 0.0f;
        node->transLow  = node->baseTransLow;
        node->transMid  = node->baseTransMid;
        node->transHigh = node->baseTransHigh;
    }
}

// ============================================================================
// CẬP NHẬT TỌA ĐỘ 3D & TÍNH HƯỚNG (TÁCH BẠCH MANUAL ATTEN & DISTANCE MODEL)
// ============================================================================
static void UpdateNode3DCoordinatesEx(BASS_HRTF_Node *node, float relX, float relY, float relZ, float listenerYawDeg, float listenerPitchDeg, int positionChanged) {
    node->relX = relX;
    node->relY = relY;
    node->relZ = relZ;

    float rawDist = sqrtf(relX * relX + relY * relY + relZ * relZ);
    float effDist = rawDist;
    float sRad = node->sourceRadius;
    if (sRad > 0.0001f) {
        effDist = (rawDist > sRad) ? (rawDist - sRad) : 0.0f;
    }

    float newDistAtten = 1.0f;
    float newGainAtten = 1.0f;
    if (node->useManualAtten) {
        float mAtten = node->manualAtten;
        if (mAtten < 0.0f) mAtten = 0.0f;
        newDistAtten = mAtten;
        newGainAtten = mAtten * node->userGain;
        if (newGainAtten <= 0.00001f && !node->slidePosActive) {
            Node_SeqBegin(node);
            node->distanceUnits = rawDist;
            node->effectiveDist = effDist;
            node->distAtten = 0.0f;
            node->gainAtten = 0.0f;
            Node_SeqEnd(node);
            return;
        }
    } else {
        float minD = node->minDist;
        float maxD = (node->maxDist > minD + 0.001f) ? node->maxDist : (minD + 1.0f);
        float atten = 1.0f;
        if (effDist >= maxD) {
            Node_SeqBegin(node);
            node->distanceUnits = rawDist;
            node->effectiveDist = effDist;
            node->distAtten = 0.0f;
            node->gainAtten = 0.0f;
            Node_SeqEnd(node);
            return;
        } else if (effDist > minD) {
            float excess = effDist - minD;
            atten = 1.0f / (1.0f + node->rolloff * excess);
            float linearFade = 1.0f - (excess / (maxD - minD));
            if (linearFade < 0.0f) linearFade = 0.0f;
            atten *= linearFade;
        }
        newDistAtten = atten;
        newGainAtten = atten * node->userGain;
    }

    float blend = effDist * node->blendStep;
    float maxB  = node->maxSpatialBlend;
    if (blend > maxB) blend = maxB;
    if (blend < 0.0f) blend = 0.0f;

    float outDirX = 0.0f, outDirY = 0.0f, outDirZ = -1.0f;
    float outDirectivity = node->directivity;

    if (rawDist > 0.0001f) {
        float yawRad   = listenerYawDeg * (3.1415926535f / 180.0f);
        float pitchRad = listenerPitchDeg * (3.1415926535f / 180.0f);

        if (fn_iplCalculateRelativeDirection && g_Context) {
            IPLVector3 srcPos = { relX, relZ, -relY };
            IPLVector3 lstPos = { 0.0f, 0.0f, 0.0f };

            float cosP = cosf(pitchRad);
            float sinP = sinf(pitchRad);
            float cosY = cosf(yawRad);
            float sinY = sinf(yawRad);

            IPLVector3 ahead = { sinY * cosP, sinP, -cosY * cosP };
            IPLVector3 up    = { -sinY * sinP, cosP, cosY * sinP };

            IPLVector3 dir = fn_iplCalculateRelativeDirection(g_Context, srcPos, lstPos, ahead, up);
            outDirX = dir.x;
            outDirY = dir.y;
            outDirZ = dir.z;
        } else {
            float rx = relX, ry = relY, rz = relZ;
            if (fabsf(listenerYawDeg) > 0.001f) {
                float cosA = cosf(yawRad), sinA = sinf(yawRad);
                float rotX = cosA * rx - sinA * ry;
                float rotY = sinA * rx + cosA * ry;
                rx = rotX; ry = rotY;
            }
            if (fabsf(listenerPitchDeg) > 0.001f) {
                float cosP = cosf(pitchRad), sinP = sinf(pitchRad);
                float rotY = cosP * ry + sinP * rz;
                float rotZ = -sinP * ry + cosP * rz;
                ry = rotY; rz = rotZ;
            }
            float invRaw = 1.0f / rawDist;
            outDirX = rx * invRaw;
            outDirY = rz * invRaw;
            outDirZ = -ry * invRaw;
        }

        if (node->useDipoleCalc && fn_iplDirectivityCalculate && g_Context) {
            IPLCoordinateSpace3 srcSpace;
            srcSpace.ahead.x  = node->srcAheadX;
            srcSpace.ahead.y  = node->srcAheadZ;
            srcSpace.ahead.z  = -node->srcAheadY;
            srcSpace.up.x     = 0.0f; srcSpace.up.y = 1.0f; srcSpace.up.z = 0.0f;
            srcSpace.right.x  = 1.0f; srcSpace.right.y = 0.0f; srcSpace.right.z = 0.0f;
            srcSpace.origin.x = relX; srcSpace.origin.y = relZ; srcSpace.origin.z = -relY;
            IPLVector3 lstOrigin = { 0.0f, 0.0f, 0.0f };
            IPLDirectivity dirModel = { node->dipoleWeight, node->dipolePower, NULL, NULL };
            outDirectivity = fn_iplDirectivityCalculate(g_Context, srcSpace, lstOrigin, &dirModel);
        }
    }

    // Seqlock commit: bao dam Audio Thread doc dong bo tron bo (dirX, dirY, dirZ, blend, atten)
    Node_SeqBegin(node);
    node->distanceUnits = rawDist;
    node->effectiveDist = effDist;
    node->distAtten     = newDistAtten;
    node->gainAtten     = newGainAtten;
    node->spatialBlend  = blend;
    node->dirX          = outDirX;
    node->dirY          = outDirY;
    node->dirZ          = outDirZ;
    node->directivity   = outDirectivity;
    Node_SeqEnd(node);

    if (positionChanged && g_AutoEnvRaycast && node->useWorldPos && node->useDirectFilter) {
        ComputeEnvRaycastForNode(node, node->worldX, node->worldY, node->worldZ, g_ListenerX, g_ListenerY, g_ListenerZ);
    }
}

// ============================================================================
// LAZY INITIALIZATION CHO CÁC HIỆU ỨNG STEAMAUDIO (THREAD-SAFE)
// ============================================================================
static BOOL EnsureErDelayAllocated(BASS_HRTF_Node *node) {
    if (node->erDelayMem) return TRUE;
    float *mem = (float*)calloc((size_t)(REVERB_DELAY_LINE_SIZE * 2), sizeof(float));
    if (!mem) return FALSE;
    MEMORY_BARRIER();
    if (!ATOMIC_CAS_PTR(&node->erDelayMem, mem, NULL)) {
        free(mem);
    }
    return TRUE;
}

static inline int32_t Node_EffRate(BASS_HRTF_Node *node) {
    return (node && node->sampleRate > 0) ? (int32_t)node->sampleRate : (int32_t)g_SampleRate;
}

static inline IPLHRTF Node_EffHRTF(BASS_HRTF_Node *node) {
    return (node && node->nodeHrtf) ? node->nodeHrtf : g_HRTF;
}

static BOOL EnsureDirectEffectCreated(BASS_HRTF_Node *node) {
    if (!fn_iplDirectEffectCreate || !g_Context) return FALSE;
    Node_LockInit(node);
    IPLAudioSettings audioSettings = { Node_EffRate(node), node->frameSize };
    if (!node->directEffect) {
        IPLDirectEffectSettings dirSettings = { 1 };
        IPLDirectEffect newEffect = NULL;
        if (fn_iplDirectEffectCreate(g_Context, &audioSettings, &dirSettings, &newEffect) == IPL_STATUS_SUCCESS) {
            MEMORY_BARRIER();
            node->directEffect = newEffect;
        }
    }
    if (!node->directEffectStereo && node->sourceChans >= 2) {
        IPLDirectEffectSettings dirSettings2 = { 2 };
        IPLDirectEffect newEffect2 = NULL;
        if (fn_iplDirectEffectCreate(g_Context, &audioSettings, &dirSettings2, &newEffect2) == IPL_STATUS_SUCCESS) {
            MEMORY_BARRIER();
            node->directEffectStereo = newEffect2;
        }
    }
    BOOL ok = (node->directEffect != NULL);
    Node_UnlockInit(node);
    return ok;
}

static BOOL EnsureReflectionEffectCreated(BASS_HRTF_Node *node) {
    if (!EnsureErDelayAllocated(node)) return FALSE;
    if (node->reflectionEffect) return TRUE;
    if (!fn_iplReflectionEffectCreate || !g_Context) return FALSE;
    Node_LockInit(node);
    if (!node->reflectionEffect) {
        int32_t effRate = Node_EffRate(node);
        IPLAudioSettings audioSettings = { effRate, node->frameSize };
        IPLReflectionEffectSettings refSettings;
        memset(&refSettings, 0, sizeof(refSettings));
        refSettings.type        = IPL_REFLECTIONEFFECTTYPE_PARAMETRIC;
        refSettings.irSize      = effRate * 2;
        refSettings.numChannels = 1;
        IPLReflectionEffect newEffect = NULL;
        if (fn_iplReflectionEffectCreate(g_Context, &audioSettings, &refSettings, &newEffect) == IPL_STATUS_SUCCESS) {
            MEMORY_BARRIER();
            node->reflectionEffect = newEffect;
        }
    }
    BOOL ok = (node->reflectionEffect != NULL);
    Node_UnlockInit(node);
    return ok;
}

static BOOL EnsureAmbisonicsCreated(BASS_HRTF_Node *node) {
    if (node->ambiEncodeEffect && node->ambiRotateEffect && node->ambiBinauralEffect) return TRUE;
    if (!fn_iplAmbisonicsEncodeEffectCreate || !fn_iplAmbisonicsRotationEffectCreate || !fn_iplAmbisonicsBinauralEffectCreate || !g_Context) return FALSE;
    Node_LockInit(node);
    IPLAudioSettings audioSettings = { Node_EffRate(node), node->frameSize };
    IPLHRTF effHrtf = Node_EffHRTF(node);
    int maxOrder = 3;

    if (!node->ambiEncodeEffect) {
        IPLAmbisonicsEncodeEffectSettings encSet = { maxOrder };
        IPLAmbisonicsEncodeEffect eff = NULL;
        if (fn_iplAmbisonicsEncodeEffectCreate(g_Context, &audioSettings, &encSet, &eff) == IPL_STATUS_SUCCESS) {
            MEMORY_BARRIER();
            node->ambiEncodeEffect = eff;
        }
    }
    if (!node->ambiRotateEffect) {
        IPLAmbisonicsRotationEffectSettings rotSet = { maxOrder };
        IPLAmbisonicsRotationEffect eff = NULL;
        if (fn_iplAmbisonicsRotationEffectCreate(g_Context, &audioSettings, &rotSet, &eff) == IPL_STATUS_SUCCESS) {
            MEMORY_BARRIER();
            node->ambiRotateEffect = eff;
        }
    }
    if (!node->ambiBinauralEffect) {
        IPLAmbisonicsBinauralEffectSettings binSet = { effHrtf, maxOrder };
        IPLAmbisonicsBinauralEffect eff = NULL;
        if (fn_iplAmbisonicsBinauralEffectCreate(g_Context, &audioSettings, &binSet, &eff) == IPL_STATUS_SUCCESS) {
            MEMORY_BARRIER();
            node->ambiBinauralEffect = eff;
        }
    }
    BOOL ok = (node->ambiEncodeEffect && node->ambiRotateEffect && node->ambiBinauralEffect);
    Node_UnlockInit(node);
    return ok;
}

static BOOL EnsurePathEffectCreated(BASS_HRTF_Node *node) {
    if (node->pathEffect && EnsureAmbisonicsCreated(node)) return TRUE;
    if (!fn_iplPathEffectCreate || !g_Context) return FALSE;
    if (!EnsureAmbisonicsCreated(node)) return FALSE;
    Node_LockInit(node);
    if (!node->pathEffect) {
        IPLAudioSettings audioSettings = { Node_EffRate(node), node->frameSize };
        IPLPathEffectSettings pathSet;
        memset(&pathSet, 0, sizeof(pathSet));
        pathSet.maxOrder = 1;
        pathSet.spatialize = 0;
        pathSet.speakerLayout.type = IPL_SPEAKERLAYOUTTYPE_STEREO;
        pathSet.hrtf = Node_EffHRTF(node);
        IPLPathEffect newEffect = NULL;
        if (fn_iplPathEffectCreate(g_Context, &audioSettings, &pathSet, &newEffect) == IPL_STATUS_SUCCESS) {
            MEMORY_BARRIER();
            node->pathEffect = newEffect;
        }
    }
    BOOL ok = (node->pathEffect != NULL);
    Node_UnlockInit(node);
    return ok;
}

static BOOL EnsureVirtualSurroundCreated(BASS_HRTF_Node *node) {
    if (node->virtualSurroundEffect) return TRUE;
    if (!fn_iplVirtualSurroundEffectCreate || !g_Context) return FALSE;
    Node_LockInit(node);
    if (!node->virtualSurroundEffect) {
        IPLAudioSettings audioSettings = { Node_EffRate(node), node->frameSize };
        IPLVirtualSurroundEffectSettings vsSet;
        memset(&vsSet, 0, sizeof(vsSet));
        vsSet.speakerLayout.type = IPL_SPEAKERLAYOUTTYPE_STEREO;
        vsSet.hrtf = Node_EffHRTF(node);
        IPLVirtualSurroundEffect newEffect = NULL;
        if (fn_iplVirtualSurroundEffectCreate(g_Context, &audioSettings, &vsSet, &newEffect) == IPL_STATUS_SUCCESS) {
            MEMORY_BARRIER();
            node->virtualSurroundEffect = newEffect;
        }
    }
    BOOL ok = (node->virtualSurroundEffect != NULL);
    Node_UnlockInit(node);
    return ok;
}

static BOOL EnsurePanningEffectCreated(BASS_HRTF_Node *node) {
    if (node->panningEffect) return TRUE;
    if (!fn_iplPanningEffectCreate || !g_Context) return FALSE;
    Node_LockInit(node);
    if (!node->panningEffect) {
        IPLAudioSettings audioSettings = { Node_EffRate(node), node->frameSize };
        IPLPanningEffectSettings panSet;
        memset(&panSet, 0, sizeof(panSet));
        panSet.speakerLayout.type = IPL_SPEAKERLAYOUTTYPE_STEREO;
        IPLPanningEffect newEffect = NULL;
        if (fn_iplPanningEffectCreate(g_Context, &audioSettings, &panSet, &newEffect) == IPL_STATUS_SUCCESS) {
            MEMORY_BARRIER();
            node->panningEffect = newEffect;
        }
    }
    BOOL ok = (node->panningEffect != NULL);
    Node_UnlockInit(node);
    return ok;
}

// CHỈ GỌI TRÊN AUDIO THREAD!
static void ApplyPendingResetsOnAudioThread(BASS_HRTF_Node *node, long mask) {
    if (!node || !mask) return;
    if (mask & RESET_BIT_BINAURAL) {
        if (node->binauralEffect && fn_iplBinauralEffectReset) {
            fn_iplBinauralEffectReset(node->binauralEffect);
        }
        ResetBiquadStates(node);
    }
    if (mask & RESET_BIT_DIRECT) {
        if (node->directEffect && fn_iplDirectEffectReset) fn_iplDirectEffectReset(node->directEffect);
        if (node->directEffectStereo && fn_iplDirectEffectReset) fn_iplDirectEffectReset(node->directEffectStereo);
    }
    if (mask & RESET_BIT_REFLECTION) {
        if (node->reflectionEffect && fn_iplReflectionEffectReset) fn_iplReflectionEffectReset(node->reflectionEffect);
        if (node->erDelayMem) {
            memset(node->erDelayMem, 0, (size_t)(REVERB_DELAY_LINE_SIZE * 2) * sizeof(float));
        }
        node->erLpStateL = 0.0f;
        node->erLpStateR = 0.0f;
        node->erWriteIdx = 0;
    }
    if ((mask & RESET_BIT_PATH) && node->pathEffect && fn_iplPathEffectReset) {
        fn_iplPathEffectReset(node->pathEffect);
    }
    if ((mask & RESET_BIT_SURROUND) && node->virtualSurroundEffect && fn_iplVirtualSurroundEffectReset) {
        fn_iplVirtualSurroundEffectReset(node->virtualSurroundEffect);
    }
    if ((mask & RESET_BIT_PANNING) && node->panningEffect && fn_iplPanningEffectReset) {
        fn_iplPanningEffectReset(node->panningEffect);
    }
    if (mask & RESET_BIT_AMBISONICS) {
        if (node->ambiEncodeEffect && fn_iplAmbisonicsEncodeEffectReset) fn_iplAmbisonicsEncodeEffectReset(node->ambiEncodeEffect);
        if (node->ambiRotateEffect && fn_iplAmbisonicsRotationEffectReset) fn_iplAmbisonicsRotationEffectReset(node->ambiRotateEffect);
        if (node->ambiBinauralEffect && fn_iplAmbisonicsBinauralEffectReset) fn_iplAmbisonicsBinauralEffectReset(node->ambiBinauralEffect);
    }
}

static void RebuildNodeForFrameSize(BASS_HRTF_Node *node, int newFs) {
    newFs = SanitizeFrameSize(newFs);
    int32_t effRate = Node_EffRate(node);
    IPLHRTF wantHrtf = GetOrCreateHRTFForRate(effRate, newFs);
    if (node->frameSize == newFs && node->binauralEffect && node->nodeHrtf == wantHrtf && node->ringCapFrames >= newFs) return;

    Node_LockInit(node);
    EnsureNodeRingCapacity(node, newFs);

    int savedDirect   = node->useDirectFilter;
    int savedReflect  = node->useReflectionEffect;
    int savedPath     = node->usePathEffect;
    int savedSurround = node->useVirtualSurround;
    int savedAmbi     = node->useAmbisonics;

    Node_ReleaseEffects(node);
    node->frameSize = newFs;
    node->nodeHrtf  = wantHrtf;
    ResetBiquadStates(node);

    IPLAudioSettings audioSettings = { effRate, newFs };
    IPLBinauralEffectSettings binSettings = { wantHrtf ? wantHrtf : g_HRTF };
    fn_iplBinauralEffectCreate(g_Context, &audioSettings, &binSettings, &node->binauralEffect);
    Node_UnlockInit(node);

    if (savedDirect) { EnsureDirectEffectCreated(node); node->useDirectFilter = 1; }
    if (savedReflect) { EnsureReflectionEffectCreated(node); node->useReflectionEffect = 1; }
    if (savedPath) { EnsurePathEffectCreated(node); node->usePathEffect = 1; }
    if (savedSurround || node->panningMode == BASS_HRTF_MODE_VIRTUAL_SURROUND) { EnsureVirtualSurroundCreated(node); node->useVirtualSurround = savedSurround; }
    if (node->panningMode == BASS_HRTF_MODE_PANNING) EnsurePanningEffectCreated(node);
    if (savedAmbi || node->panningMode == BASS_HRTF_MODE_AMBISONICS) { EnsureAmbisonicsCreated(node); node->useAmbisonics = savedAmbi; }

    node->ringInFrames = 0;
    node->ringOutReadPos = 0;
    node->ringOutWritePos = 0;
    node->dspFifoPrimed = 0;
    node->dspBlocksProcessed = 0;
}

// ============================================================================
// CẬP NHẬT HIỆU ỨNG TRƯỢT (SLIDE 3D ONCE/LOOP/PINGPONG + SUY HAO ĐỒNG BỘ)
// ============================================================================
static void UpdateSlideAnimations(BASS_HRTF_Node *node) {
    float dtMs = (float)node->frameSize * 1000.0f / (float)(node->sampleRate > 0 ? node->sampleRate : 44100);

    if (node->slidePosActive) {
        node->slidePosElapsedMs += dtMs;
        float dur = (node->slidePosTotalMs > 0.1f) ? node->slidePosTotalMs : 1.0f;
        float t = 1.0f;
        int sMode = node->slidePosMode;

        if (sMode == BASS_HRTF_SLIDE_LOOP) {
            float cyc = fmodf(node->slidePosElapsedMs, dur);
            if (cyc < 0.0f) cyc += dur;
            t = cyc / dur;
        } else if (sMode == BASS_HRTF_SLIDE_PINGPONG) {
            float cyc = fmodf(node->slidePosElapsedMs / dur, 2.0f);
            if (cyc < 0.0f) cyc += 2.0f;
            t = (cyc <= 1.0f) ? cyc : (2.0f - cyc);
        } else {
            t = node->slidePosElapsedMs / dur;
            if (t >= 1.0f) {
                t = 1.0f;
                node->slidePosActive = 0;
            }
        }

        float curX = node->slideStartX + (node->slideTargetX - node->slideStartX) * t;
        float curY = node->slideStartY + (node->slideTargetY - node->slideStartY) * t;
        float curZ = node->slideStartZ + (node->slideTargetZ - node->slideStartZ) * t;

        float rx = node->useWorldPos ? (curX - g_ListenerX) : curX;
        float ry = node->useWorldPos ? (curY - g_ListenerY) : curY;
        float rz = node->useWorldPos ? (curZ - g_ListenerZ) : curZ;

        // Đồng bộ suy hao âm lượng theo khoảng cách thực tế tại từng frame trượt!
        if (node->slideLinearVolStep > 0.0f) {
            float dist = sqrtf(rx * rx + ry * ry + rz * rz);
            float linAtten = 1.0f - dist * (node->slideLinearVolStep * 0.01f);
            if (linAtten < 0.0f) linAtten = 0.0f;
            node->manualAtten = linAtten;
            node->useManualAtten = 1;
        } else if (node->slideStartAtten >= 0.0f && node->slideEndAtten >= 0.0f) {
            node->manualAtten = node->slideStartAtten + (node->slideEndAtten - node->slideStartAtten) * t;
            node->useManualAtten = 1;
        } else if (node->useManualAtten && node->slideLinearVolStep < 0.0f) {
            // SlidePosition gọi sau Set3D mà không truyền volumeStep -> dùng mô hình khoảng cách tự nhiên của C thay vì khóa cứng ở userGain cũ!
            node->useManualAtten = 0;
        }

        if (node->useWorldPos) {
            node->worldX = curX;
            node->worldY = curY;
            node->worldZ = curZ;
        }
        UpdateNode3DCoordinatesEx(node, rx, ry, rz, g_ListenerYaw, g_ListenerPitch, 1);
    }

    if (node->slideAttrActive) {
        node->slideAttrElapsedMs += dtMs;
        float t = (node->slideAttrTotalMs > 0.0f) ? (node->slideAttrElapsedMs / node->slideAttrTotalMs) : 1.0f;
        if (t >= 1.0f) {
            t = 1.0f;
            node->slideAttrActive = 0;
        }
        float curVal = node->slideAttrStart + (node->slideAttrTarget - node->slideAttrStart) * t;

        if (node->slideAttrType == 1) {
            node->occlusion = (curVal < 0.0f) ? 0.0f : ((curVal > 1.0f) ? 1.0f : curVal);
        } else if (node->slideAttrType == 2) {
            float maxB = (curVal < 0.0f) ? 0.0f : ((curVal > 1.0f) ? 1.0f : curVal);
            node->maxSpatialBlend = maxB;
            float blend = node->effectiveDist * node->blendStep;
            if (blend > maxB) blend = maxB;
            if (blend < 0.0f) blend = 0.0f;
            Node_SeqBegin(node);
            node->spatialBlend = blend;
            Node_SeqEnd(node);
        } else if (node->slideAttrType == 3) {
            float ug = (curVal < 0.0f) ? 0.0f : curVal;
            node->userGain = ug;
            Node_SeqBegin(node);
            node->gainAtten = node->distAtten * ug;
            Node_SeqEnd(node);
        } else if (node->slideAttrType == 4) {
            node->airAbsorption = (curVal < 0.0f) ? 0.0f : curVal;
        } else if (node->slideAttrType == 5) {
            node->reverbWetMix = (curVal < 0.0f) ? 0.0f : ((curVal > 1.0f) ? 1.0f : curVal);
        }
    }
}

// ============================================================================
// CORE PROCESSING PIPELINE (ZERO-CLICK, SMART HEADROOM, ADAPTIVE LOD)
// ============================================================================
static inline float SmoothLimitFloat(float x) {
    // Soft knee nhe nhang cho Float32 (ket hop Master Limiter chan tuyet doi <= 0.96 o bus tong)
    if (x > 0.98f) {
        float d = x - 0.98f;
        return 0.98f + 0.37f * (d / (0.37f + d));
    } else if (x < -0.98f) {
        float d = -x - 0.98f;
        return -0.98f - 0.37f * (d / (0.37f + d));
    }
    return x;
}

static inline float SmoothLimitInt16(float x) {
    if (x > 0.92f) {
        float d = (x - 0.92f) * 12.5f;
        return 0.92f + 0.08f * (d / (1.0f + d));
    } else if (x < -0.92f) {
        float d = (-x - 0.92f) * 12.5f;
        return -0.92f - 0.08f * (d / (1.0f + d));
    }
    return x;
}

// ============================================================================
// BIQUAD EQ & PHASE-COHERENT WARMTH / SUB-BASS ILD FIX (ZERO LATENCY)
// ============================================================================
#define HRTF_PI 3.14159265358979323846f

static void Biquad_SetLowShelf(StereoBiquad *bq, float sr, float fc, float dBgain, float slopeQ) {
    if (fabsf(dBgain) < 0.01f) {
        bq->b0 = 1.0f; bq->b1 = 0.0f; bq->b2 = 0.0f; bq->a1 = 0.0f; bq->a2 = 0.0f;
        return;
    }
    float A  = powf(10.0f, dBgain / 40.0f);
    float w0 = 2.0f * HRTF_PI * fc / sr;
    float cosW = cosf(w0), sinW = sinf(w0);
    float alpha = sinW / (2.0f * slopeQ);
    float twoSqrtAalpha = 2.0f * sqrtf(A) * alpha;

    float b0 =      A * ((A + 1.0f) - (A - 1.0f) * cosW + twoSqrtAalpha);
    float b1 = 2.0f*A * ((A - 1.0f) - (A + 1.0f) * cosW);
    float b2 =      A * ((A + 1.0f) - (A - 1.0f) * cosW - twoSqrtAalpha);
    float a0 =           (A + 1.0f) + (A - 1.0f) * cosW + twoSqrtAalpha;
    float a1 = -2.0f *  ((A - 1.0f) + (A + 1.0f) * cosW);
    float a2 =           (A + 1.0f) + (A - 1.0f) * cosW - twoSqrtAalpha;

    float invA0 = 1.0f / a0;
    bq->b0 = b0 * invA0; bq->b1 = b1 * invA0; bq->b2 = b2 * invA0;
    bq->a1 = a1 * invA0; bq->a2 = a2 * invA0;
}

static void Biquad_SetHighShelf(StereoBiquad *bq, float sr, float fc, float dBgain, float slopeQ) {
    if (fabsf(dBgain) < 0.01f) {
        bq->b0 = 1.0f; bq->b1 = 0.0f; bq->b2 = 0.0f; bq->a1 = 0.0f; bq->a2 = 0.0f;
        return;
    }
    float A  = powf(10.0f, dBgain / 40.0f);
    float w0 = 2.0f * HRTF_PI * fc / sr;
    float cosW = cosf(w0), sinW = sinf(w0);
    float alpha = sinW / (2.0f * slopeQ);
    float twoSqrtAalpha = 2.0f * sqrtf(A) * alpha;

    float b0 =       A * ((A + 1.0f) + (A - 1.0f) * cosW + twoSqrtAalpha);
    float b1 = -2.0f*A * ((A - 1.0f) + (A + 1.0f) * cosW);
    float b2 =       A * ((A + 1.0f) + (A - 1.0f) * cosW - twoSqrtAalpha);
    float a0 =            (A + 1.0f) - (A - 1.0f) * cosW + twoSqrtAalpha;
    float a1 =  2.0f *   ((A - 1.0f) - (A + 1.0f) * cosW);
    float a2 =            (A + 1.0f) - (A - 1.0f) * cosW - twoSqrtAalpha;

    float invA0 = 1.0f / a0;
    bq->b0 = b0 * invA0; bq->b1 = b1 * invA0; bq->b2 = b2 * invA0;
    bq->a1 = a1 * invA0; bq->a2 = a2 * invA0;
}

static void Biquad_SetPeaking(StereoBiquad *bq, float sr, float fc, float dBgain, float Q) {
    if (fabsf(dBgain) < 0.01f) {
        bq->b0 = 1.0f; bq->b1 = 0.0f; bq->b2 = 0.0f; bq->a1 = 0.0f; bq->a2 = 0.0f;
        return;
    }
    float A  = powf(10.0f, dBgain / 40.0f);
    float w0 = 2.0f * HRTF_PI * fc / sr;
    float cosW = cosf(w0), sinW = sinf(w0);
    float alpha = sinW / (2.0f * Q);

    float b0 = 1.0f + alpha * A;
    float b1 = -2.0f * cosW;
    float b2 = 1.0f - alpha * A;
    float a0 = 1.0f + alpha / A;
    float a1 = -2.0f * cosW;
    float a2 = 1.0f - alpha / A;

    float invA0 = 1.0f / a0;
    bq->b0 = b0 * invA0; bq->b1 = b1 * invA0; bq->b2 = b2 * invA0;
    bq->a1 = a1 * invA0; bq->a2 = a2 * invA0;
}

static void Biquad_ProcessStereo(StereoBiquad *bq, float * __restrict outL, float * __restrict outR, int fs) {
    float b0 = bq->b0, b1 = bq->b1, b2 = bq->b2, a1 = bq->a1, a2 = bq->a2;
    if (b0 == 1.0f && b1 == 0.0f && b2 == 0.0f && a1 == 0.0f && a2 == 0.0f) return;
    float z1L = bq->z1L, z2L = bq->z2L;
    float z1R = bq->z1R, z2R = bq->z2R;
    for (int i = 0; i < fs; ++i) {
        float xL = outL[i];
        float yL = b0 * xL + z1L;
        z1L = b1 * xL - a1 * yL + z2L;
        z2L = b2 * xL - a2 * yL;
        outL[i] = yL;

        float xR = outR[i];
        float yR = b0 * xR + z1R;
        z1R = b1 * xR - a1 * yR + z2R;
        z2R = b2 * xR - a2 * yR;
        outR[i] = yR;
    }
    // Anti-denormal guard
    if (fabsf(z1L) < 1e-20f) z1L = 0.0f;
    if (fabsf(z2L) < 1e-20f) z2L = 0.0f;
    if (fabsf(z1R) < 1e-20f) z1R = 0.0f;
    if (fabsf(z2R) < 1e-20f) z2R = 0.0f;
    bq->z1L = z1L; bq->z2L = z2L;
    bq->z1R = z1R; bq->z2R = z2R;
}

static void Biquad_SetButterworth2(StereoBiquad *bq, float sr, float fc, int isHighPass) {
    float w0 = 2.0f * HRTF_PI * fc / sr;
    float cosW = cosf(w0), sinW = sinf(w0);
    float alpha = sinW / 1.41421356f;
    float b0, b1, b2;
    if (isHighPass) {
        b0 =  (1.0f + cosW) * 0.5f;
        b1 = -(1.0f + cosW);
        b2 =  (1.0f + cosW) * 0.5f;
    } else {
        b0 =  (1.0f - cosW) * 0.5f;
        b1 =   1.0f - cosW;
        b2 =  (1.0f - cosW) * 0.5f;
    }
    float a0 = 1.0f + alpha;
    float a1 = -2.0f * cosW;
    float a2 = 1.0f - alpha;
    float invA0 = 1.0f / a0;
    bq->b0 = b0 * invA0; bq->b1 = b1 * invA0; bq->b2 = b2 * invA0;
    bq->a1 = a1 * invA0; bq->a2 = a2 * invA0;
}

static void EnsureSubCrossoverCoeffs(BASS_HRTF_Node *node, DWORD srDword) {
    if (node->subXoverRate == srDword) return;
    float sr = (srDword >= 8000) ? (float)srDword : 44100.0f;
    Biquad_SetButterworth2(&node->subLp1, sr, 160.0f, 0);
    Biquad_SetButterworth2(&node->subLp2, sr, 160.0f, 0);
    Biquad_SetButterworth2(&node->subHp1, sr, 160.0f, 1);
    Biquad_SetButterworth2(&node->subHp2, sr, 160.0f, 1);
    node->subXoverRate = srDword;
}

static void Biquad_ProcessMonoCopy(StereoBiquad *bq, const float *src, float *dst, int fs) {
    float b0 = bq->b0, b1 = bq->b1, b2 = bq->b2, a1 = bq->a1, a2 = bq->a2;
    float z1 = bq->z1L, z2 = bq->z2L;
    for (int i = 0; i < fs; ++i) {
        float x = src[i];
        float y = b0 * x + z1;
        z1 = b1 * x - a1 * y + z2;
        z2 = b2 * x - a2 * y;
        dst[i] = y;
    }
    if (fabsf(z1) < 1e-20f) z1 = 0.0f;
    if (fabsf(z2) < 1e-20f) z2 = 0.0f;
    bq->z1L = z1; bq->z2L = z2;
}

static void Biquad_ProcessStereoCopy(StereoBiquad *bq, const float *srcL, const float *srcR, float *dstL, float *dstR, int fs) {
    float b0 = bq->b0, b1 = bq->b1, b2 = bq->b2, a1 = bq->a1, a2 = bq->a2;
    float z1L = bq->z1L, z2L = bq->z2L;
    float z1R = bq->z1R, z2R = bq->z2R;
    for (int i = 0; i < fs; ++i) {
        float xL = srcL[i];
        float yL = b0 * xL + z1L;
        z1L = b1 * xL - a1 * yL + z2L;
        z2L = b2 * xL - a2 * yL;
        dstL[i] = yL;

        float xR = srcR[i];
        float yR = b0 * xR + z1R;
        z1R = b1 * xR - a1 * yR + z2R;
        z2R = b2 * xR - a2 * yR;
        dstR[i] = yR;
    }
    if (fabsf(z1L) < 1e-20f) z1L = 0.0f;
    if (fabsf(z2L) < 1e-20f) z2L = 0.0f;
    if (fabsf(z1R) < 1e-20f) z1R = 0.0f;
    if (fabsf(z2R) < 1e-20f) z2R = 0.0f;
    bq->z1L = z1L; bq->z2L = z2L;
    bq->z1R = z1R; bq->z2R = z2R;
}

static void ApplyWarmthAndToneShaping(BASS_HRTF_Node *node, float * __restrict outL, float * __restrict outR,
                                      int fs, float smoothDirX, float smoothBlend, float distUnits, int usedSubCrossover) {
    int profile = g_ToneProfile;
    if (profile == BASS_HRTF_TONE_RAW) return;

    DWORD srDword = (node->sampleRate > 0) ? node->sampleRate : (DWORD)g_SampleRate;
    float sr = (float)srDword;
    if (sr < 8000.0f) sr = 44100.0f;

    // 1. Sub-Bass (< 160Hz) Phase-Coherent M/S ILD Fix (cho Surround/Ambisonics khi khong qua LR4 sub crossover):
    if (!usedSubCrossover && smoothBlend > 0.02f) {
        float alpha = 1.0f - expf(-2.0f * HRTF_PI * 160.0f / sr);
        // Right source => dirX > 0 => muon R > L => S = 0.5*(L-R) am (-dirX * 0.22)
        float targetSideScale = -smoothDirX * 0.22f * smoothBlend;
        float mLp = node->bassMidLp;
        float sLp = node->bassSideLp;
        for (int i = 0; i < fs; ++i) {
            float L = outL[i];
            float R = outR[i];
            float M = 0.5f * (L + R);
            float S = 0.5f * (L - R);
            mLp += alpha * (M - mLp);
            sLp += alpha * (S - sLp);
            float S_fixed = (S - sLp) + mLp * targetSideScale;
            outL[i] = M + S_fixed;
            outR[i] = M - S_fixed;
        }
        if (fabsf(mLp) < 1e-20f) mLp = 0.0f;
        if (fabsf(sLp) < 1e-20f) sLp = 0.0f;
        node->bassMidLp  = mLp;
        node->bassSideLp = sLp;
    }

    // 2. Biquad Warmth, Near-Field Proximity & De-Harsh (ty le theo eqScale de tuong thich o d=0m)
    float prox = (distUnits < 3.5f) ? (1.0f - distUnits / 3.5f) : 0.0f;
    if (prox < 0.0f) prox = 0.0f;
    if (prox > 1.0f) prox = 1.0f;
    prox *= smoothBlend;

    if (profile != node->lastToneProfile || srDword != node->lastEqRate ||
        fabsf(prox - node->lastProxBoost) > 0.03f || fabsf(smoothBlend - node->lastEqBlend) > 0.03f) {
        float eqScale = 0.20f + 0.80f * smoothBlend;
        float lowFc = 230.0f, lowDb = (1.8f + 1.0f * prox) * eqScale;
        float midFc = 550.0f, midDb = 0.9f * eqScale, midQ = 0.80f;
        float hiFc  = 8500.0f, hiDb = -1.8f * eqScale;

        if (profile == BASS_HRTF_TONE_NATURAL) {
            lowFc = 220.0f; lowDb = (1.1f + 0.7f * prox) * eqScale;
            midDb = 0.4f * eqScale;
            hiFc  = 9000.0f; hiDb = -0.8f * eqScale;
        } else if (profile == BASS_HRTF_TONE_CRISP) {
            lowFc = 210.0f; lowDb = (0.3f + 0.3f * prox) * eqScale;
            midDb = 0.0f;
            hiFc  = 8500.0f; hiDb = 0.4f * eqScale;
        }
        Biquad_SetLowShelf(&node->eqLowShelf, sr, lowFc, lowDb, 0.707f);
        Biquad_SetPeaking(&node->eqMidBody, sr, midFc, midDb, midQ);
        Biquad_SetHighShelf(&node->eqHighShelf, sr, hiFc, hiDb, 0.707f);
        node->lastToneProfile = profile;
        node->lastProxBoost   = prox;
        node->lastEqRate      = srDword;
        node->lastEqBlend     = smoothBlend;
    }

    Biquad_ProcessStereo(&node->eqLowShelf,  outL, outR, fs);
    Biquad_ProcessStereo(&node->eqMidBody,   outL, outR, fs);
    Biquad_ProcessStereo(&node->eqHighShelf, outL, outR, fs);
}

static void ApplyEarlyReflectionsAndReverb(BASS_HRTF_Node *node, HRTF_ScratchBuf *sc, const float *monoIn, float *outL, float *outR, int fs) {
    float wet = node->reverbWetMix;
    if (wet <= 0.001f) return;

    float rtLow  = node->reverbTimes[0];
    float rtMid  = node->reverbTimes[1];
    float rtHigh = node->reverbTimes[2];
    float eqLow  = node->reverbEq[0];
    float eqMid  = node->reverbEq[1];
    float eqHigh = node->reverbEq[2];
    int delaySamples = (int)(node->reverbDelayMs * 0.001f * (float)g_SampleRate);
    if (delaySamples < 16) delaySamples = 16;
    if (delaySamples > 1200) delaySamples = 1200;

    int hasSteamParametric = 0;
    if (node->reflectionEffect && fn_iplReflectionEffectApply) {
        IPLReflectionEffectParams refParams;
        memset(&refParams, 0, sizeof(refParams));
        refParams.type           = IPL_REFLECTIONEFFECTTYPE_PARAMETRIC;
        refParams.reverbTimes[0] = rtLow;
        refParams.reverbTimes[1] = rtMid;
        refParams.reverbTimes[2] = rtHigh;
        refParams.eq[0]          = eqLow;
        refParams.eq[1]          = eqMid;
        refParams.eq[2]          = eqHigh;
        refParams.delay          = delaySamples;
        refParams.irSize         = g_SampleRate * 2;
        refParams.numChannels    = 1;

        IPLAudioBuffer inB = { 1, fs, (float**)&monoIn };
        fn_iplReflectionEffectApply(node->reflectionEffect, &refParams, &inB, &sc->revBuf, NULL);
        hasSteamParametric = 1;
    }

    if (!node->erDelayMem) return;
    float *erBufL = node->erDelayMem;
    float *erBufR = node->erDelayMem + REVERB_DELAY_LINE_SIZE;

    int tap1L = (delaySamples) & REVERB_DELAY_LINE_MASK;
    int tap2R = (int)(delaySamples * 1.37f) & REVERB_DELAY_LINE_MASK;
    int tap3L = (int)(delaySamples * 1.93f) & REVERB_DELAY_LINE_MASK;
    int tap4R = (int)(delaySamples * 2.51f) & REVERB_DELAY_LINE_MASK;

    float decay = 0.25f + 0.30f * (rtMid / (1.0f + rtMid));
    if (decay > 0.68f) decay = 0.68f;
    float damp = 0.35f + 0.45f * (eqHigh / (0.5f + eqLow));
    if (damp > 0.85f) damp = 0.85f;
    if (damp < 0.10f) damp = 0.10f;

    float toneGain = (eqLow * 0.35f + eqMid * 0.45f + eqHigh * 0.20f) * wet * 0.45f;
    int wIdx = node->erWriteIdx;
    float lpL = node->erLpStateL;
    float lpR = node->erLpStateR;

    for (int i = 0; i < fs; ++i) {
        float s = monoIn[i] + (hasSteamParametric ? sc->reverbMonoFrame[i] * 0.5f : 0.0f);
        float e1 = erBufL[(wIdx - tap1L) & REVERB_DELAY_LINE_MASK];
        float e2 = erBufR[(wIdx - tap2R) & REVERB_DELAY_LINE_MASK];
        float e3 = erBufL[(wIdx - tap3L) & REVERB_DELAY_LINE_MASK];
        float e4 = erBufR[(wIdx - tap4R) & REVERB_DELAY_LINE_MASK];

        float revL = e1 * 0.65f + e3 * 0.35f;
        float revR = e2 * 0.65f + e4 * 0.35f;

        lpL = lpL + damp * (revL - lpL);
        lpR = lpR + damp * (revR - lpR);

        erBufL[wIdx] = s + lpR * decay;
        erBufR[wIdx] = s + lpL * decay;
        wIdx = (wIdx + 1) & REVERB_DELAY_LINE_MASK;

        outL[i] += lpL * toneGain;
        outR[i] += lpR * toneGain;
    }

    node->erWriteIdx = wIdx;
    node->erLpStateL = lpL;
    node->erLpStateR = lpR;
}

// Xử lý 1 frame âm thanh: nếu stereoIn != NULL thì deinterleave từ stereoIn; nếu == NULL thì dữ liệu mono đã nằm sẵn trong sc->inMonoFrame
static void ProcessOneFrame_Ex(BASS_HRTF_Node *node, HRTF_ScratchBuf *sc, const float *interleavedStereoIn, float *interleavedStereoOut, int isFloatOut, float extGainScale) {
    int targetFs = node->targetFrameSize > 0 ? node->targetFrameSize : g_FrameSize;
    if (targetFs != node->frameSize) {
        RebuildNodeForFrameSize(node, targetFs);
    }
    int fs = node->frameSize;

    long resetMask = ATOMIC_XCHG_LONG(&node->pendingResetMask, 0);
    if (resetMask & RESET_MASK_ALL_FX) {
        ApplyPendingResetsOnAudioThread(node, resetMask);
    }

    Scratch_UpdateSizes(sc, fs, node->ambiOrder);
    UpdateSlideAnimations(node);

    // Seqlock read: nhan ban chup dong bo khong bi xe huong (dirX/dirY/dirZ, spatialBlend, gainAtten)
    float tDirX = 0.0f, tDirY = 0.0f, tDirZ = -1.0f;
    float tBlend = 1.0f, tGain = 1.0f, tDist = 0.0f;
    for (int spin = 0; spin < 32; ++spin) {
        long s1 = node->paramSeq;
        if (s1 & 1) { CPU_PAUSE(); continue; }
        MEMORY_BARRIER();
        tDirX  = node->dirX;
        tDirY  = node->dirY;
        tDirZ  = node->dirZ;
        tBlend = node->spatialBlend;
        tGain  = node->gainAtten;
        tDist  = node->distanceUnits;
        MEMORY_BARRIER();
        if (node->paramSeq == s1) break;
    }
    float dNorm = sqrtf(tDirX * tDirX + tDirY * tDirY + tDirZ * tDirZ);
    if (dNorm > 1e-6f) {
        float invN = 1.0f / dNorm;
        tDirX *= invN; tDirY *= invN; tDirZ *= invN;
    } else {
        tDirX = 0.0f; tDirY = 0.0f; tDirZ = -1.0f;
    }

    // Audio-thread direction nlerp/slerp & spatialBlend smoothing (chong click/zipper khi quai dash hoac xoay goc nhanh)
    if (node->firstFrame) {
        node->smoothDirX = tDirX;
        node->smoothDirY = tDirY;
        node->smoothDirZ = tDirZ;
        node->smoothSpatialBlend = tBlend;
    } else {
        float sx = node->smoothDirX, sy = node->smoothDirY, sz = node->smoothDirZ;
        float dot = sx * tDirX + sy * tDirY + sz * tDirZ;
        if (dot > 0.9999f) {
            sx = tDirX; sy = tDirY; sz = tDirZ;
        } else {
            if (dot < -0.999f) {
                sx += (fabsf(sz) > 0.1f) ? (sz > 0.0f ? 0.05f : -0.05f) : 0.05f;
            }
            const float alphaDir = 0.42f;
            float nx = sx + alphaDir * (tDirX - sx);
            float ny = sy + alphaDir * (tDirY - sy);
            float nz = sz + alphaDir * (tDirZ - sz);
            float len = sqrtf(nx * nx + ny * ny + nz * nz);
            if (len > 1e-6f) {
                float invL = 1.0f / len;
                sx = nx * invL; sy = ny * invL; sz = nz * invL;
            } else {
                sx = tDirX; sy = tDirY; sz = tDirZ;
            }
        }
        node->smoothDirX = sx;
        node->smoothDirY = sy;
        node->smoothDirZ = sz;
        node->smoothSpatialBlend += 0.35f * (tBlend - node->smoothSpatialBlend);
    }
    float useDirX  = node->smoothDirX;
    float useDirY  = node->smoothDirY;
    float useDirZ  = node->smoothDirZ;
    float useBlend = node->smoothSpatialBlend;
    IPLHRTF effHrtf = Node_EffHRTF(node);

    int mode = node->panningMode;
    int useDirect = (node->useDirectFilter && node->directEffect && fn_iplDirectEffectApply) ? 1 : 0;
    int keepStereoForBinaural = (node->useStereoInput && node->sourceChans >= 2 && interleavedStereoIn != NULL &&
                                 mode == BASS_HRTF_MODE_BINAURAL && !node->useVirtualSurround && !node->useAmbisonics) ? 1 : 0;
    int needMonoDownmix = (!keepStereoForBinaural || mode == BASS_HRTF_MODE_PANNING ||
                           mode == BASS_HRTF_MODE_AMBISONICS || node->useAmbisonics ||
                           node->useReflectionEffect || node->usePathEffect) ? 1 : 0;

    // 1. Deinterleave & kiểm tra năng lượng khung đầu vào (Silent-Frame Skip)
    float peakIn = 0.0f;
    if (interleavedStereoIn) {
        if (fn_iplAudioBufferDeinterleave && g_Context) {
            fn_iplAudioBufferDeinterleave(g_Context, (float*)interleavedStereoIn, &sc->inStereoBuf);
            if (needMonoDownmix && fn_iplAudioBufferDownmix) {
                fn_iplAudioBufferDownmix(g_Context, &sc->inStereoBuf, &sc->inMonoBuf);
            }
        } else {
            for (int i = 0; i < fs; ++i) {
                float L = interleavedStereoIn[i * 2];
                float R = interleavedStereoIn[i * 2 + 1];
                sc->inLeftFrame[i]  = L;
                sc->inRightFrame[i] = R;
                sc->inMonoFrame[i]  = (L + R) * 0.5f;
            }
        }
        const float *chk = needMonoDownmix ? sc->inMonoFrame : sc->inLeftFrame;
        for (int i = 0; i < fs; i += 4) {
            float a = fabsf(chk[i]);
            if (a > peakIn) peakIn = a;
        }
        if (!needMonoDownmix && peakIn < 1e-6f) {
            for (int i = 0; i < fs; i += 4) {
                float a = fabsf(sc->inRightFrame[i]);
                if (a > peakIn) peakIn = a;
            }
        }
    } else {
        for (int i = 0; i < fs; i += 4) {
            float a = fabsf(sc->inMonoFrame[i]);
            if (a > peakIn) peakIn = a;
        }
    }

    if (peakIn < 1e-6f) {
        node->silentFrames++;
        // Sau khi xả hết đuôi HRIR & bo loc crossover (~30ms) và không có Reverb -> bỏ qua FFT 100%!
        if (node->silentFrames > 4 && !node->useReflectionEffect && !node->usePathEffect) {
            Node_UnmarkAudible(node);
            ResetBiquadStates(node);
            node->prevGain = tGain * extGainScale * node->smoothedHeadroom;
            if (interleavedStereoOut) {
                memset(interleavedStereoOut, 0, (size_t)(fs * 2) * sizeof(float));
            } else {
                memset(sc->outLeftFrame, 0, (size_t)fs * sizeof(float));
                memset(sc->outRightFrame, 0, (size_t)fs * sizeof(float));
            }
            return;
        }
    } else {
        node->silentFrames = 0;
    }

    if ((tGain * extGainScale) > 0.0005f) {
        Node_MarkAudible(node);
    } else {
        Node_UnmarkAudible(node);
    }

    IPLAudioBuffer *currentMonoBuf = &sc->inMonoBuf;
    IPLAudioBuffer *inputForBinaural = keepStereoForBinaural ? &sc->inStereoBuf : &sc->inMonoBuf;

    // 2. Bộ lọc Vật lý Trực tiếp
    if (useDirect) {
        IPLDirectEffectParams directParams;
        memset(&directParams, 0, sizeof(directParams));
        directParams.flags = IPL_DIRECTEFFECTFLAGS_APPLYAIRABSORPTION |
                             IPL_DIRECTEFFECTFLAGS_APPLYDIRECTIVITY |
                             IPL_DIRECTEFFECTFLAGS_APPLYOCCLUSION |
                             IPL_DIRECTEFFECTFLAGS_APPLYTRANSMISSION;
        directParams.transmissionType    = IPL_TRANSMISSIONTYPE_FREQDEPENDENT;
        directParams.distanceAttenuation = 1.0f;
        directParams.directivity         = node->directivity;

        float dist = tDist;
        float airFactor = node->airAbsorption;
        if (fn_iplAirAbsorptionCalculate && g_Context) {
            IPLVector3 srcV = { dist * airFactor, 0.0f, 0.0f };
            IPLVector3 lstV = { 0.0f, 0.0f, 0.0f };
            IPLAirAbsorptionModel airModel;
            memset(&airModel, 0, sizeof(airModel));
            airModel.type = 1;
            airModel.coefficients[0] = node->airAbsCoeffLow;
            airModel.coefficients[1] = node->airAbsCoeffMid;
            airModel.coefficients[2] = node->airAbsCoeffHigh;
            fn_iplAirAbsorptionCalculate(g_Context, srcV, lstV, &airModel, directParams.airAbsorption);
        } else {
            directParams.airAbsorption[0] = expf(-node->airAbsCoeffLow  * dist * airFactor);
            directParams.airAbsorption[1] = expf(-node->airAbsCoeffMid  * dist * airFactor);
            directParams.airAbsorption[2] = expf(-node->airAbsCoeffHigh * dist * airFactor);
        }

        directParams.occlusion       = node->occlusion;
        directParams.transmission[0] = node->transLow;
        directParams.transmission[1] = node->transMid;
        directParams.transmission[2] = node->transHigh;

        if (keepStereoForBinaural && node->directEffectStereo) {
            fn_iplDirectEffectApply(node->directEffectStereo, &directParams, &sc->inStereoBuf, &sc->procStereoBuf);
            inputForBinaural = &sc->procStereoBuf;
            if (needMonoDownmix) {
                for (int i = 0; i < fs; ++i) {
                    sc->processedMonoFrame[i] = (sc->processedLeftFrame[i] + sc->processedRightFrame[i]) * 0.5f;
                }
                currentMonoBuf = &sc->procBuf;
            }
        } else {
            fn_iplDirectEffectApply(node->directEffect, &directParams, &sc->inMonoBuf, &sc->procBuf);
            currentMonoBuf   = &sc->procBuf;
            inputForBinaural = &sc->procBuf;
        }
    }

    long audibleVoices = g_AudibleNodeCount;
    if (audibleVoices < 1) audibleVoices = 1;

    // 3. Spatialization theo chế độ (giu nguyen che do interpolation trong suot vong doi am thanh)
    int usedSubCrossover = 0;
    if ((mode == BASS_HRTF_MODE_VIRTUAL_SURROUND || node->useVirtualSurround) &&
        node->virtualSurroundEffect && fn_iplVirtualSurroundEffectApply) {
        IPLAudioBuffer *vsIn = interleavedStereoIn ? &sc->inStereoBuf : currentMonoBuf;
        if (vsIn->numChannels == 1) {
            memcpy(sc->inLeftFrame, currentMonoBuf->data[0], (size_t)fs * sizeof(float));
            memcpy(sc->inRightFrame, currentMonoBuf->data[0], (size_t)fs * sizeof(float));
            vsIn = &sc->inStereoBuf;
        }
        IPLVirtualSurroundEffectParams vsParams = { effHrtf };
        fn_iplVirtualSurroundEffectApply(node->virtualSurroundEffect, &vsParams, vsIn, &sc->outBuf);
    } else if (mode == BASS_HRTF_MODE_PANNING && node->panningEffect && fn_iplPanningEffectApply) {
        IPLPanningEffectParams panParams;
        panParams.direction.x = useDirX;
        panParams.direction.y = useDirY;
        panParams.direction.z = useDirZ;
        fn_iplPanningEffectApply(node->panningEffect, &panParams, currentMonoBuf, &sc->outBuf);
    } else if ((mode == BASS_HRTF_MODE_AMBISONICS || node->useAmbisonics) &&
               node->ambiEncodeEffect && node->ambiRotateEffect && node->ambiBinauralEffect) {
        int order = node->ambiOrder;
        if (order < 1) order = 1;
        if (order > 3) order = 3;
        Scratch_UpdateSizes(sc, fs, order);

        IPLAmbisonicsEncodeEffectParams encParams;
        encParams.direction.x = useDirX;
        encParams.direction.y = useDirY;
        encParams.direction.z = useDirZ;
        encParams.order       = order;
        fn_iplAmbisonicsEncodeEffectApply(node->ambiEncodeEffect, &encParams, currentMonoBuf, &sc->ambiBuf);

        float yawRad   = g_ListenerYaw   * (3.1415926535f / 180.0f);
        float pitchRad = g_ListenerPitch * (3.1415926535f / 180.0f);
        float cosP = cosf(pitchRad), sinP = sinf(pitchRad);
        float cosY = cosf(yawRad),   sinY = sinf(yawRad);

        IPLAmbisonicsRotationEffectParams rotParams;
        memset(&rotParams, 0, sizeof(rotParams));
        rotParams.orientation.ahead.x = sinY * cosP;
        rotParams.orientation.ahead.y = sinP;
        rotParams.orientation.ahead.z = -cosY * cosP;
        rotParams.orientation.up.x    = -sinY * sinP;
        rotParams.orientation.up.y    = cosP;
        rotParams.orientation.up.z    = cosY * sinP;
        rotParams.orientation.right.x = cosY;
        rotParams.orientation.right.y = 0.0f;
        rotParams.orientation.right.z = sinY;
        rotParams.order = order;

        fn_iplAmbisonicsRotationEffectApply(node->ambiRotateEffect, &rotParams, &sc->ambiBuf, &sc->ambiRotBuf);

        IPLAmbisonicsBinauralEffectParams binParams = { effHrtf, order };
        fn_iplAmbisonicsBinauralEffectApply(node->ambiBinauralEffect, &binParams, &sc->ambiRotBuf, &sc->outBuf);
    } else {
        int interp = node->interpolation ? 1 : 0;

        IPLBinauralEffectParams hrtfParams;
        memset(&hrtfParams, 0, sizeof(hrtfParams));
        hrtfParams.direction.x   = useDirX;
        hrtfParams.direction.y   = useDirY;
        hrtfParams.direction.z   = useDirZ;
        hrtfParams.interpolation = interp;
        hrtfParams.spatialBlend  = useBlend;
        hrtfParams.hrtf          = effHrtf;

        if (g_ToneProfile != BASS_HRTF_TONE_RAW) {
            usedSubCrossover = 1;
            DWORD effSr = (node->sampleRate > 0) ? node->sampleRate : (DWORD)g_SampleRate;
            EnsureSubCrossoverCoeffs(node, effSr);
            int subDelay = fs >> 2;
            float subIld = 0.20f * useDirX * useBlend;
            float gL = 1.0f - subIld;
            float gR = 1.0f + subIld;

            if (keepStereoForBinaural && inputForBinaural->numChannels >= 2) {
                const float *srcL = inputForBinaural->data[0];
                const float *srcR = inputForBinaural->data[1];
                Biquad_ProcessStereoCopy(&node->subHp1, srcL, srcR, sc->auxLeftFrame, sc->auxRightFrame, fs);
                Biquad_ProcessStereoCopy(&node->subHp2, sc->auxLeftFrame, sc->auxRightFrame, sc->auxLeftFrame, sc->auxRightFrame, fs);
                Biquad_ProcessStereoCopy(&node->subLp1, srcL, srcR, sc->subLowL, sc->subLowR, fs);
                Biquad_ProcessStereoCopy(&node->subLp2, sc->subLowL, sc->subLowR, sc->subLowL, sc->subLowR, fs);

                int pos = node->subDelayPos;
                for (int i = 0; i < fs; ++i) {
                    int readIdx = (pos - subDelay) & SUB_DELAY_MASK;
                    float dL = node->subDelayL[readIdx];
                    float dR = node->subDelayR[readIdx];
                    node->subDelayL[pos] = sc->subLowL[i];
                    node->subDelayR[pos] = sc->subLowR[i];
                    sc->subLowL[i] = dL;
                    sc->subLowR[i] = dR;
                    pos = (pos + 1) & SUB_DELAY_MASK;
                }
                node->subDelayPos = pos;

                IPLAudioBuffer hiBuf = { 2, fs, sc->auxPtrs };
                fn_iplBinauralEffectApply(node->binauralEffect, &hrtfParams, &hiBuf, &sc->outBuf);

                for (int i = 0; i < fs; ++i) {
                    sc->outLeftFrame[i]  += sc->subLowL[i] * gL;
                    sc->outRightFrame[i] += sc->subLowR[i] * gR;
                }
            } else {
                const float *srcM = inputForBinaural->data[0];
                Biquad_ProcessMonoCopy(&node->subHp1, srcM, sc->auxLeftFrame, fs);
                Biquad_ProcessMonoCopy(&node->subHp2, sc->auxLeftFrame, sc->auxLeftFrame, fs);
                Biquad_ProcessMonoCopy(&node->subLp1, srcM, sc->subLowL, fs);
                Biquad_ProcessMonoCopy(&node->subLp2, sc->subLowL, sc->subLowL, fs);

                int pos = node->subDelayPos;
                for (int i = 0; i < fs; ++i) {
                    int readIdx = (pos - subDelay) & SUB_DELAY_MASK;
                    float dM = node->subDelayL[readIdx];
                    node->subDelayL[pos] = sc->subLowL[i];
                    sc->subLowL[i] = dM;
                    pos = (pos + 1) & SUB_DELAY_MASK;
                }
                node->subDelayPos = pos;

                IPLAudioBuffer hiBuf = { 1, fs, sc->auxPtrs };
                fn_iplBinauralEffectApply(node->binauralEffect, &hrtfParams, &hiBuf, &sc->outBuf);

                for (int i = 0; i < fs; ++i) {
                    float subM = sc->subLowL[i];
                    sc->outLeftFrame[i]  += subM * gL;
                    sc->outRightFrame[i] += subM * gR;
                }
            }
        } else {
            fn_iplBinauralEffectApply(node->binauralEffect, &hrtfParams, inputForBinaural, &sc->outBuf);
        }
    }

    // 4. Pathing Effect
    if (node->usePathEffect && node->pathWetMix > 0.001f &&
        node->pathEffect && node->ambiBinauralEffect &&
        fn_iplPathEffectApply && fn_iplAmbisonicsBinauralEffectApply) {
        float sh[4] = {
            node->pathSh[0],
            node->pathSh[1] * useDirY,
            node->pathSh[2] * useDirZ,
            node->pathSh[3] * useDirX
        };
        IPLPathEffectParams pathParams;
        memset(&pathParams, 0, sizeof(pathParams));
        pathParams.eqCoeffs[0] = node->pathEq[0];
        pathParams.eqCoeffs[1] = node->pathEq[1];
        pathParams.eqCoeffs[2] = node->pathEq[2];
        pathParams.shCoeffs    = sh;
        pathParams.order       = 1;
        pathParams.binaural    = 1;
        pathParams.hrtf        = effHrtf;

        int savedChans = sc->ambiBuf.numChannels;
        sc->ambiBuf.numChannels = 4;
        fn_iplPathEffectApply(node->pathEffect, &pathParams, currentMonoBuf, &sc->ambiBuf);
        IPLAmbisonicsBinauralEffectParams abParams = { effHrtf, 1 };
        fn_iplAmbisonicsBinauralEffectApply(node->ambiBinauralEffect, &abParams, &sc->ambiBuf, &sc->auxBuf);
        sc->ambiBuf.numChannels = savedChans;

        float pWet = node->pathWetMix;
        for (int i = 0; i < fs; ++i) {
            sc->outLeftFrame[i]  += sc->auxLeftFrame[i]  * pWet;
            sc->outRightFrame[i] += sc->auxRightFrame[i] * pWet;
        }
    }

    // 5. Reflection / Parametric Reverb
    if (node->useReflectionEffect && node->reverbWetMix > 0.001f) {
        ApplyEarlyReflectionsAndReverb(node, sc, currentMonoBuf->data[0], sc->outLeftFrame, sc->outRightFrame, fs);
    }

    // 5.5. Phuc hoi do am, sua ILD sub-bass KEMAR (<160Hz) & giam choi treble
    ApplyWarmthAndToneShaping(node, sc->outLeftFrame, sc->outRightFrame, fs, useDirX, useBlend, tDist, usedSubCrossover);

    // 6. Smart Combat Headroom + Micro Attack/Release Ramp chong click
    float targetHeadroom = 1.0f;
    if (g_AutoHeadroom && audibleVoices > 6) {
        targetHeadroom = 1.0f / sqrtf(1.0f + (float)(audibleVoices - 6) * 0.10f);
        if (targetHeadroom < 0.38f) targetHeadroom = 0.38f;
    }
    if (node->firstFrame) {
        node->smoothedHeadroom = targetHeadroom;
    } else if (targetHeadroom < node->smoothedHeadroom) {
        node->smoothedHeadroom += 0.55f * (targetHeadroom - node->smoothedHeadroom);
    } else {
        node->smoothedHeadroom += 0.12f * (targetHeadroom - node->smoothedHeadroom);
    }

    float targetGain = tGain * extGainScale * node->smoothedHeadroom;
    float * __restrict outL = sc->outLeftFrame;
    float * __restrict outR = sc->outRightFrame;

    if (node->firstFrame) {
        // Micro fade-in 64 mẫu (~1.4ms): giữ nguyên 100% độ đanh của đòn đánh nhưng triệt tiêu hoàn toàn tiếng "tách" DC lúc mới phát!
        node->firstFrame = 0;
        int rampLen = (fs < 64) ? fs : 64;
        float invRamp = 1.0f / (float)rampLen;
        if (isFloatOut) {
            for (int i = 0; i < rampLen; ++i) {
                float g = targetGain * ((float)(i + 1) * invRamp);
                outL[i] = SmoothLimitFloat(outL[i] * g);
                outR[i] = SmoothLimitFloat(outR[i] * g);
            }
            for (int i = rampLen; i < fs; ++i) {
                outL[i] = SmoothLimitFloat(outL[i] * targetGain);
                outR[i] = SmoothLimitFloat(outR[i] * targetGain);
            }
        } else {
            for (int i = 0; i < rampLen; ++i) {
                float g = targetGain * ((float)(i + 1) * invRamp);
                outL[i] = SmoothLimitInt16(outL[i] * g);
                outR[i] = SmoothLimitInt16(outR[i] * g);
            }
            for (int i = rampLen; i < fs; ++i) {
                outL[i] = SmoothLimitInt16(outL[i] * targetGain);
                outR[i] = SmoothLimitInt16(outR[i] * targetGain);
            }
        }
    } else {
        float currentGain = node->prevGain;
        float step = (targetGain - currentGain) * (1.0f / (float)fs);
        if (isFloatOut) {
            for (int i = 0; i < fs; ++i) {
                currentGain += step;
                outL[i] = SmoothLimitFloat(outL[i] * currentGain);
                outR[i] = SmoothLimitFloat(outR[i] * currentGain);
            }
        } else {
            for (int i = 0; i < fs; ++i) {
                currentGain += step;
                outL[i] = SmoothLimitInt16(outL[i] * currentGain);
                outR[i] = SmoothLimitInt16(outR[i] * currentGain);
            }
        }
    }
    node->prevGain = targetGain;

    // 7. Interleave 1 lần duy nhất ra buffer đích
    if (interleavedStereoOut) {
        if (fn_iplAudioBufferInterleave && g_Context) {
            fn_iplAudioBufferInterleave(g_Context, &sc->outBuf, interleavedStereoOut);
        } else {
            for (int i = 0; i < fs; ++i) {
                interleavedStereoOut[i * 2]     = outL[i];
                interleavedStereoOut[i * 2 + 1] = outR[i];
            }
        }
    }
}

// ============================================================================
// DSP CALLBACK MODE (BAT BIEN FIFO O(1) + ZERO-PAD EOF TAIL KHONG CUT ZERO)
// ============================================================================
static void B_CALLBACK HRTF_DSPProc(HDSP handle, DWORD channel, void *buffer, DWORD length, void *user) {
    if (!buffer || length == 0) return;
    BASS_HRTF_Node *node = AcquireNodeFromUserPtr(user);
    if (!node) return;
    if (!node->enabled) {
        Node_UnmarkAudible(node);
        Node_Release(node);
        return;
    }

    int targetFs = node->targetFrameSize > 0 ? node->targetFrameSize : g_FrameSize;
    if (targetFs != node->frameSize || node->ringCapFrames < targetFs) {
        RebuildNodeForFrameSize(node, targetFs);
    }
    int fs = node->frameSize;
    if (!node->ringInStereo || !node->ringOutStereo) {
        Node_Release(node);
        return;
    }

    long resetMask = ATOMIC_XCHG_LONG(&node->pendingResetMask, 0);
    if (resetMask) {
        if (resetMask & RESET_BIT_FIFO) {
            node->ringInFrames = 0;
            node->ringOutReadPos = 0;
            node->ringOutWritePos = 0;
            node->dspFifoPrimed = 0;
            node->dspBlocksProcessed = 0;
            node->firstFrame = 1;
        }
        ApplyPendingResetsOnAudioThread(node, resetMask);
    }

    // DISTANCE CULLING (AUTO-SLEEP & CLEAN WAKEUP)
    if (node->gainAtten <= 0.0001f && node->prevGain <= 0.0001f &&
        !node->slidePosActive && !node->slideAttrActive) {
        if (!node->wasCulled) {
            ApplyPendingResetsOnAudioThread(node, RESET_MASK_ALL_FX);
            ResetBiquadStates(node);
            node->ringInFrames = 0;
            node->ringOutReadPos = 0;
            node->ringOutWritePos = 0;
            node->dspFifoPrimed = 0;
            node->dspBlocksProcessed = 0;
            node->firstFrame = 1;
            node->wasCulled = 1;
            Node_UnmarkAudible(node);
        }
        memset(buffer, 0, length);
        Node_Release(node);
        return;
    }
    node->wasCulled = 0;

    HRTF_ScratchBuf *sc = AcquireScratch();
    if (!sc) {
        Node_Release(node);
        return;
    }

    const int maxRingFloats = node->ringCapFrames * 4;

    if (node->sourceChans == 1) {
        float *ioMono = (float*)buffer;
        int totalFrames = (int)(length / sizeof(float));

        if (!node->dspFifoPrimed && node->ringInFrames == 0 &&
            ((totalFrames % fs == 0) || node->dspBlocksProcessed > 0)) {
            int aligned = (totalFrames / fs) * fs;
            int tail = totalFrames - aligned;
            for (int offset = 0; offset < aligned; offset += fs) {
                memcpy(sc->inMonoFrame, ioMono + offset, (size_t)fs * sizeof(float));
                ProcessOneFrame_Ex(node, sc, NULL, node->ringInStereo, 1, 1.0f);
                for (int i = 0; i < fs; ++i) {
                    ioMono[offset + i] = (node->ringInStereo[i * 2] + node->ringInStereo[i * 2 + 1]) * 0.5f;
                }
                node->dspBlocksProcessed++;
            }
            if (tail > 0) {
                // Chunk le cuoi file (EOF tail): zero-pad thay vi chen 0 vao output!
                memcpy(sc->inMonoFrame, ioMono + aligned, (size_t)tail * sizeof(float));
                memset(sc->inMonoFrame + tail, 0, (size_t)(fs - tail) * sizeof(float));
                ProcessOneFrame_Ex(node, sc, NULL, node->ringOutStereo, 1, 1.0f);
                for (int i = 0; i < tail; ++i) {
                    ioMono[aligned + i] = (node->ringOutStereo[i * 2] + node->ringOutStereo[i * 2 + 1]) * 0.5f;
                }
            }
            ReleaseScratch(sc);
            Node_Release(node);
            return;
        }

        if (!node->dspFifoPrimed) {
            node->ringInFrames = 0;
            node->ringOutReadPos = 0;
            node->ringOutWritePos = fs * 2;
            memset(node->ringOutStereo, 0, (size_t)(fs * 2) * sizeof(float));
            node->dspFifoPrimed = 1;
        }

        int framesProcessed = 0;
        while (framesProcessed < totalFrames) {
            int spaceInFrame = fs - node->ringInFrames;
            int remain = totalFrames - framesProcessed;
            int toTake = (remain < spaceInFrame) ? remain : spaceInFrame;

            for (int i = 0; i < toTake; ++i) {
                float s = ioMono[framesProcessed + i];
                int idx = (node->ringInFrames + i) * 2;
                node->ringInStereo[idx]     = s;
                node->ringInStereo[idx + 1] = s;
            }
            node->ringInFrames += toTake;

            int availFloats = node->ringOutWritePos - node->ringOutReadPos;
            int framesAvail = availFloats / 2;
            int framesToCopy = (framesAvail < toTake) ? framesAvail : toTake;

            for (int i = 0; i < framesToCopy; ++i) {
                int rIdx = node->ringOutReadPos + (i * 2);
                ioMono[framesProcessed + i] = (node->ringOutStereo[rIdx] + node->ringOutStereo[rIdx + 1]) * 0.5f;
            }
            if (framesToCopy > 0) {
                node->ringOutReadPos += framesToCopy * 2;
                if (node->ringOutReadPos == node->ringOutWritePos) {
                    node->ringOutReadPos = 0;
                    node->ringOutWritePos = 0;
                }
            }
            if (framesToCopy < toTake) {
                memset(ioMono + framesProcessed + framesToCopy, 0, (size_t)(toTake - framesToCopy) * sizeof(float));
            }

            if (node->ringInFrames == fs) {
                node->ringInFrames = 0;
                for (int i = 0; i < fs; ++i) {
                    sc->inMonoFrame[i] = node->ringInStereo[i * 2];
                }

                if (node->ringOutReadPos == node->ringOutWritePos) {
                    node->ringOutReadPos = 0;
                    node->ringOutWritePos = 0;
                } else if (node->ringOutWritePos + (fs * 2) > maxRingFloats) {
                    int avail = node->ringOutWritePos - node->ringOutReadPos;
                    memmove(node->ringOutStereo, node->ringOutStereo + node->ringOutReadPos, (size_t)avail * sizeof(float));
                    node->ringOutReadPos = 0;
                    node->ringOutWritePos = avail;
                }

                if (node->ringOutWritePos + (fs * 2) <= maxRingFloats) {
                    ProcessOneFrame_Ex(node, sc, NULL, node->ringOutStereo + node->ringOutWritePos, 1, 1.0f);
                    node->ringOutWritePos += fs * 2;
                }
            }

            framesProcessed += toTake;
        }
        ReleaseScratch(sc);
        Node_Release(node);
        return;
    }

    float *ioStereo = (float*)buffer;
    int totalFrames = (int)(length / (sizeof(float) * 2));

    if (!node->dspFifoPrimed && node->ringInFrames == 0 &&
        ((totalFrames % fs == 0) || node->dspBlocksProcessed > 0)) {
        int aligned = (totalFrames / fs) * fs;
        int tail = totalFrames - aligned;
        for (int offset = 0; offset < aligned; offset += fs) {
            float *framePtr = ioStereo + (offset * 2);
            ProcessOneFrame_Ex(node, sc, framePtr, framePtr, 1, 1.0f);
            node->dspBlocksProcessed++;
        }
        if (tail > 0) {
            // Chunk le cuoi file stereo (EOF tail): zero-pad -> xu ly tron ven -> tra dung tail mau, 0 click!
            float *tailPtr = ioStereo + (aligned * 2);
            memcpy(node->ringInStereo, tailPtr, (size_t)(tail * 2) * sizeof(float));
            memset(node->ringInStereo + (tail * 2), 0, (size_t)((fs - tail) * 2) * sizeof(float));
            ProcessOneFrame_Ex(node, sc, node->ringInStereo, node->ringOutStereo, 1, 1.0f);
            memcpy(tailPtr, node->ringOutStereo, (size_t)(tail * 2) * sizeof(float));
        }
        ReleaseScratch(sc);
        Node_Release(node);
        return;
    }

    if (!node->dspFifoPrimed) {
        node->ringInFrames = 0;
        node->ringOutReadPos = 0;
        node->ringOutWritePos = fs * 2;
        memset(node->ringOutStereo, 0, (size_t)(fs * 2) * sizeof(float));
        node->dspFifoPrimed = 1;
    }

    int framesProcessed = 0;
    while (framesProcessed < totalFrames) {
        int spaceInFrame = fs - node->ringInFrames;
        int remain = totalFrames - framesProcessed;
        int toTake = (remain < spaceInFrame) ? remain : spaceInFrame;

        memcpy(node->ringInStereo + (node->ringInFrames * 2),
               ioStereo + (framesProcessed * 2),
               (size_t)(toTake * 2) * sizeof(float));
        node->ringInFrames += toTake;

        int floatsNeeded = toTake * 2;
        int availFloats = node->ringOutWritePos - node->ringOutReadPos;
        int floatsToCopy = (availFloats < floatsNeeded) ? availFloats : floatsNeeded;
        float *dst = ioStereo + (framesProcessed * 2);

        if (floatsToCopy > 0) {
            memcpy(dst, node->ringOutStereo + node->ringOutReadPos, (size_t)floatsToCopy * sizeof(float));
            node->ringOutReadPos += floatsToCopy;
            if (node->ringOutReadPos == node->ringOutWritePos) {
                node->ringOutReadPos = 0;
                node->ringOutWritePos = 0;
            }
        }
        if (floatsToCopy < floatsNeeded) {
            memset(dst + floatsToCopy, 0, (size_t)(floatsNeeded - floatsToCopy) * sizeof(float));
        }

        if (node->ringInFrames == fs) {
            node->ringInFrames = 0;
            if (node->ringOutReadPos == node->ringOutWritePos) {
                node->ringOutReadPos = 0;
                node->ringOutWritePos = 0;
            } else if (node->ringOutWritePos + (fs * 2) > maxRingFloats) {
                int avail = node->ringOutWritePos - node->ringOutReadPos;
                memmove(node->ringOutStereo, node->ringOutStereo + node->ringOutReadPos, (size_t)avail * sizeof(float));
                node->ringOutReadPos = 0;
                node->ringOutWritePos = avail;
            }

            if (node->ringOutWritePos + (fs * 2) <= maxRingFloats) {
                ProcessOneFrame_Ex(node, sc, node->ringInStereo, node->ringOutStereo + node->ringOutWritePos, 1, 1.0f);
                node->ringOutWritePos += fs * 2;
            }
        }

        framesProcessed += toTake;
    }

    ReleaseScratch(sc);
    Node_Release(node);
}

// ============================================================================
// STREAM CALLBACK MODE (FLOAT32 / INT16, VOICE CHAT, DECODE, MONO/STEREO)
// ============================================================================
static DWORD B_CALLBACK HRTF_StreamProc(HSTREAM handle, void *buffer, DWORD length, void *user) {
    BASS_HRTF_Node *node = AcquireNodeFromUserPtr(user);
    if (!node) return BASS_STREAMPROC_END;

    int targetFs = node->targetFrameSize > 0 ? node->targetFrameSize : g_FrameSize;
    if (targetFs != node->frameSize || node->ringCapFrames < targetFs) {
        RebuildNodeForFrameSize(node, targetFs);
    }
    int fs = node->frameSize;
    if (!node->ringInStereo || !node->ringOutStereo) {
        Node_UnmarkAudible(node);
        Node_Release(node);
        return 0;
    }

    HRTF_ScratchBuf *sc = AcquireScratch();
    if (!sc) {
        Node_Release(node);
        return 0;
    }

    int isFloatOut = node->isFloatStream;
    int bytesPerSample = isFloatOut ? (int)sizeof(float) : (int)sizeof(int16_t);
    int samplesNeeded = (int)(length / (DWORD)bytesPerSample);
    samplesNeeded &= ~1;
    int samplesWritten = 0;
    BOOL trueEof = FALSE;

    long resetMask = ATOMIC_XCHG_LONG(&node->pendingResetMask, 0);
    if (resetMask) {
        if (resetMask & RESET_BIT_FIFO) {
            node->ringInFrames = 0;
            node->ringOutReadPos = 0;
            node->ringOutWritePos = 0;
            node->tailFlushed = 0;
            node->firstFrame = 1;
        }
        ApplyPendingResetsOnAudioThread(node, resetMask);
    }

    int srcChans = (node->sourceChans > 0) ? node->sourceChans : 1;
    int wantStereoIn = (srcChans >= 2 && node->useStereoInput) ? 1 : 0;

    while (samplesWritten < samplesNeeded) {
        int availFloats = node->ringOutWritePos - node->ringOutReadPos;
        if (availFloats > 0) {
            int toCopy = samplesNeeded - samplesWritten;
            if (toCopy > availFloats) toCopy = availFloats;
            if (isFloatOut) {
                float *outF = (float*)buffer;
                memcpy(outF + samplesWritten, node->ringOutStereo + node->ringOutReadPos, (size_t)toCopy * sizeof(float));
            } else {
                int16_t *outI = (int16_t*)buffer;
                const float *srcF = node->ringOutStereo + node->ringOutReadPos;
                for (int i = 0; i < toCopy; ++i) {
                    float v = srcF[i];
                    if (v > 1.0f) v = 1.0f;
                    else if (v < -1.0f) v = -1.0f;
                    outI[samplesWritten + i] = (int16_t)(v * 32767.0f);
                }
            }
            samplesWritten += toCopy;
            node->ringOutReadPos += toCopy;
            if (node->ringOutReadPos == node->ringOutWritePos) {
                node->ringOutReadPos = 0;
                node->ringOutWritePos = 0;
            }
            continue;
        }

        BOOL stalledNow = FALSE;
        while (node->ringInFrames < fs) {
            int framesMissing = fs - node->ringInFrames;
            int maxAskChans = (srcChans <= 8) ? srcChans : 8;
            DWORD bytesToAsk = (DWORD)(framesMissing * maxAskChans * (int)sizeof(float));
            if (srcChans > 8) {
                int safeFrames = (MAX_HRTF_FRAME_SIZE * 8) / srcChans;
                if (framesMissing > safeFrames) framesMissing = safeFrames;
                bytesToAsk = (DWORD)(framesMissing * srcChans * (int)sizeof(float));
            }
            DWORD bytesRead = fn_BASS_ChannelGetData(node->sourceChan, sc->streamDecodeTemp, bytesToAsk | BASS_DATA_FLOAT);

            if (bytesRead == (DWORD)-1 || bytesRead == 0) {
                DWORD active = fn_BASS_ChannelIsActive ? fn_BASS_ChannelIsActive(node->sourceChan) : BASS_ACTIVE_STOPPED;
                DWORD flags  = fn_BASS_ChannelFlags ? fn_BASS_ChannelFlags(node->sourceChan, 0, 0) : 0;
                BOOL isLooped = (flags & BASS_SAMPLE_LOOP) != 0;

                if (node->isLiveSource || isLooped || active == BASS_ACTIVE_PLAYING || active == BASS_ACTIVE_STALLED || active == BASS_ACTIVE_PAUSED) {
                    stalledNow = TRUE;
                } else {
                    trueEof = TRUE;
                }
                break;
            }

            int framesGot = (int)(bytesRead / ((DWORD)srcChans * sizeof(float)));
            if (framesGot <= 0) {
                stalledNow = TRUE;
                break;
            }

            // Lưu mẫu tích lũy vào ringInStereo (giữ toàn vẹn qua các lần gọi callback nếu stalled!)
            if (srcChans == 1) {
                for (int i = 0; i < framesGot; ++i) {
                    float s = sc->streamDecodeTemp[i];
                    int dstIdx = (node->ringInFrames + i) * 2;
                    node->ringInStereo[dstIdx]     = s;
                    node->ringInStereo[dstIdx + 1] = s;
                }
            } else if (srcChans == 2) {
                memcpy(node->ringInStereo + (node->ringInFrames * 2),
                       sc->streamDecodeTemp,
                       (size_t)(framesGot * 2) * sizeof(float));
            } else {
                for (int i = 0; i < framesGot; ++i) {
                    float L = sc->streamDecodeTemp[i * srcChans];
                    float R = sc->streamDecodeTemp[i * srcChans + 1];
                    int dstIdx = (node->ringInFrames + i) * 2;
                    node->ringInStereo[dstIdx]     = L;
                    node->ringInStereo[dstIdx + 1] = R;
                }
            }
            node->ringInFrames += framesGot;
            node->tailFlushed = 0;
        }

        if (node->ringInFrames < fs) {
            if (stalledNow) {
                break;
            }
            if (trueEof) {
                if (node->ringInFrames > 0) {
                    int valid = node->ringInFrames;
                    memset(node->ringInStereo + (valid * 2), 0, (size_t)(fs - valid) * 2 * sizeof(float));
                    node->ringInFrames = fs;
                    node->tailFlushed = 1;
                } else if (!node->tailFlushed) {
                    memset(node->ringInStereo, 0, (size_t)(fs * 2) * sizeof(float));
                    node->ringInFrames = fs;
                    node->tailFlushed = 1;
                } else {
                    break;
                }
            }
        }

        if (node->ringInFrames == fs) {
            node->ringInFrames = 0;
            // Culling cả khi BASS_ATTRIB_VOL của kênh ngoài == 0 (có fade-out 1 frame khi prevGain còn > 0)
            float chanVol = 1.0f;
            if (node->handleKey && fn_BASS_ChannelGetAttribute) {
                fn_BASS_ChannelGetAttribute(node->handleKey, BASS_ATTRIB_VOL, &chanVol);
            }
            int activeMove = (node->slidePosActive || node->slideAttrActive) ? 1 : 0;
            int mutedOut = (chanVol <= 0.0001f && !activeMove) ? 1 : 0;
            int fullySilent = (mutedOut && node->prevGain <= 0.0001f) ||
                              (node->gainAtten <= 0.0001f && node->prevGain <= 0.0001f && !activeMove);

            if ((!node->enabled) || fullySilent) {
                if (!node->wasCulled) {
                    ApplyPendingResetsOnAudioThread(node, RESET_MASK_ALL_FX);
                    ResetBiquadStates(node);
                    node->firstFrame = 1;
                    node->wasCulled = 1;
                    Node_UnmarkAudible(node);
                }
                if (!node->enabled) {
                    // Bypass: xuất nguyên mẫu stereo gốc không qua HRTF
                    memcpy(node->ringOutStereo, node->ringInStereo, (size_t)(fs * 2) * sizeof(float));
                } else {
                    memset(node->ringOutStereo, 0, (size_t)(fs * 2) * sizeof(float));
                }
            } else {
                node->wasCulled = 0;
                float extScale = mutedOut ? 0.0f : 1.0f;
                if (!wantStereoIn) {
                    if (srcChans == 1) {
                        for (int i = 0; i < fs; ++i) {
                            sc->inMonoFrame[i] = node->ringInStereo[i * 2];
                        }
                    } else {
                        for (int i = 0; i < fs; ++i) {
                            sc->inMonoFrame[i] = (node->ringInStereo[i * 2] + node->ringInStereo[i * 2 + 1]) * 0.5f;
                        }
                    }
                    // Interleave đúng 1 lần duy nhất thẳng vào ringOutStereo!
                    ProcessOneFrame_Ex(node, sc, NULL, node->ringOutStereo, isFloatOut, extScale);
                } else {
                    ProcessOneFrame_Ex(node, sc, node->ringInStereo, node->ringOutStereo, isFloatOut, extScale);
                }
            }
            node->ringOutReadPos = 0;
            node->ringOutWritePos = fs * 2;
        }
    }

    ReleaseScratch(sc);
    DWORD bytesTotal = (DWORD)(samplesWritten * bytesPerSample);
    BOOL isEnd = (!node->isLiveSource && trueEof && node->tailFlushed && (node->ringOutWritePos == node->ringOutReadPos));
    if (isEnd) {
        Node_UnmarkAudible(node);
    }
    Node_Release(node);

    return isEnd ? (bytesTotal | BASS_STREAMPROC_END) : bytesTotal;
}

static void B_CALLBACK HRTF_FreeSync(HSYNC handle, DWORD channel, DWORD data, void *user) {
    UnregisterNodeSafe((BASS_HRTF_Node*)user);
}

static BASS_HRTF_Node* CreateNodeBase(DWORD sourceChan, DWORD freq, int chans) {
    DWORD effectiveRate = (freq > 0) ? freq : (DWORD)g_SampleRate;
    int fs = SanitizeFrameSize(g_FrameSize);
    IPLHRTF wantHrtf = GetOrCreateHRTFForRate((int)effectiveRate, fs);
    if (!wantHrtf) wantHrtf = g_HRTF;

    // 1. Tái chế từ Pool 256 kênh (ưu tiên node khớp exact sampleRate + frameSize + nodeHrtf)
    BASS_HRTF_Node *node = NULL;
    for (int i = 0; i < MAX_NODE_POOL; ++i) {
        if (g_NodePool[i] != NULL) {
            BASS_HRTF_Node *cand = (BASS_HRTF_Node*)ATOMIC_XCHG_PTR(&g_NodePool[i], NULL);
            if (cand) {
                if (cand->frameSize == fs && cand->sampleRate == effectiveRate &&
                    cand->nodeHrtf == wantHrtf && cand->binauralEffect != NULL) {
                    node = cand;
                    break;
                } else if (cand->frameSize == fs && cand->binauralEffect != NULL) {
                    // Khác sampleRate (vd: node 44.1k nhưng nguồn mới là 48k): đặt lại vào pool nếu còn trống
                    int putBack = 0;
                    for (int j = i + 1; j < MAX_NODE_POOL; ++j) {
                        if (g_NodePool[j] == NULL && ATOMIC_CAS_PTR(&g_NodePool[j], cand, NULL)) {
                            putBack = 1;
                            break;
                        }
                    }
                    if (!putBack) Node_DestroyNow(cand);
                } else {
                    Node_DestroyNow(cand);
                }
            }
        }
    }

    if (!node) {
        node = (BASS_HRTF_Node*)calloc(1, sizeof(BASS_HRTF_Node));
        if (!node) return NULL;
        node->slotIndex = -1;
    }

    if (!EnsureNodeRingCapacity(node, fs)) {
        Node_DestroyNow(node);
        return NULL;
    }

    node->refCount            = 1;
    node->isAlive             = 1;
    node->slotIndex           = -1;
    node->fxInitLock          = 0;
    node->pendingResetMask    = RESET_MASK_FULL;
    node->isAudibleActive     = 0;
    node->paramSeq            = 0;

    node->handleKey           = 0;
    node->sourceChan          = sourceChan;
    node->ownedSampleChan     = 0;
    node->dspHandle           = 0;
    node->freeSync            = 0;
    node->posSync             = 0;
    node->sampleRate          = effectiveRate;
    node->sourceChans         = (chans > 0) ? chans : 1;
    node->isDSPMode           = 0;
    node->isDecodeStream      = 0;
    node->isLiveSource        = 0;
    node->isFloatStream       = 0;
    node->lowLatencyFlush     = 0;

    node->frameSize           = fs;
    node->targetFrameSize     = fs;
    node->nodeHrtf            = wantHrtf;
    node->enabled             = 1;
    node->panningMode         = BASS_HRTF_MODE_BINAURAL;
    node->useDirectFilter     = 0;
    node->useReflectionEffect = 0;
    node->usePathEffect       = 0;
    node->useVirtualSurround  = 0;
    node->useAmbisonics       = 0;
    node->useStereoInput      = 0;
    node->ambiOrder           = 1;
    node->surroundLayoutType  = IPL_SPEAKERLAYOUTTYPE_STEREO;

    node->dirX                = 0.0f;
    node->dirY                = 0.0f;
    node->dirZ                = -1.0f;
    node->smoothDirX          = 0.0f;
    node->smoothDirY          = 0.0f;
    node->smoothDirZ          = -1.0f;
    node->smoothSpatialBlend  = 1.0f;
    node->relX = node->relY = node->relZ = 0.0f;
    node->worldX = node->worldY = node->worldZ = 0.0f;
    node->useWorldPos         = 0;

    node->srcAheadX           = 0.0f;
    node->srcAheadY           = 1.0f;
    node->srcAheadZ           = 0.0f;
    node->dipoleWeight        = 0.0f;
    node->dipolePower         = 1.0f;
    node->useDipoleCalc       = 0;

    node->spatialBlend        = 1.0f;
    node->maxSpatialBlend     = 1.0f;
    node->distAtten           = 1.0f;
    node->userGain            = 1.0f;
    node->manualAtten         = 1.0f;
    node->useManualAtten      = 0;
    node->gainAtten           = 1.0f;
    node->prevGain            = 0.0f;
    node->smoothedHeadroom    = 1.0f;
    node->firstFrame          = 1;
    node->silentFrames        = 0;
    node->dspBlocksProcessed  = 0;

    ResetBiquadStates(node);
    node->lastToneProfile     = -1;
    node->lastProxBoost       = -1.0f;
    node->lastEqRate          = 0;
    node->subXoverRate        = 0;
    node->lastEqBlend         = -1.0f;

    node->distanceUnits       = 0.0f;
    node->effectiveDist       = 0.0f;
    node->occlusion           = 0.0f;
    node->airAbsorption       = 1.0f;
    node->airAbsCoeffLow      = 0.0002f;
    node->airAbsCoeffMid      = 0.0017f;
    node->airAbsCoeffHigh     = 0.0182f;
    node->transLow            = 0.35f;
    node->transMid            = 0.12f;
    node->transHigh           = 0.02f;
    node->baseTransLow        = 0.35f;
    node->baseTransMid        = 0.12f;
    node->baseTransHigh       = 0.02f;
    node->directivity         = 1.0f;
    node->sourceRadius        = 0.0f;
    node->interpolation       = 1;
    node->wasCulled           = 0;

    node->reverbTimes[0]      = 1.2f;
    node->reverbTimes[1]      = 1.0f;
    node->reverbTimes[2]      = 0.7f;
    node->reverbEq[0]         = 1.0f;
    node->reverbEq[1]         = 0.9f;
    node->reverbEq[2]         = 0.7f;
    node->reverbDelayMs       = 20.0f;
    node->reverbWetMix        = 0.25f;
    node->erWriteIdx          = 0;
    node->erLpStateL          = 0.0f;
    node->erLpStateR          = 0.0f;

    node->pathEq[0]           = 0.9f;
    node->pathEq[1]           = 0.7f;
    node->pathEq[2]           = 0.45f;
    node->pathSh[0]           = 1.0f;
    node->pathSh[1]           = 0.5f;
    node->pathSh[2]           = 0.5f;
    node->pathSh[3]           = 0.5f;
    node->pathWetMix          = 0.25f;

    node->minDist             = g_DefaultMinDist;
    node->maxDist             = g_DefaultMaxDist;
    node->rolloff             = g_DefaultRolloff;
    node->blendStep           = g_DefaultBlendStep;

    node->slidePosActive      = 0;
    node->slidePosMode        = BASS_HRTF_SLIDE_ONCE;
    node->slideLinearVolStep  = -1.0f;
    node->slideStartAtten     = -1.0f;
    node->slideEndAtten       = -1.0f;
    node->slideAttrActive     = 0;

    node->ringInFrames        = 0;
    node->ringOutReadPos      = 0;
    node->ringOutWritePos     = 0;
    node->dspFifoPrimed       = 0;
    node->tailFlushed         = 0;

    if (!node->binauralEffect) {
        IPLAudioSettings audioSettings = { (int32_t)effectiveRate, fs };
        IPLBinauralEffectSettings binSettings = { wantHrtf };
        if (fn_iplBinauralEffectCreate(g_Context, &audioSettings, &binSettings, &node->binauralEffect) != IPL_STATUS_SUCCESS) {
            Node_DestroyNow(node);
            return NULL;
        }
    }

    return node;
}

static DWORD ResolveChannelOrSample(DWORD handle, BOOL forDecodeStream, DWORD *outOwnedChan, BASS_CHANNELINFO *outInfo) {
    if (outOwnedChan) *outOwnedChan = 0;
    if (!handle) return 0;

    if (fn_BASS_ChannelGetInfo && fn_BASS_ChannelGetInfo(handle, outInfo)) {
        return handle;
    }
    if (fn_BASS_SampleGetInfo && fn_BASS_SampleGetChannel) {
        BASS_SAMPLE_INFO sInfo;
        if (fn_BASS_SampleGetInfo(handle, &sInfo)) {
            DWORD flags = BASS_SAMCHAN_STREAM | (forDecodeStream ? BASS_STREAM_DECODE : 0);
            DWORD ch = fn_BASS_SampleGetChannel(handle, flags);
            if (!ch && !forDecodeStream) {
                ch = fn_BASS_SampleGetChannel(handle, 0);
            }
            if (ch && fn_BASS_ChannelGetInfo(ch, outInfo)) {
                if (outOwnedChan && (flags & BASS_SAMCHAN_STREAM)) *outOwnedChan = ch;
                return ch;
            }
        }
    }
    return 0;
}

// ============================================================================
// MASTER LOOKAHEAD TRUE-PEAK LIMITER (BAO VE BUS TONG, 0 HARD-CLIPPING)
// ============================================================================
#define MAX_MASTER_LIMITERS 8
#define LIMITER_RING_SIZE   512
#define LIMITER_RING_MASK   511

typedef struct {
    volatile long refCount;
    volatile int alive;
    int slotIndex;
    DWORD channel;
    HDSP dspHandle;
    HSYNC freeSync;
    int sampleRate;
    int chans;
    int delaySamples;
    int writePos;
    float ceiling;
    float attackCoeff;
    float releaseCoeff;
    int holdSamples;
    int holdCounter;
    float targetGain;
    int targetHold;
    float envGain;
    float delayRing[LIMITER_RING_SIZE * 2];
    float gainRing[LIMITER_RING_SIZE];
} MasterLimiterState;

static MasterLimiterState* volatile g_Limiters[MAX_MASTER_LIMITERS] = {0};

static void MasterLimiter_Release(MasterLimiterState *st) {
    if (!st) return;
    if (ATOMIC_DEC(&st->refCount) == 0) {
        free(st);
    }
}

static MasterLimiterState* MasterLimiter_Acquire(MasterLimiterState *cand) {
    if (!cand) return NULL;
    Table_Lock();
    int slot = cand->slotIndex;
    if (slot < 0 || slot >= MAX_MASTER_LIMITERS || g_Limiters[slot] != cand || !cand->alive || cand->refCount <= 0) {
        Table_Unlock();
        return NULL;
    }
    ATOMIC_INC(&cand->refCount);
    Table_Unlock();
    return cand;
}

static void MasterLimiter_Unregister(MasterLimiterState *st) {
    if (!st) return;
    int shouldRel = 0;
    Table_Lock();
    int slot = st->slotIndex;
    if (slot >= 0 && slot < MAX_MASTER_LIMITERS && g_Limiters[slot] == st) {
        st->alive = 0;
        st->slotIndex = -1;
        g_Limiters[slot] = NULL;
        shouldRel = 1;
    }
    Table_Unlock();
    if (shouldRel) MasterLimiter_Release(st);
}

static void MasterLimiter_DetachAll(void) {
    for (int i = 0; i < MAX_MASTER_LIMITERS; ++i) {
        Table_Lock();
        MasterLimiterState *st = g_Limiters[i];
        if (st) ATOMIC_INC(&st->refCount);
        Table_Unlock();
        if (st) {
            if (st->freeSync && fn_BASS_ChannelRemoveSync) {
                fn_BASS_ChannelRemoveSync(st->channel, st->freeSync);
                st->freeSync = 0;
            }
            if (st->dspHandle && fn_BASS_ChannelRemoveDSP) {
                fn_BASS_ChannelRemoveDSP(st->channel, st->dspHandle);
                st->dspHandle = 0;
            }
            MasterLimiter_Unregister(st);
            MasterLimiter_Release(st);
        }
    }
}

static void B_CALLBACK MasterLimiter_FreeSync(HSYNC handle, DWORD channel, DWORD data, void *user) {
    MasterLimiter_Unregister((MasterLimiterState*)user);
}

static void B_CALLBACK MasterLimiter_DSPProc(HDSP handle, DWORD channel, void *buffer, DWORD length, void *user) {
    if (!buffer || length == 0) return;
    MasterLimiterState *st = MasterLimiter_Acquire((MasterLimiterState*)user);
    if (!st) return;

    int chans = (st->chans == 1) ? 1 : 2;
    int totalFrames = (int)(length / ((DWORD)chans * sizeof(float)));
    float *io = (float*)buffer;

    float ceiling   = st->ceiling;
    float kneeStart = ceiling * 0.72f;
    float kneeEnd   = ceiling * 1.28f;
    float kneeWidth = kneeEnd - kneeStart; // 0.56 * ceiling
    int delaySamp   = st->delaySamples;
    int wPos        = st->writePos;
    float envG      = st->envGain;
    float tgtG      = st->targetGain;
    int tgtHold     = st->targetHold;
    int holdCnt     = st->holdCounter;

    for (int i = 0; i < totalFrames; ++i) {
        float inL = io[i * chans];
        float inR = (chans == 2) ? io[i * 2 + 1] : inL;
        if (!(inL == inL) || fabsf(inL) > 1e6f) inL = 0.0f;
        if (!(inR == inR) || fabsf(inR) > 1e6f) inR = 0.0f;

        int rPos = (wPos + LIMITER_RING_SIZE - delaySamp) & LIMITER_RING_MASK;
        float outL = st->delayRing[rPos * 2];
        float outR = st->delayRing[rPos * 2 + 1];

        st->delayRing[wPos * 2]     = inL;
        st->delayRing[wPos * 2 + 1] = inR;

        // Soft-knee gain computation with +1.5% inter-sample true-peak margin
        float pk = ((fabsf(inL) > fabsf(inR)) ? fabsf(inL) : fabsf(inR)) * 1.015f;
        float inDes = 1.0f;
        if (pk > kneeStart) {
            float limited;
            if (pk >= kneeEnd) {
                limited = ceiling;
            } else {
                float ex = pk - kneeStart;
                limited = pk - (ex * ex) / (2.0f * kneeWidth);
            }
            inDes = limited / pk;
        }
        st->gainRing[wPos] = inDes;

        if (inDes <= tgtG) {
            tgtG = inDes;
            tgtHold = delaySamp;
        } else if (tgtHold > 0) {
            tgtHold--;
        } else {
            // Sliding minimum over delay window when previous lookahead minimum leaves
            float minG = 1.0f;
            int minAge = 0;
            for (int k = 0; k <= delaySamp; ++k) {
                int idx = (wPos + LIMITER_RING_SIZE - k) & LIMITER_RING_MASK;
                float g = st->gainRing[idx];
                if (g < minG) {
                    minG = g;
                    minAge = delaySamp - k;
                }
            }
            tgtG = minG;
            tgtHold = minAge;
        }

        if (tgtG < envG) {
            envG += st->attackCoeff * (tgtG - envG);
            holdCnt = st->holdSamples;
        } else if (holdCnt > 0) {
            holdCnt--;
        } else {
            envG += st->releaseCoeff * (tgtG - envG);
        }

        // Exact zero-overshoot guard on exiting delayed sample
        float outPk = ((fabsf(outL) > fabsf(outR)) ? fabsf(outL) : fabsf(outR)) * 1.005f;
        if (outPk * envG > ceiling) {
            envG = ceiling / outPk;
        }
        if (envG > 1.0f) envG = 1.0f;
        if (envG < 0.0f) envG = 0.0f;

        float resL = outL * envG;
        float resR = outR * envG;
        if (resL > 0.992f) resL = 0.992f;
        else if (resL < -0.992f) resL = -0.992f;
        if (resR > 0.992f) resR = 0.992f;
        else if (resR < -0.992f) resR = -0.992f;

        io[i * chans] = resL;
        if (chans == 2) io[i * 2 + 1] = resR;

        wPos = (wPos + 1) & LIMITER_RING_MASK;
    }

    st->writePos    = wPos;
    st->envGain     = envG;
    st->targetGain  = tgtG;
    st->targetHold  = tgtHold;
    st->holdCounter = holdCnt;

    MasterLimiter_Release(st);
}

// ============================================================================
// EXPORTED API FUNCTIONS
// ============================================================================

EXPORT void B_CALLBACK BASS_HRTF_SetToneProfile(int profile) {
    if (profile < BASS_HRTF_TONE_WARM || profile > BASS_HRTF_TONE_RAW) {
        profile = BASS_HRTF_TONE_WARM;
    }
    g_ToneProfile = profile;
}

EXPORT int B_CALLBACK BASS_HRTF_GetToneProfile(void) {
    return g_ToneProfile;
}

EXPORT HDSP B_CALLBACK BASS_HRTF_AttachMasterLimiter(DWORD channel, float ceiling, float lookaheadMs, float releaseMs) {
    if (!channel) return 0;
    if (!fn_BASS_ChannelSetDSP || !fn_BASS_ChannelGetInfo) {
        LoadAllSymbols(NULL, NULL);
    }
    if (!fn_BASS_ChannelSetDSP || !fn_BASS_ChannelGetInfo) return 0;

    // Tranh gan trung neu kenh da co Master Limiter
    Table_Lock();
    for (int i = 0; i < MAX_MASTER_LIMITERS; ++i) {
        if (g_Limiters[i] && g_Limiters[i]->alive && g_Limiters[i]->channel == channel) {
            HDSP existing = g_Limiters[i]->dspHandle;
            Table_Unlock();
            return existing;
        }
    }
    Table_Unlock();

    BASS_CHANNELINFO info;
    memset(&info, 0, sizeof(info));
    if (!fn_BASS_ChannelGetInfo(channel, &info)) return 0;

    MasterLimiterState *st = (MasterLimiterState*)calloc(1, sizeof(MasterLimiterState));
    if (!st) return 0;

    int sr = (info.freq > 0) ? (int)info.freq : 44100;
    if (ceiling <= 0.1f || ceiling > 0.99f) ceiling = 0.96f;
    if (lookaheadMs <= 0.0f) lookaheadMs = 3.0f;
    if (lookaheadMs > 10.0f) lookaheadMs = 10.0f;
    if (releaseMs < 10.0f) releaseMs = 55.0f;
    if (releaseMs > 500.0f) releaseMs = 500.0f;

    int delaySamp = (int)roundf(lookaheadMs * 0.001f * (float)sr);
    if (delaySamp < 16) delaySamp = 16;
    if (delaySamp > LIMITER_RING_SIZE - 2) delaySamp = LIMITER_RING_SIZE - 2;

    st->refCount     = 1;
    st->alive        = 1;
    st->slotIndex    = -1;
    st->channel      = channel;
    st->sampleRate   = sr;
    st->chans        = (info.chans == 1) ? 1 : 2;
    st->delaySamples = delaySamp;
    st->ceiling      = ceiling;
    st->attackCoeff  = 1.0f - expf(-4.6f / (float)delaySamp);
    st->releaseCoeff = 1.0f - expf(-1.0f / (releaseMs * 0.001f * (float)sr));
    st->holdSamples  = (int)(0.012f * (float)sr);
    st->envGain      = 1.0f;
    st->targetGain   = 1.0f;
    for (int i = 0; i < LIMITER_RING_SIZE; ++i) st->gainRing[i] = 1.0f;

    Table_Lock();
    for (int i = 0; i < MAX_MASTER_LIMITERS; ++i) {
        if (g_Limiters[i] == NULL) {
            st->slotIndex = i;
            g_Limiters[i] = st;
            break;
        }
    }
    Table_Unlock();
    if (st->slotIndex < 0) {
        free(st);
        return 0;
    }

    HDSP dsp = fn_BASS_ChannelSetDSP(channel, MasterLimiter_DSPProc, st, -1000);
    if (!dsp) {
        MasterLimiter_Unregister(st);
        return 0;
    }
    st->dspHandle = dsp;
    if (fn_BASS_ChannelSetSync) {
        st->freeSync = fn_BASS_ChannelSetSync(channel, BASS_SYNC_FREE, 0, MasterLimiter_FreeSync, st);
    }
    return dsp;
}

EXPORT BOOL B_CALLBACK BASS_HRTF_DetachMasterLimiter(DWORD channel) {
    if (!channel) return FALSE;
    MasterLimiterState *found = NULL;
    Table_Lock();
    for (int i = 0; i < MAX_MASTER_LIMITERS; ++i) {
        if (g_Limiters[i] && g_Limiters[i]->alive && g_Limiters[i]->channel == channel) {
            found = g_Limiters[i];
            ATOMIC_INC(&found->refCount);
            break;
        }
    }
    Table_Unlock();
    if (!found) return FALSE;
    if (found->freeSync && fn_BASS_ChannelRemoveSync) {
        fn_BASS_ChannelRemoveSync(found->channel, found->freeSync);
        found->freeSync = 0;
    }
    if (found->dspHandle && fn_BASS_ChannelRemoveDSP) {
        fn_BASS_ChannelRemoveDSP(found->channel, found->dspHandle);
        found->dspHandle = 0;
    }
    MasterLimiter_Unregister(found);
    MasterLimiter_Release(found);
    return TRUE;
}

EXPORT BOOL B_CALLBACK BASS_HRTF_InitEx(int sampleRate, const char* bassPath, const char* phononPath, const char* sofaPath, uint32_t steamAudioVersion) {
    if (g_Context != NULL) return TRUE;
    if (!LoadAllSymbols(bassPath, phononPath)) return FALSE;

    if (fn_BASS_SetConfig) {
        fn_BASS_SetConfig(BASS_CONFIG_FLOATDSP, TRUE);
    }

    g_SampleRate = (sampleRate > 0) ? sampleRate : 44100;
    g_FrameSize  = SanitizeFrameSize(g_FrameSize);
    if (sofaPath && sofaPath[0] != '\0') {
        strncpy(g_SofaPath, sofaPath, sizeof(g_SofaPath) - 1);
        g_SofaPath[sizeof(g_SofaPath) - 1] = '\0';
    } else {
        g_SofaPath[0] = '\0';
    }

    IPLContextSettings ctxSettings;
    memset(&ctxSettings, 0, sizeof(ctxSettings));
    ctxSettings.version = (steamAudioVersion > 0) ? steamAudioVersion : DEFAULT_STEAMAUDIO_VERSION;
    ctxSettings.simdLevel = 3;

    if (fn_iplContextCreate(&ctxSettings, &g_Context) != IPL_STATUS_SUCCESS) {
        uint32_t fallbacks[] = {
            0x00040503, 0x00040502, 0x00040501, 0x00040500,
            0x00040400, 0x00040300, 0x00040200, 0x00040100, 0x00040000
        };
        BOOL ok = FALSE;
        for (int i = 0; i < 9; ++i) {
            ctxSettings.version = fallbacks[i];
            if (fn_iplContextCreate(&ctxSettings, &g_Context) == IPL_STATUS_SUCCESS) {
                ok = TRUE;
                break;
            }
        }
        if (!ok) return FALSE;
    }

    IPLAudioSettings audioSettings = { g_SampleRate, g_FrameSize };
    IPLHRTFSettings hrtfSettings;
    memset(&hrtfSettings, 0, sizeof(hrtfSettings));
    if (g_SofaPath[0] != '\0') {
        hrtfSettings.type = 1;
        hrtfSettings.sofaFileName = g_SofaPath;
    } else {
        hrtfSettings.type = 0;
    }
    hrtfSettings.normType = 1;
    hrtfSettings.volume   = 1.00f; // Unity RMS chuan sach, tranh kich dinh gain gay vo tieng

    if (fn_iplHRTFCreate(g_Context, &audioSettings, &hrtfSettings, &g_HRTF) != IPL_STATUS_SUCCESS) {
        fn_iplContextRelease(&g_Context);
        g_Context = NULL;
        return FALSE;
    }

    // Khởi tạo nóng sẵn 1 Scratch Buffer cho Audio Thread
    HRTF_ScratchBuf *prewarm = AcquireScratch();
    if (prewarm) ReleaseScratch(prewarm);

    return TRUE;
}

EXPORT BOOL B_CALLBACK BASS_HRTF_Init(int sampleRate) {
    return BASS_HRTF_InitEx(sampleRate, NULL, NULL, NULL, 0);
}

EXPORT void B_CALLBACK BASS_HRTF_Free(void) {
    MasterLimiter_DetachAll();
    for (int i = 0; i < MAX_HRTF_CHANNELS; ++i) {
        Table_Lock();
        BASS_HRTF_Node *node = g_Nodes[i];
        if (node) {
            ATOMIC_INC(&node->refCount);
        }
        Table_Unlock();

        if (node) {
            DWORD freeSyncChan = node->isDSPMode ? node->sourceChan : node->handleKey;
            if (node->freeSync && fn_BASS_ChannelRemoveSync) {
                fn_BASS_ChannelRemoveSync(freeSyncChan, node->freeSync);
                node->freeSync = 0;
            }
            if (node->posSync && fn_BASS_ChannelRemoveSync) {
                fn_BASS_ChannelRemoveSync(node->sourceChan, node->posSync);
                node->posSync = 0;
            }
            if (node->isDSPMode && node->dspHandle && fn_BASS_ChannelRemoveDSP) {
                fn_BASS_ChannelRemoveDSP(node->sourceChan, node->dspHandle);
                node->dspHandle = 0;
            }
            UnregisterNodeSafe(node);
            Node_Release(node);
        }
    }

    Table_Lock();
    memset(g_HandleMap, 0, sizeof(g_HandleMap));
    g_MaxNodeLimit = 0;
    g_ActiveNodeCount = 0;
    g_AudibleNodeCount = 0;
    Table_Unlock();

    DrainNodePool();
    FreeAllScratch();

    for (int i = 0; i < MAX_ENV_BOXES; ++i) {
        g_EnvBoxes[i].active = 0;
    }
    g_EnvBoxCount = 0;
    g_AutoEnvRaycast = 0;

    for (int i = 0; i < g_RetiredHRTFCount; ++i) {
        if (g_RetiredHRTFs[i] && fn_iplHRTFRelease) {
            fn_iplHRTFRelease(&g_RetiredHRTFs[i]);
            g_RetiredHRTFs[i] = NULL;
        }
    }
    g_RetiredHRTFCount = 0;

    HrtfInit_Lock();
    for (int i = 0; i < MAX_RATE_HRTF_CACHE; ++i) {
        if (g_RateHRTFs[i].hrtf && fn_iplHRTFRelease) {
            fn_iplHRTFRelease(&g_RateHRTFs[i].hrtf);
        }
        g_RateHRTFs[i].hrtf = NULL;
        g_RateHRTFs[i].sampleRate = 0;
        g_RateHRTFs[i].frameSize = 0;
    }
    HrtfInit_Unlock();

    if (g_HRTF && fn_iplHRTFRelease) { fn_iplHRTFRelease(&g_HRTF); g_HRTF = NULL; }
    if (g_Context && fn_iplContextRelease) { fn_iplContextRelease(&g_Context); g_Context = NULL; }
}

// ============================================================================
// API SET FRAME SIZE (TOÀN CỤC & TỪNG NODE)
// ============================================================================
EXPORT BOOL B_CALLBACK BASS_HRTF_SetFrameSize(int frameSize) {
    if (frameSize < MIN_HRTF_FRAME_SIZE || frameSize > MAX_HRTF_FRAME_SIZE) return FALSE;
    int newFs = SanitizeFrameSize(frameSize);
    if (newFs == g_FrameSize && g_HRTF != NULL) return TRUE;
    g_FrameSize = newFs;
    DrainNodePool();

    if (g_Context && fn_iplHRTFCreate) {
        HrtfInit_Lock();
        for (int i = 0; i < MAX_RATE_HRTF_CACHE; ++i) {
            if (g_RateHRTFs[i].hrtf) {
                if (g_RetiredHRTFCount < 64) {
                    g_RetiredHRTFs[g_RetiredHRTFCount++] = g_RateHRTFs[i].hrtf;
                } else if (fn_iplHRTFRelease) {
                    fn_iplHRTFRelease(&g_RateHRTFs[i].hrtf);
                }
                g_RateHRTFs[i].hrtf = NULL;
                g_RateHRTFs[i].sampleRate = 0;
                g_RateHRTFs[i].frameSize = 0;
            }
        }
        HrtfInit_Unlock();

        IPLAudioSettings audioSettings = { g_SampleRate, newFs };
        IPLHRTFSettings hrtfSettings;
        memset(&hrtfSettings, 0, sizeof(hrtfSettings));
        if (g_SofaPath[0] != '\0') {
            hrtfSettings.type = 1;
            hrtfSettings.sofaFileName = g_SofaPath;
        } else {
            hrtfSettings.type = 0;
        }
        hrtfSettings.normType = 1;
        hrtfSettings.volume   = 1.00f;

        IPLHRTF newHrtf = NULL;
        if (fn_iplHRTFCreate(g_Context, &audioSettings, &hrtfSettings, &newHrtf) == IPL_STATUS_SUCCESS && newHrtf) {
            IPLHRTF oldHrtf = (IPLHRTF)ATOMIC_XCHG_PTR(&g_HRTF, newHrtf);
            // Giữ oldHrtf trong danh sách retired để các node đang chạy frame dở không bị UAF, giải phóng sạch lúc BASS_HRTF_Free!
            if (oldHrtf && g_RetiredHRTFCount < 64) {
                g_RetiredHRTFs[g_RetiredHRTFCount++] = oldHrtf;
            }
        }
    }

    int limit = g_MaxNodeLimit;
    if (limit > MAX_HRTF_CHANNELS) limit = MAX_HRTF_CHANNELS;
    for (int i = 0; i < limit; ++i) {
        BASS_HRTF_Node *node = NULL;
        Table_Lock();
        if (g_Nodes[i] && g_Nodes[i]->isAlive && g_Nodes[i]->refCount > 0) {
            node = g_Nodes[i];
            ATOMIC_INC(&node->refCount);
        }
        Table_Unlock();

        if (node) {
            node->targetFrameSize = newFs;
            if (node->isDSPMode && fn_BASS_ChannelSetAttribute) {
                fn_BASS_ChannelSetAttribute(node->sourceChan, BASS_ATTRIB_GRANULE, (float)newFs);
            }
            Node_Release(node);
        }
    }
    return TRUE;
}

EXPORT int B_CALLBACK BASS_HRTF_GetFrameSize(void) {
    return g_FrameSize;
}

EXPORT BOOL B_CALLBACK BASS_HRTF_SetNodeFrameSize(DWORD handle, int frameSize) {
    if (frameSize < MIN_HRTF_FRAME_SIZE || frameSize > MAX_HRTF_FRAME_SIZE) return FALSE;
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return FALSE;
    int newFs = SanitizeFrameSize(frameSize);
    node->targetFrameSize = newFs;
    if (node->isDSPMode && fn_BASS_ChannelSetAttribute) {
        fn_BASS_ChannelSetAttribute(node->sourceChan, BASS_ATTRIB_GRANULE, (float)newFs);
    }
    Node_Release(node);
    return TRUE;
}

EXPORT int B_CALLBACK BASS_HRTF_GetNodeFrameSize(DWORD handle) {
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return 0;
    int fs = node->targetFrameSize > 0 ? node->targetFrameSize : node->frameSize;
    Node_Release(node);
    return fs;
}

EXPORT BOOL B_CALLBACK BASS_HRTF_SetLiveStreamMode(DWORD handle, BOOL isLive, BOOL lowLatencyFlush) {
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return FALSE;
    node->isLiveSource = isLive ? 1 : 0;
    node->lowLatencyFlush = lowLatencyFlush ? 1 : 0;
    Node_Release(node);
    return TRUE;
}

// ============================================================================
// API MÔI TRƯỜNG VẬT LÝ & TƯỜNG CHẮN 3D
// ============================================================================
EXPORT int B_CALLBACK BASS_HRTF_EnvAddBoxPreset(int materialPresetId, float minX, float maxX, float minY, float maxY, float minZ, float maxZ) {
    if (materialPresetId < 0 || materialPresetId > 11) materialPresetId = 1;
    int idx = g_EnvBoxCount;
    if (idx >= MAX_ENV_BOXES) return -1;

    EnvBox *b = &g_EnvBoxes[idx];
    b->minX = (minX < maxX) ? minX : maxX;
    b->maxX = (minX < maxX) ? maxX : minX;
    b->minY = (minY < maxY) ? minY : maxY;
    b->maxY = (minY < maxY) ? maxY : minY;
    b->minZ = (minZ < maxZ) ? minZ : maxZ;
    b->maxZ = (minZ < maxZ) ? maxZ : minZ;
    b->mat  = g_PresetMaterials[materialPresetId];
    MEMORY_BARRIER();
    b->active = 1;
    g_EnvBoxCount = idx + 1;
    g_AutoEnvRaycast = 1;
    return idx;
}

EXPORT void B_CALLBACK BASS_HRTF_EnvClearBoxes(void) {
    g_AutoEnvRaycast = 0;
    int count = g_EnvBoxCount;
    g_EnvBoxCount = 0;
    for (int i = 0; i < count; ++i) {
        g_EnvBoxes[i].active = 0;
    }
}

EXPORT void B_CALLBACK BASS_HRTF_EnvSetAutoRaycast(BOOL enable) {
    g_AutoEnvRaycast = enable ? 1 : 0;
}

EXPORT BOOL B_CALLBACK BASS_HRTF_SetNodeMaterialPreset(DWORD handle, int materialPresetId) {
    if (materialPresetId < 0 || materialPresetId > 11) return FALSE;
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return FALSE;
    float tL = g_PresetMaterials[materialPresetId].transmission[0];
    float tM = g_PresetMaterials[materialPresetId].transmission[1];
    float tH = g_PresetMaterials[materialPresetId].transmission[2];
    node->baseTransLow  = tL;
    node->baseTransMid  = tM;
    node->baseTransHigh = tH;
    node->transLow      = tL;
    node->transMid      = tM;
    node->transHigh     = tH;
    Node_Release(node);
    return TRUE;
}

// ============================================================================
// API FX STEAMAUDIO & SET PARAM (HOÃN RESET SANG AUDIO THREAD AN TOÀN 100%)
// ============================================================================
EXPORT BOOL B_CALLBACK BASS_HRTF_AddSteamFX(DWORD handle, int fxType, int presetId) {
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return FALSE;
    BOOL ok = FALSE;

    if (fxType == BASS_HRTF_FX_DIRECT) {
        ok = EnsureDirectEffectCreated(node);
        if (ok) {
            if (presetId >= 0 && presetId <= 11) {
                node->baseTransLow  = g_PresetMaterials[presetId].transmission[0];
                node->baseTransMid  = g_PresetMaterials[presetId].transmission[1];
                node->baseTransHigh = g_PresetMaterials[presetId].transmission[2];
                node->transLow      = node->baseTransLow;
                node->transMid      = node->baseTransMid;
                node->transHigh     = node->baseTransHigh;
                if (presetId > 0 && node->occlusion < 0.35f) node->occlusion = 0.65f;
            }
            MEMORY_BARRIER();
            node->useDirectFilter = 1;
        }
    } else if (fxType == BASS_HRTF_FX_REFLECTION) {
        EnsureReflectionEffectCreated(node);
        if (presetId >= 0 && presetId < 16) {
            node->reverbTimes[0] = g_ReverbPresets[presetId].reverbTimes[0];
            node->reverbTimes[1] = g_ReverbPresets[presetId].reverbTimes[1];
            node->reverbTimes[2] = g_ReverbPresets[presetId].reverbTimes[2];
            node->reverbEq[0]    = g_ReverbPresets[presetId].eq[0];
            node->reverbEq[1]    = g_ReverbPresets[presetId].eq[1];
            node->reverbEq[2]    = g_ReverbPresets[presetId].eq[2];
            node->reverbDelayMs  = g_ReverbPresets[presetId].delayMs;
            node->reverbWetMix   = g_ReverbPresets[presetId].defaultWet;
        }
        MEMORY_BARRIER();
        node->useReflectionEffect = 1;
        ok = TRUE;
    } else if (fxType == BASS_HRTF_FX_PATHING) {
        ok = EnsurePathEffectCreated(node);
        if (ok) { MEMORY_BARRIER(); node->usePathEffect = 1; }
    } else if (fxType == BASS_HRTF_FX_VIRTUAL_SURROUND) {
        ok = EnsureVirtualSurroundCreated(node);
        if (ok) {
            if (presetId >= 0 && presetId <= 4) node->surroundLayoutType = presetId;
            MEMORY_BARRIER();
            node->useVirtualSurround = 1;
        }
    } else if (fxType == BASS_HRTF_FX_AMBISONICS) {
        ok = EnsureAmbisonicsCreated(node);
        if (ok) {
            if (presetId >= 1 && presetId <= 3) node->ambiOrder = presetId;
            MEMORY_BARRIER();
            node->useAmbisonics = 1;
        }
    } else if (fxType == BASS_HRTF_FX_PANNING) {
        ok = EnsurePanningEffectCreated(node);
        if (ok) { MEMORY_BARRIER(); node->panningMode = BASS_HRTF_MODE_PANNING; }
    }

    Node_Release(node);
    return ok;
}

EXPORT BOOL B_CALLBACK BASS_HRTF_RemoveSteamFX(DWORD handle, int fxType) {
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return FALSE;

    if (fxType == BASS_HRTF_FX_DIRECT) {
        node->useDirectFilter = 0;
        ATOMIC_OR_LONG(&node->pendingResetMask, RESET_BIT_DIRECT);
    } else if (fxType == BASS_HRTF_FX_REFLECTION) {
        node->useReflectionEffect = 0;
        ATOMIC_OR_LONG(&node->pendingResetMask, RESET_BIT_REFLECTION);
    } else if (fxType == BASS_HRTF_FX_PATHING) {
        node->usePathEffect = 0;
        ATOMIC_OR_LONG(&node->pendingResetMask, RESET_BIT_PATH);
    } else if (fxType == BASS_HRTF_FX_VIRTUAL_SURROUND) {
        node->useVirtualSurround = 0;
        if (node->panningMode == BASS_HRTF_MODE_VIRTUAL_SURROUND) node->panningMode = BASS_HRTF_MODE_BINAURAL;
        ATOMIC_OR_LONG(&node->pendingResetMask, RESET_BIT_SURROUND);
    } else if (fxType == BASS_HRTF_FX_AMBISONICS) {
        node->useAmbisonics = 0;
        if (node->panningMode == BASS_HRTF_MODE_AMBISONICS) node->panningMode = BASS_HRTF_MODE_BINAURAL;
        ATOMIC_OR_LONG(&node->pendingResetMask, RESET_BIT_AMBISONICS);
    } else if (fxType == BASS_HRTF_FX_PANNING) {
        if (node->panningMode == BASS_HRTF_MODE_PANNING) node->panningMode = BASS_HRTF_MODE_BINAURAL;
        ATOMIC_OR_LONG(&node->pendingResetMask, RESET_BIT_PANNING);
    }

    Node_Release(node);
    return TRUE;
}

EXPORT BOOL B_CALLBACK BASS_HRTF_ClearSteamFX(DWORD handle) {
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return FALSE;
    node->useDirectFilter     = 0;
    node->useReflectionEffect = 0;
    node->usePathEffect       = 0;
    node->useVirtualSurround  = 0;
    node->useAmbisonics       = 0;
    node->panningMode         = BASS_HRTF_MODE_BINAURAL;
    // Chỉ bật cờ reset cho các FX phụ (KHÔNG xóa đuôi Binaural đang phát để tránh tiếng "tách" khi đổi vùng FX!)
    ATOMIC_OR_LONG(&node->pendingResetMask,
        RESET_BIT_DIRECT | RESET_BIT_REFLECTION | RESET_BIT_PATH | RESET_BIT_SURROUND | RESET_BIT_AMBISONICS | RESET_BIT_PANNING);
    Node_Release(node);
    return TRUE;
}

EXPORT BOOL B_CALLBACK BASS_HRTF_SetFXParam(DWORD handle, int paramId, float value) {
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return FALSE;
    BOOL ok = TRUE;

    switch (paramId) {
        case BASS_HRTF_PARAM_OCCLUSION:
            node->occlusion = (value < 0.0f) ? 0.0f : ((value > 1.0f) ? 1.0f : value);
            break;
        case BASS_HRTF_PARAM_SPATIAL_BLEND:
            node->maxSpatialBlend = (value < 0.0f) ? 0.0f : ((value > 1.0f) ? 1.0f : value);
            {
                float b = node->effectiveDist * node->blendStep;
                float clamped = (b > node->maxSpatialBlend) ? node->maxSpatialBlend : b;
                if (clamped < 0.0f) clamped = 0.0f;
                Node_SeqBegin(node);
                node->spatialBlend = clamped;
                Node_SeqEnd(node);
            }
            break;
        case BASS_HRTF_PARAM_GAIN:
            {
                float ug = (value < 0.0f) ? 0.0f : value;
                node->userGain = ug;
                Node_SeqBegin(node);
                node->gainAtten = node->distAtten * ug;
                Node_SeqEnd(node);
            }
            break;
        case BASS_HRTF_PARAM_AIR_ABSORPTION:
            node->airAbsorption = (value < 0.0f) ? 0.0f : value;
            break;
        case BASS_HRTF_PARAM_DIRECTIVITY:
            node->directivity = (value < 0.0f) ? 0.0f : ((value > 1.0f) ? 1.0f : value);
            break;
        case BASS_HRTF_PARAM_DIRECTIVITY_WEIGHT:
            node->dipoleWeight = (value < 0.0f) ? 0.0f : ((value > 1.0f) ? 1.0f : value);
            node->useDipoleCalc = 1;
            break;
        case BASS_HRTF_PARAM_DIRECTIVITY_POWER:
            node->dipolePower = (value < 0.0f) ? 0.0f : value;
            node->useDipoleCalc = 1;
            break;
        case BASS_HRTF_PARAM_SOURCE_RADIUS:
            node->sourceRadius = (value < 0.0f) ? 0.0f : value;
            break;
        case BASS_HRTF_PARAM_TRANS_LOW:
            node->transLow = node->baseTransLow = (value < 0.0f) ? 0.0f : ((value > 1.0f) ? 1.0f : value);
            break;
        case BASS_HRTF_PARAM_TRANS_MID:
            node->transMid = node->baseTransMid = (value < 0.0f) ? 0.0f : ((value > 1.0f) ? 1.0f : value);
            break;
        case BASS_HRTF_PARAM_TRANS_HIGH:
            node->transHigh = node->baseTransHigh = (value < 0.0f) ? 0.0f : ((value > 1.0f) ? 1.0f : value);
            break;
        case BASS_HRTF_PARAM_REVERB_LOW:
            node->reverbTimes[0] = (value < 0.05f) ? 0.05f : ((value > 10.0f) ? 10.0f : value);
            break;
        case BASS_HRTF_PARAM_REVERB_MID:
            node->reverbTimes[1] = (value < 0.05f) ? 0.05f : ((value > 10.0f) ? 10.0f : value);
            break;
        case BASS_HRTF_PARAM_REVERB_HIGH:
            node->reverbTimes[2] = (value < 0.05f) ? 0.05f : ((value > 10.0f) ? 10.0f : value);
            break;
        case BASS_HRTF_PARAM_REVERB_EQ_LOW:
            node->reverbEq[0] = (value < 0.0f) ? 0.0f : ((value > 2.0f) ? 2.0f : value);
            break;
        case BASS_HRTF_PARAM_REVERB_EQ_MID:
            node->reverbEq[1] = (value < 0.0f) ? 0.0f : ((value > 2.0f) ? 2.0f : value);
            break;
        case BASS_HRTF_PARAM_REVERB_EQ_HIGH:
            node->reverbEq[2] = (value < 0.0f) ? 0.0f : ((value > 2.0f) ? 2.0f : value);
            break;
        case BASS_HRTF_PARAM_REVERB_DELAY_MS:
            node->reverbDelayMs = (value < 1.0f) ? 1.0f : ((value > 250.0f) ? 250.0f : value);
            break;
        case BASS_HRTF_PARAM_REVERB_WET:
            node->reverbWetMix = (value < 0.0f) ? 0.0f : ((value > 1.0f) ? 1.0f : value);
            break;
        case BASS_HRTF_PARAM_PATH_EQ_LOW:
            node->pathEq[0] = (value < 0.0f) ? 0.0f : ((value > 2.0f) ? 2.0f : value);
            break;
        case BASS_HRTF_PARAM_PATH_EQ_MID:
            node->pathEq[1] = (value < 0.0f) ? 0.0f : ((value > 2.0f) ? 2.0f : value);
            break;
        case BASS_HRTF_PARAM_PATH_EQ_HIGH:
            node->pathEq[2] = (value < 0.0f) ? 0.0f : ((value > 2.0f) ? 2.0f : value);
            break;
        case BASS_HRTF_PARAM_PATH_WET:
            node->pathWetMix = (value < 0.0f) ? 0.0f : ((value > 1.0f) ? 1.0f : value);
            break;
        case BASS_HRTF_PARAM_AMBI_ORDER:
            node->ambiOrder = ((int)value < 1) ? 1 : (((int)value > 3) ? 3 : (int)value);
            break;
        case BASS_HRTF_PARAM_SURROUND_LAYOUT:
            node->surroundLayoutType = ((int)value < 0) ? 0 : (((int)value > 4) ? 4 : (int)value);
            break;
        case BASS_HRTF_PARAM_INTERPOLATION:
            node->interpolation = ((int)value != 0) ? 1 : 0;
            break;
        case BASS_HRTF_PARAM_LOW_LATENCY_FLUSH:
            node->lowLatencyFlush = ((int)value != 0) ? 1 : 0;
            break;
        default:
            ok = FALSE;
            break;
    }

    Node_Release(node);
    return ok;
}

EXPORT float B_CALLBACK BASS_HRTF_GetFXParam(DWORD handle, int paramId) {
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return 0.0f;
    float val = 0.0f;

    switch (paramId) {
        case BASS_HRTF_PARAM_OCCLUSION:          val = node->occlusion; break;
        case BASS_HRTF_PARAM_SPATIAL_BLEND:      val = node->maxSpatialBlend; break;
        case BASS_HRTF_PARAM_GAIN:               val = node->userGain; break;
        case BASS_HRTF_PARAM_AIR_ABSORPTION:     val = node->airAbsorption; break;
        case BASS_HRTF_PARAM_DIRECTIVITY:        val = node->directivity; break;
        case BASS_HRTF_PARAM_DIRECTIVITY_WEIGHT: val = node->dipoleWeight; break;
        case BASS_HRTF_PARAM_DIRECTIVITY_POWER:  val = node->dipolePower; break;
        case BASS_HRTF_PARAM_SOURCE_RADIUS:      val = node->sourceRadius; break;
        case BASS_HRTF_PARAM_TRANS_LOW:          val = node->transLow; break;
        case BASS_HRTF_PARAM_TRANS_MID:          val = node->transMid; break;
        case BASS_HRTF_PARAM_TRANS_HIGH:         val = node->transHigh; break;
        case BASS_HRTF_PARAM_REVERB_LOW:         val = node->reverbTimes[0]; break;
        case BASS_HRTF_PARAM_REVERB_MID:         val = node->reverbTimes[1]; break;
        case BASS_HRTF_PARAM_REVERB_HIGH:        val = node->reverbTimes[2]; break;
        case BASS_HRTF_PARAM_REVERB_EQ_LOW:      val = node->reverbEq[0]; break;
        case BASS_HRTF_PARAM_REVERB_EQ_MID:      val = node->reverbEq[1]; break;
        case BASS_HRTF_PARAM_REVERB_EQ_HIGH:     val = node->reverbEq[2]; break;
        case BASS_HRTF_PARAM_REVERB_DELAY_MS:    val = node->reverbDelayMs; break;
        case BASS_HRTF_PARAM_REVERB_WET:         val = node->reverbWetMix; break;
        case BASS_HRTF_PARAM_PATH_EQ_LOW:        val = node->pathEq[0]; break;
        case BASS_HRTF_PARAM_PATH_EQ_MID:        val = node->pathEq[1]; break;
        case BASS_HRTF_PARAM_PATH_EQ_HIGH:       val = node->pathEq[2]; break;
        case BASS_HRTF_PARAM_PATH_WET:           val = node->pathWetMix; break;
        case BASS_HRTF_PARAM_AMBI_ORDER:         val = (float)node->ambiOrder; break;
        case BASS_HRTF_PARAM_SURROUND_LAYOUT:    val = (float)node->surroundLayoutType; break;
        case BASS_HRTF_PARAM_INTERPOLATION:      val = (float)node->interpolation; break;
        case BASS_HRTF_PARAM_LOW_LATENCY_FLUSH:  val = (float)node->lowLatencyFlush; break;
        default: break;
    }

    Node_Release(node);
    return val;
}

EXPORT BOOL B_CALLBACK BASS_HRTF_EnableReflectionEffect(DWORD handle, BOOL enable) {
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return FALSE;
    if (enable) {
        EnsureReflectionEffectCreated(node);
        MEMORY_BARRIER();
        node->useReflectionEffect = 1;
    } else {
        node->useReflectionEffect = 0;
    }
    Node_Release(node);
    return TRUE;
}

EXPORT BOOL B_CALLBACK BASS_HRTF_SetReflectionParams(DWORD handle, float reverbLow, float reverbMid, float reverbHigh, float eqLow, float eqMid, float eqHigh, float delayMs, float wetMix) {
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return FALSE;
    node->reverbTimes[0] = (reverbLow  < 0.05f) ? 0.05f : reverbLow;
    node->reverbTimes[1] = (reverbMid  < 0.05f) ? 0.05f : reverbMid;
    node->reverbTimes[2] = (reverbHigh < 0.05f) ? 0.05f : reverbHigh;
    node->reverbEq[0]    = (eqLow  < 0.0f) ? 0.0f : eqLow;
    node->reverbEq[1]    = (eqMid  < 0.0f) ? 0.0f : eqMid;
    node->reverbEq[2]    = (eqHigh < 0.0f) ? 0.0f : eqHigh;
    node->reverbDelayMs  = (delayMs < 1.0f) ? 1.0f : ((delayMs > 250.0f) ? 250.0f : delayMs);
    node->reverbWetMix   = (wetMix < 0.0f) ? 0.0f : ((wetMix > 1.0f) ? 1.0f : wetMix);
    Node_Release(node);
    return TRUE;
}

EXPORT BOOL B_CALLBACK BASS_HRTF_SetReflectionPreset(DWORD handle, int reverbPresetId, float wetMix) {
    if (reverbPresetId < 0 || reverbPresetId >= 16) return FALSE;
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return FALSE;
    EnsureReflectionEffectCreated(node);
    node->reverbTimes[0] = g_ReverbPresets[reverbPresetId].reverbTimes[0];
    node->reverbTimes[1] = g_ReverbPresets[reverbPresetId].reverbTimes[1];
    node->reverbTimes[2] = g_ReverbPresets[reverbPresetId].reverbTimes[2];
    node->reverbEq[0]    = g_ReverbPresets[reverbPresetId].eq[0];
    node->reverbEq[1]    = g_ReverbPresets[reverbPresetId].eq[1];
    node->reverbEq[2]    = g_ReverbPresets[reverbPresetId].eq[2];
    node->reverbDelayMs  = g_ReverbPresets[reverbPresetId].delayMs;
    node->reverbWetMix   = (wetMix >= 0.0f) ? ((wetMix > 1.0f) ? 1.0f : wetMix) : g_ReverbPresets[reverbPresetId].defaultWet;
    MEMORY_BARRIER();
    node->useReflectionEffect = 1;
    Node_Release(node);
    return TRUE;
}

EXPORT BOOL B_CALLBACK BASS_HRTF_EnablePathEffect(DWORD handle, BOOL enable) {
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return FALSE;
    if (enable) {
        if (!EnsurePathEffectCreated(node)) {
            Node_Release(node);
            return FALSE;
        }
        MEMORY_BARRIER();
        node->usePathEffect = 1;
    } else {
        node->usePathEffect = 0;
    }
    Node_Release(node);
    return TRUE;
}

EXPORT BOOL B_CALLBACK BASS_HRTF_SetPathParams(DWORD handle, float eqLow, float eqMid, float eqHigh, float sh0, float sh1, float sh2, float sh3, float wetMix) {
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return FALSE;
    node->pathEq[0]  = (eqLow  < 0.0f) ? 0.0f : eqLow;
    node->pathEq[1]  = (eqMid  < 0.0f) ? 0.0f : eqMid;
    node->pathEq[2]  = (eqHigh < 0.0f) ? 0.0f : eqHigh;
    node->pathSh[0]  = sh0;
    node->pathSh[1]  = sh1;
    node->pathSh[2]  = sh2;
    node->pathSh[3]  = sh3;
    node->pathWetMix = (wetMix < 0.0f) ? 0.0f : ((wetMix > 1.0f) ? 1.0f : wetMix);
    Node_Release(node);
    return TRUE;
}

EXPORT BOOL B_CALLBACK BASS_HRTF_EnableVirtualSurround(DWORD handle, BOOL enable, int speakerLayoutType) {
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return FALSE;
    if (enable) {
        if (!EnsureVirtualSurroundCreated(node)) {
            Node_Release(node);
            return FALSE;
        }
        if (speakerLayoutType >= 0 && speakerLayoutType <= 4) {
            node->surroundLayoutType = speakerLayoutType;
        }
        MEMORY_BARRIER();
        node->useVirtualSurround = 1;
    } else {
        node->useVirtualSurround = 0;
    }
    Node_Release(node);
    return TRUE;
}

EXPORT BOOL B_CALLBACK BASS_HRTF_EnableAmbisonics(DWORD handle, BOOL enable, int order) {
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return FALSE;
    if (enable) {
        if (!EnsureAmbisonicsCreated(node)) {
            Node_Release(node);
            return FALSE;
        }
        if (order >= 1 && order <= 3) node->ambiOrder = order;
        MEMORY_BARRIER();
        node->useAmbisonics = 1;
    } else {
        node->useAmbisonics = 0;
    }
    Node_Release(node);
    return TRUE;
}

EXPORT BOOL B_CALLBACK BASS_HRTF_SetPanningMode(DWORD handle, int mode) {
    if (mode < 0 || mode > 3) return FALSE;
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return FALSE;
    if (mode == BASS_HRTF_MODE_PANNING) EnsurePanningEffectCreated(node);
    else if (mode == BASS_HRTF_MODE_AMBISONICS) EnsureAmbisonicsCreated(node);
    else if (mode == BASS_HRTF_MODE_VIRTUAL_SURROUND) EnsureVirtualSurroundCreated(node);
    MEMORY_BARRIER();
    node->panningMode = mode;
    Node_Release(node);
    return TRUE;
}

EXPORT BOOL B_CALLBACK BASS_HRTF_SetDirectivityEx(DWORD handle, float dipoleWeight, float dipolePower, float aheadX, float aheadY, float aheadZ) {
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return FALSE;
    node->dipoleWeight  = (dipoleWeight < 0.0f) ? 0.0f : ((dipoleWeight > 1.0f) ? 1.0f : dipoleWeight);
    node->dipolePower   = (dipolePower  < 0.0f) ? 0.0f : dipolePower;
    node->srcAheadX     = aheadX;
    node->srcAheadY     = aheadY;
    node->srcAheadZ     = aheadZ;
    node->useDipoleCalc = 1;
    UpdateNode3DCoordinatesEx(node, node->relX, node->relY, node->relZ, g_ListenerYaw, g_ListenerPitch, 0);
    Node_Release(node);
    return TRUE;
}

EXPORT BOOL B_CALLBACK BASS_HRTF_SetAirAbsorptionBands(DWORD handle, float lowCoeff, float midCoeff, float highCoeff) {
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return FALSE;
    node->airAbsCoeffLow  = (lowCoeff  < 0.0f) ? 0.0f : lowCoeff;
    node->airAbsCoeffMid  = (midCoeff  < 0.0f) ? 0.0f : midCoeff;
    node->airAbsCoeffHigh = (highCoeff < 0.0f) ? 0.0f : highCoeff;
    Node_Release(node);
    return TRUE;
}

EXPORT BOOL B_CALLBACK BASS_HRTF_SetStereoInput(DWORD handle, BOOL enable) {
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return FALSE;
    node->useStereoInput = enable ? 1 : 0;
    if (enable && node->useDirectFilter) {
        EnsureDirectEffectCreated(node);
    }
    Node_Release(node);
    return TRUE;
}

EXPORT void B_CALLBACK BASS_HRTF_SetDistanceModel(float minDist, float maxDist, float rolloffFactor, float blendStep) {
    g_DefaultMinDist   = (minDist >= 0.0f) ? minDist : 1.0f;
    g_DefaultMaxDist   = (maxDist > g_DefaultMinDist) ? maxDist : (g_DefaultMinDist + 50.0f);
    g_DefaultRolloff   = (rolloffFactor >= 0.0f) ? rolloffFactor : 0.12f;
    g_DefaultBlendStep = (blendStep > 0.0f) ? blendStep : 0.25f;
}

EXPORT BOOL B_CALLBACK BASS_HRTF_SetNodeDistanceLimits(DWORD handle, float minDist, float maxDist, float rolloffFactor, float blendStep) {
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return FALSE;
    node->minDist   = (minDist >= 0.0f) ? minDist : g_DefaultMinDist;
    node->maxDist   = (maxDist > node->minDist) ? maxDist : (node->minDist + 50.0f);
    node->rolloff   = (rolloffFactor >= 0.0f) ? rolloffFactor : g_DefaultRolloff;
    node->blendStep = (blendStep > 0.0f) ? blendStep : g_DefaultBlendStep;
    Node_Release(node);
    return TRUE;
}

EXPORT BOOL B_CALLBACK BASS_HRTF_SetSourceRadius(DWORD handle, float radius) {
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return FALSE;
    node->sourceRadius = (radius < 0.0f) ? 0.0f : radius;
    Node_Release(node);
    return TRUE;
}

EXPORT BOOL B_CALLBACK BASS_HRTF_SetDirectivity(DWORD handle, float directivity) {
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return FALSE;
    if (directivity < 0.0f) directivity = 0.0f;
    if (directivity > 1.0f) directivity = 1.0f;
    node->directivity = directivity;
    node->useDipoleCalc = 0;
    Node_Release(node);
    return TRUE;
}

EXPORT BOOL B_CALLBACK BASS_HRTF_SlidePosition(DWORD handle, float targetX, float targetY, float targetZ, float timeMs) {
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return FALSE;
    if (timeMs <= 0.0f) {
        Node_Release(node);
        return FALSE;
    }

    node->slideStartX       = node->useWorldPos ? node->worldX : node->relX;
    node->slideStartY       = node->useWorldPos ? node->worldY : node->relY;
    node->slideStartZ       = node->useWorldPos ? node->worldZ : node->relZ;
    node->slideTargetX      = targetX;
    node->slideTargetY      = targetY;
    node->slideTargetZ      = targetZ;
    node->slidePosTotalMs   = timeMs;
    node->slidePosElapsedMs = 0.0f;
    node->slidePosMode      = BASS_HRTF_SLIDE_ONCE;
    node->slideLinearVolStep = -1.0f;
    node->slideStartAtten   = -1.0f;
    node->slideEndAtten     = -1.0f;
    MEMORY_BARRIER();
    node->slidePosActive    = 1;

    Node_Release(node);
    return TRUE;
}

// API MỚI: Trượt 3D toàn diện trên Audio Thread (hỗ trợ Once / Loop / PingPong + tính suy hao khoảng cách chính xác từng frame)
EXPORT BOOL B_CALLBACK BASS_HRTF_Slide3D(DWORD handle, float fromX, float fromY, float fromZ, float toX, float toY, float toZ, float timeMs, int slideMode, float volumeStep) {
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return FALSE;
    if (timeMs <= 0.0f) {
        Node_Release(node);
        return FALSE;
    }

    int normMode = (slideMode == BASS_HRTF_SLIDE_LOOP || slideMode == BASS_HRTF_SLIDE_PINGPONG) ? slideMode : BASS_HRTF_SLIDE_ONCE;

    // Nếu đang trượt cùng mode và tổng thời gian (ví dụ chỉ cập nhật vị trí người nghe khi di chuyển), giữ nguyên tiến độ elapsedMs!
    int sameTiming = (node->slidePosActive &&
                      node->slidePosMode == normMode &&
                      fabsf(node->slidePosTotalMs - timeMs) < 1.0f);

    node->useWorldPos        = 0;
    node->slideStartX        = fromX;
    node->slideStartY        = fromY;
    node->slideStartZ        = fromZ;
    node->slideTargetX       = toX;
    node->slideTargetY       = toY;
    node->slideTargetZ       = toZ;
    node->slidePosTotalMs    = timeMs;
    if (!sameTiming) {
        node->slidePosElapsedMs = 0.0f;
    }
    node->slidePosMode       = normMode;
    node->slideLinearVolStep = volumeStep;
    node->slideStartAtten    = -1.0f;
    node->slideEndAtten      = -1.0f;

    if (!sameTiming) {
        if (volumeStep > 0.0f) {
            float d0 = sqrtf(fromX * fromX + fromY * fromY + fromZ * fromZ);
            float a0 = 1.0f - d0 * (volumeStep * 0.01f);
            if (a0 < 0.0f) a0 = 0.0f;
            node->manualAtten    = a0;
            node->useManualAtten = 1;
        } else if (volumeStep == 0.0f) {
            node->manualAtten    = 1.0f;
            node->useManualAtten = 1;
        } else {
            node->useManualAtten = 0;
        }
        UpdateNode3DCoordinatesEx(node, fromX, fromY, fromZ, 0.0f, 0.0f, 1);
    }

    MEMORY_BARRIER();
    node->slidePosActive = 1;

    Node_Release(node);
    return TRUE;
}

EXPORT BOOL B_CALLBACK BASS_HRTF_SlideAttribute(DWORD handle, int attrType, float targetValue, float timeMs) {
    if (timeMs <= 0.0f || attrType < 1 || attrType > 5) return FALSE;
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return FALSE;

    float startVal = 0.0f;
    if (attrType == 1) startVal = node->occlusion;
    else if (attrType == 2) startVal = node->maxSpatialBlend;
    else if (attrType == 3) startVal = node->userGain;
    else if (attrType == 4) startVal = node->airAbsorption;
    else if (attrType == 5) startVal = node->reverbWetMix;

    node->slideAttrType = attrType;
    node->slideAttrStart = startVal;
    node->slideAttrTarget = targetValue;
    node->slideAttrTotalMs = timeMs;
    node->slideAttrElapsedMs = 0.0f;
    MEMORY_BARRIER();
    node->slideAttrActive = 1;

    Node_Release(node);
    return TRUE;
}

EXPORT BOOL B_CALLBACK BASS_HRTF_SetSpatialBlend(DWORD handle, float maxBlend) {
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return FALSE;
    if (maxBlend < 0.0f) maxBlend = 0.0f;
    if (maxBlend > 1.0f) maxBlend = 1.0f;
    node->maxSpatialBlend = maxBlend;
    float blend = node->effectiveDist * node->blendStep;
    float clamped = (blend > maxBlend) ? maxBlend : blend;
    if (clamped < 0.0f) clamped = 0.0f;
    Node_SeqBegin(node);
    node->spatialBlend = clamped;
    Node_SeqEnd(node);
    Node_Release(node);
    return TRUE;
}

// ============================================================================
// ATTACH DSP & STREAM CREATE
// ============================================================================
EXPORT HDSP B_CALLBACK BASS_HRTF_AttachDSP(DWORD channel, int priority) {
    if (!g_Context || !g_HRTF || !channel) return 0;

    BASS_HRTF_Node *existing = AcquireNode(channel);
    if (existing) {
        HDSP h = existing->isDSPMode ? existing->dspHandle : 0;
        Node_Release(existing);
        if (h) return h;
    }

    BASS_CHANNELINFO info;
    DWORD ownedChan = 0;
    DWORD resolvedChan = ResolveChannelOrSample(channel, FALSE, &ownedChan, &info);
    if (!resolvedChan) return 0;
    if (info.chans < 1 || info.chans > 2) return 0;

    BASS_HRTF_Node *node = CreateNodeBase(resolvedChan, info.freq, (int)info.chans);
    if (!node) return 0;
    node->isDSPMode       = 1;
    node->handleKey       = channel;
    node->ownedSampleChan = ownedChan;
    node->isDecodeStream  = (info.flags & BASS_STREAM_DECODE) ? 1 : 0;

    if (fn_BASS_ChannelSetAttribute) {
        fn_BASS_ChannelSetAttribute(resolvedChan, BASS_ATTRIB_GRANULE, (float)node->frameSize);
    }

    if (!RegisterNodeSafe(node)) {
        Node_Release(node);
        return 0;
    }

    HDSP dsp = fn_BASS_ChannelSetDSP(resolvedChan, HRTF_DSPProc, node, priority);
    if (!dsp) {
        UnregisterNodeSafe(node);
        return 0;
    }

    BindNodeKeySafe(node, dsp, 0, 1);
    node->freeSync = fn_BASS_ChannelSetSync(resolvedChan, BASS_SYNC_FREE, 0, HRTF_FreeSync, node);
    return dsp;
}

EXPORT BOOL B_CALLBACK BASS_HRTF_DetachDSP(DWORD channelOrDsp) {
    BASS_HRTF_Node *node = AcquireNode(channelOrDsp);
    if (!node) return FALSE;
    if (!node->isDSPMode) {
        Node_Release(node);
        return FALSE;
    }

    if (node->freeSync && fn_BASS_ChannelRemoveSync) {
        fn_BASS_ChannelRemoveSync(node->sourceChan, node->freeSync);
        node->freeSync = 0;
    }
    if (node->posSync && fn_BASS_ChannelRemoveSync) {
        fn_BASS_ChannelRemoveSync(node->sourceChan, node->posSync);
        node->posSync = 0;
    }
    if (node->dspHandle && fn_BASS_ChannelRemoveDSP) {
        fn_BASS_ChannelRemoveDSP(node->sourceChan, node->dspHandle);
        node->dspHandle = 0;
    }
    if (fn_BASS_ChannelSetAttribute) {
        fn_BASS_ChannelSetAttribute(node->sourceChan, BASS_ATTRIB_GRANULE, 0.0f);
    }

    UnregisterNodeSafe(node);
    Node_Release(node);
    return TRUE;
}

EXPORT void B_CALLBACK BASS_HRTF_SetAutoHeadroom(BOOL enable) {
    g_AutoHeadroom = enable ? 1 : 0;
}

EXPORT BOOL B_CALLBACK BASS_HRTF_SetEnabled(DWORD handle, BOOL enable) {
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return FALSE;
    int en = enable ? 1 : 0;
    if (en != node->enabled) {
        ATOMIC_OR_LONG(&node->pendingResetMask, RESET_MASK_ALL_FX);
        if (!en) Node_UnmarkAudible(node);
    }
    node->enabled = en;
    Node_Release(node);
    return TRUE;
}

EXPORT HSTREAM B_CALLBACK BASS_HRTF_StreamCreate(DWORD sourceChan, DWORD flags) {
    if (!g_Context || !g_HRTF || !sourceChan) return 0;

    BASS_CHANNELINFO info;
    DWORD ownedChan = 0;
    DWORD resolvedChan = ResolveChannelOrSample(sourceChan, TRUE, &ownedChan, &info);
    if (!resolvedChan) return 0;
    if (info.chans < 1) return 0;

    BASS_HRTF_Node *node = CreateNodeBase(resolvedChan, info.freq, (int)info.chans);
    if (!node) {
        if (ownedChan && fn_BASS_StreamFree) fn_BASS_StreamFree(ownedChan);
        return 0;
    }
    node->isDSPMode       = 0;
    node->ownedSampleChan = ownedChan;
    node->isDecodeStream  = (flags & BASS_STREAM_DECODE) ? 1 : 0;
    node->isFloatStream   = (flags & BASS_SAMPLE_FLOAT) ? 1 : 0;

    if (info.ctype == BASS_CTYPE_RECORD || (info.ctype == BASS_CTYPE_STREAM && info.filename == NULL)) {
        node->isLiveSource    = 1;
        node->lowLatencyFlush = 0;
        if (node->frameSize > 256) {
            node->targetFrameSize = 256;
        }
    }

    if (!RegisterNodeSafe(node)) {
        Node_Release(node);
        return 0;
    }

    HSTREAM hrtfStream = fn_BASS_StreamCreate(node->sampleRate, 2, flags, HRTF_StreamProc, node);
    if (!hrtfStream) {
        UnregisterNodeSafe(node);
        return 0;
    }

    BindNodeKeySafe(node, hrtfStream, 1, 0);
    node->freeSync = fn_BASS_ChannelSetSync(hrtfStream, BASS_SYNC_FREE, 0, HRTF_FreeSync, node);
    return hrtfStream;
}

// ============================================================================
// API TỌA ĐỘ 3D & LISTENER
// ============================================================================
EXPORT void B_CALLBACK BASS_HRTF_UpdateListenerEx(float listenerX, float listenerY, float listenerZ, float yawDeg, float pitchDeg, float rollDeg) {
    int posChanged = (fabsf(listenerX - g_ListenerX) > 1e-4f ||
                      fabsf(listenerY - g_ListenerY) > 1e-4f ||
                      fabsf(listenerZ - g_ListenerZ) > 1e-4f) ? 1 : 0;

    g_ListenerX     = listenerX;
    g_ListenerY     = listenerY;
    g_ListenerZ     = listenerZ;
    g_ListenerYaw   = yawDeg;
    g_ListenerPitch = pitchDeg;
    g_ListenerRoll  = rollDeg;

    int limit = g_MaxNodeLimit;
    if (limit > MAX_HRTF_CHANNELS) limit = MAX_HRTF_CHANNELS;

    for (int i = 0; i < limit; ++i) {
        BASS_HRTF_Node *node = NULL;
        Table_Lock();
        if (g_Nodes[i] && g_Nodes[i]->isAlive && g_Nodes[i]->refCount > 0) {
            node = g_Nodes[i];
            ATOMIC_INC(&node->refCount);
        }
        Table_Unlock();

        if (node) {
            if (node->isAlive && node->useWorldPos && !node->slidePosActive) {
                UpdateNode3DCoordinatesEx(node,
                                          node->worldX - listenerX,
                                          node->worldY - listenerY,
                                          node->worldZ - listenerZ,
                                          yawDeg,
                                          pitchDeg,
                                          posChanged);
            }
            Node_Release(node);
        }
    }
}

EXPORT void B_CALLBACK BASS_HRTF_UpdateListener(float listenerX, float listenerY, float listenerZ, float yawDeg, float pitchDeg) {
    BASS_HRTF_UpdateListenerEx(listenerX, listenerY, listenerZ, yawDeg, pitchDeg, 0.0f);
}

EXPORT BOOL B_CALLBACK BASS_HRTF_SetWorldPosition(DWORD handle, float worldX, float worldY, float worldZ, int bilinear) {
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return FALSE;

    node->slidePosActive = 0;
    node->useManualAtten = 0;
    node->worldX = worldX;
    node->worldY = worldY;
    node->worldZ = worldZ;
    node->useWorldPos = 1;
    node->interpolation = bilinear ? 1 : 0;

    UpdateNode3DCoordinatesEx(node,
                              worldX - g_ListenerX,
                              worldY - g_ListenerY,
                              worldZ - g_ListenerZ,
                              g_ListenerYaw,
                              g_ListenerPitch,
                              1);
    Node_Release(node);
    return TRUE;
}

EXPORT BOOL B_CALLBACK BASS_HRTF_SetUser3D(DWORD handle, float userX, float userY, float userZ, float listenerYawDeg, int bilinear) {
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return FALSE;

    node->slidePosActive = 0;
    node->useManualAtten = 0;
    node->useWorldPos = 0;
    node->interpolation = bilinear ? 1 : 0;
    UpdateNode3DCoordinatesEx(node, userX, userY, userZ, listenerYawDeg, 0.0f, 1);

    Node_Release(node);
    return TRUE;
}

EXPORT BOOL B_CALLBACK BASS_HRTF_SetPosition3D(DWORD handle, float listenerX, float listenerY, float listenerZ, float sourceX, float sourceY, float sourceZ, float listenerYawDeg, int bilinear) {
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return FALSE;

    node->slidePosActive = 0;
    node->useManualAtten = 0;
    node->worldX = sourceX;
    node->worldY = sourceY;
    node->worldZ = sourceZ;
    node->useWorldPos = 1;
    node->interpolation = bilinear ? 1 : 0;

    UpdateNode3DCoordinatesEx(node, sourceX - listenerX, sourceY - listenerY, sourceZ - listenerZ, listenerYawDeg, 0.0f, 1);

    Node_Release(node);
    return TRUE;
}

EXPORT BOOL B_CALLBACK BASS_HRTF_Set3D(DWORD handle, float userX, float userY, float userZ, float attenuation, int bilinear) {
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return FALSE;

    node->slidePosActive = 0;
    node->useWorldPos = 0;
    node->interpolation = bilinear ? 1 : 0;
    if (attenuation >= 0.0f) {
        node->manualAtten    = attenuation;
        node->useManualAtten = 1;
    } else {
        node->useManualAtten = 0;
    }
    UpdateNode3DCoordinatesEx(node, userX, userY, userZ, 0.0f, 0.0f, 1);

    Node_Release(node);
    return TRUE;
}

EXPORT BOOL B_CALLBACK BASS_HRTF_SetPositionAuto(DWORD handle, float userX, float userY, float userZ, float minDist, float maxDist, int bilinear) {
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return FALSE;

    node->slidePosActive = 0;
    node->useManualAtten = 0;
    node->useWorldPos = 0;
    node->minDist = (minDist >= 0.0f) ? minDist : g_DefaultMinDist;
    node->maxDist = (maxDist > node->minDist) ? maxDist : (node->minDist + 50.0f);

    UpdateNode3DCoordinatesEx(node, userX, userY, userZ, 0.0f, 0.0f, 1);
    node->interpolation = bilinear ? 1 : 0;

    Node_Release(node);
    return TRUE;
}

EXPORT BOOL B_CALLBACK BASS_HRTF_EnablePhysicalFilter(DWORD handle, BOOL enable) {
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return FALSE;

    if (enable) {
        if (!EnsureDirectEffectCreated(node)) {
            Node_Release(node);
            return FALSE;
        }
        MEMORY_BARRIER();
        node->useDirectFilter = 1;
    } else {
        node->useDirectFilter = 0;
    }

    Node_Release(node);
    return TRUE;
}

EXPORT BOOL B_CALLBACK BASS_HRTF_SetPhysicalParams(DWORD handle, float userX, float userY, float userZ, float occlusion, float airAbsorption) {
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return FALSE;

    if (!EnsureDirectEffectCreated(node)) {
        Node_Release(node);
        return FALSE;
    }

    node->slidePosActive = 0;
    node->useWorldPos = 0;
    UpdateNode3DCoordinatesEx(node, userX, userY, userZ, 0.0f, 0.0f, 1);

    if (occlusion < 0.0f) occlusion = 0.0f;
    if (occlusion > 1.0f) occlusion = 1.0f;
    node->occlusion = occlusion;
    node->airAbsorption = (airAbsorption < 0.0f) ? 0.0f : airAbsorption;
    MEMORY_BARRIER();
    node->useDirectFilter = 1;

    Node_Release(node);
    return TRUE;
}

EXPORT BOOL B_CALLBACK BASS_HRTF_SetTransmissionBands(DWORD handle, float lowBass, float mid, float highTreble) {
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return FALSE;
    float tL = (lowBass < 0.0f) ? 0.0f : ((lowBass > 1.0f) ? 1.0f : lowBass);
    float tM = (mid < 0.0f) ? 0.0f : ((mid > 1.0f) ? 1.0f : mid);
    float tH = (highTreble < 0.0f) ? 0.0f : ((highTreble > 1.0f) ? 1.0f : highTreble);
    node->baseTransLow  = tL;
    node->baseTransMid  = tM;
    node->baseTransHigh = tH;
    node->transLow      = tL;
    node->transMid      = tM;
    node->transHigh     = tH;
    Node_Release(node);
    return TRUE;
}

EXPORT BOOL B_CALLBACK BASS_HRTF_Reset(DWORD handle) {
    BASS_HRTF_Node *node = AcquireNode(handle);
    if (!node) return FALSE;
    node->slidePosActive = 0;
    node->slideAttrActive = 0;
    ATOMIC_OR_LONG(&node->pendingResetMask, RESET_MASK_FULL);
    Node_Release(node);
    return TRUE;
}

// Đảm bảo MSVC 32-bit (x86) xuất tên hàm sạch không bị mangle (_Func@N), đồng nhất 100% với x64 và ctypes
#if defined(_MSC_VER) && defined(_M_IX86)
    #pragma comment(linker, "/EXPORT:BASS_HRTF_InitEx=_BASS_HRTF_InitEx@20")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_Init=_BASS_HRTF_Init@4")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_Free=_BASS_HRTF_Free@0")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_SetFrameSize=_BASS_HRTF_SetFrameSize@4")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_GetFrameSize=_BASS_HRTF_GetFrameSize@0")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_SetNodeFrameSize=_BASS_HRTF_SetNodeFrameSize@8")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_GetNodeFrameSize=_BASS_HRTF_GetNodeFrameSize@4")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_SetLiveStreamMode=_BASS_HRTF_SetLiveStreamMode@12")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_EnvAddBoxPreset=_BASS_HRTF_EnvAddBoxPreset@28")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_EnvClearBoxes=_BASS_HRTF_EnvClearBoxes@0")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_EnvSetAutoRaycast=_BASS_HRTF_EnvSetAutoRaycast@4")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_SetNodeMaterialPreset=_BASS_HRTF_SetNodeMaterialPreset@8")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_AddSteamFX=_BASS_HRTF_AddSteamFX@12")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_RemoveSteamFX=_BASS_HRTF_RemoveSteamFX@8")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_ClearSteamFX=_BASS_HRTF_ClearSteamFX@4")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_SetFXParam=_BASS_HRTF_SetFXParam@12")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_GetFXParam=_BASS_HRTF_GetFXParam@8")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_EnableReflectionEffect=_BASS_HRTF_EnableReflectionEffect@8")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_SetReflectionParams=_BASS_HRTF_SetReflectionParams@36")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_SetReflectionPreset=_BASS_HRTF_SetReflectionPreset@12")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_EnablePathEffect=_BASS_HRTF_EnablePathEffect@8")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_SetPathParams=_BASS_HRTF_SetPathParams@36")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_EnableVirtualSurround=_BASS_HRTF_EnableVirtualSurround@12")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_EnableAmbisonics=_BASS_HRTF_EnableAmbisonics@12")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_SetPanningMode=_BASS_HRTF_SetPanningMode@8")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_SetDirectivityEx=_BASS_HRTF_SetDirectivityEx@24")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_SetAirAbsorptionBands=_BASS_HRTF_SetAirAbsorptionBands@16")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_SetStereoInput=_BASS_HRTF_SetStereoInput@8")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_SetDistanceModel=_BASS_HRTF_SetDistanceModel@16")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_SetNodeDistanceLimits=_BASS_HRTF_SetNodeDistanceLimits@20")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_SetSourceRadius=_BASS_HRTF_SetSourceRadius@8")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_SetDirectivity=_BASS_HRTF_SetDirectivity@8")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_SlidePosition=_BASS_HRTF_SlidePosition@20")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_Slide3D=_BASS_HRTF_Slide3D@40")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_SlideAttribute=_BASS_HRTF_SlideAttribute@16")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_SetSpatialBlend=_BASS_HRTF_SetSpatialBlend@8")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_AttachDSP=_BASS_HRTF_AttachDSP@8")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_DetachDSP=_BASS_HRTF_DetachDSP@4")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_SetAutoHeadroom=_BASS_HRTF_SetAutoHeadroom@4")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_SetEnabled=_BASS_HRTF_SetEnabled@8")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_StreamCreate=_BASS_HRTF_StreamCreate@8")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_UpdateListenerEx=_BASS_HRTF_UpdateListenerEx@24")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_UpdateListener=_BASS_HRTF_UpdateListener@20")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_SetWorldPosition=_BASS_HRTF_SetWorldPosition@20")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_SetUser3D=_BASS_HRTF_SetUser3D@24")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_SetPosition3D=_BASS_HRTF_SetPosition3D@36")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_Set3D=_BASS_HRTF_Set3D@24")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_SetPositionAuto=_BASS_HRTF_SetPositionAuto@28")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_EnablePhysicalFilter=_BASS_HRTF_EnablePhysicalFilter@8")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_SetPhysicalParams=_BASS_HRTF_SetPhysicalParams@24")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_SetTransmissionBands=_BASS_HRTF_SetTransmissionBands@16")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_Reset=_BASS_HRTF_Reset@4")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_SetToneProfile=_BASS_HRTF_SetToneProfile@4")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_GetToneProfile=_BASS_HRTF_GetToneProfile@0")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_AttachMasterLimiter=_BASS_HRTF_AttachMasterLimiter@16")
    #pragma comment(linker, "/EXPORT:BASS_HRTF_DetachMasterLimiter=_BASS_HRTF_DetachMasterLimiter@4")
#endif

#ifdef __cplusplus
}
#endif
