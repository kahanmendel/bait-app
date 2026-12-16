"""
בדיקות להיררכיית ההגדרות: קהילה, קבוצה, והחרגה אישית.
הרצה: python test_communities.py
"""
import os
import sys
import tempfile
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ['DATABASE_URL'] = 'sqlite:///' + tempfile.mktemp(suffix='.db').replace('\\', '/')
os.environ['SECRET_KEY'] = 'test'
os.environ['YEMOT_API_SECRET'] = 's3cret'

from main import create_app
from extensions import db
from models import User, Community, LeaderGroup, Veeset, MINHAG_FIELDS
from logic.calculations import get_all_expected

app = create_app()
client = app.test_client()


def ok(label):
    print(f'  ok  {label}')


def yemot(phone, **params):
    params.update({'secret': 's3cret', 'ApiPhone': phone, 'ApiCallId': 'c'})
    return client.get('/yemot', query_string=params).get_data(as_text=True)


def login(phone, pin):
    client.get('/logout')
    r = client.post('/login', data={'phone': phone, 'pin': pin})
    assert r.status_code in (302, 200), r.status_code


ADMIN, CLOSED_USER, OPEN_USER, LEADER, OTHER = (
    '0501000000', '0502000000', '0503000000', '0504000000', '0505000000')

with app.app_context():
    closed = Community(name='עדה סגורה', settings_mode='closed',
                       minhag_tikou=True, minhag_yemei_sfira='beit_yosef')
    opened = Community(name='עדה פתוחה', settings_mode='open',
                       minhag_or_zarua=True)
    db.session.add_all([closed, opened])
    db.session.commit()

    g_closed = LeaderGroup(community_id=closed.id, name='הרב א')
    g_other = LeaderGroup(community_id=closed.id, name='הרב ב')
    g_open = LeaderGroup(community_id=opened.id, name='הרב ג')
    db.session.add_all([g_closed, g_other, g_open])
    db.session.commit()
    ids = {'closed': g_closed.id, 'other': g_other.id, 'open': g_open.id}

    def make(phone, **kw):
        u = User(phone=phone, is_approved=True, use_auto_times=False,
                 custom_hanetz='06:00', custom_shkia='19:00', **kw)
        u.set_pin('1234')
        db.session.add(u)
        return u

    make(ADMIN, name='מנהל', is_admin=True)
    make(CLOSED_USER, name='שרה', group_id=g_closed.id)
    make(OPEN_USER, name='לאה', group_id=g_open.id)
    make(LEADER, name='הרב א', group_id=g_closed.id, leads_group_id=g_closed.id)
    make(OTHER, name='רבקה', group_id=g_other.id)
    db.session.commit()


print('=== שרשרת ההורשה ===')

with app.app_context():
    u = User.query.filter_by(phone=CLOSED_USER).one()
    assert u.minhag_with_source('minhag_tikou') == (True, 'community')
    assert u.minhag_with_source('minhag_yemei_sfira') == ('beit_yosef', 'community')
    assert u.minhag_with_source('minhag_or_zarua') == (False, 'system')
    ok('ללא דעה בקבוצה — יורש מהקהילה, ואחרת ברירת מחדל')
    assert u.yemei_sfira_days == 4
    ok('yemei_sfira_days נגזר מההורשה — 4 ימים לבית יוסף')

    group = db.session.get(LeaderGroup, ids['closed'])
    group.minhag_tikou = False
    db.session.commit()
    u = User.query.filter_by(phone=CLOSED_USER).one()
    assert u.minhag_with_source('minhag_tikou') == (False, 'group')
    ok('הקבוצה גוברת על הקהילה')

    u.minhag_tikou_override = True
    db.session.commit()
    u = User.query.filter_by(phone=CLOSED_USER).one()
    assert u.minhag_with_source('minhag_tikou') == (True, 'user')
    assert u.override_count == 1
    ok('החרגה אישית גוברת על הקבוצה')

    u.minhag_tikou_override = None
    db.session.commit()
    assert User.query.filter_by(phone=CLOSED_USER).one()\
        .minhag_with_source('minhag_tikou') == (False, 'group')
    ok('ניקוי ההחרגה מחזיר לירושה')


print('\n=== החישוב ההלכתי מכבד את ההורשה ===')

with app.app_context():
    u = User.query.filter_by(phone=OPEN_USER).one()
    v = Veeset(user_id=u.id, gregorian_date=date(2026, 11, 1),
               time_of_sighting='10:00', onah='yom', duration_days=1)
    db.session.add(v)
    db.session.commit()

    # הקהילה הפתוחה קובעת אור זרוע — והחישוב מוסיף עונות
    with_or_zarua = get_all_expected(u, [v])
    assert any(e['type'] == 'or_zarua' for e in with_or_zarua), with_or_zarua
    ok(f'אור זרוע מהקהילה נכנס לחישוב ({len(with_or_zarua)} ימי פרישה)')

    # החרגה אישית שמכבה אותו מורידה אותן
    u.minhag_or_zarua_override = False
    db.session.commit()
    without = get_all_expected(User.query.filter_by(phone=OPEN_USER).one(), [v])
    assert not any(e['type'] == 'or_zarua' for e in without)
    assert len(without) < len(with_or_zarua)
    ok(f'החרגה אישית מכבה אותו בחישוב ({len(without)} ימי פרישה)')

    u = User.query.filter_by(phone=OPEN_USER).one()
    u.minhag_or_zarua_override = None
    db.session.commit()


print('\n=== קהילה סגורה מול פתוחה ===')

with app.app_context():
    assert not User.query.filter_by(phone=CLOSED_USER).one().can_edit_minhagim
    assert User.query.filter_by(phone=OPEN_USER).one().can_edit_minhagim
    ok('can_edit_minhagim נגזר מסוג הקהילה')

login(CLOSED_USER, '1234')
response = client.post('/settings', data={'minhag_tikou': '1'},
                       follow_redirects=True)
assert 'נקבעים על ידי המדריך' in response.get_data(as_text=True)
with app.app_context():
    assert not User.query.filter_by(phone=CLOSED_USER).one().has_override('minhag_tikou')
ok('בקהילה סגורה שמירה מהמסך אינה כותבת החרגה')

login(OPEN_USER, '1234')
client.post('/settings', data={'minhag_tikou': '1'}, follow_redirects=True)
with app.app_context():
    assert User.query.filter_by(phone=OPEN_USER).one().minhag_tikou is True
ok('בקהילה פתוחה המשתמשת חורגת בעצמה')

answer = yemot(CLOSED_USER, pin='1234', menu='6', set_menu='5')
assert 'נקבעים על ידי המדריך' in answer, answer
ok('גם בשלוחה הטלפונית קהילה סגורה אינה מאפשרת שינוי')

with app.app_context():
    key = User.query.filter_by(phone=CLOSED_USER).one().api_key
r = client.put('/api/settings/minhag', json={'minhag_tikou': True},
               headers={'X-API-Key': key})
assert r.status_code == 403, r.status_code
ok('ה-API מחזיר 403 בקהילה סגורה')


print('\n=== הבאג של השמירה השקטה ===')

login(OPEN_USER, '1234')
with app.app_context():
    u = User.query.filter_by(phone=OPEN_USER).one()
    u.minhag_haflagah_aruka_override = True
    u.minhag_yemei_sfira_override = 'beit_yosef'
    db.session.commit()

# שמירה שאינה כוללת את שני השדות — עד כה היא כיבתה אותם בשקט
client.post('/settings', data={'name': 'לאה', 'reminder_hours_before': '12'},
            follow_redirects=True)
with app.app_context():
    u = User.query.filter_by(phone=OPEN_USER).one()
    assert u.minhag_haflagah_aruka is True, 'הפלגה ארוכה כבתה'
    assert u.minhag_yemei_sfira == 'beit_yosef', 'ימי הספירה התאפסו'
ok('שמירת הגדרות בלי השדות אינה מכבה הפלגה ארוכה ואינה מאפסת ימי ספירה')


print('\n=== המדריך ===')

login(LEADER, '1234')
page = client.get('/leader').get_data(as_text=True)
assert 'הרב א' in page and 'שרה' in page
assert 'דיווחים' in page
ok('המדריך רואה את הקבוצה ואת בנותיה')

client.post('/leader/group', data={'minhag_or_zarua': '1',
                                   'minhag_tikou': 'inherit'},
            follow_redirects=True)
with app.app_context():
    assert db.session.get(LeaderGroup, ids['closed']).minhag_or_zarua is True
    u = User.query.filter_by(phone=CLOSED_USER).one()
    assert u.minhag_with_source('minhag_or_zarua') == (True, 'group')
    assert u.minhag_with_source('minhag_tikou') == (True, 'community')
ok('המדריך קובע לקבוצה, ו-inherit מחזיר את ההחלטה לקהילה')

with app.app_context():
    member_id = User.query.filter_by(phone=CLOSED_USER).one().id
    other_id = User.query.filter_by(phone=OTHER).one().id

client.post(f'/leader/member/{member_id}', data={'minhag_or_zarua': '0'},
            follow_redirects=True)
with app.app_context():
    assert User.query.filter_by(phone=CLOSED_USER).one()\
        .minhag_with_source('minhag_or_zarua') == (False, 'user')
ok('המדריך מחריג יחיד')

assert client.get(f'/leader/member/{other_id}').status_code == 404
assert client.post(f'/leader/member/{other_id}',
                   data={'minhag_or_zarua': '1'}).status_code == 404
ok('מדריך אינו נוגע בבת מקבוצה אחרת')

client.post(f'/leader/member/{member_id}', data={'clear_overrides': '1'},
            follow_redirects=True)
with app.app_context():
    assert User.query.filter_by(phone=CLOSED_USER).one().override_count == 0
ok('המדריך מנקה החרגות')

response = client.post('/leader/find', data={'phone': CLOSED_USER},
                       follow_redirects=True)
assert 'החרגה אישית' in response.get_data(as_text=True)
ok('איתור בת קבוצה לפי מספר טלפון')

response = client.post('/leader/find', data={'phone': OTHER},
                       follow_redirects=True)
assert 'אינו שייך לאף בת בקבוצה שלך' in response.get_data(as_text=True)
ok('איתור מספר מקבוצה אחרת נדחה')


print('\n=== פרטיות: מה המדריך לא רואה ===')

with app.app_context():
    u = User.query.filter_by(phone=CLOSED_USER).one()
    db.session.add(Veeset(user_id=u.id, gregorian_date=date(2026, 10, 7),
                          time_of_sighting='21:30', onah='layla',
                          duration_days=1))
    db.session.commit()

page = client.get('/leader').get_data(as_text=True)
# נתונים, לא מילים: הטקסט בדף מסביר שאין גישה להפסק טהרה, ולכן המילה
# עצמה מופיעה בו. מה שאסור להופיע הוא הנתון
for forbidden in ('2026-10-07', '07/10/2026', '21:30', 'עונת לילה'):
    assert forbidden not in page, f'הדף חושף {forbidden}'
assert 'דיווחה' in page
ok('אין בדף תאריך ראייה, שעה או עונה — רק ותק גס')

member_page = client.get(f'/leader/member/{member_id}').get_data(as_text=True)
for forbidden in ('2026-10-07', '07/10/2026', '21:30', 'עונת לילה'):
    assert forbidden not in member_page, f'דף היחיד חושף {forbidden}'
ok('גם דף ההגדרות של היחיד אינו חושף את הראיות')


print('\n=== מנהל המערכת ===')

login(ADMIN, '1234')
client.post('/admin/communities/create',
            data={'name': 'עדה שלישית', 'settings_mode': 'open'},
            follow_redirects=True)
with app.app_context():
    third = Community.query.filter_by(name='עדה שלישית').one()
    assert third.is_open
    third_id = third.id
ok('יצירת קהילה')

client.post('/admin/groups/create',
            data={'community_id': third_id, 'name': 'מדריכה ד'},
            follow_redirects=True)
with app.app_context():
    new_group = LeaderGroup.query.filter_by(name='מדריכה ד').one()
    new_group_id = new_group.id
ok('יצירת קבוצה בתוך קהילה')

client.post(f'/admin/communities/{third_id}',
            data={'name': 'עדה שלישית', 'settings_mode': 'closed',
                  'minhag_haflagah_aruka': '1'}, follow_redirects=True)
with app.app_context():
    third = db.session.get(Community, third_id)
    assert third.settings_mode == 'closed'
    assert third.minhag_haflagah_aruka is True
ok('עדכון סוג הקהילה והמנהגים שלה')

with app.app_context():
    u = User.query.filter_by(phone=OPEN_USER).one()
    u.minhag_tikou_override = True
    db.session.commit()
    open_user_id = u.id

client.post(f'/admin/users/{open_user_id}/assign',
            data={'group_id': new_group_id, 'clear_overrides': '1'},
            follow_redirects=True)
with app.app_context():
    u = db.session.get(User, open_user_id)
    assert u.group_id == new_group_id
    assert u.override_count == 0
    assert u.minhag_with_source('minhag_haflagah_aruka') == (True, 'community')
    assert not u.can_edit_minhagim
ok('שיוך לקבוצה חדשה עם ניקוי החרגות — והמנהגים עוברים לקהילה החדשה')


print('\n=== המדריך בטלפון ===')

INVALID_TTS = set('."\'&|-')


def check_tts(label, text):
    """אותה בדיקה שב-test_yemot: אין תווים שימות אוסרת בטקסט להקראה."""
    for command in text.split('&'):
        body = command.split('=', 1)[1] if '=' in command else ''
        for item in body.split('='):
            for part in item.split('.'):
                if part.startswith('t-'):
                    bad = set(part[2:]) & INVALID_TTS
                    assert not bad, f'{label}: תווים אסורים {bad} ב-{part!r}'


answer = yemot(LEADER, pin='1234')
check_tts('leader menu', answer)
assert 'ניהול הקבוצה' in answer and 'ld_menu' in answer
assert 'לדיווחים ועדכונים' not in answer
ok('מדריך מקבל תפריט ניהול ולא את התפריט האישי')

answer = yemot(LEADER, pin='1234', ld_menu='1')
check_tts('group settings', answer)
assert 'הגדרות הקבוצה' in answer and 'משתמשות' in answer
assert 'ld_menu' in answer
ok('הקראת הגדרות הקבוצה, וחזרה לתפריט')

answer = yemot(LEADER, pin='1234', ld_menu='2')
check_tts('pick minhag', answer)
assert 'ld_minhag' in answer and 'הפלגה ארוכה' in answer
answer = yemot(LEADER, pin='1234', ld_menu='2', ld_minhag='4')
check_tts('pick value', answer)
assert 'ld_value' in answer
answer = yemot(LEADER, pin='1234', ld_menu='2', ld_minhag='4', ld_value='1')
check_tts('set group', answer)
assert 'go_to_folder=hangup' in answer
with app.app_context():
    assert db.session.get(LeaderGroup, ids['closed']).minhag_haflagah_aruka is True
    assert User.query.filter_by(phone=CLOSED_USER).one()\
        .minhag_with_source('minhag_haflagah_aruka') == (True, 'group')
ok('המדריך קובע מנהג לקבוצה מהטלפון, והענף מסתיים בניתוק')

answer = yemot(LEADER, pin='1234', ld_menu='2', ld_minhag='4', ld_value='3')
with app.app_context():
    assert db.session.get(LeaderGroup, ids['closed']).minhag_haflagah_aruka is None
assert 'חזר להגדרת הקהילה' in answer
ok('הקשה 3 מחזירה את המנהג להגדרת הקהילה')

answer = yemot(LEADER, pin='1234', ld_menu='3')
assert 'ld_phone' in answer
answer = yemot(LEADER, pin='1234', ld_menu='3', ld_phone=CLOSED_USER)
check_tts('member menu', answer)
assert 'ld_member_menu' in answer
assert 'להגדרות ולהחרגות הקישי 1' in answer
assert 'לסטטיסטיקת השימוש הקישי 2' in answer
ok('אחרי המספר נפתח פיצול: הגדרות או סטטיסטיקה')

answer = yemot(LEADER, pin='1234', ld_menu='3', ld_phone=CLOSED_USER,
               ld_member_menu='1')
check_tts('member settings', answer)
assert 'ld_member_minhag' in answer
assert 'לפי' in answer
ok('1 פותח את ההגדרות וההחרגות')

answer = yemot(LEADER, pin='1234', ld_menu='3', ld_phone=CLOSED_USER,
               ld_member_menu='2')
check_tts('member stats', answer)
assert 'סטטיסטיקה' in answer and 'דיווחים' in answer
assert 'ld_menu' in answer, 'סטטיסטיקה אמורה לחזור לתפריט'
for forbidden in ('dateH-', 'עונת לילה', 'עונת יום'):
    assert forbidden not in answer, f'הסטטיסטיקה חושפת {forbidden}'
ok('2 מקריא סטטיסטיקה בלבד, בלי תאריכים ובלי עונות')

answer = yemot(LEADER, pin='1234', ld_menu='3', ld_phone=OTHER)
assert 'אינו שייך' in answer
ok('מספר מקבוצה אחרת נדחה גם בטלפון')

answer = yemot(LEADER, pin='1234', ld_menu='3', ld_phone=CLOSED_USER,
               ld_member_menu='1', ld_member_minhag='3', ld_member_value='1')
check_tts('override', answer)
assert 'go_to_folder=hangup' in answer
with app.app_context():
    assert User.query.filter_by(phone=CLOSED_USER).one()\
        .minhag_with_source('minhag_tikou') == (True, 'user')
ok('המדריך מחריג יחיד מהטלפון')

answer = yemot(LEADER, pin='1234', ld_menu='3', ld_phone=CLOSED_USER,
               ld_member_menu='1', ld_member_minhag='3', ld_member_value='3')
with app.app_context():
    assert not User.query.filter_by(phone=CLOSED_USER).one()\
        .has_override('minhag_tikou')
assert 'ההחרגה' in answer and 'בוטלה' in answer
ok('ביטול ההחרגה מהטלפון')

answer = yemot(LEADER, pin='1234', ld_menu='8')
assert 'לדיווחים ועדכונים' in answer
ok('הקשה 8 מעבירה את המדריך לתפריט האישי שלו')

answer = yemot(CLOSED_USER, pin='1234')
assert 'לדיווחים ועדכונים' in answer and 'ניהול הקבוצה' not in answer
ok('משתמשת רגילה אינה רואה את תפריט הניהול')

answer = yemot(LEADER, pin='1234', **{'ld_menu': '1'})
assert 'ld_menu' in answer
ok('תפריט המדריך נשאל מחדש ואינו נכנס ללולאה')


print('\n=== סגורה או פתוחה נקבע בקבוצה ===')

with app.app_context():
    closed_group = db.session.get(LeaderGroup, ids['closed'])
    other_group = db.session.get(LeaderGroup, ids['other'])
    community = closed_group.community
    assert community.settings_mode == 'closed'

    # בלי הכרעה בקבוצה — יורשת מהקהילה
    assert closed_group.settings_mode is None
    assert closed_group.effective_mode == 'closed'
    assert closed_group.mode_source == 'community'
    assert closed_group.mode_label == 'סגורה'
ok('קבוצה בלי הכרעה יורשת את ברירת המחדל של הקהילה')

with app.app_context():
    other_group = db.session.get(LeaderGroup, ids['other'])
    other_group.settings_mode = 'open'
    db.session.commit()

    closed_group = db.session.get(LeaderGroup, ids['closed'])
    assert closed_group.is_open is False
    assert other_group.is_open is True
    assert closed_group.community_id == other_group.community_id
ok('שתי קבוצות באותה קהילה, אחת סגורה ואחת פתוחה')

with app.app_context():
    closed_member = User.query.filter_by(phone=CLOSED_USER).one()
    open_member = User.query.filter_by(phone=OTHER).one()
    assert closed_member.group_id == ids['closed']
    assert open_member.group_id == ids['other']
    assert closed_member.can_edit_minhagim is False
    assert open_member.can_edit_minhagim is True
ok('ההרשאה נגזרת מהקבוצה, ולא מהקהילה המשותפת')

login(OTHER, '1234')
client.post('/settings', data={'minhag_tikou': '1'}, follow_redirects=True)
with app.app_context():
    assert User.query.filter_by(phone=OTHER).one().has_override('minhag_tikou')
ok('בת הקבוצה הפתוחה חורגת בעצמה, אף שהקהילה סגורה')

# הקבוצה חוזרת לרשת מהקהילה
login(ADMIN, '1234')
client.post(f'/admin/groups/{ids["other"]}',
            data={'name': 'הרב ב', 'settings_mode': '', 'active': '1'},
            follow_redirects=True)
with app.app_context():
    group = db.session.get(LeaderGroup, ids['other'])
    assert group.settings_mode is None
    assert group.effective_mode == 'closed'
    assert User.query.filter_by(phone=OTHER).one().can_edit_minhagim is False
ok('החזרה ל"לפי הקהילה" סוגרת אותה שוב')

client.post(f'/admin/groups/{ids["other"]}',
            data={'name': 'הרב ב', 'settings_mode': 'open', 'active': '1'},
            follow_redirects=True)
with app.app_context():
    assert db.session.get(LeaderGroup, ids['other']).settings_mode == 'open'
ok('המנהל קובע את סוג הקבוצה מהמסך')


print('\n=== מסך ההחרגות של המנהל ===')

with app.app_context():
    member_id = User.query.filter_by(phone=CLOSED_USER).one().id

page = client.get(f'/admin/users/{member_id}/minhagim').get_data(as_text=True)
assert 'החרגה אישית' in page and 'מה חל עליה כרגע' in page
assert 'minhag_tikou' in page
ok('המנהל מגיע למסך ההחרגות של משתמשת')

client.post(f'/admin/users/{member_id}/minhagim',
            data={'minhag_or_zarua': '1'}, follow_redirects=True)
with app.app_context():
    user = User.query.filter_by(phone=CLOSED_USER).one()
    assert user.minhag_with_source('minhag_or_zarua') == (True, 'user')
ok('המנהל מחריג יחיד, גם בקבוצה סגורה')

client.post(f'/admin/users/{member_id}/minhagim',
            data={'clear_overrides': '1'}, follow_redirects=True)
with app.app_context():
    assert User.query.filter_by(phone=CLOSED_USER).one().override_count == 0
ok('וגם מנקה את ההחרגות')

page = client.get('/admin/communities').get_data(as_text=True)
assert '/minhagim' in page and 'הגדרות והחרגות' in page
assert 'מנה כמדריך' in page or 'בטל מדריך' in page
ok('המסך מקשר להחרגות ולמינוי מדריך')


print('\n\nALL COMMUNITY TESTS PASSED')
