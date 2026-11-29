"""
חשבון חודשים בלוח העברי.

עד כאן המעבר לחודש הבא נעשה בתעלול של "תאריך לועזי פלוס 29, ואם נשארנו
באותו חודש עברי אז עוד 2". זה גם שביר וגם לא ידע לטפל ביום ל' שאין לו מקביל
בחודש הבא: בניית HebrewDate עם יום 30 בחודש חסר זרקה חריגה, ה-except החזיר
תאריך שרירותי, ובשנתיים זה קרה עשר פעמים.

כאן המעבר נעשה דרך מספר היום היוליאני (to_jdn / from_jdn), ולכן הוא מדויק
גם במעבר שנה וגם באדר א' ואדר ב' בשנה מעוברת.
"""
from hdate import HebrewDate


def month_first(hebrew_date) -> HebrewDate:
    """א' בחודש של התאריך העברי הנתון."""
    return hebrew_date.replace(day=1)


def next_month_first(hebrew_date) -> HebrewDate:
    """א' בחודש העברי שאחרי התאריך הנתון."""
    first = month_first(hebrew_date)
    return HebrewDate.from_jdn(first.to_jdn() + first.days_in_month(first.month))


def next_month_same_day(g_date, target_day: int) -> HebrewDate:
    """
    היום target_day בחודש העברי שאחרי g_date.

    לראייה ביום ל' בחודש שאחריו חסר אין יום ל' מקביל. ל' וא' הם שני ימי ראש
    חודש, וכשהחודש הבא חסר נשאר ממנו רק א', ולכן היום הצפוי הוא א' של החודש
    שאחרי החודש החסר. כל יום עד כ"ט קיים בכל חודש עברי, ולכן המקרה הזה חל
    על ל' בלבד.
    """
    following = next_month_first(HebrewDate.from_gdate(g_date))
    if target_day <= following.days_in_month(following.month):
        return HebrewDate(following.year, following.month, target_day)
    return next_month_first(following)


def next_month_same_day_gdate(g_date, target_day: int):
    """כמו next_month_same_day, בתאריך לועזי."""
    return next_month_same_day(g_date, target_day).to_gdate()
