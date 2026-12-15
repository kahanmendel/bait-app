"""
בדיקת חוזק של קוד אישי.

הקוד הזה מגן על מידע אינטימי, ונשמר בטלפון שבו מקישים אותו בקול רם לפעמים.
לכן הוא חייב להיות לפחות ארבע ספרות, ולא להיות אחד מאלה שמנחשים ראשונים.

הכלל חל על **קוד חדש בלבד** — הרשמה או שינוי קוד. משתמשת שכבר נכנסת עם קוד
קל אינה ננעלת בחוץ, והיא מופיעה בדוח למנהל כדי שאפשר יהיה לפנות אליה.
"""
import re

MIN_LENGTH = 4
MAX_LENGTH = 8

# קודים שמנוסים ראשונים בכל ניסיון ניחוש
BLOCKLIST = {
    '0000', '1111', '2222', '3333', '4444', '5555', '6666', '7777', '8888',
    '9999', '1234', '4321', '0123', '3210', '1212', '2121', '1122', '2211',
    '1313', '2580', '0852', '1004', '2468', '1357', '0007', '6969', '1230',
    '12345', '54321', '123456', '654321', '111111', '000000', '123123',
    '112233', '121212', '1234567', '12345678', '11111111', '00000000',
}


def _is_run(digits: str) -> bool:
    """רצף עולה או יורד, כמו 1234 או 8765."""
    if len(digits) < 3:
        return False
    deltas = {int(digits[i + 1]) - int(digits[i]) for i in range(len(digits) - 1)}
    return deltas in ({1}, {-1})


def _is_repeated_pattern(digits: str) -> bool:
    """חזרה על אותה ספרה, או על אותו צמד, כמו 1111 או 131313."""
    if len(set(digits)) == 1:
        return True
    for size in (2, 3):
        if len(digits) >= size * 2 and len(digits) % size == 0:
            chunk = digits[:size]
            if digits == chunk * (len(digits) // size):
                return True
    return False


def validate_pin(pin, phone=None):
    """
    בודק קוד חדש. מחזיר (תקין, סיבה) — הסיבה היא טקסט להצגה או להקראה.
    """
    pin = (str(pin) if pin is not None else '').strip()

    if not pin:
        return False, 'לא הוקש קוד'
    if not re.fullmatch(r'\d+', pin):
        return False, 'הקוד יכול להכיל ספרות בלבד'
    if len(pin) < MIN_LENGTH:
        return False, f'הקוד חייב להיות לפחות {MIN_LENGTH} ספרות'
    if len(pin) > MAX_LENGTH:
        return False, f'הקוד יכול להיות עד {MAX_LENGTH} ספרות'

    if pin in BLOCKLIST:
        return False, 'הקוד הזה נפוץ מדי. נא לבחור קוד אחר'
    if _is_repeated_pattern(pin):
        return False, 'קוד שכולו אותה ספרה או חזרה על אותו צמד אינו בטוח'
    if _is_run(pin):
        return False, 'קוד של ספרות עוקבות אינו בטוח'

    if phone:
        tail = re.sub(r'\D', '', str(phone))[-len(pin):]
        if tail and pin == tail:
            return False, 'הקוד אינו יכול להיות סוף מספר הטלפון'

    return True, ''


def note_strength(user, pin, phone=None) -> bool:
    """
    מסמן חשבון שנכנס עם קוד קל. מחזיר True אם הסימון השתנה וצריך commit.

    זו הדרך היחידה לדעת: הקוד השמור מוצפן ואי אפשר לבדוק אותו, ולכן
    הבדיקה נעשית ברגע שהוא עובר במפורש. הסימון אינו חוסם כניסה.
    """
    weak = is_weak(pin) if phone is None else not validate_pin(pin, phone)[0]
    if bool(user.pin_is_weak) != weak:
        user.pin_is_weak = weak
        return True
    return False


def is_weak(pin) -> bool:
    """
    האם קוד **קיים** נחשב קל. משמש לדוח בלבד ואינו חוסם כניסה.

    אי אפשר לבדוק קוד שמור, כי הוא מוצפן. הפונקציה מיועדת לבדיקת קוד שהוקש
    עכשיו, למשל בעת כניסה.
    """
    return not validate_pin(pin)[0]
