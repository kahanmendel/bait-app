"""
הגדרות מערכת — זוגות מפתח וערך בבסיס הנתונים.

לא בזיכרון התהליך: ב-Cloud Run רצות כמה מכונות והן מתחלפות, ולכן מצב
שיושב בזיכרון היה נראה שונה בין שיחה לשיחה. קריאה נכשלת מחזירה את
ברירת המחדל ואינה זורקת, כדי שתקלת בסיס נתונים לא תפיל שיחה טלפונית.
"""
from extensions import db
from models import AppSetting

AUTO_APPROVE = 'auto_approve'


def get(key, default=None):
    try:
        row = db.session.get(AppSetting, key)
    except Exception:
        try:
            db.session.rollback()
        except Exception:
            pass
        return default
    return default if row is None else row.value


def set_value(key, value):
    row = db.session.get(AppSetting, key)
    if row is None:
        row = AppSetting(key=key)
        db.session.add(row)
    row.value = str(value)
    db.session.commit()
    return row.value


def auto_approve_on() -> bool:
    """האם אישור אוטומטי פעיל. ברירת המחדל כבויה."""
    return get(AUTO_APPROVE, '0') == '1'


def set_auto_approve(enabled: bool) -> bool:
    set_value(AUTO_APPROVE, '1' if enabled else '0')
    return enabled
