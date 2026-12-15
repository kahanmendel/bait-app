"""
כללי אורך הראייה ביחס להפסק הטהרה.

שני כללים, ושניהם נובעים מכך שההפסק הוא הקובע:

1. **אין לדווח על אורך ראייה שעוד לא עבר.** אורך הראייה ידוע רק בדיעבד,
   ולכן היום האחרון שלה אינו יכול להיות אחרי היום.

2. **הפסק שכבר נרשם גובר על האורך.** ההפסק הוא הבדיקה שמאשרת שהראייה
   פסקה, ולכן הראייה אינה יכולה להימשך אחריו. עדכון אורך רטרואקטיבי נחתך
   לפי ההפסק, ואינו מבטל אותו.

הכלל השני הוא גם הסיבה שעריכת ראייה אינה מוחקת הפסק שכבר נרשם, אלא רק
כשתאריך הראייה עצמו השתנה — ואז ההפסק שנרשם שייך לתאריך אחר.
"""
from datetime import date, timedelta


class FutureDurationError(ValueError):
    """ראייה שהיום האחרון שלה עוד לא עבר."""

    def __init__(self, last_day, today, duration=1):
        self.last_day = last_day
        self.today = today
        self.duration = duration
        if duration <= 1:
            # כאן התאריך עצמו עתידי, ולא האורך
            message = f'תאריך הראייה {last_day:%d/%m/%Y} עוד לא הגיע'
        else:
            message = f'אורך הראייה מגיע עד {last_day:%d/%m/%Y}, שעוד לא עבר'
        super().__init__(message)


def last_day_of(start, duration):
    return start + timedelta(days=max(duration or 1, 1) - 1)


def resolve_duration(start, duration, hefsek_date=None, today=None):
    """
    מחזיר (אורך, סיבת חיתוך) לאורך ראייה שמבקשים לשמור.

    סיבת החיתוך היא None אם לא נחתך, או 'hefsek' אם הפסק שכבר נרשם קיצר
    אותו. אורך שהיום האחרון שלו עתידי זורק FutureDurationError.
    """
    today = today or date.today()
    duration = max(int(duration or 1), 1)

    last_day = last_day_of(start, duration)
    if last_day > today:
        raise FutureDurationError(last_day, today, duration)

    # הפסק שכבר נרשם קובע: הראייה אינה נמשכת אחריו
    if hefsek_date and last_day > hefsek_date:
        capped = (hefsek_date - start).days + 1
        return max(capped, 1), 'hefsek'

    return duration, None


def hefsek_still_valid(veeset, new_start):
    """
    האם הפסק שכבר נרשם נשאר שייך לראייה אחרי עריכה.

    הפסק שייך לתאריך ראייה מסוים. שינוי שעה, אורך או הערה אינו נוגע בו,
    ושינוי תאריך הראייה מנתק אותו ממנה.
    """
    if not veeset.hefsek_date:
        return False
    return veeset.gregorian_date == new_start
