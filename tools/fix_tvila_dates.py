"""
תיקון tvila_date ברשומות קיימות.

עד לתיקון, calc_tvila שמר את היום הלועזי השמיני אחרי ההפסק, בעוד ליל
הטבילה נופל בערבו של היום השביעי. רשומות שנשמרו לפני התיקון מחזיקות ערך
מאוחר ביום אחד, וכל תזכורת שתיבנה עליהן תאחר.

הרצה — דוח בלבד, בלי לשנות דבר:

    python tools/fix_tvila_dates.py

ואחרי שבדקת את הדוח:

    python tools/fix_tvila_dates.py --apply
"""
import os
import sys
from datetime import timedelta

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT)

from main import create_app                                   # noqa: E402
from extensions import db                                      # noqa: E402
from models import Veeset, User                                # noqa: E402

APPLY = '--apply' in sys.argv


def main():
    app = create_app()
    with app.app_context():
        rows = Veeset.query.filter(Veeset.hefsek_date.isnot(None),
                                   Veeset.tvila_date.isnot(None))\
                           .order_by(Veeset.user_id, Veeset.gregorian_date).all()

        print(f'נבדקו {len(rows)} רשומות עם הפסק טהרה ותאריך טבילה')
        print()

        wrong = []
        for veeset in rows:
            correct = veeset.hefsek_date + timedelta(days=7)
            if veeset.tvila_date != correct:
                wrong.append((veeset, correct))

        if not wrong:
            print('אין מה לתקן — כל הרשומות כבר נכונות.')
            return

        print(f'{len(wrong)} רשומות עם תאריך טבילה שגוי:')
        print()
        print(f'{"משתמשת":<10} {"ראייה":<12} {"הפסק":<12} {"שמור":<12} {"נכון":<12} הפרש')
        for veeset, correct in wrong:
            user = db.session.get(User, veeset.user_id)
            who = (user.name or user.phone) if user else str(veeset.user_id)
            delta = (veeset.tvila_date - correct).days
            print(f'{who[:9]:<10} {str(veeset.gregorian_date):<12} '
                  f'{str(veeset.hefsek_date):<12} {str(veeset.tvila_date):<12} '
                  f'{str(correct):<12} {delta:+d} ימים')
        print()

        if not APPLY:
            print('זהו דוח בלבד. לא שונה דבר.')
            print('להחלת התיקון: python tools/fix_tvila_dates.py --apply')
            return

        for veeset, correct in wrong:
            veeset.tvila_date = correct
        db.session.commit()
        print(f'תוקנו {len(wrong)} רשומות.')


if __name__ == '__main__':
    main()
