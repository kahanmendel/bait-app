# -*- coding: utf-8 -*-
"""
אישור אוטומטי זמני, וקודי מדריך בני שלוש ספרות.
הרצה: python test_autoapprove.py
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ['DATABASE_URL'] = 'sqlite:///' + tempfile.mktemp(suffix='.db').replace('\\', '/')
os.environ['SECRET_KEY'] = 'test'
os.environ['YEMOT_API_SECRET'] = 's3cret'

from main import create_app
from extensions import db
from models import (User, Community, LeaderGroup, AppSetting,
                    generate_join_code, JOIN_CODE_LENGTH)
from logic import appsettings
from logic.schema import shorten_join_codes

ADMIN = '0500000001'
WAITING = '0500000002'
FRESH = '0500000003'
SECRET = 's3cret'

app = create_app()


def yemot(client, **params):
    params.setdefault('secret', SECRET)
    params.setdefault('ApiCallId', 'call-1')
    params.setdefault('ApiExtension', '2')
    return client.get('/yemot', query_string=params).get_data(as_text=True)


def ok(label):
    print(f'  ok  {label}')


with app.app_context():
    community = Community(name='עדה', settings_mode='open')
    db.session.add(community)
    db.session.commit()
    group = LeaderGroup(community_id=community.id, name='הרב',
                        join_code=generate_join_code())
    db.session.add(group)

    admin = User(phone=ADMIN, name='מנהל', is_approved=True, is_admin=True)
    admin.set_pin('8317')
    waiting = User(phone=WAITING, name='ממתינה', is_approved=False)
    waiting.set_pin('6204')
    db.session.add_all([admin, waiting])
    db.session.commit()
    JOIN_CODE = group.join_code
    COMMUNITY_ID = community.id


print('\n=== אורך קוד המדריך ===')
assert JOIN_CODE_LENGTH == 3
assert len(JOIN_CODE) == 3 and JOIN_CODE.isdigit(), JOIN_CODE
assert not JOIN_CODE.startswith('0'), 'אפס מוביל נבלע בהקראה'
ok(f'קוד חדש הוא שלוש ספרות ({JOIN_CODE})')

with app.app_context():
    codes = {generate_join_code() for _ in range(40)}
    assert all(len(c) == 3 for c in codes)
ok('הגרלה חוזרת נשארת באורך שלוש')

print('\n=== הקצרת קודים קיימים ===')
with app.app_context():
    old = LeaderGroup(community_id=COMMUNITY_ID, name='ותיקה',
                      join_code='483921')
    db.session.add(old)
    db.session.commit()
    old_id = old.id

    changed = shorten_join_codes(db)
    assert changed == 1, changed
    refreshed = db.session.get(LeaderGroup, old_id)
    assert len(refreshed.join_code) == 3, refreshed.join_code
    assert refreshed.join_code != '483921'
ok('קוד בן שש ספרות שכבר קיים הוחלף בשלוש')

with app.app_context():
    assert shorten_join_codes(db) == 0
ok('הרצה חוזרת אינה משנה דבר')

print('\n=== ברירת המחדל: אישור ידני ===')
with app.app_context():
    assert appsettings.auto_approve_on() is False
ok('אישור אוטומטי כבוי כברירת מחדל')

client = app.test_client()
answer = yemot(client, ApiPhone=FRESH, reg_start='1')
assert 'הבקשה נשלחה לאישור המנהל' in answer, answer
assert 'reg_code' not in answer
with app.app_context():
    fresh = User.query.filter_by(phone=FRESH).first()
    assert fresh.is_approved is False
    db.session.delete(fresh)
    db.session.commit()
ok('בלי אישור אוטומטי הבקשה ממתינה')

print('\n=== הפעלה ממסך הניהול ===')
admin_client = app.test_client()
login = admin_client.post('/login', data={'phone': ADMIN, 'pin': '8317'})
assert login.status_code in (200, 302), login.status_code

page = admin_client.get('/admin').get_data(as_text=True)
assert 'הפעלת אישור אוטומטי' in page
assert 'אישור אוטומטי פעיל' not in page
ok('כשכבוי המסך מציע להפעיל')

response = admin_client.post('/admin/auto-approve', data={'enabled': '1'},
                             follow_redirects=True)
assert response.status_code == 200
page = response.get_data(as_text=True)
assert 'אישור אוטומטי פעיל' in page, 'המצב לא מוצג'
assert 'כיבוי אישור אוטומטי' in page

with app.app_context():
    assert appsettings.auto_approve_on() is True
    # ההפעלה מאשרת גם את מי שכבר המתין
    assert User.query.filter_by(phone=WAITING).first().is_approved is True
ok('ההפעלה נשמרת, ומאשרת גם בקשות שהמתינו')

print('\n=== שיחה חדשה ממשיכה באותה שיחה ===')
client = app.test_client()
answer = yemot(client, ApiPhone=FRESH, reg_start='1')
assert 'הבקשה נשלחה לאישור המנהל' in answer, answer
assert 'הבקשה אושרה' in answer, answer
assert 'reg_code,' in answer, 'צריך להמשיך לקוד המדריך באותה שיחה'
ok('נשמע ממתין לאישור, מיד אחריו אושר, וממשיך לקוד המדריך')

with app.app_context():
    fresh = User.query.filter_by(phone=FRESH).first()
    assert fresh.is_approved is True
    assert fresh.has_pin is False, 'אישור אינו קוד אישי'
    assert fresh.registration_complete is False
ok('החשבון מאושר אך ההרשמה עדיין לא הושלמה')

answer = yemot(client, ApiPhone=FRESH, reg_start='1', reg_code=JOIN_CODE)
assert 'reg_name,no,voice' in answer, answer
ok('ממשיך משם לשם בזיהוי דיבור')

print('\n=== כיבוי ===')
response = admin_client.post('/admin/auto-approve', data={'enabled': '0'},
                             follow_redirects=True)
page = response.get_data(as_text=True)
assert 'הפעלת אישור אוטומטי' in page
with app.app_context():
    assert appsettings.auto_approve_on() is False
ok('הכיבוי נשמר')

client = app.test_client()
answer = yemot(client, ApiPhone='0500000009', reg_start='1')
assert 'הבקשה נשלחה לאישור המנהל' in answer
assert 'הבקשה אושרה' not in answer
ok('אחרי הכיבוי בקשה חדשה שוב ממתינה')

print('\n=== רק מנהל ===')
stranger = app.test_client()
response = stranger.post('/admin/auto-approve', data={'enabled': '1'},
                         follow_redirects=True)
with app.app_context():
    assert appsettings.auto_approve_on() is False, 'אורח הפעיל אישור אוטומטי'
ok('מי שאינו מנהל אינו יכול להפעיל')

print('\n\nALL AUTO-APPROVE TESTS PASSED')
