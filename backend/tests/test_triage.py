import pytest

from sca_core.triage import triage


@pytest.mark.parametrize(
    "kind, note, category, urgent",
    [
        ("drain", "Sand and plastic in the drain", "blocked by rubbish", False),
        ("drain", "The gutter is choked", "blocked", False),
        ("drain", "Gutter full of borla near the station", "blocked by rubbish", False),
        ("drain", "Silt everywhere after the rain", "blocked by sand or silt", False),
        ("drain", "Water in houses on Kinbu Rd, rising fast", "flooding now", True),
        ("drain", "Drain slab broken, children walk here", "broken or open cover", True),
        ("bin", "Bin overflowing since morning", "overflowing bin", False),
        ("bin", "Not collected for a week, rats everywhere", "not collected", False),
        ("bin", "People dumping at the roadside", "illegal dumping", False),
        ("burning", "Someone burning tyres, smoke near the school", "tyres or plastic burning", True),
        ("burning", "Burning borla behind the stalls", "waste burning", False),
        ("drain", "", None, False),
        ("bin", "Please come and see", None, False),
    ],
)
def test_triage(kind, note, category, urgent):
    assert triage(kind, note) == (category, urgent)


def test_whole_words_only():
    # "fireplace" is not "fire"; "Overflowing" matches in any case.
    assert triage("burning", "old fireplace") == (None, False)
    assert triage("bin", "OVERFLOWING!!") == ("overflowing bin", False)
