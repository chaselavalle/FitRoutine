import pytest
from workout import Workout


@pytest.mark.parametrize("difficulty", ["beginner", "intermediate", "advanced"])
def test_workout_accepts_each_supported_difficulty(difficulty):
    # arrange
    workout = Workout(1, "Strength training", ["beginner", "intermediate", "advanced"])
    # act
    result = workout.supports(difficulty)
    # assert
    assert result is True


def test_workout_rejects_unsupported_difficulty():
    # arrange
    workout = Workout(1, "Walking", ["beginner", "intermediate"])
    # act
    result = workout.supports("advanced")
    # assert
    assert result is False
