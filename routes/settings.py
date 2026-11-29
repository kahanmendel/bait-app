from flask import Blueprint, render_template, redirect, url_for, flash, request
from flask_login import login_required, current_user
from extensions import db
from models import User, MINHAG_FIELDS, normalize_phone

settings_bp = Blueprint('settings', __name__)


def apply_minhag_form(user, form):
    """
    מחיל את בחירות המנהגים מהטופס על ההחרגות האישיות.

    הערך 'inherit' מנקה את ההחרגה, וההגדרה חוזרת לירושה מהקבוצה ומהקהילה.
    שדה שאינו מופיע בטופס אינו משנה דבר — עד כאן הכתיבה הייתה
    "המנהג דלוק אם הוא בטופס", ולכן minhag_haflagah_aruka ו
    minhag_yemei_sfira, ששניהם לא היו במסך בכלל, התאפסו בשקט בכל שמירה.
    """
    changed = []
    for field in MINHAG_FIELDS:
        if field not in form:
            continue
        raw = (form.get(field) or '').strip()
        if raw == 'inherit':
            value = None
        elif field == 'minhag_yemei_sfira':
            if raw not in ('ashkenaz', 'beit_yosef'):
                continue
            value = raw
        else:
            if raw not in ('0', '1'):
                continue
            value = raw == '1'
        if getattr(user, field + '_override') != value:
            changed.append(field)
        setattr(user, field + '_override', value)
    return changed

@settings_bp.route('/settings', methods=['GET', 'POST'])
@login_required
def settings():
    if request.method == 'POST':
        # מספרי טלפון
        phone_husband = normalize_phone(request.form.get('phone_husband'))

        # בדיקה שמספר הבעל לא שייך למשתמש אחר
        if phone_husband:
            existing = User.query.filter_by(phone_husband=phone_husband).first()
            if existing and existing.id != current_user.id:
                flash('מספר הבעל כבר רשום למשתמש אחר', 'danger')
                return render_template('settings.html')
            existing2 = User.query.filter_by(phone=phone_husband).first()
            if existing2 and existing2.id != current_user.id:
                flash('מספר זה כבר רשום כמספר ראשי', 'danger')
                return render_template('settings.html')
            current_user.phone_husband = phone_husband
        elif 'phone_husband' in request.form:
            # הוזן במפורש כריק — הסרת המספר, ואיתו הקוד הנפרד שלו
            current_user.phone_husband = None
            current_user.set_pin_husband(None)

        # שינוי קודים — לאישה ולבעל בנפרד. שדה ריק פירושו "אל תשנה"
        new_pin = request.form.get('new_pin', '').strip()
        if new_pin:
            if len(new_pin) < 4:
                flash('הקוד חייב להיות לפחות 4 ספרות', 'danger')
                return render_template('settings.html')
            current_user.set_pin(new_pin)

        new_pin_husband = request.form.get('new_pin_husband', '').strip()
        if new_pin_husband:
            if len(new_pin_husband) < 4:
                flash('קוד הבעל חייב להיות לפחות 4 ספרות', 'danger')
                return render_template('settings.html')
            if not phone_husband:
                flash('כדי לקבוע קוד לבעל יש להזין קודם את מספר הטלפון שלו', 'danger')
                return render_template('settings.html')
            current_user.set_pin_husband(new_pin_husband)

        # ביטול הקוד הנפרד — חזרה לקוד משותף לשני המספרים
        if 'clear_pin_husband' in request.form:
            current_user.set_pin_husband(None)

        # שדה שאינו בטופס אינו אמור למחוק ערך קיים
        if 'name' in request.form:
            current_user.name = request.form.get('name', '').strip()
        current_user.location_name = request.form.get('location_name', 'ירושלים')
        current_user.use_auto_times = 'use_auto_times' in request.form
        current_user.custom_hanetz = request.form.get('custom_hanetz') or None
        current_user.custom_shkia = request.form.get('custom_shkia') or None
        # בקהילה סגורה רק המדריך קובע מנהגים
        if current_user.can_edit_minhagim:
            apply_minhag_form(current_user, request.form)
        elif any(f in request.form for f in MINHAG_FIELDS):
            flash('המנהגים נקבעים על ידי המדריך של הקבוצה ואינם ניתנים '
                  'לשינוי עצמי', 'danger')

        current_user.reminder_hours_before = int(
            request.form.get('reminder_hours_before', 12))
        db.session.commit()
        flash('הגדרות נשמרו בהצלחה', 'success')
        return redirect(url_for('settings.settings'))
    return render_template('settings.html')
