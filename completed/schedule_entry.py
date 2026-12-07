from profiles import LEVELS

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


class ScheduleEntry:
    def __init__(self, day, workout_id, difficulty):
        self.day = day
        self.workout_id = workout_id
        self.difficulty = difficulty

    def validate(self, workouts):
        errors = {}
        if self.day not in DAYS:  # B1: invalid day; false path: valid day
            errors["day"] = "Choose Monday through Sunday."
        workout = workouts.get(self.workout_id)
        if workout is None:  # B2: missing workout; false path: workout found
            errors["workout"] = "Choose an available workout."
        if not self.difficulty:
            errors["difficulty"] = "Difficulty is required."
        elif self.difficulty not in LEVELS or (workout is not None and not workout.supports(self.difficulty)):  # B3: unsupported; false path: supported
            errors["difficulty"] = "Choose a difficulty supported by this workout."
        return errors
