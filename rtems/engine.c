/* RC-PDG online query engine -- implementation.
 *
 * Query semantics (conservative over-approximation of the ideal query):
 *  - horizon H maps to the smallest covering tier (25/50/100 ms);
 *  - reachable modes: the current mode only, unless a mode-manager
 *    switch point (slot 10 of each hyperperiod) falls inside the
 *    horizon, in which case all modes are considered reachable;
 *  - an edge is active iff its tier bitmap has a bit set for some
 *    reachable mode at the CURRENT slot (the bitmap already encodes
 *    the H look-ahead over phases);
 *  - impact set = nodes reachable from the origin via active edges;
 *  - arrival lower bounds: min over reachable classes of the offline
 *    earliest-arrival table, composed by max-plus along the BFS.
 * In fallback mode every edge is active (base summary).
 */
#include <string.h>
#include "engine.h"

rcpdg_engine_t rcpdg;

/* FNV-1a over the refined tables: the configuration integrity anchor */
static uint32_t rcpdg_compute_crc(void)
{
    uint32_t h = 2166136261u;
    const uint8_t *p = (const uint8_t *)rcpdg_edge_bitmap;
    unsigned i;
    for (i = 0; i < sizeof(rcpdg_edge_bitmap); i++) {
        h ^= p[i];
        h *= 16777619u;
    }
    p = (const uint8_t *)rcpdg_edge_earliest;
    for (i = 0; i < sizeof(rcpdg_edge_earliest); i++) {
        h ^= p[i];
        h *= 16777619u;
    }
    return h;
}

void rcpdg_init(void)
{
    memset(&rcpdg, 0, sizeof(rcpdg));
    rcpdg.crc = rcpdg_compute_crc();
}

int rcpdg_config_crc_ok(void)
{
    return rcpdg.crc == rcpdg_compute_crc();
}

void rcpdg_corrupt_config_for_test(void)
{
    /* flip one bit in the earliest-arrival table (simulates a
     * configuration/calibration fault); CRC check will catch it */
    ((uint8_t *)rcpdg_edge_earliest)[0] ^= 0x01;
}

void rcpdg_ctx_update(uint8_t mode, uint8_t slot)
{
    rcpdg.mode = mode;
    rcpdg.slot = slot;
    rcpdg.n_update++;
}

void rcpdg_fallback(void)
{
    rcpdg.fallback = 1;
    rcpdg.n_fallback++;
}

/* mode switches and clear-on-switch happen at hyperperiod boundaries */
#define SWITCH_SLOT 0

/* core query; force_all=1 ignores bitmaps (static-PDG baseline) */
static uint16_t do_query(uint8_t origin, uint8_t mode, uint8_t slot,
                         uint16_t H, uint8_t *arrival,
                         int force_all, uint32_t *visited, uint32_t *active)
{
    uint8_t tier;
    uint64_t amask;
    uint16_t impact;
    uint8_t  arr[RCPDG_N_NODES];
    int e, m, changed;
    uint8_t modes_mask;
    uint8_t slots_to_switch;
    uint32_t vis = 0;

    /* tier selection: smallest tier >= H */
    for (tier = 0; tier < RCPDG_N_HT; tier++)
        if (rcpdg_htiers[tier] >= H)
            break;
    if (tier == RCPDG_N_HT)
        tier = RCPDG_N_HT - 1;

    /* reachable modes within H */
    slots_to_switch = (SWITCH_SLOT + RCPDG_NSLOTS - slot) % RCPDG_NSLOTS;
    if ((uint32_t)slots_to_switch * 5 <= H)
        modes_mask = (1 << RCPDG_N_MODES) - 1;   /* a switch may occur */
    else
        modes_mask = 1 << mode;

    /* active edges */
    if (rcpdg.fallback || force_all) {
        amask = (RCPDG_N_EDGES >= 64) ? ~0ULL : ((1ULL << RCPDG_N_EDGES) - 1);
    } else {
        amask = 0;
        for (e = 0; e < RCPDG_N_EDGES; e++) {
            for (m = 0; m < RCPDG_N_MODES; m++) {
                if (!(modes_mask & (1 << m)))
                    continue;
                if (rcpdg_edge_bitmap[tier][e] &
                    (1ULL << (m * RCPDG_NSLOTS + slot))) {
                    amask |= 1ULL << e;
                    break;
                }
            }
        }
    }

    /* BFS over active edges with max-plus arrival lower bounds */
    memset(arr, 255, sizeof(arr));
    arr[origin] = 0;
    impact = 1u << origin;
    do {
        changed = 0;
        for (e = 0; e < RCPDG_N_EDGES; e++) {
            uint8_t s, d, best;
            if (!(amask & (1ULL << e)))
                continue;
            vis++;          /* count only ACTIVE edges actually scanned */
            s = rcpdg_edge_src[e];
            d = rcpdg_edge_dst[e];
            if (!(impact & (1u << s)))
                continue;
            /* earliest additional delay: min over reachable classes */
            best = 255;
            if (rcpdg.fallback || force_all) {
                best = 0;
            } else {
                for (m = 0; m < RCPDG_N_MODES; m++) {
                    uint8_t v;
                    if (!(modes_mask & (1 << m)))
                        continue;
                    v = rcpdg_edge_earliest[e][m * RCPDG_NSLOTS + slot];
                    if (v < best)
                        best = v;
                }
            }
            if (best == 255)
                continue;
            /* horizon filter: discard only on lower-bound information */
            if ((uint32_t)arr[s] + best > H)
                continue;
            if (!(impact & (1u << d)) || arr[s] + best < arr[d]) {
                uint16_t nd = arr[s] + best;
                arr[d] = nd > 254 ? 254 : (uint8_t)nd;
                impact |= 1u << d;
                changed = 1;
            }
        }
    } while (changed);

    if (visited)
        *visited = vis;
    if (active) {
        uint32_t a = 0;
        uint64_t m64 = amask;
        while (m64) {
            a += (uint32_t)(m64 & 1);
            m64 >>= 1;
        }
        *active = a;
    }
    if (arrival)
        memcpy(arrival, arr, RCPDG_N_NODES);
    return impact;
}

uint16_t rcpdg_query(uint8_t origin, uint16_t H, uint8_t *arrival)
{
    rcpdg.n_query++;
    return do_query(origin, rcpdg.mode, rcpdg.slot, H, arrival, 0, NULL, NULL);
}

uint16_t rcpdg_query_at(uint8_t origin, uint8_t mode, uint8_t slot,
                      uint16_t H, uint8_t *arrival)
{
    return do_query(origin, mode, slot, H, arrival, 0, NULL, NULL);
}

uint16_t rcpdg_query_count(uint8_t origin, uint16_t H, int force_all,
                         uint32_t *visited, uint32_t *active)
{
    return do_query(origin, rcpdg.mode, rcpdg.slot, H, NULL, force_all, visited,
                    active);
}

uint16_t rcpdg_node_mask(const char *name)
{
    int i;
    for (i = 0; i < RCPDG_N_NODES; i++)
        if (strcmp(rcpdg_node_names[i], name) == 0)
            return (uint16_t)(1u << i);
    return 0;
}
