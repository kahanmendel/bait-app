"""
בדיקות להפסק טהרה, שבעה נקיים ומועד הטבילה.
הרצה: python test_tvila.py
"""
import os
import sys
import tempfile
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ['DATABASE_URL'] = 'sqlite:///' + tempfile.mktemp(suffix='.db').replace('\\', '/')
os.environ['SECRET_KEY'] = 'test'

from hdate import HebrewDate

from logic.tvila import calc_earliest_hefsek, calc_tvila


def ok(label):
    print(f'  ok  {label}')


class FakeUser:
    id = 1
    use_auto_times = False
    custom_hanetz = '06:00'
    custom_shkia = '19:00'
    location_lat, location_lon = 31.7683, 35.2137

    def __init__(self, days=5):
        self._days = days

    @property
    def yemei_sfira_days(self):
        return self._days


class FakeVeeset:
    """
    ראייה לבדיקה. after_sunset=True מדמה ראייה שאחרי השקיעה, שהיום העברי
    שלה הוא הבא — וממנו מתחילה ספירת הימים עד ההפסק.
    """

    def __init__(self, g_date, duration=1, after_sunset=False):
        self.gregorian_date = g_date
        self.duration_days = duration
        self.time_of_sighting = '21:00' if after_sunset else '10:00'
        self.hebrew_anchor = (g_date + timedelta(days=1) if after_sunset
                              else g_date)


print('=== ספירת הימים עד ההפסק ===')

for days, expected_offset in ((5, 4), (4, 3)):
    info = calc_earliest_hefsek(FakeVeeset(date(2026, 11, 1)), FakeUser(days))
    assert info['hefsek_date'] == date(2026, 11, 1) + timedelta(days=expected_offset)
    assert not info['delayed_by_duration']
ok('אשכנז יום 5, בית יוסף יום 4 — נספרים מיום הראייה ועד בכלל')


print('\n=== הפסק אינו קודם לסוף הראייה ===')

for duration in range(1, 15):
    veeset = FakeVeeset(date(2026, 11, 1), duration)
    info = calc_earliest_hefsek(veeset, FakeUser(5))
    last_day = veeset.gregorian_date + timedelta(days=duration - 1)
    assert info['hefsek_date'] >= last_day, (duration, info['hefsek_date'], last_day)
ok('בכל אורך ראייה מ-1 עד 14 ההפסק אינו לפני היום האחרון שלה')

# הרגרסיה עצמה: עד התיקון ראייה של 7 ימים קיבלה הפסק יומיים לפני סופה
long_sighting = FakeVeeset(date(2026, 11, 1), 7)
info = calc_earliest_hefsek(long_sighting, FakeUser(5))
assert info['hefsek_date'] == date(2026, 11, 7), info['hefsek_date']
assert info['delayed_by_duration']
assert info['by_count_date'] == date(2026, 11, 5)
assert 'שנמשכה 7 ימים' in info['label']
ok('ראייה של 7 ימים — ההפסק נדחה ל-07/11 במקום 05/11, והתווית מסבירה למה')

short = calc_earliest_hefsek(FakeVeeset(date(2026, 11, 1), 3), FakeUser(5))
assert not short['delayed_by_duration']
assert short['hefsek_date'] == date(2026, 11, 5)
ok('ראייה קצרה מספירת הימים אינה מזיזה את ההפסק')

# duration_days חסר או אפס לא מפיל את החישוב
for broken in (None, 0):
    veeset = FakeVeeset(date(2026, 11, 1))
    veeset.duration_days = broken
    assert calc_earliest_hefsek(veeset, FakeUser(5))['hefsek_date'] == date(2026, 11, 5)
ok('duration_days ריק או אפס נקרא כיום אחד ואינו מפיל את החישוב')


print('\n=== ראייה אחרי השקיעה מאחרת את ההפסק ביום ===')

day_sighting = calc_earliest_hefsek(
    FakeVeeset(date(2026, 11, 1)), FakeUser(5))
night_sighting = calc_earliest_hefsek(
    FakeVeeset(date(2026, 11, 1), after_sunset=True), FakeUser(5))

assert day_sighting['hefsek_date'] == date(2026, 11, 5)
assert night_sighting['hefsek_date'] == date(2026, 11, 6)
assert (night_sighting['hefsek_date'] - day_sighting['hefsek_date']).days == 1
ok('ראייה ב-10:00 -> הפסק 05/11, ראייה ב-21:00 באותו יום -> הפסק 06/11')

# והראייה עצמה לא זזה, רק היום העברי שלה
assert night_sighting['hefsek_date'] == date(2026, 11, 1) + timedelta(days=5)
ok('הספירה יוצאת מהיום העברי של הראייה, לא מהתאריך הלועזי שלה')

# גם הרצפה של סוף הראייה נמדדת מהיום העברי
long_night = calc_earliest_hefsek(
    FakeVeeset(date(2026, 11, 1), duration=7, after_sunset=True), FakeUser(5))
assert long_night['hefsek_date'] == date(2026, 11, 8), long_night['hefsek_date']
assert long_night['delayed_by_duration']
ok('ראייה ארוכה שבלילה — גם סוף הראייה נמנה מהיום העברי')


print('\n=== שבעה נקיים ומועד הטבילה ===')

hefsek = date(2026, 11, 5)
info = calc_tvila(hefsek)
assert info['shiva_start'] == date(2026, 11, 6)
assert info['shiva_end'] == date(2026, 11, 12)
assert (info['shiva_end'] - info['shiva_start']).days == 6
ok('שבעה נקיים: 06/11 עד 12/11 — שבעה ימים')

# הרגרסיה: עד התיקון נשמר כאן היום הלועזי השמיני
assert info['tvila_date'] == date(2026, 11, 12), info['tvila_date']
ok('tvila_date הוא היום שבערבו טובלים, ולא היום שאחריו')

# ליל X מתחיל בערב של היום הלועזי שלפני X
night = HebrewDate.from_gdate(info['tvila_date'] + timedelta(days=1))
assert info['tvila_hebrew'].startswith(str(night.day)), (info['tvila_hebrew'], night)
ok(f'ליל {info["tvila_hebrew"]} אכן מתחיל בערב של {info["tvila_date"]}')

assert 'בערב יום 12/11/2026' in info['label'], info['label']
ok(f'התווית אומרת את שניהם: {info["label"]}')

# הטבילה היא בערב שאחרי היום השביעי הנקי
assert info['tvila_date'] == info['shiva_end']
ok('ליל הטבילה הוא הלילה שאחרי יום 7 הנקי')

for offset in range(0, 400, 17):
    h = date(2026, 1, 1) + timedelta(days=offset)
    t = calc_tvila(h)
    assert t['tvila_date'] == h + timedelta(days=7)
    expected_night = HebrewDate.from_gdate(h + timedelta(days=8))
    assert t['tvila_hebrew'].startswith(str(expected_night.day))
ok('הקשר נשמר לאורך שנה שלמה של תאריכי הפסק')


print('\n\nALL TVILA TESTS PASSED')
