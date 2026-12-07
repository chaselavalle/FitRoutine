"""Transparent goal matching for REQ-10 (an extension to the original SRS).

Suggestions help choose from the catalog; they do not prescribe a training plan.
"""
import re

GOAL_RULES = (
    ('strength', r'\b(strength|stronger|strong|muscle|muscles|muscular|weightlifting|bulk|bulking|resistance)\b', 'strength'),
    ('cardio', r'\b(cardio|endurance|stamina|running|run|marathon|5k|10k|cycling|swimming)\b', 'cardio'),
    ('weight management', r'\b(weight loss|lose weight|losing weight|fat loss|burn fat|slim|slimming|lean|weight management)\b', 'cardio'),
    ('mobility', r'\b(mobility|flexibility|flexible|stretch|stretching|yoga|balance)\b', 'mobility'),
)


def recommend_workouts(goal, level, workouts, limit=3):
    """Return at most `limit` unique, level-compatible matches and an explanation.

    Multiple recognized goals receive one match each before repeats. Unknown
    free-text goals receive a varied selection with an explicit fallback label.
    Catalog order breaks ties, so results remain stable between page loads.
    """
    normalized = ' '.join(re.findall(r'[a-z0-9]+', goal.casefold()))
    labels = {}
    for label, pattern, category in GOAL_RULES:
        if re.search(pattern, normalized):
            labels.setdefault(category, []).append(label)
    categories = list(labels) if labels else ['strength', 'cardio', 'mobility']
    eligible = [w for w in workouts if w.supports(level) and w.category in categories]
    ordered = []
    while eligible and len(ordered) < max(0, limit):
        for category in categories:
            match = next((w for w in eligible if w.category == category), None)
            if match is not None:
                eligible.remove(match)
                reason = (f"Matches your {' and '.join(labels[category])} goal and supports your {level} level."
                          if labels else f"A general {category} option that supports your {level} level.")
                ordered.append({'workout': match, 'reason': reason, 'difficulty': level})
                if len(ordered) >= max(0, limit):
                    break
    summary = ('Matched goal: ' + ', '.join(label for values in labels.values() for label in values) + '.'
               if labels else 'Your goal did not match a supported category. Here are general options for your level. Try words such as strength, endurance, weight loss, or flexibility for closer matches.')
    if not ordered:
        summary += ' No matching workouts support your level. Browse the full catalog for other options.'
    return ordered, summary
