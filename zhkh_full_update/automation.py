"""Independent server worker. Each successful operation commits before the next API call."""
import argparse, logging, time
from db import initialize, read_state, write_state, Conflict
from giga import Giga, GigaError, MODEL, INTERVAL, now
from cases import migrate, process_match, pending_match, refresh_cases, plan_with_ai, process_incoming, report_job, make_draft

def update_status(d,state,error=None,activity=False):
    old=d['meta'].get('ai',{});d['meta']['ai']={'state':state,'model':MODEL,'at':now(),'error':error,'lastSuccess':now() if activity else old.get('lastSuccess'),'delivery':'registered_only'}
def run_one(fn,g=None,ai=False):
    s=read_state();d=s['state']
    if d['meta'].get('dataType')!='synthetic':raise GigaError('Разрешён только синтетический набор')
    changed=fn(d,g) if g is not None else fn(d)
    if changed:
        if ai:update_status(d,'online',activity=True)
        write_state(d,s['revision']);logging.info('%s: сохранено',fn.__name__)
    return changed

def cycle(g):
    run_one(migrate)
    # Association precedes planning. If there are multiple candidate pairs, process
    # one per pass; no duplicate visits are created while associations are pending.
    run_one(report_job,g,True);run_one(process_incoming,g,True)
    if run_one(process_match,g,True):return True
    run_one(refresh_cases);run_one(plan_with_ai,g)
    return run_one(make_draft,g,True)

def status_error(e):
    try:
        s=read_state();update_status(s['state'],'error',str(e)[:160] if isinstance(e,GigaError) else 'Ошибка обработки; см. журнал');write_state(s['state'],s['revision'])
    except Exception:logging.exception('status')
def main():
    p=argparse.ArgumentParser();p.add_argument('--check',action='store_true');p.add_argument('--once',action='store_true');a=p.parse_args();initialize();logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s');g=Giga()
    if a.check:print(g.ask_text('Ответь только OK.',{'test':1},max_tokens=30));return
    while True:
        try:
            if not g.key:raise GigaError('Не настроен GIGACHAT_CREDENTIALS')
            worked=cycle(g)
            if a.once:return
            if not worked:time.sleep(INTERVAL)
        except Conflict:
            if a.once:raise
            time.sleep(1)
        except Exception as e:
            logging.error('Automation: %s',str(e) if isinstance(e,GigaError) else type(e).__name__);status_error(e)
            if a.once:raise
            time.sleep(15)
if __name__=='__main__':main()
