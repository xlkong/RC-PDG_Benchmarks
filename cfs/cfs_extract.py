#!/usr/bin/env python3
"""Extract an app/message dependence model from the cFS source tree.
Outputs model.json next to this script. Run on the target board.
Set CFS_SRC to the cFS source tree root (default:
/home/xysec/workspace/cfs_runtime_src).
"""
import os, re, json, glob

SRC = os.environ.get(
    'CFS_SRC', '/home/xysec/workspace/cfs_runtime_src')
OUT_DIR = os.path.dirname(os.path.abspath(__file__))
APPS = ['ci_lab', 'to_lab', 'sample_app', 'lc', 'cf', 'ds', 'fm', 'hk',
        'hs', 'mm', 'sc', 'md', 'cs', 'sbn', 'sch_lab']
CORE = {'ES': 'CFE_ES', 'EVS': 'CFE_EVS', 'TIME': 'CFE_TIME',
        'SB': 'CFE_SB', 'TBL': 'CFE_TBL'}
TLM_BASE = 0x0800
CMD_BASE = 0x1800

def read(path):
    txt = open(path, encoding='utf-8', errors='replace').read()
    # join line continuations
    return re.sub(r'\\\n\s*', ' ', txt)

HEADERS = (glob.glob(SRC + '/apps/*/config/*.h') +
           glob.glob(SRC + '/apps/*/fsw/inc/*.h') +
           glob.glob(SRC + '/cfe/modules/*/config/*.h') +
           glob.glob(SRC + '/cfe/modules/*/fsw/inc/*.h') +
           glob.glob(SRC + '/sample_defs/cpu1/*.h') +
           glob.glob(SRC + '/sample_defs/inc/*.h'))

# ---------------------------------------------------------- topicids
topic = {}   # DEFAULT_X_TOPICID -> int, stored under key X
midval = {}  # MIDVAL macro prefix -> (kind, topic prefix)
for path in HEADERS:
    txt = read(path)
    for m in re.finditer(
            r'#define\s+DEFAULT_(\w+_TOPICID)\s+\(?\s*(0x[0-9A-Fa-f]+|\d+)\s*\)?',
            txt):
        topic[m.group(1)] = int(m.group(2), 0)
    # plain literal topicids (e.g. sample_defs/inc/global_sbn_topicids.h)
    for m in re.finditer(
            r'#define\s+(\w+_TOPICID)\s+\(?\s*(0x[0-9A-Fa-f]+|\d+)\s*\)?',
            txt):
        if m.group(1) not in topic and not m.group(1).startswith('DEFAULT_'):
            topic[m.group(1)] = int(m.group(2), 0)
    # e.g. #define CFE_PLATFORM_ES_TLM_MIDVAL(x) \
    #        CFE_PLATFORM_TLM_TOPICID_TO_MIDV(CFE_MISSION_ES_##x##_TOPICID)
    for m in re.finditer(
            r'#define\s+(\w+)_MIDVAL\(x\)\s*CFE_PLATFORM_(CMD|TLM)'
            r'_TOPICID_TO_MIDV\((\w+)_##x##_TOPICID\)', txt):
        midval[m.group(1)] = (m.group(2), m.group(3))

# ---------------------------------------------------------- msgids
mids = {}
for path in HEADERS:
    txt = read(path)
    for m in re.finditer(
            r'#define\s+(\w+_MID)\s+(\w+)_MIDVAL\((\w+)\)',
            txt):
        name, func, suffix = m.groups()
        if func not in midval:
            continue
        kind, tpref = midval[func]
        tname = '%s_%s_TOPICID' % (tpref, suffix)
        if tname not in topic:
            continue
        base = TLM_BASE if kind == 'TLM' else CMD_BASE
        mids[name] = base + topic[tname]
    # direct form: #define TO_LAB_HK_TLM_MID \
    #   CFE_PLATFORM_TLM_TOPICID_TO_MIDV(TO_LAB_MISSION_HK_TLM_TOPICID)
    for m in re.finditer(
            r'#define\s+(\w+_MID)\s*CFE_PLATFORM_(CMD|TLM)'
            r'_TOPICID_TO_MIDV\((\w+_TOPICID)\)', txt):
        name, kind, tname = m.groups()
        if tname in topic:
            base = TLM_BASE if kind == 'TLM' else CMD_BASE
            mids[name] = base + topic[tname]

# sample_defs/cpu1/sbn_msgids.h: (BASE + TOPICID)
sbpath = SRC + '/sample_defs/cpu1/sbn_msgids.h'
if os.path.exists(sbpath):
    for m in re.finditer(r'#define\s+(\w+_MID)\s+\(SAMPLE_CPU1_(CMD|TLM)'
                         r'_MID_BASE\s*\+\s*(\w+_TOPICID)\)', read(sbpath)):
        if m.group(3) in topic:
            base = TLM_BASE if m.group(2) == 'TLM' else CMD_BASE
            mids[m.group(1)] = base + topic[m.group(3)]

# ---------------------------------------------------------- schedule
sched = []
sch = read(SRC + '/sample_defs/tables/sch_lab_table.c')
tick_ms = 100
for m in re.finditer(
        r'CFE_SB_MSGID_WRAP_VALUE\((\w+)\)\s*,\s*(\d+)\s*,\s*(\d+)\}', sch):
    sched.append((m.group(1), int(m.group(2)) * tick_ms, int(m.group(3))))

# ---------------------------------------------------------- subscriptions
subs = {}
for app in APPS:
    s = set()
    for cpath in glob.glob(SRC + '/apps/%s/fsw/src/*.c' % app):
        for m in re.finditer(
                r'CFE_SB_Subscribe(?:Ex)?\s*\(\s*CFE_SB_ValueToMsgId'
                r'\(\s*(\w+)\s*\)', read(cpath)):
            s.add(m.group(1))
    subs[app] = sorted(s)

tl_subs = re.findall(r'CFE_SB_MSGID_WRAP_VALUE\((\w+)\)',
                     read(SRC + '/sample_defs/tables/to_lab_sub.c'))
hk_tbl = read(SRC + '/apps/hk/fsw/tables/hk_cpy_tbl.c')
hk_inputs = [x for x in re.findall(r'CFE_SB_MSGID_WRAP_VALUE\((\w+)\)',
                                   hk_tbl) if 'COMBINED' not in x]
ds_subs = re.findall(r'CFE_SB_MSGID_WRAP_VALUE\((\w+)\)',
                     read(SRC + '/apps/ds/fsw/tables/ds_filter_tbl.c'))

# ---------------------------------------------------------- model
def owner_of(mid):
    for svc, pref in CORE.items():
        if mid.startswith(pref + '_'):
            return svc.lower()
    for app in APPS:
        if mid.startswith(app.upper() + '_'):
            return app
    return None

edges = []
def add(src, dst, mid, period, trig, sem):
    edges.append({'src': src, 'dst': dst, 'mid': mid,
                  'period_ms': period, 'trigger': trig, 'sem': sem})

wakeup = {'CF_WAKE_UP_MID': 'cf', 'SC_WAKEUP_MID': 'sc',
          'CS_BACKGROUND_CYCLE_MID': 'cs'}
for mid, per, cc in sched:
    if mid.endswith('_SEND_HK_MID'):
        tgt = owner_of(mid[:-len('_SEND_HK_MID')] + '_HK_TLM_MID')
        add('sch_lab', tgt or mid, mid, per, 'send_hk', 'cmd')
    elif mid in wakeup:
        add('sch_lab', wakeup[mid], mid, per, 'wakeup', 'cmd')
    elif mid.startswith('SBN_'):
        add('sch_lab', 'sbn', mid, per, 'wakeup_cc%d' % cc, 'cmd')

sendhk_per = {}
for mid, per, cc in sched:
    if mid.endswith('_SEND_HK_MID'):
        tgt = owner_of(mid[:-len('_SEND_HK_MID')] + '_HK_TLM_MID')
        if tgt:
            sendhk_per[tgt] = per

tlm_mids = {m: n for m, n in mids.items()
            if n is not None and n < CMD_BASE}   # tlm base range
for mid in sorted(tlm_mids):
    prod = owner_of(mid)
    if prod is None:
        continue
    per = sendhk_per.get(prod)
    if mid in tl_subs:
        add(prod, 'to_lab', mid, per, 'tlm', 'queue')
    if mid in ds_subs:
        add(prod, 'ds', mid, per, 'tlm', 'queue')
    if mid in hk_inputs:
        add(prod, 'hk', mid, per, 'tlm', 'sampling')

if 'HK_COMBINED_PKT1_MID' in mids or True:
    add('hk', 'to_lab', 'HK_COMBINED_PKT1_MID',
        sendhk_per.get('hk'), 'combined', 'queue')
    if 'HK_COMBINED_PKT1_MID' in ds_subs:
        add('hk', 'ds', 'HK_COMBINED_PKT1_MID',
            sendhk_per.get('hk'), 'combined', 'queue')

nodes = sorted({e['src'] for e in edges} | {e['dst'] for e in edges})
out = {'nodes': nodes, 'edges': edges, 'mids': mids,
       'sched': [{'mid': m, 'period_ms': p, 'cc': cc} for m, p, cc in sched],
       'hk_inputs': hk_inputs, 'ds_subs': ds_subs, 'to_lab_subs': tl_subs,
       'subs': subs, 'tick_ms': tick_ms}
with open(os.path.join(OUT_DIR, 'model.json'), 'w') as f:
    json.dump(out, f, indent=1)
print('nodes:', len(nodes))
print('edges:', len(edges))
print('mids resolved:', len(mids))
missing = [m for m in ['CFE_ES_HK_TLM_MID', 'CFE_EVS_HK_TLM_MID',
                       'CFE_TIME_HK_TLM_MID', 'CFE_SB_HK_TLM_MID',
                       'CFE_TBL_HK_TLM_MID', 'HK_COMBINED_PKT1_MID',
                       'SAMPLE_APP_HK_TLM_MID', 'CI_LAB_HK_TLM_MID',
                       'TO_LAB_HK_TLM_MID', 'SBN_HK_TLM_MID']
           if m not in mids]
print('key mids missing:', missing)
