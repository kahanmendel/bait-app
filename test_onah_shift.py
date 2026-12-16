"""
בדיקות להזזת עונת לילה ליום העברי הבא.
הרצה: python test_onah_shift.py
"""
import os
import sys
import tempfile
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ['DATABASE_URL'] = 'sqlite:///' + tempfile.mktemp(suffix='.db').replace('\\', '/')
os.environ['SECRET_KEY'] = 'test'
os.environ['YEMOT_API_SECRET'] = 's3cret'

from hdate import HebrewDate

from main import create_app
from extensions import db
from models import User, Veeset, VesetKavua
from logic.onah import hebrew_anchor_date, is_after_sunset
from logic.calculations import (calc_haflagah, calc_onah_beinonit,
                                calc_yom_hachodesh, get_or_zarua)
from logic.kavua import check_kavua
from logic.recalculate import recalculate_all

app = create_app()
client = app.test_client()
PHONE = '0505000001'
SHKIA = '19:00'


def ok(label):
    print(f'  ok  {label}')


with app.app_context():
    user = User(phone=PHONE, name='שרה', is_approved=True, use_auto_times=False,
                custom_hanetz='06:00', custom_shkia=SHKIA)
    user.set_pin('1234')
    db.session.add(user)
    db.session.commit()
    user_id = user.id


def sighting(g_date, clock, duration=1, persist=False):
    """ראייה עם עוגן אמיתי, לפי שעות המשתמשת."""
    with app.app_context():
        owner = db.session.get(User, user_id)
        veeset = Veeset(user_id=user_id, gregorian_date=g_date,
                        time_of_sighting=clock, duration_days=duration,
                        onah='layla' if is_after_sunset(clock, g_date, owner)
                        else 'yom')
        if persist:
            db.session.add(veeset)
            db.session.commit()
            db.session.refresh(veeset)
            return veeset
        veeset.user = owner
        return veeset


print('=== גבול ההזזה ===')

DAY = date(2026, 11, 17)
with app.app_context():
    owner = db.session.get(User, user_id)
    for clock, shifted in (('05:00', False), ('10:00', False), ('18:59', False),
                           ('19:00', True), ('21:00', True), ('23:59', True)):
        anchor = hebrew_anchor_date(clock, DAY, owner)
        assert (anchor != DAY) is shifted, (clock, anchor)
ok(f'עד {SHKIA} אין הזזה, ומהשקיעה והלאה היום העברי הוא הבא')

with app.app_context():
    owner = db.session.get(User, user_id)
    # לפני הנץ זו עונת לילה, אבל היום העברי כבר התחיל אמש ולכן אין הזזה
    assert hebrew_anchor_date('05:00', DAY, owner) == DAY
    assert not is_after_sunset('05:00', DAY, owner)
ok('ראייה לפני הנץ היא עונת לילה ובכל זאת אינה מוזזת')


print('\n=== התאריך העברי של הראייה ===')

day_one = sighting(DAY, '10:00')
night_one = sighting(DAY, '21:00')
assert day_one.hebrew_anchor == DAY
assert night_one.hebrew_anchor == DAY + timedelta(days=1)
assert night_one.hebrew_date.day == day_one.hebrew_date.day + 1
assert day_one.hebrew_date_str != night_one.hebrew_date_str
assert not day_one.shifted_to_next_day and night_one.shifted_to_next_day
ok(f'{day_one.hebrew_date_str} מול {night_one.hebrew_date_str} — אותו תאריך לועזי')


print('\n=== ימי הפרישה זזים איתה ===')

assert calc_onah_beinonit(day_one)['gregorian_date'] == DAY + timedelta(days=29)
assert calc_onah_beinonit(night_one)['gregorian_date'] == DAY + timedelta(days=30)
ok('עונה בינונית: יום 30 מהיום העברי, ולכן מאוחרת ביום לראייה שבלילה')

day_yh = calc_yom_hachodesh(day_one)
night_yh = calc_yom_hachodesh(night_one)
assert HebrewDate.from_gdate(day_yh['gregorian_date']).day == day_one.hebrew_date.day
assert HebrewDate.from_gdate(night_yh['gregorian_date']).day == night_one.hebrew_date.day
assert night_yh['gregorian_date'] != day_yh['gregorian_date']
ok('יום החודש נגזר מהיום העברי המוזז')


print('\n=== הפלגה ===')

prev_night = sighting(DAY - timedelta(days=30), '21:00')
both_shifted = calc_haflagah(prev_night, night_one)[0]
prev_day = sighting(DAY - timedelta(days=30), '10:00')
only_last = calc_haflagah(prev_day, night_one)[0]

assert both_shifted['haflagah_days'] == 31
ok('שתי הראיות בלילה — ההפלגה כמו שהייתה, כי שתיהן זזו יחד')
assert only_last['haflagah_days'] == 32
ok('רק האחרונה בלילה — ההפלגה גדלה ביום, כי רק היא זזה')


print('\n=== אור זרוע התהפך ===')

expected_yom = {'type': 'yom_hachodesh', 'gregorian_date': DAY, 'onah': 'yom',
                'hebrew_date': 'x', 'label': 'בדיקה'}
or_zarua_yom = get_or_zarua(expected_yom)
assert or_zarua_yom['onah'] == 'layla'
assert or_zarua_yom['gregorian_date'] == DAY
ok('לפני עונת יום — ליל אותו יום עברי, כלומר אותו עוגן')

expected_layla = {**expected_yom, 'onah': 'layla'}
or_zarua_layla = get_or_zarua(expected_layla)
assert or_zarua_layla['onah'] == 'yom'
assert or_zarua_layla['gregorian_date'] == DAY - timedelta(days=1)
ok('לפני עונת לילה — יום היום העברי הקודם')


print('\n=== וסת קבועה נקבעת ביום העברי הנכון ===')

# שלוש ראיות שבלילה. היום העברי שלהן מאוחר ביום מהיום העברי של
# התאריך הלועזי שבו הן נרשמו
with app.app_context():
    base = date.today() - timedelta(days=75)
    nights = []
    for _ in range(3):
        nights.append(sighting(base, '21:00'))
        hd = HebrewDate.from_gdate(base + timedelta(days=1))
        nxt = base + timedelta(days=29)
        hn = HebrewDate.from_gdate(nxt + timedelta(days=1))
        if hn.month == hd.month:
            nxt += timedelta(days=2)
            hn = HebrewDate.from_gdate(nxt + timedelta(days=1))
        base = HebrewDate(hn.year, hn.month, hd.day).to_gdate() - timedelta(days=1)

    hebrew_days = [v.hebrew_date.day for v in nights]
    civil_days = [HebrewDate.from_gdate(v.gregorian_date).day for v in nights]
    print(f'    ימים עבריים לפי העוגן:        {hebrew_days}')
    print(f'    ימים עבריים לפי התאריך הלועזי: {civil_days}')
    assert len(set(hebrew_days)) == 1, hebrew_days

    kavua = check_kavua(nights)
    assert kavua is not None, 'הקבועה לא זוהתה'
    assert kavua['type'] == 'yom_hachodesh'
    assert kavua['hebrew_day'] == hebrew_days[0]
ok(f'הקבועה נקבעת ביום {hebrew_days[0]} העברי, ולא ביום '
   f'{civil_days[0]} שהיה נקבע לפי התאריך הלועזי')


print('\n=== מקצה לקצה בשלוחה הטלפונית ===')


def yemot(**params):
    params.update({'secret': 's3cret', 'ApiPhone': PHONE, 'ApiCallId': 'c',
                   'pin': '1234'})
    return client.get('/yemot', query_string=params).get_data(as_text=True)


yesterday = date.today() - timedelta(days=1)
answer = yemot(menu='1', rp_menu='1', rep_when='3', rep_time='2100')
expected_hebrew = (yesterday + timedelta(days=1)).strftime('%d/%m/%Y')
assert f'dateH-{expected_hebrew}' in answer, answer
assert 'עונת לילה' in answer
ok(f'דיווח על 21:00 אתמול — מוקרא התאריך העברי של {expected_hebrew}')

answer = yemot(menu='1', rp_menu='1', rep_when='3', rep_time='1000')
assert f'dateH-{yesterday.strftime("%d/%m/%Y")}' in answer, answer
ok('דיווח על 10:00 אתמול — מוקרא התאריך העברי של אותו יום')

answer = yemot(menu='1', rp_menu='1', rep_when='3', rep_time='2100', rep_confirm='1')
assert f'dateH-{expected_hebrew}' in answer
with app.app_context():
    saved = Veeset.query.filter_by(user_id=user_id,
                                   gregorian_date=yesterday).one()
    assert saved.onah == 'layla'
    assert saved.hebrew_anchor == yesterday + timedelta(days=1)
    assert saved.hebrew_date_str == saved.hebrew_date_str
ok('הראייה נשמרה בתאריך הלועזי שלה, והתאריך העברי הוא של היום הבא')

# הראייה מאתמול ב-21:00 שייכת ליום העברי של היום, ולכן היא נאמרת
# בניסוח יחסי ולא בתאריך מלא
answer = yemot(menu='3', sg_menu='1')
assert 'הלילה' in answer, answer
ok('הקראת הראייה האחרונה אומרת הלילה, לפי היום העברי שאליו היא שייכת')


print('\n\nALL ONAH SHIFT TESTS PASSED')
