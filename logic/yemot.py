"""
עוזרי פרוטוקול לשלוחת API של ימות המשיח (ymgateway).

ימות קוראת ל-URL שלנו ב-GET (או POST, לפי ההגדרה בשלוחה) ומצרפת:
    ApiCallId    מזהה ייחודי לשיחה
    ApiPhone     מספר המתקשר
    ApiDID       המספר אליו התקשרו
    ApiExtension נתיב השלוחה הנוכחית (למשל "2/1")
    ApiEnterID   מזהה הכניסה לשלוחה
    ApiTime      חותמת זמן
    hangup=yes   נשלח כשהמתקשר ניתק
בנוסף ימות מחזירה בכל בקשה את כל הערכים שכבר נקראו בשיחה (לפי שם המשתנה
שנתנו ב-read), וכך אפשר לנהל תפריט רב-שלבי בלי לשמור מצב בשרת.

התשובה שלנו היא טקסט גולמי (text/plain, UTF-8). פקודות מחוברות ב-'&':
    read=<הודעות>=<אפשרויות>   השמעת הודעה וקריאת קלט למשתנה
    id_list_message=<הודעות>   השמעת הודעה בלבד
    go_to_folder=<יעד>         מעבר לשלוחה, או 'hangup' לניתוק

<הודעות> הוא רצף פריטים מופרדים בנקודה, כל פריט עם קידומת סוג:
    t-  טקסט להקראה (TTS)   d-  ספרות אחת אחת   n-  מספר
    f-  קובץ מוקלט          date-/dateH-  תאריך לועזי/עברי
"""
import re

# תווים שימות אוסרת בתוך טקסט TTS. הנקודה משמשת כמפריד בין הודעות,
# הקו התחתי והאמפרסנד הם מפרידים בפרוטוקול עצמו.
_INVALID_TTS_CHARS = re.compile(r'[.\-"\'&|–—]')


def clean(text) -> str:
    """מנקה תווים שימות לא מקבלת בטקסט להקראה."""
    return _INVALID_TTS_CHARS.sub(' ', str(text)).strip()


# ===== בוני הודעות =====

def t(text) -> str:
    """טקסט להקראה ב-TTS."""
    return 't-' + clean(text)


def d(digits) -> str:
    """הקראת ספרה אחר ספרה (מספר טלפון, קוד)."""
    return 'd-' + str(digits)


def n(number) -> str:
    """הקראה כמספר שלם (חמישים ושבע)."""
    return 'n-' + str(number)


def f(path) -> str:
    """השמעת קובץ מוקלט מהמערכת."""
    return 'f-' + str(path)


def g_date(value) -> str:
    """תאריך לועזי מ-datetime.date."""
    return 'date-' + value.strftime('%d/%m/%Y')


def h_date(value) -> str:
    """התאריך העברי המקביל לתאריך לועזי מ-datetime.date."""
    return 'dateH-' + value.strftime('%d/%m/%Y')


def msgs(*parts) -> str:
    """מחבר פריטי הודעה לרצף אחד."""
    return '.'.join(p for p in parts if p)


# ===== בוני פקודות =====

def read(messages, val_name, max_digits=None, min_digits=1, sec_wait=7,
         re_enter=False, digits_allowed=None, attempts=None,
         typing_playback='No', block_asterisk=False, block_zero=False,
         allow_empty=False, empty_val=None) -> str:
    """
    השמעת הודעה וקריאת הקשות לתוך משתנה בשם val_name.

    הערך יחזור אלינו בבקשה הבאה כפרמטר בשם val_name, וימשיך לחזור בכל
    שאר בקשות השיחה.

    השם re_enter_if_exists מטעה, והפירוש הפוך ממה שהוא נשמע: ברירת המחדל
    re_enter=False ('no') היא שימות תשאל את המשתנה מחדש גם אם כבר נאסף לו
    ערך, ואילו re_enter=True ('yes') אומר לה להשתמש בערך הקודם ולהחזיר אותו
    מיד בלי להמתין להקשה. לכן אסור לשלוח True בתפריט חוזר: הבחירה הישנה
    חוזרת מיד, נכנסת שוב לאותו ענף ויוצרת לולאה במהירות מכונה.

    סדר האפשרויות קבוע על ידי ימות ואסור לשנותו.
    """
    if digits_allowed is not None:
        digits_allowed = '.'.join(str(x) for x in digits_allowed)

    options = [
        val_name,
        'yes' if re_enter else 'no',
        '' if max_digits is None else str(max_digits),
        str(min_digits),
        str(sec_wait),
        typing_playback,
        'yes' if block_asterisk else 'no',
        'yes' if block_zero else 'no',
        '',                                     # replace_char
        digits_allowed or '',
        '' if attempts is None else str(attempts),
        'Ok' if allow_empty else '',
        '' if empty_val is None else str(empty_val),
        '',                                     # block_change_keyboard
    ]
    return 'read={}={}'.format(messages, ','.join(options))


def record(messages, val_name, path, file_name, min_length=None,
           max_length=None, no_confirm_menu=False, save_on_hangup=False,
           append=False, re_enter=False) -> str:
    """
    השמעת הודעה והקלטה לקובץ.

    סדר האפשרויות שונה מזה של הקשות, והוא קבוע על ידי ימות:
        val_name, קריאה חוזרת, record, נתיב, שם קובץ, בלי תפריט אישור,
        שמירה בניתוק, הוספה לקובץ קיים, אורך מינימלי, אורך מקסימלי

    path הוא תיקייה במערכת הקבצים של ימות, למשל ivr2:/2/messages.
    """
    options = [
        val_name,
        'yes' if re_enter else 'no',
        'record',
        str(path),
        str(file_name),
        'no' if no_confirm_menu else '',
        'yes' if save_on_hangup else '',
        'yes' if append else '',
        '' if min_length is None else str(min_length),
        '' if max_length is None else str(max_length),
    ]
    return 'read={}={}'.format(messages, ','.join(options))


def stt(messages, val_name, lang='', block_typing=False, max_digits=None,
        max_length=None, quiet_max=None, records_engine=False,
        re_enter=False) -> str:
    """
    השמעת הודעה וקבלת טקסט בזיהוי דיבור.

    סדר האפשרויות קבוע על ידי ימות, והשדה השלישי הוא voice ולא stt:
        val_name, קריאה חוזרת, voice, שפה, חסימת הקשה, מקסימום ספרות,
        שקט מרבי, אורך מרבי, מנוע הקלטות

    שתי מלכודות בפורמט:
    - חסימת הקשה נשלחת כ-no, כלומר הערך 'no' פירושו *אסור* להקיש. ריק
      פירושו שהמשתמשת יכולה גם לדבר וגם להקיש.
    - שקט מרבי ואורך מרבי תקפים רק עם מנוע ההקלטות, ולכן הם נחסמים כאן
      ולא נשלחים בשקט לימות שתתעלם מהם.

    שפה ריקה פירושה ברירת המחדל של השלוחה, שהיא עברית.
    """
    if not records_engine and (quiet_max is not None or max_length is not None):
        raise ValueError('שקט מרבי ואורך מרבי דורשים את מנוע ההקלטות')

    options = [
        val_name,
        'yes' if re_enter else 'no',
        'voice',
        lang or '',
        'no' if block_typing else '',
        '' if max_digits is None else str(max_digits),
        '' if quiet_max is None else str(quiet_max),
        '' if max_length is None else str(max_length),
        'record' if records_engine else '',
    ]
    return 'read={}={}'.format(messages, ','.join(options))


def say(messages) -> str:
    """השמעת הודעה בלי לקרוא קלט."""
    return 'id_list_message=' + messages


def go_to(folder) -> str:
    """מעבר לשלוחה אחרת. נתיב מוחלט מהשורש, למשל '/2/1'."""
    return 'go_to_folder=' + folder


def hangup() -> str:
    """ניתוק השיחה."""
    return 'go_to_folder=hangup'


def combine(*commands) -> str:
    """מחבר כמה פקודות לתשובה אחת."""
    return '&'.join(c for c in commands if c)
