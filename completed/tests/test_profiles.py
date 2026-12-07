import pytest
from profiles import Profile


@pytest.mark.parametrize("name, expected", [
    ("", {"display_name": "Display name is required."}),
    (" ", {"display_name": "Display name is required."}),
    ("C", {}),
], ids=["TC01_empty", "TC03_whitespace", "TC02_one_character"])
def test_profile_name_required_boundary(name, expected):
    # arrange
    profile = Profile(name, "beginner", "Fitness")
    # act
    result = profile.validate()
    # assert
    assert result == expected


def test_profile_rejects_unknown_fitness_level():
    # arrange
    profile = Profile("Chase", "expert", "Fitness")
    # act
    result = profile.validate()
    # assert
    assert result == {"fitness_level": "Choose beginner, intermediate, or advanced."}


def test_TC04_profile_reports_all_missing_fields():
    # arrange
    profile = Profile("", "", "")
    # act
    result = profile.validate()
    # assert
    assert result == {
        "display_name": "Display name is required.",
        "fitness_level": "Fitness level is required.",
        "fitness_goal": "Fitness goal is required.",
    }
