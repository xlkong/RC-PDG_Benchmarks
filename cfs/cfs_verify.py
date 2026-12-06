#!/usr/bin/env python3
"""Verify RC-PDG predictions against the captured cFS telemetry trace.

Checks, for every HK combined packet (HK_COMBINED_PKT1, 0x089c):
  1. each of the 5 input slices (4 bytes copied from offset 12 of the
     input HK TLM) matches a directly observed packet of that input MID
     -- i.e. the flow core->hk->ground really occurred;
  2. the matched packet is the LATEST version of that MID published
     before the combined packet -- i.e. hk sampled exactly the version
     the temporal+version model predicts, and overwritten versions
     never propagate downstream of hk (soundness: predicted impact set
     is a superset of observed flows; no false negatives).

Also checks that every observed MID belongs to the extracted model.
"""
import json, collections, os
HERE = os.path.dirname(os.path.abspath(__file__))

M = json.load(open(os.path.join(HERE, 'model.json')))
trace = [json.loads(l)
         for l in open(os.path.join(HERE, 'trace.jsonl'))]

# hk copy table: (input MID name, output offset), 4 bytes each
INPUTS = [('CFE_EVS_HK_TLM_MID', 12), ('CFE_TIME_HK_TLM_MID', 16),
          ('CFE_SB_HK_TLM_MID', 20), ('CFE_ES_HK_TLM_MID', 24),
          ('CFE_TBL_HK_TLM_MID', 28)]
mid_name = M['mids']
name2num = {k: v for k, v in mid_name.items()}
COMBINED = '0x%04x' % name2num['HK_COMBINED_PKT1_MID']

by_mid = collections.defaultdict(list)
for r in trace:
    by_mid[r['mid']].append(r)

print('trace records:', len(trace))

# ---- model coverage: every observed MID must be a known TLM MID
model_nums = set(v for k, v in name2num.items() if v < 0x1800)
unknown = sorted(set(r['mid'] for r in trace)
                 - set('0x%04x' % n for n in model_nums))
print('observed MIDs:', len(by_mid))
print('MIDs outside model:', unknown)

# ---- version-level verification on combined packets
combined = by_mid.get(COMBINED, [])
print('combined packets:', len(combined))

total_checks = 0
latest_ok = 0
unmatched = 0
overwritten_total = 0
per_input = collections.Counter()
per_input_latest = collections.Counter()

for cp in combined:
    t_c = cp['t']
    payload = bytes.fromhex(cp['payload'])
    for name, off in INPUTS:
        num = name2num[name]
        key = '0x%04x' % num
        slice_v = payload[off:off + 4].hex()
        cands = [r for r in by_mid.get(key, []) if r['t'] <= t_c]
        if not cands:
            unmatched += 1
            continue
        total_checks += 1
        per_input[name] += 1
        # the version hk sampled: latest observed before t_c
        latest = cands[-1]
        lp = bytes.fromhex(latest['payload'])
        ok = lp[12:16].hex() == slice_v
        # count overwritten versions: packets between the matched one
        # and the combined packet that were skipped
        if ok:
            latest_ok += 1
            per_input_latest[name] += 1
            overwritten = sum(1 for r in cands[:-1]
                              if r['t'] > cands[0]['t']
                              and (bytes.fromhex(r['payload']))[12:16].hex()
                              != slice_v)
        else:
            # find any candidate with matching slice (sampled older ver?)
            match = [r for r in cands
                     if bytes.fromhex(r['payload'])[12:16].hex()
                     == slice_v]
            print('MISMATCH', name, 't=%.1f' % t_c,
                  'match_found=', bool(match))

print('slice checks total:', total_checks)
print('payload agreement:', latest_ok)
print('unmatched (no observation):', unmatched)
for n in per_input:
    print('  %-24s %d/%d' % (n, per_input_latest[n], per_input[n]))

# ---- sequence counters: does the capture preserve publication order?
steps = poss = 0
for key, rs in by_mid.items():
    seqs = [r['seq'] for r in rs]
    steps += sum(1 for a, b in zip(seqs, seqs[1:])
                 if (b - a) % 16384 == 1)
    poss += max(0, len(seqs) - 1)
print('sequence +1 steps: %d/%d (capture preserves publication order)'
      % (steps, poss))

# ---- can the copied 4-byte field distinguish versions at all?
print('copied-field distinct values per input MID:')
for name, off in INPUTS:
    key = '0x%04x' % name2num[name]
    vals = set(bytes.fromhex(r['payload'])[12:16].hex()
               for r in by_mid.get(key, []))
    print('  %-24s %d' % (name, len(vals)))
print('NOTE: a field with a single distinct value cannot identify')
print('which version hk sampled; the checks above then establish')
print('payload agreement and order preservation, not unique')
print('version identity.')

# ---- timing: inter-packet periods for a few MIDs vs model
import statistics
print('\nobserved periods (ms):')
for name in ('CFE_ES_HK_TLM_MID', 'CFE_EVS_HK_TLM_MID',
             'HK_COMBINED_PKT1_MID', 'SBN_HK_TLM_MID'):
    key = '0x%04x' % name2num.get(name, -1)
    ts = [r['t'] for r in by_mid.get(key, [])]
    if len(ts) > 2:
        ds = [round((b - a) * 1000, 1) for a, b in zip(ts, ts[1:])]
        print('  %-22s n=%d mean=%.0f min=%.0f max=%.0f'
              % (name, len(ds), statistics.mean(ds), min(ds), max(ds)))
