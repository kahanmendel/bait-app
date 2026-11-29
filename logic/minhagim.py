"""
החלת בחירות מנהגים מטופס, על קהילה, על קבוצה או על משתמשת.

בקהילה ובקבוצה השדות נקראים בשמם (minhag_tikou), ובמשתמשת ההחרגה נשמרת
ב-minhag_tikou_override. מכאן ה-suffix.

הכתיבה כאן תמיד מפורשת: שדה שאינו בטופס אינו משנה דבר. הגרסה הקודמת של
מסך ההגדרות כתבה "המנהג דלוק אם הוא בטופס", ולכן שני מנהגים שלא היו במסך
כלל התאפסו בשקט בכל שמירה.
"""
from models import MINHAG_FIELDS

INHERIT = 'inherit'
SFIRA_VALUES = ('ashkenaz', 'beit_yosef')


def apply_minhag_form(holder, form, suffix=''):
    """
    מחיל את בחירות המנהגים ומחזיר את רשימת השדות שהשתנו בפועל.

    הערך 'inherit' (או ריק) מנקה את הערך, וההגדרה יורדת לחוליה הבאה
    בשרשרת ההורשה.
    """
    changed = []
    for field in MINHAG_FIELDS:
        if field not in form:
            continue
        raw = (form.get(field) or '').strip()

        if raw in (INHERIT, ''):
            value = None
        elif field == 'minhag_yemei_sfira':
            if raw not in SFIRA_VALUES:
                continue
            value = raw
        else:
            if raw not in ('0', '1'):
                continue
            value = raw == '1'

        attribute = field + suffix
        if getattr(holder, attribute) != value:
            changed.append(field)
        setattr(holder, attribute, value)
    return changed


def describe(holder, suffix=''):
    """שדה -> הערך שהחוליה הזאת קובעת, או None אם אין לה דעה."""
    return {f: getattr(holder, f + suffix) for f in MINHAG_FIELDS}
