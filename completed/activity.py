"""REQ-12 / UC-3: completed activity records and progress totals."""
from datetime import date, timedelta
import re


def validate_activity(values, workouts, today=None):
    today = today or date.today()
    errors = {}
    cleaned = {}
    try:
        workout_id = int(values.get('workout_id', ''))
        if workout_id not in workouts:
            raise ValueError
        cleaned['workout_id'] = workout_id
    except (ValueError, TypeError):
        errors['workout_id'] = 'Choose an available workout.'
    raw_date = values.get('performed_on', '')
    try:
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', raw_date):
            raise ValueError
        performed = date.fromisoformat(raw_date)
        if performed > today:
            raise ValueError
        cleaned['performed_on'] = performed.isoformat()
    except (ValueError, TypeError):
        errors['performed_on'] = 'Choose a valid activity date that is today or earlier.'
    for field, maximum, optional in [('duration_minutes', 1440, False), ('estimated_calories', 20000, True)]:
        raw = values.get(field, '').strip()
        if optional and not raw:
            cleaned[field] = None
            continue
        try:
            if not re.fullmatch(r'[0-9]+', raw):
                raise ValueError
            number = int(raw)
            if not (0 if optional else 1) <= number <= maximum:
                raise ValueError
            cleaned[field] = number
        except (ValueError, TypeError):
            errors[field] = ('Enter a whole number from 0 to 20000 kcal, or leave blank.' if optional
                             else 'Enter a whole number from 1 to 1440 minutes.')
    notes = values.get('notes', '').strip()
    if len(notes) > 500:
        errors['notes'] = 'Keep notes to 500 characters or fewer.'
    cleaned['notes'] = notes
    return cleaned, errors


def period_start(period, today=None):
    today = today or date.today()
    if period == 'week':
        return (today - timedelta(days=today.weekday())).isoformat()
    if period == 'month':
        return today.replace(day=1).isoformat()
    if period == 'all':
        return '0001-01-01'
    raise ValueError('Choose week, month, or all.')


def summarize_activities(records):
    known = [r['estimated_calories'] for r in records if r['estimated_calories'] is not None]
    return {'count': len(records), 'minutes': sum(r['duration_minutes'] for r in records),
            'calories': sum(known) if known else None, 'calorie_count': len(known)}
