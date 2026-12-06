# cFS Case Study (NASA Core Flight System, native aarch64)

This is the cFS case study from the paper (RQ1, RQ2, RQ3): we pull a
dependence model out of a real flight-software framework's
configuration, run the RC-PDG analysis on it, and then check the model
against the live telemetry of the running system.

## What's here

Scripts (pure Python 3, no third-party dependencies):

- `cfs_extract.py` — extracts the dependence model from the cFS mission
  configuration: message-ID macro chains (`MIDVAL` → `TOPICID` →
  `DEFAULT_*` values), the `sch_lab` schedule table (21 entries on a
  100 ms tick), the `to_lab` subscription table, the `hk` copy table,
  and the `ds` filter table. Emits `model.json`: 20 nodes, 78 edges,
  96 message IDs resolved. No source-code analysis is involved. Set
  `CFS_SRC` to your cFS source tree root (default
  `/home/xysec/workspace/cfs_runtime_src`).
- `cfs_analyze.py` — the offline RC-PDG analysis on the extracted
  model. It simulates the phase-aligned schedule over a 100 s window
  (668 publication instances; the exact LCM hyperperiod of the pairwise
  distinct send-hk periods exceeds 2.7×10^14 ms) and reports precision
  across horizons 100 ms–8 s (RQ1) plus Python-level query latency for
  temporal+version vs static-baseline traversal (RQ2). Writes
  `analyze_result.json`.
- `cfs_capture.py` — boots `core-cpu1` and captures the `to_lab` UDP
  telemetry stream (port 2234) for ~100 s. After boot it injects CCSDS
  commands through `ci_lab`'s uplink (UDP 1234): `TO_LAB` EnableOutput
  (MID 0x1880, fc 6, dest 127.0.0.1), AddPkt for `HK_COMBINED_PKT1_MID`
  (0x089c), and every 8.3 s an `HK_SEND_COMBINED_PKT` command (0x189c)
  so hk's combined packet becomes observable. Writes `trace.jsonl` and
  `send_times.json`. Set `CFS_RUN_DIR` to your cFS run directory
  (default `.../build-native_std/exe/cpu1`). The script sends SIGINT to
  `core-cpu1` when finished.
- `cfs_verify.py` — checks the live trace against the model (RQ3):
  every observed MID must be inside the model; each 4-byte slice copied
  into the combined packets must equal the corresponding field seen on
  the wire; per-stream CCSDS sequence counters must increase by one in
  capture order (order preservation). It also reports how many distinct
  values the copied field takes per input stream: in this configuration
  the copied bytes are constant across versions, so the slice checks
  establish payload agreement and order preservation, not unique
  version identity.
- `cfs_dump_model.py` — helper that pretty-prints `model.json`
  (edges and MID map) for inspection.

Data files (outputs of the reported campaign):

- `model.json` — the extracted dependence model.
- `analyze_result.json` — precision/latency results of the offline
  analysis.
- `trace.jsonl` — the captured 102 s telemetry stream (364 packets,
  21 message IDs), one JSON record per CCSDS packet with timestamp,
  MID, sequence counter, and payload hex.
- `send_times.json` — injection times of the SEND_COMBINED_PKT
  commands.
- `cfs_console.log` — cFS console output of the captured run.
- `cfs_runtime_src.tar.bz2` — the cFS source tree we extracted from and
  ran (NASA cFS "Draco" release with the sample mission definitions),
  *excluding* build artifacts. It is NASA code under the Apache
  License 2.0; see the `LICENSE` file inside the archive. We include it
  so the extraction inputs are reproducible.

## Prerequisites

- A Linux host (we tested on aarch64 openEuler) with Python 3.
- A built cFS: unpack `cfs_runtime_src.tar.bz2`, then

  ```bash
  cd cfs_runtime_src
  make native_std.prep
  make native_std.install -j"$(nproc)"
  ```

  Stick to the `native_std` configuration — the bare `make prep` /
  `make install` targets try to build configurations that this trimmed
  tree does not support. Don't reconfigure or reinstall while a
  `core-cpu1` instance from this build is running. When the build
  finishes you should have an executable
  `build-native_std/exe/cpu1/core-cpu1` plus `cf/cfe_es_startup.scr`
  and `ci_lab.so` / `to_lab.so`.

## How to run

```bash
python3 cfs_extract.py    # builds model.json (offline, no cFS needed)
python3 cfs_analyze.py    # offline precision + latency (RQ1, RQ2)
python3 cfs_capture.py    # boots core-cpu1, captures ~100 s trace
python3 cfs_verify.py     # live-stream verification (RQ3)
```

Expected verification output (the reported campaign):

```
trace records: 364
observed MIDs: 21
MIDs outside model: []
combined packets: 12
slice checks total: 57
payload agreement: 57
sequence +1 steps: 343/343
copied-field distinct values per input MID: 1 (constant)
```

So the slice checks establish payload agreement and publication-order
preservation, not unique version identity. The model also predicts that
49 of the 106 published versions (46 %) at hk's five sampling inputs
are stale by copy time and skipped; that number is a model prediction
consistent with the capture, not an independently observed propagation
outcome.

## Things to keep in mind

- The case study covers a single mission configuration, largely
  framework-generated applications, and a ground-lab environment; the
  downlink is exposed through injected commands as described above.
- Query latencies from `cfs_analyze.py` are Python-level wall times of
  the offline analyzer; they are not comparable to the compiled RTEMS
  engine numbers, and they are not timing guarantees.
- The trace checks cover realized executions during the capture window;
  they complement, and do not replace, the exhaustive finite-model
  checks of the enumeration-based study.
- `cfs_runtime_src.tar.bz2` is third-party NASA code (Apache-2.0); the
  artifact `LICENSE` at the repository root applies only to our own
  scripts and data.
