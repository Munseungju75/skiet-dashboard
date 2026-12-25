"""Full document inference. Article text stays in runner memory."""
import re,json,urllib.request as u,concurrent.futures,datetime as dt
from pathlib import Path
import numpy as np
from bs4 import BeautifulSoup

# Each assertion requires a lexical fact check and a semantic match.
rules=[
 ('합병 승인','주주총회에서 합병계약 체결 안건을 가결하고 승인했다',r'주주총회|주총',r'합병.{0,40}(?:가결|승인)|가결.{0,25}합병','의결 불확실성이 줄어 교환가치와 주가의 차이가 좁아질 여지가 있습니다. 합병 완료와는 구분합니다.',1),
 ('자금 부담','주식매수청구권 행사로 회사의 현금 지급 부담과 자금 조달 필요가 커진다',r'매수청구',r'부담|자금조달|현금유출|자금부족|계약.{0,20}해제','매수청구 규모가 커지면 자금 부담이 늘고 합병 지연 우려로 할인 폭이 커질 수 있습니다. 실제 청구액 확인이 필요합니다.',-1),
 ('채권자 절차','합병에 이의를 제기할 수 있는 채권자 보호 절차가 남아 있다',r'채권자',r'이의|보호절차','채권자 보호 절차가 끝나기 전에는 일정 지연 위험이 남습니다. 집회 소집만으로 반대가 확정되지는 않습니다.',0),
 ('영업적자','분리막 사업의 영업손실과 적자가 지속되고 있다',r'영업손실|적자',r'분리막|SKIET|아이이테크놀로지','적자가 이어지면 합병 후 모회사 이익에 부담입니다. 다음 분기 손실 축소 여부가 관건입니다.',-1),
 ('경영 효율','회사는 합병으로 비용 절감과 운영 효율 향상을 기대한다',r'합병',r'효율|비용절감|시너지','비용 절감이 실현되면 모회사 수익성에 유리합니다. 회사 기대만으로 상승 요인에 점수를 주지 않습니다.',0),
 ('점유율 하락','분리막 시장에서 점유율이 하락하고 출하량이 감소했다',r'분리막',r'점유율.{0,25}(?:하락|감소|낮아)|출하량.{0,20}감소','시장 성장과 회사 실적은 다를 수 있습니다. 판매량 감소가 이어지면 고정비 부담이 커집니다.',-1),
 ('실적 회복','분리막 사업이 흑자로 전환하거나 영업이익이 개선됐다',r'영업이익|흑자전환',r'흑자전환했다|영업이익이.{0,15}증가했다','수익성 회복이 지속되면 합병 후 현금흐름 개선에 유리합니다.',1)]
def read(doc):
 url=doc['url']
 if not re.fullmatch(r'https://(?:m\.stock\.naver\.com/api/stock/\d+/disclosure/\d+|askinno\.com/archives/\d+|n\.news\.naver\.com/mnews/article/\d+/\d+)',url):raise ValueError('url')
 with u.urlopen(u.Request(url,headers={'User-Agent':'Mozilla/5.0'}),timeout=20) as r:
  raw=r.read()
 if '/api/' in url:
  root=BeautifulSoup(json.loads(raw)['disclosure']['contents'],'html.parser')
 else:
  root=BeautifulSoup(raw,'html.parser').select_one('#dic_area' if 'naver.com' in url else 'article')
 for x in root.select('script,style,aside,nav,iframe'):x.decompose()
 text=' '.join(root.stripped_strings)
 if len(text)<150 or re.search('구독자 전용|로그인 후 이용|유료회원 전용',text):raise ValueError('incomplete')
 return text

def model():
 from tokenizers import Tokenizer
 import onnxruntime as ort
 from huggingface_hub import hf_hub_download
 def download(name):return hf_hub_download('Xenova/multilingual-e5-small',name,revision='761b726dd34fb83930e26aab4e9ac3899aa1fa78')
 tok=Tokenizer.from_file(download('tokenizer.json'))
 tok.no_truncation()
 opt=ort.SessionOptions()
 opt.intra_op_num_threads=3
 net=ort.InferenceSession(download('onnx/model_quantized.onnx'),opt,providers=['CPUExecutionProvider'])
 def split(text,prefix):
  ids=tok.encode(text,add_special_tokens=False).ids
  head=[0]+tok.encode(prefix+': ',add_special_tokens=False).ids
  return [head+ids[i:i+224]+[2] for i in range(0,len(ids),192)]
 def embed(rows):
  out=[]
  for start in range(0,len(rows),12):
   batch=rows[start:start+12]
   ids=np.full((len(batch),max(map(len,batch))),1,np.int64)
   for i,row in enumerate(batch):ids[i,:len(row)]=row
   mask=(ids!=1).astype(np.int64)
   args={'input_ids':ids,'attention_mask':mask,'token_type_ids':np.zeros_like(ids)}
   x=net.run(None,{i.name:args[i.name] for i in net.get_inputs()})[0]
   if x.ndim==3:x=(x*mask[:,:,None]).sum(1)
   out.append(x/np.linalg.norm(x,axis=1,keepdims=True))
  return np.vstack(out)
 queries=embed([split(rule[1],'query')[0] for rule in rules])
 def classify(text):
  rows=split(text,'passage')
  scores=embed(rows)@queries.T
  matched=set()
  for ids,s in zip(rows,scores):
   compact=re.sub(r'\s+','',tok.decode(ids))
   for idx in s.argsort()[-3:]:
    _,_,a,b,*_=rules[idx]
    if s[idx]>=.73 and re.search(a,compact,re.I) and re.search(b,compact):
     if idx==0 and ('부결' in compact or not re.search('가결|합병승인|승인했다|승인됐다',compact)):continue
     matched.add(int(idx))
  return matched
 return classify

def apply(v,stamp):
 docs=[]
 for k,g in enumerate(v['groups']):
  if not g['failed']:
   docs.extend(dict(url=x['url'],name=x['tone']+' · '+x['title'],kind=k,date=x['date']) for x in g['items'])
 for code,ident,date in v.get('merger',{}).get('sources',[]):
  docs.append(dict(url=f'https://m.stock.naver.com/api/stock/{code}/disclosure/{ident}',kind=0,name=code+' 합병 결정',date=date))
 v['ai']=dict(status='AI 실행 실패 · 기본 분석 유지',docs=docs,lines=[])
 classify=model()
 with concurrent.futures.ThreadPoolExecutor(3) as pool:
  tasks=[pool.submit(read,d) for d in docs]
  for d,task in zip(docs,tasks):
   try:text=task.result()
   except Exception as e:
    print('::warning::unavailable',type(e).__name__)
    continue
   d['hits']=sorted(classify(text))
   d['length']=len(text)
   print('read',d['kind'],len(text),d['hits'],flush=True)
 groups={d['kind'] for d in docs if 'hits' in d}
 lines=[];score=0
 for j,(name,_,a,b,impact,weight) in enumerate(rules):
  # Historical exhibits and correction tables are not current event evidence.
  matches=[i for i,d in enumerate(docs,1) if j in d.get('hits',[]) and not d['name'].endswith(' 합병 결정')]
  types={docs[i-1]['kind'] for i in matches}
  if not matches:continue
  primary=0 in types or 1 in types
  confirmed=primary and len(types)>=2
  if j==0:confirmed=confirmed and any(x.get('approved') for x in v.get('documents',[])) and any(x.get('approved') for x in v.get('releases',[]))
  if j in (3,6):confirmed=confirmed and (v['quarters'][-1][2]<0 if j==3 else v['quarters'][-1][2]>0)
  if j==5:confirmed=False
  if j==1:confirmed=confirmed and 0 in types
  val=weight if confirmed else 0
  score+=val
  lines.append(dict(name=name,refs=matches,note=impact,level='복수 출처 대조' if confirmed else '추가 확인 필요',value=val))
 ai=v['ai']
 ai.update(status=f"{stamp} KST · 본문 분석 {sum('hits' in d for d in docs)}/{len(docs)}건",lines=lines)
 if len(groups)<3 or not v['scenarios'] or not any(x['level']=='복수 출처 대조' for x in lines):
  ai['status']+=' · 근거 부족 또는 합병 조건 미확인으로 AI 의견 보류'
  return
 tilt=max(-1,min(1,score))
 label=['하방 위험 우세','중립','상방 요인 우세'][tilt+1]
 v['stance']=label+' · '+v['stance']
 ai['status']+=f' · 영향 점수 {score:+d}'
 for scenario,w in zip(v['scenarios'],[25-5*tilt,50,25+5*tilt]):
  scenario['why']=f"분석 가중치 {w}% · "+scenario['why']
 v['method']+=' AI가 찾은 근거에 규칙으로 점수를 부여합니다. 합계 부호에 따라 비관·기준·낙관 기본 비중 25·50·25%에서 양 끝 비중을 5%p씩 반대로 조정합니다. 검증된 확률이 아니며 가격은 공시와 변동성 기준을 유지합니다.'
