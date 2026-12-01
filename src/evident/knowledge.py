"""Typed loaders for src/evident/knowledge/*.yaml (SPEC §6, Appendices A–C).

Loading validates structure only. Applying thresholds and conversions is
normalise.py (M4); applying windows and ambiguity is decide.py (M5).
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, model_validator

from evident.models import CONDITION_FOR_QUESTION, Ambiguity, Condition, QuestionId

KNOWLEDGE_DIR = Path(__file__).resolve().parent / "knowledge"
LabStatus = Literal["normal", "borderline", "abnormal"]
# Decision 64: no clinical rounding. Cut-offs are compared with this tolerance only to absorb float
# noise from unit conversion (e.g. 7.0 mmol/L x 18 must land exactly on 126 mg/dL).
EPS = 1e-9


class Verified(BaseModel):
    """Every knowledge entry carries a human-verification flag and a note on its source."""
    verify: bool
    verify_note: str


class Band(BaseModel):
    status: LabStatus
    from_: float | None = None
    below: float | None = None
    label: str | None = None

    model_config = {"populate_by_name": True}

    def contains(self, value: float) -> bool:
        """from <= v < below, with cut-offs compared at EPS tolerance (Decision 64)."""
        return ((self.from_ is None or value >= self.from_ - EPS)
                and (self.below is None or value < self.below - EPS))


class FallbackRange(BaseModel):
    low: float | None = None
    high: float | None = None


class LabTest(Verified):
    question: QuestionId
    aliases: list[str]
    canonical_unit: str
    source: Literal["fixed", "lab_range", "components"]
    bands: list[Band] = []
    components: list[str] = []
    fallback_range: FallbackRange | None = None
    borderline_up_to_x_uln: float | None = None
    rule: str | None = None

    @model_validator(mode="after")
    def _bands_or_range(self) -> "LabTest":
        if self.source == "fixed":
            _check_contiguous(self.bands)
        elif self.source == "lab_range" and self.fallback_range is None:
            raise ValueError("source: lab_range needs a fallback_range")
        elif self.source == "components" and len(self.components) < 2:
            raise ValueError("source: components needs at least two component tests")
        return self

    def status_for(self, value: float) -> LabStatus:
        """Status for a canonical value under fixed bands."""
        return next(b.status for b in self.bands if b.contains(value))

    def range_status(self, value: float, low: float | None, high: float | None) -> LabStatus:
        """Status under a lab-range test, given the printed range (or fallback_range if none printed)."""
        if low is not None and value < low - EPS:
            return "abnormal"
        if high is not None and value > high + EPS:
            x = self.borderline_up_to_x_uln
            return "borderline" if x is not None and value <= x * high + EPS else "abnormal"
        return "normal"


def _check_contiguous(bands: list[Band]) -> None:
    """Bands must cover (-inf, +inf) without gaps or overlaps, in ascending order."""
    if not bands or bands[0].from_ is not None or bands[-1].below is not None:
        raise ValueError("bands must start open below and end open above")
    for lo, hi in zip(bands, bands[1:]):
        if lo.below != hi.from_:
            raise ValueError(f"gap or overlap between bands at {lo.below} / {hi.from_}")


class Conversion(Verified):
    analytes: list[str]
    from_unit: str
    to_unit: str
    multiply: float = 1.0
    divide: float = 1.0
    add: float = 0.0

    def apply(self, value: float) -> float:
        return value * self.multiply / self.divide + self.add


class AmbiguityRule(BaseModel):
    sex: Literal["F", "M"] | None = None
    age_min: int | None = None
    age_max: int | None = None
    ambiguity: Ambiguity

    def matches(self, sex: str, age: int) -> bool:
        return ((self.sex is None or sex == self.sex)
                and (self.age_min is None or age >= self.age_min)
                and (self.age_max is None or age <= self.age_max))


class Drug(Verified):
    aliases: list[str]
    condition: Condition | None
    ambiguity: Ambiguity
    ambiguity_by_applicant: list[AmbiguityRule] = []
    max_dose_mg: float | None = None

    def ambiguity_for(self, sex: str, age: int) -> Ambiguity:
        """Ambiguity for this applicant: the first matching rule, else the default (Decision 30)."""
        return next((r.ambiguity for r in self.ambiguity_by_applicant if r.matches(sex, age)), self.ambiguity)


class Window(BaseModel):
    window_days: int | None
    outside: Literal["stale", "ignore"] | None = None

    @model_validator(mode="after")
    def _outside_iff_window(self) -> "Window":
        if (self.window_days is None) != (self.outside is None):
            raise ValueError("`outside` is required exactly when window_days is set")
        return self


class Lookback(BaseModel):
    explicit: Window
    implied: Window
    numeric: Window


class Current(BaseModel):
    course_covers_proposal_date: bool
    rx_max_age_days: int
    outside: Literal["ignore"]


class RegularSchedule(BaseModel):
    frequencies: list[str]
    min_course_days: int
    open_ended_words: list[str]


class Question(Verified):
    text: str
    condition: Condition
    lookback: Lookback | None = None
    current: Current | None = None
    regular_schedule: RegularSchedule | None = None
    excluded_supplements: list[str] = []


class TermGroup(Verified):
    terms: list[str]


class ConditionLexicon(BaseModel):
    """conditions.yaml (Decision 63): code-only matching of written drug indications and habits."""
    indications: dict[str, TermGroup]   # keys: a Condition, or "other" (names no question's condition)
    habits: dict[str, TermGroup]        # keys: a Condition

    @model_validator(mode="after")
    def _keys(self) -> "ConditionLexicon":
        conditions = set(CONDITION_FOR_QUESTION.values())
        bad = (set(self.indications) - conditions - {"other"}) | (set(self.habits) - conditions)
        if bad:
            raise ValueError(f"conditions.yaml: unknown condition keys {sorted(bad)}")
        return self

    def all_terms(self) -> list[str]:
        return [t for g in (*self.indications.values(), *self.habits.values()) for t in g.terms]


class Knowledge(BaseModel):
    lab_tests: dict[str, LabTest]
    conversions: list[Conversion]
    drugs: dict[str, Drug]
    questions: dict[QuestionId, Question]
    conditions: ConditionLexicon

    @model_validator(mode="after")
    def _cross_checks(self) -> "Knowledge":
        for qid, q in self.questions.items():
            if q.condition != CONDITION_FOR_QUESTION[qid]:
                raise ValueError(f"{qid}: condition {q.condition} != {CONDITION_FOR_QUESTION[qid]}")
            if (q.lookback is None) == (q.current is None):
                raise ValueError(f"{qid}: needs exactly one of lookback / current")
        unknown = {a for c in self.conversions for a in c.analytes} - set(self.lab_tests)
        if unknown:
            raise ValueError(f"conversions reference unknown lab tests: {sorted(unknown)}")
        for name, t in self.lab_tests.items():
            bad = [c for c in t.components if c not in self.lab_tests or self.lab_tests[c].source != "fixed"]
            if bad:
                raise ValueError(f"{name}: components must be fixed-band tests: {bad}")
        return self

    def reading_status(self, test: str, values: list[float]) -> LabStatus:
        """Status of a combined reading (e.g. bp 'S/D'): the worse of its components' statuses."""
        rank = {"normal": 0, "borderline": 1, "abnormal": 2}
        parts = self.lab_tests[test].components
        if len(values) != len(parts):
            raise ValueError(f"{test} needs {len(parts)} values, got {len(values)}")
        return max((self.lab_tests[c].status_for(v) for c, v in zip(parts, values)), key=rank.__getitem__)

    def all_entries(self) -> list[tuple[str, Verified]]:
        return ([(f"lab:{k}", v) for k, v in self.lab_tests.items()]
                + [(f"conversion:{'/'.join(c.analytes)}", c) for c in self.conversions]
                + [(f"drug:{k}", v) for k, v in self.drugs.items()]
                + [(f"question:{k}", v) for k, v in self.questions.items()]
                + [(f"indication:{k}", v) for k, v in self.conditions.indications.items()]
                + [(f"habit:{k}", v) for k, v in self.conditions.habits.items()])


def _read(name: str) -> dict:
    with open(KNOWLEDGE_DIR / name) as f:
        return yaml.safe_load(f)


def _bands_from_yaml(raw: dict) -> dict:
    """YAML uses `from`, a Python keyword; map it to `from_`."""
    for test in raw.values():
        test["bands"] = [{("from_" if k == "from" else k): v for k, v in b.items()} for b in test.get("bands", [])]
    return raw


@lru_cache(maxsize=1)
def load_knowledge() -> Knowledge:
    return Knowledge(
        lab_tests=_bands_from_yaml(_read("lab_thresholds.yaml")["tests"]),
        conversions=_read("unit_conversions.yaml")["conversions"],
        drugs=_read("drug_condition_map.yaml")["drugs"],
        questions=_read("questions.yaml")["questions"],
        conditions=_read("conditions.yaml"),
    )
