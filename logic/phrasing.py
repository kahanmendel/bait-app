"""
ניסוח תאריכים להקראה.

תאריך מלא קשה לקליטה בשיחה. ליום קרוב עדיף ניסוח יחסי — "השבוע ביום
חמישי" — ורק לתאריך רחוק מקריאים את התאריך העברי המלא.

**עונת לילה נאמרת כ"ליל" ולא כ"יום".** היום העברי מתחיל בערב, ולכן ליל
חמישי הוא ערב רביעי בלוח הלועזי, וזה הניסוח שאישה מזהה. העוגן שמגיע לכאן
הוא היום העברי (ראה logic/onah.hebrew_anchor_date), ולכן אין צורך להזיז
אותו שוב.
"""
from datetime import date, timedelta

# ראשון עד שבת, לפי weekday של פייתון שמתחיל בשני
DAY_NAMES = ['שני', 'שלישי', 'רביעי', 'חמישי', 'שישי', 'שבת', 'ראשון']


def day_name(value: date) -> str:
    return DAY_NAMES[value.weekday()]


def week_start(value: date) -> date:
    """יום ראשון של השבוע שבו נופל התאריך."""
    return value - timedelta(days=(value.weekday() + 1) % 7)


def relative_phrase(target: date, onah=None, today=None):
    """
    ניסוח יחסי לתאריך, או None אם הוא רחוק מכדי לנסח כך.

    None פירושו שהקורא יקריא את התאריך העברי המלא.
    """
    today = today or date.today()
    if target < today:
        return None

    unit = 'בליל' if onah == 'layla' else 'ביום'

    if target == today:
        return 'היום' if onah != 'layla' else 'הלילה'
    if target == today + timedelta(days=1):
        return 'מחר' if onah != 'layla' else 'מחר בלילה'

    this_week = week_start(today)
    next_week = this_week + timedelta(days=7)
    week_after = this_week + timedelta(days=14)

    if target < next_week:
        return f'השבוע {unit} {day_name(target)}'
    if target < week_after:
        return f'שבוע הבא {unit} {day_name(target)}'
    return None


def days_until(target: date, today=None) -> int:
    return (target - (today or date.today())).days
