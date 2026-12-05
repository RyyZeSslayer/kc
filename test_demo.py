"""Expanded dataset, anonymous synthetic demo, preservation and resets; no network."""
import os,tempfile,datetime as dt,sqlite3,base64,io,json,copy
from pathlib import Path
with tempfile.TemporaryDirectory() as temp:
    os.environ['ZHKH_DB']=str(Path(temp)/'test.db');os.environ['ZHKH_PASSWORD']='LocalTestAdmin123';os.environ['ZHKH_USER']='zhkh';os.environ.pop('ZHKH_DEMO_OPEN',None)
    import db,cases,automation,app,extend_seed
    for n in range(7):
        now=db.today()+dt.timedelta(days=n);d=db.seed_state(now);db.validate(d)
        assert len(d['appeals'])==60 and len(d['buildings'])==30 and len(d['citizens'])==60
        assert sum(any(r['response']=='pending' and r['dueAt'] and r['dueAt']<now.isoformat() for r in a['recipients'].values()) for a in d['appeals'])==14
        v=next(v for v in d['visits'] if v.get('seedReportVisit'));assert v['date']<now.isoformat() and v['status']=='planned' and not v['result']
        promise=next(r for r in d['incoming'] if r.get('seedPromiseOffset'));assert cases.control_due(promise['text'],promise['at'])>now.isoformat()
        assert all(q['dueAt']<now.isoformat() for q in d['controls'])
    print('OK: 60 appeals, 30 houses, 14 overdue, expired/future controls and report scenario on all seven weekdays')
    # Simulate previous live state: remove expansion records, retain a user edit.
    s=db.read_state();d=s['state'];d['meta'].pop('datasetVersion',None)
    for t in db.TABLES:d[t]=[r for r in d[t] if not r.get('seedBatch')]
    d['appeals'][0]['notes']='Existing operator note';db.write_state(d,s['revision']);extend_seed.extend();s=db.read_state();assert len(s['state']['appeals'])==60 and s['state']['appeals'][0]['notes']=='Existing operator note';extend_seed.extend();assert db.read_state()['revision']==s['revision']
    assert cases.privacy(s['state'],cases.lookup(s['state'],'cases','Д-1127'))['blocked']
    assert cases.clean_text(s['state'], 'sample127@example.invalid') is False
    assert any('После ранее зарегистрированного устранения' in x['reason'] for x in cases.statistics(s['state']))
    print('OK: append preserves old rows, idempotent, privacy and recurrence')
    def request(method,path,login=None,payload=None):
        body=json.dumps(payload or {}).encode();response=[];env={'PATH_INFO':path,'REQUEST_METHOD':method,'CONTENT_TYPE':'application/json','CONTENT_LENGTH':str(len(body)),'wsgi.input':io.BytesIO(body),'HTTP_HOST':'localhost'}
        if login:env['HTTP_AUTHORIZATION']='Basic '+base64.b64encode(login.encode()).decode()
        def start(status,headers):response.extend([status,headers])
        result=b''.join(app.application(env,start));return int(response[0].split()[0]),dict(response[1]),result
    assert request('GET','/api/state')[0]==401
    app.DEMO_OPEN=True
    code,h,body=request('GET','/');assert code==200 and 'WWW-Authenticate' not in h and b'<!doctype html>' in body
    code,h,body=request('GET','/api/state');data=json.loads(body);assert code==200 and data['user']['role']=='admin';assert all('passwordHash' not in i for i in data['state']['inspectors']);assert 'LocalTestAdmin123' not in body.decode()
    assert app.auth({}, {'meta':{'dataType':'real'}}) is None
    assert request('GET','/api/state','zhkh:wrong')[0]==401
    assert request('POST','/api/action',payload={'op':'read_notifications'})[0]==200
    app.DEMO_OPEN=False;assert request('GET','/api/state')[0]==401 and request('GET','/api/state','zhkh:LocalTestAdmin123')[0]==200
    print('OK: no initial password popup in synthetic demo mode; protected mode and credentials retained')
    db.reset_state();assert len(db.read_state()['state']['appeals'])==60 and db.read_state()['state']['appeals'][0]['notes']!='Existing operator note'
    with db.connect() as c:assert c.execute('PRAGMA integrity_check').fetchone()[0]=='ok' and not c.execute('PRAGMA foreign_key_check').fetchall()
    print('OK: reset restores extended seed; integrity and foreign keys OK')
