# -*- coding: utf-8 -*-
"""
RC-PDG enumeration-based verification prototype (RQ1 / RQ3).

Scope ("minimal viable version"):
  * fixed periodic tasks, static time-triggered style windows + release jitter
  * shared buffers: sampling / double-buffer / bounded queue semantics
  * two operating modes with explicit switch timeline and optional
    clear-on-switch
  * data versioning via enforced freshness (age) checks
  * bounded-horizon impact = instance-level dependence edges

Method:
  Ground truth  -- enumerate ALL admissible executions (jitter x read/write
                   time choices), record realized instance dependences
                   B^(j) -> A^(i) attributed to the read instant.
  Static side   -- an independent interval-based prover decides, per
                   instance pair, whether the dependence is *proven
                   infeasible* (prune), else retained (feasible/unknown).
  Check         -- for every discrete context t in the hyperperiod:
                       realized(t)  subseteq  active(t)
                   where active(t) = retained pairs whose read window and
                   mode cover t.  Any violation is a soundness MISS.

Discrete time (1 ms ticks); windows are closed integer intervals.
"""

from dataclasses import dataclass, field
from itertools import product
import json
import time

# ---------------------------------------------------------------- model

@dataclass(frozen=True)
class Task:
    name: str
    period: int                 # ms
    offset: int = 0
    jitter: tuple = (0,)        # release jitter options, ms
    read_win: tuple = None      # (a, b) relative to release, or None
    write_win: tuple = None     # (c, d) relative to release, or None
    modes: frozenset = frozenset({"N"})
    reads: tuple = ()           # buffer names
    writes: tuple = ()
    freshness: tuple = ()       # (buffer, tau): enforced age check (ms)

@dataclass(frozen=True)
class Buffer:
    name: str
    semantics: str = "sample"   # sample | double | queue
    depth: int = 1              # queue only
    clear_on_switch: bool = False

@dataclass(frozen=True)
class ModeSwitch:
    t: int
    to_mode: str

@dataclass
class Scenario:
    name: str
    hyperperiod: int
    tasks: list
    buffers: list
    switches: list              # list of ModeSwitch; start mode = "N"
    switch_time_options: tuple = None   # if set, enumerate switch times

# ---------------------------------------------------------------- helpers

def mode_at(switches, t):
    m = "N"
    for s in switches:
        if t >= s.t:
            m = s.to_mode
    return m

def clip_to_modes(win, switches, modes, lo, hi):
    """Clip window [a,b] to intervals where mode(t) in modes, within [lo,hi]."""
    a, b = win
    pts = [t for t in range(max(a, lo), min(b, hi) + 1)
           if mode_at(switches, t) in modes]
    return pts

def clear_times(scenario):
    """Times at which clear_on_switch buffers reset (switch instants)."""
    return [s.t for s in scenario.switches]

# ---------------------------------------------------------------- jobs

def make_jobs(scenario):
    """All jobs with releases in [-Pmax, H). Returns list of dicts."""
    H = scenario.hyperperiod
    pmax = max(t.period for t in scenario.tasks)
    jobs = []
    for task in scenario.tasks:
        k = -(pmax // task.period) - 1
        idx = 0
        while True:
            rel = k * task.period + task.offset
            if rel >= H:
                break
            if rel >= -pmax:
                opts = []
                for j in task.jitter:
                    r_opts, w_opts = [None], [None]
                    if task.read_win:
                        a, b = task.read_win
                        r_opts = list(range(rel + j + a, rel + j + b + 1))
                    if task.write_win:
                        c, d = task.write_win
                        w_opts = list(range(rel + j + c, rel + j + d + 1))
                    for r in r_opts:
                        for w in w_opts:
                            if r is not None and w is not None and not (r < w):
                                continue
                            opts.append((r, w))
                jobs.append({
                    "task": task, "k": k, "key": f"{task.name}#{k}",
                    "rel_nom": rel, "options": opts,
                    "is_writer": bool(task.writes),
                    "is_reader": bool(task.reads),
                })
                idx += 1
            k += 1
    # collapse jobs whose choices cannot affect any in-hyperperiod read
    for job in jobs:
        def relevant(opt):
            r, w = opt
            if r is not None and 0 <= r < H:
                return True
            if w is not None and w < H:
                return True
            return False
        if not any(relevant(o) for o in job["options"]):
            job["options"] = job["options"][:1]
    return jobs

# ---------------------------------------------------------------- ground truth

def run_execution(scenario, choices, switch_times_extra=()):
    """Simulate one execution; return dict t -> set of realized edges.

    choices: dict job_key -> (read_t, write_t)
    Edge: (writer_key, reader_key, buffer)
    """
    H = scenario.hyperperiod
    buffers = {b.name: b for b in scenario.buffers}
    switches = list(scenario.switches)
    # apply enumerated switch times (mode benchmarks)
    if scenario.switch_time_options is not None:
        switches = [ModeSwitch(switch_times_extra[0], s.to_mode)
                    if s.to_mode != "N" else s for s in switches]

    # gather write events per buffer: t -> list of writer keys
    write_events = {}
    job_by_key = {}
    for job in make_jobs(scenario):
        job_by_key[job["key"]] = job
        r_t, w_t = choices[job["key"]]
        if w_t is None:
            continue
        task = job["task"]
        if mode_at(switches, w_t) not in task.modes:
            continue                      # job not active in this mode
        for buf in task.writes:
            write_events.setdefault(buf, []).append((w_t, job["key"]))
    for buf in write_events:
        write_events[buf].sort()

    clears = {c for c in clear_times(scenario)
              if any(b.clear_on_switch for b in scenario.buffers)}

    realized = {}
    queues = {b.name: [] for b in scenario.buffers if b.semantics == "queue"}

    # process readers in time order for queue semantics
    readers = []
    for job in make_jobs(scenario):
        r_t, w_t = choices[job["key"]]
        if r_t is None:
            continue
        task = job["task"]
        if mode_at(switches, r_t) not in task.modes:
            continue
        if 0 <= r_t < H:
            readers.append((r_t, job))
    readers.sort()

    fresh = {t.name: dict(t.freshness) for t in scenario.tasks}
    deq_ptr = {b.name: 0 for b in scenario.buffers if b.semantics == "queue"}

    for r_t, job in readers:
        task = job["task"]
        for buf_name in task.reads:
            buf = buffers[buf_name]
            last_clear = max([c for c in clears if c <= r_t and
                              buf.clear_on_switch], default=None)
            evs = [(w, k) for (w, k) in write_events.get(buf_name, [])
                   if w <= r_t and (last_clear is None or w > last_clear)]
            writers = []
            if buf.semantics in ("sample", "double"):
                strict = [e for e in evs if e[0] < r_t]
                if buf.semantics == "sample":
                    racy = [e for e in evs if e[0] == r_t]
                    if strict:
                        lt = max(w for w, _ in strict)
                        writers = [k for w, k in strict if w == lt]
                    writers += [k for _, k in racy]
                else:
                    if strict:
                        lt = max(w for w, _ in strict)
                        writers = [k for w, k in strict if w == lt]
            elif buf.semantics == "queue":
                # rebuild queue state up to r_t: all writes since last
                # clear, minus values already consumed, capped at depth
                consumed = deq_ptr[buf_name]
                all_w = [(w, k) for (w, k) in write_events.get(buf_name, [])
                         if w <= r_t and (last_clear is None or w > last_clear)]
                q = all_w[consumed:]
                while len(q) > buf.depth:
                    q.pop(0)                # oldest dropped on overflow
                if q:
                    writers = [q[0][1]]
                    deq_ptr[buf_name] += 1
                queues[buf_name] = q
            # freshness (enforced age check)
            if writers and buf_name in fresh.get(task.name, {}):
                tau = fresh[task.name][buf_name]
                kept = []
                for k in writers:
                    w_time = [w for (w, kk) in write_events[buf_name]
                              if kk == k][0]
                    if r_t - w_time <= tau:
                        kept.append(k)
                writers = kept
            for k in writers:
                realized.setdefault(r_t, set()).add((k, job["key"], buf_name))
    return realized

def enumerate_ground_truth(scenario):
    """Union of realized edges per instant t over ALL admissible executions."""
    H = scenario.hyperperiod
    jobs = make_jobs(scenario)
    realized_union = {}
    n_exec = 0
    switch_variants = [()]
    if scenario.switch_time_options is not None:
        switch_variants = [(t,) for t in scenario.switch_time_options]
    for sv in switch_variants:
        option_lists = [j["options"] for j in jobs]
        keys = [j["key"] for j in jobs]
        for combo in product(*option_lists):
            choices = dict(zip(keys, combo))
            res = run_execution(scenario, choices, sv)
            n_exec += 1
            for t, edges in res.items():
                realized_union.setdefault(t, set()).update(edges)
    return realized_union, n_exec

# ---------------------------------------------------------------- static prover

def static_analysis(scenario):
    """Interval-based feasibility proofs for instance pairs.

    Returns:
      base:     set of pairs (wkey, rkey, buf) with wa <= rb (classic analog)
      feasible: subset retained after all four constraint classes
      info:     per-pair windows for context evaluation
    """
    H = scenario.hyperperiod
    buffers = {b.name: b for b in scenario.buffers}
    jobs = make_jobs(scenario)
    clears = clear_times(scenario)
    clear_bufs = {b.name for b in scenario.buffers if b.clear_on_switch}

    # per-job timing windows (absolute, over all jitter options)
    win = {}
    for j in jobs:
        t = j["task"]
        rw = ww = None
        if t.read_win:
            a, b = t.read_win
            js = t.jitter
            rw = (j["rel_nom"] + min(js) + a, j["rel_nom"] + max(js) + b)
        if t.write_win:
            c, d = t.write_win
            js = t.jitter
            ww = (j["rel_nom"] + min(js) + c, j["rel_nom"] + max(js) + d)
        win[j["key"]] = (rw, ww)

    base, feasible, info = set(), set(), {}
    for buf in scenario.buffers:
        writers = [j for j in jobs if buf.name in j["task"].writes]
        readers = [j for j in jobs if buf.name in j["task"].reads]
        for r in readers:
            rw_r = win[r["key"]][0]
            if rw_r is None:
                continue
            r_task = r["task"]
            r_pts_all = clip_to_modes(rw_r, scenario.switches,
                                      r_task.modes, -10**9, 10**9)
            for w in writers:
                ww_w = win[w["key"]][1]
                if ww_w is None:
                    continue
                pair = (w["key"], r["key"], buf.name)
                if ww_w[0] > rw_r[1]:
                    continue                # cannot complete before latest read
                base.add(pair)
                info[pair] = (ww_w, rw_r)
                w_task = w["task"]
                w_pts = clip_to_modes(ww_w, scenario.switches,
                                      w_task.modes, -10**9, 10**9)
                if not w_pts or not r_pts_all:
                    continue                # mode-clipped away
                # freshness: enforced age check allows pruning
                tau = dict(r_task.freshness).get(buf.name)
                ok = False
                for tw in w_pts:
                    for tr in r_pts_all:
                        if buf.semantics in ("sample", "double"):
                            # clean dependence needs tw < tr; sample also
                            # allows race tw == tr (racy read)
                            race = (buf.semantics == "sample" and tw == tr)
                            clean = tw < tr
                            if not (race or clean):
                                continue
                            if buf.name in clear_bufs and any(
                                    tw < c <= tr for c in clears):
                                continue
                            if tau is not None and tr - tw > tau:
                                continue
                            if race:
                                ok = True
                                break
                            # other writers must be able to AVOID the
                            # open interval (tw, tr): a completion at
                            # exactly tr is racy (sample: w->r still
                            # realized) or invisible (double: strict
                            # read), so it never blocks; o blocks only
                            # if ALL its completion points lie strictly
                            # inside (tw, tr)
                            blocked = False
                            for o in writers:
                                if o["key"] == w["key"]:
                                    continue
                                oa, ob = win[o["key"]][1]
                                o_pts = clip_to_modes(
                                    (oa, ob), scenario.switches,
                                    o["task"].modes, -10**9, 10**9)
                                if o_pts and not (min(o_pts) <= tw or
                                                  max(o_pts) >= tr):
                                    blocked = True
                                    break
                            if not blocked:
                                ok = True
                                break
                        elif buf.semantics == "queue":
                            if tw > tr:
                                continue
                            if buf.name in clear_bufs and any(
                                    tw < c <= tr for c in clears):
                                continue
                            if tau is not None and tr - tw > tau:
                                continue
                            # value must survive: fewer than depth writes
                            # MUST complete in (tw, tr]
                            mandatory = 0
                            for o in writers:
                                if o["key"] == w["key"]:
                                    continue
                                oa, ob = win[o["key"]][1]
                                o_pts = clip_to_modes(
                                    (oa, ob), scenario.switches,
                                    o["task"].modes, -10**9, 10**9)
                                if o_pts and min(o_pts) > tw and \
                                        max(o_pts) <= tr:
                                    mandatory += 1
                            if mandatory <= buf.depth - 1:
                                ok = True
                                break
                    if ok:
                        break
                if ok:
                    feasible.add(pair)
    return base, feasible, info

# ---------------------------------------------------------------- verification

def verify(scenario, verbose=True):
    t0 = time.time()
    realized_union, n_exec = enumerate_ground_truth(scenario)
    base, feasible, info = static_analysis(scenario)
    H = scenario.hyperperiod
    task_of = {j["key"]: j["task"] for j in make_jobs(scenario)}
    misses, active_sizes, real_sizes = [], [], []
    s_active_sizes = []
    for t in range(H):
        m = mode_at(scenario.switches, t)
        active = set()
        for pair in feasible:
            (wkey, rkey, buf) = pair
            rw_r = info[pair][1]
            if rw_r[0] <= t <= rw_r[1] and m in task_of[rkey].modes:
                active.add(pair)
        real = realized_union.get(t, set())
        miss = real - active
        if miss:
            misses.append((t, miss))
        active_sizes.append(len(active))
        s_active_sizes.append(len({(task_of[w].name, task_of[r].name, b)
                                   for (w, r, b) in active}))
        if real:
            real_sizes.append(len(real))
    dt = time.time() - t0
    n_ctx = H
    realized_any = set()
    for es in realized_union.values():
        realized_any |= es
    r_e = 1 - len(feasible) / len(base) if base else 0.0
    if realized_any:
        over_approx = len(feasible) / len(realized_any)
    else:
        over_approx = 1.0 if not feasible else float("inf")
    # summary-level (quotient by task pair + buffer): the reviewer's
    # point --- instance-edge reduction does NOT transfer to summary
    # edges, so measure it separately.
    s_base = {(task_of[w].name, task_of[r].name, b)
              for (w, r, b) in base}
    s_feas = {(task_of[w].name, task_of[r].name, b)
              for (w, r, b) in feasible}
    r_e_s = 1 - len(s_feas) / len(s_base) if s_base else 0.0
    result = {
        "scenario": scenario.name,
        "hyperperiod_ms": H,
        "n_executions": n_exec,
        "n_contexts_checked": n_ctx,
        "base_edges": len(base),
        "retained_edges": len(feasible),
        "realized_edges_any_ctx": len(realized_any),
        "R_E": round(r_e, 4),
        "summary_base_edges": len(s_base),
        "summary_retained_edges": len(s_feas),
        "R_E_summary": round(r_e_s, 4),
        "mean_active_instance_edges": round(
            sum(active_sizes) / len(active_sizes), 3),
        "mean_active_summary_edges": round(
            sum(s_active_sizes) / len(s_active_sizes), 3),
        "over_approx": round(over_approx, 3),
        "soundness_misses": sum(len(m) for _, m in misses),
        "miss_detail": [(t, sorted(map(str, s))) for t, s in misses][:5],
        "wall_s": round(dt, 2),
    }
    if verbose:
        print(f"[{scenario.name:22s}] exec={n_exec:7d} ctx={n_ctx:3d} "
              f"base={len(base):3d} kept={len(feasible):3d} "
              f"realized={len(realized_any):3d} "
              f"R_E={r_e:5.1%} R_E^S={r_e_s:5.1%} "
              f"over={over_approx:5.2f}x "
              f"MISSES={result['soundness_misses']} ({dt:4.1f}s)")
        if misses:
            print("   miss detail:", result["miss_detail"])
    return result

# ---------------------------------------------------------------- benchmarks

N_ONLY = frozenset({"N"})

def bench_pc_basic():
    """Sampling producer-consumer, same rate, racy overlapping windows."""
    return Scenario(
        name="pc_basic", hyperperiod=20,
        tasks=[
            Task("Tp", 10, jitter=(-1, 0, 1), write_win=(1, 2),
                 writes=("b",), modes=N_ONLY),
            Task("Tc", 10, jitter=(-1, 0, 1), read_win=(1, 2),
                 reads=("b",), modes=N_ONLY),
        ],
        buffers=[Buffer("b", "sample")],
        switches=[])

def bench_multirate():
    """Running example: 10/20/20 ms chain with enforced freshness (15ms)."""
    return Scenario(
        name="multirate", hyperperiod=40,
        tasks=[
            Task("Ts", 10, jitter=(0,), write_win=(0, 2), writes=("sb",)),
            Task("Te", 20, jitter=(0,), read_win=(4, 6), write_win=(5, 6),
                 reads=("sb",), writes=("est",)),
            Task("Tc", 20, jitter=(0,), read_win=(10, 12), reads=("est",),
                 freshness=(("est", 15),)),
        ],
        buffers=[Buffer("sb", "sample"), Buffer("est", "sample")],
        switches=[])

def bench_sample_race():
    """Producer and consumer with identical single-point windows on a
    sampling buffer: the same-frame edge exists ONLY via the race at
    t_w == t_r, so a correct analysis must retain it for sampling
    semantics. (Double-buffered variant must prune exactly that edge.)"""
    return Scenario(
        name="sample_race", hyperperiod=20,
        tasks=[
            Task("Tp", 10, jitter=(0,), write_win=(2, 2), writes=("b",)),
            Task("Tc", 10, jitter=(0,), read_win=(2, 2), reads=("b",)),
        ],
        buffers=[Buffer("b", "sample")],
        switches=[])

def bench_double_buf():
    """Same timing as sample_race but double-buffered: races excluded."""
    s = bench_sample_race()
    s.name = "double_buf"
    s.buffers = [Buffer("b", "double")]
    return s

def bench_stale_read():
    """Slow consumer (25ms) of fast producer (5ms) reading at frame start,
    before this frame's write: the consumed value is one period stale,
    and with no freshness check that dependence is real and must be kept."""
    return Scenario(
        name="stale_read", hyperperiod=25,
        tasks=[
            Task("Tp", 5, write_win=(1, 2), writes=("b",)),
            Task("Tc", 25, read_win=(0, 1), reads=("b",)),
        ],
        buffers=[Buffer("b", "sample")],
        switches=[])

def bench_freshness_check():
    """Same as stale_read but consumer enforces age <= 2 ms: the stale
    read is rejected in code, so the cross-period edge is provably dead."""
    s = bench_stale_read()
    s.name = "freshness_check"
    s.tasks = [
        Task("Tp", 5, write_win=(1, 2), writes=("b",)),
        Task("Tc", 25, read_win=(0, 1), reads=("b",),
             freshness=(("b", 2),)),
    ]
    return s

def _mode_tasks(clear):
    # N:[0,20) M:[20,40) N:[40,60)
    return [
        Task("Tw", 40, offset=20, write_win=(1, 2), writes=("cfg",),
             modes=frozenset({"M"})),
        Task("Tr", 20, read_win=(1, 2), reads=("cfg",),
             modes=frozenset({"N"})),
    ]

def bench_mode_residual():
    """Cross-mode residual read (no clear): M-mode write persists into the
    following N phase; the cross-mode edge must be retained."""
    return Scenario(
        name="mode_residual", hyperperiod=60,
        tasks=_mode_tasks(False),
        buffers=[Buffer("cfg", "sample", clear_on_switch=False)],
        switches=[ModeSwitch(20, "M"), ModeSwitch(40, "N")])

def bench_mode_clear():
    """Same but buffer cleared on mode switch: cross-mode edge provably
    infeasible and must be pruned (without losing same-mode edges)."""
    return Scenario(
        name="mode_clear", hyperperiod=60,
        tasks=_mode_tasks(True),
        buffers=[Buffer("cfg", "sample", clear_on_switch=True)],
        switches=[ModeSwitch(20, "M"), ModeSwitch(40, "N")])

def bench_queue_backlog():
    """Bounded queue (depth 2, drop-oldest), 5ms producer, 10ms consumer."""
    return Scenario(
        name="queue_backlog", hyperperiod=20,
        tasks=[
            Task("Tp", 5, write_win=(1, 2), writes=("q",)),
            Task("Tc", 10, read_win=(3, 4), reads=("q",)),
        ],
        buffers=[Buffer("q", "queue", depth=2)],
        switches=[])

# ---------------------------------------------------------------- query-level check

def query_level_check(scenario, horizon_fracs=(0.25, 0.5, 1.0),
                      max_execs=200000, verbose=True):
    """Query-level soundness: for every anomaly origin (a writer job whose
    output value is corrupted at its write time) and horizon H, the set of
    reader jobs whose realized contamination arrival is within H must be
    contained in the statically predicted impact set (earliest-arrival
    bounds over retained edges).  This validates that composed path timing
    never *over*-estimates earliest arrival."""
    H = scenario.hyperperiod
    jobs = make_jobs(scenario)
    job_by_key = {j["key"]: j for j in jobs}
    base, feasible, info = static_analysis(scenario)

    # absolute windows per job (over jitter options)
    rw_min, ww_min = {}, {}
    for j in jobs:
        t = j["task"]
        if t.read_win:
            a, b = t.read_win
            rw_min[j["key"]] = j["rel_nom"] + min(t.jitter) + a
        if t.write_win:
            c, d = t.write_win
            ww_min[j["key"]] = j["rel_nom"] + min(t.jitter) + c

    # retained adjacency: writer job -> reader jobs
    out_adj = {}
    for (wk, rk, buf) in feasible:
        out_adj.setdefault(wk, set()).add(rk)

    # static earliest-arrival per origin (contamination of job outputs)
    def earliest_from(origin):
        ein = {}                        # reader job -> earliest input time
        eout = {origin: ww_min[origin]}  # job -> earliest contaminated output
        for _ in range(6):              # fixpoint (windows are causal)
            changed = False
            for (wk, rk, buf) in feasible:
                if wk not in eout:
                    continue
                arr = max(rw_min[rk], eout[wk])
                if arr < ein.get(rk, 1 << 60):
                    ein[rk] = arr
                    changed = True
                    if rk in ww_min:
                        eo = max(ww_min[rk], arr)
                        if eo < eout.get(rk, 1 << 60):
                            eout[rk] = eo
            if not changed:
                break
        return ein

    origins = [j["key"] for j in jobs
               if j["is_writer"] and ww_min.get(j["key"], H) < H
               and ww_min.get(j["key"], -1) >= 0]
    horizons = [max(1, int(H * f)) for f in horizon_fracs]
    static_ein = {o: earliest_from(o) for o in origins}

    n_cfg, misses, total_pred, total_real = 0, 0, 0, 0
    option_lists = [j["options"] for j in jobs]
    keys = [j["key"] for j in jobs]
    n_exec = 0
    for combo in product(*option_lists):
        n_exec += 1
        if n_exec > max_execs:
            break
        choices = dict(zip(keys, combo))
        events = run_execution(scenario, choices)
        flat = sorted((t, w, r) for t, es in events.items() for (w, r, b) in es)
        for o in origins:
            tw_o = choices[o][1]
            if tw_o is None or not (0 <= tw_o < H):
                continue
            # realized contamination flow in this execution
            contam = {o: tw_o}
            impact = {}
            for (t_r, l, r) in flat:
                if l in contam and contam[l] <= t_r:
                    impact[r] = min(impact.get(r, 1 << 60), t_r)
                    wt = choices[r][1]
                    if wt is not None and wt > t_r:
                        contam[r] = min(contam.get(r, 1 << 60), wt)
            ein = static_ein[o]
            for Hz in horizons:
                n_cfg += 1
                pred = {r for r, a in ein.items() if a <= tw_o + Hz}
                real = {r for r, a in impact.items() if a <= tw_o + Hz}
                total_pred += len(pred)
                total_real += len(real)
                miss = real - pred
                if miss:
                    misses += 1
                    if misses <= 5:
                        print(f"   QUERY MISS {scenario.name} origin={o} "
                              f"H={Hz} exec#{n_exec} missed={sorted(miss)}")
    res = {
        "scenario": scenario.name,
        "n_origins": len(origins),
        "horizons_ms": horizons,
        "n_query_configs": n_cfg,
        "query_misses": misses,
        "mean_pred_size": round(total_pred / max(n_cfg, 1), 2),
        "mean_real_size": round(total_real / max(n_cfg, 1), 2),
    }
    if verbose:
        print(f"[query {scenario.name:18s}] origins={len(origins):2d} "
              f"cfg={n_cfg:8d} MISSES={misses} "
              f"pred={res['mean_pred_size']:.2f} real={res['mean_real_size']:.2f}")
    return res

BENCHMARKS = [
    bench_pc_basic, bench_multirate, bench_sample_race, bench_double_buf,
    bench_stale_read, bench_freshness_check, bench_mode_residual,
    bench_mode_clear, bench_queue_backlog,
]

# ---------------------------------------------------------------- runner

def main():
    results = []
    for mk in BENCHMARKS:
        results.append(verify(mk()))
    print()
    qresults = []
    for mk in BENCHMARKS:
        qresults.append(query_level_check(mk()))
    total_ctx = sum(r["n_contexts_checked"] for r in results)
    total_exec = sum(r["n_executions"] for r in results)
    total_miss = sum(r["soundness_misses"] for r in results)
    total_qcfg = sum(q["n_query_configs"] for q in qresults)
    total_qmiss = sum(q["query_misses"] for q in qresults)
    mean_re = sum(r["R_E"] for r in results) / len(results)
    mean_re_s = sum(r["R_E_summary"] for r in results) / len(results)
    mean_ai = sum(r["mean_active_instance_edges"] for r in results) / len(results)
    mean_as = sum(r["mean_active_summary_edges"] for r in results) / len(results)
    over = [r["over_approx"] for r in results
            if r["over_approx"] != float("inf")]
    mean_over = sum(over) / len(over)
    summary = {
        "benchmarks": len(results),
        "total_executions": total_exec,
        "total_contexts_checked": total_ctx,
        "total_soundness_misses": total_miss,
        "mean_R_E": round(mean_re, 4),
        "mean_R_E_summary": round(mean_re_s, 4),
        "mean_active_instance_edges": round(mean_ai, 3),
        "mean_active_summary_edges": round(mean_as, 3),
        "mean_over_approx": round(mean_over, 3),
        "query_configs": total_qcfg,
        "query_misses": total_qmiss,
        "results": results,
        "query_results": qresults,
    }
    with open("results.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)
    print("\n================ SUMMARY ================")
    print(f"benchmarks           : {len(results)}")
    print(f"executions enumerated: {total_exec}")
    print(f"contexts checked     : {total_ctx}")
    print(f"edge-level misses    : {total_miss}   (target: 0)")
    print(f"query configs        : {total_qcfg}")
    print(f"query-level misses   : {total_qmiss}   (target: 0)")
    print(f"mean R_E             : {mean_re:.1%}")
    print(f"mean R_E (summary)   : {mean_re_s:.1%}")
    print(f"mean active edges    : {mean_ai:.2f} inst / {mean_as:.2f} summary")
    print(f"mean over-approx     : {mean_over:.2f}x")
    print("results written to results.json")

if __name__ == "__main__":
    main()
