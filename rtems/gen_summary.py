#!/usr/bin/env python3
"""Offline summary generator for the emulated-target RC-PDG experiment.

Encodes the 9-task on-board chain (100 ms hyperperiod, 5 ms phase slots,
3 modes) and emits tables.h with:
  - per-edge context-class bitmaps for three horizon tiers (25/50/100 ms)
    (60 classes = 3 modes x 20 slots, per tier)
  - per-edge earliest-arrival tables (ms from class start to consumption)
  - src/dst node maps

Feasibility per (edge, class, horizon) is decided by window arithmetic
with the modelled release jitter, using the same rules as the
enumeration-based prototype:
  sample semantics : wl <= rh (racy adjacency kept)
  double semantics : strict, simultaneous write invisible
  queue semantics  : backlog bound by depth x period
  freshness check  : rl - wh <= tau (only when enforced in code)
  mode clip        : writer/reader must be active in the class mode
  clear-on-switch  : value written before a mode boundary is gone
An edge is active in class (m, p) under horizon H if a surviving
(writer, reader) instance pair has its read inside [p*SLOT, p*SLOT+H].
Earliest arrival is the min read offset over surviving pairs at HMAX
(a true lower bound by construction).
"""

HP = 100          # hyperperiod, ms
SLOT = 5          # phase slot, ms
NSLOTS = HP // SLOT
MODES = ["NOMINAL", "MANEUVER", "SAFE"]
JIT = 1           # modelled release jitter, ms (+/-)
HMAX = HP         # earliest-arrival tables cover one hyperperiod
HTIERS = [25, 50, 100]   # horizon tiers for bitmaps, ms

# task: period, exec window (offset, end) within period, active modes
TASKS = {
    "T_s": dict(period=10,  win=(0, 2),   modes={0, 1, 2}),
    "T_w": dict(period=10,  win=(1, 2),   modes={0, 1, 2}),
    "T_e": dict(period=20,  win=(4, 7),   modes={0, 1, 2}),
    "T_c": dict(period=20,  win=(10, 13), modes={0, 1, 2}),
    "T_a": dict(period=20,  win=(14, 16), modes={0, 1, 2}),
    "T_t": dict(period=50,  win=(20, 30), modes={0, 1}),      # off in SAFE
    "T_g": dict(period=100, win=(55, 57), modes={0, 1}),      # off in SAFE
    "T_h": dict(period=100, win=(40, 50), modes={0, 1, 2}),
    "T_m": dict(period=100, win=(50, 52), modes={0, 1, 2}),
}

BUFS = {
    "sensor_buf": dict(sem="sample", clear=False),
    "est_buf":    dict(sem="double", clear=True),
    "cmd_buf":    dict(sem="sample", clear=False),
    "target_buf": dict(sem="sample", clear=True),
    "wd_buf":     dict(sem="sample", clear=False),
    "tlm_queue":  dict(sem="queue",  clear=False, depth=4),
}

# edge: id, src, dst, buffer, freshness tau (None = no enforced check)
EDGES = [
    (0,  "T_s", "T_e", "sensor_buf", None),
    (1,  "T_e", "T_c", "est_buf",    15),   # code-enforced age check
    (2,  "T_c", "T_a", "cmd_buf",    None),
    (3,  "T_g", "T_c", "target_buf", None),
    (4,  "T_s", "T_t", "sensor_buf", None),
    (5,  "T_e", "T_t", "est_buf",    None),
    (6,  "T_c", "T_t", "cmd_buf",    None),
    (7,  "T_w", "T_h", "wd_buf",     None),
    (8,  "T_s", "T_c", "sensor_buf", None),  # cross edge (shared buffer)
    (9,  "T_c", "T_t", "tlm_queue",  None),  # queued telemetry copy
]

def jobs(task, lo, hi):
    """All jittered absolute exec windows of task overlapping [lo, hi]."""
    t = TASKS[task]
    p, (a, b) = t["period"], t["win"]
    out = []
    k = 0
    while k * p <= hi + p:
        r = k * p
        out.append((r + a - JIT, r + b + JIT))
        k += 1
    return [w for w in out if w[1] >= lo and w[0] <= hi]

def edge_active(e, mode, slot, H):
    """Earliest arrival (ms from slot start) if edge e is active in class
    (mode, slot) under horizon H, else None."""
    _, src, dst, bufname, tau = e
    b = BUFS[bufname]
    if mode not in TASKS[src]["modes"] or mode not in TASKS[dst]["modes"]:
        return None
    t0 = slot * SLOT
    surv = []
    for (rl, rh) in jobs(dst, t0, t0 + H):
        for (wl, wh) in jobs(src, t0 - HMAX, rh):
            if wh > rh:            # cannot complete before latest read
                continue
            if b["sem"] == "sample":
                if not (wl <= rh):
                    continue
            elif b["sem"] == "double":
                if not (wh <= rl):
                    continue
            else:  # queue: backlog bounded by depth x period
                if not (wl <= rh):
                    continue
                if rh - wl > b.get("depth", 4) * TASKS[src]["period"]:
                    continue
            if tau is not None and rl - wh > tau:
                continue
            if b["clear"] and (wl // HP) != (rl // HP):
                continue
            surv.append((wl, rl))
    if not surv:
        return None
    return max(0, min(rl for _, rl in surv) - t0)

def main():
    ncls = len(MODES) * NSLOTS
    # bitmaps per horizon tier
    bitmaps = []          # [tier][edge] -> uint64
    earliest = []         # [edge][class] -> ms (HMAX look-ahead)
    for H in HTIERS:
        tier = []
        for e in EDGES:
            bm = 0
            for m in range(len(MODES)):
                for s in range(NSLOTS):
                    if edge_active(e, m, s, H) is not None:
                        bm |= 1 << (m * NSLOTS + s)
            tier.append(bm)
        bitmaps.append(tier)
    for e in EDGES:
        ear = []
        for m in range(len(MODES)):
            for s in range(NSLOTS):
                r = edge_active(e, m, s, HMAX)
                ear.append(255 if r is None else min(254, r))
        earliest.append(ear)

    with open("tables.h", "w") as f:
        f.write("/* generated by gen_summary.py -- do not edit */\n")
        f.write("#define RCPDG_N_EDGES %d\n" % len(EDGES))
        f.write("#define RCPDG_N_CLASSES %d\n" % ncls)
        f.write("#define RCPDG_N_MODES %d\n" % len(MODES))
        f.write("#define RCPDG_NSLOTS %d\n" % NSLOTS)
        f.write("#define RCPDG_N_HT %d\n" % len(HTIERS))
        f.write("static const uint16_t rcpdg_htiers[RCPDG_N_HT] = {%s};\n"
                % ",".join(str(h) for h in HTIERS))
        f.write("static const uint64_t rcpdg_edge_bitmap[RCPDG_N_HT][RCPDG_N_EDGES] = {\n")
        for tier in bitmaps:
            f.write("    {" + ",".join("0x%016xULL" % bm for bm in tier) + "},\n")
        f.write("};\n")
        f.write("static const uint8_t rcpdg_edge_earliest[RCPDG_N_EDGES][RCPDG_N_CLASSES] = {\n")
        for ear in earliest:
            f.write("    {" + ",".join(str(v) for v in ear) + "},\n")
        f.write("};\n")
        names = sorted(TASKS)
        idx = {n: i for i, n in enumerate(names)}
        f.write("#define RCPDG_N_NODES %d\n" % len(names))
        f.write("static const char *const rcpdg_node_names[RCPDG_N_NODES] = {")
        f.write(",".join('"%s"' % n for n in names) + "};\n")
        f.write("static const uint8_t rcpdg_edge_src[RCPDG_N_EDGES] = {")
        f.write(",".join(str(idx[e[1]]) for e in EDGES) + "};\n")
        f.write("static const uint8_t rcpdg_edge_dst[RCPDG_N_EDGES] = {")
        f.write(",".join(str(idx[e[2]]) for e in EDGES) + "};\n")

    for ti, H in enumerate(HTIERS):
        total = sum(bin(bm).count("1") for bm in bitmaps[ti])
        print("H=%3dms: mean active bits/edge %.1f of %d (%.0f%% pruned)"
              % (H, total / len(EDGES), ncls,
                 100 * (1 - total / (len(EDGES) * ncls))))

if __name__ == "__main__":
    main()
