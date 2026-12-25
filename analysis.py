import json,datetime as dt,html,re,math,statistics,time,urllib.request as u
from pathlib import Path
from engine import yahoo,KST,iso
now=dt.datetime.now(KST)
stamp=now.strftime('%Y-%m-%d %H:%M')
def get(path):
 req=u.Request('https://m.stock.naver.com/api/'+path,headers={'User-Agent':'Mozilla/5.0'})
 return json.load(u.urlopen(req,timeout=15))
def finance():
 f=get('stock/361610/finance/quarter')['financeInfo']
 rows={r['title']:r['columns'] for r in f['rowList']}
 q=[]
 for col in f['trTitleList']:
  if col['isConsensus']!='N':continue
  k=col['key']
  try:a,b=[int(rows[t][k]['value'].replace(',','')) for t in ('매출액','영업이익')]
  except (ValueError,KeyError,TypeError):continue
  if a>0:q.append([k[:4]+'.'+str(int(k[4:])//3)+'Q',a,b])
 q=sorted(q)[-5:]
 if len(q)<2:raise ValueError()
 return dict(quarters=q,financeTime=stamp)
topics=[
 ('합병|흡수|교부|거래정지|상장폐지','합병','교환비율이나 일정이 바뀌면 아래 환산가도 달라집니다. 최신 공시와 대조하세요.'),
 ('수주|공급계약|납품','계약','계약 기간과 연간 공급 규모가 분리막 가동률을 얼마나 높이는지 확인하세요.'),
 ('증자|차입|사채','자금','신주 발행에 따른 지분 희석 또는 이자 비용이 발생하는지 확인하세요.'),
 ('적자|흑자|실적|영업','실적','아래 분기 영업이익과 비교해 일회성 요인과 판매량 효과를 구분하세요.'),
 ('공장|증설|분리막|가동','생산','출하가 늘어야 고정비 부담이 줄어듭니다. 실제 양산 시점과 판매처가 관건입니다.'),
 ('주가|목표가|주식','주가','시장 평가 변화와 실제 손익 변화를 구분해 보세요.')]
def scenario():
 p=sorted((k,r[3]) for k,r in yahoo('096770.KS').items() if k<now.strftime('%Y%m%d') or (k==now.strftime('%Y%m%d') and now.hour*60+now.minute>=940))[-251:]
 if len(p)<251:raise ValueError()
 vol=statistics.stdev(math.log(b[1]/a[1]) for a,b in zip(p,p[1:]))*math.sqrt(250)
 base=p[-1][1]
 scenarios=[]
 for name,z in [('비관',-1),('기준',0),('낙관',1)]:
  price=base*math.exp(z*vol)
  scenarios.append(dict(name=name,price=round(price*ratio),why=f'SK이노베이션 {price:,.0f}원 가정 · 현재 대비 {price/base-1:+.1%}'))
 return dict(scenarios=scenarios,parentDate=iso(p[-1][0]),parent=base,volatility=vol,scenarioTime=stamp)
file=Path('data/view.json')
v=json.loads(file.read_text(encoding='utf-8-sig'))
errors=[]
from merger import check
m=v.get('merger',{})
hold='양사 합병 공시 확인 불가 · 정정 또는 철회 여부 확인 필요'
for attempt in range(3):
 try:
  m=check(get,m,now.date())
  v.update(merger=m,checked=stamp)
  hold=''
  if m['listing']>(now.date()+dt.timedelta(days=365)).isoformat():hold='상장이 12개월 전망 기간 이후로 연기됨'
  break
 except Exception as exc:
  print('::warning::merger',repr(exc))
  time.sleep(2)
ratio=float(m.get('ratio',0))

for fn,key in [(finance,'financeTime'),(scenario,'scenarioTime')]:
 for attempt in range(3):
  try:
   data=fn()
   if fn==finance and key in v and data['quarters'][-1][0]<v['quarters'][-1][0]:raise ValueError()
   v.update(data)
   break
  except Exception as exc:
   print('::warning::',fn.__name__,str(exc))
   if attempt==2:
    if key not in v:raise
    errors.append(fn.__name__)
   else:time.sleep(2)
s=json.loads(Path('data/snapshot.json').read_text(encoding='utf8'))
q=v['quarters']
label,a,b=q[-1]
_,x,y=q[-2]
margin=b/a
delta=margin-y/x
profit='영업이익' if b>=0 else '영업손실'
report=f'{label} 매출 {a:,}억 원(전분기 대비 {a/x-1:+.1%}), {profit} {abs(b):,}억 원. 영업이익률 {margin:.1%}로 전분기 대비 {delta*100:+.1f}%p입니다.'
if len(q)==5 and q[0][0][-2:]==label[-2:]:report+=f' 전년 동기 대비 매출은 {a/q[0][1]-1:+.1%}입니다.'
fair=v['parent']*ratio
gap=fair/s['close']-1
from sources import refresh
refresh(v,get,now,stamp,topics,hold)
warn=any(re.search('철회|취소|무산|비율 변경|연기',n['title']) and n['tag']=='합병' for n in v['news'])
v.update(headline='합병 조건 재확인 필요' if warn else f"합병 가정 시 SKIET 1주 환산가 {fair:,.0f}원",
 summary=f"SK이노베이션 {v['parentDate']} 종가 {v['parent']:,.0f}원 × {ratio:.7f}주. SKIET {s['asof']} 종가 대비 {gap:+.1%}입니다. "+report,
 stance='합병 조건 확인 · '+('수익성 개선' if delta>0 else '수익성 약화' if delta<0 else '수익성 유지'),
 pros=[t for flag,t in [(a>x,'전분기보다 매출 증가'),(b>y,f'영업손익 {b-y:,}억 원 개선'),(gap>0,'교환가치가 최근 종가를 웃돕니다.')] if flag] or ['세 지표에서 개선 신호가 없습니다.'],
 cons=[t for flag,t in [(b<0,'영업적자 지속' if y<0 else '영업적자 전환'),(b<y,f'영업손익 {y-b:,}억 원 악화'),(gap<0,'최근 종가가 교환가치보다 높습니다.')] if flag]+['합병 조건 변경 및 거래정지 기간의 가격 변동 위험'],
 up=[f"SK이노베이션이 {s['close']/(ratio or 1):,.0f}원을 넘으면 환산가가 SKIET 최근 종가를 웃돕니다.",f'다음 분기 영업이익률이 {margin:.1%}를 상회하는지 확인하세요.'],
 down=['합병 철회 또는 비율 변경 시 환산 전제를 다시 확인하세요.',f'다음 분기 매출이 {a:,}억 원을 밑도는지 확인하세요.'],
 events=[],
 method=f"합병 성사 및 비율 유지 가정 · SK이노베이션 최근 250거래일 연환산 변동성 {v['volatility']:.1%}를 12개월 로그수익률에 ±1배 적용했습니다. 배당·세금·단주 정산은 제외합니다. 목표가나 발생 확률이 아닙니다.",
 status=' · '.join([name+' '+v[k] for name,k in [('뉴스','newsTime'),('실적','financeTime'),('시나리오','scenarioTime')]])+' KST'+(' · 이전 자료 유지 '+', '.join(errors) if errors else ''),report=report)
if 'scenario' in errors:hold='모회사 시세 조회 실패'
if m:
 v['events']=[[m['sources'][0][2],'합병비율',f"SKIET 1주당 SK이노베이션 {m['ratio']}주"],[m['start'],'매매거래 정지 예정',m['end']+'까지'],[m['effective'],'합병기일','공시상 일정'],[m['listing'],'신주 상장 예정',m['change']]]
 v['method']=f"합병기일 {m['effective']} · 신주 상장 예정 {m['listing']} · "+v['method']
v['status']='양사 공시 최종 대조 '+v.get('checked','미확인')+' · '+v['status']
if hold:
 v.update(headline=hold,summary=report,scenarios=[],stance='환산 보류',pros=[],cons=[hold],up=[],down=[],events=[],method='합병 환산가와 12개월 시나리오 산출 보류 · '+hold)
# Only add horizons with future targets. Never revise a published forecast.
cutoff=m.get('start') if m and not hold else None
future={h:f for h,f in s['forecast'].items() if cutoff and f['target']<cutoff}
v['stop']=cutoff
ledger=Path('history.json')
records=json.loads(ledger.read_text(encoding='utf8'))
rec=records.get(s['asof'])
if rec and future:
 for h,f in future.items():
  if h not in rec['f'] and f['target']>now.date().isoformat():
   rec['f'][h]=dict(f,added=stamp)
 ledger.write_text(json.dumps(records,ensure_ascii=False,indent=1),encoding='utf8')
v.pop('ai',None)
try:
 from evidence import apply
 apply(v,stamp)
except Exception:
 import traceback
 traceback.print_exc()
 print('::warning::AI unavailable')
file.write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding='utf8')


