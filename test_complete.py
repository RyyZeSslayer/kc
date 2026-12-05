import os,tempfile,copy
from pathlib import Path
with tempfile.TemporaryDirectory() as temp:
 os.environ['ZHKH_DB']=str(Path(temp)/'test.db')
 import db,cases
 db.initialize();s=db.read_state();d=s['state'];cases.migrate(d)
 admin={'id':'admin','role':'admin','name':'Администратор'}
 ins={'id':d['inspectors'][0]['id'],'role':'inspector','name':'Инспектор'}
 payload={'op':'new_appeal','buildingId':d['buildings'][0]['id'],'category':'Отопление','source':'ГИС ЖКХ','description':'В подъезде отсутствует отопление.'}
 try:cases.action(d,ins,payload)
 except PermissionError:pass
 else:raise AssertionError('Inspector created appeal')
 ident=cases.action(d,admin,payload);c=cases.lookup(d,'cases',ident);assert len(d['appeals'])==61 and c['stage']=='new'
 c.update(stage='escalated',verifiedResult='not_eliminated',inspectorId=ins['id']);a=cases.members(d,c)[0];a.update(stage='escalated',outcome='not_eliminated',inspectorId=ins['id'])
 cases.action(d,ins,{'op':'renew_prescription','id':ident,'dueAt':cases.today().isoformat(),'text':'Восстановить отопление.'})
 assert c['stage']==a['stage']=='prescribed' and c['resultCycle']==1
 assert any(j[2]=='prescription' and j[0]['id']==ident for j in cases.draft_jobs(d)) or cases.privacy(d,c)['blocked']
 db.write_state(d,s['revision']);assert len(db.read_state()['state']['appeals'])==61
 print('OK: new appeal, permissions, renewed prescription, SQLite persistence')
