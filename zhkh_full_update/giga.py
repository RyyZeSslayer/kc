"""Server-side automation. Model selects validated plans and writes correspondence.
Only synthetic data is supported. Never invent field observations or deliver mail to fake addresses.
"""
import argparse
import copy
import datetime as dt
import itertools
import json
import logging
import math
import os
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import Counter
from db import Conflict, initialize, read_state, write_state, today, workday

TZ=dt.timezone(dt.timedelta(hours=2))
ACTIVE={'assigned','scheduled','prescribed','recheck_scheduled'}
CATEGORIES={'Отопление','Водоснабжение','Кровля','Уборка','Лифт','Содержание дома','Канализация','Электроснабжение','Другое'}
# Reviewed non-personal descriptions from the original synthetic fixtures.
SEED_DESCRIPTIONS=set(['Батареи холодные, температура в помещениях снизилась.', 'В двух подъездах перебои с отоплением.', 'В квартирах и на лестничной площадке сохраняется низкая температура.', 'В подъезде появились следы протечки.', 'В третьем подъезде холодные батареи уже несколько дней.', 'Двери лифта периодически не закрываются.', 'Контейнерная площадка переполнена, мусор не вывозится.', 'Лестничные площадки не убирались больше недели.', 'Лифт не работает несколько дней.', 'Лифт не работает, требуется проверка оборудования.', 'Лифт регулярно останавливается между этажами.', 'На лестнице скопился мусор, требуется уборка.', 'Напор воды снова снизился.', 'Не проводится уборка лестничных площадок.', 'Неисправно освещение подъезда.', 'Неравномерно прогреваются отопительные стояки.', 'Неравномерное отопление по стоякам.', 'Нет горячей воды в течение двух дней.', 'Отопление отсутствует второй день.', 'Переполнены контейнеры во дворе.', 'Повреждено ограждение входной группы.', 'После дождя намокает стена подъезда.', 'После повторной заявки температура радиаторов не повысилась.', 'При осадках на верхнем этаже появляются мокрые пятна.', 'Протекает общий стояк в подвале.', 'Протечка кровли после дождя.', 'Слабый нагрев радиаторов в нескольких подъездах.', 'Слабый напор холодной воды в доме.', 'Следы сырости на потолке верхнего этажа.', 'Холодные радиаторы в третьем подъезде.'])
MODEL=os.getenv('GIGACHAT_MODEL','GigaChat-2')
INTERVAL=max(5,int(os.getenv('ZHKH_AI_INTERVAL','8')))

def now(): return dt.datetime.now(TZ).replace(microsecond=0).isoformat()[:19]
def date(s): return dt.date.fromisoformat(s[:10])
def stamp(d): return d.isoformat()
def uid(p): return p+'-'+uuid.uuid4().hex[:16]
def by(d,t,k): return next((x for x in d[t] if x['id']==k),None)
def history(a,text): a['history'].append({'at':now(),'text':text})
def notify(d,a,recipient,text): d['notifications'].insert(0,{'id':uid('n'),'recipient':recipient,'appealId':a['id'],'text':text,'at':now(),'read':False})
def category(a): return a['category'] if a.get('category') in CATEGORIES else 'Другое'
def safe_description(a):
    p=a.get('publicDescription','')
    return p if p in SEED_DESCRIPTIONS else 'Требуется проверка по указанной категории.'
def address(d,a):
    b=by(d,'buildings',a['buildingId']); t=by(d,'territories',b['territoryId']); return t['city']+', '+b['address']
def planned(d,a): return [v for v in d['visits'] if v['appealId']==a['id'] and v['status']=='planned']
def prescription(d,a): return next((p for p in reversed(d['prescriptions']) if p['appealId']==a['id']),None)
def late(a): return any(r.get('sentAt') and r.get('dueAt') and r.get('response')=='pending' and date(r['dueAt'])<today() for r in a['recipients'].values())
def final_response(a): return all(r.get('response')=='resolved' for r in a['recipients'].values())
def needs_check(a): return a['stage']=='needs_inspection' or (a['stage']=='waiting' and all(r.get('sentAt') for r in a['recipients'].values()) and (late(a) or all(r.get('response')!='pending' for r in a['recipients'].values()) and not final_response(a)))

class GigaError(Exception): pass
class ModelFormatError(GigaError): pass
class Giga:
    def __init__(self):
        self.key=os.getenv('GIGACHAT_CREDENTIALS','').strip(); self.scope=os.getenv('GIGACHAT_SCOPE','GIGACHAT_API_PERS'); self.token=''; self.exp=0
        self.ctx=ssl.create_default_context()
        ca=os.getenv('GIGACHAT_CA_FILE','').strip()
        if ca:self.ctx.load_verify_locations(cafile=ca)
        self.base=os.getenv('GIGACHAT_BASE_URL','https://api.giga.chat/v1').rstrip('/')
        if not self.base.startswith('https://'): raise GigaError('Для GigaChat требуется HTTPS')
    def request(self,url,body,headers):
        try:
            with urllib.request.urlopen(urllib.request.Request(url,data=body,headers=headers,method='POST' if body is not None else 'GET'),timeout=45,context=self.ctx) as r:
                return json.load(r)
        except urllib.error.HTTPError as e: raise GigaError(f'GigaChat HTTP {e.code}') from None
        except (OSError,ValueError) as e: raise GigaError('GigaChat: '+type(e).__name__+' (проверьте сеть и сертификат)') from None
    def access(self):
        if not self.key: raise GigaError('Не настроен GIGACHAT_CREDENTIALS')
        if not self.token or time.time()>self.exp:
            key=(self.key[6:] if self.key.startswith('Basic ') else self.key).strip()
            r=self.request('https://ngw.devices.sberbank.ru:9443/api/v2/oauth',urllib.parse.urlencode({'scope':self.scope}).encode(),{'Authorization':'Basic '+key,'RqUID':str(uuid.uuid4()),'Content-Type':'application/x-www-form-urlencoded','Accept':'application/json'})
            self.token=r['access_token']; self.exp=time.time()+25*60
        return self.token
    def ask_text(self,system,payload,max_tokens=350):
        data={'model':MODEL,'messages':[{'role':'system','content':system},{'role':'user','content':json.dumps(payload,ensure_ascii=False)}],'temperature':0.1,'max_tokens':max_tokens,'stream':False}
        for attempt in range(2):
            try:
                r=self.request(self.base+'/chat/completions',json.dumps(data,ensure_ascii=False).encode(),{'Authorization':'Bearer '+self.access(),'Content-Type':'application/json','Accept':'application/json'})
                break
            except GigaError as e:
                if attempt==0 and str(e)=='GigaChat HTTP 401': self.token='';continue
                raise
        try:
            choice=r['choices'][0]; text=choice['message']['content']
            if not isinstance(text,str) or not text.strip():raise ValueError('empty')
            if choice.get('finish_reason')=='length':raise ModelFormatError('Ответ GigaChat обрезан по лимиту')
            return text.strip()
        except (KeyError,IndexError,ValueError,TypeError):raise ModelFormatError('GigaChat вернул пустой или неподдерживаемый ответ') from None

    def ask(self,system,payload):
        # Kept for the optional connection check, not for business operations.
        text=self.ask_text(system,payload)
        try:return json.loads(text[text.index('{'):text.rindex('}')+1])
        except (ValueError,TypeError):raise ModelFormatError('GigaChat вернул некорректный JSON') from None

