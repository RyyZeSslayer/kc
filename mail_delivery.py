"""Authenticated, explicitly confirmed SMTP delivery with a SQLite journal."""
import base64
import binascii
from contextlib import closing
from email.message import EmailMessage
from email.utils import make_msgid
import os
import re
import smtplib
import ssl

from db import Conflict, connect, read_snapshot, replace, validate

TYPES = {'uk', 'omsu', 'prescription', 'notice', 'citizen'}
EXTERNAL = {'uk', 'omsu', 'prescription'}
ADDRESS = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
PRIVATE_PATTERNS = (
    r'[\w.+-]+@[\w.-]+\.[a-zа-я]{2,}',
    r'(?:\+?7|8)[\s(.-]*\d{3}[\s).-]*\d{3}[\s.-]*\d{2}[\s.-]*\d{2}',
    r'(?:квартир[аы]?|кв\.)\s*[:№]?\s*\d+[а-яa-z]?',
    r'(?:паспорт|снилс|инн)\s*[:№]?\s*[\d\s-]{6,}',
)

class DeliveryError(Exception):
    """The SMTP message was rejected or the outcome could not be confirmed."""

def smtp_configured():
    return bool(os.environ.get('ZHKH_SMTP_HOST') and os.environ.get('ZHKH_SMTP_FROM'))

def contains_private_data(text, citizen):
    name = citizen.get('name', '')
    values = (name, citizen.get('email', ''), citizen.get('phone', ''), *name.split())
    return any(len(value) > 2 and value.casefold() in text.casefold() for value in values) or any(
        re.search(pattern, text, re.IGNORECASE) for pattern in PRIVATE_PATTERNS
    )

def build_message(letter, sender):
    recipient = letter.get('to', '')
    if not ADDRESS.fullmatch(sender) or not isinstance(recipient, str) or not ADDRESS.fullmatch(recipient):
        raise ValueError('Укажите один корректный адрес отправителя и получателя.')
    if recipient.lower().endswith(('.invalid', '.test', '.example', '.localhost')):
        raise ValueError('Укажите действующий адрес получателя. В справочнике демонстрационные адреса.')
    subject = letter.get('subject')
    body = letter.get('body')
    if not isinstance(subject, str) or not subject.strip() or len(subject) > 500 or '\n' in subject or '\r' in subject:
        raise ValueError('Укажите тему письма в одну строку (до 500 символов).')
    if not isinstance(body, str) or not body.strip() or len(body) > 200_000:
        raise ValueError('Укажите текст письма (до 200 000 символов).')
    message = EmailMessage()
    message['From'] = sender
    message['To'] = recipient
    message['Subject'] = subject
    message['Message-ID'] = make_msgid(domain=sender.rsplit('@', 1)[1])
    message.set_content(body)
    total_size = 0
    for attachment in letter['attachments']:
        if not isinstance(attachment, dict):
            raise ValueError('Некорректное вложение.')
        name = attachment.get('name')
        url = attachment.get('data')
        if not isinstance(name, str) or not name.strip() or '\r' in name or '\n' in name:
            raise ValueError('Некорректное имя вложения.')
        if not isinstance(url, str) or not re.match(r'^data:[^,]*;base64,', url):
            raise ValueError('Некорректные данные вложения.')
        try:
            content = base64.b64decode(url.split(',', 1)[1], validate=True)
        except binascii.Error:
            raise ValueError('Некорректные данные вложения.') from None
        total_size += len(content)
        if total_size > 750_000:
            raise ValueError('Общий размер вложений превышает 750 КБ.')
        message.add_attachment(content, maintype='application', subtype='octet-stream', filename=name)
    return message

def open_smtp():
    host = os.environ['ZHKH_SMTP_HOST']
    mode = os.environ.get('ZHKH_SMTP_TLS', 'starttls').lower()
    if mode not in {'starttls', 'implicit'}:
        raise ValueError('Допустимые режимы ZHKH_SMTP_TLS: starttls и implicit.')
    port = int(os.environ.get('ZHKH_SMTP_PORT', '465' if mode == 'implicit' else '587'))
    user = os.environ.get('ZHKH_SMTP_USER')
    password = os.environ.get('ZHKH_SMTP_PASSWORD')
    if bool(user) != bool(password):
        raise ValueError('Укажите одновременно SMTP-логин и пароль.')
    context = ssl.create_default_context()
    if mode == 'implicit':
        client = smtplib.SMTP_SSL(host, port, timeout=12, context=context)
    else:
        client = smtplib.SMTP(host, port, timeout=12)
    try:
        if mode == 'starttls':
            client.starttls(context=context)
        if user:
            client.login(user, password)
        return client
    except Exception:
        client.close()
        raise

def prepare_letter(request, snapshot):
    state = request['state']
    validate(state)
    previous = snapshot['state']
    old_letters = {letter['id']: letter for letter in previous['letters']}
    letters = {letter['id']: letter for letter in state['letters']}
    letter_id = request['letterId']
    if set(letters) != old_letters.keys() | {letter_id} or any(letters[key] != value for key, value in old_letters.items()):
        raise Conflict('Журнал писем изменился. Обновите страницу.')
    letter = letters[letter_id]
    kind = letter.get('type')
    appeal = next((item for item in previous['appeals'] if item['id'] == letter['appealId']), None)
    if not appeal or kind not in TYPES:
        raise ValueError('Не найдена заявка или неизвестен тип письма.')
    if (kind in {'uk', 'omsu'} and appeal['recipients'][kind].get('sentAt')) or (kind == 'citizen' and appeal['stage'] != 'ready'):
        raise Conflict('Это письмо уже отправлено или обращение изменилось.')
    if kind in EXTERNAL:
        citizen = next(item for item in previous['citizens'] if item['id'] == appeal['citizenId'])
        if request.get('privacyConfirmed') is not True:
            raise ValueError('Подтвердите обезличивание письма и вложений.')
        if letter.get('to', '').casefold() == citizen.get('email', '').casefold() or any(
            contains_private_data(letter.get(field, ''), citizen) for field in ('subject', 'body')
        ):
            raise ValueError('В письме обнаружены возможные персональные данные заявителя.')
    return letter, f"{appeal['id']}:{kind}"

def deliver(request):
    if not smtp_configured():
        raise ValueError('SMTP не настроен.')
    letter_id = request.get('letterId')
    if not isinstance(letter_id, str) or not re.fullmatch(r'l-[a-z0-9-]{1,70}', letter_id):
        raise ValueError('Некорректный идентификатор письма.')
    with closing(connect()) as conn:
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            snapshot = read_snapshot(conn)
            existing = conn.execute('SELECT status FROM smtp_attempts WHERE id = ?', (letter_id,)).fetchone()
            if existing and existing[0] == 'sent':
                return {'revision': snapshot['revision'], 'state': snapshot['state']}
            if existing:
                raise Conflict('Статус отправки не подтверждён. Сначала проверьте журнал почтового сервера.')
            if request.get('revision') != snapshot['revision']:
                raise Conflict('Данные изменились. Обновите страницу и повторите действие.')
            letter, scope = prepare_letter(request, snapshot)
            message = build_message(letter, os.environ['ZHKH_SMTP_FROM'])
            if not conn.execute('INSERT OR IGNORE INTO smtp_attempts VALUES (?, ?, ?)',
                                (letter_id, scope, 'pending')).rowcount:
                raise Conflict('Отправка уже начата или её статус требует проверки в журнале почтового сервера.')

        safe_to_retry = True
        try:
            with closing(open_smtp()) as client, conn:
                conn.execute('BEGIN IMMEDIATE')
                revision = conn.execute('SELECT revision FROM state_meta WHERE id=1').fetchone()[0]
                if revision != snapshot['revision']:
                    raise Conflict('Данные изменились во время подключения к SMTP. Обновите страницу.')
                letter['delivery'] = 'smtp'
                replace(conn, request['state'], revision + 1)
                safe_to_retry = False
                try:
                    client.send_message(message)
                except (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused,
                        smtplib.SMTPDataError, smtplib.SMTPHeloError):
                    safe_to_retry = True
                    raise
                conn.execute("UPDATE smtp_attempts SET status = 'sent' WHERE id = ?", (letter_id,))
        except (OSError, smtplib.SMTPException):
            if safe_to_retry:
                raise DeliveryError('SMTP не принял письмо. Проверьте адрес и настройки почты.') from None
            raise DeliveryError('SMTP не подтвердил отправку. Проверьте журнал почтового сервера перед повтором.') from None
        finally:
            if safe_to_retry:
                with conn:
                    conn.execute('BEGIN IMMEDIATE')
                    conn.execute("DELETE FROM smtp_attempts WHERE id = ? AND status = 'pending'", (letter_id,))
    return {'revision': revision + 1, 'state': request['state']}
