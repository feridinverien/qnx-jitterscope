/*
 * jitterscope_sampler.c - QNX SDP 8.0 target sampler for QNX JitterScope.
 *
 * Runs a periodic control thread on QNX 8.0 (QEMU x86_64/aarch64le or
 * Raspberry Pi 5), timestamps release/start/finish with
 * ClockTime(CLOCK_MONOTONIC), logs through slog2, and prints CSV rows in
 * the exact format the host tool `qnx-jitterscope analyze` consumes.
 *
 * Build (after: source ~/qnx800/qnxsdp-env.sh):
 *   qcc -Vgcc_ntox86_64    -O2 -Wall -o jitterscope_sampler jitterscope_sampler.c
 *   qcc -Vgcc_ntoaarch64le -O2 -Wall -o jitterscope_sampler jitterscope_sampler.c
 * Run on target, capture stdout to trace.csv, analyze on the host:
 *   ./jitterscope_sampler 200 > trace.csv
 *   qnx-jitterscope analyze trace.csv --fail-on-miss
 */
#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/neutrino.h>
#include <sys/slog2.h>
#include <time.h>
#include <unistd.h>

#define PERIOD_NS   1000000LL   /* 1 ms control loop */
#define DEADLINE_NS  900000LL
#define PRIO_CONTROL 60

static slog2_buffer_t logbuf;
static int jobs = 200;

static int64_t now_ns(void) {
    struct timespec ts;
    ClockTime(CLOCK_MONOTONIC, NULL, &ts);
    return (int64_t)ts.tv_sec * 1000000000LL + ts.tv_nsec;
}

static void emit(int64_t ts, const char *event, int with_spec) {
    if (with_spec)
        printf("%lld,control,%d,%s,%lld,%lld\n", (long long)ts, PRIO_CONTROL,
               event, (long long)PERIOD_NS, (long long)DEADLINE_NS);
    else
        printf("%lld,control,%d,%s,0,0\n", (long long)ts, PRIO_CONTROL, event);
}

static void *control_thread(void *arg) {
    (void)arg;
    struct sched_param sp = { .sched_priority = PRIO_CONTROL };
    pthread_setschedparam(pthread_self(), SCHED_FIFO, &sp);
    int64_t next = now_ns();
    for (int i = 0; i < jobs; i++) {
        int64_t release = now_ns();
        emit(release, "release", 1);
        emit(now_ns(), "start", 0);
        /* simulated control work: bounded busy section */
        volatile double acc = 0;
        for (int k = 0; k < 20000; k++) acc += k * 1.000001;
        (void)acc;
        int64_t finish = now_ns();
        emit(finish, "finish", 0);
        if (finish - release > DEADLINE_NS)
            slog2f(logbuf, 0, SLOG2_WARNING,
                   "control job %d missed deadline: %lld ns", i,
                   (long long)(finish - release));
        next += PERIOD_NS;
        int64_t sleep_ns = next - now_ns();
        if (sleep_ns > 0) {
            struct timespec ts = { sleep_ns / 1000000000LL, sleep_ns % 1000000000LL };
            nanosleep(&ts, NULL);
        } else {
            next = now_ns(); /* overrun: resync instead of bursting */
        }
    }
    return NULL;
}

int main(int argc, char **argv) {
    if (argc > 1) jobs = atoi(argv[1]);
    slog2_buffer_set_config_t cfg;
    memset(&cfg, 0, sizeof(cfg));
    cfg.buffer_set_name = "jitterscope";
    cfg.num_buffers = 1;
    cfg.verbosity_level = SLOG2_INFO;
    cfg.buffer_config[0].buffer_name = "control";
    cfg.buffer_config[0].num_pages = 4;
    if (slog2_register(&cfg, &logbuf, 0) != 0)
        fprintf(stderr, "slog2_register failed: %s\n", strerror(errno));
    printf("ts_ns,thread,priority,event,period_ns,deadline_ns\n");
    pthread_t th;
    if (pthread_create(&th, NULL, control_thread, NULL) != 0) {
        perror("pthread_create");
        return 1;
    }
    pthread_join(th, NULL);
    return 0;
}
