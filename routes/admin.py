from datetime import datetime

from flask import (Blueprint, render_template, redirect, url_for,
                   flash, request)
from flask_login import login_required, current_user
from extensions import db
from models import User, PasswordReset
from logic.alerts import config_status, send_email
from logic.reports import build_users_report
from logic import appsettings, reset

admin_bp = Blueprint('admin', __name__)


def admin_required(f):
    from functools import wraps
    @wraps(f)
    def decorated(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.is_admin:
            flash('אין הרשאה לעמוד זה', 'danger')
            return redirect(url_for('dashboard.index'))
        return f(*args, **kwargs)
    return decorated


@admin_bp.route('/admin')
@login_required
@admin_required
def index():
    users = User.query.order_by(User.created_at.desc()).all()

    # בקשות איפוס עצמיות שממתינות למסירה. כל עוד אין ערוץ מסירה אוטומטי,
    # זו הדרך שהמנהל יודע שמישהי ביקשה קוד
    pending = [r for r in PasswordReset.query
               .filter_by(source='self', used_at=None)
               .order_by(PasswordReset.created_at.desc()).limit(20).all()
               if r.is_open]
    waiting = [(r, db.session.get(User, r.user_id)) for r in pending]
    return render_template('admin.html', users=users, waiting=waiting,
                           mail=config_status(),
                           auto_approve=appsettings.auto_approve_on())


@admin_bp.route('/admin/auto-approve', methods=['POST'])
@login_required
@admin_required
def toggle_auto_approve():
    """
    אישור אוטומטי זמני, לבדיקות.

    כשהוא פעיל, מספר חדש שמבקש להצטרף מאושר מיד וממשיך באותה שיחה
    להשלמת ההרשמה, במקום להמתין. ההפעלה מאשרת גם את כל מי שכבר ממתין,
    אחרת היו נשארים תלויים.

    זה פותח את המערכת לכל מי שיש לו קוד מדריך, ולכן המצב מוצג בבירור
    במסך ומיועד לכיבוי אחרי הבדיקות.
    """
    enabled = request.form.get('enabled') == '1'
    appsettings.set_auto_approve(enabled)

    approved = 0
    if enabled:
        for user in User.query.filter_by(is_approved=False).all():
            if user.status == 'rejected':
                continue
            user.is_approved = True
            approved += 1
        if approved:
            db.session.commit()

    if enabled:
        note = f', ואושרו {approved} בקשות שהמתינו' if approved else ''
        flash(f'אישור אוטומטי הופעל{note}. '
              'כל מספר חדש יאושר מיד — להשאיר רק לזמן הבדיקות', 'warning')
    else:
        flash('אישור אוטומטי כובה. בקשות חדשות ימתינו לאישור', 'success')
    return redirect(url_for('admin.index'))


@admin_bp.route('/admin/approve/<int:user_id>')
@login_required
@admin_required
def approve(user_id):
    user = User.query.get_or_404(user_id)
    user.is_approved = True
    # אישור מנקה דחייה קודמת, אחרת החשבון היה ממשיך להיראות נדחה בדוח
    user.rejected_at = None
    db.session.commit()
    flash(f'המשתמש {user.name or user.phone} אושר בהצלחה', 'success')
    return redirect(url_for('admin.index'))


@admin_bp.route('/admin/reject/<int:user_id>')
@login_required
@admin_required
def reject(user_id):
    user = User.query.get_or_404(user_id)
    user.is_approved = False
    user.rejected_at = datetime.utcnow()
    db.session.commit()
    flash(f'המשתמש {user.name or user.phone} נחסם', 'success')
    return redirect(url_for('admin.index'))


@admin_bp.route('/admin/delete/<int:user_id>')
@login_required
@admin_required
def delete(user_id):
    user = User.query.get_or_404(user_id)
    if user.id == current_user.id:
        flash('לא ניתן למחוק את החשבון המחובר', 'danger')
        return redirect(url_for('admin.index'))
    db.session.delete(user)
    db.session.commit()
    flash('המשתמש נמחק', 'success')
    return redirect(url_for('admin.index'))


@admin_bp.route('/admin/report')
@login_required
@admin_required
def view_report():
    """
    אותו דוח בדיוק, על המסך במקום במייל.

    הדוח נבנה מאותה build_users_report, ולכן מה שנראה כאן זהה למה שנשלח.
    זה מה שמאפשר לראות אותו גם בלי הגדרת SMTP, ובלי להמתין לדוח המתוזמן.
    """
    subject, body = build_users_report()
    return render_template('report.html', subject=subject, body=body,
                           mail=config_status())


@admin_bp.route('/admin/send-report')
@login_required
@admin_required
def send_report():
    """שולח את דוח המנויים במייל עכשיו, ומציג מה קרה בפועל."""
    subject, body = build_users_report()
    delivered, reason = send_email(subject, body)
    if delivered:
        flash(f'הדוח נשלח — {reason}', 'success')
    else:
        flash(f'הדוח לא נשלח: {reason}', 'danger')
    return redirect(url_for('admin.index'))


@admin_bp.route('/admin/users/<int:user_id>/reset-code', methods=['POST'])
@login_required
@admin_required
def issue_reset_code(user_id):
    """
    מפיק קוד איפוס ומציג אותו **פעם אחת**.

    הקוד נשמר מגובב בלבד, ולכן אי אפשר לראות אותו שוב. המנהל מוסר אותו
    למשתמשת, ועד שיתווסף ערוץ מסירה אוטומטי זו הדרך.
    """
    user = User.query.get_or_404(user_id)
    reset_request, code = reset.create(user, source='admin')
    if reset_request is None:
        flash('יותר מדי בקשות איפוס למספר הזה בשעה האחרונה', 'danger')
        return redirect(url_for('admin.index'))

    reset.deliver(user, reset_request, code, via='admin')
    flash(f'קוד איפוס ל{user.name or user.phone}: {code} — '
          f'תקף לחצי שעה, ומוצג פעם אחת בלבד', 'success')
    return redirect(url_for('admin.index'))
