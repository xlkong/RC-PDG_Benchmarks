/* RC-PDG online query engine (emulated-target on-board component).
 * Drives off the offline-generated tables in tables.h.
 * No dynamic allocation, no solver: bitmap filtering + bounded BFS.
 */
#ifndef RCPDG_ENGINE_H
#define RCPDG_ENGINE_H

#include <stdint.h>
#include "tables.h"

/* engine state */
typedef struct {
    uint8_t  mode;          /* current mode 0..RCPDG_N_MODES-1 */
    uint8_t  slot;          /* current phase slot 0..RCPDG_NSLOTS-1 */
    int      fallback;      /* nonzero: base summary (all edges active) */
    uint32_t crc;           /* config CRC, checked by the watchdog path */
    /* instrumentation */
    uint32_t n_update;
    uint32_t n_query;
    uint32_t n_fallback;
} rcpdg_engine_t;

extern rcpdg_engine_t rcpdg;

void     rcpdg_init(void);
void     rcpdg_ctx_update(uint8_t mode, uint8_t slot);
void     rcpdg_fallback(void);
int      rcpdg_config_crc_ok(void);          /* 1 ok, 0 corrupted */
void     rcpdg_corrupt_config_for_test(void);

/* Bounded-horizon impact query.
 * origin: node id of the compromised writer task.
 * H: horizon in ms (mapped to the smallest covering tier).
 * arrival (may be NULL): filled with earliest-arrival lower bounds (ms,
 * 255 = not impacted).
 * Returns the impacted-node bitmask (bit i = node i). */
uint16_t rcpdg_query(uint8_t origin, uint16_t H, uint8_t *arrival);

/* query as if issued at an arbitrary context (mode, slot) */
uint16_t rcpdg_query_at(uint8_t origin, uint8_t mode, uint8_t slot,
                      uint16_t H, uint8_t *arrival);

/* query with edge-visit counting; force_all=1 = static-PDG baseline.
 * active (may be NULL): popcount of the active-edge mask used. */
uint16_t rcpdg_query_count(uint8_t origin, uint16_t H, int force_all,
                         uint32_t *visited, uint32_t *active);

/* node id lookup by task name index (tables.h order) */
uint16_t rcpdg_node_mask(const char *name);

#endif
