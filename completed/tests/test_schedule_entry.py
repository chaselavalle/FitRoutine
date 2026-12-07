import pytest
from schedule_entry import ScheduleEntry
from workout import Workout


@pytest.mark.parametrize("day, expected", [
    ("", {"day": "Choose Monday through Sunday."}),
    ("Monday", {}),
    ("Sunday", {}),
    ("Funday", {"day": "Choose Monday through Sunday."}),
], ids=["empty_day", "Monday", "Sunday", "TC07_invalid_day"])
def test_schedule_day_boundaries(day, expected):
    # arrange
    workouts = {1: Workout(1, "Walking", ["beginner"])}
    entry = ScheduleEntry(day, 1, "beginner")
    # act
    result = entry.validate(workouts)
    # assert
    assert result == expected


def test_TC08_schedule_rejects_missing_workout():
    # arrange
    entry = ScheduleEntry("Monday", 999, "beginner")
    # act
    result = entry.validate({})
    # assert
    assert result == {"workout": "Choose an available workout."}


def test_TC09_schedule_rejects_unsupported_difficulty():
    # arrange
    workouts = {1: Workout(1, "Walking", ["beginner"])}
    entry = ScheduleEntry("Monday", 1, "advanced")
    # act
    result = entry.validate(workouts)
    # assert
    assert result == {"difficulty": "Choose a difficulty supported by this workout."}
