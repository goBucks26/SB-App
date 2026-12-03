"""Guess which data column and codes each quota reads, from the job's questionnaire.

Table Gen's questionnaire JSON (Job\\Table Gen\\*JSON.json; Extra Outputs on Nov 2026 jobs) gives each
question's number, type (gender_binary, demographics_age, demographics_race_ethnicity,
demographics_education, ...), text and answer codes. A quota category is matched to a
question by those, and its label to answer codes:

- Age "18-34" takes every age band inside 18 to 34 (18-29, 30-34); "65+" every band from 65.
- Race, education and others match answer labels: "Black" -> "Black or African American",
  "College grad" -> "Bachelors degree", "Graduate school".
- Gender (the base grid) maps the answer codes to Men/Women (1 Male -> Men).

The data column is the question's (q101 for Q101). Without a questionnaire question, data
column names are the fallback (an "age" column with the label's range, the race column's
letters). Every guess is only a suggestion: the user sees and changes it in Review / Edit
Quotas, and a quota that already has a column is left alone.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Iterable, Optional, Sequence

from sample_quota_checker_core import QuotaSpec, RangeQuota, norm_key, norm_text


@dataclass(frozen=True)
class Question:
    number: str  # "101"
    text: str
    kind: str  # Table Gen's question_type, e.g. "demographics_age"
    options: tuple[tuple[str, str], ...]  # (code, label)

    @property
    def column_names(self) -> tuple[str, ...]:
        return (f"q{self.number}", f"Q{self.number}")


def find_questionnaire(sample_path: Path | str | None) -> Optional[Path]:
    """The job's newest Table Gen questionnaire JSON: from the launcher's project root, else
    the project above the sample's Data folder."""
    roots: list[Path] = []
    env_root = os.environ.get("SURVEY_PLATFORM_PROJECT_ROOT", "").strip()
    if env_root:
        roots.append(Path(env_root))
    if sample_path:
        for parent in Path(sample_path).resolve(strict=False).parents:
            if parent.name.casefold() == "data":
                roots.append(parent.parent)
                break
    for root in roots:
        table_gen = root / "Job" / "Table Gen"
        found = [p for folder in (table_gen / "Extra Outputs", table_gen) if folder.is_dir()
                 for p in folder.glob("*JSON.json") if p.is_file()]
        if found:
            return max(found, key=lambda p: p.stat().st_mtime)
    return None


def load_questions(path: Path | str) -> list[Question]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    questions = []
    for element in data.get("elements", []):
        number = norm_text(element.get("qnum"))
        if element.get("type", "question") != "question" or not number:
            continue
        options = tuple((norm_text(o.get("value")), norm_text(o.get("text")))
                        for o in element.get("response_options", []) if norm_text(o.get("value")))
        questions.append(Question(number, norm_text(element.get("text")), norm_key(element.get("question_type")), options))
    return questions


# --- which question a category reads -------------------------------------------------

def _labels(question: Question) -> str:
    return " | ".join(label.casefold() for _code, label in question.options)


def _is_gender(question: Question) -> bool:
    labels = _labels(question)
    return "gender" in question.kind or ("male" in labels and "female" in labels) or (
        re.search(r"\bmen\b", labels) is not None and "women" in labels)


def _age_range(text: str) -> Optional[tuple[float, float]]:
    """'18-34' -> (18, 34); '65+' / '65 and over' / '65 or older' -> (65, inf); 'Under 35' -> (0, 34)."""
    text = text.casefold()
    bounded = re.search(r"(\d+)\s*(?:-|–|to)\s*(\d+)", text)
    if bounded:
        return float(bounded.group(1)), float(bounded.group(2))
    open_ended = re.search(r"(\d+)\s*(?:\+|and (?:over|older)|or (?:over|older))", text)
    if open_ended:
        return float(open_ended.group(1)), float("inf")
    under = re.search(r"(?:under|less than)\s*(\d+)", text)
    if under:
        return 0.0, float(under.group(1)) - 1
    return None


def _is_age(question: Question) -> bool:
    if "age" in question.kind.split("_") or question.kind.endswith("_age"):
        return True
    ranged = sum(1 for _code, label in question.options if _age_range(label))
    return ranged >= 3 and ("age" in question.text.casefold() or "old" in question.text.casefold())


def _is_race(question: Question) -> bool:
    labels = _labels(question)
    return "race" in question.kind or ("white" in labels and ("black" in labels or "hispanic" in labels))


def _is_education(question: Question) -> bool:
    text = question.text.casefold()
    labels = _labels(question)
    return "education" in question.kind or "school" in text or "education" in text or (
        "college" in labels and "high school" in labels)


CATEGORY_TESTS = {"gender": _is_gender, "sex": _is_gender, "age": _is_age, "race": _is_race,
                  "ethnicity": _is_race, "education": _is_education}


def question_for(category: str, questions: Sequence[Question], columns: Iterable[str]) -> Optional[Question]:
    """The questionnaire question a quota category reads, when the data has its column."""
    have = {str(column).casefold() for column in columns}
    key = norm_key(category)
    test = CATEGORY_TESTS.get(key)
    candidates = [q for q in questions if any(name.casefold() in have for name in q.column_names)]
    if test is not None:
        return next((q for q in candidates if test(q)), None)
    words = [w for w in re.findall(r"[a-z]+", key) if len(w) > 2]
    return next((q for q in candidates if words and all(w in f"{q.kind} {q.text}".casefold() for w in words)), None)


def column_of(question: Question, columns: Iterable[str]) -> str:
    by_key = {str(column).casefold(): str(column) for column in columns}
    return next(by_key[name.casefold()] for name in question.column_names if name.casefold() in by_key)


# --- which answer codes a label means ------------------------------------------------

# Quota labels whose answers are named differently in questionnaires.
SYNONYMS = {
    "college grad": ("bachelor", "graduate school", "post-graduate", "postgraduate", "post graduate", "master",
                     "doctor", "college graduate", "college degree", "4-year degree", "four-year degree"),
    "college graduate": ("bachelor", "graduate school", "post-graduate", "postgraduate", "master", "doctor",
                         "college graduate", "college degree", "4-year degree"),
}
NON_ANSWERS = ("refused", "don't know", "dont know", "not sure", "no answer")


def codes_for_label(category: str, label: str, question: Question) -> list[str]:
    """The answer codes a quota label covers in this question ([] when none clearly do)."""
    answers = [(code, text) for code, text in question.options if not any(w in text.casefold() for w in NON_ANSWERS)]
    if _is_age(question):
        wanted = _age_range(label)
        if wanted is None:
            return []
        low, high = wanted
        codes = []
        for code, text in answers:
            band = _age_range(text)
            if band and band[0] >= low and band[1] <= high:
                codes.append(code)
        return codes
    key = norm_key(label)
    hints = SYNONYMS.get(key)
    if hints:
        return [code for code, text in answers if any(h in text.casefold() for h in hints)]
    exact = [code for code, text in answers if norm_key(re.sub(r"[()]", "", text)) == key]
    if exact:
        return exact
    # "Black" -> "Black or African American", "Hispanic" -> "Hispanic or Latino", "Other" -> "(Other, specify)".
    return [code for code, text in answers
            if re.match(rf"\W*{re.escape(key)}\b", text.casefold())]


def gender_codes(question: Question) -> dict[str, str]:
    codes = {}
    for code, text in question.options:
        words = set(re.findall(r"[a-z]+", text.casefold()))
        if words & {"female", "woman", "women"}:
            codes[code] = "Women"
        elif words & {"male", "man", "men"}:
            codes[code] = "Men"
    return codes


# --- putting it together -------------------------------------------------------------

@dataclass(frozen=True)
class MatchSuggestion:
    spec: QuotaSpec
    roles: dict[str, str]  # column mapping roles to set, e.g. {"gender": "q100"}
    notes: list[str]


def suggest_matches(spec: QuotaSpec, columns: Sequence[str], questions: Sequence[Question],
                    sample_df=None) -> MatchSuggestion:
    """Fill each min/max quota's column and codes, and the gender column and codes, from
    the questionnaire; quotas that already have a column are left as they are."""
    columns = [str(column) for column in columns]
    notes: list[str] = []
    roles: dict[str, str] = {}
    gender_map = dict(spec.gender_codes)
    if spec.base_quotas:
        question = question_for("gender", questions, columns)
        if question is not None:
            roles["gender"] = column_of(question, columns)
            gender_map = gender_codes(question) or gender_map
            notes.append(f"Gender: {roles['gender']} (Q{question.number}, "
                         + ", ".join(f"{c}={g}" for c, g in gender_map.items()) + ")")

    range_quotas = []
    for quota in spec.range_quotas:
        if quota.sample_column:
            range_quotas.append(quota)
            continue
        question = question_for(quota.category, questions, columns)
        if question is not None:
            codes = codes_for_label(quota.category, quota.label, question)
            if codes:
                column = column_of(question, columns)
                range_quotas.append(replace(quota, sample_column=column, match_values=",".join(codes)))
                notes.append(f"{quota.category} {quota.label}: {column} = {','.join(codes)} (Q{question.number})")
                continue
        fallback = _fallback(quota, columns, sample_df)
        if fallback is not None:
            range_quotas.append(fallback)
            notes.append(f"{quota.category} {quota.label}: {fallback.sample_column} = {fallback.match_values} "
                         "(data column, no questionnaire match)")
            continue
        range_quotas.append(quota)
        if quota.category.casefold() != "race":
            notes.append(f"{quota.category} {quota.label}: no match; set it in Review / Edit Quotas")
    return MatchSuggestion(replace(spec, range_quotas=range_quotas, gender_codes=gender_map), roles, notes)


def _fallback(quota: RangeQuota, columns: Sequence[str], sample_df) -> Optional[RangeQuota]:
    """Without a questionnaire match: an age quota on a numeric age column, by the label's range."""
    if quota.category.casefold() == "age" and _age_range(quota.label):
        column = next((c for c in columns if c.casefold() == "age"), None)
        if column is not None:
            low, high = _age_range(quota.label)
            values = f"{int(low)}+" if high == float("inf") else f"{int(low)}-{int(high)}"
            return replace(quota, sample_column=column, match_values=values)
    return None
