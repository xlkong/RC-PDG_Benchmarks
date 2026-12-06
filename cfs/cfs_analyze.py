#!/usr/bin/env python3
"""RC-PDG instance-level analysis on the cFS dependence model.

Simulates the phase-aligned schedule, expands publication instances,
and measures:
  1. precision: active-edge ratio and impacted-set size for
     baseline (static) vs temporal vs temporal+version semantics
     across several analysis horizons;
  2. online query latency (Python-level wall time, labelled as such).

Run on the board: python3 cfs_analyze.py
"""
import json, time, statistics
from math import gcd

import os
HERE = os.path.dirname(os.path.abspath(__file__))
M = json.load(open(os.path.join(HERE, 'model.json')))
edges = M['edges']

def lcm(a, b):
    return a * b // gcd(a, b)

hyper = 1
for s in M['sched']:
    hyper = lcm(hyper, s['period_ms'])

# The send-hk periods (4.0s, 4.2s, ..., 7.6s) are mutually distinct, so
# the exact lcm hyperperiod is astronomically large. Because all jobs are
# phase-aligned at t=0, steady state holds from t=0; we analyse a fixed
# window instead of the full hyperperiod.
WIN = 100000          # analysis window [0, WIN) ms
SIM_END = WIN + 8000  # lookahead for sampling within the max horizon

# ------------------------------------------------ instance expansion
# producer TLM edges: publish one version every period (phase 0)
tlm_edges = [e for e in edges if e['sem'] in ('queue', 'sampling')
             and e['period_ms']]
prods = {}
for e in tlm_edges:
    prods.setdefault((e['src'], e['mid']), e['period_ms'])

pubs = []          # (mid, t_pub, version, src)
for (src, mid), per in sorted(prods.items()):
    v = 0
    t = 0
    while t < SIM_END:
        pubs.append({'mid': mid, 't': t, 'ver': v, 'src': src})
        v += 1
        t += per

# hk wakeup times (hk samples inputs at each HK_SEND_HK tick)
hk_per = None
for e in edges:
    if e['src'] == 'sch_lab' and e['dst'] == 'hk':
        hk_per = e['period_ms']
hk_wake = [t for t in range(0, SIM_END, hk_per)]

# consumption model per edge semantics
#  queue    : consumer reads every version at the same tick it is
#             published (to_lab forwards, ds logs immediately)
#  sampling : hk reads the *latest* version published <= its wakeup
by_mid = {}
for e in tlm_edges:
    by_mid.setdefault(e['mid'], []).append(e)

pub_by_mid = {}
for p in pubs:
    pub_by_mid.setdefault(p['mid'], []).append(p)
for m in pub_by_mid:
    pub_by_mid[m].sort(key=lambda p: p['t'])

def latest_before(mid, t):
    """version of `mid` published at <= t, or None"""
    best = None
    for p in pub_by_mid[mid]:
        if p['t'] <= t:
            best = p
        else:
            break
    return best

def next_hk_wake(t):
    # first hk wakeup strictly after t (intra-tick ordering: hk samples
    # versions published in earlier ticks; no producer period in this
    # config coincides with a wakeup tick except hk itself)
    return ((t // hk_per) + 1) * hk_per

# ------------------------------------------------ impact queries
def query(mid0, t0, H, mode):
    """Impact set for tainted version (mid0@t0) within horizon H.
    mode: 'static' | 'temporal' | 'temporal+version'
    returns (impacted_nodes, active_instance_edges)
    """
    if mode == 'static':
        # plain BFS over the static PDG from the producer of mid0
        start = by_mid[mid0][0]['src'] if by_mid.get(mid0) else None
        seen = {start}
        frontier = [start]
        while frontier:
            nxt = []
            for n in frontier:
                for e in edges:
                    if e['src'] == n and e['dst'] not in seen:
                        seen.add(e['dst'])
                        nxt.append(e['dst'])
            frontier = nxt
        return seen, None

    # temporal modes: forward replay over the event model
    seed = None
    for p in pub_by_mid.get(mid0, []):
        if p['t'] == t0:
            seed = p
            break
    if seed is None:
        return set(), 0
    impacted = set()
    act_edges = 0
    # events: list of (mid, t, ver, node) consumed so far
    work = [seed]
    tend = t0 + H
    while work:
        p = work.pop()
        if p['t'] > tend:
            continue
        for e in by_mid.get(p['mid'], []):
            if e['sem'] == 'queue':
                # consumed at the same tick
                tc = p['t']
                if tc <= tend:
                    impacted.add(e['dst'])
                    act_edges += 1
                    # consumer may publish onwards (hk combined pkt)
                    for f in onward(e['dst'], tc):
                        work.append(f)
            else:  # sampling
                w = next_hk_wake(p['t'])
                if w > tend:
                    continue
                if mode == 'temporal+version':
                    lat = latest_before(p['mid'], w)
                    if lat is not p:
                        continue  # overwritten before sampling
                impacted.add(e['dst'])
                act_edges += 1
                for f in onward(e['dst'], w):
                    work.append(f)
    return impacted, act_edges

def onward(node, t):
    """publications emitted by `node` at time t (hk combined pkt)"""
    out = []
    if node == 'hk':
        for (src, mid), per in prods.items():
            if src == 'hk' and t % per == 0:
                for p in pub_by_mid[mid]:
                    if p['t'] == t:
                        out.append(p)
    return out

# ------------------------------------------------ measurements
taints = ['CFE_ES_HK_TLM_MID', 'CFE_EVS_HK_TLM_MID', 'CFE_TIME_HK_TLM_MID',
          'CFE_SB_HK_TLM_MID', 'CFE_TBL_HK_TLM_MID', 'SAMPLE_APP_HK_TLM_MID',
          'CI_LAB_HK_TLM_MID', 'TO_LAB_HK_TLM_MID', 'CF_HK_TLM_MID',
          'DS_HK_TLM_MID', 'LC_HK_TLM_MID', 'SC_HK_TLM_MID', 'HS_HK_TLM_MID',
          'MM_HK_TLM_MID', 'MD_HK_TLM_MID', 'CS_HK_TLM_MID']
taints = [m for m in taints if m in pub_by_mid]
horizons = [100, 500, 1000, 4000, 8000]

print('lcm_hyperperiod_ms:', hyper)
print('analysis_window_ms:', WIN)
print('instances_per_hyperperiod:',
      sum(1 for p in pubs if p['t'] < WIN))
print('static_edges:', len(edges))

# --- precision across horizons (steady state: queries in 2nd hyper)
rows = []
for H in horizons:
    b_sizes, t_sizes, tv_sizes = [], [], []
    tv_edges, total_edges = 0, 0
    for mid in taints:
        for p in pub_by_mid[mid]:
            if not (0 <= p['t'] < WIN):
                continue
            s_b, _ = query(mid, p['t'], H, 'static')
            s_t, _ = query(mid, p['t'], H, 'temporal')
            s_tv, n_tv = query(mid, p['t'], H, 'temporal+version')
            b_sizes.append(len(s_b))
            t_sizes.append(len(s_t))
            tv_sizes.append(len(s_tv))
            tv_edges += n_tv
    rows.append((H, statistics.mean(b_sizes), statistics.mean(t_sizes),
                 statistics.mean(tv_sizes)))

print('\nhorizon_ms | base | temporal | temporal+version (impacted nodes)')
for H, b, t, tv in rows:
    print('%10d | %5.2f | %8.2f | %15.2f' % (H, b, t, tv))

# --- active-edge ratio inside one hyperperiod
tot, act = 0, 0
for p in pubs:
    if not (0 <= p['t'] < WIN):
        continue
    for e in by_mid[p['mid']]:
        if e['sem'] == 'queue':
            tot += 1; act += 1
        else:
            tot += 1
            w = next_hk_wake(p['t'])
            if latest_before(p['mid'], w) is p and w < SIM_END:
                act += 1
print('\ninstance edges in steady hyperperiod: total=%d active=%d R_E=%.1f%%'
      % (tot, act, 100.0 * (tot - act) / tot))

# --- query latency (Python-level wall time)
lat_t, lat_b = [], []
n_q = 0
for mid in taints:
    for p in pub_by_mid[mid]:
        if not (0 <= p['t'] < WIN):
            continue
        for H in (1000, 8000):
            t1 = time.perf_counter_ns()
            query(mid, p['t'], H, 'temporal+version')
            lat_t.append((time.perf_counter_ns() - t1) / 1e3)
            t1 = time.perf_counter_ns()
            query(mid, p['t'], H, 'static')
            lat_b.append((time.perf_counter_ns() - t1) / 1e3)
            n_q += 1

def pct(x, q):
    xs = sorted(x)
    return xs[min(len(xs) - 1, int(len(xs) * q / 100))]

print('\nqueries: %d (python-level wall time, us)' % n_q)
for name, x in (('baseline static', lat_b), ('temporal+version', lat_t)):
    print('%-18s mean=%.1f p95=%.1f p99=%.1f max=%.1f'
          % (name, statistics.mean(x), pct(x, 95), pct(x, 99), max(x)))

# --- per-context (per-tick) activity and per-query retained edges
import collections
tick_act = collections.Counter()
for p in pubs:
    if not (0 <= p['t'] < WIN):
        continue
    for e in by_mid[p['mid']]:
        if e['sem'] == 'queue':
            tick_act[p['t']] += 1
        else:
            w = next_hk_wake(p['t'])
            if w < SIM_END and latest_before(p['mid'], w) is p:
                tick_act[w] += 1
tick_ms = M.get('tick_ms', 100)
vals = [tick_act.get(t, 0) for t in range(0, WIN, tick_ms)]
per_tick = {'mean': statistics.mean(vals), 'max': max(vals)}
print()
print('per-tick active edges: mean=%.2f max=%d'
      % (per_tick['mean'], per_tick['max']))

per_query = []
for H in horizons:
    et, etv = [], []
    for mid in taints:
        for p in pub_by_mid[mid]:
            if not (0 <= p['t'] < WIN):
                continue
            _, a1 = query(mid, p['t'], H, 'temporal')
            _, a2 = query(mid, p['t'], H, 'temporal+version')
            et.append(a1)
            etv.append(a2)
    mt, mv = statistics.mean(et), statistics.mean(etv)
    per_query.append((H, mt, mv))
    print('H=%5dms temporal=%.2f t+v=%.2f' % (H, mt, mv))

json.dump({'hyperperiod_ms': hyper, 'horizons': rows,
           'per_tick': per_tick, 'per_query_edges': per_query,
           'latency_us': {name: {
               'mean': statistics.mean(x), 'p95': pct(x, 95),
               'p99': pct(x, 99), 'max': max(x)}
               for name, x in (('baseline_static', lat_b),
                               ('temporal+version', lat_t))}},
          open(os.path.join(HERE, 'analyze_result.json'), 'w'))
print('\nwritten analyze_result.json')
