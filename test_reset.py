"""
בדיקות לאיפוס הקוד האישי.
הרצה: python test_reset.py
"""
import os
import re
import sys
import tempfile
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ['DATABASE_URL'] = 'sqlite:///' + tempfile.mktemp(suffix='.db').replace('\\', '/')
os.environ['SECRET_KEY'] = 'test'

from main import create_app
from extensions import db
from models import (User, Community, LeaderGroup, PasswordReset,
                    RESET_MAX_ATTEMPTS, RESET_MAX_PER_HOUR,
                    generate_join_code)
from logic import reset

app = create_app()
client = app.test_client()

WOMAN = '0531000001'
OTHER = '0531000002'
ADMIN = '0531000003'
LEADER = '0531000004'
UNKNOWN = '0539999999'


def ok(label):
    print(f'  ok  {label}')


with app.app_context():
    community = Community(name='עדה', settings_mode='open')
    db.session.add(community)
    db.session.commit()
    group = LeaderGroup(community_id=community.id, name='הרב',
                        join_code=generate_join_code())
    group2 = LeaderGroup(community_id=community.id, name='הרב ב',
                         join_code=generate_join_code())
    db.session.add_all([group, group2])
    db.session.commit()

    def make(phone, **kw):
        user = User(phone=phone, is_approved=True, **kw)
        user.set_pin('7391')
        db.session.add(user)
        return user

    make(WOMAN, name='שרה', group_id=group.id)
    make(OTHER, name='רבקה', group_id=group2.id)
    make(ADMIN, name='מנהל', is_admin=True)
    make(LEADER, name='הרב', group_id=group.id, leads_group_id=group.id)
    db.session.commit()
    woman_id = User.query.filter_by(phone=WOMAN).one().id
    other_id = User.query.filter_by(phone=OTHER).one().id


print('=== הקוד נשמר מגובב בלבד ===')

with app.app_context():
    user = db.session.get(User, woman_id)
    request_row, code = reset.create(user, source='self')
    assert re.fullmatch(r'[1-9]\d{5}', code), code
    assert code not in request_row.code_hash
    # הקוד אינו מופיע בשום עמודה של הרשומה
    stored = {column.name: str(getattr(request_row, column.name))
              for column in PasswordReset.__table__.columns}
    assert not any(code in value for value in stored.values()), stored
ok(f'קוד בן 6 ספרות שאינו מתחיל באפס, ואינו נשמר בשום מקום')

with app.app_context():
    user = db.session.get(User, woman_id)
    valid, reason, _ = reset.verify(user, '000000')
    assert not valid and 'שגוי' in reason
    valid, reason, found = reset.verify(user, code)
    assert valid, reason
ok('רק הקוד הנכון עובר את האימות')


print('\n=== ניסיונות שגויים נועלים ===')

with app.app_context():
    user = db.session.get(User, woman_id)
    request_row, code = reset.create(user, source='self')
    for attempt in range(1, RESET_MAX_ATTEMPTS):
        valid, reason, _ = reset.verify(user, '000000')
        assert not valid
        assert f'נותרו {RESET_MAX_ATTEMPTS - attempt}' in reason, reason
    valid, reason, _ = reset.verify(user, '000000')
    assert not valid and 'ננעלה' in reason, reason
    # גם הקוד הנכון כבר לא עוזר
    valid, reason, _ = reset.verify(user, code)
    assert not valid, 'קוד נכון עבד אחרי נעילה'
ok(f'{RESET_MAX_ATTEMPTS} הקשות שגויות נועלות את הבקשה, וגם הקוד הנכון נפסל')


print('\n=== תפוגה ===')

with app.app_context():
    user = db.session.get(User, woman_id)
    request_row, code = reset.create(user, source='admin')
    request_row.expires_at = datetime.utcnow() - timedelta(minutes=1)
    db.session.commit()
    valid, reason, _ = reset.verify(user, code)
    assert not valid, 'קוד שפג עדיין עבד'
    assert request_row.state == 'expired'
ok('קוד שפג תוקפו אינו עובד')


print('\n=== בקשה חדשה מבטלת קודמת ===')

with app.app_context():
    user = db.session.get(User, woman_id)
    _first_row, first_code = reset.create(user, source='admin')
    _second_row, second_code = reset.create(user, source='admin')
    assert first_code != second_code
    valid, _reason, _ = reset.verify(user, first_code)
    assert not valid, 'הקוד הישן עדיין עובד'
    valid, _reason, _ = reset.verify(user, second_code)
    assert valid
ok('רק הקוד האחרון תקף, כדי שלא יהיו שניים במקביל')


print('\n=== הגבלת קצב לבקשה עצמית ===')

RATE = '0531000005'
with app.app_context():
    limited = User(phone=RATE, is_approved=True)
    limited.set_pin('8264')
    db.session.add(limited)
    db.session.commit()
    limited_id = limited.id

with app.app_context():
    user = db.session.get(User, limited_id)
    for _ in range(RESET_MAX_PER_HOUR):
        row, code = reset.create(user, source='self')
        assert row is not None
    row, code = reset.create(user, source='self')
    assert row is None and code is None
ok(f'מעל {RESET_MAX_PER_HOUR} בקשות עצמיות בשעה נחסמות')

with app.app_context():
    user = db.session.get(User, limited_id)
    row, code = reset.create(user, source='admin')
    assert row is not None, 'הפקה ידנית לא אמורה להיחסם'
ok('הפקה ידנית על ידי מנהל אינה כפופה לאותה מגבלה')


print('\n=== הבקשה באתר אינה מגלה מי רשומה ===')

known = client.post('/forgot', data={'phone': WOMAN}, follow_redirects=True)
unknown = client.post('/forgot', data={'phone': UNKNOWN}, follow_redirects=True)
known_text = known.get_data(as_text=True)
unknown_text = unknown.get_data(as_text=True)
assert 'אם המספר רשום' in known_text
assert known_text == unknown_text, 'התשובות נבדלות ומגלות מי רשומה'
ok('מספר רשום ומספר שאינו רשום מקבלים בדיוק אותה תשובה')

with app.app_context():
    assert PasswordReset.query.filter_by(user_id=woman_id).count() > 0
    assert User.query.filter_by(phone=UNKNOWN).first() is None
ok('ובכל זאת נוצרה בקשה אמיתית למספר שקיים בלבד')


print('\n=== קביעת קוד חדש ===')

with app.app_context():
    user = db.session.get(User, woman_id)
    user.pin_is_weak = True
    db.session.commit()
    _row, code = reset.create(user, source='admin')

response = client.post('/reset', data={
    'phone': WOMAN, 'code': code, 'new_pin': '1234', 'new_pin2': '1234'})
assert 'נפוץ מדי' in response.get_data(as_text=True)
ok('קוד אישי חדש שהוא קל נדחה')

response = client.post('/reset', data={
    'phone': WOMAN, 'code': code, 'new_pin': '5073', 'new_pin2': '9999'})
assert 'אינם זהים' in response.get_data(as_text=True)
ok('אי התאמה בין שתי ההקשות נדחית')

response = client.post('/reset', data={
    'phone': WOMAN, 'code': code, 'new_pin': '5073', 'new_pin2': '5073'},
    follow_redirects=True)
assert 'עודכן' in response.get_data(as_text=True)
with app.app_context():
    user = db.session.get(User, woman_id)
    assert user.check_pin_for(WOMAN, '5073')
    assert user.pin_is_weak is False
ok('הקוד הוחלף, וסימון הקוד הקל ירד')

response = client.post('/reset', data={
    'phone': WOMAN, 'code': code, 'new_pin': '8264', 'new_pin2': '8264'})
assert 'אין בקשת איפוס פעילה' in response.get_data(as_text=True)
with app.app_context():
    assert db.session.get(User, woman_id).check_pin_for(WOMAN, '5073')
ok('אותו קוד אינו עובד פעמיים')

response = client.post('/reset', data={
    'phone': UNKNOWN, 'code': '123456', 'new_pin': '8264', 'new_pin2': '8264'})
text = response.get_data(as_text=True)
assert 'הקוד שגוי או שאין בקשת איפוס פעילה' in text
ok('מספר שאינו רשום מקבל את אותה הודעה כמו קוד שגוי')


print('\n=== הפקה ידנית ===')

client.post('/login', data={'phone': ADMIN, 'pin': '7391'})
response = client.post(f'/admin/users/{woman_id}/reset-code',
                       follow_redirects=True)
text = response.get_data(as_text=True)
shown = re.search(r'קוד איפוס ל[^:]*: (\d{6})', text)
assert shown, text[:400]
ok(f'המנהל מפיק קוד והוא מוצג לו פעם אחת')

with app.app_context():
    user = db.session.get(User, woman_id)
    valid, reason, _ = reset.verify(user, shown.group(1))
    assert valid, reason
ok('הקוד שהוצג הוא הקוד שעובד')

client.get('/logout')
client.post('/login', data={'phone': LEADER, 'pin': '7391'})
response = client.post(f'/leader/member/{woman_id}/reset-code',
                       follow_redirects=True)
assert re.search(r'קוד איפוס ל[^:]*: \d{6}', response.get_data(as_text=True))
ok('המדריך מפיק קוד לבת הקבוצה שלו')

assert client.post(f'/leader/member/{other_id}/reset-code').status_code == 404
ok('המדריך אינו מפיק קוד לבת מקבוצה אחרת')


print('\n=== הבקשות הממתינות במסך הניהול ===')

client.get('/logout')
client.post('/forgot', data={'phone': OTHER}, follow_redirects=True)
client.get('/logout')
client.post('/login', data={'phone': ADMIN, 'pin': '7391'})
page = client.get('/admin').get_data(as_text=True)
assert 'בקשות איפוס קוד ממתינות' in page and OTHER in page
ok('המנהל רואה מי ביקשה קוד ועדיין לא קיבלה')


print('\n\nALL RESET TESTS PASSED')
