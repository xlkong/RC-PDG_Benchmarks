import json, os
m = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'model.json')))
for e in m['edges']:
    print(e['src'], '->', e['dst'], e['mid'], e['period_ms'], e['sem'])
print()
print('MIDS:')
for k, v in sorted(m['mids'].items(), key=lambda kv: kv[1]):
    print(hex(v), k)
