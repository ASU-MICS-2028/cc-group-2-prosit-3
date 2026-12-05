# Citizen report classifier reports-1

**Purpose:** Sorts citizen notes into drain / bin / burning / other, and flags urgent ones.

**How it works:** TF-IDF on words and character pieces + logistic regression.

**Test results (data it never saw):**

```json
{
  "category_accuracy": 0.697,
  "category_macro_f1": 0.56,
  "urgency_accuracy": 0.815,
  "urgent_recall": 0.78,
  "train_notes": 1140,
  "test_notes": 330,
  "unseen_templates": 11
}
```

**Limits:** Trained on template-generated notes (English, Pidgin, some Twi/Ga words); test uses unseen templates. Must be retrained on real reports.

_Trained on simulated data. Retrain on real readings before use._
