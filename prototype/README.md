# Enumeration-Based Finite-Model Verification Prototype (RQ1 / RQ3)

This is the enumeration-based prototype from the paper. The idea is
simple: build small task/buffer models whose every execution we can
enumerate, then check that the RC-PDG analysis never prunes a
dependence that actually occurs.

## What's modeled

A minimal viable research version: fixed periodic tasks, shared buffers
(sampling / double-buffered / bounded queue), two operating modes, data
versions with freshness checks, and instance-level impact queries.

- **Ground truth**: enumerate all admissible executions within each
  benchmark's hyperperiod (release jitter × read/write time choices)
  and record, for every discrete context `t`, the instance dependences
  `B^(j) -> A^(i)` that are actually realized.
- **Static side (RC-PDG prover)**: independent interval-feasibility
  proofs. Only instance pairs *proven infeasible* are pruned; everything
  else stays.
- **Check**: for every context `t`, verify `realized(t) ⊆ active(t)` —
  the instantiation of the paper's edge-level invariant (Eq. 1). Any
  violation is a soundness miss.

## Run

```bash
python rcpdg_prototype.py   # prints per-benchmark results and writes results.json
```

Takes about half a minute.

## Demo and tests

```bash
python demo.py             # guided walkthrough of one benchmark, ~1 s
python test_prototype.py   # unit tests, ~30 s
```

`demo.py` walks through the multirate benchmark (the paper's running
example) step by step: baseline candidates, constraint pruning with
two pruned edges spelled out, one realized execution, and a
bounded-horizon impact query. Handy if you want to see what the
analysis does before reading the code.

`test_prototype.py` checks the published per-benchmark pruning counts,
the SR/DB, StR/FrC, and MoR/MoC paired semantics, zero-miss soundness
on all nine benchmarks, and query-level coverage on a few of them.

## Measured results

| Benchmark | Executions | Contexts | Base edges | Kept | Ever realized | R_E | Over-approx | Missed edges |
|---|---|---|---|---|---|---|---|---|
| pc_basic | 7,776 | 20 | 6 | 5 | 4 | 16.7 % | 1.25× | 0 |
| multirate | 177,147 | 40 | 15 | 6 | 4 | 60.0 % | 1.50× | 0 |
| sample_race | 1 | 20 | 6 | 5 | 4 | 16.7 % | 1.25× | 0 |
| double_buf | 1 | 20 | 6 | 2 | 2 | 66.7 % | 1.00× | 0 |
| stale_read | 2,048 | 25 | 7 | 3 | 2 | 57.1 % | 1.50× | 0 |
| freshness_check | 2,048 | 25 | 7 | 2 | 1 | 71.4 % | 2.00× | 0 |
| mode_residual | 32 | 60 | 6 | 1 | 1 | 83.3 % | 1.00× | 0 |
| mode_clear | 32 | 60 | 6 | 0 | 0 | 100.0 % | 1.00× | 0 |
| queue_backlog | 256 | 20 | 9 | 5 | 2 | 44.4 % | 2.50× | 0 |
| **total / mean** | **189,341** | **290** | | | | **57.4 %** | **1.44×** | **0** |

## Query-level verification

Edge-level coverage alone does not imply query-level coverage. So we
also check the impact query directly: for every anomaly origin (a
compromised writer instance) and horizon
`H ∈ {H_hp/4, H_hp/2, H_hp}`, the reader instances actually
contaminated within `H` in every execution consistent with the observed
context must be contained in the statically predicted impact set
(retained edges + earliest-arrival lower-bound propagation).

- Total configurations (origin × horizon × execution): **3,300,018**
- Query-level misses: **0**
- Predicted impact sets average 0.989 nodes vs 0.94 actually affected
  (ratio 1.05×)

In other words, the earliest-arrival estimates are true lower bounds
within the prototype's coverage: the failure mode "actual arrival at
8 ms but analysis claims 12 ms" never shows up.

## What we learned

1. **Soundness at both levels**: zero missed edges and zero missed
   impacts across 290 contexts, 189,341 admissible executions, and
   3.3 M query configurations.
2. **Enumeration caught two real prover bugs** (both fixed and
   re-verified before the reported campaign):
   - Quantifier confusion in the overwrite-avoidance rule: "another
     writer *may* complete in `(t_w, t_r]`" was wrongly treated as
     pruning evidence; pruning is only sound when *all* feasible
     completion points fall inside `(t_w, t_r)` (i.e., the overwrite
     cannot be avoided).
   - Endpoint handling: a simultaneous write/read (`t_w == t_r`) is a
     race (under sampling semantics the old value may still be read) or
     invisible to a strictly later read; it is not an overwrite.
3. **Semantics-sensitive pruning works as expected**: under identical
   timing, the sampling buffer keeps the race edge (kept = 5) while the
   double-buffered variant prunes it (kept = 2); without a freshness
   check the stale edge stays (3) and with an enforced check it is
   pruned (2); without clear-on-switch the cross-mode edge stays (1),
   with clearing it disappears (0).
4. **Where the over-approximation comes from**: the denominator is the
   union of all enumerated executions, so every legal edge is already
   covered. Kept but never-realized edges are genuine abstraction
   over-approximation — per-edge proofs pick witnesses independently
   and lose inter-edge correlations (e.g., two competing writers share
   one jitter choice in the same execution). Queue backlog shows this
   most clearly (2.50×). This redundancy is allowed by conservativeness;
   getting rid of it would take path-level, not edge-level, feasibility
   checks.

## Known limitations

- Discrete 1 ms time granularity; intra-task window semantics of
  "read before write".
- Mode-switch times are fixed (the switch times themselves are not
  enumerated).
- Queue policy is drop-oldest FIFO; other policies require extending
  `Buffer.semantics`.
