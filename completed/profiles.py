LEVELS = ["beginner", "intermediate", "advanced"]


class Profile:
    def __init__(self, display_name, fitness_level, fitness_goal):
        self.display_name = display_name
        self.fitness_level = fitness_level
        self.fitness_goal = fitness_goal

    def validate(self):
        errors = {}
        if not self.display_name.strip():
            errors["display_name"] = "Display name is required."
        if not self.fitness_level:
            errors["fitness_level"] = "Fitness level is required."
        elif self.fitness_level not in LEVELS:
            errors["fitness_level"] = "Choose beginner, intermediate, or advanced."
        if not self.fitness_goal.strip():
            errors["fitness_goal"] = "Fitness goal is required."
        return errors
