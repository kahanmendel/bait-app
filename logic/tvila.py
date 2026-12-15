"""
חישוב הפסק טהרה ויום הטבילה.
אשכנזים: 5 ימים מתחילת ראייה (כולל יום הראייה)
בית יוסף: 4 ימים
הפסק טהרה: לפני שקיעה של היום האחרון
7 נקיים: מתחילים מהלילה שאחרי ההפסק
טבילה: לילה שאחרי יום 7
"""
from datetime import date, timedelta
from logic.onah import user_sun_times
from hdate import HebrewDate


def calc_earliest_hefsek(veeset, user) -> dict:
    """
    מחשב את היום המוקדם ביותר לעשות הפסק טהרה.
    אשכנזים: יום 5 (כולל יום הראייה)
    בית יוסף: יום 4
    """
    days = user.yemei_sfira_days  # 4 או 5
    # הספירה יוצאת מהיום העברי של הראייה: ראייה שאחרי השקיעה שייכת ליום
    # הבא, ולכן יום 1 שלה מאוחר ביום
    start = veeset.hebrew_anchor
    by_count = start + timedelta(days=days - 1)

    # הפסק טהרה הוא הבדיקה שמאשרת שהראייה פסקה, ולכן אינו יכול לקדום
    # לסופה. עד כאן duration_days לא נכנס לחישוב כלל, והמסך אישר הפסק
    # בתוך הראייה — ראייה של שבעה ימים קיבלה הפסק יומיים לפני שהסתיימה.
    # מה שעדיין פתוח לפסק הוא מאיזה יום מתחילה הספירה בראייה שבלילה,
    # ולא העובדה שאין הפסק לפני סוף הראייה.
    last_day = start + timedelta(days=max(veeset.duration_days or 1, 1) - 1)
    hefsek_date = max(by_count, last_day)
    delayed_by_duration = hefsek_date > by_count

    hd = HebrewDate.from_gdate(hefsek_date)

    # שעת שקיעה. user_sun_times מכבד זמנים ידניים, מחשב מקומית אחרת,
    # ומתריע בעצמו על כל מצב שבו אין זמן מדויק
    times = user_sun_times(user, hefsek_date)
    shkia = times.shkia.strftime('%H:%M')

    label = (f'הפסק טהרה ניתן לעשות ביום {hd.day} {hd.month} '
             f'לפני השקיעה ({shkia})')
    if delayed_by_duration:
        label += f', לפי סוף הראייה שנמשכה {veeset.duration_days} ימים'

    return {
        'hefsek_date': hefsek_date,
        'hebrew_date': f'{hd.day} {hd.month} {hd.year}',
        'before_shkia': shkia,
        'minhag': 'אשכנזים' if days == 5 else 'בית יוסף',
        'by_count_date': by_count,
        'delayed_by_duration': delayed_by_duration,
        'label': label,
    }


def calc_tvila(hefsek_date: date) -> dict:
    """
    שבעה ימים נקיים ומועד הטבילה.

    הלילה הראשון של השבעה הוא הלילה שאחרי ההפסק, ויום 7 הוא שבעה ימים
    לועזיים אחרי ההפסק. הטבילה היא בלילה שאחרי יום 7.

    **הלילה הזה נופל בערב של היום הלועזי השביעי, לא השמיני.** היום העברי
    מתחיל בשקיעה, ולכן ליל י"ח מתחיל בערב של י"ז הלועזי. עד כאן נשמר כאן
    היום הלועזי השמיני, ולכן תזכורת שהייתה נבנית על השדה הזה הייתה מגיעה
    יום אחרי הטבילה.

    tvila_date      — היום הלועזי שבערבו טובלים
    tvila_hebrew    — היום העברי שמתחיל באותו ערב
    """
    shiva_start = hefsek_date + timedelta(days=1)
    shiva_end = hefsek_date + timedelta(days=7)

    # בערבו של היום הזה טובלים
    tvila_date = shiva_end
    # והיום העברי שמתחיל באותו ערב הוא זה
    hebrew_night = HebrewDate.from_gdate(hefsek_date + timedelta(days=8))

    hd_start = HebrewDate.from_gdate(shiva_start)
    hd_end = HebrewDate.from_gdate(shiva_end)

    tvila_hebrew = f'{hebrew_night.day} {hebrew_night.month} {hebrew_night.year}'
    return {
        'shiva_start': shiva_start,
        'shiva_start_hebrew': f'{hd_start.day} {hd_start.month} {hd_start.year}',
        'shiva_end': shiva_end,
        'shiva_end_hebrew': f'{hd_end.day} {hd_end.month} {hd_end.year}',
        'tvila_date': tvila_date,
        'tvila_hebrew': tvila_hebrew,
        'label': (f'טבילה בליל {tvila_hebrew}, '
                  f'כלומר בערב יום {tvila_date.strftime("%d/%m/%Y")}'),
    }
