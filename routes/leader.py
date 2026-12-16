"""
מסכי המדריך — רב או מדריך זוגות שאחראי על קבוצה אחת.

המדריך רואה את ההגדרות ואת סטטיסטיקת השימוש של בנות הקבוצה, ואינו רואה
ראיות, ימי פרישה, הפסק טהרה או הריון. ראה logic/reports.member_stats.

כל פעולה כאן מוגבלת לקבוצה שהמשתמש הזה מדריך, לפי leads_group_id.
"""
from functools import wraps

from flask import (Blueprint, render_template, redirect, url_for, flash,
                   request, abort)
from flask_login import login_required, current_user

from extensions import db
from models import (User, LeaderGroup, GroupMessage, MINHAG_FIELDS,
                    normalize_phone)
from logic.minhagim import apply_minhag_form
from logic.reports import member_stats
from logic import messages, reset

leader_bp = Blueprint('leader', __name__)


def leader_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not current_user.is_authenticated:
            return redirect(url_for('auth.login'))
        # מנהל מערכת מגיע לקבוצות דרך מסך הקהילות, לא דרך כאן
        if not current_user.is_leader:
            flash('העמוד הזה מיועד למדריכי קבוצות', 'danger')
            return redirect(url_for('dashboard.index'))
        return f(*args, **kwargs)
    return decorated


def _my_group():
    group = LeaderGroup.query.get(current_user.leads_group_id)
    if group is None:
        abort(404)
    return group


def _my_member(user_id):
    """משתמשת מהקבוצה שאני מדריך, או 404. לא מציצים לקבוצות אחרות."""
    group = _my_group()
    member = User.query.filter_by(id=user_id, group_id=group.id).first()
    if member is None:
        abort(404)
    return member


@leader_bp.route('/leader')
@login_required
@leader_required
def index():
    group = _my_group()
    members = User.query.filter_by(group_id=group.id)\
                        .order_by(User.name, User.phone).all()
    sent = messages.recent_for_group(group)
    return render_template('leader.html', group=group,
                           community=group.community, members=members,
                           stats=member_stats(members),
                           sent=sent,
                           heard=lambda m: messages.heard_count(m),
                           audience=lambda m: messages.audience_count(m),
                           minhag_fields=MINHAG_FIELDS)


@leader_bp.route('/leader/group', methods=['POST'])
@login_required
@leader_required
def update_group():
    """הגדרות הקבוצה כולה."""
    group = _my_group()
    changed = apply_minhag_form(group, request.form)
    if 'notes' in request.form:
        group.notes = (request.form.get('notes') or '').strip() or None
    db.session.commit()

    if changed:
        flash(f'הגדרות הקבוצה עודכנו ({len(changed)} מנהגים)', 'success')
        flash('השינוי חל על כל בנות הקבוצה, חוץ ממי שיש לה החרגה אישית',
              'info')
    else:
        flash('לא השתנה דבר בהגדרות הקבוצה', 'info')
    return redirect(url_for('leader.index'))


@leader_bp.route('/leader/member/<int:user_id>', methods=['GET', 'POST'])
@login_required
@leader_required
def member(user_id):
    """החרגת יחיד — הגדרות אישיות שגוברות על הקבוצה."""
    target = _my_member(user_id)

    if request.method == 'POST':
        if request.form.get('clear_overrides') == '1':
            for field in MINHAG_FIELDS:
                setattr(target, field + '_override', None)
            db.session.commit()
            flash(f'ההחרגות של {target.name or target.phone} נוקו, '
                  'והמנהגים יורשים כעת מהקבוצה', 'success')
            return redirect(url_for('leader.index'))

        changed = apply_minhag_form(target, request.form, suffix='_override')
        db.session.commit()
        if changed:
            flash(f'ההגדרות של {target.name or target.phone} עודכנו', 'success')
        else:
            flash('לא השתנה דבר', 'info')
        return redirect(url_for('leader.index'))

    group = _my_group()
    return render_template('leader_member.html', target=target, group=group,
                           community=group.community,
                           stats=member_stats([target])[target.id],
                           minhag_fields=MINHAG_FIELDS)


@leader_bp.route('/leader/find', methods=['POST'])
@login_required
@leader_required
def find_member():
    """איתור בת קבוצה לפי מספר טלפון, כמו בשלוחה הטלפונית."""
    phone = normalize_phone(request.form.get('phone'))
    group = _my_group()
    target = User.query.filter_by(phone=phone, group_id=group.id).first()
    if target is None:
        target = User.query.filter_by(phone_husband=phone,
                                      group_id=group.id).first()
    if target is None:
        flash(f'המספר {phone} אינו שייך לאף בת בקבוצה שלך', 'danger')
        return redirect(url_for('leader.index'))
    return redirect(url_for('leader.member', user_id=target.id))


@leader_bp.route('/leader/member/<int:user_id>/reset-code', methods=['POST'])
@login_required
@leader_required
def issue_reset_code(user_id):
    """קוד איפוס לבת קבוצה, מוצג פעם אחת בלבד."""
    target = _my_member(user_id)
    reset_request, code = reset.create(target, source='leader')
    if reset_request is None:
        flash('יותר מדי בקשות איפוס למספר הזה בשעה האחרונה', 'danger')
        return redirect(url_for('leader.member', user_id=target.id))

    reset.deliver(target, reset_request, code, via='leader')
    flash(f'קוד איפוס ל{target.name or target.phone}: {code} — '
          f'תקף לחצי שעה, ומוצג פעם אחת בלבד', 'success')
    return redirect(url_for('leader.member', user_id=target.id))


@leader_bp.route('/leader/message', methods=['POST'])
@login_required
@leader_required
def send_message():
    """
    הודעת טקסט לקבוצה או למשתמשת אחת.

    היא נשמעת לנמענת בשיחה הבאה שלה לשלוחה, מוקראת ב-TTS, ואז מסומנת
    כנשמעה. אין כאן ערוץ חיצוני ואין עלות.
    """
    group = _my_group()
    body = (request.form.get('body') or '').strip()
    if not body:
        flash('ההודעה ריקה', 'danger')
        return redirect(url_for('leader.index'))

    target_user = None
    phone = normalize_phone(request.form.get('phone'))
    if request.form.get('target') == 'user':
        if not phone:
            flash('נא להקיש מספר טלפון להודעה אישית', 'danger')
            return redirect(url_for('leader.index'))
        target_user = User.query.filter_by(phone=phone,
                                           group_id=group.id).first()
        if target_user is None:
            target_user = User.query.filter_by(phone_husband=phone,
                                               group_id=group.id).first()
        if target_user is None:
            flash(f'המספר {phone} אינו שייך לאף בת בקבוצה שלך', 'danger')
            return redirect(url_for('leader.index'))

    message = messages.create(group, current_user, target_user=target_user,
                              kind='text', body=body)
    flash(f'ההודעה נשמרה ותישמע ל{message.target_label} '
          'בשיחה הבאה שלה לשלוחה', 'success')
    return redirect(url_for('leader.index'))


@leader_bp.route('/leader/message/<int:message_id>/stop', methods=['POST'])
@login_required
@leader_required
def stop_message(message_id):
    """מפסיק הודעה שעוד לא נשמעה על ידי כולן."""
    group = _my_group()
    message = GroupMessage.query.filter_by(id=message_id,
                                           group_id=group.id).first_or_404()
    message.active = False
    db.session.commit()
    flash('ההודעה הופסקה ולא תישמע יותר', 'success')
    return redirect(url_for('leader.index'))
