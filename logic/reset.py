"""
איפוס קוד אישי.

הקוד החד פעמי נוצר, מוצג **פעם אחת** למי שמפיק אותו, ונשמר מגובב בלבד —
כמו הקוד האישי עצמו. כך גם גישה לבסיס הנתונים אינה מאפשרת השתלטות על חשבון.

שלוש שכבות הגנה:
  תפוגה       — RESET_TTL_MINUTES דקות
  ניסיונות    — RESET_MAX_ATTEMPTS הקשות שגויות ואז נעילה
  קצב         — RESET_MAX_PER_HOUR בקשות עצמיות לאותו מספר בשעה

בקשה עצמית אינה מגלה אם המספר רשום. התשובה למשתמשת זהה בשני המקרים, אחרת
אפשר היה למפות מי רשומה במערכת.

deliver() הוא נקודת המסירה היחידה. כרגע הוא רק רושם בלוג, ולשם ייכנס
הצינתוק בתשלום — בלי לגעת בשאר הזרימה.
"""
from datetime import datetime, timedelta
from secrets import choice

from werkzeug.security import check_password_hash, generate_password_hash

from extensions import db
from models import (PasswordReset, RESET_MAX_ATTEMPTS, RESET_MAX_PER_HOUR,
                    RESET_TTL_MINUTES, User, normalize_phone)

CODE_LENGTH = 6


def generate_code() -> str:
    """קוד חד פעמי. ספרות בלבד, כי מקישים אותו גם בטלפון."""
    return choice('123456789') + ''.join(
        choice('0123456789') for _ in range(CODE_LENGTH - 1))


def _log(level, message):
    try:
        from flask import current_app
        getattr(current_app.logger, level)(message)
    except Exception:
        pass


def find_user(phone):
    """משתמשת לפי מספר שלה או של בעלה."""
    phone = normalize_phone(phone)
    if not phone:
        return None
    return (User.query.filter_by(phone=phone).first()
            or User.query.filter_by(phone_husband=phone).first())


def recent_self_requests(user_id):
    since = datetime.utcnow() - timedelta(hours=1)
    return PasswordReset.query.filter(
        PasswordReset.user_id == user_id,
        PasswordReset.source == 'self',
        PasswordReset.created_at >= since).count()


def open_request_for(user_id):
    """הבקשה הפתוחה האחרונה, אם יש."""
    for request in PasswordReset.query.filter_by(user_id=user_id)\
            .order_by(PasswordReset.created_at.desc()).limit(5).all():
        if request.is_open:
            return request
    return None


def create(user, source='self'):
    """
    יוצר בקשת איפוס ומחזיר (הבקשה, הקוד) — או (None, None) אם חרגה מהקצב.

    הקוד מוחזר כאן ולא נשמר בשום מקום. הקורא אחראי למסור אותו, ואחרי זה
    אין דרך לשחזר אותו.
    """
    if source == 'self' and recent_self_requests(user.id) >= RESET_MAX_PER_HOUR:
        _log('warning', f'reset: rate limit for user {user.id}')
        return None, None

    # בקשה חדשה מבטלת בקשות פתוחות קודמות, כדי שלא יהיו שני קודים תקפים
    for previous in PasswordReset.query.filter_by(user_id=user.id,
                                                  used_at=None).all():
        if previous.is_open:
            previous.used_at = datetime.utcnow()

    code = generate_code()
    request = PasswordReset(
        user_id=user.id,
        code_hash=generate_password_hash(code),
        expires_at=datetime.utcnow() + timedelta(minutes=RESET_TTL_MINUTES),
        source=source,
        attempts=0,
    )
    db.session.add(request)
    db.session.commit()
    return request, code


def deliver(user, request, code, via='manual'):
    """
    מוסר את הקוד למשתמשת. **נקודת ההרחבה היחידה.**

    כרגע אין ערוץ מסירה אוטומטי: הפונקציה רק מסמנת ורושמת בלוג, והקוד נמסר
    ידנית על ידי מי שהפיק אותו. כשיתווסף צינתוק או מסרון, הוא נכנס כאן
    בלבד — ושאר הזרימה אינה משתנה.
    """
    request.delivered_at = datetime.utcnow()
    request.delivered_via = via
    db.session.commit()
    _log('info', f'reset: code for user {user.id} marked delivered via {via}')
    return True


def verify(user, code):
    """
    בודק קוד חד פעמי. מחזיר (תקין, סיבה, הבקשה).

    ניסיון שגוי נספר. אחרי RESET_MAX_ATTEMPTS הבקשה ננעלת וצריך לבקש חדשה.
    """
    request = open_request_for(user.id)
    if request is None:
        return False, 'אין בקשת איפוס פעילה. נא לבקש איפוס חדש', None

    if not check_password_hash(request.code_hash, str(code or '').strip()):
        request.attempts = (request.attempts or 0) + 1
        db.session.commit()
        left = RESET_MAX_ATTEMPTS - request.attempts
        if left <= 0:
            return False, 'הקוד שגוי, והבקשה ננעלה. נא לבקש איפוס חדש', request
        return False, f'הקוד שגוי. נותרו {left} ניסיונות', request

    return True, '', request


def consume(request, user, new_pin):
    """קובע קוד אישי חדש וסוגר את הבקשה. הקוד מאומת כבר ב-verify."""
    user.set_pin(new_pin)
    user.pin_is_weak = False
    request.used_at = datetime.utcnow()
    db.session.commit()
    _log('info', f'reset: pin changed for user {user.id}')
