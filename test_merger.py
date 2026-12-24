from merger import check
def fixture(path):
 code=path.split('/')[1]
 if '?' in path:return [dict(title=title,disclosureId=1)]
 rows=[('4.합병비율','SK이노베이션(주):SK아이이테크놀로지(주)=1:'+values[code]),('매매거래정지예정기간','2027년01월28일'),('종료일','2027년02월18일'),('합병기일',day),('신주의상장예정일','2027년02월19일')]
 return dict(disclosure=dict(itemCode=code,author='KOSCOM',datetime='2026-12-24',disclosureId=1,contents=''.join('<tr><td>'+a+'</td><td>'+b+'</td></tr>' for a,b in rows)))
title='회사합병 결정'
day='2027년02월01일'
values=dict.fromkeys(['361610','096770'],'0.12')
old=check(fixture,{},'today')
day='2027년02월03일'
values['361610']='0.13'
def reject():
 try:check(fixture,old,'today')
 except ValueError:return
 raise AssertionError()
reject()
values['096770']='0.13'
m=check(fixture,old,'today')
assert m['ratio']=='0.13' and m['effective']=='2027-02-03' and '0.12' in m['change']
title='회사합병 결정 철회'
reject()
print('OK')
