"""
בדיקות לאורך הראייה מול ההפסק: אין אורך עתידי, וההפסק הוא הקובע.
הרצה: python test_sighting.py
"""
import os
import sys
import tempfile
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ['DATABASE_URL'] = 'sqlite:///' + tempfile.mktemp(suffix='.db').replace('\\', '/')
os.environ['SECRET_KEY'] = 'test'

from main import create_app
from extensions import db
from models import User, Veeset
from logic.sighting import (FutureDurationError, hefsek_still_valid,
                            resolve_duration)

app = create_app()
client = app.test_client()
TODAY = date.today()
PHONE = '0506000001'


def ok(label):
    print(f'  ok  {label}')


with app.app_context():
    user = User(phone=PHONE, name='שרה', is_approved=True, use_auto_times=False,
                custom_hanetz='06:00', custom_shkia='19:00')
    user.set_pin('1234')
    db.session.add(user)
    db.session.commit()
    user_id, api_key = user.id, user.api_key

client.post('/login', data={'phone': PHONE, 'pin': '1234'})


def new_veeset(days_ago, duration=1, hefsek_offset=None):
    """יוצר ראייה ישירות, ומחזיר את המזהה שלה."""
    with app.app_context():
        start = TODAY - timedelta(days=days_ago)
        veeset = Veeset(user_id=user_id, gregorian_date=start,
                        time_of_sighting='10:00', onah='yom',
                        duration_days=duration)
        if hefsek_offset is not None:
            # נשמר יום ההפסק בלבד — שבעה נקיים והטבילה נגזרים ממנו
            veeset.hefsek_date = start + timedelta(days=hefsek_offset)
            veeset.hefsek_time = '18:00'
        db.session.add(veeset)
        db.session.commit()
        return veeset.id


def load(veeset_id):
    with app.app_context():
        return db.session.get(Veeset, veeset_id)


print('=== הכלל עצמו ===')

start = TODAY - timedelta(days=6)
assert resolve_duration(start, 7, today=TODAY) == (7, None)
ok('אורך שהיום האחרון שלו הוא היום — מתקבל')

for too_long in (8, 10, 14):
    try:
        resolve_duration(start, too_long, today=TODAY)
        raise AssertionError(f'אורך {too_long} התקבל')
    except FutureDurationError as error:
        assert 'עוד לא עבר' in str(error)
ok('אורך שמגיע ליום שעוד לא עבר — נדחה')

hefsek = start + timedelta(days=4)
assert resolve_duration(start, 7, hefsek_date=hefsek, today=TODAY) == (5, 'hefsek')
assert resolve_duration(start, 3, hefsek_date=hefsek, today=TODAY) == (3, None)
ok('הפסק שנרשם קוצץ אורך שחורג ממנו, ואינו נוגע באורך קצר ממנו')

assert resolve_duration(start, 0, today=TODAY) == (1, None)
assert resolve_duration(start, None, today=TODAY) == (1, None)
ok('אורך ריק או אפס נקרא כיום אחד')


print('\n=== באתר: אורך עתידי נדחה ===')

response = client.post('/add_veeset', data={
    'date': (TODAY - timedelta(days=2)).isoformat(), 'time': '10:00',
    'duration_days': '10', 'notes': ''}, follow_redirects=True)
assert 'עוד לא עבר' in response.get_data(as_text=True)
with app.app_context():
    assert Veeset.query.filter_by(user_id=user_id).count() == 0
ok('הוספה עם אורך עתידי נדחית, ושום ראייה לא נשמרת')

client.post('/add_veeset', data={
    'date': (TODAY - timedelta(days=2)).isoformat(), 'time': '10:00',
    'duration_days': '3', 'notes': ''}, follow_redirects=True)
with app.app_context():
    saved = Veeset.query.filter_by(user_id=user_id).one()
    assert saved.duration_days == 3
    saved_id = saved.id
ok('אורך שכבר עבר נשמר כרגיל')


response = client.post('/add_veeset', data={
    'date': (TODAY + timedelta(days=3)).isoformat(), 'time': '10:00',
    'duration_days': '1', 'notes': ''}, follow_redirects=True)
assert 'עוד לא הגיע' in response.get_data(as_text=True)
with app.app_context():
    assert Veeset.query.filter_by(user_id=user_id,
                                  gregorian_date=TODAY + timedelta(days=3)).count() == 0
ok('גם תאריך ראייה עתידי נדחה — האתר אפשר זאת עד כה, הטלפון חסם')


print('\n=== באתר: עריכה אינה מוחקת הפסק שנרשם ===')

veeset_id = new_veeset(days_ago=10, duration=3, hefsek_offset=4)
before = load(veeset_id)
original_hefsek, original_tvila = before.hefsek_date, before.tvila_date

# שינוי שעה בלבד — הרגרסיה: עד התיקון זה מחק את ההפסק
client.post(f'/edit_veeset/{veeset_id}', data={
    'date': before.gregorian_date.isoformat(), 'time': '11:30',
    'duration_days': '3', 'notes': 'עודכן'}, follow_redirects=True)
after = load(veeset_id)
assert after.time_of_sighting == '11:30'
assert after.hefsek_date == original_hefsek, 'ההפסק נמחק בעריכת שעה'
assert after.tvila_date == original_tvila
assert after.shiva_nekiim_start is not None
ok('שינוי שעה שומר את ההפסק, את ז׳ הנקיים ואת הטבילה')

# שינוי אורך בלבד — גם הוא אינו מוחק
client.post(f'/edit_veeset/{veeset_id}', data={
    'date': after.gregorian_date.isoformat(), 'time': '11:30',
    'duration_days': '2', 'notes': ''}, follow_redirects=True)
again = load(veeset_id)
assert again.duration_days == 2
assert again.hefsek_date == original_hefsek, 'ההפסק נמחק בעריכת אורך'
ok('שינוי אורך שומר את ההפסק')


print('\n=== ז׳ נקיים והטבילה נגזרים, לא נשמרים ===')

with app.app_context():
    veeset = db.session.get(Veeset, veeset_id)
    # העמודות הישנות בבסיס הנתונים מקבלות ערך שגוי בכוונה
    veeset.shiva_nekiim_start_stored = date(2000, 1, 1)
    veeset.tvila_date_stored = date(2000, 1, 1)
    db.session.commit()

fresh_read = load(veeset_id)
assert fresh_read.shiva_nekiim_start == fresh_read.hefsek_date + timedelta(days=1)
assert fresh_read.tvila_date == fresh_read.hefsek_date + timedelta(days=7)
assert fresh_read.shiva_nekiim_start.year != 2000
ok('הערכים מחושבים מיום ההפסק ומתעלמים מהעמודות הישנות')

assert fresh_read.tvila_hebrew and fresh_read.shiva_nekiim_end
ok(f'וגם ליל {fresh_read.tvila_hebrew} ויום 7 הנקי {fresh_read.shiva_nekiim_end}')

for attribute in ('shiva_nekiim_start', 'tvila_date', 'shiva_nekiim_end',
                  'tvila_hebrew'):
    try:
        setattr(fresh_read, attribute, date(2020, 1, 1))
        raise AssertionError(f'{attribute} ניתן לכתיבה')
    except AttributeError:
        pass
ok('אי אפשר לכתוב לערך נגזר — אין setter')

with app.app_context():
    without = Veeset(user_id=user_id, gregorian_date=TODAY - timedelta(days=30),
                     time_of_sighting='10:00', onah='yom', duration_days=1)
    db.session.add(without)
    db.session.commit()
    assert without.tvila_date is None and without.shiva_nekiim_start is None
ok('ראייה בלי הפסק מחזירה None ולא נופלת')


print('\n=== באתר: ההפסק קוצץ אורך שחורג ממנו ===')

response = client.post(f'/edit_veeset/{veeset_id}', data={
    'date': again.gregorian_date.isoformat(), 'time': '11:30',
    'duration_days': '9', 'notes': ''}, follow_redirects=True)
text = response.get_data(as_text=True)
capped = load(veeset_id)
assert capped.duration_days == 5, capped.duration_days
assert capped.hefsek_date == original_hefsek
assert 'ההפסק הוא הקובע' in text, text[:400]
ok('אורך 9 קוצר ל-5 לפי ההפסק, וההודעה מסבירה למה')


print('\n=== באתר: שינוי תאריך הראייה מנתק את ההפסק ===')

moved = load(veeset_id)
client.post(f'/edit_veeset/{veeset_id}', data={
    'date': (moved.gregorian_date - timedelta(days=1)).isoformat(),
    'time': '11:30', 'duration_days': '2', 'notes': ''}, follow_redirects=True)
detached = load(veeset_id)
assert detached.hefsek_date is None, 'ההפסק נשאר אחרי שינוי תאריך'
assert detached.tvila_date is None and detached.shiva_nekiim_start is None
ok('ההפסק נמחק רק כששינו את תאריך הראייה עצמו')

with app.app_context():
    veeset = db.session.get(Veeset, veeset_id)
    assert hefsek_still_valid(veeset, veeset.gregorian_date) is False
    veeset.hefsek_date = veeset.gregorian_date + timedelta(days=4)
    db.session.commit()
    assert hefsek_still_valid(veeset, veeset.gregorian_date) is True
    assert hefsek_still_valid(veeset, veeset.gregorian_date - timedelta(days=1)) is False
ok('hefsek_still_valid תלוי רק בתאריך הראייה')


print('\n=== באתר: סיום ראייה בתאריך עתידי ===')

fresh = new_veeset(days_ago=3, duration=1)
response = client.post(f'/end_veeset/{fresh}', data={
    'end_date': (TODAY + timedelta(days=2)).isoformat(),
    'end_time': '20:00'}, follow_redirects=True)
assert 'תאריך עתידי' in response.get_data(as_text=True)
assert load(fresh).duration_days == 1
ok('סיום ראייה בתאריך עתידי נדחה')

client.post(f'/end_veeset/{fresh}', data={
    'end_date': (TODAY - timedelta(days=1)).isoformat(),
    'end_time': '20:00'}, follow_redirects=True)
assert load(fresh).duration_days == 3
ok('סיום ראייה בתאריך שעבר מתקבל')


print('\n=== ב-API ===')

headers = {'X-API-Key': api_key}
response = client.post('/api/vesetot', headers=headers, json={
    'gregorian_date': (TODAY - timedelta(days=1)).isoformat(),
    'time': '10:00', 'duration_days': 5})
assert response.status_code == 400, response.status_code
assert 'עוד לא עבר' in response.get_json()['message']
ok('הוספה עם אורך עתידי מחזירה 400')

response = client.post('/api/vesetot', headers=headers, json={
    'gregorian_date': (TODAY - timedelta(days=5)).isoformat(),
    'time': '10:00', 'duration_days': 3})
assert response.status_code in (200, 201), response.status_code

api_veeset = new_veeset(days_ago=12, duration=2, hefsek_offset=4)
response = client.put(f'/api/vesetot/{api_veeset}', headers=headers,
                      json={'duration_days': 9})
assert response.status_code == 200, response.get_json()
assert load(api_veeset).duration_days == 5
assert load(api_veeset).hefsek_date is not None
ok('עדכון ב-API נחתך לפי ההפסק ואינו מוחק אותו')

response = client.put(f'/api/vesetot/{api_veeset}', headers=headers,
                      json={'duration_days': 30})
assert response.status_code == 400
ok('עדכון ב-API עם אורך עתידי מחזיר 400')


print('\n\nALL SIGHTING TESTS PASSED')
