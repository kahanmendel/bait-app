"""
בדיקות לכניסה הראשונה: חוזק הקוד, קוד הצטרפות, ובחירת עיר.
הרצה: python test_onboarding.py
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
from models import (User, Community, LeaderGroup, generate_join_code,
                    normalize_phone)
from logic import locations
from logic.pins import validate_pin, note_strength
from logic.zmanim import compute_sun_times

app = create_app()
client = app.test_client()


def ok(label):
    print(f'  ok  {label}')


with app.app_context():
    community = Community(name='עדה', settings_mode='open')
    db.session.add(community)
    db.session.commit()
    group = LeaderGroup(community_id=community.id, name='הרב',
                        join_code=generate_join_code())
    other = LeaderGroup(community_id=community.id, name='הרב ב',
                        join_code=generate_join_code(), active=False)
    db.session.add_all([group, other])
    db.session.commit()
    CODE, INACTIVE_CODE = group.join_code, other.join_code
    group_id = group.id


print('=== חוזק הקוד האישי ===')

REJECTED = ['1234', '4321', '1111', '0000', '2580', '1212', '131313',
            '123456', '987654', '55555', '123', 'abcd', '', '123456789']
for pin in REJECTED:
    valid, reason = validate_pin(pin)
    assert not valid, f'{pin!r} התקבל'
    assert reason, f'{pin!r} נדחה בלי הסבר'
ok(f'{len(REJECTED)} קודים קלים נדחים, כל אחד עם הסבר')

for pin in ['7391', '8264', '5073', '90210', '4657', '13579']:
    valid, reason = validate_pin(pin)
    assert valid, f'{pin!r} נדחה: {reason}'
ok('קודים סבירים מתקבלים')

valid, reason = validate_pin('4298', phone='0533134298')
assert not valid and 'סוף מספר הטלפון' in reason
assert validate_pin('4298', phone='0501111111')[0]
ok('קוד שהוא סוף מספר הטלפון נדחה, ורק עבור אותו מספר')


print('\n=== קוד הצטרפות בהרשמה באתר ===')

PHONE = '0521000001'
response = client.post('/register', data={
    'phone': PHONE, 'pin': '7391', 'city': 'jerusalem'}, follow_redirects=True)
assert 'קוד ההצטרפות' in response.get_data(as_text=True)
with app.app_context():
    assert User.query.filter_by(phone=PHONE).first() is None
ok('הרשמה בלי קוד הצטרפות נדחית')

response = client.post('/register', data={
    'phone': PHONE, 'pin': '7391', 'city': 'jerusalem',
    'join_code': '000000'}, follow_redirects=True)
assert 'אינו מוכר' in response.get_data(as_text=True)
ok('קוד שאינו קיים נדחה')

response = client.post('/register', data={
    'phone': PHONE, 'pin': '7391', 'city': 'jerusalem',
    'join_code': INACTIVE_CODE}, follow_redirects=True)
assert 'אינו מוכר' in response.get_data(as_text=True)
ok('קוד של קבוצה שאינה פעילה נדחה')

response = client.post('/register', data={
    'phone': PHONE, 'pin': '1234', 'city': 'jerusalem',
    'join_code': CODE}, follow_redirects=True)
assert 'נפוץ מדי' in response.get_data(as_text=True)
with app.app_context():
    assert User.query.filter_by(phone=PHONE).first() is None
ok('קוד אישי קל נדחה גם באתר, ושום חשבון לא נוצר')

response = client.post('/register', data={
    'phone': PHONE, 'pin': '7391', 'city': 'haifa', 'name': 'שרה',
    'join_code': CODE}, follow_redirects=True)
with app.app_context():
    user = User.query.filter_by(phone=PHONE).one()
    assert user.group_id == group_id, 'הקוד לא שייך לקבוצה'
    assert user.is_approved is False, 'הקוד אינו אמור לאשר חשבון'
    assert user.location_name == 'חיפה'
    assert abs(user.location_lat - 32.7940) < 0.01
    assert user.use_auto_times is True
ok('הרשמה תקינה משייכת לקבוצה, קובעת עיר, ונשארת ממתינה לאישור')


print('\n=== העיר קובעת את הזמנים באמת ===')

with app.app_context():
    user = User.query.filter_by(phone=PHONE).one()
    from datetime import date
    haifa = compute_sun_times(user.location_lat, user.location_lon, date.today())
    jerusalem = compute_sun_times(31.7683, 35.2137, date.today())
    assert haifa.shkia != jerusalem.shkia
    print(f'    חיפה {haifa.shkia:%H:%M} מול ירושלים {jerusalem.shkia:%H:%M}')
ok('שקיעה שונה לפי העיר, ולכן גם העונה')

# הרגרסיה: עד כה מסך ההגדרות שמר שם עיר בלי הקואורדינטות
with app.app_context():
    user = User.query.filter_by(phone=PHONE).one()
    user.is_approved = True
    db.session.commit()

client.post('/login', data={'phone': PHONE, 'pin': '7391'})
client.post('/settings', data={'city': 'beer_sheva', 'use_auto_times': 'on',
                               'reminder_hours_before': '12'},
            follow_redirects=True)
with app.app_context():
    user = User.query.filter_by(phone=PHONE).one()
    assert user.location_name == 'באר שבע', user.location_name
    assert abs(user.location_lat - 31.2520) < 0.01, user.location_lat
ok('שינוי עיר בהגדרות מעדכן גם את הקואורדינטות, ולא רק את השם')

page = client.get('/settings').get_data(as_text=True)
assert 'באר שבע' in page and 'ירושלים' in page
ok('מסך ההגדרות מציג את רשימת הערים')


print('\n=== סימון קוד קל של משתמשת קיימת ===')

LEGACY = '0521000002'
with app.app_context():
    legacy = User(phone=LEGACY, is_approved=True, group_id=group_id)
    legacy.set_pin('1234')          # set_pin עצמו אינו בודק חוזק
    db.session.add(legacy)
    db.session.commit()
    assert not legacy.pin_is_weak

client.get('/logout')
response = client.post('/login', data={'phone': LEGACY, 'pin': '1234'})
assert response.status_code in (302, 200)
with app.app_context():
    legacy = User.query.filter_by(phone=LEGACY).one()
    assert legacy.pin_is_weak is True, 'הקוד הקל לא סומן'
ok('משתמשת קיימת עם קוד קל נכנסת, ומסומנת לדוח')

with app.app_context():
    legacy = User.query.filter_by(phone=LEGACY).one()
    legacy.set_pin('7391')
    db.session.commit()
client.get('/logout')
client.post('/login', data={'phone': LEGACY, 'pin': '7391'})
with app.app_context():
    assert User.query.filter_by(phone=LEGACY).one().pin_is_weak is False
ok('אחרי החלפה לקוד תקין הסימון יורד')

with app.app_context():
    from logic.reports import build_users_report
    legacy = User.query.filter_by(phone=LEGACY).one()
    legacy.pin_is_weak = True
    db.session.commit()
    _subject, body = build_users_report()
    assert 'קוד אישי קל' in body
ok('הדוח למנהל מציין מי נכנסה עם קוד קל')


print('\n=== החלפת קוד ההצטרפות ===')

with app.app_context():
    admin = User(phone='0521000003', is_approved=True, is_admin=True)
    admin.set_pin('8264')
    db.session.add(admin)
    db.session.commit()

client.get('/logout')
client.post('/login', data={'phone': '0521000003', 'pin': '8264'})
response = client.post(f'/admin/groups/{group_id}/code', follow_redirects=True)
with app.app_context():
    new_code = db.session.get(LeaderGroup, group_id).join_code
    assert new_code != CODE, 'הקוד לא התחלף'
assert new_code in response.get_data(as_text=True)
ok(f'המנהל מחליף קוד, והחדש מוצג לו')

response = client.post('/register', data={
    'phone': '0521000009', 'pin': '5073', 'city': 'jerusalem',
    'join_code': CODE}, follow_redirects=True)
assert 'אינו מוכר' in response.get_data(as_text=True)
ok('הקוד הישן מפסיק לעבוד מיד')

page = client.get('/admin/communities').get_data(as_text=True)
assert new_code in page and 'קוד הצטרפות' in page
ok('מסך הקהילות מציג את קוד ההצטרפות של כל קבוצה')


print('\n\nALL ONBOARDING TESTS PASSED')
