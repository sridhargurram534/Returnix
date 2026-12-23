"""ShelfSense library API: Flask + SQLite with deterministic circulation rules."""
from __future__ import annotations

import os
import json
import sqlite3
import base64
import hashlib
import html
import mimetypes
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from flask import Flask, Response, jsonify, request, send_file
from flask_cors import CORS
from werkzeug.utils import secure_filename

ROOT = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get("SHELF_DB", ROOT / "instance" / "shelfsense.db"))
DB_PATH.parent.mkdir(parents=True, exist_ok=True)
app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 10 * 1024 * 1024
CORS(app, resources={r"/api/*": {"origins": "*"}})
ALLOWED_IMAGE_TYPES = {'image/jpeg', 'image/png', 'image/webp'}


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS members (
          id INTEGER PRIMARY KEY, name TEXT NOT NULL, member_type TEXT NOT NULL CHECK(member_type IN ('Student','Faculty','Public')),
          active INTEGER NOT NULL DEFAULT 1, balance_cents INTEGER NOT NULL DEFAULT 0,
          email TEXT NOT NULL DEFAULT '', phone TEXT NOT NULL DEFAULT '', program TEXT NOT NULL DEFAULT '', demo_profile INTEGER NOT NULL DEFAULT 1,
          email_reminders_enabled INTEGER NOT NULL DEFAULT 0, sms_reminders_enabled INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS books (
          id INTEGER PRIMARY KEY, title TEXT NOT NULL, author TEXT NOT NULL, subject TEXT NOT NULL DEFAULT '',
          isbn TEXT DEFAULT '', price_cents INTEGER NOT NULL DEFAULT 250000,
          first_publish_year INTEGER, source_key TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS copies (
          id INTEGER PRIMARY KEY, book_id INTEGER NOT NULL REFERENCES books(id), code TEXT NOT NULL UNIQUE,
          rack_slot TEXT NOT NULL, condition TEXT NOT NULL DEFAULT 'good', available INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS loans (
          id INTEGER PRIMARY KEY, copy_id INTEGER NOT NULL REFERENCES copies(id), member_id INTEGER NOT NULL REFERENCES members(id),
          issued_on TEXT NOT NULL, due_on TEXT NOT NULL, returned_on TEXT, status TEXT NOT NULL DEFAULT 'On loan',
          fine_cents INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS audit_log (
          id INTEGER PRIMARY KEY, action TEXT NOT NULL, actor TEXT NOT NULL DEFAULT 'Library staff', details TEXT NOT NULL,
          created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS holidays (day TEXT PRIMARY KEY, label TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS waitlist (id INTEGER PRIMARY KEY, book_id INTEGER NOT NULL REFERENCES books(id), member_id INTEGER NOT NULL REFERENCES members(id), created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(book_id,member_id));
        CREATE TABLE IF NOT EXISTS return_inspections (
          id INTEGER PRIMARY KEY, loan_id INTEGER NOT NULL REFERENCES loans(id), copy_id INTEGER NOT NULL REFERENCES copies(id),
          member_id INTEGER NOT NULL REFERENCES members(id), image_name TEXT NOT NULL, image_mime TEXT NOT NULL,
          image_size INTEGER NOT NULL, image_sha256 TEXT NOT NULL, storage_backend TEXT NOT NULL, storage_key TEXT NOT NULL,
          provider TEXT NOT NULL DEFAULT '', model TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'needs_review',
          damage_type TEXT NOT NULL DEFAULT 'unknown', damage_percent REAL NOT NULL DEFAULT 0,
          confidence REAL NOT NULL DEFAULT 0, summary TEXT NOT NULL DEFAULT '', analysis_error TEXT NOT NULL DEFAULT '',
          approved_damage_percent REAL, approved_fine_cents INTEGER NOT NULL DEFAULT 0,
          reviewed_at TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS reminder_log (
          id INTEGER PRIMARY KEY, loan_id INTEGER NOT NULL REFERENCES loans(id), member_id INTEGER NOT NULL REFERENCES members(id),
          channel TEXT NOT NULL CHECK(channel IN ('email','sms')), kind TEXT NOT NULL, reminder_date TEXT NOT NULL,
          status TEXT NOT NULL, provider_message_id TEXT NOT NULL DEFAULT '', error TEXT NOT NULL DEFAULT '',
          created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(loan_id,channel,kind,reminder_date)
        );
        CREATE INDEX IF NOT EXISTS idx_loans_status_due ON loans(status,due_on);
        CREATE INDEX IF NOT EXISTS idx_books_title ON books(title);
        CREATE INDEX IF NOT EXISTS idx_inspections_loan ON return_inspections(loan_id,created_at);
        CREATE INDEX IF NOT EXISTS idx_reminder_log_created ON reminder_log(created_at);
        """)
        existing_member_columns={r['name'] for r in db.execute('PRAGMA table_info(members)')}
        for column, definition in [('email',"TEXT NOT NULL DEFAULT ''"),('phone',"TEXT NOT NULL DEFAULT ''"),('program',"TEXT NOT NULL DEFAULT ''"),('demo_profile','INTEGER NOT NULL DEFAULT 1')]:
            if column not in existing_member_columns: db.execute(f'ALTER TABLE members ADD COLUMN {column} {definition}')
        for column in ('email_reminders_enabled', 'sms_reminders_enabled'):
            if column not in existing_member_columns: db.execute(f'ALTER TABLE members ADD COLUMN {column} INTEGER NOT NULL DEFAULT 0')
        existing_book_columns={r['name'] for r in db.execute('PRAGMA table_info(books)')}
        if 'first_publish_year' not in existing_book_columns: db.execute('ALTER TABLE books ADD COLUMN first_publish_year INTEGER')
        if 'source_key' not in existing_book_columns: db.execute("ALTER TABLE books ADD COLUMN source_key TEXT NOT NULL DEFAULT ''")
        if db.execute("SELECT COUNT(*) FROM books").fetchone()[0] == 0:
            books = [
              (101, 'Introduction to Algorithms', 'Cormen, Leiserson et al.', 'Computer science', '', 680000),
              (204, 'The Design of Everyday Things', 'Don Norman', 'Design', '', 380000),
              (332, 'The Pragmatic Programmer', 'David Thomas', 'Computer science', '', 420000),
              (87, 'A Brief History of Time', 'Stephen Hawking', 'Science', '', 300000),
              (410, 'The Left Hand of Darkness', 'Ursula K. Le Guin', 'Fiction', '', 320000),
              (502, 'Research Methods in Education', 'Louis Cohen', 'Education', '', 540000),
            ]
            db.executemany("INSERT INTO books(id,title,author,subject,isbn,price_cents) VALUES(?,?,?,?,?,?)", books)
            members = [(1,'Aarav Sharma','Student',1,0),(2,'Meera Iyer','Faculty',1,0),(3,'Kabir Patel','Public',1,0),(4,'Nisha Rao','Student',1,0),(5,'Ravi Kumar','Student',1,0)]
            db.executemany("INSERT INTO members(id,name,member_type,active,balance_cents) VALUES(?,?,?,?,?)", members)
            copies = [(1,204,'LIB-204-1','DES-02-A1','good',0),(2,101,'LIB-101-2','CS-01-B2','good',0),(3,332,'LIB-332-1','CS-02-A3','good',0),(4,87,'LIB-087-3','SCI-01-C1','good',0),(5,101,'LIB-101-1','CS-01-B1','good',1),(6,410,'LIB-410-1','FIC-03-A1','good',1),(7,502,'LIB-502-1','EDU-02-B1','good',1)]
            db.executemany("INSERT INTO copies VALUES(?,?,?,?,?,?)", copies)
            today = date.today()
            loans = [(1,1,today.isoformat(),(today+timedelta(days=0)).isoformat(),'On loan'),(2,2,(today-timedelta(days=2)).isoformat(),(today+timedelta(days=3)).isoformat(),'On loan'),(3,3,(today-timedelta(days=3)).isoformat(),(today+timedelta(days=4)).isoformat(),'On loan'),(4,4,(today-timedelta(days=16)).isoformat(),(today-timedelta(days=2)).isoformat(),'Overdue')]
            db.executemany("INSERT INTO loans(copy_id,member_id,issued_on,due_on,status) VALUES(?,?,?,?,?)", loans)
            db.execute("INSERT INTO waitlist(book_id,member_id) VALUES(101,5)")
        # Expand the five seed records to a realistic 200-person synthetic cohort.
        first_names=['Aarav','Aanya','Aditya','Anika','Arjun','Diya','Ishaan','Kavya','Meera','Nisha','Ravi','Rohan','Sana','Vihaan','Zoya','Kabir','Mira','Dev','Ira','Neil']
        last_names=['Sharma','Iyer','Patel','Rao','Kumar','Nair','Reddy','Menon','Das','Mehta','Singh','Kapoor','Joshi','Verma','Gupta','Bose','Khan','Pillai','Malhotra','Sen']
        programs=['Computer Science','Literature','Business','Mechanical Engineering','Biology','Design','Education','Mathematics','Public Reading']
        have=db.execute('SELECT COUNT(*) FROM members').fetchone()[0]
        next_member=db.execute('SELECT COALESCE(MAX(id),0)+1 FROM members').fetchone()[0]
        synthetic=[]
        for index in range(max(0,200-have)):
            n=next_member+index
            name=f'{first_names[(n*7)%len(first_names)]} {last_names[(n*11)%len(last_names)]}'
            member_type=['Student','Faculty','Public'][n%3]
            name=f'{name} {n:03d}'
            synthetic.append((n,name,member_type,1,0,f'reader{n:03d}@demo.shelfsense.local',f'+91 90000 {n:05d}',programs[(n*3)%len(programs)],1))
        if synthetic: db.executemany('INSERT INTO members(id,name,member_type,active,balance_cents,email,phone,program,demo_profile) VALUES(?,?,?,?,?,?,?,?,?)',synthetic)
        # Keep an offline Open Library snapshot available for search and prototype forms.
        catalogue_path=ROOT/'seed_catalog.json'
        if catalogue_path.exists():
            current=db.execute('SELECT COUNT(*) FROM books').fetchone()[0]
            if current<506:
                catalog=json.loads(catalogue_path.read_text(encoding='utf-8'))
                next_book=db.execute('SELECT COALESCE(MAX(id),0)+1 FROM books').fetchone()[0]
                for offset,item in enumerate(catalog):
                    book_id=next_book+offset
                    if db.execute('SELECT 1 FROM books WHERE title=? AND author=?',(item['title'],item['author'])).fetchone(): continue
                    subject=(item.get('subject') or 'General')
                    price=250000
                    db.execute('INSERT INTO books(id,title,author,subject,isbn,price_cents,first_publish_year,source_key) VALUES(?,?,?,?,?,?,?,?)',(book_id,item['title'],item['author'],subject,item.get('isbn',''),price,item.get('year'),item.get('source_key','')))
                    rack=''.join(ch for ch in subject.upper() if ch.isalnum())[:3] or 'GEN'
                    code=f'CAT-{book_id:04d}-1'
                    db.execute('INSERT OR IGNORE INTO copies(book_id,code,rack_slot,condition,available) VALUES(?,?,?,?,1)',(book_id,code,f'{rack}-{(book_id//40)+1:02d}-{book_id%40+1:02d}','good'))
            # Backfill metadata on catalog rows from the saved Open Library snapshot.
            for item in json.loads(catalogue_path.read_text(encoding='utf-8')):
                db.execute('UPDATE books SET first_publish_year=COALESCE(first_publish_year,?),source_key=CASE WHEN source_key=\'\' THEN ? ELSE source_key END WHERE title=? AND author=?',(item.get('year'),item.get('source_key',''),item['title'],item['author']))


def loan_dict(row: sqlite3.Row) -> dict[str, Any]:
    due = date.fromisoformat(row['due_on'])
    today = date.today()
    status = 'Returned' if row['returned_on'] else ('Due today' if due == today else ('Overdue' if due < today else 'On loan'))
    return {'id': row['id'], 'title': row['title'], 'author': row['author'], 'member': row['member'], 'due': 'Returned' if row['returned_on'] else ('Today' if due == today else (f"{(due-today).days} days overdue" if due < today else due.strftime('%b %d, %Y'))), 'due_on': row['due_on'], 'state': status, 'tone': {'Due today':'amber','Overdue':'red','Returned':'green','On loan':'blue'}[status], 'code': row['code'], 'price_cents': row['price_cents'], 'fine_cents': row['fine_cents']}


def select_loans(db: sqlite3.Connection, q: str = '', status: str = '') -> list[dict[str, Any]]:
    sql = """SELECT l.*,b.title,b.author,b.price_cents,c.code,m.name AS member FROM loans l
      JOIN copies c ON c.id=l.copy_id JOIN books b ON b.id=c.book_id JOIN members m ON m.id=l.member_id
      WHERE 1=1"""
    params: list[Any] = []
    if q:
        sql += " AND (b.title LIKE ? OR b.author LIKE ? OR c.code LIKE ? OR m.name LIKE ?)"
        params.extend([f'%{q}%'] * 4)
    sql += " ORDER BY CASE WHEN l.returned_on IS NULL THEN 0 ELSE 1 END, l.due_on"
    rows = [loan_dict(row) for row in db.execute(sql, params).fetchall()]
    return [row for row in rows if not status or row['state'] == status]


def save_inspection_image(loan_id: int, filename: str, mime_type: str, image_bytes: bytes) -> tuple[str, str]:
    safe_name = secure_filename(filename) or 'return-photo'
    suffix = Path(safe_name).suffix.lower()
    if suffix not in {'.jpg', '.jpeg', '.png', '.webp'}:
        suffix = {'image/jpeg': '.jpg', 'image/png': '.png', 'image/webp': '.webp'}[mime_type]
    object_key = f'loans/{loan_id}/{uuid.uuid4().hex}{suffix}'
    supabase_url = os.environ.get('SUPABASE_URL', '').rstrip('/')
    service_key = os.environ.get('SUPABASE_SERVICE_ROLE_KEY', '')
    if supabase_url and service_key:
        bucket = os.environ.get('SUPABASE_STORAGE_BUCKET', 'return-inspections').strip('/')
        encoded_key = urllib.parse.quote(object_key, safe='/')
        url = f'{supabase_url}/storage/v1/object/{urllib.parse.quote(bucket)}/{encoded_key}'
        req = urllib.request.Request(url, data=image_bytes, method='POST', headers={
            'Authorization': f'Bearer {service_key}', 'apikey': service_key,
            'Content-Type': mime_type, 'x-upsert': 'false',
        })
        try:
            with urllib.request.urlopen(req, timeout=30) as response:
                if response.status not in (200, 201): raise RuntimeError('Supabase Storage rejected the image upload')
            return 'supabase', f'{bucket}/{object_key}'
        except urllib.error.HTTPError as exc:
            detail = exc.read(300).decode('utf-8', errors='replace')
            raise RuntimeError(f'Supabase Storage upload failed ({exc.code}): {detail}') from exc
    photo_dir = ROOT / 'instance' / 'return_photos' / f'loan-{loan_id}'
    photo_dir.mkdir(parents=True, exist_ok=True)
    local_path = photo_dir / object_key.rsplit('/', 1)[-1]
    local_path.write_bytes(image_bytes)
    return 'local', str(local_path.relative_to(ROOT))


def inspect_damage(image_bytes: bytes, mime_type: str, price_cents: int) -> dict[str, Any]:
    api_key = os.environ.get('OPENAI_API_KEY', '').strip()
    if not api_key:
        return {'status': 'needs_review', 'provider': '', 'model': '', 'damage_type': 'unknown', 'damage_percent': 0.0, 'confidence': 0.0, 'summary': '', 'analysis_error': 'OpenAI vision is not configured. The photo is saved for staff review.'}
    model = os.environ.get('OPENAI_VISION_MODEL', 'gpt-4o-mini').strip()
    data_url = f'data:{mime_type};base64,{base64.b64encode(image_bytes).decode("ascii")}'
    prompt = (
        'Inspect this book-return photo for physical damage to the book only. Ignore ordinary shelf wear. '
        'Estimate the damaged share of the replacement value from 0 to 100. Do not claim certainty from a partial photo. '
        'Return JSON only with keys damage_type (none, cover, water, pages, binding, other, unknown), '
        'damage_percent (number 0-100), confidence (number 0-1), and summary (one short evidence-based sentence). '
        f'The book reference price is {price_cents / 100:.2f}; do not calculate a currency fine.'
    )
    payload = {'model': model, 'messages': [{'role': 'user', 'content': [
        {'type': 'text', 'text': prompt}, {'type': 'image_url', 'image_url': {'url': data_url, 'detail': 'high'}},
    ]}], 'response_format': {'type': 'json_object'}, 'temperature': 0}
    req = urllib.request.Request('https://api.openai.com/v1/chat/completions', data=json.dumps(payload).encode('utf-8'), method='POST', headers={
        'Authorization': f'Bearer {api_key}', 'Content-Type': 'application/json',
    })
    try:
        with urllib.request.urlopen(req, timeout=60) as response:
            body = json.loads(response.read().decode('utf-8'))
        result = json.loads(body['choices'][0]['message']['content'])
        percent = max(0.0, min(100.0, float(result.get('damage_percent', 0))))
        confidence = max(0.0, min(1.0, float(result.get('confidence', 0))))
        damage_type = str(result.get('damage_type', 'unknown')).lower()
        if damage_type not in {'none', 'cover', 'water', 'pages', 'binding', 'other', 'unknown'}: damage_type = 'unknown'
        return {'status': 'needs_review', 'provider': 'openai', 'model': model, 'damage_type': damage_type,
                'damage_percent': round(percent, 1), 'confidence': round(confidence, 3),
                'summary': str(result.get('summary', 'Review the image and adjust the estimate if needed.'))[:500], 'analysis_error': ''}
    except (urllib.error.URLError, urllib.error.HTTPError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        return {'status': 'needs_review', 'provider': 'openai', 'model': model, 'damage_type': 'unknown',
                'damage_percent': 0.0, 'confidence': 0.0, 'summary': '',
                'analysis_error': f'Vision analysis did not finish ({type(exc).__name__}). Review the photo manually.'}


def reminder_kind(due_on: str, today: date) -> str | None:
    due = date.fromisoformat(due_on)
    if due == today + timedelta(days=2): return 'due_in_2_days'
    if due == today: return 'due_today'
    if due < today: return 'overdue_daily'
    return None


def reminder_providers() -> dict[str, bool]:
    return {
        'email': bool(os.environ.get('RESEND_API_KEY') and os.environ.get('REMINDER_FROM_EMAIL')),
        'sms': bool(os.environ.get('TWILIO_ACCOUNT_SID') and os.environ.get('TWILIO_AUTH_TOKEN') and (os.environ.get('TWILIO_FROM_NUMBER') or os.environ.get('TWILIO_MESSAGING_SERVICE_SID'))),
    }


def reminder_candidates(db: sqlite3.Connection, today: date) -> list[dict[str, Any]]:
    rows = db.execute("""SELECT l.id AS loan_id,l.due_on,c.code,b.title,m.id AS member_id,m.name,m.email,m.phone,
      m.email_reminders_enabled,m.sms_reminders_enabled,m.demo_profile
      FROM loans l JOIN copies c ON c.id=l.copy_id JOIN books b ON b.id=c.book_id JOIN members m ON m.id=l.member_id
      WHERE l.returned_on IS NULL ORDER BY l.due_on,l.id""").fetchall()
    result = []
    for row in rows:
        kind = reminder_kind(row['due_on'], today)
        if not kind or row['demo_profile']: continue
        for channel, enabled, destination in (
            ('email', row['email_reminders_enabled'], row['email']),
            ('sms', row['sms_reminders_enabled'], row['phone']),
        ):
            if enabled and str(destination or '').strip():
                result.append({'loan_id': row['loan_id'], 'member_id': row['member_id'], 'member': row['name'],
                               'book': row['title'], 'code': row['code'], 'due_on': row['due_on'],
                               'channel': channel, 'kind': kind, 'reminder_date': today.isoformat(), 'destination': destination})
    return result


def send_reminder(candidate: dict[str, Any]) -> str:
    name = html.escape(str(candidate['member']))
    book = html.escape(str(candidate['book']))
    code = html.escape(str(candidate['code']))
    due_on = html.escape(str(candidate['due_on']))
    kind = candidate['kind']
    subject = {'due_in_2_days': f'Library reminder: {candidate["book"]} due in 2 days', 'due_today': f'Library reminder: {candidate["book"]} is due today', 'overdue_daily': f'Library reminder: {candidate["book"]} is overdue'}[kind]
    detail = {'due_in_2_days': f'is due in two days, on {due_on}', 'due_today': f'is due today, {due_on}', 'overdue_daily': f'was due on {due_on}'}[kind]
    message = f'Hello {candidate["member"]}, your copy {candidate["code"]} of {candidate["book"]} {detail}. Please contact the library if you need help.'
    if candidate['channel'] == 'email':
        payload = {'from': os.environ['REMINDER_FROM_EMAIL'], 'to': [candidate['destination']], 'subject': subject,
                   'html': f'<p>Hello {name},</p><p>Your copy <strong>{code}</strong> of <em>{book}</em> {html.escape(detail)}.</p><p>Please contact the library if you need help.</p>'}
        req = urllib.request.Request('https://api.resend.com/emails', data=json.dumps(payload).encode('utf-8'), method='POST', headers={
            'Authorization': f'Bearer {os.environ["RESEND_API_KEY"]}', 'Content-Type': 'application/json',
            'Idempotency-Key': f'shelfsense/{candidate["loan_id"]}/{kind}/{candidate["reminder_date"]}',
        })
        with urllib.request.urlopen(req, timeout=20) as response: result = json.loads(response.read().decode('utf-8') or '{}')
        return str(result.get('id', 'accepted'))
    account = os.environ['TWILIO_ACCOUNT_SID']
    auth = base64.b64encode(f'{account}:{os.environ["TWILIO_AUTH_TOKEN"]}'.encode('utf-8')).decode('ascii')
    form = {'To': candidate['destination'], 'Body': message}
    if os.environ.get('TWILIO_MESSAGING_SERVICE_SID'): form['MessagingServiceSid'] = os.environ['TWILIO_MESSAGING_SERVICE_SID']
    else: form['From'] = os.environ['TWILIO_FROM_NUMBER']
    url = f'https://api.twilio.com/2010-04-01/Accounts/{urllib.parse.quote(account)}/Messages.json'
    req = urllib.request.Request(url, data=urllib.parse.urlencode(form).encode('utf-8'), method='POST', headers={
        'Authorization': f'Basic {auth}', 'Content-Type': 'application/x-www-form-urlencoded',
    })
    with urllib.request.urlopen(req, timeout=20) as response: result = json.loads(response.read().decode('utf-8') or '{}')
    return str(result.get('sid', 'accepted'))


def dispatch_due_reminders() -> dict[str, Any]:
    providers = reminder_providers()
    sent = skipped = failed = blocked = 0
    today = date.today()
    with connect() as db:
        candidates = reminder_candidates(db, today)
        for item in candidates:
            if not providers[item['channel']]:
                blocked += 1
                continue
            previous = db.execute('SELECT id,status FROM reminder_log WHERE loan_id=? AND channel=? AND kind=? AND reminder_date=?',
                                  (item['loan_id'],item['channel'],item['kind'],item['reminder_date'])).fetchone()
            if previous and previous['status'] == 'sent':
                skipped += 1
                continue
            try:
                provider_id = send_reminder(item)
                if previous:
                    db.execute("UPDATE reminder_log SET status='sent',provider_message_id=?,error='',created_at=CURRENT_TIMESTAMP WHERE id=?", (provider_id,previous['id']))
                else:
                    db.execute("INSERT INTO reminder_log(loan_id,member_id,channel,kind,reminder_date,status,provider_message_id) VALUES(?,?,?,?,?,'sent',?)",
                               (item['loan_id'],item['member_id'],item['channel'],item['kind'],item['reminder_date'],provider_id))
                sent += 1
            except Exception as exc:
                error = f'{type(exc).__name__}: {str(exc)[:400]}'
                if previous:
                    db.execute("UPDATE reminder_log SET status='failed',error=?,created_at=CURRENT_TIMESTAMP WHERE id=?", (error,previous['id']))
                else:
                    db.execute("INSERT INTO reminder_log(loan_id,member_id,channel,kind,reminder_date,status,error) VALUES(?,?,?,?,?,'failed',?)",
                               (item['loan_id'],item['member_id'],item['channel'],item['kind'],item['reminder_date'],error))
                failed += 1
        return {'date': today.isoformat(), 'eligible': len(candidates), 'sent': sent, 'skipped': skipped, 'failed': failed,
                'blocked_by_configuration': blocked, 'providers': providers}


@app.get('/api/health')
def health():
    storage = 'Supabase Storage' if os.environ.get('SUPABASE_URL') and os.environ.get('SUPABASE_SERVICE_ROLE_KEY') else 'local files'
    return jsonify({'status': 'ok', 'service': 'ShelfSense', 'database': 'SQLite', 'image_storage': storage, 'vision': 'OpenAI' if os.environ.get('OPENAI_API_KEY') else 'manual review'})


@app.get('/api/dashboard')
def dashboard():
    with connect() as db:
        loans = select_loans(db)
        open_loans = [l for l in loans if l['state'] != 'Returned']
        due_today = sum(l['state'] == 'Due today' for l in loans)
        overdue = sum(l['state'] == 'Overdue' for l in loans)
        fine = db.execute("SELECT COALESCE(SUM(fine_cents),0) FROM loans WHERE returned_on IS NOT NULL").fetchone()[0]
        return jsonify({'books': db.execute('SELECT COUNT(*) FROM copies').fetchone()[0], 'titles': db.execute('SELECT COUNT(*) FROM books').fetchone()[0], 'on_loan': len(open_loans), 'copies': db.execute('SELECT COUNT(*) FROM copies').fetchone()[0], 'due_today': due_today, 'overdue': overdue, 'fines_cents': fine, 'members': db.execute('SELECT COUNT(*) FROM members').fetchone()[0], 'waiting': db.execute('SELECT COUNT(*) FROM waitlist').fetchone()[0], 'loans': loans[:20]})


@app.get('/api/loans')
def loans():
    with connect() as db:
        return jsonify({'loans': select_loans(db, request.args.get('q','').strip(), request.args.get('status','').strip())})


@app.get('/api/members')
def members():
    with connect() as db:
        q=request.args.get('q','').strip()
        page=max(1,request.args.get('page',1,type=int)); limit=min(100,max(1,request.args.get('limit',50,type=int)))
        count=db.execute("SELECT COUNT(*) FROM members WHERE active=1 AND (?='' OR name LIKE ? OR email LIKE ? OR program LIKE ?)",(q,f'%{q}%',f'%{q}%',f'%{q}%')).fetchone()[0]
        rows=db.execute("SELECT id,name,member_type,balance_cents,email,phone,program,demo_profile,email_reminders_enabled,sms_reminders_enabled FROM members WHERE active=1 AND (?='' OR name LIKE ? OR email LIKE ? OR program LIKE ?) ORDER BY name LIMIT ? OFFSET ?",(q,f'%{q}%',f'%{q}%',f'%{q}%',limit,(page-1)*limit)).fetchall()
        return jsonify({'members':[dict(row) for row in rows], 'total':count,'page':page,'pages':max(1,(count+limit-1)//limit)})


@app.post('/api/members')
def add_member():
    data=request.get_json(silent=True) or {}
    name=str(data.get('name','')).strip(); member_type=str(data.get('member_type','Student')).strip(); program=str(data.get('program','')).strip()
    if not name: return jsonify({'error':'Member name is required'}),400
    if member_type not in ('Student','Faculty','Public'): return jsonify({'error':'Choose Student, Faculty, or Public'}),400
    with connect() as db:
        email_opt_in = 0 if data.get('demo_profile') else int(bool(data.get('email_reminders_enabled')))
        sms_opt_in = 0 if data.get('demo_profile') else int(bool(data.get('sms_reminders_enabled')))
        cur=db.execute('INSERT INTO members(name,member_type,email,phone,program,demo_profile,email_reminders_enabled,sms_reminders_enabled) VALUES(?,?,?,?,?,0,?,?)',(name,member_type,str(data.get('email','')).strip(),str(data.get('phone','')).strip(),program,email_opt_in,sms_opt_in))
        db.execute('INSERT INTO audit_log(action,details) VALUES(?,?)',('add_member',f'Added {name} · {member_type}'))
        return jsonify({'id':cur.lastrowid,'name':name,'member_type':member_type,'program':program,'email_reminders_enabled':bool(email_opt_in),'sms_reminders_enabled':bool(sms_opt_in)}),201


@app.patch('/api/members/<int:member_id>/reminders')
def update_member_reminders(member_id: int):
    data = request.get_json(silent=True) or {}
    if 'email_reminders_enabled' not in data and 'sms_reminders_enabled' not in data:
        return jsonify({'error': 'Choose an email or SMS reminder preference to update'}), 400
    with connect() as db:
        member = db.execute('SELECT id,demo_profile FROM members WHERE id=? AND active=1', (member_id,)).fetchone()
        if not member: return jsonify({'error': 'Active member was not found'}), 404
        if member['demo_profile']:
            return jsonify({'error': 'Synthetic demo profiles cannot receive reminders. Add a real member profile first.'}), 409
        current = db.execute('SELECT email_reminders_enabled,sms_reminders_enabled FROM members WHERE id=?', (member_id,)).fetchone()
        email_enabled = int(bool(data.get('email_reminders_enabled', current['email_reminders_enabled'])))
        sms_enabled = int(bool(data.get('sms_reminders_enabled', current['sms_reminders_enabled'])))
        db.execute('UPDATE members SET email_reminders_enabled=?,sms_reminders_enabled=? WHERE id=?', (email_enabled,sms_enabled,member_id))
        db.execute('INSERT INTO audit_log(action,details) VALUES(?,?)', ('reminder_consent', f'Updated reminder consent for member #{member_id}'))
        return jsonify({'member_id': member_id, 'email_reminders_enabled': bool(email_enabled), 'sms_reminders_enabled': bool(sms_enabled)})


def book_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {'id':row['id'],'title':row['title'],'author':row['author'],'subject':row['subject'],'isbn':row['isbn'],'price_cents':row['price_cents'],'first_publish_year':row['first_publish_year'],'source_key':row['source_key'],'copy_code':row['code'],'rack_slot':row['rack_slot'],'condition':row['condition'],'available':bool(row['available'])}


@app.get('/api/books')
def books():
    q=request.args.get('q','').strip()
    subject=request.args.get('subject','').strip()
    page=max(1,request.args.get('page',1,type=int)); limit=min(100,max(1,request.args.get('limit',50,type=int)))
    with connect() as db:
        where="(?='' OR b.title LIKE ? OR b.author LIKE ? OR b.subject LIKE ? OR b.isbn LIKE ? OR c.code LIKE ?) AND (?='' OR b.subject=?)"
        args=[q,*([f'%{q}%']*5),subject,subject]
        count=db.execute(f'SELECT COUNT(*) FROM books b JOIN copies c ON c.book_id=b.id WHERE {where}',args).fetchone()[0]
        rows=db.execute(f"SELECT b.*,c.code,c.rack_slot,c.condition,c.available FROM books b JOIN copies c ON c.book_id=b.id WHERE {where} ORDER BY b.title LIMIT ? OFFSET ?",[*args,limit,(page-1)*limit]).fetchall()
        return jsonify({'books':[book_dict(row) for row in rows],'total':count,'page':page,'pages':max(1,(count+limit-1)//limit)})


@app.post('/api/books')
def add_book():
    data=request.get_json(silent=True) or {}
    title=str(data.get('title','')).strip(); author=str(data.get('author','')).strip(); subject=str(data.get('subject','General')).strip() or 'General'
    if not title or not author: return jsonify({'error':'Title and author are required'}),400
    copies=data.get('copies',1)
    if not isinstance(copies,int) or copies<1 or copies>50: return jsonify({'error':'copies must be between 1 and 50'}),400
    try: price_cents=round(float(data.get('price',2500))*100)
    except (TypeError,ValueError): return jsonify({'error':'price must be a number'}),400
    if price_cents<0 or price_cents>100000000: return jsonify({'error':'price is outside the supported range'}),400
    with connect() as db:
        cur=db.execute('INSERT INTO books(title,author,subject,isbn,price_cents,first_publish_year) VALUES(?,?,?,?,?,?)',(title,author,subject,str(data.get('isbn','')).strip(),price_cents,data.get('first_publish_year')))
        book_id=cur.lastrowid
        rack=''.join(ch for ch in subject.upper() if ch.isalnum())[:3] or 'GEN'
        first_copy=None
        for n in range(1,copies+1):
            code=f'LIB-{book_id:04d}-{n}'
            slot=f'{rack}-{(book_id//40)+1:02d}-{(book_id+n)%40+1:02d}'
            db.execute("INSERT INTO copies(book_id,code,rack_slot,condition,available) VALUES(?,?,?,'good',1)",(book_id,code,slot))
            first_copy=first_copy or (code,slot)
        db.execute('INSERT INTO audit_log(action,details) VALUES(?,?)',('add_book',f'Added {title} by {author} · {copies} copy/copies'))
        return jsonify({'id':book_id,'title':title,'author':author,'subject':subject,'copies':copies,'copy_code':first_copy[0],'rack_slot':first_copy[1]}),201


@app.get('/api/copies/<path:code>')
def get_copy(code: str):
    code=code.strip().upper()
    with connect() as db:
        row=db.execute('SELECT b.*,c.code,c.rack_slot,c.condition,c.available FROM copies c JOIN books b ON b.id=c.book_id WHERE c.code=?',(code,)).fetchone()
        if not row: return jsonify({'error':f'No copy found for {code}'}),404
        copy=book_dict(row)
        history=db.execute("SELECT l.id,l.issued_on,l.due_on,l.returned_on,l.fine_cents,m.name AS member FROM loans l JOIN members m ON m.id=l.member_id WHERE l.copy_id=? ORDER BY l.id DESC LIMIT 10",(row['id'],)).fetchall()
        copy['history']=[dict(item) for item in history]
        return jsonify(copy)


@app.post('/api/copies/<path:code>/scan')
def record_copy_scan(code: str):
    code=code.strip().upper()
    with connect() as db:
        row=db.execute('SELECT c.id,b.title FROM copies c JOIN books b ON b.id=c.book_id WHERE c.code=?',(code,)).fetchone()
        if not row: return jsonify({'error':f'No copy found for {code}'}),404
        db.execute('INSERT INTO audit_log(action,details) VALUES(?,?)',('scan',f'Scanned {code} · {row["title"]}'))
        return jsonify({'scanned':True,'copy_id':row['id'],'copy_code':code,'title':row['title']})


@app.post('/api/loans/<int:loan_id>/inspection')
def create_return_inspection(loan_id: int):
    upload = request.files.get('image')
    if not upload: return jsonify({'error': 'Choose a return photo first'}), 400
    mime_type = str(upload.mimetype or '').lower()
    if mime_type not in ALLOWED_IMAGE_TYPES: return jsonify({'error': 'Upload a JPEG, PNG, or WebP image'}), 415
    image_bytes = upload.stream.read(app.config['MAX_CONTENT_LENGTH'] + 1)
    if not image_bytes: return jsonify({'error': 'The selected image is empty'}), 400
    if len(image_bytes) > app.config['MAX_CONTENT_LENGTH']: return jsonify({'error': 'Return photos must be 10 MB or smaller'}), 413
    valid_signature = ((mime_type == 'image/jpeg' and image_bytes.startswith(b'\xff\xd8\xff')) or
                       (mime_type == 'image/png' and image_bytes.startswith(b'\x89PNG\r\n\x1a\n')) or
                       (mime_type == 'image/webp' and image_bytes.startswith(b'RIFF') and image_bytes[8:12] == b'WEBP'))
    if not valid_signature: return jsonify({'error': 'The uploaded file does not match its image type'}), 415
    with connect() as db:
        loan = db.execute("SELECT l.id,l.copy_id,l.member_id,l.returned_on,b.price_cents FROM loans l JOIN copies c ON c.id=l.copy_id JOIN books b ON b.id=c.book_id WHERE l.id=?", (loan_id,)).fetchone()
        if not loan: return jsonify({'error': 'Loan not found'}), 404
        if loan['returned_on']: return jsonify({'error': 'This loan has already been returned'}), 409
        try:
            storage_backend, storage_key = save_inspection_image(loan_id, upload.filename or 'return-photo', mime_type, image_bytes)
        except Exception as exc:
            return jsonify({'error': f'Image storage failed: {str(exc)[:300]}'}), 502
        result = inspect_damage(image_bytes, mime_type, loan['price_cents'])
        recommended = min(loan['price_cents'], round(loan['price_cents'] * result['damage_percent'] / 100))
        cur = db.execute("""INSERT INTO return_inspections(loan_id,copy_id,member_id,image_name,image_mime,image_size,image_sha256,
          storage_backend,storage_key,provider,model,status,damage_type,damage_percent,confidence,summary,analysis_error,approved_fine_cents)
          VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0)""", (loan_id,loan['copy_id'],loan['member_id'],secure_filename(upload.filename or 'return-photo'),mime_type,
          len(image_bytes),hashlib.sha256(image_bytes).hexdigest(),storage_backend,storage_key,result['provider'],result['model'],result['status'],
          result['damage_type'],result['damage_percent'],result['confidence'],result['summary'],result['analysis_error']))
        db.execute('INSERT INTO audit_log(action,details) VALUES(?,?)', ('return_photo', f'Uploaded return inspection for loan #{loan_id}'))
        return jsonify({'id': cur.lastrowid, **result, 'recommended_fine_cents': recommended,
                        'image_url': f'/api/inspections/{cur.lastrowid}/image', 'image_size': len(image_bytes)}), 201


@app.get('/api/inspections/<int:inspection_id>/image')
def get_inspection_image(inspection_id: int):
    with connect() as db:
        inspection = db.execute('SELECT storage_backend,storage_key,image_mime FROM return_inspections WHERE id=?', (inspection_id,)).fetchone()
    if not inspection: return jsonify({'error': 'Return inspection was not found'}), 404
    if inspection['storage_backend'] == 'local':
        image_path = (ROOT / inspection['storage_key']).resolve()
        try: image_path.relative_to((ROOT / 'instance' / 'return_photos').resolve())
        except ValueError: return jsonify({'error': 'Invalid stored image path'}), 500
        if not image_path.exists(): return jsonify({'error': 'Stored image is missing'}), 404
        return send_file(image_path, mimetype=inspection['image_mime'], max_age=0)
    supabase_url = os.environ.get('SUPABASE_URL', '').rstrip('/')
    service_key = os.environ.get('SUPABASE_SERVICE_ROLE_KEY', '')
    if not supabase_url or not service_key: return jsonify({'error': 'Supabase Storage credentials are not configured'}), 503
    bucket, _, object_key = inspection['storage_key'].partition('/')
    url = f'{supabase_url}/storage/v1/object/authenticated/{urllib.parse.quote(bucket)}/{urllib.parse.quote(object_key, safe="/")}'
    req = urllib.request.Request(url, headers={'Authorization': f'Bearer {service_key}', 'apikey': service_key})
    try:
        with urllib.request.urlopen(req, timeout=20) as response:
            return Response(response.read(), mimetype=inspection['image_mime'], headers={'Cache-Control': 'private, no-store'})
    except urllib.error.HTTPError as exc:
        return jsonify({'error': f'Could not read return photo ({exc.code})'}), 502


@app.post('/api/inspections/<int:inspection_id>/review')
def review_return_inspection(inspection_id: int):
    data = request.get_json(silent=True) or {}
    approved = bool(data.get('approve'))
    try: damage_percent = max(0.0, min(100.0, float(data.get('damage_percent', 0))))
    except (TypeError, ValueError): return jsonify({'error': 'damage_percent must be a number from 0 to 100'}), 400
    with connect() as db:
        inspection = db.execute("SELECT i.*,b.price_cents FROM return_inspections i JOIN copies c ON c.id=i.copy_id JOIN books b ON b.id=c.book_id WHERE i.id=?", (inspection_id,)).fetchone()
        if not inspection: return jsonify({'error': 'Return inspection was not found'}), 404
        if db.execute('SELECT returned_on FROM loans WHERE id=?', (inspection['loan_id'],)).fetchone()['returned_on']:
            return jsonify({'error': 'This loan has already been returned'}), 409
        fine = min(inspection['price_cents'], round(inspection['price_cents'] * damage_percent / 100)) if approved else 0
        status = 'approved' if approved else 'rejected'
        db.execute('UPDATE return_inspections SET status=?,approved_damage_percent=?,approved_fine_cents=?,reviewed_at=CURRENT_TIMESTAMP WHERE id=?',
                   (status, damage_percent if approved else 0, fine, inspection_id))
        db.execute('INSERT INTO audit_log(action,details) VALUES(?,?)', ('damage_review', f'{status.title()} damage estimate for loan #{inspection["loan_id"]} at {damage_percent if approved else 0:g}%'))
        return jsonify({'id': inspection_id, 'loan_id': inspection['loan_id'], 'status': status,
                        'approved_damage_percent': damage_percent if approved else 0, 'damage_fine_cents': fine})


@app.get('/api/reminders/overview')
def reminder_overview():
    today = date.today()
    with connect() as db:
        providers = reminder_providers()
        candidates = reminder_candidates(db, today)
        opted_in = db.execute('SELECT SUM(email_reminders_enabled),SUM(sms_reminders_enabled) FROM members WHERE active=1 AND demo_profile=0').fetchone()
        recent = db.execute("SELECT r.id,r.channel,r.kind,r.status,r.created_at,m.name,l.due_on,b.title,c.code FROM reminder_log r JOIN members m ON m.id=r.member_id JOIN loans l ON l.id=r.loan_id JOIN copies c ON c.id=l.copy_id JOIN books b ON b.id=c.book_id ORDER BY r.id DESC LIMIT 20").fetchall()
        return jsonify({'schedule': ['two days before due date', 'on due date', 'daily while overdue'],
                        'providers': providers, 'opted_in': {'email': opted_in[0] or 0, 'sms': opted_in[1] or 0},
                        'eligible_now': len(candidates),
                        'preview': [{k:item[k] for k in ('loan_id','member','book','code','due_on','channel','kind')} for item in candidates[:50]],
                        'recent': [dict(row) for row in recent]})


def fine_for_late_days(late_days: int, price_cents: int, member_type: str, waiting_days: int = 0) -> dict[str, Any]:
    """late_days means open late days; two are free before fine bands apply."""
    chargeable = max(0, late_days - 2)
    raw = min(chargeable, 7) * 2000 + max(0, min(chargeable, 30) - 7) * 5000 + max(0, chargeable - 30) * 10000
    multiplier = 1.5 if member_type == 'Public' else 1.0
    waiting_extra = min(waiting_days, chargeable)
    # Apply the waiting multiplier to a proportional share of the scheduled fine.
    if chargeable and waiting_extra:
        raw = round(raw * (1 + 0.5 * waiting_extra / chargeable))
    amount = min(round(raw * multiplier), price_cents)
    return {'late_days': late_days, 'free_late_days': min(2, late_days), 'charged_days': chargeable, 'member_multiplier': multiplier, 'waiting_days': waiting_extra, 'fine_cents': amount, 'capped_at_price': amount >= price_cents}


@app.post('/api/loans/issue')
def issue_loan():
    data = request.get_json(silent=True) or {}
    code, member_id = str(data.get('copy_code','')).strip().upper(), data.get('member_id')
    if not code or not member_id:
        return jsonify({'error':'copy_code and member_id are required'}), 400
    with connect() as db:
        copy = db.execute("SELECT c.*,b.title FROM copies c JOIN books b ON b.id=c.book_id WHERE c.code=?",(code,)).fetchone()
        member = db.execute('SELECT * FROM members WHERE id=? AND active=1',(member_id,)).fetchone()
        if not copy or not member: return jsonify({'error':'Copy or active member was not found'}), 404
        if not copy['available']: return jsonify({'error':'That copy is already on loan'}), 409
        plan = {'Student':(14,3),'Faculty':(30,10),'Public':(7,2)}[member['member_type']]
        active = db.execute("SELECT COUNT(*) FROM loans WHERE member_id=? AND returned_on IS NULL",(member_id,)).fetchone()[0]
        overdue = db.execute("SELECT COUNT(*) FROM loans WHERE member_id=? AND returned_on IS NULL AND due_on<?",(member_id,date.today().isoformat())).fetchone()[0]
        if active >= plan[1]: return jsonify({'error':f"{member['member_type']} book limit reached ({plan[1]})"}), 409
        if overdue: return jsonify({'error':'Member has an overdue book; clear it before issuing another copy'}), 409
        if member['balance_cents'] > 10000: return jsonify({'error':'Member balance exceeds ₹100; staff review is required'}), 409
        issued, due = date.today(), date.today()+timedelta(days=plan[0])
        cur=db.execute("INSERT INTO loans(copy_id,member_id,issued_on,due_on,status) VALUES(?,?,?,?, 'On loan')",(copy['id'],member_id,issued.isoformat(),due.isoformat()))
        db.execute('UPDATE copies SET available=0 WHERE id=?',(copy['id'],))
        db.execute('INSERT INTO audit_log(action,details) VALUES(?,?)',('issue',f"Issued {code} · {member['name']} · due {due.isoformat()}"))
        return jsonify({'loan_id':cur.lastrowid,'title':copy['title'],'copy_code':code,'member':member['name'],'issued_on':issued.isoformat(),'due_on':due.isoformat(),'loan_days':plan[0],'book_limit':plan[1]}) ,201


@app.post('/api/loans/<int:loan_id>/return')
def return_loan(loan_id: int):
    data=request.get_json(silent=True) or {}
    with connect() as db:
        loan=db.execute("SELECT l.*,c.id AS copy_id,c.code,b.price_cents,m.name AS member,m.member_type FROM loans l JOIN copies c ON c.id=l.copy_id JOIN books b ON b.id=c.book_id JOIN members m ON m.id=l.member_id WHERE l.id=?",(loan_id,)).fetchone()
        if not loan: return jsonify({'error':'Loan not found'}),404
        if loan['returned_on']: return jsonify({'error':'This loan has already been returned'}),409
        returned=date.today(); due=date.fromisoformat(loan['due_on'])
        holidays={row['day'] for row in db.execute('SELECT day FROM holidays').fetchall()}
        late_open_days=sum(1 for offset in range(1,max(1,(returned-due).days+1)) if (due+timedelta(days=offset)).weekday()!=6 and (due+timedelta(days=offset)).isoformat() not in holidays)
        result=fine_for_late_days(late_open_days,loan['price_cents'],loan['member_type'])
        inspection_id = data.get('inspection_id')
        if inspection_id:
            inspection=db.execute('SELECT id,loan_id,status,approved_damage_percent,approved_fine_cents FROM return_inspections WHERE id=?',(inspection_id,)).fetchone()
            if not inspection or inspection['loan_id'] != loan_id: return jsonify({'error':'Approved return inspection was not found for this loan'}),404
            if inspection['status'] != 'approved': return jsonify({'error':'A staff-approved damage inspection is required before applying a damage fine'}),409
            damage_cents=inspection['approved_fine_cents']
            result['damage_percent']=inspection['approved_damage_percent']
            result['damage_cents']=damage_cents
            result['damage_type']='photo inspection'
            result['inspection_id']=inspection['id']
            result['fine_cents']=min(loan['price_cents'],result['fine_cents']+damage_cents)
        elif data.get('confirm_damage'):
            damage=data.get('damage','minor')
            if damage not in ('minor','major'): return jsonify({'error':'damage must be minor or major'}),400
            result['damage_cents']=round(loan['price_cents']*(.2 if damage=='minor' else .6)); result['damage']=damage
            result['fine_cents']=min(loan['price_cents'],result['fine_cents']+result['damage_cents'])
        db.execute("UPDATE loans SET returned_on=?,status='Returned',fine_cents=? WHERE id=?",(returned.isoformat(),result['fine_cents'],loan_id))
        db.execute('UPDATE copies SET available=1 WHERE id=?',(loan['copy_id'],))
        if result['fine_cents']: db.execute('UPDATE members SET balance_cents=balance_cents+? WHERE id=?',(result['fine_cents'],loan['member_id']))
        db.execute('INSERT INTO audit_log(action,details) VALUES(?,?)',('return',f"Returned {loan['code']} · {loan['member']} · fine ₹{result['fine_cents']/100:.2f}"))
        return jsonify({'loan_id':loan_id,'copy_code':loan['code'],'member':loan['member'],'returned_on':returned.isoformat(),'fine':result,'approval_required':bool(data.get('confirm_damage') or inspection_id)})


@app.post('/api/assistant/interpret')
def assistant_interpret():
    """Rule based intent parsing only; never writes data or impersonates an AI provider."""
    text=(request.get_json(silent=True) or {}).get('text','').strip()
    if not text: return jsonify({'error':'text is required'}),400
    with connect() as db:
        matching=select_loans(db,text)
        return jsonify({'understood':text,'suggested_action':'search' if matching else 'review','matches':matching[:8], 'requires_staff_approval':True, 'message':'I found matching circulation records.' if matching else 'I could not safely identify a record. Review the details before taking action.'})


@app.get('/api/audit')
def audit():
    with connect() as db:
        return jsonify({'events':[dict(row) for row in db.execute('SELECT * FROM audit_log ORDER BY id DESC LIMIT 50')]})


@app.get('/api/reports/manager')
def manager_report():
    """Circulation and fine totals for a date range; defaults to the current month."""
    start=request.args.get('from',date.today().replace(day=1).isoformat())
    end=request.args.get('to',date.today().isoformat())
    try:
        date.fromisoformat(start); date.fromisoformat(end)
    except ValueError:
        return jsonify({'error':'from and to must use YYYY-MM-DD'}),400
    if start>end: return jsonify({'error':'from must be on or before to'}),400
    with connect() as db:
        issued=db.execute("SELECT COUNT(*) FROM loans WHERE issued_on BETWEEN ? AND ?",(start,end)).fetchone()[0]
        returned=db.execute("SELECT COUNT(*) FROM loans WHERE returned_on BETWEEN ? AND ?",(start,end)).fetchone()[0]
        fine=db.execute("SELECT COALESCE(SUM(fine_cents),0) FROM loans WHERE returned_on BETWEEN ? AND ?",(start,end)).fetchone()[0]
        due_soon=db.execute("SELECT COUNT(*) FROM loans WHERE returned_on IS NULL AND due_on BETWEEN ? AND ?",(date.today().isoformat(),(date.today()+timedelta(days=1)).isoformat())).fetchone()[0]
        overdue=db.execute("SELECT COUNT(*) FROM loans WHERE returned_on IS NULL AND due_on<?",(date.today().isoformat(),)).fetchone()[0]
        return jsonify({'from':start,'to':end,'issued':issued,'returned':returned,'due_within_24_hours':due_soon,'overdue_open_loans':overdue,'fines_charged_cents':fine,'open_waitlist':db.execute('SELECT COUNT(*) FROM waitlist').fetchone()[0]})


@app.errorhandler(500)
def server_error(_error):
    return jsonify({'error':'The library service could not complete that request'}),500


init_db()
if __name__ == '__main__':
    app.run(host='0.0.0.0', port=int(os.environ.get('PORT',5000)), debug=False)
