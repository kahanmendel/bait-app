"""
ערים לבחירת מיקום.

המיקום קובע את הנץ והשקיעה, ולכן את העונה — ולכן הוא נבחר כבר בכניסה
הראשונה ולא נשאר על ברירת מחדל. ההבדל בין צפון הארץ לדרומה הוא כמה דקות
בשקיעה, וזה מספיק כדי להפוך עונה בראייה שקרובה לשקיעה.

אזור הזמן של כולן Asia/Jerusalem, ראה logic/zmanim.py.

phone_key הוא ההקשה שמציעים בשלוחה הטלפונית. רשימה ארוכה אי אפשר להקריא,
ולכן בטלפון מוצעות תשע הערים הנפוצות, ו-9 פותח את הרשימה המלאה באתר.
"""

CITIES = [
    # (מפתח, שם, קו רוחב, קו אורך, הקשה בטלפון)
    ('jerusalem',       'ירושלים',        31.7683, 35.2137, '1'),
    ('bnei_brak',       'בני ברק',        32.0807, 34.8338, '2'),
    ('beit_shemesh',    'בית שמש',        31.7497, 34.9887, '3'),
    ('ashdod',          'אשדוד',          31.8014, 34.6435, '4'),
    ('beitar',          'ביתר עילית',     31.6998, 35.1213, '5'),
    ('modiin_illit',    'מודיעין עילית',  31.9319, 35.0417, '6'),
    ('elad',            'אלעד',           32.0520, 34.9510, '7'),
    ('haifa',           'חיפה',           32.7940, 34.9896, '8'),

    # באתר בלבד
    ('tel_aviv',        'תל אביב',        32.0853, 34.7818, None),
    ('petah_tikva',     'פתח תקווה',      32.0878, 34.8878, None),
    ('rehovot',         'רחובות',         31.8928, 34.8113, None),
    ('netanya',         'נתניה',          32.3215, 34.8532, None),
    ('ramat_gan',       'רמת גן',         32.0684, 34.8248, None),
    ('holon',           'חולון',          32.0117, 34.7725, None),
    ('ashkelon',        'אשקלון',         31.6688, 34.5743, None),
    ('beer_sheva',      'באר שבע',        31.2520, 34.7915, None),
    ('tzfat',           'צפת',            32.9646, 35.4960, None),
    ('tveria',          'טבריה',          32.7922, 35.5312, None),
    ('kiryat_gat',      'קרית גת',        31.6100, 34.7642, None),
    ('netivot',         'נתיבות',         31.4200, 34.5900, None),
    ('ofakim',          'אופקים',         31.3140, 34.6200, None),
    ('rechasim',        'רכסים',          32.7400, 35.1000, None),
    ('emanuel',         'עמנואל',         32.1600, 35.1340, None),
    ('kiryat_sefer',    'חשמונאים',       31.9280, 35.0560, None),
    ('tel_tzion',       'תל ציון',        31.9530, 35.2630, None),
    ('rechovot_h',      'חריש',           32.4620, 35.0470, None),
]

BY_KEY = {key: (name, lat, lon) for key, name, lat, lon, _ in CITIES}
BY_NAME = {name: key for key, name, _, _, _ in CITIES}
PHONE_CHOICES = {press: (key, name) for key, name, _, _, press in CITIES
                 if press}

DEFAULT_KEY = 'jerusalem'


def get(key):
    """(שם, קו רוחב, קו אורך) לפי מפתח, או ברירת המחדל אם המפתח לא מוכר."""
    return BY_KEY.get(key) or BY_KEY[DEFAULT_KEY]


def apply_to(user, key) -> bool:
    """
    קובע את המיקום של המשתמשת לפי מפתח עיר. מחזיר True אם הוחל.

    המיקום נשמר כשם ושתי קואורדינטות, ולא כמפתח, כדי שמשתמשת תוכל להזין
    מיקום ידני שאינו ברשימה.
    """
    if key not in BY_KEY:
        return False
    name, lat, lon = BY_KEY[key]
    user.location_name = name
    user.location_lat = lat
    user.location_lon = lon
    user.use_auto_times = True
    return True


def key_for_user(user):
    """המפתח שמתאים למיקום השמור, או None אם הוא ידני."""
    return BY_NAME.get(user.location_name)
