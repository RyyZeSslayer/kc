"""WSGI API, existing Basic admin login and separate inspector credentials."""
import base64, hmac, json, logging, os, sqlite3
from wsgiref.simple_server import make_server
from db import ROOT, Conflict, dump, initialize, read_state, write_state
from cases import migrate, action, view, password_ok
initialize()
PASSWORD=os.getenv('ZHKH_PASSWORD','');USER=os.getenv('ZHKH_USER','zhkh');MAX_BODY=12*1024*1024
DEMO_OPEN=os.getenv('ZHKH_DEMO_OPEN','0')=='1'

def auth(environ,d):
    header=environ.get('HTTP_AUTHORIZATION','')
    if not header and (not PASSWORD or (DEMO_OPEN and d.get('meta',{}).get('dataType')=='synthetic')):
        return {'id':'admin','role':'admin','name':'Администратор МРК'}
    try:
        if not header.startswith('Basic '):return None
        raw=base64.b64decode(header[6:],validate=True).decode('utf-8');u,p=raw.split(':',1)
        if PASSWORD and hmac.compare_digest(u.encode(),USER.encode()) and hmac.compare_digest(p.encode(),PASSWORD.encode()):return {'id':'admin','role':'admin','name':'Администратор МРК'}
        i=next((i for i in d['inspectors'] if i['id']==u and not i.get('archived')),None)
        if i and password_ok(p,i.get('passwordHash')):return {'id':i['id'],'role':'inspector','name':i['name']}
    except (ValueError,TypeError,UnicodeError):pass
    return None

def respond(start,status,body,kind='application/json; charset=utf-8',extra=()):
    if not isinstance(body,bytes):body=dump(body).encode()
    start(status,[('Content-Type',kind),('Content-Length',str(len(body))),('Cache-Control','no-store'),('X-Content-Type-Options','nosniff'),('X-Frame-Options','DENY'),('Referrer-Policy','no-referrer'),*extra]);return [body]

def application(e,start):
    path=e.get('PATH_INFO','');method=e.get('REQUEST_METHOD','GET')
    try:
        if path=='/api/health' and method=='GET':return respond(start,'200 OK',{'status':'ok'})
        s=read_state();d=s['state'];user=auth(e,d)
        if not user:return respond(start,'401 Unauthorized',{'error':'Требуется вход'},extra=[('WWW-Authenticate','Basic realm="Smart ZHKH"')])
        if d['meta'].get('dataType')!='synthetic':raise ValueError('Этот стенд поддерживает только синтетические данные')
        if path=='/' and method=='GET':return respond(start,'200 OK',(ROOT/'static'/'index.html').read_bytes(),'text/html; charset=utf-8')
        if path=='/api/state' and method=='GET':
            if migrate(d):
                try:s['revision']=write_state(d,s['revision'])
                except Conflict:s=read_state();d=s['state']
            return respond(start,'200 OK',{'revision':s['revision'],'state':view(d,user),'user':user})
        if path=='/api/action' and method=='POST':
            # No cross-origin writes with browser Basic auth.
            origin=e.get('HTTP_ORIGIN');host=e.get('HTTP_HOST','')
            if origin and origin not in ('http://'+host,'https://'+host):return respond(start,'403 Forbidden',{'error':'Недопустимый источник'})
            if not e.get('CONTENT_TYPE','').startswith('application/json'):return respond(start,'415 Unsupported Media Type',{'error':'Требуется JSON'})
            n=int(e.get('CONTENT_LENGTH') or 0)
            if not 0<n<=MAX_BODY:return respond(start,'413 Payload Too Large',{'error':'Слишком большой запрос'})
            p=json.loads(e['wsgi.input'].read(n));migrate(d);result=action(d,user,p);rev=write_state(d,s['revision']);return respond(start,'200 OK',{'revision':rev,'result':result})
        return respond(start,'404 Not Found',{'error':'Страница не найдена'})
    except Conflict as exc:return respond(start,'409 Conflict',{'error':str(exc)})
    except PermissionError as exc:return respond(start,'403 Forbidden',{'error':str(exc)})
    except (ValueError,KeyError,TypeError,sqlite3.IntegrityError) as exc:return respond(start,'400 Bad Request',{'error':str(exc)})
    except Exception:
        logging.exception('Request failed');return respond(start,'500 Internal Server Error',{'error':'Ошибка сервера'})
if __name__=='__main__':
    with make_server('127.0.0.1',int(os.getenv('PORT','8080')),application) as server:
        print('http://127.0.0.1:'+str(server.server_port),flush=True);server.serve_forever()
