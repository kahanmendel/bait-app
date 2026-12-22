# -*- coding: utf-8 -*-
"""שומר ניסוח לאתר: אין פנייה בגוף שני ואין ציווי ממוגדר.

המערכת משרתת אישה, בעל ומדריך או מדריכה, ולכן כל טקסט שמוצג
מנוסח בגוף שלישי או בצורה סתמית. הטסט מוציא את הטקסט הגלוי
מהתבניות ואת מחרוזות ה-flash מהראוטים, ונכשל על כל פנייה בגוף שני.

הקבלה לטסט המקביל בסוף test_yemot.py, ששומר על הקראות השלוחה.
"""
import io
import os
import re
import glob

HERE = os.path.dirname(os.path.abspath(__file__))

# פניות בגוף שני: נוכח ונוכחת
SECOND_PERSON = [
    'הקישי', 'הקש ', 'הקלד', 'הזן ', 'הזיני', 'לחץ', 'לחצי', 'בחרי',
    'בחר ', 'שלחי', 'שלח ', 'שמור', 'מחק ', 'אשר ', 'חסום', 'הוסף',
    'הסר ', 'נקה', 'הפק ', 'עדכן', 'בטל ', 'חפש', 'צור ', 'סמני',
    'המתיני', 'הקליטי', 'עדכני', 'נסה', 'נסי ', 'שימי', 'שים לב',
    'שלך', 'שלכם', 'אליך', 'אותך', 'עליך', 'בשבילך', 'עצמך',
    'יש לך', 'אין לך', 'אינך', 'תוכלי', 'תוכל ', 'קיבלת', 'נרשמת',
    'התקשרת', 'שקיבלת', 'שבחרת', 'אם את ', 'שאת ', 'אתה ', 'את נ',
]

# ביטויים שנראים כמו פנייה אך אינם: שם עצם שמתחיל באותן אותיות,
# או צירוף קבוע כמו "לחצי שעה"
ALLOWED = [
    'לחצי שעה',
    'מנהגי', 'מנהגים',
    'החשבון חסום',   # שם תואר, לא ציווי
]

def visible_template_text():
    """מחזיר (קובץ, שורה, טקסט) לכל טקסט גלוי בתבניות."""
    out = []
    for path in sorted(glob.glob(os.path.join(HERE, 'templates', '*.html'))):
        name = os.path.join('templates', os.path.basename(path))
        src = io.open(path, encoding='utf-8').read()
        for lineno, line in enumerate(src.split('\n'), 1):
            if not re.search(r'[\u0590-\u05FF]', line):
                continue
            if line.strip().startswith('{#'):
                continue
            # טקסט בין תגיות, וגם placeholder ו-title ו-value
            chunks = re.findall(r'>([^<>]*[\u0590-\u05FF][^<>]*)<', line)
            chunks += re.findall(
                r'(?:placeholder|title|value|alt)="([^"]*[\u0590-\u05FF][^"]*)"',
                line)
            # שורת טקסט חופשי בתוך פסקה, בלי תגיות כלל
            if not chunks and '<' not in line and '>' not in line:
                chunks = [line]
            for chunk in chunks:
                text = chunk.strip()
                if text:
                    out.append((name, lineno, text))
    return out


def flash_strings():
    """מחזיר (קובץ, שורה, טקסט) לכל מחרוזת שמוצגת ב-flash."""
    out = []
    paths = sorted(glob.glob(os.path.join(HERE, 'routes', '*.py')))
    paths += sorted(glob.glob(os.path.join(HERE, 'logic', '*.py')))
    for path in paths:
        name = os.path.join(os.path.basename(os.path.dirname(path)),
                            os.path.basename(path))
        src = io.open(path, encoding='utf-8').read()
        for lineno, line in enumerate(src.split('\n'), 1):
            if not re.search(r'[\u0590-\u05FF]', line):
                continue
            stripped = line.strip()
            if stripped.startswith('#'):
                continue
            for text in re.findall(r"""f?['"]([^'"]*[\u0590-\u05FF][^'"]*)['"]""",
                                   line):
                out.append((name, lineno, text))
    return out


def offenders(items):
    """מחזיר את הטקסטים שפונים בגוף שני, אחרי סינון זיהוי שגוי."""
    bad = []
    for name, lineno, text in items:
        spans = [(text.index(a), text.index(a) + len(a))
                 for a in ALLOWED if a in text]
        for needle in SECOND_PERSON:
            # אות עברית לפני הצירוף פירושה מילה אחרת
            m = re.search('(?<![\u05d0-\u05ea])' + re.escape(needle), text)
            if not m:
                continue
            if any(start <= m.start() < end for start, end in spans):
                continue
            bad.append((name, lineno, needle, text))
            break
    return bad


def test_templates_third_person():
    items = visible_template_text()
    assert len(items) > 80, 'הסורק לא מצא טקסט בתבניות'
    bad = offenders(items)
    for name, lineno, needle, text in bad:
        print(f'  {name}:{lineno}  [{needle}]  {text[:110]}')
    assert not bad, f'{len(bad)} טקסטים בתבניות פונים בגוף שני'
    print(f'ok  {len(items)} טקסטים בתבניות, אף אחד אינו פונה בגוף שני')


def test_flash_third_person():
    items = flash_strings()
    assert len(items) > 40, 'הסורק לא מצא מחרוזות בראוטים'
    bad = offenders(items)
    for name, lineno, needle, text in bad:
        print(f'  {name}:{lineno}  [{needle}]  {text[:110]}')
    assert not bad, f'{len(bad)} מחרוזות מוצגות פונות בגוף שני'
    print(f'ok  {len(items)} מחרוזות בקוד, אף אחת אינה פונה בגוף שני')


if __name__ == '__main__':
    test_templates_third_person()
    test_flash_third_person()
