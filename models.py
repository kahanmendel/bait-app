from extensions import db
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime
import secrets

SUPER_ADMIN_PHONE = '0533134298'

# איפוס קוד אישי: תוקף הקוד, כמה ניסיונות לפני נעילה, וכמה בקשות עצמיות
# מותר לאותו מספר בשעה
RESET_TTL_MINUTES = 30
RESET_MAX_ATTEMPTS = 5
RESET_MAX_PER_HOUR = 3

# המנהגים שיורשים מהקהילה ומהקבוצה. שאר ההגדרות — שם, טלפונים, קודים, מיקום,
# זמנים ושעות תזכורת — נשארות אישיות ואינן יורשות.
MINHAG_FIELDS = (
    'minhag_or_zarua',
    'minhag_shmirah_kefulah',
    'minhag_tikou',
    'minhag_haflagah_aruka',
    'minhag_yemei_sfira',
)

# הערך כשאף אחד בשרשרת לא הביע דעה
MINHAG_DEFAULTS = {
    'minhag_or_zarua': False,
    'minhag_shmirah_kefulah': False,
    'minhag_tikou': False,
    'minhag_haflagah_aruka': False,
    'minhag_yemei_sfira': 'ashkenaz',
}

MINHAG_NAMES = {
    'minhag_or_zarua': 'אור זרוע',
    'minhag_shmirah_kefulah': 'שמירה כפולה',
    'minhag_tikou': 'תיקו',
    'minhag_haflagah_aruka': 'הפלגה ארוכה',
    'minhag_yemei_sfira': 'ימי הספירה',
}

SOURCE_NAMES = {
    'user': 'הגדרה אישית',
    'group': 'הקבוצה',
    'community': 'הקהילה',
    'system': 'ברירת מחדל',
}


class MinhagHolder:
    """
    עמודות המנהגים בקהילה ובקבוצה. NULL פירושו שאין דעה, וההגדרה יורדת
    לחוליה הבאה בשרשרת.
    """
    minhag_or_zarua = db.Column(db.Boolean)
    minhag_shmirah_kefulah = db.Column(db.Boolean)
    minhag_tikou = db.Column(db.Boolean)
    minhag_haflagah_aruka = db.Column(db.Boolean)
    minhag_yemei_sfira = db.Column(db.String(10))

    def stated_minhagim(self):
        """רק המנהגים שבהם החוליה הזאת הביעה דעה."""
        return {f: getattr(self, f) for f in MINHAG_FIELDS
                if getattr(self, f) is not None}


class Community(db.Model, MinhagHolder):
    """
    קהילה או עדה — החוליה העליונה בשרשרת ההגדרות.

    settings_mode קובע אם המשתמשת רשאית לשנות מנהג בעצמה:
      'closed' — רק המדריך קובע, והחרגת יחיד נעשית בידיו
      'open'   — הגדרות הקהילה הן ברירת מחדל, והמשתמשת רשאית לחרוג לבד
    """
    __tablename__ = 'communities'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False)
    settings_mode = db.Column(db.String(10), default='closed')
    notes = db.Column(db.Text)
    active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    groups = db.relationship('LeaderGroup', backref='community', lazy=True)

    @property
    def is_open(self):
        return self.settings_mode == 'open'

    @property
    def mode_label(self):
        return 'פתוחה' if self.is_open else 'סגורה'


class LeaderGroup(db.Model, MinhagHolder):
    """
    תת קבוצה בתוך קהילה, באחריות רב או מדריך זוגות.

    השם בבסיס הנתונים אינו groups, כי GROUPS היא מילה שמורה ב-Postgres.
    """
    __tablename__ = 'leader_groups'
    id = db.Column(db.Integer, primary_key=True)
    # קוד ההצטרפות שהמשתמשת מקישה בכניסה הראשונה. ספרות בלבד, כי מקישים
    # אותו על לוח מקשים של טלפון. הייחודיות נאכפת ביצירה ולא במסד, כי
    # עמודה שנוספת לטבלה קיימת אינה יכולה לקבל אילוץ unique בדיעבד.
    join_code = db.Column(db.String(12), index=True)
    community_id = db.Column(db.Integer, db.ForeignKey('communities.id'),
                             nullable=False)
    name = db.Column(db.String(100), nullable=False)
    # סגורה או פתוחה. NULL פירושו ירושה מהקהילה, כמו המנהגים — וכך אפשר
    # קבוצה סגורה וקבוצה פתוחה בתוך אותה קהילה
    settings_mode = db.Column(db.String(10))
    notes = db.Column(db.Text)
    active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    members = db.relationship('User', backref='group', lazy=True,
                              foreign_keys='User.group_id')
    leaders = db.relationship('User', backref='led_group', lazy=True,
                              foreign_keys='User.leads_group_id')

    @property
    def effective_mode(self):
        """סוג הקבוצה בפועל — שלה אם קבעה, ואחרת של הקהילה."""
        if self.settings_mode in ('open', 'closed'):
            return self.settings_mode
        return self.community.settings_mode if self.community else 'closed'

    @property
    def mode_source(self):
        return 'group' if self.settings_mode in ('open', 'closed') else 'community'

    @property
    def is_open(self):
        return self.effective_mode == 'open'

    @property
    def mode_label(self):
        return 'פתוחה' if self.is_open else 'סגורה'


def normalize_phone(raw):
    """מספר טלפון בצורה אחידה — בלי מקפים, רווחים וקידומת בינלאומית."""
    return (raw or '').strip().replace('-', '').replace(' ', '').replace('+972', '0')

class User(UserMixin, db.Model):
    __tablename__ = 'users'
    id = db.Column(db.Integer, primary_key=True)
    phone = db.Column(db.String(20), unique=True, nullable=False)
    phone_husband = db.Column(db.String(20), unique=True, nullable=True)
    pin_hash = db.Column(db.String(256), nullable=False)
    # קוד נפרד לבעל. ריק פירושו שהבעל עדיין משתמש בקוד המשותף
    pin_hash_husband = db.Column(db.String(256))
    name = db.Column(db.String(100))
    # אדמין
    is_approved = db.Column(db.Boolean, default=False)
    is_admin = db.Column(db.Boolean, default=False)
    # נדלק כשהמשתמשת נכנסת עם קוד שנחשב קל. אי אפשר לבדוק קוד שמור כי הוא
    # מוצפן, ולכן הסימון נקבע ברגע הכניסה. הוא אינו חוסם דבר ומשמש לדוח בלבד
    pin_is_weak = db.Column(db.Boolean, default=False)
    # חותמת דחייה. is_approved נשאר השער בכל הכניסות, והשדה הזה רק מבדיל
    # בין חשבון שעדיין לא אושר לבין חשבון שנדחה — שני מצבים שעד כה נראו זהים
    rejected_at = db.Column(db.DateTime)
    # מיקום
    location_name = db.Column(db.String(100), default='ירושלים')
    location_lat = db.Column(db.Float, default=31.7683)
    location_lon = db.Column(db.Float, default=35.2137)
    use_auto_times = db.Column(db.Boolean, default=True)
    custom_hanetz = db.Column(db.String(5))
    custom_shkia = db.Column(db.String(5))
    # שיוך לקבוצה, ובשבילה לקהילה
    group_id = db.Column(db.Integer, db.ForeignKey('leader_groups.id'))
    # הקבוצה שהמשתמש הזה מדריך. ריק פירושו שאינו מדריך
    leads_group_id = db.Column(db.Integer, db.ForeignKey('leader_groups.id'))

    # החרגות אישיות של מנהגים. שמות העמודות בבסיס הנתונים נשארו כשהיו, כדי
    # שלא תידרש מיגרציה, אבל המשמעות השתנתה: NULL פירושו "יורש מהקבוצה".
    # הערך האפקטיבי נקרא דרך התכונות שלמטה, ולכן כל קוד החישוב ההלכתי קורא
    # user.minhag_tikou ומקבל את התוצאה של שרשרת ההורשה בלי לדעת עליה.
    minhag_or_zarua_override = db.Column('minhag_or_zarua', db.Boolean)
    minhag_shmirah_kefulah_override = db.Column('minhag_shmirah_kefulah',
                                                db.Boolean)
    minhag_tikou_override = db.Column('minhag_tikou', db.Boolean)
    minhag_haflagah_aruka_override = db.Column('minhag_haflagah_aruka',
                                               db.Boolean)
    minhag_yemei_sfira_override = db.Column('minhag_yemei_sfira',
                                            db.String(10))
    # הריון
    pregnancy_start_date = db.Column(db.Date)
    pregnancy_due_date = db.Column(db.Date)
    pregnancy_active = db.Column(db.Boolean, default=False)
    pregnancy_vesetot_cancelled_at = db.Column(db.Date)
    # תזכורות
    reminder_hours_before = db.Column(db.Integer, default=12)
    # API
    api_key = db.Column(db.String(64), unique=True,
                        default=lambda: secrets.token_hex(32))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    vesetot = db.relationship('Veeset', backref='user', lazy=True)
    reminders = db.relationship('Reminder', backref='user', lazy=True)

    def set_pin(self, pin):
        self.pin_hash = generate_password_hash(str(pin))

    @property
    def has_pin(self):
        """
        האם נקבע קוד אישי.

        חשבון שנפתח בטלפון נוצר לפני שנבחר קוד, אבל pin_hash מוגדר
        nullable=False בעמודה שכבר קיימת בענן. במקום לשנות את העמודה,
        המצב הזה מסומן בערך סנטינל שאינו גיבוב תקף ולכן אינו יכול
        להתאים לשום קוד.
        """
        return bool(self.pin_hash) and self.pin_hash != PIN_NOT_SET

    def check_pin(self, pin):
        if not self.has_pin:
            return False
        return check_password_hash(self.pin_hash, str(pin))

    @property
    def registration_complete(self):
        """
        האם ההרשמה הסתיימה.

        הסמן הוא הקוד האישי בלבד, ולא השיוך לקבוצה. חשבון שנפתח
        בבקשת הצטרפות טלפונית נוצר בלי קוד, ולכן היעדר קוד מזהה
        בדיוק אותו. משתמש ותיק שאין לו קבוצה הוא מצב לגיטימי —
        שיוך נעשה גם ממסך הניהול — ואסור שייגרר בגללו למסלול הרשמה.
        """
        return self.has_pin

    def set_pin_husband(self, pin):
        """קוד נפרד לבעל. pin ריק מבטל אותו וחוזר לקוד המשותף."""
        self.pin_hash_husband = generate_password_hash(str(pin)) if pin else None

    def is_husband_phone(self, phone):
        husband = normalize_phone(self.phone_husband)
        return bool(husband) and normalize_phone(phone) == husband

    def check_pin_for(self, phone, pin):
        """
        מאמת קוד לפי המספר שממנו התחברו.

        לבעל יש קוד משלו רק אם נקבע לו אחד; כל עוד לא נקבע, שני המספרים
        נכנסים עם הקוד המשותף כדי שמשתמשים קיימים לא יינעלו בחוץ.
        """
        if self.is_husband_phone(phone) and self.pin_hash_husband:
            return check_password_hash(self.pin_hash_husband, str(pin))
        return self.check_pin(pin)

    # ===== הגדרות יורשות =====

    @property
    def community(self):
        return self.group.community if self.group else None

    @property
    def is_leader(self):
        return self.leads_group_id is not None

    def minhag_with_source(self, field, ignore_override=False):
        """
        (הערך האפקטיבי, מאיפה הגיע) — 'user', 'group', 'community' או 'system'.

        ignore_override=True מחזיר את הערך שהיה חל בלי ההחרגה האישית, כדי
        שהממשק יוכל להציג "יורש מהקבוצה" עם הערך שמאחוריו.

        שרשרת ההורשה זהה בקהילה סגורה ובפתוחה. מה שמשתנה ביניהן הוא רק מי
        רשאי לכתוב את ההחרגה האישית, ראה can_edit_minhagim.

        קהילה או קבוצה שאינה active ממשיכה להוריש. active משמש לרשימות
        ולממשק, ולא לביטול שקט של מנהגים שאנשים כבר מסתמכים עליהם.
        """
        own = None if ignore_override else getattr(self, field + '_override')
        if own is not None:
            return own, 'user'

        group = self.group
        if group is not None:
            value = getattr(group, field)
            if value is not None:
                return value, 'group'
            community = group.community
            if community is not None:
                value = getattr(community, field)
                if value is not None:
                    return value, 'community'

        return MINHAG_DEFAULTS[field], 'system'

    def minhag(self, field):
        """הערך האפקטיבי של מנהג יחיד."""
        return self.minhag_with_source(field)[0]

    def inherited_minhag_with_source(self, field):
        """הערך שהיה חל עליה בלי ההחרגה האישית, ומאיפה הוא בא."""
        return self.minhag_with_source(field, ignore_override=True)

    def minhagim(self):
        """כל המנהגים האפקטיביים, שדה -> ערך."""
        return {f: self.minhag(f) for f in MINHAG_FIELDS}

    def minhagim_with_sources(self):
        """כל המנהגים, שדה -> (ערך, מקור)."""
        return {f: self.minhag_with_source(f) for f in MINHAG_FIELDS}

    def has_override(self, field):
        return getattr(self, field + '_override') is not None

    @property
    def override_count(self):
        return sum(1 for f in MINHAG_FIELDS if self.has_override(f))

    @property
    def can_edit_minhagim(self):
        """
        בקבוצה סגורה רק המדריך קובע מנהגים.

        הסוג נקבע בקבוצה, ואם היא לא קבעה אז בקהילה — כך אפשר קבוצה סגורה
        וקבוצה פתוחה באותה קהילה. משתמשת שאינה משויכת לקבוצה שולטת בשלה,
        כדי שחשבון עצמאי לא יינעל בחוץ.
        """
        if self.group is None:
            return True
        return self.group.is_open

    # ===== המנהגים האפקטיביים =====
    # קוד החישוב ההלכתי קורא את השמות האלה ומקבל את תוצאת ההורשה, בלי
    # לדעת עליה דבר. הערך האישי נכתב לעמודות ה-override.

    @property
    def minhag_or_zarua(self):
        return self.minhag('minhag_or_zarua')

    @property
    def minhag_shmirah_kefulah(self):
        return self.minhag('minhag_shmirah_kefulah')

    @property
    def minhag_tikou(self):
        return self.minhag('minhag_tikou')

    @property
    def minhag_haflagah_aruka(self):
        return self.minhag('minhag_haflagah_aruka')

    @property
    def minhag_yemei_sfira(self):
        return self.minhag('minhag_yemei_sfira')

    @property
    def status(self):
        """'approved' מחובר, 'pending' ממתין לאישור, 'rejected' נדחה."""
        if self.is_approved:
            return 'approved'
        return 'rejected' if self.rejected_at else 'pending'

    @property
    def status_label(self):
        return {'approved': 'מחובר', 'pending': 'ממתין לאישור',
                'rejected': 'נדחה'}[self.status]

    @property
    def yemei_sfira_days(self):
        return 4 if self.minhag_yemei_sfira == 'beit_yosef' else 5

    @property
    def pregnancy_vesetot_active(self):
        if not self.pregnancy_active or not self.pregnancy_start_date:
            return False
        from datetime import date
        return (date.today() - self.pregnancy_start_date).days < 90


class Veeset(db.Model):
    __tablename__ = 'vesetot'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    gregorian_date = db.Column(db.Date, nullable=False)
    time_of_sighting = db.Column(db.String(5), nullable=False)
    onah = db.Column(db.String(10), nullable=False)
    # נגזר מהעוגן ואינו נקרא מהעמודה. העמודה נשארת כדי שלא תידרש מיגרציה
    hebrew_date_str_stored = db.Column('hebrew_date_str', db.String(50))
    duration_days = db.Column(db.Integer, default=1)
    # True כשהעונה נקבעה בלי זמני הנץ ושקיעה אמינים, ולכן דורשת אימות ידני
    onah_needs_review = db.Column(db.Boolean, default=False)
    notes = db.Column(db.Text)
    hefsek_date = db.Column(db.Date)
    hefsek_time = db.Column(db.String(5))
    # שבעה נקיים ויום הטבילה אינם נתונים אלא **נגזרים** מיום ההפסק, ולכן
    # הם מחושבים מחדש בכל קריאה ואינם נשמרים. העמודות נשארות בבסיס הנתונים
    # כדי שלא תידרש מיגרציה, והערכים הישנים שבהן אינם נקראים יותר — כך ערך
    # נגזר אינו יכול להתיישן מול שינוי בחישוב.
    shiva_nekiim_start_stored = db.Column('shiva_nekiim_start', db.Date)
    tvila_date_stored = db.Column('tvila_date', db.Date)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    @property
    def hebrew_anchor(self):
        """
        התאריך הלועזי שהתאריך העברי שלו הוא התאריך העברי של הראייה.

        ראייה אחרי השקיעה שייכת ליום העברי הבא, ולכן כל חשבון בימים עבריים
        — יום החודש, זיהוי וסת קבועה, ספירת הימים עד ההפסק — יוצא מכאן ולא
        מ-gregorian_date. ראה logic/onah.hebrew_anchor_date.
        """
        from logic.onah import hebrew_anchor_date
        return hebrew_anchor_date(self.time_of_sighting, self.gregorian_date,
                                  self.user)

    @property
    def hebrew_date_str(self):
        """התאריך העברי ההלכתי של הראייה, כמחרוזת."""
        from logic.calculations import hdate_str
        return hdate_str(self.hebrew_anchor)

    @property
    def hebrew_date(self):
        """התאריך העברי ההלכתי של הראייה, כאובייקט."""
        from hdate import HebrewDate
        return HebrewDate.from_gdate(self.hebrew_anchor)

    @property
    def shifted_to_next_day(self):
        """האם הראייה נרשמה אחרי השקיעה ולכן הוזזה ליום העברי הבא."""
        return self.hebrew_anchor != self.gregorian_date

    def _tvila(self):
        """החישוב הנגזר מיום ההפסק, או None אם לא נרשם הפסק."""
        if not self.hefsek_date:
            return None
        from logic.tvila import calc_tvila
        return calc_tvila(self.hefsek_date)

    @property
    def shiva_nekiim_start(self):
        """הלילה הראשון של שבעה נקיים — נגזר מיום ההפסק."""
        info = self._tvila()
        return info['shiva_start'] if info else None

    @property
    def shiva_nekiim_end(self):
        """היום השביעי הנקי."""
        info = self._tvila()
        return info['shiva_end'] if info else None

    @property
    def tvila_date(self):
        """היום הלועזי שבערבו טובלים — נגזר מיום ההפסק."""
        info = self._tvila()
        return info['tvila_date'] if info else None

    @property
    def tvila_hebrew(self):
        """היום העברי שמתחיל בערב הטבילה."""
        info = self._tvila()
        return info['tvila_hebrew'] if info else None


class VesetKavua(db.Model):
    __tablename__ = 'vesetot_kvuot'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    type = db.Column(db.String(20), nullable=False)
    hebrew_day_of_month = db.Column(db.Integer)
    haflagah_days = db.Column(db.Integer)
    onah = db.Column(db.String(10))
    active = db.Column(db.Boolean, default=True)
    established_at = db.Column(db.DateTime, default=datetime.utcnow)


JOIN_CODE_LENGTH = 3


PIN_NOT_SET = '!'


class AppSetting(db.Model):
    """
    הגדרות מערכת כזוגות מפתח וערך.

    נחוץ למצבים שאינם שייכים למשתמש אחד — כרגע אישור אוטומטי זמני.
    בבסיס הנתונים ולא בזיכרון, כי ב-Cloud Run יש כמה מכונות והן
    מתחלפות, ומצב שיושב בזיכרון היה נראה שונה בכל שיחה.
    """
    __tablename__ = 'app_settings'
    key = db.Column(db.String(60), primary_key=True)
    value = db.Column(db.String(200))
    updated_at = db.Column(db.DateTime, default=datetime.utcnow,
                           onupdate=datetime.utcnow)


def generate_join_code(length=JOIN_CODE_LENGTH):
    """
    קוד הצטרפות חדש שאינו בשימוש.

    ספרות בלבד, ולא מתחיל באפס כדי שלא ייבלע בהקראה או בהקלדה. הקוד לבדו
    אינו מאשר חשבון — הוא רק משייך לקבוצה, והאישור נשאר שלב נפרד, ולכן
    קוד קצר אינו פותח את המערכת אלא לכל היותר את השיוך.

    בשלוש ספרות יש 900 אפשרויות בלבד, ולכן הגרלה עיוורת מתחילה להתנגש
    כשיש הרבה קבוצות. אחרי כמה ניסיונות עוברים לסריקה, כדי שהפונקציה לא
    תיכשל סתם כשעדיין נשאר קוד פנוי.
    """
    from secrets import choice

    taken = {g.join_code for g in
             LeaderGroup.query.with_entities(LeaderGroup.join_code).all()}
    low, high = 10 ** (length - 1), 10 ** length - 1

    for _ in range(50):
        code = choice('123456789') + ''.join(
            choice('0123456789') for _ in range(length - 1))
        if code not in taken:
            return code

    for number in range(low, high + 1):
        code = str(number)
        if code not in taken:
            return code
    raise RuntimeError('לא נמצא קוד הצטרפות פנוי')


class Reminder(db.Model):
    __tablename__ = 'reminders'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    veeset_id = db.Column(db.Integer, db.ForeignKey('vesetot.id'), nullable=True)
    type = db.Column(db.String(20))
    title = db.Column(db.String(200))
    message = db.Column(db.Text)
    gregorian_date = db.Column(db.Date)
    time_of_day = db.Column(db.String(5), default='08:00')
    recurrence = db.Column(db.String(20), default='once')
    active = db.Column(db.Boolean, default=True)
    sent = db.Column(db.Boolean, default=False)
    sent_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class AlertLog(db.Model):
    """
    רשומת התראה שנשלחה, לצורך מיגון מפני הצפה.

    ההתראות נשלחות מתוך בקשה חיה, ותקלה חוזרת הייתה מייצרת מייל על כל
    ראייה ועל כל טעינת לוח. הטבלה נשמרת בבסיס הנתונים ולא בזיכרון התהליך,
    כי ב-Cloud Run יש כמה מכונות והן מתחלפות.
    """
    __tablename__ = 'alert_log'
    id = db.Column(db.Integer, primary_key=True)
    # מזהה סוג התקלה. התראות באותו מזהה מאוחדות לחלון זמן אחד
    key = db.Column(db.String(120), nullable=False, index=True)
    subject = db.Column(db.String(300))
    sent_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    delivered = db.Column(db.Boolean, default=False)


class GroupMessage(db.Model):
    """
    הודעה שהמדריך משאיר לקבוצה או למשתמשת אחת.

    שני סוגים: הודעה מוקלטת, שנרשמת בשלוחה ומושמעת כקובץ, והודעת טקסט
    שנכתבת באתר ומוקראת ב-TTS. השנייה עובדת בלי שום ערוץ חיצוני, והיא
    הדרך לשלוח הודעה היום.

    המסירה כאן היא **פסיבית**: ההודעה נשמעת למשתמשת בשיחה הבאה שלה, ולכן
    אינה עולה דבר. delivered_at שמור למסירה יזומה — צינתוק או קמפיין —
    שתיכנס ב-logic/messages.deliver בלי לגעת בשאר הזרימה.
    """
    __tablename__ = 'group_messages'
    id = db.Column(db.Integer, primary_key=True)
    group_id = db.Column(db.Integer, db.ForeignKey('leader_groups.id'),
                         nullable=False, index=True)
    created_by_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    # 'group' לכל הקבוצה, או 'user' למשתמשת אחת
    target = db.Column(db.String(10), default='group')
    target_user_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    # 'text' נכתבת באתר ומוקראת ב-TTS, 'recording' מוקלטת בשלוחה
    kind = db.Column(db.String(10), default='text')
    body = db.Column(db.Text)
    recording_path = db.Column(db.String(200))
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    active = db.Column(db.Boolean, default=True)
    # למסירה יזומה בעתיד
    delivered_at = db.Column(db.DateTime)
    delivered_via = db.Column(db.String(20))

    group = db.relationship('LeaderGroup', foreign_keys=[group_id])
    created_by = db.relationship('User', foreign_keys=[created_by_id])
    target_user = db.relationship('User', foreign_keys=[target_user_id])

    @property
    def target_label(self):
        if self.target == 'user' and self.target_user:
            return self.target_user.name or self.target_user.phone
        return 'כל הקבוצה'


class MessageRead(db.Model):
    """מי כבר שמעה הודעה. שומר שהיא תושמע פעם אחת, ומראה למדריך מי שמעה."""
    __tablename__ = 'message_reads'
    id = db.Column(db.Integer, primary_key=True)
    message_id = db.Column(db.Integer, db.ForeignKey('group_messages.id'),
                           nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'),
                        nullable=False, index=True)
    heard_at = db.Column(db.DateTime, default=datetime.utcnow)


class PasswordReset(db.Model):
    """
    בקשת איפוס קוד אישי.

    הקוד עצמו **אינו נשמר** — רק גיבוב שלו, כמו הקוד האישי. מי שמפיק את
    הקוד רואה אותו פעם אחת בלבד. כך גם מי שיש לו גישה לבסיס הנתונים אינו
    יכול להשתלט על חשבון.

    לבקשה יש תפוגה, מגבלת ניסיונות, וסימון שימוש — בקשה שנוצלה אינה חוזרת
    לעבוד. delivered_at נקבע כשהקוד נמסר בפועל, ושם ייכנס הצינתוק.
    """
    __tablename__ = 'password_resets'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False,
                        index=True)
    code_hash = db.Column(db.String(256), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    expires_at = db.Column(db.DateTime, nullable=False)
    used_at = db.Column(db.DateTime)
    attempts = db.Column(db.Integer, default=0)
    # מי יצר אותה: 'self' בקשה עצמית, 'admin' או 'leader' הפקה ידנית
    source = db.Column(db.String(10), default='self')
    # מתי ואיך הקוד נמסר. ריק פירושו שעדיין לא נמסר
    delivered_at = db.Column(db.DateTime)
    delivered_via = db.Column(db.String(20))

    @property
    def is_open(self):
        """בקשה פתוחה — לא נוצלה, לא פגה, ולא מיצתה ניסיונות."""
        return (self.used_at is None
                and self.expires_at > datetime.utcnow()
                and (self.attempts or 0) < RESET_MAX_ATTEMPTS)

    @property
    def state(self):
        if self.used_at:
            return 'used'
        if (self.attempts or 0) >= RESET_MAX_ATTEMPTS:
            return 'locked'
        if self.expires_at <= datetime.utcnow():
            return 'expired'
        return 'open'

    @property
    def state_label(self):
        return {'used': 'נוצלה', 'locked': 'ננעלה אחרי ניסיונות שגויים',
                'expired': 'פגה', 'open': 'פתוחה'}[self.state]


class PhoneSession(db.Model):
    __tablename__ = 'phone_sessions'
    id = db.Column(db.Integer, primary_key=True)
    token = db.Column(db.String(64), unique=True,
                      default=lambda: secrets.token_hex(32))
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    phone = db.Column(db.String(20))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    expires_at = db.Column(db.DateTime)
    active = db.Column(db.Boolean, default=True)
