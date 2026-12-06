/* Emulated-target RC-PDG experiment on RTEMS/LEON3 (QEMU).
 *
 * Nine-task on-board chain (100 ms hyperperiod):
 *   T_s sensor 10ms, T_w watchdog 10ms, T_e estimation 20ms,
 *   T_c control 20ms, T_a actuator 20ms, T_t telemetry 50ms,
 *   T_g guidance 100ms, T_h health 100ms, T_m mode manager 100ms.
 *
 * Scripted guest-time phases:
 *   0-20 s   nominal
 *   20-40 s  in-model release jitter (+/-1 ms)
 *   40-60 s  mode-switch storm (switch every hyperperiod)
 *   60 s     config CRC corruption -> watchdog -> fallback; resync at 70 s
 *   80-100 s out-of-model jitter (+/-10 ms)
 *
 * Measurements (printed at the end, tag "STAT"):
 *   query / context-update latencies (ns: min/mean/max/P95/P99),
 *   visited edges per query (STC vs static-PDG baseline),
 *   engine CPU share, fallback events, verification misses.
 * Trace check (in-app): every realized buffer read verifies that a
 * query issued at the write context would have retained the edge.
 */
#include <rtems.h>
#include <rtems/counter.h>
#include <rtems/bspIo.h>
#include <string.h>
#include <stdio.h>
#include <stdlib.h>
#include "engine.h"

#define HP_MS        100
#ifndef RUN_SECONDS
#define RUN_SECONDS  100
#endif
#define MAX_SAMPLES  32768

/* node ids must match tables.h: sorted(TASKS) =
 * T_a T_c T_e T_g T_h T_m T_s T_t T_w */
enum { N_Ta, N_Tc, N_Te, N_Tg, N_Th, N_Tm, N_Ts, N_Tt, N_Tw };

/* ---------------- buffers ---------------- */
typedef struct {
    uint32_t version;
    uint32_t stamp_ms;
    uint32_t data;
    uint8_t  wmode, wslot;     /* context at write time */
    uint8_t  wtask;
    int      valid;
} sample_buf_t;

typedef struct {
    sample_buf_t b[2];
    volatile uint32_t active;
} double_buf_t;

static sample_buf_t sensor_buf, cmd_buf, target_buf, wd_buf;
static double_buf_t est_buf;
static rtems_id tlm_queue;

/* ---------------- experiment state ---------------- */
static volatile uint8_t cur_mode;
static volatile int phase;

/* instrumentation */
static uint32_t samp_query[MAX_SAMPLES];
static uint32_t samp_base[MAX_SAMPLES];
static uint32_t samp_update[8192];
static uint32_t n_q, n_b, n_u;
static uint64_t cyc_query_tot, cyc_base_tot, cyc_update_tot;
static uint64_t vis_stc_tot, vis_base_tot;
static uint64_t imp_stc_tot, imp_base_tot, act_stc_tot;
static uint32_t n_fallbacks, n_miss, n_miss_oom, n_flows;

/* ---------------- helpers ---------------- */
static uint32_t now_ms(void)
{
    return rtems_clock_get_ticks_since_boot() *
           rtems_configuration_get_milliseconds_per_tick();
}

static uint64_t elapsed_ns(rtems_counter_ticks t0)
{
    return rtems_counter_ticks_to_nanoseconds(
        rtems_counter_difference(rtems_counter_read(), t0));
}

static void busy_ms(uint32_t ms)
{
    rtems_counter_ticks t0 = rtems_counter_read();
    while (elapsed_ns(t0) < (uint64_t)ms * 1000000ull)
        ;
}

/* pseudo-random in +/- jms ms (LCG) */
static int32_t jitter_ms(uint32_t jms)
{
    static uint32_t s = 12345;
    s = s * 1103515245u + 12345u;
    return (int32_t)((s >> 16) % (2 * jms + 1)) - (int32_t)jms;
}

static uint32_t inj_jitter(void)
{
    if (phase == 1) return 1;    /* in-model +/-1 ms */
    if (phase == 4) return 10;   /* out of model */
    return 0;
}

/* ---------------- instrumented engine calls ---------------- */
static uint16_t meas_query(uint8_t origin, uint16_t H)
{
    rtems_counter_ticks t0 = rtems_counter_read();
    uint16_t r = rcpdg_query(origin, H, NULL);
    uint32_t c = (uint32_t)elapsed_ns(t0);
    cyc_query_tot += c;
    if (n_q < MAX_SAMPLES) samp_query[n_q] = c;
    n_q++;
    return c;
}

static void meas_update(uint8_t mode, uint8_t slot)
{
    rtems_counter_ticks t0 = rtems_counter_read();
    rcpdg_ctx_update(mode, slot);
    uint32_t c = (uint32_t)elapsed_ns(t0);
    cyc_update_tot += c;
    if (n_u < 8192) samp_update[n_u] = c;
    n_u++;
}

/* ---------------- buffer ops with trace check ---------------- */
static void buf_write(sample_buf_t *b, uint8_t task, uint32_t data)
{
    uint32_t t = now_ms();
    b->version++;
    b->stamp_ms = t;
    b->data = data;
    b->wmode = cur_mode;
    b->wslot = (uint8_t)((t % HP_MS) / 5);
    b->wtask = task;
    b->valid = 1;
}

/* verify: a query at the write context must retain writer->reader */
static void trace_check(const sample_buf_t *snap, uint8_t reader)
{
    uint32_t tr, hneed;
    uint16_t impact;
    if (!snap->valid || snap->wtask == reader)
        return;
    tr = now_ms();
    n_flows++;
    /* H so that slot_start + H covers the read (tiers anchor at slots);
     * derive the slot start from the write stamp, not the slot id, so
     * reads in a later hyperperiod get a correct (large) horizon */
    hneed = (tr - snap->stamp_ms) + (snap->stamp_ms % 5) + 5;
    impact = rcpdg_query_at(snap->wtask, snap->wmode, snap->wslot, hneed, NULL);
    if (!(impact & (1u << reader))) {
        if (phase == 4)
            n_miss_oom++;      /* out-of-model phase: detection expected */
        else
            n_miss++;
        printk("MISS reader=%u writer=%u ver=%u dt=%u phase=%d tr=%u stamp=%u wm=%u ws=%u hneed=%u imp=%x\n",
               reader, snap->wtask, snap->version, tr - snap->stamp_ms,
               phase, tr, snap->stamp_ms, snap->wmode, snap->wslot,
               hneed, impact);
    }
}

static void buf_read(sample_buf_t *b, uint8_t reader, sample_buf_t *snap)
{
    *snap = *b;
    trace_check(snap, reader);
}

static void dbuf_write(double_buf_t *d, uint8_t task, uint32_t data)
{
    uint32_t nxt = d->active ^ 1;
    buf_write(&d->b[nxt], task, data);
    d->active = nxt;
}

static void dbuf_read(double_buf_t *d, uint8_t reader, sample_buf_t *snap)
{
    *snap = d->b[d->active];
    trace_check(snap, reader);
}

/* ---------------- tasks ---------------- */
static rtems_task periodic_task(rtems_task_argument arg)
{
    uint8_t  me     = arg & 0xff;
    uint32_t period = (arg >> 8) & 0xff;
    uint32_t wa     = (arg >> 16) & 0xff;
    uint32_t wb     = (arg >> 24) & 0xff;
    sample_buf_t snap;
    uint32_t local_est = 0;
    uint32_t next, t;

    /* grid-absolute scheduling: releases at base + k*period on the
     * hyperperiod grid (base >= 1 s boot barrier); overshoot never
     * shifts the grid because the next release is grid-recomputed */
    t = now_ms();
    {
        uint32_t b = t < 1000 ? 1000 : t;
        next = (b + period - 1) / period * period;
    }
    printk("DIAG task %u alive, first release %u\n", me, next);
    while (1) {
        while ((t = now_ms()) < next) {
            uint32_t d = next - t;
            if (d > 2)
                rtems_task_wake_after(d - 1);   /* undershoot by 1 tick */
        }
        uint32_t rel = next;            /* logical grid release */
        next += period;
        /* advance into the modelled exec window (+ jitter, clamped);
         * sleep until just before the window, spin only the last tick,
         * so lower-priority tasks are not blocked by our wait */
        int32_t j = inj_jitter() ? jitter_ms(inj_jitter()) : 0;
        uint32_t target = rel + wa;
        if (j > 0)
            target += (uint32_t)j;
        else if (j < 0 && (uint32_t)(-j) < wa)
            target -= (uint32_t)(-j);
        while ((t = now_ms()) < target) {
            uint32_t d = target - t;
            if (d > 2)
                rtems_task_wake_after(d - 1);
        }
        uint32_t t0 = now_ms();

        switch (me) {
        case N_Ts:
            buf_write(&sensor_buf, me, t0);
            break;
        case N_Tw:
            buf_write(&wd_buf, me, t0);
            if (!rcpdg_config_crc_ok() && !rcpdg.fallback) {
                rcpdg_fallback();
                n_fallbacks++;
                printk("FALLBACK at %u ms (CRC)\n", t0);
            }
            break;
        case N_Te:
            buf_read(&sensor_buf, me, &snap);
            local_est = snap.data + 1;
            dbuf_write(&est_buf, me, local_est);
            break;
        case N_Tc: {
            uint32_t v = local_est * 2;
            dbuf_read(&est_buf, me, &snap);
            /* code-enforced freshness check: accept est <= 15 ms old */
            if (snap.valid && now_ms() - snap.stamp_ms > 15)
                v = 0;                      /* freshness alarm path */
            buf_read(&target_buf, me, &snap);
            buf_write(&cmd_buf, me, v);
            rtems_message_queue_send(tlm_queue, &v, sizeof(v));
            break;
        }
        case N_Ta:
            buf_read(&cmd_buf, me, &snap);
            break;
        case N_Tt: {
            uint32_t v;
            size_t sz;
            if (cur_mode == 2) break;       /* off in SAFE */
            buf_read(&sensor_buf, me, &snap);
            dbuf_read(&est_buf, me, &snap);
            buf_read(&cmd_buf, me, &snap);
            /* drain all pending telemetry messages (send must never block) */
            while (rtems_message_queue_receive(tlm_queue, &v, &sz,
                                               RTEMS_NO_WAIT, 0) ==
                   RTEMS_SUCCESSFUL)
                ;
            break;
        }
        case N_Tg:
            if (cur_mode == 2) break;       /* off in SAFE */
            buf_write(&target_buf, me, t0);
            break;
        case N_Th:
            buf_read(&wd_buf, me, &snap);
            break;
        default:
            break;                          /* N_Tm idles here */
        }
        /* simulate the rest of the work window at ~50% density */
        uint32_t spent = now_ms() - t0;
        uint32_t win = (wb - wa) / 2;
        if (spent < win)
            busy_ms(win - spent);
    }
}

/* mode manager: switches at hyperperiod boundaries (slot 0) */
static rtems_task mode_task(rtems_task_argument arg)
{
    (void)arg;
    uint32_t next = ((now_ms() < 1000 ? 1000 : now_ms()) + HP_MS - 1) /
                    HP_MS * HP_MS;
    while (1) {
        uint32_t t;
        while ((t = now_ms()) < next) {
            uint32_t d = next - t;
            if (d > 2)
                rtems_task_wake_after(d - 1);
        }
        next += HP_MS;
        if (phase == 2) {
            cur_mode = (cur_mode + 1) % 3;      /* storm */
        } else {
            uint32_t hp = now_ms() / HP_MS;
            cur_mode = (hp % 10 == 9) ? 2 : (hp % 5 == 4) ? 1 : 0;
        }
        /* clear-on-switch buffers */
        est_buf.b[0].valid = est_buf.b[1].valid = 0;
        target_buf.valid = 0;
        meas_update(cur_mode, (uint8_t)((now_ms() % HP_MS) / 5));
    }
}

/* per-horizon query buckets: 7 buckets are coprime with the 20-slot
 * hyperperiod cycle, so every bucket samples all phase slots evenly */
#define N_HB 7
static const uint16_t hb_ms[N_HB] = { 5, 10, 15, 25, 50, 75, 100 };
static uint64_t act_stc_h[N_HB], imp_stc_h[N_HB], imp_base_h[N_HB],
                n_hb[N_HB];

/* monitor: context update + queries at every 5 ms frame boundary */
static rtems_task monitor_task(rtems_task_argument arg)
{
    (void)arg;
    uint8_t origin = 0;
    uint8_t hi = 0;
    uint32_t vis;
    printk("DIAG monitor alive\n");
    while (now_ms() < 1000 || now_ms() % 5 != 0)
        ;                       /* align frame boundaries */
    while (1) {
        rtems_task_wake_after(5);
        uint8_t slot = (uint8_t)((now_ms() % HP_MS) / 5);
        meas_update(cur_mode, slot);
        origin = (origin + 1) % RCPDG_N_NODES;
        uint16_t H = hb_ms[hi];
        hi = (hi + 1) % N_HB;
        meas_query(origin, H);
        /* static-PDG baseline: same traversal machinery, no filtering */
        {
            rtems_counter_ticks t0 = rtems_counter_read();
            uint16_t imp = rcpdg_query_count(origin, H, 1, &vis, NULL);
            uint32_t c =
                (uint32_t)elapsed_ns(t0);
            cyc_base_tot += c;
            if (n_b < MAX_SAMPLES) samp_base[n_b] = c;
            n_b++;
            vis_base_tot += vis;
            imp_base_tot += __builtin_popcount((unsigned)imp);
            imp_base_h[(hi + N_HB - 1) % N_HB] +=
                __builtin_popcount((unsigned)imp);
        }
        {
            uint32_t act;
            uint16_t imp = rcpdg_query_count(origin, H, 0, &vis, &act);
            uint8_t b = (hi + N_HB - 1) % N_HB;
            vis_stc_tot += vis;
            act_stc_tot += act;
            imp_stc_tot += __builtin_popcount((unsigned)imp);
            act_stc_h[b] += act;
            imp_stc_h[b] += __builtin_popcount((unsigned)imp);
            n_hb[b]++;
        }
    }
}

/* ---------------- statistics ---------------- */
static int cmp_u32(const void *a, const void *b)
{
    uint32_t x = *(const uint32_t *)a, y = *(const uint32_t *)b;
    return (x > y) - (x < y);
}

static void report(const char *tag, uint32_t *s, uint32_t n, uint64_t tot)
{
    if (!n)
        return;
    qsort(s, n, sizeof(uint32_t), cmp_u32);
    printk("STAT %s n=%u min=%u mean=%llu p95=%u p99=%u max=%u\n",
           tag, n, s[0], (unsigned long long)(tot / n),
           s[(uint64_t)n * 95 / 100], s[(uint64_t)n * 99 / 100], s[n - 1]);
}

/* ---------------- init ---------------- */
rtems_task Init(rtems_task_argument ignored)
{
    (void)ignored;
    printk("\n=== RC-PDG emulated-target experiment boot ===\n");
    rcpdg_init();
    cur_mode = 0;

    /* counter sanity check */
    {
        rtems_counter_ticks c0 = rtems_counter_read();
        rtems_task_wake_after(10);
        rtems_counter_ticks c1 = rtems_counter_read();
        printk("DIAG counter: d=%llu ticks -> %llu ns (freq=%lu)\n",
               (unsigned long long)(c1 - c0),
               (unsigned long long)rtems_counter_ticks_to_nanoseconds(
                   rtems_counter_difference(c1, c0)),
               (unsigned long)rtems_counter_frequency());
    }

    rtems_status_code sc;
    sc = rtems_message_queue_create(rtems_build_name('T', 'L', 'M', 'Q'), 4,
                               sizeof(uint32_t),
                               RTEMS_DEFAULT_ATTRIBUTES, &tlm_queue);
    if (sc != RTEMS_SUCCESSFUL)
        printk("DIAG mq_create failed: %s\n", rtems_status_text(sc));

    static const struct { uint8_t node, period, wa, wb; } tt[] = {
        { N_Ts, 10, 0, 2 }, { N_Tw, 10, 1, 2 }, { N_Te, 20, 4, 7 },
        { N_Tc, 20, 10, 13 }, { N_Ta, 20, 14, 16 }, { N_Tt, 50, 20, 30 },
        { N_Tg, 100, 55, 57 }, { N_Th, 100, 40, 50 }, { N_Tm, 100, 50, 52 },
    };
    rtems_id id;
    for (int i = 0; i < 9; i++) {
        sc = rtems_task_create(rtems_build_name('T', '0' + i, ' ', ' '),
                          10 + i, 8192, RTEMS_DEFAULT_MODES,
                          RTEMS_DEFAULT_ATTRIBUTES, &id);
        if (sc != RTEMS_SUCCESSFUL) {
            printk("DIAG task_create %d failed: %s\n", i,
                   rtems_status_text(sc));
            continue;
        }
        sc = rtems_task_start(id, periodic_task,
                         tt[i].node | (tt[i].period << 8) |
                         (tt[i].wa << 16) | ((uint32_t)tt[i].wb << 24));
        if (sc != RTEMS_SUCCESSFUL)
            printk("DIAG task_start %d failed: %s\n", i,
                   rtems_status_text(sc));
    }
    sc = rtems_task_create(rtems_build_name('M', 'O', 'D', 'E'), 5, 8192,
                      RTEMS_DEFAULT_MODES, RTEMS_DEFAULT_ATTRIBUTES, &id);
    if (sc != RTEMS_SUCCESSFUL)
        printk("DIAG mode create failed: %s\n", rtems_status_text(sc));
    else if ((sc = rtems_task_start(id, mode_task, 0)) != RTEMS_SUCCESSFUL)
        printk("DIAG mode start failed: %s\n", rtems_status_text(sc));
    sc = rtems_task_create(rtems_build_name('M', 'O', 'N', 'I'), 3, 8192,
                      RTEMS_DEFAULT_MODES, RTEMS_DEFAULT_ATTRIBUTES, &id);
    if (sc != RTEMS_SUCCESSFUL)
        printk("DIAG moni create failed: %s\n", rtems_status_text(sc));
    else if ((sc = rtems_task_start(id, monitor_task, 0)) != RTEMS_SUCCESSFUL)
        printk("DIAG moni start failed: %s\n", rtems_status_text(sc));
    printk("DIAG all tasks launched\n");

    /* phase driver + corruption injection */
    for (int s = 0; s < RUN_SECONDS; s++) {
        rtems_task_wake_after(1000);
        uint32_t t = now_ms() / 1000;
        phase = t < 20 ? 0 : t < 40 ? 1 : t < 60 ? 2 : t < 80 ? 3 : 4;
        if (t == 60) {
            rcpdg_corrupt_config_for_test();
            printk("INJECT crc-corruption at %u s\n", t);
        }
        if (t == 70 && rcpdg.fallback) {
            rcpdg_init();          /* resynchronize: reload refined tables */
            printk("RESYNC at %u s\n", t);
        }
    }

    printk("=== experiment done ===\n");
    report("query_ns", samp_query, n_q < MAX_SAMPLES ? n_q : MAX_SAMPLES,
           cyc_query_tot);
    report("basequery_ns", samp_base, n_b < MAX_SAMPLES ? n_b : MAX_SAMPLES,
           cyc_base_tot);
    report("update_ns", samp_update, n_u < 8192 ? n_u : 8192, cyc_update_tot);
    printk("STAT visited_stc=%llu visited_base=%llu\n",
           (unsigned long long)vis_stc_tot, (unsigned long long)vis_base_tot);
    printk("STAT impact_stc=%llu impact_base=%llu active_stc=%llu\n",
           (unsigned long long)imp_stc_tot, (unsigned long long)imp_base_tot,
           (unsigned long long)act_stc_tot);
    for (int b = 0; b < N_HB; b++)
        printk("STAT horizon_ms=%u n=%llu act_stc=%llu imp_stc=%llu imp_base=%llu\n",
               hb_ms[b], (unsigned long long)n_hb[b],
               (unsigned long long)act_stc_h[b],
               (unsigned long long)imp_stc_h[b],
               (unsigned long long)imp_base_h[b]);
    printk("STAT fallbacks=%u flows=%u misses_inmodel=%u misses_oom=%u\n",
           n_fallbacks, n_flows, n_miss, n_miss_oom);
    printk("STAT engine_ns=%llu elapsed_ms=%u\n",
           (unsigned long long)(cyc_query_tot + cyc_base_tot + cyc_update_tot),
           now_ms());
    rtems_shutdown_executive(0);
}

/* RTEMS configuration */
#define CONFIGURE_APPLICATION_NEEDS_CONSOLE_DRIVER
#define CONFIGURE_APPLICATION_NEEDS_CLOCK_DRIVER
#define CONFIGURE_MAXIMUM_TASKS 16
#define CONFIGURE_MINIMUM_TASK_STACK_SIZE 8192
#define CONFIGURE_MAXIMUM_PERIODS 16
#define CONFIGURE_MAXIMUM_MESSAGE_QUEUES 2
#define CONFIGURE_MICROSECONDS_PER_TICK 1000
#define CONFIGURE_RTEMS_INIT_TASKS_TABLE
#define CONFIGURE_INIT_TASK_STACK_SIZE 16384
#define CONFIGURE_INIT
#include <rtems/confdefs.h>
