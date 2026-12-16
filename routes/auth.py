from flask import (Blueprint, render_template, redirect, url_for, request,
                   flash, current_app)
from flask_login import login_user, logout_user, login_required
from extensions import db
from models import User, LeaderGroup, SUPER_ADMIN_PHONE, normalize_phone
from logic import locations, reset
from logic.pins import note_strength, validate_pin

auth_bp = Blueprint('auth', __name__)

@auth_bp.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        phone = normalize_phone(request.form['phone'])
        pin = request.form['pin'].strip()

        user = User.query.filter_by(phone=phone).first()
        if not user:
            user = User.query.filter_by(phone_husband=phone).first()

        # לבעל יכול להיות קוד משלו, ולכן האימות תלוי במספר שממנו נכנסו
        if user and user.check_pin_for(phone, pin):
            if not user.is_approved:
                if user.status == 'rejected':
                    flash('החשבון נחסם. נא לפנות למנהל המערכת.', 'danger')
                else:
                    flash('החשבון ממתין לאישור מנהל. נסה שוב מאוחר יותר.',
                          'danger')
                return render_template('login.html')
            if note_strength(user, pin, phone):
                db.session.commit()
            login_user(user)
            return redirect(url_for('dashboard.index'))

        flash('מספר טלפון או PIN שגויים', 'danger')
    return render_template('login.html')


@auth_bp.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        phone = normalize_phone(request.form['phone'])
        pin = request.form['pin'].strip()
        name = request.form.get('name', '').strip()
        join_code = (request.form.get('join_code') or '').strip()
        city = (request.form.get('city') or '').strip()

        valid, reason = validate_pin(pin, phone)
        if not valid:
            flash(reason, 'danger')
            return render_template('register.html', cities=locations.CITIES)

        if User.query.filter_by(phone=phone).first():
            flash('מספר טלפון כבר רשום במערכת', 'danger')
            return render_template('register.html', cities=locations.CITIES)

        # Super Admin — מאושר אוטומטית
        is_super = phone == SUPER_ADMIN_PHONE

        # קוד ההצטרפות משייך לקבוצה בלבד. האישור נשאר שלב נפרד
        group = None
        if join_code:
            group = LeaderGroup.query.filter_by(join_code=join_code,
                                                active=True).first()
            if group is None:
                flash('קוד ההצטרפות אינו מוכר', 'danger')
                return render_template('register.html', cities=locations.CITIES)
        elif not is_super:
            flash('נא להקיש את קוד ההצטרפות שקיבלת מהמדריך', 'danger')
            return render_template('register.html', cities=locations.CITIES)

        user = User(
            phone=phone,
            name=name,
            group_id=group.id if group else None,
            is_approved=is_super,
            is_admin=is_super
        )
        user.set_pin(pin)
        locations.apply_to(user, city)
        db.session.add(user)
        db.session.commit()

        if is_super:
            login_user(user)
            flash('ברוך הבא, מנהל!', 'success')
            return redirect(url_for('dashboard.index'))
        else:
            flash('נרשמת בהצלחה! החשבון ממתין לאישור מנהל.', 'info')
            return redirect(url_for('auth.login'))

    return render_template('register.html', cities=locations.CITIES)


@auth_bp.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('auth.login'))


# ===== איפוס קוד אישי =====
#
# התשובה לבקשה עצמית זהה בין אם המספר רשום ובין אם לא, אחרת אפשר היה למפות
# מי רשומה במערכת. ראה logic/reset.py.

SAME_ANSWER = ('אם המספר רשום במערכת, נשלחה בקשת איפוס. '
               'הקוד יימסר אליך בטלפון. אם לא קיבלת אותו תוך כמה דקות, '
               'נא לפנות למדריך הקבוצה.')


@auth_bp.route('/forgot', methods=['GET', 'POST'])
def forgot():
    """בקשת איפוס עצמית."""
    if request.method == 'POST':
        phone = normalize_phone(request.form.get('phone'))
        user = reset.find_user(phone)

        if user is not None:
            reset_request, code = reset.create(user, source='self')
            if reset_request is None:
                # חריגה מהקצב — התשובה עדיין זהה, כדי לא לגלות דבר
                current_app.logger.warning('forgot: rate limited')
            else:
                reset.deliver(user, reset_request, code, via='pending')

        flash(SAME_ANSWER, 'info')
        return redirect(url_for('auth.reset_pin'))

    return render_template('forgot.html')


@auth_bp.route('/reset', methods=['GET', 'POST'])
def reset_pin():
    """הקשת הקוד החד פעמי וקביעת קוד אישי חדש."""
    if request.method == 'POST':
        phone = normalize_phone(request.form.get('phone'))
        code = (request.form.get('code') or '').strip()
        new_pin = (request.form.get('new_pin') or '').strip()
        confirm = (request.form.get('new_pin2') or '').strip()

        user = reset.find_user(phone)
        if user is None:
            # אותה הודעה כמו קוד שגוי, כדי לא לגלות אם המספר רשום
            flash('הקוד שגוי או שאין בקשת איפוס פעילה', 'danger')
            return render_template('reset.html')

        valid, reason, _request = reset.verify(user, code)
        if not valid:
            flash(reason, 'danger')
            return render_template('reset.html')

        if new_pin != confirm:
            flash('הקודים שהוקשו אינם זהים', 'danger')
            return render_template('reset.html')

        strong, why = validate_pin(new_pin, user.phone)
        if not strong:
            flash(why, 'danger')
            return render_template('reset.html')

        reset.consume(_request, user, new_pin)
        flash('הקוד האישי עודכן. אפשר להיכנס איתו', 'success')
        return redirect(url_for('auth.login'))

    return render_template('reset.html')
