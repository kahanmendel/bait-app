"""
מחולל docs/yemot-menus.md — מסמך השלוחות.

מקים את המערכת על בסיס נתונים זמני עם משתמשת לדוגמה, מדריך, קהילה וקבוצה,
מריץ כל נתיב בשלוחה בפועל, ומתעד את התשובה שימות מקבלת באמת. כך המסמך אינו
תלוי בזיכרון או בקריאת קוד, ואפשר לרענן אותו אחרי כל שינוי בשלוחה:

    python tools/build_menu_doc.py

הסדר בקובץ אינו מקרי: הנתיבים שרק קוראים מידע מורצים לפני אלה שכותבים,
כדי שכתיבה לא תשנה את מה שהמסכים הקודמים מקריאים.
"""
import os
import sys
import tempfile
from datetime import date, timedelta

# שורש הפרויקט נגזר ממיקום הסקריפט, כדי שהכלי יעבוד מכל ספרייה
PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT)
os.environ['DATABASE_URL'] = 'sqlite:///' + tempfile.mktemp(suffix='.db')
os.environ['SECRET_KEY'] = 'doc'
os.environ['YEMOT_API_SECRET'] = 'SECRET'

from main import create_app
from extensions import db
from models import (User, Veeset, Reminder, Community, LeaderGroup,
                    generate_join_code)
from logic.yemot import read as build_read

app = create_app()
client = app.test_client()

USER = '0501111111'
LEADER = '0502222222'
HUSBAND = '0501111112'
UNKNOWN = '0509999999'
PENDING = '0503333333'
REJECTED = '0504444444'

with app.app_context():
    community = Community(name='עדת הדוגמה', settings_mode='closed',
                          minhag_tikou=True)
    db.session.add(community)
    db.session.commit()
    group = LeaderGroup(community_id=community.id, name='הרב דוגמה',
                        join_code=generate_join_code())
    db.session.add(group)
    db.session.commit()
    JOIN_CODE = group.join_code

    woman = User(phone=USER, phone_husband=HUSBAND, name='שרה', is_approved=True,
                 group_id=group.id, use_auto_times=False,
                 custom_hanetz='06:00', custom_shkia='19:00')
    woman.set_pin('1234')
    leader = User(phone=LEADER, name='הרב דוגמה', is_approved=True,
                  group_id=group.id, leads_group_id=group.id,
                  use_auto_times=False, custom_hanetz='06:00',
                  custom_shkia='19:00')
    leader.set_pin('5678')
    pending = User(phone=PENDING, name='ממתינה', is_approved=False)
    pending.set_pin('1111')
    from datetime import datetime
    rejected = User(phone=REJECTED, name='נדחתה', is_approved=False,
                    rejected_at=datetime(2026, 10, 1))
    rejected.set_pin('2222')
    db.session.add_all([woman, leader, pending, rejected])
    db.session.commit()

    sighting = Veeset(user_id=woman.id,
                      gregorian_date=date.today() - timedelta(days=20),
                      time_of_sighting='10:30', onah='yom', duration_days=1)
    sighting.hefsek_date = date.today() - timedelta(days=16)
    sighting.hefsek_time = '19:00'
    db.session.add(sighting)
    db.session.add(Reminder(user_id=woman.id, type='personal', title='טבילה',
                            gregorian_date=date.today() + timedelta(days=3),
                            time_of_day='20:00', active=True))
    db.session.commit()


def call(phone, pin=None, **params):
    params.update({'secret': 'SECRET', 'ApiPhone': phone,
                   'ApiCallId': 'doc-call', 'ApiExtension': '2'})
    if pin:
        params['pin'] = pin
    response = client.get('/yemot', query_string=params)
    return response.get_data(as_text=True)


# ===== פענוח התשובה =====

OPTION_NAMES = [
    'שם המשתנה', 'קריאה חוזרת אם קיים', 'מקסימום ספרות', 'מינימום ספרות',
    'שניות המתנה', 'צורת השמעה', 'חסימת כוכבית', 'חסימת אפס', 'תו החלפה',
    'ספרות מותרות', 'מספר ניסיונות', 'אישור ריק', 'ערך ריק', 'חסימת מקלדת',
]


def render_message(item):
    if item.startswith('t-'):
        return item[2:]
    if item.startswith('n-'):
        return f'«{item[2:]}» (מוקרא כמספר)'
    if item.startswith('d-'):
        return f'«{item[2:]}» (ספרה אחר ספרה)'
    if item.startswith('dateH-'):
        return f'«{item[6:]}» (מוקרא כתאריך עברי)'
    if item.startswith('date-'):
        return f'«{item[5:]}» (מוקרא כתאריך לועזי)'
    if item.startswith('f-'):
        return f'קובץ מוקלט: {item[2:]}'
    return item


def parse(answer):
    """מפרק תשובה של ימות לפקודות, הודעות ואפשרויות."""
    out = []
    for command in answer.split('&'):
        if command.startswith('read='):
            body = command[len('read='):]
            messages, _, options = body.rpartition('=')
            out.append({
                'kind': 'read',
                'messages': [render_message(m) for m in messages.split('.') if m],
                'options': options.split(','),
            })
        elif command.startswith('id_list_message='):
            body = command[len('id_list_message='):]
            out.append({
                'kind': 'say',
                'messages': [render_message(m) for m in body.split('.') if m],
            })
        elif command.startswith('go_to_folder='):
            out.append({'kind': 'goto', 'target': command[len('go_to_folder='):]})
        elif command == '':
            out.append({'kind': 'empty'})
        else:
            out.append({'kind': 'raw', 'text': command})
    return out


def block(title, answer, note=None, params=None):
    lines = [f'### {title}', '']
    if note:
        lines += [note, '']
    if params:
        shown = ' · '.join(f'`{k}={v}`' for k, v in params.items())
        lines += [f'**מה מגיע מימות:** {shown}', '']

    for part in parse(answer):
        if part['kind'] == 'read':
            lines.append('**מה נשמע בשיחה:**')
            lines.append('')
            for message in part['messages']:
                lines.append(f'- {message}')
            lines.append('')
            options = part['options']
            lines.append('**ואז המערכת ממתינה להקשה:**')
            lines.append('')
            lines.append('| שדה | ערך |')
            lines.append('|---|---|')
            for name, value in zip(OPTION_NAMES, options):
                if value == '':
                    continue
                lines.append(f'| {name} | `{value}` |')
            lines.append('')
        elif part['kind'] == 'say':
            lines.append('**מה נשמע בשיחה:**')
            lines.append('')
            for message in part['messages']:
                lines.append(f'- {message}')
            lines.append('')
        elif part['kind'] == 'goto':
            target = part['target']
            label = 'ניתוק השיחה' if target == 'hangup' else f'מעבר לשלוחה `{target}`'
            lines.append(f'**ואז:** {label}')
            lines.append('')
        elif part['kind'] == 'empty':
            lines.append('**התשובה ריקה** — ימות מצפה לכך בהודעת ניתוק.')
            lines.append('')

    lines.append('<details><summary>התשובה הגולמית שימות מקבלת</summary>')
    lines.append('')
    lines.append('```')
    lines.append(answer if answer else '(ריק)')
    lines.append('```')
    lines.append('')
    lines.append('</details>')
    lines.append('')
    return '\n'.join(lines)


# ===== הרכבת המסמך =====

doc = []
A = doc.append

A('''# שלוחת ימות המשיח — פירוט מלא של כל המסכים

המסמך הזה **נוצר אוטומטית מהמערכת עצמה**: כל מסך כאן הורץ בפועל מול הקוד,
והתשובה שמופיעה בו היא מה שימות מקבלת באמת. אין כאן תיאור מהזיכרון.

## איך השלוחה עובדת

ימות קוראת לכתובת אחת בכל שלב בשיחה, ומצרפת לכל בקשה את **כל** הערכים
שכבר נאספו בשיחה. לכן אין שמירת מצב בשרת: כל מסך מזוהה לפי אילו משתנים
כבר קיימים בבקשה.

```ini
type=api
api_link=https://bait-app-602446976212.europe-west1.run.app/yemot
api_add_0=secret=<YEMOT_API_SECRET>
api_phone_send=yes
api_call_id_send=yes
api_did_send=yes
say_api_answer=no
api_log=yes
api_end_goto=/
```

**שים לב לשדה "קריאה חוזרת אם קיים".** הערך `no` גורם לימות לשאול את
המשתנה מחדש, ו-`yes` אומר לה להשתמש בערך שכבר הוקש בלי להמתין — מה שיוצר
לולאה. בכל המסכים כאן הערך הוא `no`.

**ענף שרק קורא מידע חוזר לתפריט. ענף שכותב נתונים מסתיים בניתוק**, כי אין
פקודה שמנקה ערך שכבר נאסף, וערכי הביניים היו נשארים בשיחה וגורמים לכתיבה
נוספת.

## איך לקרוא את המסמך

כל שורה ברשימת "מה נשמע בשיחה" היא **הודעה נפרדת** שימות משמיעה ברצף אחת
אחרי השנייה. לכן תיאור כמו "אור זרוע" ואחריו "מבוטל" ואחריו "לפי הקהילה"
נשמע בשיחה כמשפט אחד רצוף. הערכים בסוגריים המשולשים «» אינם טקסט אלא ערך
שימות מקריאה בדרך מיוחדת — כמספר, כתאריך עברי או ספרה אחר ספרה.

בסוף כל מסך יש את **התשובה הגולמית** שהשרת מחזיר לימות, להשוואה מול
`Log/LogApi.ymgr` בזמן אבחון.

---

# חלק א — כניסה רגילה

''')

A('## שלב הזיהוי\n')
A(block('מספר שאינו מוכר במערכת',
        call(UNKNOWN),
        note='כל מספר שאינו רשום לא כאישה ולא כבעל מגיע למסלול ההרשמה.',
        params={'ApiPhone': UNKNOWN}))
A(block('הרשמה — קוד ההצטרפות לקבוצה',
        call(UNKNOWN, reg_start='1'),
        note='הקוד מתקבל מהמדריך, ומשייך לקבוצה בלבד. הוא **אינו מאשר** את החשבון.',
        params={'reg_start': '1'}))
A(block('הרשמה — קוד הצטרפות שאינו מוכר',
        call(UNKNOWN, reg_start='1', reg_code='000000'),
        params={'reg_code': '000000'}))
A(block('הרשמה — בחירת עיר',
        call(UNKNOWN, reg_start='1', reg_code=JOIN_CODE),
        note='העיר קובעת את הנץ ואת השקיעה, ולכן את העונה. בטלפון מוצעות שמונה ערים, והשאר באתר.',
        params={'reg_code': '<קוד הקבוצה>'}))
A(block('הרשמה — בחירת קוד אישי',
        call(UNKNOWN, reg_start='1', reg_code=JOIN_CODE, reg_city='1'),
        params={'reg_city': '1'}))
A(block('הרשמה — קוד אישי קל נדחה, עם הזדמנות שנייה',
        call(UNKNOWN, reg_start='1', reg_code=JOIN_CODE, reg_city='1',
             reg_pin='1234'),
        note='הדחייה מסבירה למה. שני קודים קלים ברצף מסיימים את השיחה.',
        params={'reg_pin': '1234'}))
A(block('הרשמה — אימות הקוד',
        call(UNKNOWN, reg_start='1', reg_code=JOIN_CODE, reg_city='1',
             reg_pin='5073'),
        params={'reg_pin': '5073'}))
A(block('הרשמה — הקודים אינם זהים',
        call(UNKNOWN, reg_start='1', reg_code=JOIN_CODE, reg_city='1',
             reg_pin='5073', reg_pin_confirm='9999'),
        params={'reg_pin_confirm': '9999'}))
A(block('הרשמה — ויתור על הרשמה',
        call(UNKNOWN, reg_start='2'),
        params={'reg_start': '2'}))
A(block('חשבון שממתין לאישור המנהל',
        call(PENDING),
        note='אין בקשת קוד — החשבון חסום עד אישור במסך הניהול.',
        params={'ApiPhone': PENDING}))
A(block('חשבון שנחסם',
        call(REJECTED),
        note='מאז הוספת `rejected_at`, חשבון שנדחה שומע הודעה אחרת מחשבון שטרם אושר.',
        params={'ApiPhone': REJECTED}))
A(block('מספר מוכר — בקשת הקוד האישי',
        call(USER),
        note='זהה גם למספר האישה וגם למספר הבעל. לבעל יכול להיות קוד נפרד משלו.',
        params={'ApiPhone': USER}))
A(block('קוד שגוי',
        call(USER, pin='0000'),
        params={'pin': '0000'}))

A('## התפריט הראשי\n')
A(block('התפריט הראשי',
        call(USER, pin='1234'),
        note='נשמע אחרי קוד תקין, ואליו חוזרים מכל ענף שרק קורא מידע.',
        params={'pin': '1234'}))

A('## 2 — ימי פרישה וטבילה\n')
A(block('הטבילה ואז ימי הפרישה',
        call(USER, pin='1234', menu='2'),
        note='קודם הטבילה עם ספירת הימים אליה, ואז יום הפרישה הבא ואחריו. תאריך קרוב נאמר בניסוח יחסי ולא בתאריך מלא.',
        params={'menu': '2'}))

A('## 3 — ראיות אחרונות\n')
A(block('תת התפריט',
        call(USER, pin='1234', menu='3'),
        params={'menu': '3'}))
A(block('3 → 1 — הראייה האחרונה',
        call(USER, pin='1234', menu='3', sg_menu='1'),
        params={'sg_menu': '1'}))
A(block('3 → 2 — שלוש הראיות האחרונות',
        call(USER, pin='1234', menu='3', sg_menu='2'),
        params={'sg_menu': '2'}))
A(block('3 → 3 — בחירת טווח',
        call(USER, pin='1234', menu='3', sg_menu='3'),
        params={'sg_menu': '3'}))
A(block('3 → 3 — ראיות בחצי שנה האחרונה',
        call(USER, pin='1234', menu='3', sg_menu='3', sg_range='1'),
        params={'sg_range': '1'}))

A('## 4 — תזכורות קרובות\n')
A(block('הקראת התזכורות הקרובות',
        call(USER, pin='1234', menu='4'),
        note='עד שלוש תזכורות פעילות מהיום ואילך.',
        params={'menu': '4'}))

A('## 6 — הגדרות\n')
A(block('תפריט ההגדרות',
        call(USER, pin='1234', menu='6'),
        params={'menu': '6'}))
A(block('6 → 1 — שמיעת ההגדרות הנוכחיות',
        call(USER, pin='1234', menu='6', set_menu='1'),
        note='לכל מנהג מוקרא גם **מאיפה** הוא הגיע: הגדרה אישית, הקבוצה, הקהילה או ברירת מחדל.',
        params={'set_menu': '1'}))
A(block('6 → 2 — שינוי הקוד האישי',
        call(USER, pin='1234', menu='6', set_menu='2'),
        note='הקוד שמשתנה הוא של המספר שממנו התקשרו.',
        params={'set_menu': '2'}))
A(block('6 → 2 — אימות הקוד החדש',
        call(USER, pin='1234', menu='6', set_menu='2', set_pin='4455'),
        params={'set_pin': '4455'}))
A(block('6 → 5 — מנהג בקהילה סגורה',
        call(USER, pin='1234', menu='6', set_menu='5'),
        note='הדוגמה היא משתמשת בקהילה **סגורה**, ולכן המנהג מוקרא ואינו ניתן לשינוי עצמי.',
        params={'set_menu': '5'}))
A(block('6 → 7 — ימי הספירה בקהילה סגורה',
        call(USER, pin='1234', menu='6', set_menu='7'),
        params={'set_menu': '7'}))
A(block('6 → 8 — שעות לפני תזכורת',
        call(USER, pin='1234', menu='6', set_menu='8'),
        note='שעות התזכורת הן הגדרה אישית ואינן יורשות מהקבוצה, ולכן ניתנות לשינוי גם בקהילה סגורה.',
        params={'set_menu': '8'}))
A(block('6 → 8 — אישור השינוי',
        call(USER, pin='1234', menu='6', set_menu='8', set_hours='3'),
        params={'set_hours': '3'}))

A('## 9 — סיום\n')
A(block('סיום שיחה',
        call(USER, pin='1234', menu='9'),
        params={'menu': '9'}))

A('## 5 — הוספת תזכורת\n')
A(block('בחירת סוג התזכורת',
        call(USER, pin='1234', menu='5'),
        note='הכותרת נבחרת מרשימה קבועה ולא מוקלדת, כי אין דרך אמינה להקליד עברית מלוח המקשים.',
        params={'menu': '5'}))
A(block('מתי התזכורת',
        call(USER, pin='1234', menu='5', rem_title='2'),
        params={'rem_title': '2'}))
A(block('תאריך אחר',
        call(USER, pin='1234', menu='5', rem_title='2', rem_when='3'),
        params={'rem_when': '3'}))
A(block('שעת התזכורת',
        call(USER, pin='1234', menu='5', rem_title='2', rem_when='1'),
        params={'rem_when': '1'}))
A(block('התזכורת נקבעה',
        call(USER, pin='1234', menu='5', rem_title='2', rem_when='1',
             rem_time='2000'),
        note='ענף כותב — מסתיים בניתוק.',
        params={'rem_time': '2000'}))

A('## 1 — דיווחים ועדכונים\n')
A(block('תת התפריט',
        call(USER, pin='1234', menu='1'),
        params={'menu': '1'}))
A(block('1 → 2 — הריון',
        call(USER, pin='1234', menu='1', rp_menu='2'),
        note='אם כבר רשום הריון, מוצע כאן לסיים אותו במקום להתחיל.',
        params={'rp_menu': '2'}))
A(block('1 → 3 — דיווח הפסק טהרה',
        call(USER, pin='1234', menu='1', rp_menu='3'),
        note='מוקרא מתי ההפסק אפשרי. הפסק מוקדם מהיום הזה נדחה.',
        params={'rp_menu': '3'}))
A(block('1 → 1 — מתי הייתה הראייה',
        call(USER, pin='1234', menu='1', rp_menu='1'),
        note='האפשרות הראשונה תופסת גם את התאריך וגם את השעה, ולכן אין מה להקיש אחריה.',
        params={'rp_menu': '1'}))
A(block('עכשיו — ישר לאישור, בלי שאלת שעה',
        call(USER, pin='1234', menu='1', rp_menu='1', rep_when='1'),
        note='התאריך והשעה נלקחים מהשעון, והשלב הבא הוא האישור.',
        params={'rep_when': '1'}))
A(block('תאריך אחר',
        call(USER, pin='1234', menu='1', rp_menu='1', rep_when='4'),
        note='`צורת השמעה = Date` גורמת לימות להחזיר את הערך מפורמט, ולכן הקוד מסנן כל תו שאינו ספרה.',
        params={'rep_when': '3'}))
A(block('שעת הראייה',
        call(USER, pin='1234', menu='1', rp_menu='1', rep_when='2'),
        params={'rep_when': '1'}))
A(block('אישור לפני הרישום',
        call(USER, pin='1234', menu='1', rp_menu='1', rep_when='2', rep_time='1030'),
        note='העונה מחושבת מהנץ ומהשקיעה האמיתיים של המיקום, ומוקראת לפני הרישום.',
        params={'rep_time': '1030'}))
A(block('ביטול הדיווח',
        call(USER, pin='1234', menu='1', rp_menu='1', rep_when='2',
             rep_time='1030', rep_confirm='2'),
        params={'rep_confirm': '2'}))
A(block('אזהרה כשהשעה קרובה להנץ או לשקיעה',
        call(USER, pin='1234', menu='1', rp_menu='1', rep_when='2',
             rep_time='1845', rep_confirm='1'),
        note='בטווח של חצי שעה סביב הנץ או השקיעה, הפרש של דקות בין עיר לעיר הופך את העונה. הראייה כבר נשמרה בשלב הזה, והשאלה היא רק על העיר.',
        params={'rep_time': '1845', 'rep_confirm': '1'}))
A(block('בחירת עיר אחרי האזהרה',
        call(USER, pin='1234', menu='1', rp_menu='1', rep_when='2',
             rep_time='1845', rep_confirm='1', rep_city_fix='1'),
        note='שינוי העיר מחשב מחדש את העונה של הראייה שכבר נרשמה.',
        params={'rep_city_fix': '1'}))

A(block('הראייה נרשמה',
        call(USER, pin='1234', menu='1', rp_menu='1', rep_when='2', rep_time='1030',
             rep_confirm='1'),
        note='ענף כותב — מסתיים בניתוק. אם העונה נקבעה בלי זמן מדויק נוספת כאן הודעה שיש לאמת אותה.',
        params={'rep_confirm': '1'}))

A('''---

# חלק ב — כניסת מדריך

מדריך מזוהה לפי `leads_group_id`, כלומר הקבוצה שהוא אחראי עליה. אחרי הקוד
האישי הוא מקבל **תפריט ניהול במקום התפריט האישי**, והקשה 8 מעבירה אותו
לתפריט האישי שלו.

המדריך רשאי לגעת רק בקבוצה שהוא מדריך ובמשתמשות המשויכות אליה. אין לו גישה
לראיות, לתאריכים, לשעות, לעונות, לימי פרישה, להפסק טהרה או להריון.

''')

A(block('תפריט המדריך',
        call(LEADER, pin='5678'),
        note='נשמע במקום התפריט הראשי הרגיל.',
        params={'ApiPhone': LEADER, 'pin': '5678'}))
A(block('1 — שמיעת הגדרות הקבוצה',
        call(LEADER, pin='5678', ld_menu='1'),
        note='לכל מנהג נאמר אם הקבוצה קבעה אותו או שהוא יורש מהקהילה, ובסוף כמה משתמשות בקבוצה וכמה מהן עם החרגה אישית.',
        params={'ld_menu': '1'}))
A(block('2 — בחירת המנהג לשינוי',
        call(LEADER, pin='5678', ld_menu='2'),
        params={'ld_menu': '2'}))
A(block('2 — בחירת הערך למנהג בוליאני',
        call(LEADER, pin='5678', ld_menu='2', ld_minhag='1'),
        note='הקשה 3 מחזירה את ההחלטה לקהילה.',
        params={'ld_minhag': '1'}))
A(block('2 — בחירת הערך לימי הספירה',
        call(LEADER, pin='5678', ld_menu='2', ld_minhag='5'),
        note='ימי הספירה אינם כן ולא, ולכן האפשרויות הן חמישה או ארבעה ימים.',
        params={'ld_minhag': '5'}))
A(block('3 — איתור משתמשת לפי מספר טלפון',
        call(LEADER, pin='5678', ld_menu='3'),
        params={'ld_menu': '3'}))
A(block('3 — מספר שאינו בקבוצה',
        call(LEADER, pin='5678', ld_menu='3', ld_phone=UNKNOWN),
        note='כולל מספר שרשום במערכת אך משויך לקבוצה אחרת.',
        params={'ld_phone': UNKNOWN}))
A(block('3 — ההגדרות של המשתמשת',
        call(LEADER, pin='5678', ld_menu='3', ld_phone=USER),
        note='מוקרא הערך האפקטיבי של כל מנהג ומאיפה הגיע, ואז נבחר המנהג להחרגה.',
        params={'ld_phone': USER}))
A(block('3 — בחירת הערך להחרגה',
        call(LEADER, pin='5678', ld_menu='3', ld_phone=USER,
             ld_member_minhag='3'),
        note='הקשה 3 מבטלת את ההחרגה ומחזירה את המשתמשת לירושה מהקבוצה.',
        params={'ld_member_minhag': '3'}))
A(block('3 — ההחרגה נשמרה',
        call(LEADER, pin='5678', ld_menu='3', ld_phone=USER,
             ld_member_minhag='3', ld_member_value='1'),
        note='ענף כותב — מסתיים בניתוק.',
        params={'ld_member_value': '1'}))
A(block('2 — המנהג נקבע לכל הקבוצה',
        call(LEADER, pin='5678', ld_menu='2', ld_minhag='1', ld_value='1'),
        note='ענף כותב — מסתיים בניתוק. השינוי חל על כל מי שאין לה החרגה אישית.',
        params={'ld_value': '1'}))
A(block('8 — מעבר לתפריט האישי',
        call(LEADER, pin='5678', ld_menu='8'),
        note='המדריך הוא גם משתמש רגיל, ומכאן הזרימה זהה לחלק א.',
        params={'ld_menu': '8'}))
A(block('9 — סיום',
        call(LEADER, pin='5678', ld_menu='9'),
        params={'ld_menu': '9'}))

A('''---

# חלק ג — מצבים מיוחדים

''')
A(block('ניתוק מצד המתקשרת',
        call(USER, hangup='yes'),
        note='ימות מודיעה על ניתוק ומצפה לתשובה ריקה.',
        params={'hangup': 'yes'}))
A(block('סוד שגוי או חסר',
        client.get('/yemot', query_string={
            'ApiPhone': USER, 'ApiCallId': 'doc', 'secret': 'wrong'
        }).get_data(as_text=True),
        note='הסוד מועבר ב-`api_add_0`. אם מגדירים אותו בתוך `api_link` ימות מצרפת את הפרמטרים שלה בסימן שאלה נוסף והערך מגיע מעוות.',
        params={'secret': 'wrong'}))
A(block('מספר חסום (ללא זיהוי מתקשר)',
        call(''),
        note='בלי מספר אין זיהוי בכלל, ולכן `api_phone_send=yes` הכרחי.',
        params={'ApiPhone': '(ריק)'}))

VARIABLES = [
    ('pin', 'זיהוי', 'הקוד האישי', '4–8', '3 ניסיונות'),
    ('menu', 'כניסה רגילה', 'התפריט הראשי', '1', '1,2,3,4,5,6,9'),
    ('reg_start', 'הרשמה', 'להירשם או לסיים', '1', '1,2'),
    ('reg_code', 'הרשמה', 'קוד ההצטרפות לקבוצה', '4–12', ''),
    ('reg_city', 'הרשמה', 'בחירת עיר', '1', '1–8, 9 לאחרת'),
    ('reg_pin', 'הרשמה', 'בחירת קוד', '4–8', ''),
    ('reg_pin_2nd', 'הרשמה', 'בחירת קוד אחרי דחייה', '4–8', ''),
    ('reg_pin_confirm', 'הרשמה', 'אימות הקוד', '4–8', ''),
    ('rp_menu', 'דיווחים ועדכונים', 'ראייה, הריון, או הפסק', '1', '1,2,3'),
    ('rp_preg_start', 'הריון', 'מהראייה האחרונה או תאריך', '1', '1,2'),
    ('rp_preg_date', 'הריון', 'תאריך תחילת ההריון', '8', 'Date'),
    ('rp_preg_end', 'הריון', 'לסיים או להשאיר', '1', '1,2'),
    ('rp_hef_when', 'הפסק טהרה', 'עכשיו, היום, אתמול, תאריך', '1', '1,2,3,4'),
    ('rp_hef_date', 'הפסק טהרה', 'תאריך ההפסק', '8', 'Date'),
    ('sg_menu', 'ראיות אחרונות', 'אחת, שלוש, או טווח', '1', '1,2,3'),
    ('sg_range', 'ראיות אחרונות', 'חצי שנה, שנה, שנתיים', '1', '1,2,3'),
    ('rep_when', 'דיווח ראייה', 'עכשיו, היום, אתמול, תאריך אחר', '1', '1,2,3,4'),
    ('rep_city_fix', 'דיווח ראייה', 'לשנות עיר אחרי אזהרת גבול', '1', '1,2'),
    ('rep_city_new', 'דיווח ראייה', 'העיר החדשה', '1', '1–8, 9 להשארה'),
    ('rep_date', 'דיווח ראייה', 'תאריך הראייה', '8', 'Date'),
    ('rep_time', 'דיווח ראייה', 'שעת הראייה', '4', 'Time'),
    ('rep_confirm', 'דיווח ראייה', 'אישור או ביטול', '1', '1,2'),
    ('rem_title', 'הוספת תזכורת', 'סוג התזכורת', '1', '1,2,3,4'),
    ('rem_when', 'הוספת תזכורת', 'היום, מחר או תאריך אחר', '1', '1,2,3'),
    ('rem_date', 'הוספת תזכורת', 'תאריך התזכורת', '8', 'Date'),
    ('rem_time', 'הוספת תזכורת', 'שעת התזכורת', '4', 'Time'),
    ('set_menu', 'הגדרות', 'תפריט ההגדרות', '1', '1–8'),
    ('set_pin', 'הגדרות', 'קוד חדש', '4–8', ''),
    ('set_pin2', 'הגדרות', 'אימות הקוד החדש', '4–8', ''),
    ('set_value', 'הגדרות', 'הפעלה, ביטול או חזרה לקבוצה', '1', '1,2,3'),
    ('set_sfira', 'הגדרות', 'חמישה או ארבעה ימים', '1', '1,2'),
    ('set_hours', 'הגדרות', 'שעות לפני תזכורת', '1', '1,2,3,4'),
    ('ld_menu', 'מדריך', 'תפריט הניהול', '1', '1,2,3,8,9'),
    ('ld_minhag', 'מדריך', 'איזה מנהג לשנות לקבוצה', '1', '1–5'),
    ('ld_value', 'מדריך', 'הערך למנהג הקבוצה', '1', '1,2,3'),
    ('ld_phone', 'מדריך', 'מספר המשתמשת', '9–10', 'Phone'),
    ('ld_member_minhag', 'מדריך', 'איזה מנהג להחריג', '1', '1–5'),
    ('ld_member_value', 'מדריך', 'הערך להחרגה', '1', '1,2,3'),
]

A('''---

# נספח — כל המשתנים

לכל מסך יש שם משתנה משלו. **אסור לחזור על שם משתנה בשני מסכים**: ימות
מצרפת לכל בקשה את כל הערכים שכבר נאספו, ושם חוזר היה חוזר אליה מלא ומדלג
על המסך.

| משתנה | איפה | מה נשאל | ספרות | ספרות מותרות / צורת השמעה |
|---|---|---|---|---|''')
for name, where, what, digits, allowed in VARIABLES:
    A(f'| `{name}` | {where} | {what} | {digits} | {allowed} |')

A('''

# נספח — לאבחון תקלות

- `Log/LogApi.ymgr` בספריית ימות מציג כל בקשה ותשובה. בלוג `=` מוצג כ-`^`,
  `&` כ-`*` ו-`,` כ-`>`.
- `say_api_answer=yes` זמנית גורם לימות להקריא את הפקודות עצמן במקום לבצע
  אותן. שימושי לדיבוג בלבד.
- **אותו משתנה חוזר עשרות פעמים בלוג** פירושו לולאה: מסך שנשלח עם "קריאה
  חוזרת אם קיים" = `yes`, או שם משתנה שחוזר בשני מסכים.
- נקודה היא מפריד בין הודעות, ולכן `logic/yemot.py` מסיר אותה ואת שאר
  התווים האסורים (`-`, `"`, `'`, `&`, `|`) מכל טקסט שמוקרא.
''')

target = os.path.join(PROJECT, 'docs', 'yemot-menus.md')
os.makedirs(os.path.dirname(target), exist_ok=True)
with open(target, 'w', encoding='utf-8') as fh:
    fh.write('\n'.join(doc))
print('נכתב:', target)
print('שורות:', len('\n'.join(doc).split('\n')).__str__())
