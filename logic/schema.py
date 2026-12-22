"""
השלמת עמודות שנוספו למודל אחרי שהטבלאות כבר נוצרו.

db.create_all() יוצר טבלאות חסרות בלבד ואינו נוגע בטבלה קיימת, ולכן עמודה
חדשה לא מגיעה לבסיס הנתונים שבענן. אין כאן Alembic, אז ההשלמה נעשית בעליית
השרת. הפעולה בטוחה לחזרה — עמודה שכבר קיימת מדולגת.
"""
from sqlalchemy import inspect, text

# טבלה -> עמודה -> טיפוס. טיפוסים ניטרליים שמובנים גם ב-Postgres וגם ב-SQLite.
ADDED_COLUMNS = {
    'users': {
        'pin_hash_husband': 'VARCHAR(256)',
        # ריק ברשומות קיימות, ולכן הן נקראות כממתינות ולא כנדחות
        'rejected_at': 'TIMESTAMP',
        # שיוך לקבוצה, והקבוצה שהמשתמש מדריך. ריק בשתיהן ברשומות קיימות
        'group_id': 'INTEGER',
        'pin_is_weak': 'BOOLEAN',
        'leads_group_id': 'INTEGER',
    },
    'leader_groups': {
        # ריק פירושו ירושה מהקהילה
        'settings_mode': 'VARCHAR(10)',
        # ריק בקבוצות שנוצרו לפני הקוד, ו-ensure_join_codes ממלא אותן
        'join_code': 'VARCHAR(12)',
    },
    'vesetot': {
        # רשומות קיימות מקבלות NULL, והקוד מתייחס אליו כאל False
        'onah_needs_review': 'BOOLEAN',
    },
}


def ensure_join_codes(db):
    """
    משלים קוד הצטרפות לקבוצות שנוצרו לפניו. מחזיר כמה נוספו.

    רץ בעליית השרת אחרי ensure_schema. בטוח לחזרה — קבוצה שכבר יש לה קוד
    מדולגת.
    """
    from models import LeaderGroup, generate_join_code

    added = 0
    for group in LeaderGroup.query.filter(
            (LeaderGroup.join_code.is_(None)) | (LeaderGroup.join_code == '')).all():
        group.join_code = generate_join_code()
        added += 1
    if added:
        db.session.commit()
    return added


def shorten_join_codes(db, length=None):
    """
    מקצר קודי הצטרפות ארוכים לאורך הנוכחי. מחזיר כמה הוחלפו.

    רץ בעליית השרת. בטוח לחזרה — קוד שכבר באורך הנכון מדולג, ולכן
    אחרי הריצה הראשונה זו פעולה ריקה. הקודים הישנים מפסיקים לעבוד,
    וזה מכוון: שני אורכים במקביל היו מחייבים את השלוחה לקבל גם 3 וגם
    6 ספרות, ואז 3 ספרות לעולם לא היו נקראות בלי סולמית.
    """
    from models import LeaderGroup, generate_join_code, JOIN_CODE_LENGTH

    target = length or JOIN_CODE_LENGTH
    changed = 0
    for group in LeaderGroup.query.all():
        code = (group.join_code or '').strip()
        if len(code) == target and code.isdigit():
            continue
        group.join_code = generate_join_code(target)
        changed += 1
    if changed:
        db.session.commit()
    return changed


def ensure_schema(db):
    """מוסיף את העמודות החסרות ומחזיר את רשימת מה שנוסף בפועל."""
    inspector = inspect(db.engine)
    existing_tables = set(inspector.get_table_names())
    added = []

    for table, columns in ADDED_COLUMNS.items():
        # טבלה שנוצרה זה עתה כבר כוללת את כל העמודות של המודל
        if table not in existing_tables:
            continue

        present = {column['name'] for column in inspector.get_columns(table)}
        for name, column_type in columns.items():
            if name in present:
                continue
            db.session.execute(
                text(f'ALTER TABLE {table} ADD COLUMN {name} {column_type}'))
            db.session.commit()
            added.append(f'{table}.{name}')

    return added
