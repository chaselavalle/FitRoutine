"""Workout catalog shared by validation, database seeding and the interface (REQ-5/6)."""

class Workout:
    def __init__(self, workout_id, name, supported_difficulties, category="cardio", description=""):
        self.workout_id = workout_id
        self.name = name
        self.supported_difficulties = supported_difficulties
        self.category = category
        self.description = description

    def supports(self, difficulty):
        return difficulty in self.supported_difficulties


WORKOUTS = [
    Workout(1, "Walking", ["beginner", "intermediate"], "cardio", "A simple walk to build a consistent routine."),
    Workout(2, "Strength training", ["beginner", "intermediate", "advanced"], "strength", "A session focused on resistance exercises."),
    Workout(3, "Interval running", ["intermediate", "advanced"], "cardio", "Alternate running intervals with recovery periods."),
    Workout(4, "Bodyweight circuit", ["beginner", "intermediate", "advanced"], "strength", "Plan a session using your own bodyweight."),
    Workout(5, "Cycling", ["beginner", "intermediate", "advanced"], "cardio", "An indoor or outdoor cycling session."),
    Workout(6, "Mobility flow", ["beginner", "intermediate"], "mobility", "Set aside time for controlled movement and mobility."),
    Workout(7, "Yoga", ["beginner", "intermediate", "advanced"], "mobility", "A session of poses, movement and breathing."),
    Workout(8, "Swimming", ["beginner", "intermediate", "advanced"], "cardio", "A pool session at your selected difficulty."),
    Workout(9, "Core training", ["beginner", "intermediate", "advanced"], "strength", "Plan exercises focused on your core."),
    Workout(10, "Rowing", ["intermediate", "advanced"], "cardio", "A rowing session for your weekly plan."),
    Workout(11, "Stretching", ["beginner", "intermediate"], "mobility", "Make room for a dedicated stretching session."),
    Workout(12, "Weightlifting", ["intermediate", "advanced"], "strength", "A dedicated session with free weights."),
]
