"""Optional synthetic exercise: add one past visit to practice signed reports.
Does not invent an actual finding or result. No production data supported.
"""
import argparse,datetime as dt
from db import initialize,read_state,write_state,today,workday
from cases import migrate,ingest_appeal,lookup,primary,set_stage,log,uid,by
p=argparse.ArgumentParser();p.add_argument('--yes',action='store_true');a=p.parse_args()
if not a.yes:p.error('Specify --yes to add a synthetic exercise case')
initialize();s=read_state();d=s['state'];migrate(d)
ident=ingest_appeal(d,{'buildingId':'b9','category':'Содержание дома','description':'Повреждено ограждение входной группы.','source':'Синтетический контрольный сценарий'})
c=lookup(d,'cases',ident);i=primary(d,c)
if not i:raise SystemExit('No active inspector for b9')
past=workday(today(),-1).isoformat();c.update(createdAt=past,inspectorId=i['id'],knmDue=(today()+dt.timedelta(days=30)).isoformat());ap=lookup(d,'appeals',c['appealIds'][0]);ap['createdAt']=past;ap['citizenDue']=(today()+dt.timedelta(days=30)).isoformat();ap['inspectorId']=i['id'];ap['assignedAt']=past;ap['knmDue']=c['knmDue']
# Avoid colliding with existing visits on the synthetic historical day.
while any(v['inspectorId']==i['id'] and v['date']==past and v['status']!='cancelled' for v in d['visits']):past=workday(dt.date.fromisoformat(past),-1).isoformat()
v={'id':uid('v'),'caseId':ident,'appealId':ap['id'],'inspectorId':i['id'],'date':past,'time':'09:00','duration':90,'kind':'initial','status':'planned','result':None,'confirmed':True,'aiPlanned':False,'syntheticExercise':True};d['visits'].append(v);set_stage(d,c,'scheduled');log(c,'Учебный выезд для проверки сценария отчёта. Результат не установлен.');write_state(d,s['revision']);print('Exercise case:',ident,'Inspector:',i['name'],'Visit:',v['date'],v['time'])
