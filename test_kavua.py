"""
בדיקות לוסתות קבועות: קביעה, עקירה, הריון, ואחידות בין הערוצים.
הרצה: python test_kavua.py
"""
import os
import sys
import tempfile
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ['DATABASE_URL'] = 'sqlite:///' + tempfile.mktemp(suffix='.db').replace('\\', '/')
os.environ['SECRET_KEY'] = 'test'
os.environ['YEMOT_API_SECRET'] = 's3cret'

from hdate import HebrewDate

from main import create_app
from extensions import db
from models import User, Veeset, VesetKavua
from logic.recalculate import recalculate_all
from routes.pregnancy import check_pregnancy_cancel_vesetot

app = create_app()
client = app.test_client()


def ok(label):
    print(f'  ok  {label}')


def monthly_dates(start, count):
    """תאריכים באותו יום בחודש העברי."""
    dates = [start]
    for _ in range(count - 1):
        hd = HebrewDate.from_gdate(dates[-1])
        nxt = dates[-1] + timedelta(days=29)
        hn = HebrewDate.from_gdate(nxt)
        if hn.month == hd.month:
            nxt += timedelta(days=2)
            hn = HebrewDate.from_gdate(nxt)
        dates.append(HebrewDate(hn.year, hn.month, hd.day).to_gdate())
    return dates


def make_user(phone):
    user = User(phone=phone, is_approved=True, use_auto_times=False,
                custom_hanetz='06:00', custom_shkia='19:00')
    user.set_pin('1234')
    db.session.add(user)
    db.session.commit()
    return user


def active(user_id):
    return VesetKavua.query.filter_by(user_id=user_id, active=True).count()


WEB = '0507000001'
PHONE_USER = '0507000002'
PREGNANT = '0507000003'

with app.app_context():
    for phone in (WEB, PHONE_USER, PREGNANT):
        make_user(phone)


print('=== ההריון גובר על בנייה מחדש ===')

with app.app_context():
    user = User.query.filter_by(phone=PREGNANT).one()
    for d in monthly_dates(date.today() - timedelta(days=75), 3):
        db.session.add(Veeset(user_id=user.id, gregorian_date=d,
                              time_of_sighting='10:00', onah='yom',
                              duration_days=1))
    db.session.commit()

    recalculate_all(user.id)
    assert active(user.id) == 1
    ok('שלוש ראיות באותו יום בחודש קובעות וסת קבועה')

    user.pregnancy_active = True
    user.pregnancy_start_date = date.today() - timedelta(days=100)
    db.session.commit()
    check_pregnancy_cancel_vesetot(user)
    assert active(user.id) == 0
    assert user.pregnancy_vesetot_cancelled_at is not None
    ok('אחרי 90 יום הריון הקבועה נעקרת')

    # הרגרסיה: עד התיקון כל חישוב מחדש החזיר אותה לחיים
    messages = recalculate_all(user.id)
    assert active(user.id) == 0, 'הקבועה חזרה לחיים למרות ההריון'
    assert any('בגלל ההריון' in m for m in messages), messages
    ok('חישוב מחדש בזמן הריון אינו מחזיר אותה, ומסביר למה')

    user.pregnancy_active = False
    user.pregnancy_vesetot_cancelled_at = None
    db.session.commit()
    recalculate_all(user.id)
    assert active(user.id) == 1
    ok('אחרי סיום ההריון הקבועה חוזרת בחישוב מחדש')


print('\n=== אותו דיווח, אותה עקירה — בכל ערוץ ===')

with app.app_context():
    web_user = User.query.filter_by(phone=WEB).one()
    phone_user = User.query.filter_by(phone=PHONE_USER).one()
    dates = monthly_dates(date.today() - timedelta(days=75), 3)
    web_id, phone_id = web_user.id, phone_user.id

# שתי הראיות הראשונות ישירות, השלישית דרך הערוץ הנבדק
with app.app_context():
    for user_id in (web_id, phone_id):
        for d in dates[:2]:
            db.session.add(Veeset(user_id=user_id, gregorian_date=d,
                                  time_of_sighting='10:00', onah='yom',
                                  duration_days=1))
    db.session.commit()

# מסלול האתר
client.post('/login', data={'phone': WEB, 'pin': '1234'})
client.post('/add_veeset', data={'date': dates[2].isoformat(), 'time': '10:00',
                                 'duration_days': '1', 'notes': ''},
            follow_redirects=True)
client.get('/logout')

# מסלול הטלפון
client.get('/yemot', query_string={
    'secret': 's3cret', 'ApiPhone': PHONE_USER, 'ApiCallId': 'k1', 'pin': '1234',
    'menu': '1', 'rp_menu': '1', 'rep_when': '4', 'rep_date': dates[2].strftime('%d%m%Y'),
    'rep_time': '1000', 'rep_confirm': '1'})

with app.app_context():
    web_kavua = VesetKavua.query.filter_by(user_id=web_id).one()
    phone_kavua = VesetKavua.query.filter_by(user_id=phone_id).one()
    print(f'    אתר:   established_at = {web_kavua.established_at.date()}')
    print(f'    טלפון: established_at = {phone_kavua.established_at.date()}')
    print(f'    הראייה שקבעה:          {dates[2]}')
    assert web_kavua.established_at.date() == phone_kavua.established_at.date(), \
        'הערוצים עדיין נחלקים'
    assert web_kavua.established_at.date() == dates[2], web_kavua.established_at
ok('שני הערוצים קובעים את אותו established_at — תאריך הראייה שקבעה')

with app.app_context():
    assert active(web_id) == 1 and active(phone_id) == 1
    assert web_kavua.type == phone_kavua.type
    assert web_kavua.hebrew_day_of_month == phone_kavua.hebrew_day_of_month
    assert web_kavua.onah == phone_kavua.onah
ok('ואותו סוג, אותו יום בחודש ואותה עונה')


print('\n=== הראייה נרשמה פעם אחת בלבד בכל ערוץ ===')

with app.app_context():
    for user_id, label in ((web_id, 'אתר'), (phone_id, 'טלפון')):
        count = Veeset.query.filter_by(user_id=user_id,
                                       gregorian_date=dates[2]).count()
        assert count == 1, (label, count)
ok('אין כפילות רישום בשום ערוץ')


print('\n\nALL KAVUA TESTS PASSED')
