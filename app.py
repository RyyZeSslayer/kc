"""Minimal WSGI server; Gunicorn runs this on Ubuntu, no Flask needed."""
import base64
import hmac
import json
import logging
import os
import sqlite3
from wsgiref.simple_server import make_server
from db import ROOT, Conflict, dump, initialize, read_state, write_state
from mail_delivery import DeliveryError, deliver, smtp_configured
from mail_worker import pop_configured, resolve_draft

initialize()
INDEX=(ROOT/'static'/'index.html').read_bytes()
PASSWORD=os.environ.get('ZHKH_PASSWORD','')
USER=os.environ.get('ZHKH_USER','zhkh')
MAX_BODY=24*1024*1024

def authorized(environ):
    if not PASSWORD:return True  # Local run only. install.sh always sets a password.
    try:
        auth=environ.get('HTTP_AUTHORIZATION','')
        if not auth.startswith('Basic '):return False
        decoded=base64.b64decode(auth[6:],validate=True)
        return hmac.compare_digest(decoded,(USER+':'+PASSWORD).encode())
    except (ValueError,TypeError):return False

def respond(start,status,body,kind='application/json; charset=utf-8',extra=()):
    if not isinstance(body,bytes):body=dump(body).encode('utf-8')
    start(status,[('Content-Type',kind),('Content-Length',str(len(body))),('Cache-Control','no-store'),('X-Content-Type-Options','nosniff'),('X-Frame-Options','DENY'),('Referrer-Policy','no-referrer'),*extra]);return [body]

def application(environ,start_response):
    path=environ.get('PATH_INFO','');method=environ.get('REQUEST_METHOD','GET')
    try:
        if path=='/api/health' and method=='GET':return respond(start_response,'200 OK',{'status':'ok'})
        if not authorized(environ):return respond(start_response,'401 Unauthorized',{'error':'Требуется вход'},extra=[('WWW-Authenticate','Basic realm="Smart ZHKH"')])
        if path=='/' and method=='GET':return respond(start_response,'200 OK',INDEX,'text/html; charset=utf-8')
        if path=='/api/state' and method=='GET':
            return respond(start_response,'200 OK',{**read_state(),'mail':{'smtp':smtp_configured(),'pop':pop_configured()}})
        if (path, method) in {('/api/state','PUT'),('/api/mail/send','POST'),('/api/mail/resolve','POST')}:
            if environ.get('HTTP_X_ZHKH_REQUEST')!='1' or environ.get('CONTENT_TYPE','').split(';')[0]!='application/json':return respond(start_response,'403 Forbidden',{'error':'Запрос отклонён'})
            try:length=int(environ.get('CONTENT_LENGTH') or '0')
            except ValueError:length=0
            if not 0<length<=MAX_BODY:return respond(start_response,'413 Payload Too Large',{'error':'Размер базы превышает 24 МБ либо запрос пуст'})
            data=json.loads(environ['wsgi.input'].read(length))
            if not isinstance(data,dict):raise ValueError('Некорректный запрос')
            if path=='/api/mail/send':
                return respond(start_response,'200 OK',deliver(data))
            if path=='/api/mail/resolve':
                return respond(start_response,'200 OK',resolve_draft(data))
            rev=write_state(data.get('state'),data.get('revision'))
            return respond(start_response,'200 OK',{'revision':rev})
        return respond(start_response,'404 Not Found',{'error':'Страница не найдена'})
    except DeliveryError as exc:return respond(start_response,'502 Bad Gateway',{'error':str(exc)})
    except Conflict as exc:return respond(start_response,'409 Conflict',{'error':str(exc)})
    except (ValueError,KeyError,TypeError,sqlite3.IntegrityError) as exc:return respond(start_response,'400 Bad Request',{'error':'Некорректные данные: '+str(exc)})
    except Exception:
        logging.exception('Request failed');return respond(start_response,'500 Internal Server Error',{'error':'Ошибка сервера. Данные не сохранены.'})

if __name__=='__main__':
    # Only for a local preview; public deployment uses Gunicorn + systemd.
    with make_server('127.0.0.1',int(os.environ.get('PORT','8080')),application) as server:
        print('http://127.0.0.1:'+str(server.server_port),flush=True);server.serve_forever()
