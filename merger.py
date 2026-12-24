import re,datetime as dt
from bs4 import BeautifulSoup

def parse(body,code):
    rows=[[re.sub(r'\s+','',c.get_text()) for c in tr.find_all('td',recursive=False)] for tr in BeautifulSoup(body,'html.parser').select('tr')]
    rows=[r for r in rows if r]
    def one(label):
        i,=[i for i,r in enumerate(rows) if r[0]==label]
        return i
    def date(i):
        return dt.datetime.strptime(rows[i][-1],'%Y년%m월%d일').date().isoformat()
    raw=rows[one('4.합병비율')][-1]
    ratio=re.match(r'SK이노베이션\(주\):SK아이이테크놀로지\(주\)=1:(\d+\.\d+)(?![.\d])',raw).group(1)
    effective=date(one('합병기일'))
    listing=date(one('신주의상장예정일'))
    if not 0<float(ratio)<10 or effective>listing:raise ValueError('조건 오류')
    terms=dict(ratio=ratio,effective=effective,listing=listing)
    if code=='361610':
        i=one('매매거래정지예정기간')
        terms.update(start=date(i),end=date(i+1))
        if not terms['start']<=effective<=terms['end']<listing:raise ValueError('일정 오류')
    return terms

def check(get,old,today):
    sources=[]
    for code in ('361610','096770'):
        path='stock/'+code+'/disclosure'
        for page in range(1,6):
            batch=get(path+'?pageSize=100&page='+str(page))
            if not batch:raise ValueError('목록 없음')
            for item in batch:
                title=re.sub(r'\s+','',item['title'])
                if re.search('철회|해제|취소|중단|무산|부결',title) and re.search('합병|결정번복|공시번복',title):
                    raise ValueError('합병 중단 가능성')
                if '회사합병결정' in title and '선물' not in title:break
            else:continue
            break
        else:raise ValueError('공시 누락')
        ident=int(item['disclosureId'])
        d=get(path+'/'+str(ident))['disclosure']
        if d['itemCode']!=code or d['disclosureId']!=ident or d['author']!='KOSCOM':raise ValueError()
        terms=parse(d['contents'],code)
        if not sources:result=terms
        elif any(result[k]!=v for k,v in terms.items()):raise ValueError('양사 불일치')
        sources.append([code,ident,d['datetime'][:10]])
    if old and any(a[2]<b[2] for a,b in zip(sources,old['sources'])):raise ValueError('과거 자료')
    result['sources']=sources
    result['change']=old.get('change','최초 대조') if old else '최초 대조'
    if old:
        diff=[name+' '+old[k]+' → '+result[k] for k,name in [('ratio','비율'),('effective','합병기일'),('listing','상장'),('start','거래정지 시작'),('end','거래정지 종료')] if old[k]!=result[k]]
        if diff:result['change']=str(today)+' 변경 · '+' / '.join(diff)
    return result
