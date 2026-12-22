"""
שלוחת ימות המשיח.

בשלוחה מסוג API בממשק של ימות מגדירים:
    type=api
    api_link=https://<כתובת השירות>/yemot
    api_add_0=secret=<YEMOT_API_SECRET>
    say_api_answer=no

ימות קוראת לנתיב הזה בכל שלב בשיחה ומצרפת את כל הערכים שכבר נקראו בה, ולכן
הזרימה כאן היא פונקציה של הפרמטרים שהתקבלו: כל שלב מזוהה לפי אילו משתנים
כבר קיימים בבקשה. ראה logic/yemot.py לתיאור הפרוטוקול.

שים לב לשם המטעה של re_enter_if_exists: ברירת המחדל 'no' גורמת לימות לשאול
את המשתנה מחדש, ואילו 'yes' אומר לה להשתמש בערך שכבר נאסף ולא להמתין להקשה.
לכן תפריט שנשלח עם 'yes' חוזר אלינו מיד עם הבחירה הישנה, נכנס שוב לאותו ענף
ויוצר לולאה במהירות מכונה.

ענף שרק קורא מידע חוזר לתפריט, כי המשתנה היחיד המעורב בו הוא menu והוא
נשאל מחדש. ענף שכותב נתונים מסתיים בניתוק: אין פקודה מתועדת שמנקה ערך
שכבר נאסף, וערכי הביניים שלו היו נשארים בשיחה וגורמים לכתיבה נוספת.
"""
import os
import re
from datetime import date, datetime, timedelta

from flask import Blueprint, Response, request, current_app

from sqlalchemy.exc import IntegrityError

from extensions import db
from models import (User, Veeset, Reminder, LeaderGroup, GroupMessage,
                    MINHAG_DEFAULTS, SOURCE_NAMES, normalize_phone,
                    PIN_NOT_SET, JOIN_CODE_LENGTH)
from logic import yemot as y
from logic.expected import get_user_expected
from logic.messages import (create as create_message,
                            mark_heard as mark_messages_heard,
                            unheard_for as unheard_messages,
                            record_name as message_file_name,
                            record_path as message_path)
from logic.phrasing import relative_phrase
from logic.reports import member_stats
from logic.zmanim import now_local
from logic.tvila import calc_earliest_hefsek
from logic import appsettings, locations
from logic.locations import PHONE_CHOICES
from logic.onah import (determine_onah_checked, hebrew_anchor_date,
                        near_boundary)
from logic.pins import note_strength, validate_pin
from logic.recalculate import recalculate_all

yemot_bp = Blueprint('yemot', __name__)

# כמה ימי פרישה קרובים להקריא
UPCOMING_LIMIT = 3
# כמה תזכורות להקריא
REMINDERS_LIMIT = 3
# ניסיונות PIN לפני ניתוק
PIN_ATTEMPTS = 3
# תקרת חזרות לתפריט באותה שיחה. מאז שכל פעולה חוזרת לתפריט, סיבובים רבים
# הם לגיטימיים, ולכן התקרה גבוהה — אבל היא עדיין עוצרת לולאה אם ימות תחזיר
# בחירה ישנה במקום לשאול מחדש
MAX_MENU_ROUNDS = 40

VESET_TYPE_NAMES = {
    'onah_beinonit': 'עונה בינונית',
    'yom_hachodesh': 'יום החודש',
    'haflagah': 'הפלגה',
    'or_zarua': 'אור זרוע',
    'kavua_yom_hachodesh': 'וסת קבועה יום החודש',
    'kavua_haflagah': 'וסת קבועה הפלגה',
}
# סוגים שמקריאים עבורם גם את מספר ימי ההפלגה
HAFLAGAH_TYPES = ('haflagah', 'kavua_haflagah')

# כותרות לתזכורת. נבחרות מרשימה כי אין דרך אמינה להקליד עברית מלוח המקשים
REMINDER_TITLES = {
    '1': 'הפסק טהרה',
    '2': 'טבילה',
    '3': 'בדיקה',
    '4': 'תזכורת אישית',
}

# הקשה -> (שדה במודל, שם להקראה)
MINHAG_KEYS = {
    '3': ('minhag_or_zarua', 'אור זרוע'),
    '4': ('minhag_shmirah_kefulah', 'שמירה כפולה'),
    '5': ('minhag_tikou', 'תיקו'),
    '6': ('minhag_haflagah_aruka', 'הפלגה ארוכה'),
}

# הקשה -> שעות מראש לתזכורת
REMINDER_HOURS = {'1': 6, '2': 12, '3': 24, '4': 48}

# הקשה -> (שדה, שם להקראה) בתפריט המדריך
LEADER_MINHAG_KEYS = {
    '1': ('minhag_or_zarua', 'אור זרוע'),
    '2': ('minhag_shmirah_kefulah', 'שמירה כפולה'),
    '3': ('minhag_tikou', 'תיקו'),
    '4': ('minhag_haflagah_aruka', 'הפלגה ארוכה'),
    '5': ('minhag_yemei_sfira', 'ימי הספירה'),
}


def _reply(text):
    """תשובה לימות — טקסט גולמי ב-UTF-8."""
    return Response(text, mimetype='text/plain; charset=utf-8')


def _onah_name(onah):
    return 'עונת יום' if onah == 'yom' else 'עונת לילה'


def _on_off(enabled):
    return 'מופעל' if enabled else 'מבוטל'


def _value(values, name):
    """
    הערך האחרון שהתקבל למשתנה שנקרא ב-read.

    ימות מצרפת בכל בקשה את כל הערכים שנאספו בשיחה, ובקריאה חוזרת של אותו
    משתנה נצפה עותק נוסף לצד הישן ולא דריסה שלו. בשני המקרים הערך העדכני
    הוא האחרון ברשימה.
    """
    collected = values.getlist(name)
    return collected[-1] if collected else None


def _received_secret(values):
    """
    הסוד המשותף כפי שהגיע מימות.

    הדרך הנכונה להעביר אותו היא api_add_0=secret=... בהגדרות השלוחה. אם
    מגדירים אותו בתוך api_link כ-query string, ימות מצרפת את הפרמטרים שלה
    בסימן שאלה נוסף במקום ב-'&', והערך מגיע כ-'<הסוד>?ApiCallId=...'.
    """
    return (values.get('secret') or '').split('?', 1)[0]


def _find_user(phone):
    """מאתר משתמשת לפי מספר המתקשר — שלה או של בעלה."""
    if not phone:
        return None
    user = User.query.filter_by(phone=phone).first()
    if not user:
        user = User.query.filter_by(phone_husband=phone).first()
    return user


def _digits(raw):
    """
    הספרות בלבד מתוך ערך שהתקבל מימות.

    כשקוראים עם typing_playback_mode של Date או Time ימות מחזירה את הערך
    מפורמט ולא כספרות גולמיות — '10-10' לשעה 10:10 ו '00-05' לשעה 00:05.
    """
    return re.sub(r'\D', '', raw or '')


def _parse_date(raw):
    """DDMMYYYY, גם אם הגיע מפורמט -> date, או None אם לא תקין."""
    try:
        return datetime.strptime(_digits(raw), '%d%m%Y').date()
    except ValueError:
        return None


def _parse_time(raw):
    """HHMM, גם אם הגיע מפורמט -> 'HH:MM', או None אם לא תקין."""
    try:
        return datetime.strptime(_digits(raw), '%H%M').strftime('%H:%M')
    except ValueError:
        return None


def _say_time(time_str):
    """'14:30' -> הודעות להקראה כשעה ודקות."""
    hour, minute = (int(part) for part in time_str.split(':'))
    if minute:
        return y.msgs(y.n(hour), y.t('ו'), y.n(minute))
    return y.msgs(y.n(hour), y.t('בדיוק'))


# ===== נקודת הכניסה =====

@yemot_bp.route('/yemot', methods=['GET', 'POST'])
def yemot_gateway():
    values = request.values

    # ימות מודיעה על ניתוק ומצפה לתשובה ריקה
    if values.get('hangup') == 'yes':
        return _reply('')

    # אימות שהבקשה אכן מימות — סוד משותף שמוגדר ב-api_add_0
    secret = os.getenv('YEMOT_API_SECRET')
    if secret and _received_secret(values) != secret:
        current_app.logger.warning('yemot: bad or missing secret')
        return _reply(_end(y.t('שגיאת הגדרה במערכת')))

    phone = normalize_phone(values.get('ApiPhone'))

    user = _find_user(phone)
    if not user:
        return _reply(_flow_request_join(phone, values))

    if not user.is_approved:
        if user.status == 'rejected':
            return _reply(_end(y.t('החשבון חסום'),
                               y.t('נא לפנות למנהל המערכת')))
        return _reply(_end(y.t('החשבון ממתין לאישור המנהל')))

    # מאושר אבל ההרשמה לא הושלמה — ממשיכים מאיפה שנעצרנו, בלי קוד
    # אישי, כי עדיין אין אחד
    if not user.registration_complete:
        return _reply(_flow_complete(user, values))

    # ===== שלב 1: קוד PIN =====
    pin = _value(values, 'pin')
    if not pin:
        return _reply(y.read(
            y.msgs(y.t('שלום'), y.t('נא להקיש את הקוד האישי ולסיים בסולמית')),
            'pin', max_digits=8, min_digits=4, attempts=PIN_ATTEMPTS,
        ))

    # לבעל יכול להיות קוד משלו, ולכן האימות תלוי במספר שממנו התקשרו
    if not user.check_pin_for(phone, pin):
        return _reply(_end(y.t('הקוד שהוקש שגוי')))

    if note_strength(user, pin, phone):
        db.session.commit()

    # ===== שלב 2: מדריך? תפריט ניהול הקבוצה =====
    if user.is_leader:
        answer = _flow_leader(user, values)
        # None פירושו שהמדריך בחר את התפריט האישי שלו
        if answer is not None:
            return _reply(answer)

    # ===== שלב 3: תפריט ראשי =====
    menu = _value(values, 'menu')
    if not menu:
        # הודעות מהמדריך נשמעות פעם אחת, לפני התפריט
        return _reply(_main_menu(*_pending_messages(user), greet=user.name))

    # בלם: אם התפריט חוזר אלינו שוב ושוב בלי שהמתקשרת בחרה מחדש, מסיימים
    # במקום להמשיך להחזיר אותו
    if len(values.getlist('menu')) > MAX_MENU_ROUNDS:
        current_app.logger.warning('yemot: menu round limit reached')
        return _reply(_end(y.t('אירעה תקלה'), y.t('נא להתקשר שוב')))

    if menu == '1':
        return _reply(_flow_reports(user, values))
    if menu == '2':
        return _reply(_flow_upcoming(user))
    if menu == '3':
        return _reply(_flow_sightings(user, values))
    if menu == '4':
        return _reply(_flow_reminders(user))
    if menu == '5':
        return _reply(_flow_add_reminder(user, values))
    if menu == '6':
        return _reply(_flow_settings(user, phone, values))

    # 9 או כל הקשה אחרת
    return _reply(_end(y.t('להתראות')))


def _pending_messages(user):
    """
    הודעות מהמדריך שהמשתמשת עוד לא שמעה, ומיד מסומנות כנשמעו.

    זו המסירה: בלי ערוץ חיצוני ובלי עלות. הודעת טקסט שנכתבה באתר מוקראת
    ב-TTS, והודעה שהוקלטה בשלוחה מושמעת כקובץ.
    """
    pending = unheard_messages(user)
    if not pending:
        return []

    parts = [y.t('התקבלה הודעה מהמדריך' if len(pending) == 1
                 else f'התקבלו {len(pending)} הודעות מהמדריך')]
    for message in pending:
        if message.kind == 'recording' and message.recording_path:
            parts.append(y.f(message.recording_path))
        elif message.body:
            parts.append(y.t(message.body))
    parts.append(y.t('סוף ההודעות'))

    mark_messages_heard(user, pending)
    return parts


def _main_menu(*messages, greet=None):
    """
    התפריט הראשי, אחרי הודעות פתיחה אם יש.

    re_enter נשאר בברירת המחדל 'no' כדי שימות תשאל את הבחירה מחדש. הערך
    'yes' היה גורם לה להחזיר את הבחירה הקודמת בלי להמתין להקשה, וכך נוצרה
    הלולאה.
    """
    parts = list(messages)
    if greet:
        parts.insert(0, y.t('שלום ' + greet))
    parts += [
        y.t('לדיווחים ועדכונים להקיש 1'),
        y.t('לימי פרישה ולטבילה להקיש 2'),
        y.t('לראיות אחרונות להקיש 3'),
        y.t('לתזכורות קרובות להקיש 4'),
        y.t('להוספת תזכורת להקיש 5'),
        y.t('להגדרות להקיש 6'),
        y.t('לסיום להקיש 9'),
    ]
    return y.read(y.msgs(*parts), 'menu', max_digits=1, min_digits=1,
                  digits_allowed=[1, 2, 3, 4, 5, 6, 9])


def _end(*messages):
    """משמיע הודעה אחרונה ומנתק."""
    return y.combine(y.say(y.msgs(*messages)), y.hangup())


# ===== הרשמה טלפונית =====
#
# שני שלבים נפרדים, ובאמצע אישור אנושי:
#
#   1. מספר לא מוכר מבקש להצטרף. נוצר חשבון ריק, לא מאושר, בלי קבוצה
#      ובלי קוד אישי. זה כל מה שהשלב הזה עושה.
#   2. אחרי שהמנהל אישר, אותו מספר מתקשר שוב ומשלים: קוד הצטרפות, שם
#      בזיהוי דיבור, עיר, וקוד אישי.
#
# הסדר הזה מכוון: האישור הוא השער, והוא קודם לכל השאר. עד שהוא לא
# ניתן, המתקשר אינו מגיע לשום מסך שכותב נתונים.
#
# במצב אישור אוטומטי (מסך הניהול) השלב הראשון מאשר מיד וממשיך לשלב
# השני באותה שיחה, כדי שאפשר יהיה לבדוק את כל המסלול ברצף.
#
# אין הענקת הרשאות ניהול דרך הטלפון, כי מזהה מתקשר ניתן לזיוף.


def _city_menu(val_name, *messages, other_label=None):
    parts = list(messages) + [y.t('נא לבחור עיר')]
    parts += [y.t(f'ל{name} להקיש {press}')
              for press, (_, name) in sorted(PHONE_CHOICES.items())]
    parts.append(y.t(other_label
                     or 'לעיר אחרת להקיש 9, ואפשר לבחור אותה אחר כך באתר'))
    return y.read(y.msgs(*parts), val_name, max_digits=1, min_digits=1,
                  digits_allowed=sorted(PHONE_CHOICES) + ['9'])


def _register_city_menu(*messages):
    return _city_menu('reg_city', *messages)


def _flow_request_join(phone, values):
    """
    שלב 1 — מספר לא מוכר מבקש להצטרף.

    נוצר חשבון ריק בלבד. אין כאן קוד הצטרפות, אין עיר ואין קוד אישי:
    כל אלה מגיעים רק אחרי שהמנהל אישר. חשבון בלי קוד אישי מסומן
    בסנטינל PIN_NOT_SET, ולכן אינו יכול להיכנס לשום מקום.
    """
    if not phone:
        return _end(y.t('לא ניתן לזהות את המספר שממנו הגיעה השיחה'),
                    y.t('יש להתקשר שוב בלי חסימת מזהה'))

    start = _value(values, 'reg_start')
    if not start:
        return y.read(
            y.msgs(y.t('המספר שממנו הגיעה השיחה אינו רשום במערכת'),
                   y.t('לבקשת הצטרפות להקיש 1'),
                   y.t('לסיום להקיש 2')),
            'reg_start', max_digits=1, min_digits=1, digits_allowed=[1, 2],
        )
    if start != '1':
        return _end(y.t('להתראות'))

    auto = appsettings.auto_approve_on()
    user = User(phone=phone, is_approved=auto, pin_hash=PIN_NOT_SET)
    db.session.add(user)
    try:
        db.session.commit()
    except IntegrityError:
        # שיחה מקבילה מאותו מספר הספיקה לפתוח את הבקשה
        db.session.rollback()
        user = _find_user(phone)
        if user is None:
            return _end(y.t('אירעה תקלה'), y.t('נא להתקשר שוב'))

    if not user.is_approved:
        return _end(y.t('הבקשה נשלחה לאישור המנהל'),
                    y.t('לאחר האישור יש להתקשר שוב להשלמת ההרשמה'))

    # אישור אוטומטי — ממשיכים באותה שיחה
    return _flow_complete(user, values,
                          y.t('הבקשה נשלחה לאישור המנהל'),
                          y.t('הבקשה אושרה'))


def _flow_complete(user, values, *greeting):
    """
    שלב 2 — השלמת ההרשמה אחרי האישור.

    קוד הצטרפות, שם בזיהוי דיבור, עיר, וקוד אישי עם אימות. אין כאן
    בדיקת קוד אישי בכניסה, כי עדיין אין אחד; הזיהוי הוא לפי המספר,
    בדיוק כמו בשלב הבקשה.
    """
    parts = list(greeting)

    # ===== קוד ההצטרפות לקבוצה =====
    if user.group_id is None:
        raw_code = _value(values, 'reg_code')
        if not raw_code:
            return y.read(
                y.msgs(*(parts + [
                    y.t('נא להקיש את קוד המדריך'),
                    y.t(f'{JOIN_CODE_LENGTH} ספרות')])),
                'reg_code', max_digits=JOIN_CODE_LENGTH,
                min_digits=JOIN_CODE_LENGTH,
            )

        group = LeaderGroup.query.filter_by(
            join_code=_digits(raw_code), active=True).first()
        if group is None:
            return _end(y.t('קוד המדריך אינו מוכר'),
                        y.t('נא לבדוק אותו מול המדריך ולהתקשר שוב'))
        user.group_id = group.id
        db.session.commit()
        parts.append(y.t(f'ההצטרפות לקבוצה {group.name} '
                         f'בקהילה {group.community.name}'))

    group = user.group

    # ===== השם, בזיהוי דיבור =====
    if not user.name:
        spoken = _value(values, 'reg_name')
        if not spoken:
            return y.stt(
                y.msgs(*(parts + [y.t('נא לומר את השם המלא אחרי הצפצוף')])),
                'reg_name', block_typing=True)
        name = y.clean(spoken).strip()
        if not name:
            return _end(y.t('לא זוהה שם'), y.t('נא להתקשר שוב'))
        user.name = name[:100]
        db.session.commit()
        parts.append(y.t(f'השם שנקלט {user.name}'))

    # ===== העיר =====
    city_key = _value(values, 'reg_city')
    if not city_key:
        return _register_city_menu(*parts)

    # ===== הקוד האישי, עם ניסיון שני =====
    chosen = _value(values, 'reg_pin')
    if not chosen:
        return y.read(
            y.msgs(*(parts + [
                y.t('נא לבחור קוד אישי בן ארבע עד שמונה ספרות'),
                y.t('הקוד לא יכול להיות ספרות עוקבות או אותה ספרה'),
                y.t('ולסיים בסולמית')])),
            'reg_pin', max_digits=8, min_digits=4,
        )

    valid, reason = validate_pin(chosen, user.phone)
    if not valid:
        second = _value(values, 'reg_pin_2nd')
        if not second:
            return y.read(
                y.msgs(y.t(reason), y.t('נא לבחור קוד אחר ולסיים בסולמית')),
                'reg_pin_2nd', max_digits=8, min_digits=4,
            )
        valid, reason = validate_pin(second, user.phone)
        if not valid:
            return _end(y.t(reason), y.t('נא להתקשר שוב ולבחור קוד אחר'))
        chosen = second

    confirm = _value(values, 'reg_pin_confirm')
    if not confirm:
        return y.read(
            y.t('נא להקיש שוב את אותו קוד ולסיים בסולמית'),
            'reg_pin_confirm', max_digits=8, min_digits=4,
        )
    if confirm != chosen:
        return _end(y.t('הקודים שהוקשו אינם זהים'), y.t('נא להתקשר שוב'))

    # ===== סיום =====
    user.set_pin(chosen)
    if city_key != '9':
        locations.apply_to(user, PHONE_CHOICES[city_key][0])
    db.session.commit()

    done = [y.t('ההרשמה הושלמה'), y.t(f'לקבוצה {group.name}')]
    if city_key == '9':
        done.append(y.t('את העיר אפשר לבחור באתר, והיא משפיעה על חישוב העונה'))
    else:
        done.append(y.t(f'העיר שנבחרה {user.location_name}'))
    done.append(y.t('אפשר להתקשר שוב ולהזדהות בקוד שנבחר'))
    return _end(*done)


# ===== 1 — דיווחים ועדכונים =====


def _flow_reports(user, values):
    """תת תפריט הדיווחים: ראייה, הריון, והפסק טהרה."""
    choice = _value(values, 'rp_menu')
    if not choice:
        return y.read(
            y.msgs(y.t('לדיווח ראייה חדשה להקיש 1'),
                   y.t('לדיווח על הריון או סיומו להקיש 2'),
                   y.t('לדיווח על הפסק טהרה להקיש 3'),
                   y.t('לחזרה לתפריט להקיש 0')),
            'rp_menu', max_digits=1, min_digits=1,
            digits_allowed=[1, 2, 3, 0],
        )
    if choice == '0':
        return _main_menu()
    if choice == '1':
        return _flow_report(user, values)
    if choice == '2':
        return _flow_pregnancy(user, values)
    return _flow_hefsek(user, values)


def _flow_pregnancy(user, values):
    """התחלת הריון או סיומו. שניהם משנים נתונים ולכן מסתיימים בניתוק."""
    if user.pregnancy_active:
        answer = _value(values, 'rp_preg_end')
        if not answer:
            parts = [y.msgs(y.t('רשום הריון מתאריך'),
                            y.g_date(user.pregnancy_start_date))]
            if user.pregnancy_vesetot_cancelled_at:
                parts.append(y.t('והווסתות מבוטלות'))
            else:
                parts.append(y.t('הווסתות יתבטלו לאחר תשעים יום'))
            parts += [y.t('לסיום ההריון להקיש 1'),
                      y.t('להשארה כמו שהוא להקיש 2'), y.t('לחזרה לתפריט להקיש 0')]
            return y.read(y.msgs(*parts), 'rp_preg_end', max_digits=1,
                          min_digits=1, digits_allowed=[1, 2, 0])
        if answer == '0':
            return _main_menu()
        if answer != '1':
            return _main_menu(y.t('ההריון נשאר רשום'))

        user.pregnancy_active = False
        user.pregnancy_start_date = None
        user.pregnancy_due_date = None
        user.pregnancy_vesetot_cancelled_at = None
        db.session.commit()
        try:
            recalculate_all(user.id)
        except Exception:
            current_app.logger.exception('yemot: recalculate after pregnancy end')
        return _main_menu(y.t('ההריון הוסר'),
                          y.t('ימי הפרישה חוזרים לחישוב הרגיל'))

    when = _value(values, 'rp_preg_start')
    if not when:
        return y.read(
            y.msgs(y.t('לדיווח על תחילת הריון מהראייה האחרונה להקיש 1'),
                   y.t('לתאריך אחר להקיש 2'), y.t('לחזרה לתפריט להקיש 0')),
            'rp_preg_start', max_digits=1, min_digits=1,
            digits_allowed=[1, 2, 0])

    if when == '0':
        return _main_menu()
    if when == '1':
        last = Veeset.query.filter_by(user_id=user.id)\
                           .order_by(Veeset.gregorian_date.desc()).first()
        if last is None:
            return _main_menu(y.t('אין ראיות רשומות'), y.t('נא לבחור תאריך'))
        start = last.gregorian_date
    else:
        raw = _value(values, 'rp_preg_date')
        if not raw:
            return y.read(
                y.t('נא להקיש את התאריך שתי ספרות יום שתי ספרות חודש וארבע ספרות שנה'),
                'rp_preg_date', max_digits=8, min_digits=8,
                typing_playback='Date')
        start = _parse_date(raw)
        if not start:
            return _main_menu(y.t('התאריך שהוקש אינו תקין'))
        if start > date.today():
            return _main_menu(y.t('לא ניתן לדווח על תאריך עתידי'))

    user.pregnancy_start_date = start
    user.pregnancy_due_date = start + timedelta(weeks=40)
    user.pregnancy_active = True
    user.pregnancy_vesetot_cancelled_at = None
    db.session.commit()
    return _main_menu(y.t('ההריון נרשם מתאריך'), y.h_date(start),
                      y.t('הווסתות יתבטלו לאחר תשעים יום'))


def _flow_hefsek(user, values):
    """
    דיווח שנעשה הפסק טהרה. נשמר יום ההפסק בלבד, והשאר נגזר ממנו.

    האפשרות הראשונה היא "עכשיו", והיא תופסת גם את היום וגם את השעה. כאן
    הסיכון שונה מדיווח ראייה: ההפסק חייב להיעשות לפני השקיעה, ולכן אם השעה
    כבר אחריה או קרובה לה זה נאמר במפורש, יחד עם העיר שרשומה — כי היא זו
    שקובעת מתי השקיעה.
    """
    now = now_local()
    today = now.date()

    last = Veeset.query.filter_by(user_id=user.id)\
                       .order_by(Veeset.gregorian_date.desc()).first()
    if last is None:
        return _main_menu(y.t('אין ראיות רשומות'), y.t('יש לדווח קודם על ראייה'))

    info = calc_earliest_hefsek(last, user)
    when = _value(values, 'rp_hef_when')
    if not when:
        parts = [y.msgs(y.t('לראייה מתאריך'), y.h_date(last.hebrew_anchor))]
        if last.hefsek_date:
            parts.append(y.msgs(y.t('כבר רשום הפסק מתאריך'),
                                y.h_date(last.hefsek_date)))
        parts += [y.msgs(y.t('הפסק אפשרי החל מ'), _say_when(info['hefsek_date'])),
                  y.t('להפסק שנעשה עכשיו להקיש 1'),
                  y.t('להיום להקיש 2'),
                  y.t('לאתמול להקיש 3'),
                  y.t('לתאריך אחר להקיש 4'),
                  y.t('לחזרה לתפריט להקיש 0')]
        return y.read(y.msgs(*parts), 'rp_hef_when', max_digits=1,
                      min_digits=1, digits_allowed=[1, 2, 3, 4, 0])

    if when == '0':
        return _main_menu()

    hefsek_time = None
    if when == '1':
        hefsek_date = today
        hefsek_time = now.strftime('%H:%M')
    elif when == '2':
        hefsek_date = today
    elif when == '3':
        hefsek_date = today - timedelta(days=1)
    else:
        raw = _value(values, 'rp_hef_date')
        if not raw:
            return y.read(
                y.t('נא להקיש את תאריך ההפסק שתי ספרות יום שתי ספרות חודש וארבע ספרות שנה'),
                'rp_hef_date', max_digits=8, min_digits=8,
                typing_playback='Date')
        hefsek_date = _parse_date(raw)
        if not hefsek_date:
            return _main_menu(y.t('התאריך שהוקש אינו תקין'))

    if hefsek_date > today:
        return _main_menu(y.t('לא ניתן לדווח על תאריך עתידי'))
    if hefsek_date < info['hefsek_date']:
        return _main_menu(y.t('מוקדם מדי להפסק טהרה'),
                          y.msgs(y.t('אפשר להפסיק החל מ'),
                                 _say_when(info['hefsek_date'])))

    # נשמר יום ההפסק בלבד. שבעה נקיים והטבילה נגזרים ממנו
    last.hefsek_date = hefsek_date
    last.hefsek_time = hefsek_time or info['before_shkia']
    db.session.commit()

    parts = [y.t('ההפסק נרשם'), y.h_date(hefsek_date)]

    # ההפסק חייב להיעשות לפני השקיעה, והעיר הרשומה קובעת מתי היא
    if hefsek_time:
        shkia = info['before_shkia']
        which, gap = near_boundary(hefsek_time, hefsek_date, user)
        if hefsek_time > shkia:
            parts += [y.t('לתשומת לב, השעה כבר אחרי השקיעה'),
                      y.msgs(y.t('שהיא'), _say_time(shkia),
                             y.t('לפי העיר'), y.t(user.location_name or 'ירושלים')),
                      y.t('יש לוודא שההפסק נעשה לפני השקיעה')]
        elif which == 'shkia':
            parts += [y.msgs(y.t('השקיעה בעוד'), y.n(gap), y.t('דקות'),
                             y.t('לפי העיר'), y.t(user.location_name or 'ירושלים')),
                      y.t('אם המיקום שונה, יש לעדכן את העיר בהגדרות')]

    parts.append(y.msgs(y.t('הטבילה'),
                        _say_when(last.tvila_date + timedelta(days=1), 'layla')))
    return _main_menu(*parts)


# ===== דיווח ראייה חדשה =====

def _report_boundary_notice(user, veeset, time_str):
    """
    האזהרה שנשמעת כשהדיווח נפל קרוב להנץ או לשקיעה.

    שם דווקא העיר הרשומה קריטית: ההפרש בין עיר לעיר הוא כמה דקות, והם
    מספיקים כדי להפוך את העונה. לכן מציעים לתקן את העיר מיד, ולא מחכים
    שהמשתמשת תשים לב לבד.
    """
    which, gap = near_boundary(time_str, veeset.gregorian_date, user)
    if which is None:
        return None

    moment = 'נץ החמה' if which == 'hanetz' else 'שקיעה'
    return [
        y.t('הדיווח נקלט בהצלחה'),
        y.msgs(y.t(f'השעה קרובה ל{moment}'), y.t('בהפרש של'), y.n(gap),
               y.t('דקות')),
        y.msgs(y.t('המספר רשום לעיר'), y.t(user.location_name or 'ירושלים')),
        y.t('אם המיקום שונה, העונה עלולה להיות שונה'),
        y.t('לשינוי העיר להקיש 1'),
        y.t('אם העיר נכונה להקיש 2'),
    ]


def _save_sighting(user, g_date, time_str, onah, reliable):
    """
    שומר ראייה, ולא פעמיים.

    אותה שיחה יכולה להגיע לכאן שוב אחרי שהתשובה אבדה, ולכן ראייה זהה
    לאותה משתמשת באותו תאריך ובאותה שעה אינה נוצרת מחדש.
    """
    existing = Veeset.query.filter_by(
        user_id=user.id, gregorian_date=g_date,
        time_of_sighting=time_str).first()
    if existing is not None:
        return existing, False

    veeset = Veeset(
        user_id=user.id,
        gregorian_date=g_date,
        time_of_sighting=time_str,
        onah=onah,
        duration_days=1,
        onah_needs_review=not reliable,
        notes='דיווח טלפוני',
    )
    db.session.add(veeset)
    db.session.commit()

    try:
        recalculate_all(user.id)
    except Exception:
        current_app.logger.exception('yemot: recalculate_all failed')
    return veeset, True


def _flow_report(user, values):
    """
    דיווח ראייה.

    האפשרות הראשונה היא "עכשיו", והיא תופסת גם את התאריך וגם את השעה, כך
    שאין מה להקיש. שאר האפשרויות שואלות שעה.

    הענף מסתיים בניתוק, חוץ ממקרה אחד: כשהשעה נפלה קרוב להנץ או לשקיעה,
    ואז נשאלת שאלת העיר. גם אז הראייה כבר נשמרה, והנוכחות של rep_city_fix
    היא שמונעת שמירה כפולה.
    """
    now = now_local()
    today = now.date()

    when = _value(values, 'rep_when')
    if not when:
        return y.read(
            y.msgs(y.t('לדיווח על ראייה עכשיו להקיש 1'),
                   y.t('לראייה שהיתה היום להקיש 2'),
                   y.t('לראייה שהיתה אתמול להקיש 3'),
                   y.t('לתאריך אחר להקיש 4'),
                   y.t('לחזרה לתפריט להקיש 0')),
            'rep_when', max_digits=1, min_digits=1,
            digits_allowed=[1, 2, 3, 4, 0],
        )

    if when == '0':
        return _main_menu()

    time_str = None
    if when == '1':
        g_date = today
        time_str = now.strftime('%H:%M')
    elif when == '2':
        g_date = today
    elif when == '3':
        g_date = today - timedelta(days=1)
    else:
        raw_date = _value(values, 'rep_date')
        if not raw_date:
            return y.read(
                y.t('נא להקיש את תאריך הראייה שתי ספרות יום שתי ספרות חודש וארבע ספרות שנה'),
                'rep_date', max_digits=8, min_digits=8, typing_playback='Date',
            )
        g_date = _parse_date(raw_date)
        if not g_date:
            return _main_menu(y.t('התאריך שהוקש אינו תקין'))
        if g_date > today:
            return _main_menu(y.t('לא ניתן לדווח על תאריך עתידי'))

    if time_str is None:
        raw_time = _value(values, 'rep_time')
        if not raw_time:
            return y.read(
                y.t('נא להקיש את שעת הראייה שתי ספרות שעה ושתי ספרות דקות'),
                'rep_time', max_digits=4, min_digits=4, typing_playback='Time',
            )
        time_str = _parse_time(raw_time)
        if not time_str:
            return _main_menu(y.t('השעה שהוקשה אינה תקינה'))

    onah, onah_times = determine_onah_checked(time_str, g_date, user)
    anchor = hebrew_anchor_date(time_str, g_date, user)

    # ===== תיקון עיר אחרי שהדיווח כבר נשמר =====
    city_fix = _value(values, 'rep_city_fix')
    if city_fix is not None:
        veeset, _created = _save_sighting(user, g_date, time_str, onah,
                                          onah_times.reliable)
        if city_fix != '1':
            return _main_menu(y.t('הדיווח נשמר'), y.t(_onah_name(veeset.onah)))

        chosen = _value(values, 'rep_city_new')
        if not chosen:
            return _city_menu(
                'rep_city_new',
                y.msgs(y.t('העיר הרשומה כעת'), y.t(user.location_name or 'ירושלים')),
                other_label='להשארת העיר להקיש 9')
        if chosen == '9':
            return _main_menu(y.t('העיר לא שונתה'), y.t(_onah_name(veeset.onah)))

        locations.apply_to(user, PHONE_CHOICES[chosen][0])
        new_onah, new_times = determine_onah_checked(time_str, g_date, user)
        changed = new_onah != veeset.onah
        veeset.onah = new_onah
        veeset.onah_needs_review = not new_times.reliable
        db.session.commit()
        try:
            recalculate_all(user.id)
        except Exception:
            current_app.logger.exception('yemot: recalculate after city change')

        parts = [y.msgs(y.t('העיר עודכנה ל'), y.t(user.location_name))]
        if changed:
            parts += [y.t('והעונה השתנתה ל'), y.t(_onah_name(new_onah))]
        else:
            parts.append(y.msgs(y.t('העונה נשארה'), y.t(_onah_name(new_onah))))
        return _main_menu(*parts)

    # ===== אישור לפני הרישום =====
    confirm = _value(values, 'rep_confirm')
    if not confirm:
        return y.read(
            y.msgs(
                y.t('הראייה תירשם בתאריך'),
                y.h_date(anchor),
                y.t('בשעה'),
                _say_time(time_str),
                y.t(_onah_name(onah)),
                y.t('לאישור להקיש 1'),
                y.t('לביטול להקיש 2'),
                y.t('לחזרה לתפריט להקיש 0'),
            ),
            'rep_confirm', max_digits=1, min_digits=1,
            digits_allowed=[1, 2, 0],
        )

    if confirm != '1':
        return _main_menu(y.t('הדיווח בוטל'))

    veeset, _created = _save_sighting(user, g_date, time_str, onah,
                                      onah_times.reliable)

    notice = _report_boundary_notice(user, veeset, time_str)
    if notice:
        return y.read(y.msgs(*notice), 'rep_city_fix', max_digits=1,
                      min_digits=1, digits_allowed=[1, 2])

    parts = [y.t('הראייה נרשמה בהצלחה בתאריך'), y.h_date(anchor),
             y.t(_onah_name(onah))]
    if not onah_times.reliable:
        parts.append(y.t('העונה נקבעה בלי זמן מדויק ויש לאמת אותה באתר'))
    return _main_menu(*parts)


# ===== 2 — ימי פרישה וטבילה =====


def _say_when(target, onah=None):
    """
    מתי, בניסוח שנוח לקליטה בשיחה.

    ליום קרוב ניסוח יחסי, ולתאריך רחוק התאריך העברי המלא. ראה
    logic/phrasing.py.
    """
    phrase = relative_phrase(target, onah)
    if phrase:
        return y.t(phrase)
    return y.h_date(target)


def _describe_expected(item):
    """בונה רצף הודעות לתיאור יום פרישה אחד."""
    name = VESET_TYPE_NAMES.get(item['type'], 'יום פרישה')
    parts = [_say_when(item['gregorian_date'], item.get('onah')), y.t(name)]
    if item['type'] in HAFLAGAH_TYPES and item.get('haflagah_days'):
        parts += [y.n(item['haflagah_days']), y.t('ימים')]
    parts.append(y.t(_onah_name(item.get('onah'))))
    return y.msgs(*parts)


def _tvila_messages(vesetot):
    """
    מה שיש לומר על הטבילה ועל ההפסק, אם יש.

    ליל הטבילה נופל בערב של היום הלועזי השביעי לשבעה נקיים, ולכן היום העברי
    שלו הוא יום אחרי — וזה מה שמועבר לניסוח כדי שייאמר "ליל" הנכון.
    """
    if not vesetot:
        return []
    last = vesetot[-1]
    today = date.today()

    if last.hefsek_date and last.tvila_date:
        if last.tvila_date >= today:
            left = (last.tvila_date - today).days
            parts = [y.msgs(y.t('הטבילה'),
                            _say_when(last.tvila_date + timedelta(days=1),
                                      'layla'))]
            if left > 0:
                parts.append(y.msgs(y.t('בעוד'), y.n(left), y.t('ימים')))
            return parts
        return [y.t('הטבילה כבר עברה')]

    # לא נרשם הפסק — אומרים מתי אפשר לעשות אותו
    info = calc_earliest_hefsek(last, last.user)
    if info['hefsek_date'] >= today:
        return [y.msgs(y.t('הפסק טהרה אפשרי'),
                       _say_when(info['hefsek_date']),
                       y.t('לפני השקיעה'))]
    return [y.t('אפשר לעשות הפסק טהרה')]


def _flow_upcoming(user):
    # אותו חישוב שהלוח הראשי מציג — כולל קבועות וביטול ווסתות בהריון
    vesetot, expected, _ = get_user_expected(user)
    if not vesetot:
        return _main_menu(y.t('אין ראיות רשומות במערכת'))

    parts = list(_tvila_messages(vesetot))

    today = date.today()
    upcoming = [e for e in expected if e['gregorian_date'] >= today][:UPCOMING_LIMIT]
    if not upcoming:
        parts += [y.t('אין ימי פרישה קרובים'),
                  y.t('יתכן שהראייה האחרונה ישנה ויש לדווח על ראייה חדשה')]
        return _main_menu(*parts)

    parts.append(y.t('יום הפרישה הבא'))
    parts.append(_describe_expected(upcoming[0]))
    if len(upcoming) > 1:
        parts.append(y.t('ואחריו'))
        parts += [_describe_expected(item) for item in upcoming[1:]]
    return _main_menu(*parts)


# ===== 3 — ראיות אחרונות =====

# הקשה -> כמה חודשים אחורה
SIGHTING_RANGES = {'1': (6, 'חצי שנה'), '2': (12, 'שנה'), '3': (24, 'שנתיים')}
# תקרת ראיות שמוקראות בטווח, כדי ששיחה לא תימשך לנצח
RANGE_LIMIT = 12


def _say_sighting(veeset, short=False):
    """תיאור ראייה אחת. התאריך העברי הוא של היום שאליו היא שייכת."""
    parts = [_say_when(veeset.hebrew_anchor, veeset.onah)]
    if not short:
        parts += [y.t('בשעה'), _say_time(veeset.time_of_sighting)]
    parts.append(y.t(_onah_name(veeset.onah)))
    if (veeset.duration_days or 1) > 1:
        parts += [y.n(veeset.duration_days), y.t('ימים')]
    return y.msgs(*parts)


def _flow_sightings(user, values):
    """הראיות האחרונות — אחת, שלוש, או טווח."""
    choice = _value(values, 'sg_menu')
    if not choice:
        return y.read(
            y.msgs(y.t('לראייה האחרונה להקיש 1'),
                   y.t('לשלוש הראיות האחרונות להקיש 2'),
                   y.t('לטווח תאריכים להקיש 3'),
                   y.t('לחזרה לתפריט להקיש 0')),
            'sg_menu', max_digits=1, min_digits=1,
            digits_allowed=[1, 2, 3, 0],
        )
    if choice == '0':
        return _main_menu()

    query = Veeset.query.filter_by(user_id=user.id)\
                        .order_by(Veeset.gregorian_date.desc())

    if choice in ('1', '2'):
        wanted = 1 if choice == '1' else 3
        sightings = query.limit(wanted).all()
        if not sightings:
            return _main_menu(y.t('אין ראיות רשומות במערכת'))
        if choice == '1':
            return _main_menu(y.t('הראייה האחרונה נרשמה'),
                              _say_sighting(sightings[0]))
        parts = [y.msgs(y.n(len(sightings)), y.t('הראיות האחרונות'))]
        parts += [_say_sighting(item) for item in sightings]
        return _main_menu(*parts)

    # טווח תאריכים
    months = _value(values, 'sg_range')
    if not months:
        parts = [y.t('איזה טווח')]
        parts += [y.t(f'ל{label} אחורה להקיש {key}')
                  for key, (_, label) in SIGHTING_RANGES.items()]
        parts.append(y.t('לחזרה לתפריט להקיש 0'))
        return y.read(y.msgs(*parts), 'sg_range', max_digits=1, min_digits=1,
                      digits_allowed=list(SIGHTING_RANGES) + ['0'])

    if months == '0':
        return _main_menu()

    back, label = SIGHTING_RANGES[months]
    since = date.today() - timedelta(days=round(back * 30.44))
    sightings = query.filter(Veeset.gregorian_date >= since)\
                     .limit(RANGE_LIMIT).all()
    if not sightings:
        return _main_menu(y.t(f'אין ראיות רשומות ב{label} האחרונה'))

    parts = [y.msgs(y.n(len(sightings)), y.t(f'ראיות ב{label} האחרונה'))]
    if len(sightings) == RANGE_LIMIT:
        parts.append(y.t('מוקראות האחרונות בלבד'))
    parts += [_say_sighting(item, short=True) for item in sightings]
    return _main_menu(*parts)


# ===== 5 — הוספת תזכורת אישית =====

def _flow_add_reminder(user, values):
    """
    הוספת תזכורת. הכותרת נבחרת מרשימה קבועה ולא מוקלדת, כי אין דרך אמינה
    להזין טקסט עברי מלוח המקשים.
    """
    title_key = _value(values, 'rem_title')
    if not title_key:
        parts = [y.t('נא לבחור את סוג התזכורת')]
        parts += [y.t(f'ל{name} להקיש {key}')
                  for key, name in REMINDER_TITLES.items()]
        parts.append(y.t('לחזרה לתפריט להקיש 0'))
        return y.read(y.msgs(*parts), 'rem_title', max_digits=1, min_digits=1,
                      digits_allowed=list(REMINDER_TITLES) + ['0'])
    if title_key == '0':
        return _main_menu()
    title = REMINDER_TITLES.get(title_key)
    if not title:
        return _main_menu(y.t('בחירה לא מוכרת'))

    when = _value(values, 'rem_when')
    if not when:
        return y.read(
            y.msgs(y.t('לתזכורת להיום להקיש 1'),
                   y.t('למחר להקיש 2'),
                   y.t('לתאריך אחר להקיש 3'),
                   y.t('לחזרה לתפריט להקיש 0')),
            'rem_when', max_digits=1, min_digits=1,
            digits_allowed=[1, 2, 3, 0],
        )

    if when == '0':
        return _main_menu()
    if when == '1':
        g_date = date.today()
    elif when == '2':
        g_date = date.today() + timedelta(days=1)
    else:
        raw_date = _value(values, 'rem_date')
        if not raw_date:
            return y.read(
                y.t('נא להקיש את התאריך שתי ספרות יום שתי ספרות חודש וארבע ספרות שנה'),
                'rem_date', max_digits=8, min_digits=8, typing_playback='Date',
            )
        g_date = _parse_date(raw_date)
        if not g_date:
            return _main_menu(y.t('התאריך שהוקש אינו תקין'))
        if g_date < date.today():
            return _main_menu(y.t('לא ניתן לקבוע תזכורת לתאריך שעבר'))

    raw_time = _value(values, 'rem_time')
    if not raw_time:
        return y.read(
            y.t('נא להקיש את שעת התזכורת שתי ספרות שעה ושתי ספרות דקות'),
            'rem_time', max_digits=4, min_digits=4, typing_playback='Time',
        )
    time_str = _parse_time(raw_time)
    if not time_str:
        return _main_menu(y.t('השעה שהוקשה אינה תקינה'))

    # אותה שיחה יכולה לחזור לענף הזה עם אותם ערכים, ולכן תזכורת זהה אינה
    # נוצרת פעמיים
    existing = Reminder.query.filter_by(
        user_id=user.id, type='personal', title=title,
        gregorian_date=g_date, time_of_day=time_str).first()
    if existing is None:
        db.session.add(Reminder(
            user_id=user.id,
            type='personal',
            title=title,
            message='נוצר בשיחה טלפונית',
            gregorian_date=g_date,
            time_of_day=time_str,
            recurrence='once',
            active=True,
        ))
        db.session.commit()

    return _main_menu(
        y.t('התזכורת נקבעה'),
        y.t(title),
        y.g_date(g_date),
        y.t('בשעה'),
        _say_time(time_str),
    )


# ===== 6 — הגדרות =====

def _flow_settings(user, phone, values):
    choice = _value(values, 'set_menu')
    if not choice:
        parts = [y.t('לשמיעת ההגדרות הנוכחיות להקיש 1'),
                 y.t('לשינוי הקוד האישי להקיש 2')]
        parts += [y.t(f'למנהג {name} להקיש {key}')
                  for key, (_, name) in MINHAG_KEYS.items()]
        parts += [y.t('לימי הספירה להקיש 7'),
                  y.t('לשעות לפני תזכורת להקיש 8'),
                  y.t('לחזרה לתפריט להקיש 0')]
        return y.read(y.msgs(*parts), 'set_menu', max_digits=1, min_digits=1,
                      digits_allowed=[1, 2, 3, 4, 5, 6, 7, 8, 0])

    if choice == '0':
        return _main_menu()
    if choice == '1':
        return _say_settings(user)
    if choice == '2':
        return _flow_change_pin(user, phone, values)
    if choice in MINHAG_KEYS:
        return _flow_toggle_minhag(user, choice, values)
    if choice == '7':
        return _flow_sfira(user, values)
    if choice == '8':
        return _flow_reminder_hours(user, values)
    return _main_menu(y.t('בחירה לא מוכרת'))


def _say_settings(user):
    parts = [y.t('ההגדרות הנוכחיות')]
    if user.group:
        parts.append(y.t(f'קבוצה {user.group.name} בקהילה {user.community.name}'))
    for field, name in MINHAG_KEYS.values():
        value, source = user.minhag_with_source(field)
        parts.append(y.t(f'מנהג {name} {_on_off(value)} לפי {SOURCE_NAMES[source]}'))
    parts += [
        y.t('ימי הספירה'),
        y.n(user.yemei_sfira_days),
        y.t('תזכורת'),
        y.n(user.reminder_hours_before or 12),
        y.t('שעות מראש'),
    ]
    return _main_menu(*parts)


def _flow_change_pin(user, phone, values):
    """
    שינוי הקוד של המספר שממנו התקשרו. לבעל נקבע קוד נפרד משלו, גם אם עד
    כה השתמש בקוד המשותף.
    """
    new_pin = _value(values, 'set_pin')
    if not new_pin:
        return y.read(
            y.t('נא להקיש קוד חדש בן ארבע עד שמונה ספרות ולסיים בסולמית'),
            'set_pin', max_digits=8, min_digits=4,
        )

    valid, reason = validate_pin(new_pin, phone)
    if not valid:
        return _main_menu(y.t(reason), y.t('הקוד לא שונה'),
                          y.t('נא לבחור קוד אחר'))

    confirm = _value(values, 'set_pin2')
    if not confirm:
        return y.read(
            y.t('נא להקיש שוב את אותו קוד ולסיים בסולמית'),
            'set_pin2', max_digits=8, min_digits=4,
        )

    if confirm != new_pin:
        return _main_menu(y.t('הקודים שהוקשו אינם זהים'), y.t('הקוד לא שונה'))

    if user.is_husband_phone(phone):
        user.set_pin_husband(new_pin)
        message = y.t('הקוד של המספר הזה עודכן')
    else:
        user.set_pin(new_pin)
        message = y.t('הקוד עודכן')
    db.session.commit()

    return _main_menu(message)


def _flow_toggle_minhag(user, choice, values):
    field, name = MINHAG_KEYS[choice]

    # בקהילה סגורה רק המדריך קובע מנהגים
    if not user.can_edit_minhagim:
        value, source = user.minhag_with_source(field)
        return _main_menu(
            y.t(f'מנהג {name} {_on_off(value)} לפי {SOURCE_NAMES[source]}'),
            y.t('בקבוצה סגורה המנהגים נקבעים על ידי המדריך'),
            y.t('לשינוי יש לפנות אליו'))

    answer = _value(values, 'set_value')
    if not answer:
        return y.read(
            y.msgs(y.t(f'מנהג {name} כעת {_on_off(user.minhag(field))}'),
                   y.t('להפעלה להקיש 1'),
                   y.t('לביטול להקיש 2'),
                   y.t('לחזרה להגדרת הקבוצה להקיש 3'),
                   y.t('לחזרה לתפריט להקיש 0')),
            'set_value', max_digits=1, min_digits=1,
            digits_allowed=[1, 2, 3, 0],
        )

    if answer == '0':
        return _main_menu()
    if answer == '3':
        setattr(user, field + '_override', None)
        db.session.commit()
        value, source = user.minhag_with_source(field)
        return _main_menu(y.t(f'מנהג {name} חזר להגדרת הקבוצה'),
                          y.t(f'וכעת הוא {_on_off(value)}'))

    setattr(user, field + '_override', answer == '1')
    db.session.commit()
    return _main_menu(y.t(f'מנהג {name} {_on_off(answer == "1")}'))


def _flow_sfira(user, values):
    if not user.can_edit_minhagim:
        return _main_menu(y.t('ימי הספירה'), y.n(user.yemei_sfira_days),
                          y.t('ימים, לפי הגדרת הקבוצה'),
                          y.t('לשינוי יש לפנות למדריך'))

    answer = _value(values, 'set_sfira')
    if not answer:
        return y.read(
            y.msgs(y.t('ימי הספירה כעת'),
                   y.n(user.yemei_sfira_days),
                   y.t('לחמישה ימים להקיש 1'),
                   y.t('לארבעה ימים להקיש 2'),
                   y.t('לחזרה לתפריט להקיש 0')),
            'set_sfira', max_digits=1, min_digits=1,
            digits_allowed=[1, 2, 0],
        )

    if answer == '0':
        return _main_menu()

    user.minhag_yemei_sfira_override = ('ashkenaz' if answer == '1'
                                       else 'beit_yosef')
    db.session.commit()
    return _main_menu(y.t('ימי הספירה עודכנו ל'), y.n(user.yemei_sfira_days),
                      y.t('ימים'))


def _flow_reminder_hours(user, values):
    answer = _value(values, 'set_hours')
    if not answer:
        parts = [y.t('התזכורת נשלחת כעת'),
                 y.n(user.reminder_hours_before or 12),
                 y.t('שעות מראש')]
        parts += [y.msgs(y.t('ל'), y.n(hours), y.t(f'שעות להקיש {key}'))
                  for key, hours in REMINDER_HOURS.items()]
        parts.append(y.t('לחזרה לתפריט להקיש 0'))
        return y.read(y.msgs(*parts), 'set_hours', max_digits=1, min_digits=1,
                      digits_allowed=list(REMINDER_HOURS) + ['0'])

    if answer == '0':
        return _main_menu()

    hours = REMINDER_HOURS.get(answer)
    if not hours:
        return _main_menu(y.t('בחירה לא מוכרת'))

    user.reminder_hours_before = hours
    db.session.commit()
    return _main_menu(y.t('התזכורת תישלח'), y.n(hours), y.t('שעות מראש'))


# ===== 4 — תזכורות קרובות =====

def _flow_reminders(user):
    today = date.today()
    reminders = Reminder.query.filter_by(user_id=user.id, active=True)\
                              .filter(Reminder.gregorian_date >= today)\
                              .order_by(Reminder.gregorian_date)\
                              .limit(REMINDERS_LIMIT).all()
    if not reminders:
        return _main_menu(y.t('אין תזכורות קרובות'))

    parts = [y.t('התזכורות הקרובות')]
    parts += [y.msgs(y.g_date(r.gregorian_date), y.t(r.title or 'תזכורת'))
              for r in reminders]
    return _main_menu(*parts)


# ===== תפריט המדריך =====
#
# מדריך מזוהה לפי leads_group_id, ורשאי לגעת רק בקבוצה שהוא מדריך ובבנות
# שמשויכות אליה. כל ענף שכותב מסתיים בניתוק, כמו שאר הכותבים בקובץ, כדי
# שערכי הביניים לא יישארו בשיחה ויגרמו לכתיבה נוספת.


def _say_minhag_value(field, value):
    """הקראת ערך מנהג, כולל ימי הספירה שאינם כן ולא."""
    if field == 'minhag_yemei_sfira':
        return y.msgs(y.n(4 if value == 'beit_yosef' else 5), y.t('ימים'))
    return y.t(_on_off(value))


def _leader_menu(user, *messages):
    group = user.led_group
    parts = list(messages) or [
        y.t(f'שלום, כאן ניהול הקבוצה {group.name}'),
        y.t(f'בקהילה {group.community.name}'),
    ]
    parts += [
        y.t('לשמיעת הגדרות הקבוצה להקיש 1'),
        y.t('לשינוי מנהג לכל הקבוצה להקיש 2'),
        y.t('למשתמשת לפי מספר טלפון להקיש 3'),
        y.t('להשארת הודעה להקיש 4'),
        y.t('לתפריט האישי להקיש 8'),
        y.t('לסיום להקיש 9'),
    ]
    return y.read(y.msgs(*parts), 'ld_menu', max_digits=1, min_digits=1,
                  digits_allowed=[1, 2, 3, 4, 8, 9])


def _flow_leader(user, values):
    """
    מחזיר תשובה לימות, או None כדי להמשיך לתפריט האישי של המדריך.
    """
    group = user.led_group
    if group is None:
        return _end(y.t('הקבוצה אינה קיימת במערכת'))

    choice = _value(values, 'ld_menu')
    if not choice:
        return _leader_menu(user)

    if len(values.getlist('ld_menu')) > MAX_MENU_ROUNDS:
        current_app.logger.warning('yemot: leader menu round limit reached')
        return _end(y.t('אירעה תקלה'), y.t('נא להתקשר שוב'))

    if choice == '8':
        return None
    if choice == '1':
        return _leader_say_group(user, group)
    if choice == '2':
        return _leader_set_group(user, group, values)
    if choice == '3':
        return _leader_member(user, group, values)
    if choice == '4':
        return _leader_message(user, group, values)
    return _end(y.t('להתראות'))


def _leader_say_group(user, group):
    """הקראת מה שהקבוצה קובעת, ומה יורש מהקהילה."""
    parts = [y.t(f'הגדרות הקבוצה {group.name}')]
    for field, name in LEADER_MINHAG_KEYS.values():
        stated = getattr(group, field)
        if stated is None:
            parts.append(y.msgs(y.t(f'{name} לפי הקהילה'),
                                _say_minhag_value(
                                    field, getattr(group.community, field)
                                    if getattr(group.community, field) is not None
                                    else MINHAG_DEFAULTS[field])))
        else:
            parts.append(y.msgs(y.t(name), _say_minhag_value(field, stated)))

    members = User.query.filter_by(group_id=group.id).all()
    excluded = sum(1 for m in members if m.override_count)
    parts.append(y.msgs(y.t('בקבוצה'), y.n(len(members)), y.t('משתמשות')))
    if excluded:
        parts.append(y.msgs(y.t('מהן'), y.n(excluded),
                            y.t('עם החרגה אישית')))
    return _leader_menu(user, *parts)


def _leader_pick_minhag(val_name, prompt):
    parts = [y.t(prompt)]
    parts += [y.t(f'ל{name} להקיש {key}')
              for key, (_, name) in LEADER_MINHAG_KEYS.items()]
    parts.append(y.t('לחזרה לתפריט הניהול להקיש 0'))
    return y.read(y.msgs(*parts), val_name, max_digits=1, min_digits=1,
                  digits_allowed=list(LEADER_MINHAG_KEYS) + ['0'])


def _leader_pick_value(val_name, field, name, current, inherit_label):
    if field == 'minhag_yemei_sfira':
        options = [y.t('לחמישה ימים להקיש 1'), y.t('לארבעה ימים להקיש 2')]
    else:
        options = [y.t('להפעלה להקיש 1'), y.t('לביטול להקיש 2')]
    parts = [y.msgs(y.t(f'{name} כעת'), _say_minhag_value(field, current))]
    parts += options
    parts.append(y.t(f'{inherit_label} להקיש 3'))
    parts.append(y.t('לחזרה לתפריט הניהול להקיש 0'))
    return y.read(y.msgs(*parts), val_name, max_digits=1, min_digits=1,
                  digits_allowed=[1, 2, 3, 0])


def _leader_value_from_key(field, key):
    """ההקשה -> הערך שיישמר. 3 פירושו ירושה, כלומר None."""
    if key == '3':
        return None
    if field == 'minhag_yemei_sfira':
        return 'ashkenaz' if key == '1' else 'beit_yosef'
    return key == '1'


def _leader_set_group(user, group, values):
    """שינוי מנהג לכל הקבוצה."""
    key = _value(values, 'ld_minhag')
    if not key:
        return _leader_pick_minhag('ld_minhag', 'איזה מנהג לשנות לכל הקבוצה')
    if key == '0':
        return _leader_menu(user)
    field, name = LEADER_MINHAG_KEYS[key]

    answer = _value(values, 'ld_value')
    if answer == '0':
        return _leader_menu(user)
    if not answer:
        current = getattr(group, field)
        if current is None:
            current = (getattr(group.community, field)
                       if getattr(group.community, field) is not None
                       else MINHAG_DEFAULTS[field])
        return _leader_pick_value('ld_value', field, name, current,
                                  'להחזרה להגדרת הקהילה')

    setattr(group, field, _leader_value_from_key(field, answer))
    db.session.commit()

    if answer == '3':
        return _leader_menu(user, y.t(f'{name} בקבוצה חזר להגדרת הקהילה'))
    return _leader_menu(
        user,
        y.msgs(y.t(f'{name} בקבוצה'),
               _say_minhag_value(field, getattr(group, field))),
        y.t('השינוי חל על כל מי שאין לה החרגה אישית'))


def _find_member(group, raw_phone):
    """משתמשת מהקבוצה לפי מספר שלה או של בעלה, או None."""
    phone = normalize_phone(_digits(raw_phone))
    return (User.query.filter_by(phone=phone, group_id=group.id).first()
            or User.query.filter_by(phone_husband=phone,
                                    group_id=group.id).first())


def _leader_member(user, group, values):
    """משתמשת אחת: הגדרות והחרגות, או סטטיסטיקת שימוש."""
    raw_phone = _value(values, 'ld_phone')
    if not raw_phone:
        return y.read(
            y.t('נא להקיש את מספר הטלפון של המשתמשת ולסיים בסולמית'),
            'ld_phone', max_digits=10, min_digits=9, typing_playback='Phone',
        )

    target = _find_member(group, raw_phone)
    if target is None:
        return _leader_menu(
            user, y.t('המספר שהוקש אינו שייך לאף משתמשת בקבוצה'))

    choice = _value(values, 'ld_member_menu')
    if not choice:
        return y.read(
            y.msgs(y.t(f'נבחרה {target.name or "המשתמשת"}'),
                   y.t('להגדרות ולהחרגות להקיש 1'),
                   y.t('לסטטיסטיקת השימוש להקיש 2'),
                   y.t('לחזרה לתפריט הניהול להקיש 0')),
            'ld_member_menu', max_digits=1, min_digits=1,
            digits_allowed=[1, 2, 0],
        )
    if choice == '0':
        return _leader_menu(user)
    if choice == '2':
        return _leader_member_stats(user, target)
    return _leader_member_settings(user, target, values)


def _leader_member_stats(user, target):
    """
    סטטיסטיקת שימוש בלבד.

    מספר דיווחים וותק גס, בלי תאריכים ובלי פרטי ראיות — אותה הגבלה שבאתר.
    המטרה היא לדעת מי אינה משתמשת, ולא מה היא דיווחה.
    """
    stats = member_stats([target])[target.id]
    parts = [y.t(f'סטטיסטיקה של {target.name or "המשתמשת"}'),
             y.msgs(y.n(stats['count']), y.t('דיווחים')),
             y.t(stats['recency'])]
    if stats['review']:
        parts.append(y.msgs(y.n(stats['review']),
                            y.t('ראיות דורשות אימות עונה')))
    if target.override_count:
        parts.append(y.msgs(y.n(target.override_count),
                            y.t('החרגות אישיות')))
    else:
        parts.append(y.t('בלי החרגות אישיות, יורשת הכל מהקבוצה'))
    return _leader_menu(user, *parts)


def _leader_member_settings(user, target, values):
    """החרגה אישית למשתמשת אחת."""
    key = _value(values, 'ld_member_minhag')
    if not key:
        parts = [y.t(f'ההגדרות של {target.name or "המשתמשת"}')]
        for field, name in LEADER_MINHAG_KEYS.values():
            value, source = target.minhag_with_source(field)
            parts.append(y.msgs(y.t(name), _say_minhag_value(field, value),
                                y.t(f'לפי {SOURCE_NAMES[source]}')))
        parts.append(y.t('לשינוי, איזה מנהג להחריג לה'))
        parts += [y.t(f'ל{name} להקיש {k}')
                  for k, (_, name) in LEADER_MINHAG_KEYS.items()]
        parts.append(y.t('לחזרה לתפריט הניהול להקיש 0'))
        return y.read(y.msgs(*parts), 'ld_member_minhag', max_digits=1,
                      min_digits=1,
                      digits_allowed=list(LEADER_MINHAG_KEYS) + ['0'])

    if key == '0':
        return _leader_menu(user)
    field, name = LEADER_MINHAG_KEYS[key]
    answer = _value(values, 'ld_member_value')
    if answer == '0':
        return _leader_menu(user)
    if not answer:
        return _leader_pick_value('ld_member_value', field, name,
                                  target.minhag(field),
                                  'לביטול ההחרגה וחזרה להגדרת הקבוצה')

    setattr(target, field + '_override', _leader_value_from_key(field, answer))
    db.session.commit()

    if answer == '3':
        value, source = target.minhag_with_source(field)
        return _leader_menu(
            user, y.t(f'ההחרגה של {name} בוטלה'),
            y.msgs(y.t('וכעת'), _say_minhag_value(field, value),
                   y.t(f'לפי {SOURCE_NAMES[source]}')))
    return _leader_menu(user, y.t(f'{name} הוחרג עבור המשתמשת'),
                        _say_minhag_value(field, target.minhag(field)))


# ===== 4 — השארת הודעה =====


def _leader_message(user, group, values):
    """
    הקלטת הודעה לכל הקבוצה או למשתמשת אחת.

    ההודעה אינה נשלחת החוצה: היא נשמעת לנמענת בשיחה הבאה שלה לשלוחה, ואז
    מסומנת כנשמעה. מסירה יזומה תיכנס ב-logic/messages.deliver.
    """
    target_choice = _value(values, 'ld_msg_target')
    if not target_choice:
        return y.read(
            y.msgs(y.t('להודעה לכל הקבוצה להקיש 1'),
                   y.t('להודעה למשתמשת אחת להקיש 2'),
                   y.t('לחזרה לתפריט הניהול להקיש 0')),
            'ld_msg_target', max_digits=1, min_digits=1,
            digits_allowed=[1, 2, 0],
        )

    if target_choice == '0':
        return _leader_menu(user)

    target_user = None
    if target_choice == '2':
        raw_phone = _value(values, 'ld_msg_phone')
        if not raw_phone:
            return y.read(
                y.t('נא להקיש את מספר הטלפון של המשתמשת ולסיים בסולמית'),
                'ld_msg_phone', max_digits=10, min_digits=9,
                typing_playback='Phone',
            )
        target_user = _find_member(group, raw_phone)
        if target_user is None:
            return _leader_menu(
            user, y.t('המספר שהוקש אינו שייך לאף משתמשת בקבוצה'))

    who = (target_user.name or 'המשתמשת') if target_user else 'כל הקבוצה'
    file_name = message_file_name(group.id, values.get('ApiCallId'))

    if not _value(values, 'ld_msg_rec'):
        return y.record(
            y.msgs(y.t(f'ההודעה תישמע ל{who}'),
                   y.t('נא להקליט אחרי הצפצוף, ולסיים בסולמית')),
            'ld_msg_rec', message_path(), file_name,
            min_length=1, max_length=180,
        )

    # אותה שיחה יכולה להגיע לכאן שוב, ולכן לא נוצרת הודעה שנייה לאותו קובץ
    path = f'{message_path()}/{file_name}'
    if GroupMessage.query.filter_by(group_id=group.id,
                                    recording_path=path).first() is None:
        create_message(group, user, kind='recording', target_user=target_user,
                       recording_path=path)

    return _leader_menu(user, y.t('ההודעה נשמרה'),
                        y.t(f'היא תישמע ל{who} בשיחה הבאה'))
