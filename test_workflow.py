"""Local smoke test, with a temporary DB and synthetic model replies only."""
import os,tempfile,datetime as dt,sqlite3,base64,io,json
from pathlib import Path
with tempfile.TemporaryDirectory() as temp:
    os.environ['ZHKH_DB']=str(Path(temp)/'test.db');os.environ['ZHKH_PASSWORD']='LocalTestAdmin123';os.environ['ZHKH_USER']='zhkh'
    import db,cases,automation,app
    class Mock:
        def ask_text(self,system,payload,max_tokens=350):
            if 'SAME' in system:return 'SAME' if payload['category'] in ('Отопление','Кровля','Уборка','Водоснабжение') else 'MAYBE'
            if 'JSON с полями' in system:return '{"action":"Устранить протечку","unanswered":"Не указан способ проверки","completed":false}'
            if 'черновик отчёта' in system:return 'На месте зафиксированы указанные наблюдения.'
            if 'график' in system:return '0'
            return 'Просим рассмотреть материалы дела и предоставить информацию по существу.'
    g=Mock();admin={'id':'admin','role':'admin','name':'Администратор'}
    for i in range(150):
        if not automation.cycle(g):break
    s=db.read_state();d=s['state'];assert len(d['appeals'])==30;assert len([c for c in d['cases'] if cases.active(c)])<30
    assert any(m['state']=='pending' for m in d['matches']);print('OK: automatic merge and ambiguous matches')
    active_cases=[c for c in d['cases'] if cases.active(c)];groups=[c for c in active_cases if len(c['appealIds'])>1];assert groups
    assert all(len([v for v in cases.cv(d,c) if v['status']=='planned'])<=1 for c in groups)
    planned=[v for v in d['visits'] if v['status']=='planned'];days=cases.working_horizon()
    for v in planned:
        assert db.today().isoformat()<=v['date'];assert db.today().weekday()>=0
        assert 540<=cases.minutes(v['time']) and cases.minutes(v['time'])+v['duration']<=1080
        assert cases.day(v['date']).weekday()<5
        assert v['confirmed'] or v['date'] in days
        c=cases.visit_case(d,v)
        if v['kind']=='initial' and c.get('knmDue'):assert v['date']<=c['knmDue']
    for i in d['inspectors']:
        for day in days:
            vv=sorted([v for v in planned if v['inspectorId']==i['id'] and v['date']==day],key=lambda v:v['time']);assert len(vv)<=3
            for a,b in zip(vv,vv[1:]):assert cases.minutes(b['time'])>=cases.minutes(a['time'])+a['duration']+cases.gap(d,cases.visit_case(d,a),cases.visit_case(d,b))
    print('OK: one visit per merged case, calendar limits')
    c=groups[0];before=list(c['appealIds']);entry=c['mergeHistory'][-1];cases.undo(d,c,entry['source'],'admin');assert len(c['appealIds'])<len(before);assert cases.active(cases.lookup(d,'cases',entry['source']));print('OK: undo merge')
    c=next(c for c in groups if len(c['appealIds'])>1 and any(v['status']=='planned' for v in cases.cv(d,c)))
    assert cases.receive(d,{'subject':'Ответ на '+c['id'],'organization':'uk','text':'Устраним протечку к пятнице, способ проверки не указан.'},'admin')==c['id'];assert cases.process_incoming(d,g);assert d['controls'][-1]['dueAt'];assert cases.receive(d,{'subject':'Неизвестный адрес','organization':'uk','text':'Ремонт к пятнице'},'admin') is None;assert d['unlinked']
    print('OK: incoming link and promise deadline')
    v=next(v for v in cases.cv(d,c) if v['status']=='planned');v['date']=(db.today()-dt.timedelta(days=1)).isoformat();v['time']='09:00';ins={'id':v['inspectorId'],'role':'inspector','name':'Инспектор'}
    photo='data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a0uUAAAAASUVORK5CYII='
    cases.action(d,ins,{'op':'report','visitId':v['id'],'notes':'При осмотре батареи нагреты, отопление восстановлено.','result':'no_violation','photos':[{'name':'synthetic.png','data':photo}]});assert cases.report_job(d,g);r=d['reports'][-1];assert r['status']=='draft';assert cases.privacy(d,c)['blocked'];assert r['photos'][0]['privacy']=='internal_only'
    cases.action(d,ins,{'op':'sign_report','visitId':v['id'],'text':r['draft'],'checked':True});assert v['status']=='done' and c['verifiedResult']=='no_violation';assert r['signature'];print('OK: report draft, photo retention, signed result')
    for j in range(120):
        if not cases.make_draft(d,g):break
    for l in list(cases.cl(d,c)):
        if l['type']=='citizen' and l['delivery']=='draft':cases.register_letter(d,l,'admin')
    assert c['stage']=='closed';assert all(any(l['appealId']==a['id'] and l['type']=='citizen' and l['delivery']=='registered_only' for l in cases.cl(d,c)) for a in cases.members(d,c));print('OK: individual citizen replies and confirmed closing')
    cases.profile_change(d,{'op':'profile','id':'i-mos','name':'Дмитрий Маяков','territoryId':'mos','password':'StrongTest123'},'admin');assert cases.password_ok('StrongTest123',cases.lookup(d,'inspectors','i-mos')['passwordHash'])
    new_id=cases.ingest_appeal(d,{'type':'appeal','buildingId':'b9','category':'Содержание дома','description':'Повреждено ограждение входной группы.'});assert cases.lookup(d,'cases',new_id);assert any('После ранее зарегистрированного устранения' in x['reason'] for x in cases.statistics(d));db.write_state(d,s['revision']);
    def request(method,path,login,payload=None):
        data=json.dumps(payload or {}).encode();response=[];e={'PATH_INFO':path,'REQUEST_METHOD':method,'CONTENT_TYPE':'application/json','CONTENT_LENGTH':str(len(data)),'wsgi.input':io.BytesIO(data),'HTTP_HOST':'localhost'}
        if login:e['HTTP_AUTHORIZATION']='Basic '+base64.b64encode(login.encode()).decode()
        def start(status,headers):response.append(status)
        body=b''.join(app.application(e,start));return int(response[0].split()[0]),json.loads(body)
    assert request('GET','/api/state',None)[0]==401
    code,res=request('GET','/api/state','i-mos:StrongTest123');assert code==200 and res['user']['role']=='inspector';assert all('passwordHash' not in x for x in res['state']['inspectors']);assert len(res['state']['appeals'])<len(d['appeals']);assert request('POST','/api/action','i-mos:StrongTest123',{'op':'archive','id':'i-len'})[0]==403
    print('OK: actual server role access, password hashes, recurrence')
    with sqlite3.connect(db.DB) as conn:assert conn.execute('pragma integrity_check').fetchone()[0]=='ok';assert not conn.execute('pragma foreign_key_check').fetchall()
    # Repeat KНМ produces a new answer and can start the next prescription cycle.
    rcase=next(x for x in active_cases if x['stage'] not in cases.TERMINAL and x['id']!=c['id'])
    first=db.today()-dt.timedelta(days=2)
    for v in cases.cv(d,rcase):
        if v['status']=='planned':v['status']='cancelled'
    rcase['inspectorId']=ins['id'];cases.set_stage(d,rcase,'recheck_scheduled')
    repeat={'id':cases.uid('v'),'caseId':rcase['id'],'appealId':rcase['appealIds'][0],'inspectorId':ins['id'],'kind':'repeat','date':first.isoformat(),'time':'10:00','duration':90,'status':'planned'}
    d['visits'].append(repeat)
    cases.action(d,ins,{'op':'report','visitId':repeat['id'],'notes':'Исполнение не подтверждено, покрытие по-прежнему разрушено.','result':'not_eliminated','photos':[]})
    assert cases.report_job(d,g)
    cases.action(d,ins,{'op':'sign_report','visitId':repeat['id'],'text':'Неисполнение подтверждено осмотром.','checked':True})
    for _ in range(150):
        if not cases.make_draft(d,g):break
    for letter in cases.cl(d,rcase):
        if letter['type']=='citizen' and letter['delivery']=='draft':cases.register_letter(d,letter,'admin')
    assert rcase['stage']=='escalated'
    cases.action(d,ins,{'op':'renew_prescription','id':rcase['id'],'dueAt':db.today().isoformat(),'text':'Восстановить покрытие.'})
    assert rcase['stage']=='prescribed'
    assert not rcase.get('verifiedResult')
    assert any(p.get('caseId')==rcase['id'] and p['status']=='issued' for p in d['prescriptions'])
    print('OK: failed enforcement generates citizen replies and a new prescription')
    assert cases.control_due('Устраним до 10 января','2026-12-28')=='2027-01-10'
    assert cases.control_due('Осмотр 09.01, ремонт 12.01','2026-12-28') is None
    app.PASSWORD=''
    assert request('GET','/api/state',None)[0]==401
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    barrier=Barrier(2)
    def competing_save(label):
        snapshot=db.read_state()
        snapshot['state']['meta']['testWriter']=label
        barrier.wait()
        try:
            db.write_state(snapshot['state'],snapshot['revision'])
            return label
        except db.Conflict:return None
    with ThreadPoolExecutor(max_workers=2) as pool:
        winners=[x for x in pool.map(competing_save,['first','second']) if x]
    assert winners==[db.read_state()['state']['meta']['testWriter']]
    print('OK: January deadlines, ambiguous dates, empty password and concurrent revisions')
    db.reset_state();assert len(db.read_state()['state']['appeals'])==30;assert not db.read_state()['state']['cases'];print('OK: SQLite integrity and reset; original DB untouched')
