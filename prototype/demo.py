# -*- coding: utf-8 -*-
"""
Guided walkthrough of the RC-PDG analysis on one benchmark.

Runs the paper's running example (the "multirate" benchmark: the
10/20/20 ms sensor-estimator-controller chain from Section II-C,
Table IV row MR) end to end and prints every intermediate artifact:

    baseline candidates -> constraint pruning -> retained edges
    -> one realized execution -> a bounded-horizon impact query

Pure Python, no dependencies. Takes about a second.

    python demo.py

The full zero-miss verification over all nine benchmarks lives in
rcpdg_prototype.py; unit tests live in test_prototype.py.
"""

from rcpdg_prototype import (
    bench_multirate, make_jobs, static_analysis, run_execution,
)


def banner(title):
    print()
    print("=" * 68)
    print(title)
    print("=" * 68)


def fmt(pair):
    w, r, b = pair
    return f"  {w:8s} -> {r:8s} ({b})"


def static_impact(scenario, feasible, origin, t0, horizon):
    """Predicted impact set: earliest-arrival lower bounds over retained
    edges (same fixpoint as query_level_check in rcpdg_prototype.py)."""
    rw_min, ww_min = {}, {}
    for j in make_jobs(scenario):
        t = j["task"]
        if t.read_win:
            a, _ = t.read_win
            rw_min[j["key"]] = j["rel_nom"] + min(t.jitter) + a
        if t.write_win:
            c, _ = t.write_win
            ww_min[j["key"]] = j["rel_nom"] + min(t.jitter) + c
    ein, eout = {}, {origin: t0}
    for _ in range(6):                      # fixpoint (windows are causal)
        changed = False
        for (wk, rk, _buf) in feasible:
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
    return {r for r, a in ein.items() if a <= t0 + horizon}


def realized_impact(events, choices, origin, t0, horizon):
    """Actually contaminated reader jobs within `horizon` in one execution."""
    flat = sorted((t, w, r) for t, es in events.items() for (w, r, b) in es)
    contam, impact = {origin: t0}, {}
    for (t_r, l, r) in flat:
        if l in contam and contam[l] <= t_r:
            impact[r] = min(impact.get(r, 1 << 60), t_r)
            wt = choices[r][1]
            if wt is not None and wt > t_r:
                contam[r] = min(contam.get(r, 1 << 60), wt)
    return {r for r, a in impact.items() if a <= t0 + horizon}


def main():
    sc = bench_multirate()
    base, feasible, _info = static_analysis(sc)
    pruned = base - feasible

    banner("Scenario: multirate (paper Section II-C, Table IV row MR)")
    print("""  Ts (10 ms)  writes sb  during [0,2) ms of each slot
  Te (20 ms)  reads  sb  during [4,7), writes est during [5,7)
  Tc (20 ms)  reads  est during [10,12), enforced age check <= 15 ms
  buffers: sb, est (sampling);  hyperperiod 40 ms""")

    banner(f"Step 1: baseline candidate edges (timing only): {len(base)}")
    for p in sorted(base):
        print(fmt(p))

    banner(f"Step 2: retained after constraint pruning: {len(feasible)}")
    for p in sorted(feasible):
        print(fmt(p))

    banner(f"Step 3: pruned candidates: {len(pruned)}")
    for p in sorted(pruned):
        print(fmt(p))
    print()
    print("  Two of the nine, spelled out:")
    print("  - Ts#1 -> Te#1 (sb): the sample written at [10,12] ms is always")
    print("    overwritten by Ts#2 at [20,22] ms before Te#1 reads at [24,26] ms;")
    print("    the overwrite cannot be avoided, so the edge is provably dead.")
    print("  - Te#-1 -> Tc#0 (est): the estimate is 24-27 ms old at the read;")
    print("    the enforced age check (<= 15 ms) rejects it, so only the")
    print("    rejection path remains, not the payload dependence.")
    assert ("Ts#1", "Te#1", "sb") in pruned, "overwrite pruning missing"
    assert ("Te#-1", "Tc#0", "est") in pruned, "freshness pruning missing"
    assert len(base) == 15 and len(feasible) == 6, "counts drifted?"

    banner("Step 4: one realized execution (nominal time choices)")
    jobs = make_jobs(sc)
    choices = {j["key"]: j["options"][0] for j in jobs}
    events = run_execution(sc, choices)
    for t in sorted(events):
        for e in sorted(events[t]):
            print(f"  t={t:3d} ms  {fmt(e).strip()}")
    print("  (full enumeration of all admissible executions is what")
    print("   rcpdg_prototype.py checks; here we look at just one.)")

    banner("Step 5: bounded-horizon impact query")
    origin = "Ts#0"
    t0 = choices[origin][1]
    print(f"  origin: version written by {origin} at t={t0} ms is corrupted")
    for Hz in (10, 20, 40):
        pred = static_impact(sc, feasible, origin, t0, Hz)
        real = realized_impact(events, choices, origin, t0, Hz)
        ok = "<= predicted" if real <= pred else "!! MISS"
        print(f"  H={Hz:3d} ms: predicted {sorted(pred) or '{}'}")
        print(f"           realized  {sorted(real) or '{}'}   {ok}")
        assert real <= pred, "soundness miss in demo execution"
    print()
    print("  Coverage holds for this execution. The exhaustive check over")
    print("  189,341 executions and 3.3M query configurations:")
    print("  python rcpdg_prototype.py")


if __name__ == "__main__":
    main()
