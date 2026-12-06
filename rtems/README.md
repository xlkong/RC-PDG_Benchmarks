# Emulated-Target Experiments (RTEMS 6 / QEMU LEON3)

This is the emulated-target experiment from the paper (RQ2): a
nine-task workload running on RTEMS 6 under QEMU, with the RC-PDG
online query engine plugged in and measured.

## What's here

- `app.c` — the nine-task workload on a 100 ms hyperperiod: sensor
  `T_s` and watchdog `T_w` at 10 ms; estimation `T_e`, control `T_c`,
  and actuator `T_a` at 20 ms; telemetry `T_t` at 50 ms; guidance
  `T_g`, health `T_h`, and mode manager `T_m` at 100 ms. Tasks talk
  through versioned sampling buffers, a double-buffered estimate, and a
  bounded telemetry queue. The same file also contains the instrumented
  trace checker, fault injection, and the measurement harness. The
  100 s script goes through: nominal (0–20 s), in-model ±1 ms release
  jitter (20–40 s), mode-switch storm (40–60 s), configuration-CRC
  corruption injected at 60 s with resynchronization at 70 s, and
  out-of-model ±10 ms jitter (80–100 s).
- `engine.c` / `engine.h` — the online query engine: context updates,
  bitmap filtering, conservative traversal with earliest-arrival lower
  bounds, and fallback to the base summary. No dynamic allocation.
- `gen_summary.py` — the offline summary generator; writes `tables.h`
  (context-activity bitmaps and conservative arrival lower bounds,
  ≈ 3 KB).
- `tables.h` — generated summary tables. Don't edit by hand; regenerate
  with `gen_summary.py`.
- `run5.log` — the measurement log of the reported campaign
  (19,803 queries), backing Table II and Figure 3c of the paper.
- `gen.log` — output of the summary-generation step.

## Toolchain (what we tested with)

- RTEMS 6 source-builder toolchain for SPARC: binutils 2.43,
  GCC 13.3.0, newlib, GDB 17.2
- RTEMS 6 kernel configured for the `leon3` BSP
- QEMU `sparc-softmmu`, machine `leon3_generic`

Point `RTEMS_PREFIX` at your toolchain prefix (default
`$(HOME)/rtems-tools`) and `QEMU` at your `qemu-system-sparc` binary if
it is not on your `PATH`.

## Build and run

```bash
make          # builds app.exe
make run      # runs app.exe in QEMU (leon3_generic, nographic)
```

The experiment runs for 100 guest seconds and prints `STAT` lines with
query and context-update latencies (min/mean/max/P95/P99), visited
edges per query (RC-PDG vs the static-PDG baseline), engine CPU share,
fallback events, and verification misses. Along the way, the
instrumented checker verifies that every realized buffer flow would
have been retained by a query anchored at the corresponding write's
recorded production-time context, using a horizon constructed to cover
the observed read; flows beyond that horizon are not counted as misses.

## Model–execution alignment

During bring-up, integration testing caught two mismatches between this
workload and the modeled timing semantics: buffer accesses fired at task
release instead of inside the modeled execution windows, and release
phases drifted off the schedule grid over time. Both were fixed on the
workload side, not in the model — `periodic_task` in `app.c` now waits
until the modeled window start (`rel + wa`) before touching buffers,
and releases are recomputed on the absolute hyperperiod grid so
overshoot never shifts the grid. The reported campaign (`run5.log`)
was measured after these fixes.

## Things to keep in mind

- The workload is synthetic — we wrote it for this study.
- Timings come from QEMU-emulated execution; they are not hardware
  timing guarantees or WCET bounds, and observed maxima are not
  worst-case bounds.
- The instrumented checker sees all workload reads, writes, and data
  versions; a deployed monitor with weaker observability may not detect
  every assumption violation.
