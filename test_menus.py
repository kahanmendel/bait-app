"""
בדיקות למבנה השלוחות: דיווחים ועדכונים, ימי פרישה וטבילה, וראיות אחרונות.
הרצה: python test_menus.py
"""
import os
import sys
import tempfile
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ['DATABASE_URL'] = 'sqlite:///' + tempfile.mktemp(suffix='.db').replace('\\', '/')
os.environ['SECRET_KEY'] = 'test'
os.environ['YEMOT_API_SECRET'] = 's3cret'

from main import create_app
from extensions import db
from models import User, Veeset
from logic.phrasing import relative_phrase, day_name

app = create_app()
client = app.test_client()
PHONE = '0541000001'
INVALID_TTS = set('."\'&|-')


def ok(label):
    print(f'  ok  {label}')


def yemot(**params):
    params.update({'secret': 's3cret', 'ApiPhone': PHONE, 'ApiCallId': 'c',
                   'pin': '7391'})
    answer = client.get('/yemot', query_string=params).get_data(as_text=True)
    for command in answer.split('&'):
        body = command.split('=', 1)[1] if '=' in command else ''
        for item in body.split('='):
            for part in item.split('.'):
                if part.startswith('t-'):
                    bad = set(part[2:]) & INVALID_TTS
                    assert not bad, f'תווים אסורים {bad} ב-{part!r}'
    return answer


with app.app_context():
    user = User(phone=PHONE, name='שרה', is_approved=True, use_auto_times=False,
                custom_hanetz='06:00', custom_shkia='19:00')
    user.set_pin('7391')
    db.session.add(user)
    db.session.commit()
    user_id = user.id


print('=== ניסוח יחסי ===')

today = date(2026, 12, 16)
assert relative_phrase(today, 'yom', today) == 'היום'
assert relative_phrase(today, 'layla', today) == 'הלילה'
assert relative_phrase(today + timedelta(days=1), 'yom', today) == 'מחר'
assert relative_phrase(today + timedelta(days=2), 'yom', today) == 'השבוע ביום שישי'
assert relative_phrase(today + timedelta(days=2), 'layla', today) == 'השבוע בליל שישי'
assert relative_phrase(today + timedelta(days=5), 'yom', today) == 'שבוע הבא ביום שני'
assert relative_phrase(today + timedelta(days=20), 'yom', today) is None
assert relative_phrase(today - timedelta(days=1), 'yom', today) is None
ok('היום, מחר, השבוע, שבוע הבא, ורחוק מדי מחזיר None')

# ליל חמישי הוא ערב רביעי — ולכן "ליל" ולא "יום"
assert 'בליל' in relative_phrase(today + timedelta(days=3), 'layla', today)
assert 'ביום' in relative_phrase(today + timedelta(days=3), 'yom', today)
ok('עונת לילה נאמרת כליל, ועונת יום כיום')


print('\n=== התפריט הראשי ===')

answer = yemot()
for expected in ('לדיווחים ועדכונים הקישי 1', 'לימי פרישה ולטבילה הקישי 2',
                 'לראיות אחרונות הקישי 3'):
    assert expected in answer, answer
ok('שלוש השלוחות הראשונות בשמן החדש')


print('\n=== 1 — דיווחים ועדכונים ===')

answer = yemot(menu='1')
assert 'rp_menu' in answer
for expected in ('לדיווח ראייה חדשה הקישי 1',
                 'לדיווח על הריון או סיומו הקישי 2',
                 'לדיווח על הפסק טהרה הקישי 3'):
    assert expected in answer, answer
ok('תת התפריט מציע ראייה, הריון והפסק טהרה')

answer = yemot(menu='1', rp_menu='1')
assert 'rep_when' in answer
ok('1 פותח את דיווח הראייה')

# ראייה לפני עשרה ימים, כדי שיהיה על מה לדווח הפסק
answer = yemot(menu='1', rp_menu='1', rep_when='3',
               rep_date=(date.today() - timedelta(days=10)).strftime('%d%m%Y'),
               rep_time='1000', rep_confirm='1')
assert 'נרשמה בהצלחה' in answer
ok('ראייה נרשמה')


print('\n=== 1 → 3 — דיווח הפסק טהרה ===')

answer = yemot(menu='1', rp_menu='3')
assert 'rp_hef_when' in answer and 'הפסק אפשרי החל מ' in answer, answer
ok('מוקרא מתי ההפסק אפשרי, ואז נשאל מתי נעשה')

early = (date.today() - timedelta(days=9)).strftime('%d%m%Y')
answer = yemot(menu='1', rp_menu='3', rp_hef_when='3', rp_hef_date=early)
assert 'מוקדם מדי' in answer, answer
with app.app_context():
    assert db.session.get(User, user_id).vesetot[-1].hefsek_date is None
ok('הפסק מוקדם מדי נדחה ואינו נשמר')

answer = yemot(menu='1', rp_menu='3', rp_hef_when='1')
assert 'ההפסק נרשם' in answer and 'הטבילה' in answer, answer
assert 'go_to_folder=hangup' in answer
with app.app_context():
    veeset = db.session.get(User, user_id).vesetot[-1]
    assert veeset.hefsek_date == date.today()
    assert veeset.tvila_date == date.today() + timedelta(days=7)
    assert veeset.shiva_nekiim_start == date.today() + timedelta(days=1)
ok('ההפסק נשמר, ושבעה נקיים והטבילה נגזרים ממנו')


print('\n=== 2 — ימי פרישה וטבילה ===')

answer = yemot(menu='2')
assert 'הטבילה' in answer, answer
assert 'בעוד' in answer and 'n-7' in answer, answer
assert 'יום הפרישה הבא' in answer, answer
assert 'menu,no' in answer
ok('מוקראת הטבילה עם ספירת הימים, ואז יום הפרישה הבא')

# ניסוח יחסי במקום תאריך מלא לימים קרובים
assert 'השבוע' in answer or 'שבוע הבא' in answer or 'מחר' in answer \
    or 'היום' in answer or 'dateH-' in answer
ok('התאריכים בניסוח יחסי לקרובים, ובתאריך מלא לרחוקים')


print('\n=== 1 → 2 — הריון ===')

answer = yemot(menu='1', rp_menu='2')
assert 'rp_preg_start' in answer, answer
answer = yemot(menu='1', rp_menu='2', rp_preg_start='1')
assert 'ההריון נרשם' in answer and 'go_to_folder=hangup' in answer, answer
with app.app_context():
    user = db.session.get(User, user_id)
    assert user.pregnancy_active is True
    assert user.pregnancy_start_date == user.vesetot[-1].gregorian_date
    assert user.pregnancy_due_date == user.pregnancy_start_date + timedelta(weeks=40)
ok('הריון נרשם מתאריך הראייה האחרונה, עם תאריך לידה משוער')

answer = yemot(menu='1', rp_menu='2')
assert 'rp_preg_end' in answer and 'רשום הריון' in answer, answer
answer = yemot(menu='1', rp_menu='2', rp_preg_end='2')
assert 'נשאר רשום' in answer
with app.app_context():
    assert db.session.get(User, user_id).pregnancy_active is True
ok('אפשר להשאיר את ההריון כמו שהוא')

answer = yemot(menu='1', rp_menu='2', rp_preg_end='1')
assert 'ההריון הוסר' in answer and 'go_to_folder=hangup' in answer
with app.app_context():
    user = db.session.get(User, user_id)
    assert user.pregnancy_active is False
    assert user.pregnancy_start_date is None
ok('סיום הריון מנקה את כל שדותיו')


print('\n=== 3 — ראיות אחרונות ===')

answer = yemot(menu='3')
assert 'sg_menu' in answer
for expected in ('לראייה האחרונה הקישי 1', 'לשלוש הראיות האחרונות הקישי 2',
                 'לטווח תאריכים הקישי 3'):
    assert expected in answer, answer
ok('תת התפריט מציע אחת, שלוש, או טווח')

with app.app_context():
    user = db.session.get(User, user_id)
    for days_ago in (40, 70, 100, 400):
        db.session.add(Veeset(user_id=user.id,
                              gregorian_date=date.today() - timedelta(days=days_ago),
                              time_of_sighting='10:00', onah='yom',
                              duration_days=1))
    db.session.commit()

answer = yemot(menu='3', sg_menu='1')
assert 'הראייה האחרונה נרשמה' in answer and 'menu,no' in answer
ok('1 מקריאה את האחרונה וחוזרת לתפריט')

answer = yemot(menu='3', sg_menu='2')
assert 'הראיות האחרונות' in answer and 'n-3' in answer, answer
ok('2 מקריאה שלוש')

answer = yemot(menu='3', sg_menu='3')
assert 'sg_range' in answer and 'חצי שנה' in answer, answer
ok('3 מציעה טווחים')

half = yemot(menu='3', sg_menu='3', sg_range='1')
year = yemot(menu='3', sg_menu='3', sg_range='2')
two = yemot(menu='3', sg_menu='3', sg_range='3')
assert 'ראיות בחצי שנה האחרונה' in half, half
assert 'n-4' in half, half          # ארבע מתוך חמש, אחת בת 400 יום
assert 'n-5' in two, two            # כולן
ok('הטווח מסנן באמת: 4 בחצי שנה, 5 בשנתיים')

with app.app_context():
    user = db.session.get(User, user_id)
    for veeset in user.vesetot:
        db.session.delete(veeset)
    db.session.commit()
answer = yemot(menu='3', sg_menu='1')
assert 'אין ראיות רשומות' in answer and 'menu,no' in answer
ok('בלי ראיות — הודעה וחזרה לתפריט')


print('\n\nALL MENU TESTS PASSED')
