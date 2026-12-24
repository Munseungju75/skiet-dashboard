from pathlib import Path
import json
def read(k):return json.loads(Path(k+'.json').read_text(encoding='utf8'))
d={k:read('data/'+k) for k in ['snapshot','view','prices','backtest']}
d['ledger']={'items':list(read('history').values())}
s=d['snapshot']
if 'high' not in s:
 r=read('source')['yh'][s['asof'].replace('-','')]
 s.update(high=r[1],low=r[2])
Path('SKIET.html').write_text(Path('template.html').read_text(encoding='utf8').replace('DATA',json.dumps(d,ensure_ascii=False,allow_nan=False).replace('<',r'\u003c'),1),encoding='utf8')

