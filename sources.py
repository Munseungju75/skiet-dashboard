import datetime as dt,html,re,urllib.request,xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from bs4 import BeautifulSoup

MEDIA=dict(x.split(':') for x in '001:연합뉴스 003:뉴시스 421:뉴스1 015:한국경제 009:매일경제 011:서울경제 366:조선비즈 277:아시아경제 018:이데일리 008:머니투데이 028:한겨레 032:경향신문 023:조선일보 025:중앙일보 020:동아일보 374:SBS_Biz 056:KBS 214:MBC 055:SBS 030:전자신문 092:지디넷코리아 014:파이낸셜뉴스 016:헤럴드경제 422:연합뉴스TV'.split())
MEDIA['374']='SBS Biz'
company=re.compile('SKIET|SK아이이테크놀로지|에스케이아이이테크놀로지',re.I)
def clean(s):
 return ' '.join(BeautifulSoup(html.unescape(s or ''),'html.parser').stripped_strings)
def item(date,title,note,url,tone):
 return dict(date=date,title=title,note=note,url=url,tone=tone)
def press(get,now,topics):
 out=[]; used=set()
 for group in get('news/stock/361610?pageSize=50&page=1'):
  for i in group['items']:
   oid=i['officeId']
   if oid not in MEDIA or MEDIA[oid]!=i['officeName'] or oid in used:continue
   link=i['mobileNewsUrl']
   if not re.fullmatch('https://n[.]news[.]naver[.]com/mnews/article/'+oid+r'/[0-9]+',link):continue
   title=clean(i.get('titleFull') or i['title'])
   text=title+' '+clean(i.get('body'))
   if not company.search(title) or re.search('찌라시|짜라시|지라시|출처 불명|추측성|익명 제보|지라시|루머|소문|카더라|풍문|미확인|증권가 설|광고|협찬|기고|사설|칼럼|종목추천|[가-힣]설[ …,?]',text):continue
   day=dt.datetime.strptime(i['datetime'][:8],'%Y%m%d').date()
   if not 0<=(now.date()-day).days<=30:continue
   tag,note=next(((tag,note) for rx,tag,note in [
    ('매수청구|주식매수','주주 권리','청구 규모와 실제 지급액은 다릅니다. 최종 집계와 지급 재원을 확인하세요.'),
    ('흑자|적자|수익성','수익성','합병 효과는 분리막 가동률과 다음 분기 영업손익으로 검증해야 합니다.'),
    ('중복상장|소액주주','주주 가치','과거 주가 하락과 현재 교환가치의 차이는 구분해서 보세요.'),
    ('점유율|시장조사','경쟁','시장 성장률과 회사 출하량이 같은 방향인지 확인하세요.'),
    ('승인|가결','의결','의결과 합병 완료는 별개입니다. 채권자 절차와 후속 공시를 확인하세요.'),
    *topics] if re.search(rx,text)),('기업','보도만으로 재무 영향을 확정할 수 없습니다.'))
   if any(x['tag']==tag for x in out):continue
   out.append(dict(item(str(day),title,note,link,MEDIA[oid]),tag=tag))
   used.add(oid)
   break
 return out[:6]

def official(now):
 url='https://askinno.com/?s=SKIET&feed=rss2'
 with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'Mozilla/5.0'}),timeout=15) as response:
  feed=ET.fromstring(response.read())
 if not feed.findall('.//item'):raise ValueError('empty newsroom')
 out=[]
 for entry in feed.findall('.//item'):
  title=clean(entry.findtext('title'))
  link=entry.findtext('link').split('?')[0]
  if not re.fullmatch('https://askinno.com/archives/[0-9]+',link) or not company.search(title) or '보도자료' not in [c.text for c in entry.findall('category')]:continue
  day=parsedate_to_datetime(entry.findtext('pubDate')).astimezone(now.tzinfo).date()
  if not 0<=(now.date()-day).days<=90:continue
  body=clean(entry.findtext('description'))
  approved=bool(re.search('합병 승인|합병안 가결',body))
  note='회사는 합병 승인을 발표했습니다. 운영 효율 개선은 향후 실적으로 확인할 사항입니다.' if approved and '효율' in body else '회사 측 발표입니다. 향후 계획과 실제 이행 결과를 구분해 확인하세요.'
  match=re.search(r'(내년|올해|20\d\d년)\s*(\d+)월\s*(\d+)일\s*합병 예정',body)
  date=''
  if match:
   year,month,d=match.groups()
   date=str(dt.date(int(year[:4]) if year.startswith('20') else day.year+int(year=='내년'),int(month),int(d)))
   note+=' 발표 당시 예정일 '+date+'.'
  out.append(dict(item(str(day),title,note,link,'ASK Inno'),approved=approved,effective=date))
 return out[:3]

def filings(get,now):
 base='stock/361610/disclosure'
 rows=get(base+'?pageSize=50&page=1')
 if not rows:raise ValueError('no filings')
 out=[];seen=set()
 for row in rows:
  day=row['datetime'][:10]
  if not 0<=(now.date()-dt.date.fromisoformat(day)).days<=60:continue
  title=row['title'].split('주식회사 ')[-1]
  tag=next((x for x in ['단기차입','사채권자집회','주주총회 결과','유상증자','공급계약','영업실적','영업정지','주식매수청구','소송','채무보증','투자판단','합병종료','합병계약','거래정지','상장폐지','유형자산','신규시설'] if x in title),None)
  if not tag or tag in seen or '선물' in title:continue
  ident=int(row['disclosureId'])
  path=base+'/'+str(ident)
  d=get(path)['disclosure']
  if d['itemCode']!='361610' or d['author']!='KOSCOM' or d['disclosureId']!=ident:raise ValueError()
  table=['|'.join(tr.stripped_strings) for tr in BeautifulSoup(d['contents'],'html.parser').select('tr')]
  note='공시 제목으로 분류했습니다. 세부 조건과 정정 내용은 원문을 확인하세요.'
  approved=False
  for line in table:
   if tag=='단기차입' and '단기차입내역' in line:
    m=re.search(r'차입금액\(원\)\|([\d,]+)',line)
    if m:note=f"차입 결정액 {int(m[1].replace(',',''))/1e8:,.2f}억 원. 실제 인출액이나 합병 관련 지출로 단정할 수 없습니다."
   if tag=='사채권자집회' and '합병에 대한 이의' in line:
    date=next((r.split('|')[1] for r in table if '집회일시' in r and '|' in r),'')
    note=date+' · 합병 이의를 안건으로 집회를 소집했습니다. 이의 제기 여부는 의결 결과를 확인해야 합니다.'
   if tag=='주주총회 결과' and '합병계약' in line and '|가결|' in line:
    approved=True
    note='합병계약 승인안 가결. 채권자 보호 절차 및 합병 완료 여부는 별도 확인이 필요합니다.'
  out.append(dict(item(day,title,note,'https://m.stock.naver.com/api/'+path,'코스콤'),approved=approved))
  seen.add(tag)
  if len(out)==6:break
 return out

def refresh(v,get,now,stamp,topics,hold):
 groups=[]; failed=[]
 for key,name,fn in [('documents','공시',lambda:filings(get,now)),('releases','회사 발표',lambda:official(now)),('media','언론 보도',lambda:press(get,now,topics))]:
  try:
   v[key]=fn()
   v[key+'Time']=stamp
  except Exception as exc:
   print('::warning::',key,repr(exc))
   failed.append(key)
  groups.append(dict(name=name,items=v.get(key,[]),time=v.get(key+'Time','미확인'),failed=key in failed))
 v['groups']=groups
 v['news']=v.get('media',[])
 v['newsTime']=v.get('mediaTime','조회 실패')
 lines=[]
 if not hold:lines.append('양사 합병 결정 공시의 비율과 일정이 일치합니다.')
 else:lines.append(hold)
 if not {'documents','releases'}.intersection(failed):
  if any(x['approved'] for x in v['documents']) and any(x['approved'] for x in v['releases']):lines.append('SKIET 주총 결과와 회사 발표 모두 합병안 승인을 확인합니다. 합병 완료를 뜻하지 않습니다.')
  date=next((x['effective'] for x in v['releases'] if x['effective']),None)
  if date and not hold:lines.append('회사 발표와 공시의 합병기일이 '+('일치합니다.' if date==v['merger']['effective'] else '다릅니다. 공시 기준으로 표시합니다.'))
 if 'documents' not in failed:
  lines.extend(x['note'] for x in v['documents'] if x['note'].startswith('차입 결정액') or '이의를 안건' in x['note'])
 if failed:lines.append('조회 실패한 출처는 비교에서 제외했습니다.')
 v['cross']=' '.join(lines)

