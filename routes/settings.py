from flask import Blueprint, render_template, redirect, url_for, flash, request
from flask_login import login_required, current_user
from extensions import db
from models import User, MINHAG_FIELDS, normalize_phone
from logic.minhagim import apply_minhag_form
from logic import locations
from logic.pins import validate_pin

settings_bp = Blueprint('settings', __name__)


def _view():
    """מה שמסך ההגדרות צריך מעבר ל-current_user."""
    return {'cities': locations.CITIES,
            'city_key': locations.key_for_user(current_user)}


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
                return render_template('settings.html', **_view())
            existing2 = User.query.filter_by(phone=phone_husband).first()
            if existing2 and existing2.id != current_user.id:
                flash('מספר זה כבר רשום כמספר ראשי', 'danger')
                return render_template('settings.html', **_view())
            current_user.phone_husband = phone_husband
        elif 'phone_husband' in request.form:
            # הוזן במפורש כריק — הסרת המספר, ואיתו הקוד הנפרד שלו
            current_user.phone_husband = None
            current_user.set_pin_husband(None)

        # שינוי קודים — לאישה ולבעל בנפרד. שדה ריק פירושו "אל תשנה"
        new_pin = request.form.get('new_pin', '').strip()
        if new_pin:
            valid, reason = validate_pin(new_pin, current_user.phone)
            if not valid:
                flash(reason, 'danger')
                return render_template('settings.html', **_view())
            current_user.set_pin(new_pin)

        new_pin_husband = request.form.get('new_pin_husband', '').strip()
        if new_pin_husband:
            valid, reason = validate_pin(new_pin_husband,
                                         current_user.phone_husband)
            if not valid:
                flash(f'קוד הבעל: {reason}', 'danger')
                return render_template('settings.html', **_view())
            if not phone_husband:
                flash('כדי לקבוע קוד לבעל יש להזין קודם את מספר הטלפון שלו', 'danger')
                return render_template('settings.html', **_view())
            current_user.set_pin_husband(new_pin_husband)

        # ביטול הקוד הנפרד — חזרה לקוד משותף לשני המספרים
        if 'clear_pin_husband' in request.form:
            current_user.set_pin_husband(None)

        # שדה שאינו בטופס אינו אמור למחוק ערך קיים
        if 'name' in request.form:
            current_user.name = request.form.get('name', '').strip()
        # עד כאן נשמר שם העיר בלבד, בלי הקואורדינטות — ולכן מי שכתבה
        # חיפה נשארה עם הזמנים של ירושלים, והעונה חושבה לפי העיר הלא נכונה
        locations.apply_to(current_user, request.form.get('city', ''))
        current_user.use_auto_times = 'use_auto_times' in request.form
        current_user.custom_hanetz = request.form.get('custom_hanetz') or None
        current_user.custom_shkia = request.form.get('custom_shkia') or None
        # בקהילה סגורה רק המדריך קובע מנהגים
        if current_user.can_edit_minhagim:
            apply_minhag_form(current_user, request.form,
                              suffix='_override')
        elif any(f in request.form for f in MINHAG_FIELDS):
            flash('המנהגים נקבעים על ידי המדריך של הקבוצה ואינם ניתנים '
                  'לשינוי עצמי', 'danger')

        current_user.reminder_hours_before = int(
            request.form.get('reminder_hours_before', 12))
        db.session.commit()
        flash('הגדרות נשמרו בהצלחה', 'success')
        return redirect(url_for('settings.settings'))
    return render_template('settings.html', **_view())
