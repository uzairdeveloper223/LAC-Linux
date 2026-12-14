/* NDK surface calls the Unity libraries import: looper, frame callback,
   sensors, hardware buffers and media format keys. */
#include "lac.h"

int __android_log_print(int prio, const char *tag, const char *fmt, ...);

#include <errno.h>
#include <poll.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

/* ------------------------------------------------------------------ logging */
int __android_log_buf_write(int id, int prio, const char *tag, const char *text);

/* ------------------------------------------------------------------- looper */
typedef struct {
    int fd;
    int ident;
    int events;
    void *data;
} looper_fd;

typedef struct {
    looper_fd fds[32];
    int count;
    int wake[2];
    volatile int running;
} lac_looper;

static __thread lac_looper *tls_looper;

static lac_looper *looper_new(void) {
    lac_looper *l = calloc(1, sizeof(lac_looper));
    if (!l) return NULL;
    if (pipe(l->wake) != 0) { free(l); return NULL; }
    l->running = 1;
    return l;
}

static void *looper_prepare(int opts) {
    (void)opts;
    if (!tls_looper) tls_looper = looper_new();
    return tls_looper;
}

static void *looper_for_thread(void) {
    if (!tls_looper) tls_looper = looper_new();
    return tls_looper;
}

static void looper_acquire(void *lp) { (void)lp; }
static void looper_release(void *lp) { (void)lp; }

static int looper_add_fd(void *lp, int fd, int ident, int events, void *callback, void *data) {
    lac_looper *l = lp;
    if (!l || l->count >= 32) return -1;
    l->fds[l->count].fd = fd;
    l->fds[l->count].ident = ident;
    l->fds[l->count].events = events;
    l->fds[l->count].data = data;
    (void)callback;
    l->count++;
    return 1;
}

static int looper_remove_fd(void *lp, int fd) {
    lac_looper *l = lp;
    if (!l) return -1;
    for (int i = 0; i < l->count; i++) {
        if (l->fds[i].fd != fd) continue;
        l->fds[i] = l->fds[l->count - 1];
        l->count--;
        return 0;
    }
    return -1;
}

static void looper_wake(void *lp) {
    lac_looper *l = lp;
    if (!l) return;
    char byte = 1;
    ssize_t ignored = write(l->wake[1], &byte, 1);
    (void)ignored;
}

static int looper_poll_once(void *lp, int timeout_ms, int *out_fd, int *out_events, void **out_data) {
    lac_looper *l = lp ? lp : tls_looper;
    if (!l) return -4; /* ALOOPER_POLL_ERROR */
    struct pollfd pfds[34];
    int n = 0;
    pfds[n].fd = l->wake[0];
    pfds[n].events = POLLIN;
    pfds[n].revents = 0;
    n++;
    for (int i = 0; i < l->count && n < 34; i++, n++) {
        pfds[n].fd = l->fds[i].fd;
        pfds[n].events = (short)((l->fds[i].events & 1) ? POLLIN : POLLOUT);
        pfds[n].revents = 0;
    }
    int rc = poll(pfds, (nfds_t)n, timeout_ms);
    if (rc < 0) return -4;
    if (rc == 0) return -3; /* ALOOPER_POLL_TIMEOUT */
    if (pfds[0].revents & POLLIN) {
        char drain[16];
        ssize_t ignored = read(l->wake[0], drain, sizeof(drain));
        (void)ignored;
        return -1; /* ALOOPER_POLL_WAKE */
    }
    for (int i = 1; i < n; i++) {
        if (!pfds[i].revents) continue;
        int index = i - 1;
        if (out_fd) *out_fd = l->fds[index].fd;
        if (out_events) *out_events = pfds[i].revents;
        if (out_data) *out_data = l->fds[index].data;
        return l->fds[index].ident;
    }
    return -3;
}

/* -------------------------------------------------------------- choreographer */
typedef void (*frame_callback)(long long frame_time, void *data);

typedef struct {
    frame_callback callback;
    void *data;
    struct frame_entry *next;
} frame_entry;

typedef struct {
    frame_entry *head;
    pthread_t thread;
    pthread_mutex_t lock;
    int started;
    int quit;
} choreo;

static choreo g_choreo = {NULL, 0, PTHREAD_MUTEX_INITIALIZER, 0, 0};

static void *choreo_thread(void *arg) {
    choreo *c = arg;
    struct timespec step = {0, 16666666};
    while (!c->quit) {
        pthread_mutex_lock(&c->lock);
        frame_entry *list = c->head;
        c->head = NULL;
        pthread_mutex_unlock(&c->lock);
        struct timespec now;
        clock_gettime(CLOCK_MONOTONIC, &now);
        long long ns = (long long)now.tv_sec * 1000000000LL + now.tv_nsec;
        while (list) {
            frame_entry *next = list->next;
            list->callback(ns, list->data);
            free(list);
            list = next;
        }
        nanosleep(&step, NULL);
    }
    return NULL;
}

static void *choreo_instance(void) {
    pthread_mutex_lock(&g_choreo.lock);
    if (!g_choreo.started) {
        g_choreo.started = 1;
        pthread_create(&g_choreo.thread, NULL, choreo_thread, &g_choreo);
    }
    pthread_mutex_unlock(&g_choreo.lock);
    return &g_choreo;
}

static void choreo_post(frame_callback cb, void *data) {
    if (!cb) return;
    frame_entry *entry = calloc(1, sizeof(frame_entry));
    if (!entry) return;
    entry->callback = cb;
    entry->data = data;
    choreo_instance();
    pthread_mutex_lock(&g_choreo.lock);
    entry->next = g_choreo.head;
    g_choreo.head = entry;
    pthread_mutex_unlock(&g_choreo.lock);
}

static void choreo_post64(void *cb) { (void)cb; }

/* ------------------------------------------------------------- hardware buffer */
typedef struct {
    uint32_t width, height, layers, format, usage;
    uint64_t stride;
} lac_hwb_desc;

static void hwb_describe(void *buffer, lac_hwb_desc *desc) {
    (void)buffer;
    if (desc) memset(desc, 0, sizeof(*desc));
}
static void hwb_release(void *buffer) { (void)buffer; }

/* -------------------------------------------------------------------- sensors */
static void *sensor_null(void) { return NULL; }
static int sensor_fail(void) { errno = ENOSYS; return -1; }
static int sensor_zero(void) { return 0; }
static float sensor_float(void) { return 0.0f; }
static const char *sensor_name(void) { return "none"; }
static int sensor_list(void *list) { (void)list; return 0; }

/* ------------------------------------------------------- media format keys */
const char *AMEDIAFORMAT_KEY_MIME = "mime";
const char *AMEDIAFORMAT_KEY_WIDTH = "width";
const char *AMEDIAFORMAT_KEY_HEIGHT = "height";
const char *AMEDIAFORMAT_KEY_STRIDE = "stride";
const char *AMEDIAFORMAT_KEY_SLICE_HEIGHT = "slice-height";
const char *AMEDIAFORMAT_KEY_COLOR_FORMAT = "color-format";
const char *AMEDIAFORMAT_KEY_DURATION = "durationUs";
const char *AMEDIAFORMAT_KEY_FRAME_RATE = "frame-rate";
const char *AMEDIAFORMAT_KEY_CHANNEL_COUNT = "channel-count";
const char *AMEDIAFORMAT_KEY_SAMPLE_RATE = "sample-rate";
const char *AMEDIAFORMAT_KEY_LANGUAGE = "language";
const char *AMEDIAFORMAT_KEY_ROTATION = "rotation-degrees";
const char *AMEDIAFORMAT_KEY_COLOR_STANDARD = "color-standard";
const char *AMEDIAFORMAT_KEY_COLOR_RANGE = "color-range";
const char *AMEDIAFORMAT_KEY_ENCODER_DELAY = "encoder-delay";

/* --------------------------------------------------------------------- misc */
static void android_set_abort_message(const char *message) {
    if (message) fprintf(stderr, "abort message: %s\n", message);
}

static void lac_assert2(const char *file, int line, const char *func, const char *message) {
    fprintf(stderr, "%s:%d: %s: assertion failed: %s\n", file, line, func, message);
    abort();
}

static int lac_fd_isset_chk(int fd, const void *set, size_t size) {
    (void)size;
    if (!set) return 0;
    return FD_ISSET(fd, (fd_set *)set);
}

static const void *property_find(const char *name) { (void)name; return NULL; }
static int property_read(const void *prop, char *value, char *name) {
    (void)prop;
    if (value) value[0] = '\0';
    if (name) name[0] = '\0';
    return 0;
}

int __android_log_buf_write(int id, int prio, const char *tag, const char *text) {
    (void)id;
    return __android_log_print(prio, tag, "%s", text);
}

/* Lookup table for the loader. */
typedef struct { const char *name; void *fn; } ndk_entry;

void *lac_ndk_symbol(const char *name) {
    static const ndk_entry table[] = {
        {"ALooper_prepare", (void *)looper_prepare},
        {"ALooper_forThread", (void *)looper_for_thread},
        {"ALooper_acquire", (void *)looper_acquire},
        {"ALooper_release", (void *)looper_release},
        {"ALooper_addFd", (void *)looper_add_fd},
        {"ALooper_removeFd", (void *)looper_remove_fd},
        {"ALooper_wake", (void *)looper_wake},
        {"ALooper_pollOnce", (void *)looper_poll_once},
        {"AChoreographer_getInstance", (void *)choreo_instance},
        {"AChoreographer_postFrameCallback", (void *)choreo_post},
        {"AChoreographer_postFrameCallback64", (void *)choreo_post64},
        {"AHardwareBuffer_describe", (void *)hwb_describe},
        {"AHardwareBuffer_release", (void *)hwb_release},
        {"ASensorManager_getInstance", (void *)sensor_null},
        {"ASensorManager_getDefaultSensor", (void *)sensor_null},
        {"ASensorManager_getSensorList", (void *)sensor_list},
        {"ASensorManager_createEventQueue", (void *)sensor_null},
        {"ASensorManager_destroyEventQueue", (void *)sensor_zero},
        {"ASensorEventQueue_enableSensor", (void *)sensor_fail},
        {"ASensorEventQueue_disableSensor", (void *)sensor_fail},
        {"ASensorEventQueue_setEventRate", (void *)sensor_fail},
        {"ASensorEventQueue_getEvents", (void *)sensor_zero},
        {"ASensorEventQueue_hasEvents", (void *)sensor_fail},
        {"ASensor_getMinDelay", (void *)sensor_zero},
        {"ASensor_getName", (void *)sensor_name},
        {"ASensor_getVendor", (void *)sensor_name},
        {"ASensor_getResolution", (void *)sensor_float},
        {"ASensor_getType", (void *)sensor_zero},
        {"__android_log_buf_write", (void *)__android_log_buf_write},
        {"android_set_abort_message", (void *)android_set_abort_message},
        {"__assert2", (void *)lac_assert2},
        {"__FD_ISSET_chk", (void *)lac_fd_isset_chk},
        {"__system_property_find", (void *)property_find},
        {"__system_property_read", (void *)property_read},
        {"AMEDIAFORMAT_KEY_MIME", (void *)&AMEDIAFORMAT_KEY_MIME},
        {"AMEDIAFORMAT_KEY_WIDTH", (void *)&AMEDIAFORMAT_KEY_WIDTH},
        {"AMEDIAFORMAT_KEY_HEIGHT", (void *)&AMEDIAFORMAT_KEY_HEIGHT},
        {"AMEDIAFORMAT_KEY_STRIDE", (void *)&AMEDIAFORMAT_KEY_STRIDE},
        {"AMEDIAFORMAT_KEY_SLICE_HEIGHT", (void *)&AMEDIAFORMAT_KEY_SLICE_HEIGHT},
        {"AMEDIAFORMAT_KEY_COLOR_FORMAT", (void *)&AMEDIAFORMAT_KEY_COLOR_FORMAT},
        {"AMEDIAFORMAT_KEY_DURATION", (void *)&AMEDIAFORMAT_KEY_DURATION},
        {"AMEDIAFORMAT_KEY_FRAME_RATE", (void *)&AMEDIAFORMAT_KEY_FRAME_RATE},
        {"AMEDIAFORMAT_KEY_CHANNEL_COUNT", (void *)&AMEDIAFORMAT_KEY_CHANNEL_COUNT},
        {"AMEDIAFORMAT_KEY_SAMPLE_RATE", (void *)&AMEDIAFORMAT_KEY_SAMPLE_RATE},
        {"AMEDIAFORMAT_KEY_LANGUAGE", (void *)&AMEDIAFORMAT_KEY_LANGUAGE},
        {"AMEDIAFORMAT_KEY_ROTATION", (void *)&AMEDIAFORMAT_KEY_ROTATION},
        {"AMEDIAFORMAT_KEY_COLOR_STANDARD", (void *)&AMEDIAFORMAT_KEY_COLOR_STANDARD},
        {"AMEDIAFORMAT_KEY_COLOR_RANGE", (void *)&AMEDIAFORMAT_KEY_COLOR_RANGE},
        {"AMEDIAFORMAT_KEY_ENCODER_DELAY", (void *)&AMEDIAFORMAT_KEY_ENCODER_DELAY},
    };
    for (size_t i = 0; i < sizeof(table) / sizeof(table[0]); i++)
        if (strcmp(table[i].name, name) == 0) return table[i].fn;
    return NULL;
}
