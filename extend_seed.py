"""Append only the additional synthetic records. Existing workflow data stay intact."""
from db import initialize,read_state,write_state,seed_state,validate,connect,TABLES
from cases import migrate
BATCH='expanded-60-v1'

def extend():
    initialize();s=read_state();d=s['state']
    if d['meta'].get('dataType')!='synthetic':raise RuntimeError('Refusing to expand non-synthetic data')
    # Idempotent marker: don't recreate deleted/merged data after the first import.
    if d['meta'].get('datasetVersion')==BATCH:
        print('Expanded dataset already installed. No data changed.');return
    seed=seed_state();added=0
    for table in TABLES:
        existing={r['id']:r for r in d[table]}
        for r in seed[table]:
            if r.get('seedBatch')!=BATCH:continue
            if r['id'] in existing:
                raise RuntimeError(f'ID collision: {table}/{r["id"]}; existing records left unchanged. Reset can be used after backing up.')
            d[table].append(r)
            if table=='appeals':added+=1
    d['meta']['datasetVersion']=BATCH
    migrate(d);validate(d);write_state(d,s['revision'])
    with connect() as c:
        assert c.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        assert not c.execute('PRAGMA foreign_key_check').fetchall()
    print(f'Added {added} synthetic appeals; current total {len(d["appeals"])}. Existing records preserved.')
if __name__=='__main__':extend()
