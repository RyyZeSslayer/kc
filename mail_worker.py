"""Download incoming POP3 mail and turn its subject into a privacy-safe request."""
import argparse
from contextlib import closing
import datetime as dt
from email import policy
from email.parser import BytesParser
import hashlib
import logging
import os
import poplib
import re
import ssl
import time

from db import Conflict, connect, initialize, read_snapshot, replace

MAX_MESSAGE_BYTES = 2_000_000
BATCH_SIZE = 25
RULES = (
    ('Отопление', r'отоплен|батаре|радиатор'),
    ('Канализация', r'канализац|сток'),
    ('Водоснабжение', r'водоснабжен|горяч[а-я]+ вод|холодн[а-я]+ вод|нет вод|прорыв труб'),
    ('Кровля', r'кровл|крыш'),
    ('Лифт', r'лифт'),
    ('Уборка', r'уборк|гряз|мусор'),
    ('Электроснабжение', r'электр|освещен|нет свет'),
    ('Содержание дома', r'подъезд|фасад|двер|домофон|подвал'),
)

def local_stamp():
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=2))).isoformat(timespec='seconds')[:19]

def normalize(text):
    return ' '.join(text.casefold().replace('ё', 'е').split())

def subject_matches(subject, phrase):
    return bool(re.search(r'(?<!\w)' + re.escape(normalize(phrase)) + r'(?!\w)', subject))

def classify(subject):
    category = next((name for name, pattern in RULES if re.search(pattern, subject)), 'Другое')
    if category == 'Другое':
        return category, 'Тема письма не распознана. Уточните суть проблемы по входящему письму.'
    if re.search(r'\b(не работает|неработа[а-я]+|сломал[а-я]+|нет|отсутств[а-я]+|отключ[а-я]+)\b', subject):
        return category, f'{category}: сообщается об отключении, отсутствии или неисправности.'
    if re.search(r'тече?т|протеч|затоп', subject):
        return category, f'{category}: сообщается о протечке или затоплении.'
    return category, f'Поступило сообщение о проблеме по категории «{category}».'

def identify_building(state, subject):
    matches = [
        building for building in state['buildings']
        if subject_matches(subject, building['address'])
        and not re.search(re.escape(normalize(building['address'])) + r'\s*/\s*\d', subject)
    ]
    if len(matches) > 1:
        cities = {territory['id']: territory['city'] for territory in state['territories']}
        matches = [building for building in matches if subject_matches(subject, cities[building['territoryId']])]
    return matches[0] if len(matches) == 1 else None

def make_appeal(state, draft, building, category, description):
    citizen_id = 'pop-' + draft['id']
    number = max((int(m[1]) for a in state['appeals']
                  if (m := re.fullmatch(r'ЖКХ-(\d+)', a['id']))), default=1000) + 1
    appeal_id = f'ЖКХ-{number}'
    state['citizens'].append({
        'id': citizen_id, 'name': 'Анонимный заявитель', 'email': '', 'phone': '', 'apartment': '',
    })
    state['appeals'].insert(0, {
        'id': appeal_id, 'buildingId': building['id'], 'citizenId': citizen_id,
        'category': category, 'description': description, 'publicDescription': description,
        'source': 'Электронная почта', 'createdAt': draft['receivedAt'][:10],
        'stage': 'new', 'inspectorId': None, 'assignedAt': None, 'knmDue': None,
        'recipients': {
            key: {'orgId': building[key + 'Id'], 'sentAt': None, 'dueAt': None,
                  'response': 'pending', 'replyAt': None, 'replyText': ''}
            for key in ('uk', 'omsu')
        },
        'history': [{'at': draft['receivedAt'], 'text': 'Обращение получено по электронной почте'}],
        'attachments': [], 'outcome': None, 'notes': '',
    })
    state['notifications'].insert(0, {
        'id': citizen_id, 'recipient': 'admin', 'appealId': appeal_id,
        'text': 'Поступило новое обращение по электронной почте',
        'at': draft['receivedAt'], 'read': False,
    })
    return appeal_id

def import_message(message_id, raw):
    message = BytesParser(policy=policy.default).parsebytes(raw, headersonly=True)
    subject = normalize(str(message.get('Subject', '')))
    category, description = classify(subject)
    draft = {'id': message_id, 'category': category, 'description': description,
             'receivedAt': local_stamp()}
    with closing(connect()) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        if not conn.execute('INSERT OR IGNORE INTO pop_receipts VALUES (?)', (message_id,)).rowcount:
            return False
        snapshot = read_snapshot(conn)
        state = snapshot['state']
        building = identify_building(state, subject)
        if building and category != 'Другое':
            make_appeal(state, draft, building, category, description)
        else:
            draft['buildingId'] = building['id'] if building else None
            state['meta'].setdefault('mailInbox', []).insert(0, draft)
        replace(conn, state, snapshot['revision'] + 1)
    return True

def resolve_draft(request):
    with closing(connect()) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        snapshot = read_snapshot(conn)
        if request.get('revision') != snapshot['revision']:
            raise Conflict('Данные изменились. Обновите страницу и повторите действие.')
        state = snapshot['state']
        inbox = state['meta'].get('mailInbox', [])
        draft = next((item for item in inbox if item['id'] == request.get('id')), None)
        building = next((item for item in state['buildings'] if item['id'] == request.get('buildingId')), None)
        category = request.get('category')
        if not draft or not building or category not in {name for name, _ in RULES} | {'Другое'}:
            raise ValueError('Выберите входящее письмо, дом из справочника и категорию.')
        description = draft['description'] if category == draft['category'] else f'Поступило сообщение о проблеме по категории «{category}».'
        if category == 'Другое':
            description = 'Поступило обращение. Администратор проверил тему письма.'
        appeal_id = make_appeal(state, draft, building, category, description)
        inbox.remove(draft)
        snapshot['revision'] += 1
        replace(conn, state, snapshot['revision'])
    return {**snapshot, 'appealId': appeal_id}

def pop_configured():
    return all(os.environ.get(name) for name in ('ZHKH_POP_HOST', 'ZHKH_POP_USER', 'ZHKH_POP_PASSWORD'))

def poll():
    host = os.environ['ZHKH_POP_HOST']
    port = int(os.environ.get('ZHKH_POP_PORT', '995'))
    user = os.environ['ZHKH_POP_USER']
    namespace = f'{host.lower()}:{port}:{user}:'.encode()
    client = poplib.POP3_SSL(host, port, timeout=15, context=ssl.create_default_context())
    try:
        client.user(user)
        client.pass_(os.environ['ZHKH_POP_PASSWORD'])
        _, listed, _ = client.uidl()
        _, sizes, _ = client.list()
        sizes = dict(line.split() for line in sizes)
        with closing(connect()) as conn:
            seen = {row[0] for row in conn.execute('SELECT id FROM pop_receipts')}
        imported = 0
        processed = 0
        for line in listed:
            number, uidl = line.split()
            message_id = hashlib.sha256(namespace + uidl).hexdigest()
            if message_id in seen:
                continue
            if processed >= BATCH_SIZE:
                break
            processed += 1
            if int(sizes[number]) > MAX_MESSAGE_BYTES:
                with closing(connect()) as conn, conn:
                    conn.execute('INSERT OR IGNORE INTO pop_receipts VALUES (?)', (message_id,))
                logging.warning('Пропущено POP3-письмо больше 2 МБ.')
                continue
            _, lines, _ = client.retr(int(number))
            imported += import_message(message_id, b'\r\n'.join(lines))
        return imported
    finally:
        try:
            client.quit()
        except (OSError, poplib.error_proto):
            client.close()

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--watch', action='store_true', help='проверять почту каждую минуту')
    args = parser.parse_args()
    if not pop_configured():
        if args.watch:
            parser.exit(2, 'Задайте ZHKH_POP_HOST, ZHKH_POP_USER и ZHKH_POP_PASSWORD.\n')
        return
    initialize()
    while True:
        try:
            print(f'Новых писем обработано: {poll()}', flush=True)
        except (OSError, poplib.error_proto, ValueError, KeyError) as exc:
            logging.error('Не удалось проверить POP3 (%s).', type(exc).__name__)
            if not args.watch:
                raise SystemExit(1) from None
        if not args.watch:
            break
        time.sleep(60)

if __name__ == '__main__':
    main()
