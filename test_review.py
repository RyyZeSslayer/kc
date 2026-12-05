"""Offline regression of reviewed outgoing material using a temporary SQLite DB."""
import base64, os, tempfile, sqlite3
from pathlib import Path
with tempfile.TemporaryDirectory() as tmp:
    os.environ['ZHKH_DB']=str(Path(tmp)/'test.db')
    import db,cases,automation
    db.initialize()
    class Mock:
        def ask_text(self,system,payload,max_tokens=350):
            if 'SAME' in system:return 'SAME' if payload['category'] in ('Отопление','Кровля','Уборка','Водоснабжение') else 'MAYBE'
            if 'график' in system:return '0'
            return 'Просим проверить состояние общего имущества и предоставить информацию.'
    for _ in range(150):
        if not automation.cycle(Mock()):break
    s=db.read_state();d=s['state'];admin={'id':'admin','role':'admin','name':'Администратор'}
    l=next(l for l in d['letters'] if l['delivery']=='draft' and l['type'] in cases.EXTERNAL and not cases.privacy(d,cases.lookup(d,'cases',l['caseId']))['blocked'])
    c=cases.lookup(d,'cases',l['caseId']);token=cases.review_token(d,l,c)
    payload={'op':'review_register_letter','id':l['id'],'reviewToken':token,'subject':'Запрос по общему делу '+c['id'],'body':'Просим проверить состояние общего имущества.','checked':True,'attachments':[]}
    def denied(p,user=admin):
        try:cases.action(d,user,p)
        except (PermissionError,ValueError):pass
        else:raise AssertionError('Expected rejection')
        assert l['delivery']=='draft'
    denied({**payload,'checked':False});denied({**payload,'reviewToken':'stale'});denied({**payload,'body':'Связь: citizen1@example.invalid'});denied({**payload,'body':'квартира 41'});denied(payload,{'id':'i-len','role':'inspector','name':'Инспектор'})
    denied({**payload,'attachments':[{'data':'data:text/plain;base64,'+base64.b64encode('Телефон: +7 900 123-45-67'.encode()).decode(),'checked':True}]})
    denied({**payload,'attachments':[{'data':'data:text/plain;base64,'+base64.b64encode('Общее имущество'.encode()).decode(),'checked':False}]})
    # Add an original file, test that the case-level exclusion must be confirmed again.
    a=cases.members(d,c)[0];a['attachments'].append({'id':'test-original','name':'original.txt','data':'data:text/plain;base64,QQ=='})
    denied({**payload,'reviewToken':cases.review_token(d,l,c)})
    cases.action(d,admin,{'op':'privacy','id':c['id'],'checked':True});payload['reviewToken']=cases.review_token(d,l,c)
    jpeg=base64.b64decode('/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRwhMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjL/wAARCAAQABADASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwD3+iiigD//2Q==')
    # A simulated APP1 metadata segment must be removed, not passed on.
    meta=b'private metadata';raw=jpeg[:2]+b'\xff\xe1'+(len(meta)+2).to_bytes(2,'big')+meta+jpeg[2:]
    denied({**payload,'attachments':[{'data':'data:image/jpeg;base64,'+base64.b64encode(raw+b'trailing').decode(),'checked':True}]})
    payload['attachments']=[{'data':'data:image/jpeg;base64,'+base64.b64encode(raw).decode(),'checked':True}]
    assert cases.action(d,admin,payload)==c['id'];assert l['delivery']=='registered_only';assert l['originalDraft'];assert l['attachments'][0]['privacy']=='reviewed_copy'
    saved=base64.b64decode(l['attachments'][0]['data'].split(',')[1]);assert meta not in saved;assert a['attachments'][0]['name']=='original.txt';assert l['attachments'][0]['name']=='Фото-1.jpg'
    db.write_state(d,s['revision']);persisted=cases.lookup(db.read_state()['state'],'letters',l['id']);assert persisted['attachments']==l['attachments']
    with sqlite3.connect(db.DB) as conn:assert conn.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
    print('OK: checked copies, original retention, stale token, privacy and permissions, metadata removal, SQLite persistence')
