"""Trusted upstream input (one synthetic JSON event on stdin)."""
import json,sys
from db import initialize,read_state,write_state,Conflict
from cases import migrate,receive,ingest_appeal
initialize()
e=json.load(sys.stdin)
for _ in range(5):
    s=read_state();d=s['state'];migrate(d)
    if d['meta'].get('dataType')!='synthetic':raise ValueError('Только синтетические данные')
    if e.get('type')=='reply':
        c=receive(d,e,'Входящий источник')
        result={'caseId':c,'status':'linked' if c else 'review'}
    elif e.get('type')=='appeal':result={'caseId':ingest_appeal(d,e),'status':'created'}
    else:raise ValueError('Поддерживаются type=reply и type=appeal; результаты осмотра подписываются инспектором в кабинете')
    try:write_state(d,s['revision']);print(json.dumps(result,ensure_ascii=False));break
    except Conflict:continue
else:raise SystemExit('Конфликт записи. Повторите команду.')
