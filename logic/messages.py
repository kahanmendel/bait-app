"""
הודעות ממדריך לקבוצה או למשתמשת אחת.

**המסירה פסיבית ואינה עולה דבר**: ההודעה נשמעת למשתמשת בשיחה הבאה שלה
לשלוחה, ואז מסומנת כנשמעה ואינה חוזרת. כך אפשר להודיע בלי שום ערוץ חיצוני.

deliver() היא נקודת המסירה היזומה — צינתוק או קמפיין — והיא היחידה שתצטרך
להשתנות כשיתווסף ערוץ בתשלום.

שני סוגים:
    text       נכתבת באתר ומוקראת ב-TTS. עובדת היום
    recording  מוקלטת בשלוחה ומושמעת כקובץ. ראה הערה ב-record_path
"""
import os
import re
from datetime import datetime

from extensions import db
from models import GroupMessage, MessageRead, User

# תיקיית ההקלטות במערכת הקבצים של ימות. השלוחה נתונה בהגדרות, ולכן הנתיב
# ניתן להחלפה בלי נגיעה בקוד
MESSAGES_PATH = os.getenv('YEMOT_MESSAGES_PATH', 'ivr2:/2/messages')

# תווים שאסורים בשם קובץ
_SAFE = re.compile(r'[^A-Za-z0-9_]')


def record_path():
    """התיקייה שבה נשמרות ההקלטות."""
    return MESSAGES_PATH


def record_name(group_id, call_id):
    """
    שם קובץ יציב לשיחה אחת.

    נגזר ממזהה השיחה, ולכן אותה שיחה שחוזרת אל אותו שלב לא יוצרת קובץ שני.
    """
    token = _SAFE.sub('', str(call_id or ''))[-16:] or 'x'
    return f'g{group_id}_{token}'


def create(group, author, *, target='group', target_user=None, kind='text',
           body=None, recording_path=None):
    """יוצר הודעה ומחזיר אותה."""
    message = GroupMessage(
        group_id=group.id,
        created_by_id=author.id if author else None,
        target='user' if target_user is not None else target,
        target_user_id=target_user.id if target_user is not None else None,
        kind=kind,
        body=(body or '').strip() or None,
        recording_path=recording_path,
    )
    db.session.add(message)
    db.session.commit()
    return message


def unheard_for(user):
    """
    ההודעות שהמשתמשת עוד לא שמעה, הישנה קודם.

    מי שאינה משויכת לקבוצה אינה מקבלת הודעות.
    """
    if user is None or user.group_id is None:
        return []

    heard = db.session.query(MessageRead.message_id)\
                      .filter(MessageRead.user_id == user.id)
    return GroupMessage.query\
        .filter(GroupMessage.group_id == user.group_id,
                GroupMessage.active.is_(True),
                GroupMessage.id.notin_(heard),
                db.or_(GroupMessage.target == 'group',
                       GroupMessage.target_user_id == user.id))\
        .order_by(GroupMessage.created_at).all()


def mark_heard(user, messages):
    """מסמן שההודעות נשמעו. בטוח לחזרה."""
    if not messages:
        return 0
    existing = {row.message_id for row in MessageRead.query.filter(
        MessageRead.user_id == user.id,
        MessageRead.message_id.in_([m.id for m in messages])).all()}
    added = 0
    for message in messages:
        if message.id in existing:
            continue
        db.session.add(MessageRead(message_id=message.id, user_id=user.id))
        added += 1
    if added:
        db.session.commit()
    return added


def heard_count(message):
    return MessageRead.query.filter_by(message_id=message.id).count()


def audience_count(message):
    """כמה אמורות לשמוע אותה."""
    if message.target == 'user':
        return 1
    return User.query.filter_by(group_id=message.group_id).count()


def recent_for_group(group, limit=20):
    return GroupMessage.query.filter_by(group_id=group.id)\
        .order_by(GroupMessage.created_at.desc()).limit(limit).all()


def deliver(message, via='passive'):
    """
    מסירה יזומה. **נקודת ההרחבה היחידה.**

    כרגע אין ערוץ יוצא: ההודעה ממתינה ונשמעת בשיחה הבאה. כשיתווסף צינתוק
    או קמפיין, הוא נכנס כאן בלבד.
    """
    message.delivered_at = datetime.utcnow()
    message.delivered_via = via
    db.session.commit()
    return True
