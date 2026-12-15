"""
בדיקות לחשבון החודש העברי וליום החודש.
הרצה: python test_hebrew.py
"""
import os
import sys
import tempfile
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ['DATABASE_URL'] = 'sqlite:///' + tempfile.mktemp(suffix='.db').replace('\\', '/')
os.environ['SECRET_KEY'] = 'test'

from hdate import HebrewDate, Months

from logic.calculations import calc_yom_hachodesh
from logic.hebrew import next_month_first, next_month_same_day
from logic.kavua import _next_hebrew_month_date, get_kavua_expected


def ok(label):
    print(f'  ok  {label}')


class V:
    """ראייה ביום — העוגן העברי שלה הוא התאריך הלועזי עצמו."""

    def __init__(self, d, onah='yom', dur=1):
        self.gregorian_date, self.onah, self.duration_days = d, onah, dur
        self.time_of_sighting = '10:00'
        self.hebrew_anchor = d

    @property
    def hebrew_date(self):
        return HebrewDate.from_gdate(self.hebrew_anchor)


class K:
    def __init__(self, day, onah='yom'):
        self.active = True
        self.type = 'yom_hachodesh'
        self.hebrew_day_of_month = day
        self.haflagah_days = None
        self.onah = onah


print('=== הכלל: ל\' בחודש חסר -> א\' של החודש שאחריו ===')

cases = [
    # (תאריך הראייה, היום העברי שלה, היום הצפוי)
    (date(2026, 2, 17), "ל' שבט", "א' ניסן"),      # אדר חסר
    (date(2026, 8, 13), "ל' אב", "א' תשרי"),       # אלול חסר, ומעבר שנה
    (date(2027, 3, 9), "ל' אדר א", "א' ניסן"),     # שנה מעוברת, אדר ב' חסר
    (date(2026, 12, 10), "ל' כסלו", "א' שבט"),     # טבת חסר תמיד
]
for g, src, expected in cases:
    hd = HebrewDate.from_gdate(g)
    assert str(hd).startswith(src), (str(hd), src)
    got = next_month_same_day(g, hd.day)
    assert str(got).startswith(expected), (str(got), expected)
    ok(f'{src} -> {expected}')


print("\n=== יום שקיים בחודש הבא נשאר אותו יום ===")

for g in (date(2026, 11, 1), date(2026, 11, 15), date(2026, 3, 20)):
    hd = HebrewDate.from_gdate(g)
    got = next_month_same_day(g, hd.day)
    assert got.day == hd.day, (hd, got)
    assert got.month != hd.month
ok('כ"ט ומטה נשמר, והחודש מתקדם באחד')

# כל חודש עברי הוא 29 או 30 יום, ולכן רק ל' יכול לחסור
first = HebrewDate(5786, Months.TISHREI, 1)
for _ in range(14):
    assert first.days_in_month(first.month) in (29, 30), first
    first = next_month_first(first)
ok('כל חודש עברי הוא 29 או 30 יום — רק ל\' יכול לחסור')


print('\n=== חמש שנים של תאריכים ===')

unexplained, rosh_chodesh = [], 0
d = date(2026, 1, 1)
while d < date(2031, 1, 1):
    hd = HebrewDate.from_gdate(d)
    result = calc_yom_hachodesh(V(d))
    got = HebrewDate.from_gdate(result['gregorian_date'])
    if got.day == hd.day:
        pass
    elif hd.day == 30 and got.day == 1:
        rosh_chodesh += 1
    else:
        unexplained.append((d, str(hd), str(got)))
    gap = (result['gregorian_date'] - d).days
    assert 0 < gap <= 62, (d, gap)
    d += timedelta(days=1)

assert not unexplained, unexplained[:5]
assert rosh_chodesh == 26, rosh_chodesh
ok(f'1826 תאריכים, 0 חריגות, {rosh_chodesh} מקרי ל\' -> א\'')


print('\n=== מה שהיה שבור בנתיב הקבועה ===')

# הגרסה הקודמת החזירה None כשלא היה ל' בחודש הבא, ולולאת העקירה נעצרה
for day in range(1, 31):
    for g in (date(2026, 2, 17), date(2026, 8, 13), date(2027, 3, 9)):
        result = _next_hebrew_month_date(g, day)
        assert isinstance(result, date), (day, g, result)
ok('_next_hebrew_month_date מחזיר תאריך לכל יום 1 עד 30, ולא None')

expected = get_kavua_expected(K(30), V(date(2026, 2, 17)))
assert expected is not None
assert expected['type'] == 'kavua_yom_hachodesh'
assert str(HebrewDate.from_gdate(expected['gregorian_date'])).startswith("א' ניסן")
ok('וסת קבועה ביום ל\' מקבלת ציפייה ולא נעלמת')


print('\n=== הראייה עצמה אינה משתנה ===')

v = V(date(2026, 2, 17))
result = calc_yom_hachodesh(v)
assert v.gregorian_date == date(2026, 2, 17)
assert result['onah'] == 'yom'
assert result['type'] == 'yom_hachodesh'
ok('החישוב אינו נוגע בראייה, והעונה נשמרת')


print('\n\nALL HEBREW CALENDAR TESTS PASSED')
