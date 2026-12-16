"""
בדיקות לניווט: חזרה לתפריט אחרי כל פעולה, הקשה 0, וכמה סיבובים בשיחה אחת.
הרצה: python test_navigation.py
"""
import os
import sys
import tempfile
from datetime import date, timedelta
from urllib.parse import urlencode

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ['DATABASE_URL'] = 'sqlite:///' + tempfile.mktemp(suffix='.db').replace('\\', '/')
os.environ['SECRET_KEY'] = 'test'
os.environ['YEMOT_API_SECRET'] = 's3cret'

from main import create_app
from extensions import db
from models import (User, Veeset, Reminder, Community, LeaderGroup,
                    generate_join_code)

app = create_app()
client = app.test_client()
WOMAN = '0561000001'
LEADER = '0561000002'


def ok(label):
    print(f'  ok  {label}')


with app.app_context():
    community = Community(name='עדה', settings_mode='open')
    db.session.add(community)
    db.session.commit()
    group = LeaderGroup(community_id=community.id, name='הרב',
                        join_code=generate_join_code())
    db.session.add(group)
    db.session.commit()
    for phone, name, leads in ((WOMAN, 'שרה', None), (LEADER, 'הרב', group.id)):
        user = User(phone=phone, name=name, is_approved=True,
                    group_id=group.id, leads_group_id=leads,
                    use_auto_times=False, custom_hanetz='06:00',
                    custom_shkia='19:00')
        user.set_pin('7391')
        db.session.add(user)
    db.session.commit()
    woman_id = User.query.filter_by(phone=WOMAN).one().id


class Call:
    """
    שיחה אחת. ימות מצרפת בכל בקשה את כל הערכים שכבר נאספו, ולכן גם כאן
    הפרמטרים מצטברים ולא מתאפסים בין סיבובים.
    """

    def __init__(self, phone, pin='7391'):
        self.pairs = [('secret', 's3cret'), ('ApiPhone', phone),
                      ('ApiCallId', 'nav-1'), ('pin', pin)]

    def press(self, **params):
        for key, value in params.items():
            self.pairs.append((key, value))
        response = client.get('/yemot?' + urlencode(self.pairs, doseq=True))
        return response.get_data(as_text=True)


print('=== שיחה אחת, כמה סיבובים ===')

call = Call(WOMAN)
answer = call.press()
assert 'menu,no' in answer and 'לדיווחים ועדכונים' in answer
ok('סיבוב 1 — התפריט הראשי')

answer = call.press(menu='2')
assert 'menu,no' in answer, answer
ok('סיבוב 2 — ימי פרישה, וחזרה לתפריט')

answer = call.press(menu='3', sg_menu='1')
assert 'menu,no' in answer and 'אין ראיות' in answer
ok('סיבוב 3 — ראיות אחרונות, וחזרה לתפריט')

answer = call.press(menu='1', rp_menu='1', rep_when='1', rep_confirm='1')
assert 'נרשמה בהצלחה' in answer, answer
assert 'menu,no' in answer, 'אחרי דיווח צריך לחזור לתפריט'
assert 'go_to_folder=hangup' not in answer
ok('סיבוב 4 — דיווח ראייה, ובלי ניתוק')

with app.app_context():
    assert Veeset.query.filter_by(user_id=woman_id).count() == 1
ok('נרשמה ראייה אחת')

answer = call.press(menu='3', sg_menu='1')
assert 'הראייה האחרונה נרשמה' in answer and 'menu,no' in answer
ok('סיבוב 5 — הראייה שדווחה נשמעת באותה שיחה')

# חזרה לענף הדיווח עם אותם ערכים — אסור שתיווצר ראייה שנייה
answer = call.press(menu='1')
with app.app_context():
    assert Veeset.query.filter_by(user_id=woman_id).count() == 1, \
        'דיווח כפול באותה שיחה'
ok('סיבוב 6 — חזרה לדיווח אינה יוצרת ראייה שנייה')

answer = call.press(menu='9')
assert 'להתראות' in answer and 'go_to_folder=hangup' in answer
ok('סיבוב 7 — 9 עדיין מנתק')


print('\n=== הקשה 0 מחזירה לתפריט ===')

SUBMENUS = [
    ('דיווחים ועדכונים', {'menu': '1', 'rp_menu': '0'}),
    ('דיווח ראייה', {'menu': '1', 'rp_menu': '1', 'rep_when': '0'}),
    ('הריון', {'menu': '1', 'rp_menu': '2', 'rp_preg_start': '0'}),
    ('הפסק טהרה', {'menu': '1', 'rp_menu': '3', 'rp_hef_when': '0'}),
    ('ראיות אחרונות', {'menu': '3', 'sg_menu': '0'}),
    ('טווח תאריכים', {'menu': '3', 'sg_menu': '3', 'sg_range': '0'}),
    ('סוג תזכורת', {'menu': '5', 'rem_title': '0'}),
    ('מתי תזכורת', {'menu': '5', 'rem_title': '2', 'rem_when': '0'}),
    ('הגדרות', {'menu': '6', 'set_menu': '0'}),
    ('מנהג', {'menu': '6', 'set_menu': '3', 'set_value': '0'}),
    ('ימי הספירה', {'menu': '6', 'set_menu': '7', 'set_sfira': '0'}),
    ('שעות תזכורת', {'menu': '6', 'set_menu': '8', 'set_hours': '0'}),
]
for label, params in SUBMENUS:
    fresh = Call(WOMAN)
    answer = fresh.press(**params)
    assert 'menu,no' in answer, f'{label}: 0 לא החזיר לתפריט — {answer[:120]}'
    assert 'go_to_folder=hangup' not in answer, f'{label}: 0 ניתק'
ok(f'{len(SUBMENUS)} תתי תפריטים — 0 מחזיר לתפריט הראשי בלי לנתק')

fresh = Call(WOMAN)
answer = fresh.press(menu='1', rp_menu='1')
assert 'לחזרה לתפריט הקישי 0' in answer, answer
assert ',1.2.3.4.0,' in answer, answer
ok('האפשרות נשמעת, ו-0 נמצא ברשימת הספרות המותרות')

# 0 אינו שומר דבר
with app.app_context():
    before = Reminder.query.count()
fresh = Call(WOMAN)
fresh.press(menu='5', rem_title='2', rem_when='1', rem_time='0900')
fresh2 = Call(WOMAN)
fresh2.press(menu='5', rem_title='0')
with app.app_context():
    assert Reminder.query.count() == before + 1
ok('0 יוצא בלי לשמור')


print('\n=== המדריך ===')

lead = Call(LEADER)
answer = lead.press()
assert 'ld_menu,no' in answer and 'ניהול הקבוצה' in answer
ok('סיבוב 1 — תפריט הניהול')

answer = lead.press(ld_menu='1')
assert 'ld_menu,no' in answer and 'הגדרות הקבוצה' in answer
ok('סיבוב 2 — הגדרות הקבוצה, וחזרה לתפריט הניהול')

answer = lead.press(ld_menu='2', ld_minhag='1', ld_value='1')
assert 'ld_menu,no' in answer, 'שינוי מנהג צריך לחזור לתפריט הניהול'
assert 'go_to_folder=hangup' not in answer
with app.app_context():
    assert db.session.get(LeaderGroup, 1).minhag_or_zarua is True
ok('סיבוב 3 — שינוי מנהג לקבוצה, וחזרה לתפריט')

answer = lead.press(ld_menu='4', ld_msg_target='1', ld_msg_rec='001')
assert 'ההודעה נשמרה' in answer and 'ld_menu,no' in answer
ok('סיבוב 4 — הקלטת הודעה, וחזרה לתפריט')

for label, params in (('בחירת מנהג', {'ld_menu': '2', 'ld_minhag': '0'}),
                      ('ערך מנהג', {'ld_menu': '2', 'ld_minhag': '1',
                                    'ld_value': '0'}),
                      ('יעד הודעה', {'ld_menu': '4', 'ld_msg_target': '0'}),
                      ('משתמשת', {'ld_menu': '3', 'ld_phone': WOMAN,
                                  'ld_member_menu': '0'})):
    fresh = Call(LEADER)
    answer = fresh.press(**params)
    assert 'ld_menu,no' in answer, f'{label}: 0 לא החזיר לתפריט הניהול'
ok('0 בתתי התפריטים של המדריך מחזיר לתפריט הניהול')

answer = Call(LEADER).press(ld_menu='8')
assert 'menu,no' in answer and 'לדיווחים ועדכונים' in answer
ok('8 מעביר את המדריך לתפריט האישי, כמו כל משתמשת')

answer = Call(LEADER).press(ld_menu='9')
assert 'להתראות' in answer and 'go_to_folder=hangup' in answer
ok('9 עדיין מנתק')


print('\n=== הבלם עדיין עובד ===')

flood = Call(WOMAN)
for _ in range(45):
    flood.pairs.append(('menu', '2'))
answer = flood.press()
assert 'אירעה תקלה' in answer and 'go_to_folder=hangup' in answer
ok('לולאה במהירות מכונה עדיין נעצרת')


print('\n\nALL NAVIGATION TESTS PASSED')
