"""
ניהול קהילות וקבוצות — למנהל המערכת בלבד.

הקהילה היא החוליה העליונה בשרשרת ההגדרות, הקבוצה היא תת קבוצה באחריות רב
או מדריך זוגות, והמשתמשת משויכת לקבוצה אחת. ראה logic/minhagim.py ואת
שרשרת ההורשה ב-models.User.minhag_with_source.
"""
from flask import Blueprint, render_template, redirect, url_for, flash, request
from flask_login import login_required, current_user

from extensions import db
from models import (User, Community, LeaderGroup, MINHAG_FIELDS,
                    generate_join_code, normalize_phone)
from logic.minhagim import apply_minhag_form

communities_bp = Blueprint('communities', __name__)

SETTINGS_MODES = ('closed', 'open')


def admin_required(f):
    from functools import wraps

    @wraps(f)
    def decorated(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.is_admin:
            flash('אין לך הרשאה לעמוד זה', 'danger')
            return redirect(url_for('dashboard.index'))
        return f(*args, **kwargs)
    return decorated


@communities_bp.route('/admin/communities')
@login_required
@admin_required
def index():
    communities = Community.query.order_by(Community.name).all()
    unassigned = User.query.filter_by(group_id=None).order_by(User.phone).all()
    return render_template('communities.html', communities=communities,
                           unassigned=unassigned, minhag_fields=MINHAG_FIELDS)


@communities_bp.route('/admin/communities/create', methods=['POST'])
@login_required
@admin_required
def create_community():
    name = (request.form.get('name') or '').strip()
    if not name:
        flash('שם הקהילה חסר', 'danger')
        return redirect(url_for('communities.index'))
    if Community.query.filter_by(name=name).first():
        flash('קהילה בשם הזה כבר קיימת', 'danger')
        return redirect(url_for('communities.index'))

    mode = request.form.get('settings_mode')
    community = Community(
        name=name,
        settings_mode=mode if mode in SETTINGS_MODES else 'closed',
        notes=(request.form.get('notes') or '').strip() or None,
    )
    db.session.add(community)
    db.session.commit()
    flash(f'הקהילה {name} נוצרה ({community.mode_label})', 'success')
    return redirect(url_for('communities.index'))


@communities_bp.route('/admin/communities/<int:community_id>', methods=['POST'])
@login_required
@admin_required
def update_community(community_id):
    community = Community.query.get_or_404(community_id)

    mode = request.form.get('settings_mode')
    if mode in SETTINGS_MODES:
        community.settings_mode = mode
    if 'name' in request.form:
        name = (request.form.get('name') or '').strip()
        if name and name != community.name:
            if Community.query.filter_by(name=name).first():
                flash('קהילה בשם הזה כבר קיימת', 'danger')
                return redirect(url_for('communities.index'))
            community.name = name
    if 'notes' in request.form:
        community.notes = (request.form.get('notes') or '').strip() or None
    if 'active' in request.form:
        community.active = request.form.get('active') == '1'

    apply_minhag_form(community, request.form)
    db.session.commit()
    flash(f'הקהילה {community.name} עודכנה', 'success')
    return redirect(url_for('communities.index'))


@communities_bp.route('/admin/groups/create', methods=['POST'])
@login_required
@admin_required
def create_group():
    community = Community.query.get_or_404(
        int(request.form.get('community_id', 0)))
    name = (request.form.get('name') or '').strip()
    if not name:
        flash('שם הקבוצה חסר', 'danger')
        return redirect(url_for('communities.index'))

    group = LeaderGroup(
        community_id=community.id, name=name,
        join_code=generate_join_code(),
        notes=(request.form.get('notes') or '').strip() or None,
    )
    db.session.add(group)
    db.session.commit()
    flash(f'הקבוצה {name} נוצרה בקהילה {community.name}', 'success')
    return redirect(url_for('communities.index'))


@communities_bp.route('/admin/groups/<int:group_id>', methods=['POST'])
@login_required
@admin_required
def update_group(group_id):
    group = LeaderGroup.query.get_or_404(group_id)

    if 'name' in request.form:
        name = (request.form.get('name') or '').strip()
        if name:
            group.name = name
    if 'settings_mode' in request.form:
        mode = request.form.get('settings_mode')
        # ריק פירושו ירושה מהקהילה
        group.settings_mode = mode if mode in SETTINGS_MODES else None
    if 'notes' in request.form:
        group.notes = (request.form.get('notes') or '').strip() or None
    if 'active' in request.form:
        group.active = request.form.get('active') == '1'

    apply_minhag_form(group, request.form)
    db.session.commit()
    flash(f'הקבוצה {group.name} עודכנה', 'success')
    return redirect(url_for('communities.index'))


@communities_bp.route('/admin/groups/<int:group_id>/code', methods=['POST'])
@login_required
@admin_required
def regenerate_code(group_id):
    """קוד הצטרפות חדש לקבוצה. הקוד הישן מפסיק לעבוד מיד."""
    group = LeaderGroup.query.get_or_404(group_id)
    group.join_code = generate_join_code()
    db.session.commit()
    flash(f'קוד חדש לקבוצה {group.name}: {group.join_code}. '
          'הקוד הקודם אינו עובד יותר', 'success')
    return redirect(url_for('communities.index'))


@communities_bp.route('/admin/users/<int:user_id>/assign', methods=['POST'])
@login_required
@admin_required
def assign_user(user_id):
    """שיוך משתמשת לקבוצה, מינוי מדריך, וניקוי החרגות אישיות."""
    user = User.query.get_or_404(user_id)

    if 'group_id' in request.form:
        raw = request.form.get('group_id')
        if raw:
            group = LeaderGroup.query.get_or_404(int(raw))
            user.group_id = group.id
            flash(f'{user.name or user.phone} שויכה לקבוצה {group.name}',
                  'success')
        else:
            user.group_id = None
            flash(f'{user.name or user.phone} הוסרה מהקבוצה', 'success')

    if 'leads_group_id' in request.form:
        raw = request.form.get('leads_group_id')
        if raw:
            group = LeaderGroup.query.get_or_404(int(raw))
            user.leads_group_id = group.id
            flash(f'{user.name or user.phone} מונה למדריך של {group.name}',
                  'success')
        else:
            user.leads_group_id = None

    # החרגות אישיות שנשארו מהתקופה שלפני השיוך ימשיכו לגבור על הקבוצה,
    # ולכן יש כאן כפתור מפורש לנקות אותן
    if request.form.get('clear_overrides') == '1':
        for field in MINHAG_FIELDS:
            setattr(user, field + '_override', None)
        flash(f'ההחרגות האישיות של {user.name or user.phone} נוקו, '
              'וכל המנהגים יורשים כעת מהקבוצה', 'success')

    db.session.commit()
    return redirect(url_for('communities.index'))


@communities_bp.route('/admin/users/<int:user_id>/minhagim',
                      methods=['GET', 'POST'])
@login_required
@admin_required
def user_minhagim(user_id):
    """
    הגדרות והחרגות של משתמשת אחת, מצד המנהל.

    זה אותו דבר שמדריך עושה לבנות הקבוצה שלו ב-/leader/member, אלא שמנהל
    המערכת יכול לעשות אותו לכל משתמשת, גם כזו שאינה משויכת לאף קבוצה.
    """
    target = User.query.get_or_404(user_id)

    if request.method == 'POST':
        if request.form.get('clear_overrides') == '1':
            for field in MINHAG_FIELDS:
                setattr(target, field + '_override', None)
            db.session.commit()
            flash(f'ההחרגות של {target.name or target.phone} נוקו', 'success')
        else:
            changed = apply_minhag_form(target, request.form,
                                        suffix='_override')
            db.session.commit()
            flash(f'{len(changed)} הגדרות עודכנו' if changed
                  else 'לא השתנה דבר', 'success' if changed else 'info')
        return redirect(url_for('communities.user_minhagim', user_id=target.id))

    return render_template('admin_user_minhagim.html', target=target,
                           minhag_fields=MINHAG_FIELDS)
