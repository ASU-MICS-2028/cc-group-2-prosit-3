"""Sort citizen reports: what is the problem, and how urgent?

Citizens describe problems in their own words, in English, Ghanaian Pidgin or a
mix with Twi/Ga words ("the gutter don choke", "borla full everywhere",
"dem dey burn rubbish"). Officers should not have to read every note to find
the urgent ones.

Model: TF-IDF on character n-grams (pieces of 2-5 letters, which copes with
spelling variations and mixed languages) + logistic regression. Two small
classifiers: category (drain / bin / burning / other) and urgency (high / normal).

Training data: we have no real reports yet, so the notes are generated from
templates written to sound like real messages (see ``TEMPLATES``). To avoid
fooling ourselves, the test set uses templates the model never saw. Once
real reports arrive, officers' corrections become new training data.
"""
from __future__ import annotations

import random
from dataclasses import dataclass

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, f1_score
from sklearn.pipeline import FeatureUnion, Pipeline

PLACES = ["Kinbu Rd", "Okaishie", "the lorry station", "Kojo Thompson Rd", "Lagos Ave", "Boundary Rd",
          "the market square", "near the fish section", "behind A&C Mall", "Mensah Wood St", "our junction",
          "the school", "the chop bar", "the clinic"]

# (template, category, urgency). {p} = a place.
TEMPLATES: list[tuple[str, str, str]] = [
    # drains
    ("The gutter at {p} is choked with plastic", "drain", "normal"),
    ("gutter don choke for {p}, water no dey pass", "drain", "normal"),
    ("Drain near {p} full of sand and rubbish", "drain", "normal"),
    ("water is not flowing in the drain by {p}", "drain", "normal"),
    ("the culvert at {p} is blocked", "drain", "normal"),
    ("Water is entering shops at {p}, the drain is overflowing", "drain", "high"),
    ("flood dey come for {p}, gutter full", "drain", "high"),
    ("drain overflowing onto the road at {p}, cars cannot pass", "drain", "high"),
    ("Children playing near open drain at {p}, water is rising fast", "drain", "high"),
    ("nsuo aba {p}, gutter no dey drain", "drain", "high"),
    ("silt in the gutter at {p} since last week", "drain", "normal"),
    ("bad smell from blocked drain {p}", "drain", "normal"),
    ("mosquitoes breeding in stagnant gutter water at {p}", "drain", "normal"),
    ("the drain cover is broken and the gutter is full at {p}", "drain", "normal"),
    ("road flooded at {p}, people are stuck", "drain", "high"),
    ("gutter water dey enter house for {p}", "drain", "high"),
    ("plastic bottles blocking the drain at {p}", "drain", "normal"),
    # bins
    ("The bin at {p} is full", "bin", "normal"),
    ("borla full everywhere for {p}", "bin", "normal"),
    ("Rubbish bin overflowing at {p}, nobody has collected it", "bin", "normal"),
    ("dustbin don full for {p} since morning", "bin", "normal"),
    ("trash all over the ground near {p}", "bin", "normal"),
    ("bin no collect for 3 days at {p}", "bin", "normal"),
    ("Rubbish blocking the road at {p}", "bin", "high"),
    ("borla dey enter the gutter for {p}, rain go come", "bin", "high"),
    ("flies everywhere, bin at {p} overflowing near food sellers", "bin", "high"),
    ("waste container broken at {p}", "bin", "normal"),
    ("the skip at {p} is overflowing with waste", "bin", "normal"),
    ("collectors have not come to {p} this week, rubbish everywhere", "bin", "normal"),
    ("garbage piled up at {p}, goats are scattering it", "bin", "normal"),
    ("rubbish heap at {p} is falling into the gutter before the rain", "bin", "high"),
    # burning
    ("People are burning rubbish at {p}", "burning", "normal"),
    ("dem dey burn borla for {p}, smoke everywhere", "burning", "high"),
    ("thick smoke from burning waste near {p}", "burning", "high"),
    ("someone set the rubbish on fire at {p}", "burning", "normal"),
    ("fire in the dump at {p}, spreading to stalls", "burning", "high"),
    ("smoke from burning plastic at {p}, children coughing", "burning", "high"),
    ("they burn trash every evening at {p}", "burning", "normal"),
    ("ogya wɔ borla mu wɔ {p}", "burning", "high"),
    ("smoke entering our rooms from burning refuse at {p}", "burning", "high"),
    ("the rubbish dump at {p} is on fire again", "burning", "normal"),
    ("burning tyres and waste at {p}, black smoke", "burning", "high"),
    ("somebody dey burn waste for {p} every night", "burning", "normal"),
    # other
    ("Streetlight not working at {p}", "other", "normal"),
    ("pothole on the road at {p}", "other", "normal"),
    ("the app shows wrong location for {p}", "other", "normal"),
    ("thank you for cleaning {p}", "other", "normal"),
    ("water pipe burst at {p}", "other", "high"),
    ("broken traffic light at {p}", "other", "normal"),
]

NOISE = ["", " pls", " please come", " urgent", "!!", " asap", " abeg", " o", " today", " now"]


def generate(templates: list[tuple[str, str, str]], n_per: int, seed: int) -> tuple[list[str], list[str], list[str]]:
    rng = random.Random(seed)
    x, cat, urg = [], [], []
    for t, c, u in templates:
        for _ in range(n_per):
            text = t.format(p=rng.choice(PLACES)) + rng.choice(NOISE)
            if rng.random() < 0.3:
                text = text.lower()
            if rng.random() < 0.15:  # typos
                i = rng.randrange(len(text))
                text = text[:i] + text[i + 1:]
            x.append(text)
            cat.append(c)
            urg.append(u)
    return x, cat, urg


def make_pipeline() -> Pipeline:
    words_and_pieces = FeatureUnion([
        ("words", TfidfVectorizer(analyzer="word", ngram_range=(1, 2), min_df=1, sublinear_tf=True)),
        ("chars", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=2, sublinear_tf=True)),
    ])
    return Pipeline([
        ("features", words_and_pieces),
        ("clf", LogisticRegression(max_iter=3000, C=3.0, class_weight="balanced")),
    ])


@dataclass
class ReportModel:
    version: str
    category: Pipeline
    urgency: Pipeline

    def predict(self, notes: list[str]) -> list[tuple[str, str, float]]:
        cats = self.category.predict(notes)
        probs = self.category.predict_proba(notes).max(axis=1)
        urgs = self.urgency.predict(notes)
        return [(c, u, round(float(p), 2)) for c, u, p in zip(cats, urgs, probs)]


def train_and_evaluate(version: str, seed: int = 7) -> tuple[ReportModel, dict]:
    """Hold out a quarter of the templates entirely, so the test notes are phrased differently."""
    rng = random.Random(seed)
    idx = list(range(len(TEMPLATES)))
    rng.shuffle(idx)
    by_cat: dict[str, list[int]] = {}
    for i in idx:
        by_cat.setdefault(TEMPLATES[i][1], []).append(i)
    test_ids = {i for ids in by_cat.values() for i in ids[: max(1, len(ids) // 4)]}
    train_t = [TEMPLATES[i] for i in idx if i not in test_ids]
    test_t = [TEMPLATES[i] for i in idx if i in test_ids]
    xtr, ctr, utr = generate(train_t, 30, seed)
    xte, cte, ute = generate(test_t, 30, seed + 1)
    cat_model, urg_model = make_pipeline(), make_pipeline()
    cat_model.fit(xtr, ctr)
    urg_model.fit(xtr, utr)
    pc, pu = cat_model.predict(xte), urg_model.predict(xte)
    metrics = {
        "category_accuracy": round(float(accuracy_score(cte, pc)), 3),
        "category_macro_f1": round(float(f1_score(cte, pc, average="macro")), 3),
        "urgency_accuracy": round(float(accuracy_score(ute, pu)), 3),
        "urgent_recall": round(float(np.mean([p == "high" for p, t in zip(pu, ute) if t == "high"])), 3),
        "train_notes": len(xtr), "test_notes": len(xte), "unseen_templates": len(test_t),
    }
    # final model: all templates
    xa, ca, ua = generate(TEMPLATES, 30, seed)
    cat_model, urg_model = make_pipeline(), make_pipeline()
    cat_model.fit(xa, ca)
    urg_model.fit(xa, ua)
    return ReportModel(version, cat_model, urg_model), metrics
