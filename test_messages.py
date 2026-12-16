"""
בדיקות להודעות ממדריך, ולסטטיסטיקה של משתמשת בטלפון.
הרצה: python test_messages.py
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
from models import (User, Veeset, Community, LeaderGroup, GroupMessage,
                    MessageRead, generate_join_code)
from logic import messages

app = create_app()
client = app.test_client()
INVALID_TTS = set('."\'&|-')

LEADER = '0551000001'
ALICE = '0551000002'
BRACHA = '0551000003'
OUTSIDER = '0551000004'


def ok(label):
    print(f'  ok  {label}')


def yemot(phone, **params):
    params.update({'secret': 's3cret', 'ApiPhone': phone, 'ApiCallId': 'c1',
                   'pin': '7391'})
    answer = client.get('/yemot', query_string=params).get_data(as_text=True)
    for command in answer.split('&'):
        body = command.split('=', 1)[1] if '=' in command else ''
        for item in body.split('='):
            for part in item.split('.'):
                if part.startswith('t-'):
                    bad = set(part[2:]) & INVALID_TTS
                    assert not bad, f'תווים אסורים {bad} ב-{part!r}'
    return answer


with app.app_context():
    community = Community(name='עדה', settings_mode='closed')
    db.session.add(community)
    db.session.commit()
    group = LeaderGroup(community_id=community.id, name='הרב',
                        join_code=generate_join_code())
    other = LeaderGroup(community_id=community.id, name='הרב ב',
                        join_code=generate_join_code())
    db.session.add_all([group, other])
    db.session.commit()

    def make(phone, name, **kw):
        user = User(phone=phone, name=name, is_approved=True,
                    use_auto_times=False, custom_hanetz='06:00',
                    custom_shkia='19:00', **kw)
        user.set_pin('7391')
        db.session.add(user)
        return user

    make(LEADER, 'הרב', group_id=group.id, leads_group_id=group.id)
    make(ALICE, 'שרה', group_id=group.id)
    make(BRACHA, 'ברכה', group_id=group.id)
    make(OUTSIDER, 'רבקה', group_id=other.id)
    db.session.commit()
    group_id, other_id = group.id, other.id
    alice_id = User.query.filter_by(phone=ALICE).one().id
    db.session.add(Veeset(user_id=alice_id,
                          gregorian_date=date.today() - timedelta(days=12),
                          time_of_sighting='10:00', onah='yom',
                          duration_days=1))
    db.session.commit()


print('=== הודעת טקסט מהאתר ===')

client.post('/login', data={'phone': LEADER, 'pin': '7391'})
response = client.post('/leader/message',
                       data={'target': 'group', 'body': 'שיעור בשבת בשמונה'},
                       follow_redirects=True)
assert 'כל הקבוצה' in response.get_data(as_text=True)
with app.app_context():
    message = GroupMessage.query.one()
    assert message.target == 'group' and message.kind == 'text'
    assert message.group_id == group_id
ok('המדריך כותב הודעה לכל הקבוצה')

response = client.post('/leader/message',
                       data={'target': 'user', 'phone': OUTSIDER,
                             'body': 'בדיקה'}, follow_redirects=True)
assert 'אינו שייך' in response.get_data(as_text=True)
with app.app_context():
    assert GroupMessage.query.count() == 1
ok('הודעה אישית למספר מקבוצה אחרת נדחית')

client.post('/leader/message', data={'target': 'user', 'phone': ALICE,
                                     'body': 'נא להתקשר אלי'},
            follow_redirects=True)
with app.app_context():
    assert GroupMessage.query.count() == 2
    personal = GroupMessage.query.filter_by(target='user').one()
    assert personal.target_user_id == alice_id
ok('הודעה אישית נשמרת עם הנמענת')


print('\n=== מי שומעת מה ===')

with app.app_context():
    alice = User.query.filter_by(phone=ALICE).one()
    bracha = User.query.filter_by(phone=BRACHA).one()
    outsider = User.query.filter_by(phone=OUTSIDER).one()
    assert len(messages.unheard_for(alice)) == 2
    assert len(messages.unheard_for(bracha)) == 1
    assert len(messages.unheard_for(outsider)) == 0
ok('שרה שומעת שתיים, ברכה רק את הקבוצתית, ובת קבוצה אחרת כלום')

answer = yemot(ALICE)
assert 'יש לך 2 הודעות מהמדריך' in answer, answer
assert 'שיעור בשבת בשמונה' in answer
assert 'נא להתקשר אלי' in answer
assert 'סוף ההודעות' in answer
assert 'menu,no' in answer, 'אחרי ההודעות צריך לבוא התפריט'
ok('שרה שומעת את שתיהן בכניסה, ואז את התפריט')

answer = yemot(ALICE)
assert 'הודעה מהמדריך' not in answer and 'שיעור בשבת' not in answer
assert 'menu,no' in answer
ok('בשיחה הבאה הן כבר לא חוזרות')

answer = yemot(BRACHA)
assert 'יש לך הודעה מהמדריך' in answer, answer
assert 'שיעור בשבת בשמונה' in answer
assert 'נא להתקשר אלי' not in answer, 'ברכה שמעה הודעה אישית של אחרת'
ok('ברכה שומעת רק את הקבוצתית, לא את האישית של שרה')

answer = yemot(OUTSIDER)
assert 'מהמדריך' not in answer
ok('בת קבוצה אחרת אינה שומעת דבר')


print('\n=== הפסקת הודעה ===')

with app.app_context():
    group_message = GroupMessage.query.filter_by(target='group').one()
    message_id = group_message.id
    assert messages.heard_count(group_message) == 2
    assert messages.audience_count(group_message) == 3

client.post(f'/leader/message/{message_id}/stop', follow_redirects=True)
with app.app_context():
    assert db.session.get(GroupMessage, message_id).active is False
    leader_user = User.query.filter_by(phone=LEADER).one()
    assert len(messages.unheard_for(leader_user)) == 0
ok('הודעה שהופסקה אינה נשמעת יותר')

page = client.get('/leader').get_data(as_text=True)
assert 'שיעור בשבת בשמונה' in page and 'מתוך' in page
ok('המדריך רואה את ההודעות וכמה שמעו אותן')

with app.app_context():
    outsider_group = db.session.get(LeaderGroup, other_id)
    foreign = messages.create(outsider_group,
                              User.query.filter_by(phone=OUTSIDER).one(),
                              kind='text', body='של קבוצה אחרת')
    foreign_id = foreign.id
assert client.post(f'/leader/message/{foreign_id}/stop').status_code == 404
ok('מדריך אינו עוצר הודעה של קבוצה אחרת')


print('\n=== בטלפון: סטטיסטיקה והקלטה ===')

answer = yemot(LEADER)
assert 'להשארת הודעה הקישי 4' in answer, answer
assert 'למשתמשת לפי מספר טלפון הקישי 3' in answer
ok('תפריט המדריך כולל את שלוחה 4')

answer = yemot(LEADER, ld_menu='3', ld_phone=ALICE, ld_member_menu='2')
assert 'סטטיסטיקה' in answer and 'דיווחים' in answer
assert 'דיווחה' in answer
for forbidden in ('dateH-', 'עונת יום', 'עונת לילה', '10:00'):
    assert forbidden not in answer, f'חושף {forbidden}'
ok('סטטיסטיקה מקריאה מספר דיווחים וותק, בלי תאריך שעה או עונה')

answer = yemot(LEADER, ld_menu='4')
assert 'ld_msg_target' in answer
assert 'להודעה לכל הקבוצה הקישי 1' in answer
ok('4 שואל למי ההודעה')

answer = yemot(LEADER, ld_menu='4', ld_msg_target='1')
assert 'ld_msg_rec' in answer and ',record,' in answer, answer
assert 'ivr2' in answer, answer
ok('הקלטה לכל הקבוצה — פקודת record עם נתיב קובץ')

answer = yemot(LEADER, ld_menu='4', ld_msg_target='2', ld_msg_phone=OUTSIDER)
assert 'אינו שייך' in answer
ok('הקלטה למספר מקבוצה אחרת נדחית')

answer = yemot(LEADER, ld_menu='4', ld_msg_target='2', ld_msg_phone=ALICE)
assert ',record,' in answer and 'שרה' in answer
ok('הקלטה אישית מציינת למי היא')

answer = yemot(LEADER, ld_menu='4', ld_msg_target='1', ld_msg_rec='001')
assert 'ההודעה נשמרה' in answer and 'go_to_folder=hangup' in answer
with app.app_context():
    recorded = GroupMessage.query.filter_by(kind='recording').all()
    assert len(recorded) == 1, recorded
    assert recorded[0].recording_path.startswith('ivr2:')
    assert recorded[0].target == 'group'
ok('אחרי ההקלטה נשמרת הודעה עם נתיב הקובץ')

# אותה שיחה שחוזרת לא יוצרת הודעה שנייה
yemot(LEADER, ld_menu='4', ld_msg_target='1', ld_msg_rec='001')
with app.app_context():
    assert GroupMessage.query.filter_by(kind='recording').count() == 1
ok('חזרה על אותה שיחה אינה יוצרת הודעה כפולה')

answer = yemot(BRACHA)
assert 'f-ivr2' in answer, answer
ok('ההקלטה מושמעת לבת הקבוצה כקובץ')


print('\n\nALL MESSAGE TESTS PASSED')
