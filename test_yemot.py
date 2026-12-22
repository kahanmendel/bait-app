"""
בדיקת קצה לקצה של שלוחת ימות — מריצה שיחה מלאה מול test client של Flask.
הרצה: python test_yemot.py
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

PHONE = '0501234567'
SECRET = 's3cret'
# תווים שאסור שיופיעו בתוך טקסט TTS שנשלח לימות
INVALID_TTS_CHARS = set('."\'&|-')

app = create_app()


def call(client, **params):
    params.setdefault('secret', SECRET)
    params.setdefault('ApiPhone', PHONE)
    params.setdefault('ApiCallId', 'call-1')
    params.setdefault('ApiExtension', '2')
    response = client.get('/yemot', query_string=params)
    assert response.status_code == 200, response.status_code
    assert response.mimetype == 'text/plain', response.mimetype
    return response.get_data(as_text=True)


def check(label, text, must_contain=()):
    print(f'\n--- {label} ---\n{text}')
    for needle in must_contain:
        assert needle in text, f'{label}: missing {needle!r}'
    for command in text.split('&'):
        body = command.split('=', 1)[1] if '=' in command else ''
        for item in body.split('='):
            for part in item.split('.'):
                if part.startswith('t-'):
                    bad = set(part[2:]) & INVALID_TTS_CHARS
                    assert not bad, f'{label}: invalid TTS chars {bad} in {part!r}'


with app.app_context():
    user = User(phone=PHONE, name='שרה', is_approved=True, use_auto_times=False,
                custom_hanetz='06:00', custom_shkia='19:00')
    user.set_pin('1234')
    db.session.add(user)
    db.session.commit()

client = app.test_client()

# מספר לא מוכר מגיע למסלול ההרשמה — הזרימה המלאה נבדקת ב-test_accounts.py
response = client.get('/yemot', query_string={'secret': SECRET, 'ApiPhone': '0500000000'})
check('unknown caller', response.get_data(as_text=True),
      ['אינו רשום', 'לבקשת הצטרפות להקיש 1', 'reg_start,'])

response = client.get('/yemot', query_string={'secret': 'wrong', 'ApiPhone': PHONE})
check('bad secret', response.get_data(as_text=True), ['שגיאת הגדרה'])

# ימות מצרפת את הפרמטרים שלה בסימן שאלה נוסף כשהסוד נמצא בתוך api_link
response = client.get('/yemot?secret=' + SECRET + '?ApiCallId=abc&ApiPhone=' + PHONE)
check('secret with appended query', response.get_data(as_text=True),
      ['read=', 'pin,no,8,4,7,No,no,no,,,3,,,'])

response = client.get('/yemot', query_string={'secret': SECRET, 'ApiPhone': PHONE,
                                              'hangup': 'yes'})
assert response.get_data(as_text=True) == '', 'hangup should return empty'
print('\n--- hangup --- (empty ok)')

check('ask pin', call(client), ['read=', 'pin,no,8,4,7,No,no,no,,,3,,,'])
check('bad pin', call(client, pin='9999'), ['שגוי', 'go_to_folder=hangup'])
check('main menu', call(client, pin='1234'),
      ['שלום שרה', 'menu,no,1,1,7,No,no,no,,1.2.3.4.5.6.9,,,,'])
check('last, empty', call(client, pin='1234', menu='3', sg_menu='1'),
      ['אין ראיות רשומות', 'menu,no'])

check('report step when', call(client, pin='1234', menu='1', rp_menu='1'),
      ['rep_when,no,1,1,7,No,no,no,,1.2.3.4.0,,,,'])
check('report step time', call(client, pin='1234', menu='1', rp_menu='1', rep_when='2'),
      ['rep_time,no,4,4,7,Time,'])
check('report confirm', call(client, pin='1234', menu='1', rp_menu='1', rep_when='2', rep_time='1430'),
      ['rep_confirm', 'dateH-', 'n-14', 'n-30'])
check('report cancel', call(client, pin='1234', menu='1', rp_menu='1', rep_when='2',
                            rep_time='1430', rep_confirm='2'),
      ['בוטל', 'menu,no'])
check('report bad time', call(client, pin='1234', menu='1', rp_menu='1', rep_when='2', rep_time='9999'),
      ['אינה תקינה'])
check('report future date', call(client, pin='1234', menu='1', rp_menu='1', rep_when='4',
                                 rep_date='01019999'),
      ['עתידי'])
# עם typing_playback_mode ימות מחזירה את הערך מפורמט ולא כספרות גולמיות
check('formatted time from yemot', call(client, pin='1234', menu='1', rp_menu='1',
                                        rep_when='2', rep_time='10-10'),
      ['rep_confirm', 'n-10'])
assert 'אינה תקינה' not in call(client, pin='1234', menu='1', rp_menu='1',
                                rep_when='2', rep_time='00-05')
check('formatted date from yemot', call(client, pin='1234', menu='1', rp_menu='1',
                                        rep_when='4', rep_date='01-01-2026',
                                        rep_time='08-30'),
      ['rep_confirm', 'dateH-'])
print('  ok  formatted Date and Time values are accepted')

check('report save', call(client, pin='1234', menu='1', rp_menu='1', rep_when='2',
                          rep_time='1430', rep_confirm='1'),
      ['נרשמה בהצלחה', 'עונת יום', 'menu,no'])

with app.app_context():
    saved = Veeset.query.all()
    assert len(saved) == 1, saved
    assert saved[0].time_of_sighting == '14:30'
    assert saved[0].onah == 'yom'
    assert saved[0].notes == 'דיווח טלפוני'
    print('\n--- DB --- saved:', saved[0].gregorian_date, saved[0].time_of_sighting,
          saved[0].onah)

# הראייה נשמרה היום, ולכן היא נאמרת בניסוח יחסי ולא בתאריך מלא
check('last', call(client, pin='1234', menu='3', sg_menu='1'),
      ['האחרונה', 'היום', 'menu,no'])
check('upcoming', call(client, pin='1234', menu='2'),
      ['יום הפרישה הבא', 'menu,no'])
check('reminders', call(client, pin='1234', menu='4'),
      ['אין תזכורות', 'menu,no'])
check('exit', call(client, pin='1234', menu='9'), ['להתראות', 'go_to_folder=hangup'])

print('\n=== 5 — הוספת תזכורת ===')
check('reminder title menu', call(client, pin='1234', menu='5'),
      ['rem_title,', 'הפסק טהרה'])
check('reminder date menu', call(client, pin='1234', menu='5', rem_title='2'),
      ['rem_when,'])
check('reminder time', call(client, pin='1234', menu='5', rem_title='2',
                            rem_when='2'),
      ['rem_time,'])
check('reminder past date', call(client, pin='1234', menu='5', rem_title='2',
                                 rem_when='3', rem_date='01012020'),
      ['תאריך שעבר'])
check('reminder saved', call(client, pin='1234', menu='5', rem_title='2',
                             rem_when='2', rem_time='20-15'),
      ['התזכורת נקבעה', 'טבילה', 'menu,no'])
with app.app_context():
    from models import Reminder
    saved_reminder = Reminder.query.filter_by(type='personal').one()
    assert saved_reminder.title == 'טבילה', saved_reminder.title
    assert saved_reminder.time_of_day == '20:15', saved_reminder.time_of_day
    assert saved_reminder.gregorian_date == date.today() + timedelta(days=1)
    print('  ok  reminder stored with the formatted time parsed correctly')

check('reminders now lists it', call(client, pin='1234', menu='4'),
      ['טבילה', 'menu,no'])

print('\n=== 6 — הגדרות ===')
check('settings menu', call(client, pin='1234', menu='6'),
      ['set_menu,', 'אור זרוע'])
check('settings readout', call(client, pin='1234', menu='6', set_menu='1'),
      ['ההגדרות הנוכחיות', 'menu,no'])
check('minhag prompt', call(client, pin='1234', menu='6', set_menu='3'),
      ['אור זרוע', 'מבוטל', 'set_value,'])
check('minhag enabled', call(client, pin='1234', menu='6', set_menu='3',
                             set_value='1'),
      ['אור זרוע', 'מופעל'])
with app.app_context():
    assert User.query.filter_by(phone=PHONE).one().minhag_or_zarua is True
    print('  ok  minhag persisted')

check('sfira changed', call(client, pin='1234', menu='6', set_menu='7',
                            set_sfira='2'),
      ['ימי הספירה עודכנו', 'n-4'])
check('reminder hours changed', call(client, pin='1234', menu='6', set_menu='8',
                                     set_hours='4'),
      ['n-48', 'שעות מראש'])
with app.app_context():
    changed = User.query.filter_by(phone=PHONE).one()
    assert changed.minhag_yemei_sfira == 'beit_yosef'
    assert changed.reminder_hours_before == 48
    print('  ok  sfira and reminder hours persisted')


print('\n=== חזרה לתפריט מול ניתוק ===')
# ענף שקורא מידע חוזר לתפריט, וחייב לשאול אותו מחדש עם re_enter=no
for choice in ('2', '4'):
    answer = call(client, pin='1234', menu=choice)
    assert 'menu,no,' in answer, f'menu={choice} must re-ask the menu: {answer}'
    assert 'menu,yes' not in answer, f'menu={choice} would reuse the old choice'
for params in ({'menu': '3', 'sg_menu': '1'}, {'menu': '3', 'sg_menu': '2'}):
    answer = call(client, pin='1234', **params)
    assert 'menu,no,' in answer, f'{params} must re-ask the menu: {answer}'
    assert 'menu,yes' not in answer
print('  ok  ענפי קריאה חוזרים לתפריט ושואלים מחדש')

# ענף שכותב נתונים חוזר לתפריט ואינו מנתק. ערכי הביניים נשארים בשיחה,
# ולכן חזרה לאותו ענף חייבת לא לכתוב פעם שנייה
WRITES = ({'menu': '1', 'rp_menu': '1', 'rep_when': '2',
           'rep_time': '1430', 'rep_confirm': '1'},
          {'menu': '5', 'rem_title': '3', 'rem_when': '1', 'rem_time': '0900'},
          {'menu': '6', 'set_menu': '4', 'set_value': '1'})
for params in WRITES:
    answer = call(client, pin='1234', **params)
    assert 'go_to_folder=hangup' not in answer, f'{params} must not hang up'
    assert 'menu,no' in answer, f'{params} must return to the menu: {answer}'
print('  ok  ענפי כתיבה חוזרים לתפריט ואינם מנתקים')

with app.app_context():
    before_vesetot = Veeset.query.filter_by(user_id=1).count()
    from models import Reminder
    before_reminders = Reminder.query.filter_by(user_id=1).count()
for params in WRITES:
    call(client, pin='1234', **params)
    call(client, pin='1234', **params)
with app.app_context():
    from models import Reminder
    assert Veeset.query.filter_by(user_id=1).count() == before_vesetot, \
        'חזרה לענף הדיווח יצרה ראייה נוספת'
    assert Reminder.query.filter_by(user_id=1).count() == before_reminders, \
        'חזרה לענף התזכורת יצרה תזכורת נוספת'
print('  ok  חזרה לאותו ענף אינה כותבת פעם שנייה')

# בלם הלולאה — אם ימות מחזירה את אותה בחירה שוב ושוב במקום לשאול
# MAX_MENU_ROUNDS עלה מאז שכל פעולה חוזרת לתפריט, ולכן הבלם נבדק מעליו
runaway = client.get('/yemot?secret=' + SECRET + '&ApiPhone=' + PHONE
                     + '&pin=1234' + '&menu=2' * 45)
answer = runaway.get_data(as_text=True)
assert 'אירעה תקלה' in answer and 'go_to_folder=hangup' in answer, answer
assert 'menu,' not in answer, 'the breaker must not hand back another menu'
print('  ok  הבלם עוצר לולאה במקום להחזיר תפריט נוסף')

# ימות שולחת את הערך שוב ושוב באותה שיחה; הערך הקובע הוא האחרון
duplicated = client.get('/yemot?secret=' + SECRET + '&ApiPhone=' + PHONE
                        + '&pin=1234' + '&menu=2' * 80)
check('duplicated menu values', duplicated.get_data(as_text=True),
      ['go_to_folder=hangup'])
assert 'menu,' not in duplicated.get_data(as_text=True), 'duplicated values still loop'

# הלוח הראשי משתמש באותו חישוב — ודא שהוא עדיין נטען
login = client.post('/login', data={'phone': PHONE, 'pin': '1234'})
assert login.status_code in (302, 200), login.status_code
dashboard = client.get('/')
assert dashboard.status_code == 200, dashboard.status_code
assert 'ימי פרישה' in dashboard.get_data(as_text=True)
print('--- dashboard renders --- ok')

check('weak pin rejected', call(client, pin='1234', menu='6', set_menu='2',
                               set_pin='1111'),
      ['נפוץ מדי', 'הקוד לא שונה'])
check('pin mismatch', call(client, pin='1234', menu='6', set_menu='2',
                           set_pin='7391', set_pin2='8264'),
      ['אינם זהים', 'הקוד לא שונה', 'menu,no'])
check('pin changed', call(client, pin='1234', menu='6', set_menu='2',
                          set_pin='7391', set_pin2='7391'),
      ['הקוד עודכן', 'menu,no'])
with app.app_context():
    assert User.query.filter_by(phone=PHONE).one().check_pin_for(PHONE, '7391')
    print('  ok  pin changed by phone')
PIN = '7391'

print('\n=== כל ההודעות בגוף שלישי ===')

# השלוחה מדברת גם לאישה, גם לבעל שנכנס במספר שלו, וגם למדריך או למדריכה.
# לכן אין בה פנייה בגוף שני בשום מין, אלא ניסוח לא נוכח.
import re as _re

SECOND_PERSON = [
    'הקישי', 'הקש ', 'שלך', 'אתה ', 'שימי', 'שים לב', 'נרשמת', 'התקשרת',
    'שבחרת', 'יש לך', 'אינך', 'תוכלי', 'תוכל ', 'אליך', 'אותך', 'עליך',
    'תשמעי', 'קיבלת', 'בחרי', 'הקליטי', 'המתיני', 'עדכני', 'תקישי',
]
_source = open('routes/yemot.py', encoding='utf-8').read()
_spoken = set(_re.findall(r"y\.t\(\s*f?'([^']+)'", _source))
_spoken |= set(_re.findall(r'y\.t\(\s*f?"([^"]+)"', _source))

_offenders = sorted(t for t in _spoken
                    if any(word in t for word in SECOND_PERSON))
assert not _offenders, 'פנייה בגוף שני: ' + ' | '.join(_offenders)
print(f'  ok  {len(_spoken)} מחרוזות מוקראות, אף אחת אינה פונה בגוף שני')


print('\n\nALL YEMOT TESTS PASSED')
