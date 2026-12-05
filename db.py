"""SQLite storage for the existing application state. All writes are atomic."""
import datetime as dt
import json
import os
import re
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DB = Path(os.environ.get('ZHKH_DB', str(ROOT / 'data' / 'database.db')))
SEED = ROOT / 'seed.json'
# Entity tables retain the original fields as JSON, plus relational keys.
TABLES = {
    'territories': {},
    'inspectors': {'territory_id': ('territoryId', 'territories')},
    'organizations': {'territory_id': ('territoryId', 'territories')},
    'buildings': {'territory_id': ('territoryId', 'territories'), 'uk_id': ('ukId', 'organizations'), 'omsu_id': ('omsuId', 'organizations')},
    'citizens': {},
    'appeals': {'building_id': ('buildingId', 'buildings'), 'citizen_id': ('citizenId', 'citizens'), 'inspector_id': ('inspectorId', 'inspectors'), 'stage': ('stage', None)},
    'letters': {'appeal_id': ('appealId', 'appeals')},
    'visits': {'appeal_id': ('appealId', 'appeals'), 'inspector_id': ('inspectorId', 'inspectors')},
    'prescriptions': {'appeal_id': ('appealId', 'appeals')},
    'notifications': {'appeal_id': ('appealId', 'appeals')},
    'cases': {'building_id': ('buildingId', 'buildings')},
    'matches': {},
    'reports': {'case_id': ('caseId', 'cases')},
    'incoming': {'case_id': ('caseId', 'cases')},
    'controls': {'case_id': ('caseId', 'cases')},
    'unlinked': {},
}
STAGES = {'new','waiting','needs_inspection','assigned','scheduled','prescribed','recheck_scheduled','ready','closed','escalated'}
class Conflict(Exception):
    pass

def dump(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(',', ':'), allow_nan=False)

def today():
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=2))).date()

def workday(d, n):
    step = 1 if n >= 0 else -1
    for _ in range(abs(n)):
        d += dt.timedelta(days=step)
        while d.weekday() >= 5:
            d += dt.timedelta(days=step)
    return d

def seed_state(now=None):
    d = json.loads(SEED.read_text(encoding='utf-8'))
    now = now or today()
    original = dt.date.fromisoformat(d['meta']['seedDate'])
    # Align to the preceding occurrence of the seed's weekday. All historical
    # dates stay in the past, then explicitly place open deadlines and visits.
    anchor = now - dt.timedelta(days=(now.weekday()-original.weekday()) % 7)
    delta = anchor-original
    pattern = re.compile(r'^\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}:\d{2})?$')
    def shift(v):
        if isinstance(v,str) and pattern.fullmatch(v):
            return (dt.date.fromisoformat(v[:10])+delta).isoformat()+v[10:]
        if isinstance(v,list):return [shift(x) for x in v]
        if isinstance(v,dict):return {k:shift(x) for k,x in v.items()}
        return v
    d=shift(d)
    d['meta']['seedDate']=now.isoformat()
    for t in TABLES:d.setdefault(t,[])
    late_ids={f'ЖКХ-{i}' for i in [1002,1021,1022,1023,1024,1025]}
    for a in d['appeals']:
        if a['stage'] != 'waiting':continue
        late=a['id'] in late_ids or a.get('seedOverdue') is True or a.get('seedHistoricalPromise') is True
        sent=workday(now,-5 if late else -1)
        sent_str=sent.isoformat()
        # Adjust both the registry and its corresponding audit/history records.
        a['createdAt']=min(a['createdAt'],(sent-dt.timedelta(days=1)).isoformat())
        for r in a['recipients'].values():
            if r['sentAt']:
                r['sentAt']=sent_str
                r['dueAt']=workday(sent,3).isoformat()
                if r['replyAt']:r['replyAt']=min(now,workday(sent,1)).isoformat()
        for h in a['history']:
            if h['text'].startswith('Обращение получено'):h['at']=a['createdAt']+h['at'][10:]
            elif h['text'].startswith('Запрос направлен'):h['at']=sent_str+h['at'][10:]
            elif h['text'].startswith('Получен ответ'):h['at']=min(now,workday(sent,1)).isoformat()+h['at'][10:]
        a['history'].sort(key=lambda h:h['at'])
        for l in d['letters']:
            if l['appealId']==a['id'] and l['type'] in ('uk','omsu'):l['sentAt']=sent_str+l['sentAt'][10:]
    for v in d['visits']:
        if v['status']=='planned':
            v['date']=workday(now,-1 if v.get('seedReportVisit') else 2).isoformat()
    for q in d.get('controls',[]):
        if q.get('seedExpiredControl'):
            q['dueAt']=workday(now,-1).isoformat()
            for r in d.get('incoming',[]):
                if r['id']==q['incomingId']:r['proposedDue']=q['dueAt']
    # Keep seeded queued inbound promises recent after every reset.
    for r in d.get('incoming',[]):
        if r.get('state')=='queued':r['at']=now.isoformat()+'T09:00:00'
        if r.get('seedPromiseOffset'):
            r['text']=re.sub(r'20\d{2}-\d{2}-\d{2}',workday(now,r['seedPromiseOffset']).isoformat(),r['text'],count=1)
        if r.get('seedHistoricalPromise'):r['at']=workday(now,-4).isoformat()+'T12:00:00'
        if r.get('seedBatch'):
            c=next((x for x in d.get('cases',[]) if x['id']==r['caseId']),None)
            if c:
                for a in d['appeals']:
                    if a['id'] in c['appealIds']:
                        a['recipients'][r['organization']].update(replyAt=r['at'][:10],replyText=r['text'])
    for c in d.get('cases',[]):
        aa=[a for a in d['appeals'] if a['id'] in c['appealIds']]
        if aa:c['createdAt']=min(a['createdAt'] for a in aa)
    for a in d['appeals']:
        if a['stage']=='prescribed':
            for p in d['prescriptions']:
                if p['appealId']==a['id']:p['dueAt']=workday(now,3).isoformat()
    return d

def connect():
    DB.parent.mkdir(parents=True, exist_ok=True)
    conn=sqlite3.connect(DB,timeout=10,isolation_level=None)
    conn.execute('PRAGMA foreign_keys=ON')
    conn.execute('PRAGMA busy_timeout=10000')
    return conn

def initialize():
    c=connect()
    try:
        c.execute('PRAGMA journal_mode=WAL')
        c.execute('BEGIN IMMEDIATE')
        c.execute('CREATE TABLE IF NOT EXISTS state_meta (id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL, payload TEXT NOT NULL)')
        for table, refs in TABLES.items():
            cols=[]
            for col,(key,parent) in refs.items():
                cols.append(f'{col} TEXT'+(f' REFERENCES {parent}(id)' if parent else ''))
            extra=(', '+', '.join(cols)) if cols else ''
            c.execute(f'CREATE TABLE IF NOT EXISTS {table} (id TEXT PRIMARY KEY, position INTEGER NOT NULL, payload TEXT NOT NULL{extra})')
            for col in refs:c.execute(f'CREATE INDEX IF NOT EXISTS idx_{table}_{col} ON {table}({col})')
        if c.execute('SELECT 1 FROM state_meta WHERE id=1').fetchone() is None:
            replace(c,seed_state(),1)
        c.commit()
    except:
        c.rollback();raise
    finally:c.close()

def validate(d):
    if not isinstance(d,dict) or d.get('version')!=1 or not isinstance(d.get('meta'),dict):raise ValueError('Некорректная структура состояния')
    ids={}
    for t in TABLES:
        rows=d.get(t, [])
        if not isinstance(rows,list) or len(rows)>20000:raise ValueError('Некорректная таблица: '+t)
        seen=set()
        for row in rows:
            if not isinstance(row,dict) or not isinstance(row.get('id'),str) or not row['id'] or row['id'] in seen:raise ValueError('Некорректный ID: '+t)
            seen.add(row['id'])
        ids[t]=seen
    for t,refs in TABLES.items():
        for row in d.get(t,[]):
            for _,(key,parent) in refs.items():
                if parent and row.get(key) not in ids[parent] and not (t=='appeals' and key=='inspectorId' and row.get(key) is None):raise ValueError('Нарушена связь: '+t+'.'+key)
    if not all(d[t] for t in ('territories','inspectors','buildings')):raise ValueError('Пустой справочник')
    for a in d['appeals']:
        if a.get('stage') not in STAGES or not isinstance(a.get('history'),list) or not isinstance(a.get('attachments'),list):raise ValueError('Некорректное обращение')
        r=a.get('recipients')
        if not isinstance(r,dict) or any(not isinstance(r.get(k),dict) or r[k].get('orgId') not in ids['organizations'] for k in ('uk','omsu')):raise ValueError('Некорректный получатель')
    for t in ('letters','prescriptions'):
        if any(not isinstance(x.get('attachments'),list) for x in d[t]):raise ValueError('Некорректное вложение')

def replace(c,d,rev):
    validate(d)
    for t in reversed(TABLES):c.execute(f'DELETE FROM {t}')
    for t,refs in TABLES.items():
        cols=['id','position','payload',*refs]
        c.executemany(f'INSERT INTO {t} ({",".join(cols)}) VALUES ({",".join("?" for _ in cols)})',[(r['id'],i,dump(r),*(r.get(key) for key,parent in refs.values())) for i,r in enumerate(d.get(t,[]))])
    c.execute('INSERT INTO state_meta (id,revision,payload) VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET revision=excluded.revision,payload=excluded.payload',(rev,dump({'version':d['version'],'meta':d['meta']})))

def read_state():
    c=connect()
    try:
        c.execute('BEGIN')
        rev,raw=c.execute('SELECT revision,payload FROM state_meta WHERE id=1').fetchone()
        d=json.loads(raw)
        for t in TABLES:d[t]=[json.loads(row[0]) for row in c.execute(f'SELECT payload FROM {t} ORDER BY position')]
        c.commit()
        return {'revision':rev,'state':d}
    finally:c.close()

def write_state(d,expected):
    c=connect()
    try:
        c.execute('BEGIN IMMEDIATE')
        rev=c.execute('SELECT revision FROM state_meta WHERE id=1').fetchone()[0]
        if type(expected) is not int or expected!=rev:raise Conflict('Данные уже изменены в другой вкладке. Обновите страницу.')
        replace(c,d,rev+1)
        c.commit();return rev+1
    except:
        c.rollback();raise
    finally:c.close()

def reset_state():
    c=connect()
    try:
        c.execute('BEGIN IMMEDIATE')
        rev=c.execute('SELECT revision FROM state_meta WHERE id=1').fetchone()[0]
        replace(c,seed_state(),rev+1);c.commit();return rev+1
    except:
        c.rollback();raise
    finally:c.close()
