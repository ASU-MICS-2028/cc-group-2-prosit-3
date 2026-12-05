"""Sorting citizen reports: a category and an "urgent" flag from the report's note.

A keyword baseline (version "triage-rule-0") until Clifford's text model
replaces it (brief week 2: NLP for citizen complaint analysis). It knows how
people in Accra write about these problems: "gutter" for drain, "choked" for
blocked, "borla" for rubbish.
"""

import re

VERSION = "triage-rule-0"

# (category, words). Checked in order; the first match wins.
CATEGORIES: dict[str, list[tuple[str, list[str]]]] = {
    "drain": [
        ("flooding now", ["flood", "flooding", "overflow", "overflowing", "water everywhere", "water in", "submerged"]),
        ("blocked by rubbish", ["plastic", "rubbish", "borla", "litter", "bottles", "sachet", "waste", "refuse"]),
        ("blocked by sand or silt", ["sand", "silt", "mud", "soil", "sediment"]),
        ("broken or open cover", ["cover", "slab", "broken", "open drain", "hole", "collapsed"]),
        ("blocked", ["blocked", "choked", "clogged", "stuck", "not flowing", "stagnant"]),
    ],
    "bin": [
        ("illegal dumping", ["dumping", "dumped", "dump site", "roadside"]),
        ("overflowing bin", ["overflow", "overflowing", "full", "spilling", "pouring"]),
        ("not collected", ["not collected", "no collection", "days", "week", "never came", "uncollected"]),
        ("smell or pests", ["smell", "stink", "flies", "rats", "maggots"]),
    ],
    "burning": [
        (
            "tyres or plastic burning",
            ["tyre", "tyres", "tire", "tires", "plastic", "plastics", "rubber", "cable", "cables"],
        ),
        ("waste burning", ["burn", "burning", "fire", "smoke", "borla"]),
    ],
}

URGENT = [
    "water in house", "water in houses", "water in our", "entering house", "inside house", "rising fast",
    "children", "child", "trapped", "people stuck", "car stuck", "big fire", "spreading", "school",
    "hospital", "clinic", "can't breathe", "cannot breathe", "asthma",
]  # fmt: skip


def _has(text: str, phrase: str) -> bool:
    return re.search(r"\b" + re.escape(phrase) + r"\b", text) is not None


def triage(kind: str, note: str) -> tuple[str | None, bool]:
    """(category, urgent). Category is None when no keyword matches."""
    text = " ".join(note.lower().replace("\u2019", "'").split())  # curly apostrophe from phone keyboards
    category = next(
        (name for name, words in CATEGORIES.get(kind, []) if any(_has(text, w) for w in words)),
        None,
    )
    urgent = any(_has(text, w) for w in URGENT) or category == "flooding now"
    return category, urgent
