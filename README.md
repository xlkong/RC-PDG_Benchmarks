# RC-PDG Artifact

Code and data for the paper

> **RC-PDG: Bounded-Horizon Impact Analysis for On-Board Satellite Software** (SpaceSec 2027)

Everything behind the numbers in the evaluation section lives here.

## What's inside

- `prototype/` — the enumeration-based verification prototype (pure
  Python, no dependencies). It defines the nine synthetic
  micro-benchmarks from Table IV, enumerates every admissible execution
  of each finite model, and checks the paper's edge-level invariant and
  query-level obligation. This backs the 57.4 % mean instance-edge
  reduction, the 11.1 % summary-edge reduction, and the zero-miss
  results over 189,341 executions and 3.3 M query configurations
  (RQ1, RQ3).
- `rtems/` — the emulated-target experiments on RTEMS 6 / QEMU LEON3:
  the nine-task workload (`app.c`), the online query engine (`engine.c`,
  `engine.h`), the offline summary generator (`gen_summary.py`), the
  generated tables (`tables.h`), and the measurement log (`run5.log`)
  behind Table II and Figure 3c (RQ2).
- `cfs/` — the cFS case study on a running NASA Core Flight System
  instance (native aarch64): the model extractor (`cfs_extract.py`),
  the offline analyzer (`cfs_analyze.py`), the capture/verify pair
  (`cfs_capture.py`, `cfs_verify.py`), the extracted model
  (`model.json`), the captured 102 s telemetry trace (`trace.jsonl`),
  and the cFS source tree we extracted from
  (`cfs_runtime_src.tar.bz2`, NASA Apache-2.0 code) (RQ1, RQ2, RQ3).
- `make_figs.py` — regenerates Figures 1 and 3 of the paper from this
  data.

## Quick start (enumeration-based study)

```bash
cd prototype
python rcpdg_prototype.py
```

You should see per-benchmark result lines, then a summary like this:

```
executions enumerated: 189341
contexts checked     : 290
edge-level misses    : 0
query configs        : 3300018
query-level misses   : 0
mean R_E             : 57.4%
```

Full results are written to `prototype/results.json`. The whole run
takes about half a minute. `prototype/demo.py` walks through one
benchmark step by step, and `prototype/test_prototype.py` runs the
unit tests (pruning counts, paired semantics, zero-miss checks).

For the RTEMS/QEMU experiments you will need an RTEMS 6 SPARC/LEON3
toolchain and QEMU — `rtems/README.md` has the details.

## Quick start (cFS case study)

```bash
cd cfs
python3 cfs_extract.py    # offline model extraction
python3 cfs_analyze.py    # offline precision + latency
python3 cfs_capture.py    # live run + 102 s trace capture
python3 cfs_verify.py     # live-stream verification
```

The capture step needs a built cFS on the target host; `cfs/README.md`
walks through the build and shows the expected output.

## Things to keep in mind

- The benchmarks and the RTEMS workload are synthetic — we built them
  for this study, they are not drawn from a public suite. The checks
  support the paper's claims for the enumerated finite models and the
  measured executions only; they do not prove correctness for arbitrary
  programs, timing semantics, or horizons.
- Timing results come from QEMU-emulated execution and are not hardware
  timing guarantees or WCET bounds. Query latencies in the cFS case
  study are Python-level wall times of the offline analyzer.
- Observed maxima are not worst-case bounds.
- The instrumented checker in the RTEMS workload sees all workload
  reads, writes, and data versions; a deployed monitor with weaker
  observability may not detect every assumption violation.
- The cFS study covers a single mission configuration, largely
  framework-generated applications, and a ground-lab setup with the
  downlink exposed through injected commands. In this configuration the
  copied housekeeping bytes are constant across versions, so the
  live-trace checks establish payload agreement and publication order,
  not unique version identity.
- `cfs/cfs_runtime_src.tar.bz2` is NASA's code under the Apache
  License 2.0; the repository `LICENSE` applies only to our own scripts
  and data.

## License

See `LICENSE`.
