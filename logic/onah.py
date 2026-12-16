"""
קביעת עונה (יום/לילה) לפי שעה, תאריך ומיקום המשתמשת.

עונת יום: מהנץ החמה עד השקיעה.
עונת לילה: מהשקיעה עד הנץ.

הזמנים מחושבים מקומית ב-logic/zmanim.py. כל מצב שבו אין זמן מדויק — שגיאת
חישוב, או זמנים ידניים חסרים או פגומים — מחזיר עונה שמסומנת כבלתי אמינה
ושולח התראה למייל. הקוראים שכותבים ראייה לבסיס הנתונים מסמנים אותה
ב-onah_needs_review, כדי שתופיע לאימות ולא תיבלע בשקט.

שים לב: עונת לילה שייכת ליום העברי הבא. ההזזה הזאת אינה מיושמת בחישובים
כרגע — ראה README.
"""
from datetime import date, time, timedelta

from logic.alerts import send_alert
from logic.zmanim import (
    compute_sun_times,
    custom_sun_times,
    fallback_sun_times,
)


def get_sun_times(lat, lon, d: date):
    """
    הנץ ושקיעה למיקום ולתאריך.

    חישוב מקומי. אם הוא נכשל — דבר שאינו אמור לקרות, כי אין כאן קריאת רשת —
    נשלחת התראה ומוחזרת ברירת מחדל גסה המסומנת כבלתי אמינה.
    """
    try:
        return compute_sun_times(lat, lon, d)
    except Exception as exc:
        fallback = fallback_sun_times()
        send_alert(
            'bait-app: חישוב הנץ ושקיעה נכשל',
            'חישוב הזמנים המקומי נכשל, והמערכת נפלה לברירת מחדל של '
            f'{fallback.hanetz:%H:%M} ו-{fallback.shkia:%H:%M}.\n'
            f'תאריך: {d}\nמיקום: {lat}, {lon}\n'
            f'שגיאה: {exc.__class__.__name__}: {exc}\n\n'
            'כל עונה שתיקבע עד לתיקון מסומנת כדורשת אימות.',
            key='zmanim_compute_failed',
        )
        return fallback


def user_sun_times(user, d: date):
    """
    הזמנים הרלוונטיים למשתמשת — ידניים אם ביקשה, ואחרת מחושבים.

    זמנים ידניים פגומים אינם מושתקים: נשלחת התראה, החישוב המקומי משמש
    כגיבוי מספרי, והתוצאה מסומנת כבלתי אמינה כי אינה מה שהמשתמשת ביקשה.
    """
    lat = getattr(user, 'location_lat', None)
    lon = getattr(user, 'location_lon', None)

    if getattr(user, 'use_auto_times', True):
        return get_sun_times(lat, lon, d)

    try:
        return custom_sun_times(user)
    except Exception as exc:
        send_alert(
            'bait-app: זמנים ידניים חסרים או פגומים',
            f'המשתמשת (id={getattr(user, "id", "?")}) מוגדרת לזמנים ידניים, '
            f'אבל הם אינם שמישים: {exc}\n'
            f'הנץ: {user.custom_hanetz!r}  שקיעה: {user.custom_shkia!r}\n'
            f'תאריך: {d}\n\n'
            'המערכת השתמשה בזמנים המחושבים למיקום שלה, והעונה סומנה '
            'כדורשת אימות.',
            key=f'custom_times_invalid:{getattr(user, "id", "?")}',
        )
        return get_sun_times(lat, lon, d)\
            ._replace(source='computed_instead_of_custom', reliable=False)


def is_after_sunset(sighting_time: str, sighting_date: date, user) -> bool:
    """
    האם השעה היא אחרי השקיעה של אותו יום לועזי.

    עונת לילה פרוסה על שני תאריכים לועזיים: מהשקיעה ועד חצות שייכת ליום
    הלועזי הזה, ומחצות ועד הנץ ליום שאחריו. רק החלק הראשון הוא שמזיז את
    היום העברי קדימה.
    """
    hour, minute = (int(part) for part in sighting_time.split(':'))
    return time(hour, minute) >= user_sun_times(user, sighting_date).shkia


def hebrew_anchor_date(sighting_time: str, sighting_date: date, user) -> date:
    """
    התאריך הלועזי שהתאריך העברי שלו הוא התאריך העברי של הראייה.

    היום העברי מתחיל בשקיעה, ולכן ראייה אחרי השקיעה שייכת ליום העברי הבא.
    ראייה לפני הנץ שייכת ליום העברי שכבר התחיל בשקיעה הקודמת, כלומר לאותו
    תאריך עברי כמו היום הלועזי שבו היא נרשמה — ולכן אינה מזיזה דבר.

    כל חשבון שנעשה בימים עבריים — יום החודש, זיהוי וסת קבועה, ספירת הימים
    עד ההפסק — צריך לצאת מהתאריך הזה ולא מהתאריך הלועזי של הראייה.
    """
    if is_after_sunset(sighting_time, sighting_date, user):
        return sighting_date + timedelta(days=1)
    return sighting_date


# חצי שעה סביב הנץ או השקיעה. בטווח הזה הפרש של כמה דקות בין עיר לעיר
# הופך את העונה, ולכן שם דווקא שואלים את המשתמשת אם היא במקום שרשום לה
BOUNDARY_MINUTES = 30


def near_boundary(sighting_time: str, sighting_date: date, user,
                  minutes: int = BOUNDARY_MINUTES):
    """
    האם השעה קרובה להנץ או לשקיעה, ובכמה דקות.

    מחזיר (איזה גבול, דקות מרחק) — 'hanetz', 'shkia', או (None, None).

    זו הנקודה שבה המיקום קריטי: ההפרש בין צפון הארץ לדרומה הוא כמה דקות,
    ולכן ראייה בטווח הזה עלולה להיקבע לעונה הלא נכונה אם העיר הרשומה אינה
    המקום שבו היא נמצאת באמת.
    """
    hour, minute = (int(part) for part in sighting_time.split(':'))
    at = hour * 60 + minute
    times = user_sun_times(user, sighting_date)

    closest, distance = None, None
    for name, moment in (('hanetz', times.hanetz), ('shkia', times.shkia)):
        gap = abs(at - (moment.hour * 60 + moment.minute))
        if gap <= minutes and (distance is None or gap < distance):
            closest, distance = name, gap
    return closest, distance


def determine_onah_checked(sighting_time: str, sighting_date: date, user):
    """
    קובע עונה ומחזיר (עונה, זמנים).

    העונה היא 'yom' או 'layla'. הזמנים כוללים reliable — False פירושו שהעונה
    נקבעה בלי זמן מדויק ויש לאמת אותה.
    """
    hour, minute = (int(part) for part in sighting_time.split(':'))
    times = user_sun_times(user, sighting_date)

    sighting = time(hour, minute)
    onah = 'yom' if times.hanetz <= sighting < times.shkia else 'layla'
    return onah, times

