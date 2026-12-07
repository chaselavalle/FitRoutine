class Workout:
    def __init__(self, workout_id, name, supported_difficulties):
        self.workout_id = workout_id
        self.name = name
        self.supported_difficulties = supported_difficulties

    def supports(self, difficulty):
        return difficulty in self.supported_difficulties


WORKOUTS = [
    Workout(1, "Walking", ["beginner", "intermediate"]),
    Workout(2, "Strength training", ["beginner", "intermediate", "advanced"]),
    Workout(3, "Interval running", ["intermediate", "advanced"]),
]
