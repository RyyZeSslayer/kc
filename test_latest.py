"""Offline regression for calendar availability and promise parsing."""
import os,tempfile,copy,datetime as dt,sqlite3
from pathlib import Path
with tempfile.TemporaryDirectory() as temp:
    os.environ['ZHKH_DB']=str(Path(temp)/'test.db')
    import db,cases,automation
    db.initialize()
    admin={'id':'admin','role':'admin','name':'Администратор'}
    class Mock:
        def ask_text(self,system,payload,max_tokens=350):
            if 'SAME' in system:return 'MAYBE'
            if 'JSON с полями' in system:return '{"action":"Выполнить ремонт","unanswered":"Не указан способ проверки","completed":false}'
            if 'график' in system:return '0'
            return 'Просим проверить общее имущество.'
    for i in range(350):
        if not automation.cycle(Mock()):break
    s=db.read_state();d=s['state'];assert len(d['appeals'])==60
    v=next(v for v in d['visits'] if v['status']=='planned' and not v.get('confirmed') and v['date']+'T'+v['time']>cases.now()[:16]);i=v['inspectorId'];date=v['date'];c=cases.visit_case(d,v)
    # Reject changes that would invalidate an agreed visit.
    v['confirmed']=True;before=copy.deepcopy(d)
    try:cases.action(d,admin,{'op':'calendar_settings','absences':{i:[date]}})
    except ValueError:pass
    else:raise AssertionError('Agreed visit must be protected')
    assert d==before
    v['confirmed']=False
    cases.action(d,admin,{'op':'calendar_settings','absences':{i:[date]}})
    assert v['status']=='cancelled';assert not cases.slots(d,c,i,[date],date,None)
    assert all(l['delivery']!='draft' for l in d['letters'] if str(l.get('autoKey','')).startswith(v['id']+':'))
    cases.plan_with_ai(d,Mock());assert not any(x['status']=='planned' and x['date']==date and x['inspectorId']==i for x in d['visits'])
    holiday=cases.working_horizon(d)[-1];d['meta']['daysOff']=[holiday];assert holiday not in cases.working_horizon(d)
    db.write_state(d,s['revision']);assert db.read_state()['state']['meta']['daysOff']==[holiday];assert cases.lookup(db.read_state()['state'],'inspectors',i)['absentDays']==[date]
    print('OK: availability persisted, confirmed visits protected, tentative visits replanned')
    base='2026-12-05';assert cases.control_due('Ремонт до 8 декабря.',base)=='2026-12-08'
    assert cases.control_due('Ремонт до 05.01.',base)=='2027-01-05'
    assert cases.control_due('Работы в течение 5 рабочих дней.',base)=='2026-12-11'
    text='Проведём осмотр завтра. Работы завершим в течение 5 рабочих дней.'
    assert len(cases.promise_dates(text,base))==2 and cases.control_due(text,base) is None
    c=next(c for c in d['cases'] if cases.active(c) and c['stage'] not in cases.TERMINAL)
    cases.receive(d,{'subject':'Ответ '+c['id'],'organization':'uk','text':text},'admin');before=len(d['controls']);cases.process_incoming(d,Mock());r=d['incoming'][-1];assert r['state']=='review' and len(r['dateCandidates'])==2 and len(d['controls'])==before
    cases.action(d,admin,{'op':'control','id':c['id'],'incomingId':r['id'],'dueAt':r['dateCandidates'][-1]['date'],'text':'Выполнить ремонт'});assert len(d['controls'])==before+1
    assert all('recent' in x and 'prior' in x for x in cases.statistics(d))
    print('OK: dates with source quotations, ambiguous promises reviewed, weekly statistics')
    try:cases.action(d,{'id':i,'role':'inspector','name':'Инспектор'},{'op':'calendar_settings','daysOff':[]})
    except PermissionError:pass
    else:raise AssertionError('Inspector cannot change common calendar')
    db.reset_state();assert len(db.read_state()['state']['appeals'])==60
    with sqlite3.connect(db.DB) as conn:assert conn.execute('PRAGMA integrity_check').fetchone()[0]=='ok' and not conn.execute('PRAGMA foreign_key_check').fetchall()
    print('OK: authorization, 60-record reset and database integrity')
