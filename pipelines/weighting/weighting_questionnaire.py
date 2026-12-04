"""Tie weighting target labels to the job's questionnaire (Table Gen's *JSON.json).

Each block axis in the weighting workbook stands for one survey concept: Sex, Age,
Race, Party, Region, the 2024 presidential vote, political importance or education.
Two axes with the same concept are one weighting variable (Sex within Region and
Sex within Age both use the one Sex variable).

Sex, age, the presidential vote, importance and education are asked in the Q100
series, so their data column comes from that question (Q100 SEX -> q100) and
their codes from its answer options (18-44 -> 1-4 from 18-29, 30-34, 35-39,
40-44). Race is never read from the Q100 series: weighting uses the sample's own
race column. Every match is a suggestion the user sees and can change.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

SEX, AGE, RACE, PARTY, REGION, VOTE, IMPORTANCE, EDUCATION = (
    "sex", "age", "race", "party", "region", "vote", "importance", "education")
CONCEPT_NAMES = {SEX: "Sex", AGE: "Age", RACE: "Race", PARTY: "Party", REGION: "Region",
                 VOTE: "2024 Pres", IMPORTANCE: "Importance", EDUCATION: "Education"}
# Concepts whose column and codes come from the questionnaire's Q100 series.
Q100_CONCEPTS = (SEX, AGE, VOTE, IMPORTANCE, EDUCATION)
Q100_SERIES = range(100, 200)

_SEX_WORDS = {"men", "women", "man", "woman", "male", "female", "males", "females"}
_RACE_WORDS = {"white", "black", "hispanic", "latino", "aapi", "asian"}
_PARTY_WORDS = {"dem", "dems", "democrat", "democrats", "gop", "rep", "republican", "republicans",
                "ind", "independent", "independents"}
_VOTE_WORDS = {"trump", "harris", "biden", "clinton"}
_DEM_CANDIDATES = ("harris", "biden")  # interchangeable vote labels; Harris is tried first
_EDUCATION_WORDS = ("college", "high school", "graduate", "degree", "grade school")
_NO_ANSWER = re.compile(r"refus|\bref\b|don'?t know|\bdk\b|\bna\b|no answer", re.IGNORECASE)


@dataclass(frozen=True)
class Question:
    number: int  # 101
    kind: str  # Table Gen's question_type, e.g. "demographics_age"
    text: str
    options: tuple[tuple[str, str], ...]  # (code, label)


# --------------------------------------------------------------------------- the questionnaire


def find_questionnaire(data_path: str | Path | None) -> Path | None:
    """The job's newest Table Gen questionnaire JSON: Job\\Table Gen (or its Extra Outputs
    subfolder) under the launcher's project root, else the project above the data's Data folder."""
    roots: list[Path] = []
    env_root = os.environ.get("SURVEY_PLATFORM_PROJECT_ROOT", "").strip()
    if data_path:
        for parent in Path(data_path).resolve(strict=False).parents:
            if parent.name.casefold() == "data":
                roots.append(parent.parent)  # also a test run's PlatformTest\Data
                break
    if env_root:
        roots.append(Path(env_root))
    for root in roots:
        table_gen = root / "Job" / "Table Gen"
        found = [p for folder in (table_gen, table_gen / "Extra Outputs") if folder.is_dir()
                 for p in folder.glob("*JSON.json") if p.is_file() and not p.name.startswith("~$")]
        if found:
            return max(found, key=lambda p: p.stat().st_mtime)
    return None


def load_questions(path: str | Path) -> list[Question]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    questions = []
    for element in data.get("elements", []) if isinstance(data, dict) else []:
        number = str(element.get("qnum") or "").strip()
        if element.get("type", "question") != "question" or not number.isdigit():
            continue
        options = tuple((str(o.get("value", "")).strip(), str(o.get("text", "")).strip())
                        for o in element.get("response_options", []) if str(o.get("value", "")).strip())
        questions.append(Question(int(number), str(element.get("question_type") or "").casefold(),
                                  str(element.get("text") or "").strip(), options))
    return questions


# --------------------------------------------------------------------------- concepts


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.casefold())


def age_range(text: str) -> tuple[float, float] | None:
    """'18-44' / '18 to 44' -> (18, 44); '70+' / '65 and over' -> (65, inf);
    'Under 35' -> (0, 34); '34 and under' / '34 or younger' -> (0, 34)."""
    text = text.casefold()
    if bounded := re.search(r"(\d+)\s*(?:-|–|to)\s*(\d+)", text):
        return float(bounded.group(1)), float(bounded.group(2))
    if open_ended := re.search(r"(\d+)\s*(?:\+|and (?:over|older)|or (?:over|older))", text):
        return float(open_ended.group(1)), float("inf")
    if under := re.search(r"(?:under|less than)\s*(\d+)", text):
        return 0.0, float(under.group(1)) - 1
    if up_to := re.search(r"(\d+)\s*(?:and|or)\s*(?:under|younger|less)", text):
        return 0.0, float(up_to.group(1))
    return None


def axis_concept(name: str, labels: Sequence[str]) -> str | None:
    """Which survey concept a block axis (or variable) stands for, from its labels, else its name."""
    answered = [label for label in labels if not _NO_ANSWER.search(label)]
    words = [set(_words(label)) for label in answered]
    if answered and all(w and w <= _SEX_WORDS for w in words):
        return SEX
    if sum(1 for label in answered if (r := age_range(label)) and r[1] >= 18) >= 2:
        return AGE
    if sum(1 for w in words if w & _RACE_WORDS) >= 2:
        return RACE
    if sum(1 for w in words if w & _PARTY_WORDS) >= 2:
        return PARTY
    if answered and all(re.fullmatch(r"region\s*\d+", label.strip(), re.IGNORECASE) for label in answered):
        return REGION
    if any(w & _VOTE_WORDS for w in words):
        return VOTE
    if any("important" in label.casefold() for label in answered):
        return IMPORTANCE
    if sum(1 for label in answered if any(k in label.casefold() for k in _EDUCATION_WORDS)) >= 2:
        return EDUCATION
    title = set(_words(name))
    for concept, keys in ((SEX, {"sex", "gender"}), (AGE, {"age"}), (RACE, {"race", "ethnicity"}),
                          (PARTY, {"party"}), (REGION, {"region"}), (VOTE, {"pres", "president", "vote"}),
                          (IMPORTANCE, {"imp", "importance"}), (EDUCATION, {"edu", "education"})):
        if title & keys:
            return concept
    return None


def _question_is(concept: str, question: Question) -> bool:
    kind, text = question.kind, question.text.casefold()
    if concept == SEX:
        return "gender" in kind or "sex" in kind.split("_") or text.strip(" ?:") in ("sex", "gender")
    if concept == AGE:
        return "age" in kind.split("_")
    if concept == EDUCATION:
        return "education" in kind
    if concept == IMPORTANCE:
        return "importance" in kind
    if concept == VOTE:
        return "vote" in kind and "president" in text
    return False


def question_for(concept: str | None, questions: Sequence[Question], columns: Iterable[str]) -> Question | None:
    """The Q100-series question a concept reads, when the data has its column (q101)."""
    if concept not in Q100_CONCEPTS:
        return None
    have = {str(column).casefold() for column in columns}
    return next((q for q in questions if q.number in Q100_SERIES and f"q{q.number}" in have
                 and _question_is(concept, q)), None)


def column_for(question: Question, columns: Iterable[str]) -> str:
    """The data's own spelling of the question's column (q101 or Q101)."""
    return next((str(c) for c in columns if str(c).casefold() == f"q{question.number}"), "")


def is_q100_column(column: str) -> bool:
    match = re.fullmatch(r"q(\d+)", str(column).strip(), re.IGNORECASE)
    return match is not None and int(match.group(1)) in Q100_SERIES


# --------------------------------------------------------------------------- codes


def _normal(text: str) -> str:
    text = text.casefold().replace("n't", " not").replace("’", "'")
    return " ".join(_words(text))


def compress_codes(codes: Iterable[str]) -> str:
    """['1', '2', '3', '4', '7'] -> '1-4,7'; non-numeric codes are listed as they are."""
    numbers = sorted({int(c) for c in codes if re.fullmatch(r"\d+", c)})
    others = [c for c in codes if not re.fullmatch(r"\d+", c)]
    parts: list[str] = []
    start = prev = None
    for n in numbers + [None]:
        if start is not None and (n is None or n != prev + 1):
            parts.append(str(start) if start == prev else f"{start}-{prev}")
            start = None
        if n is not None:
            start = n if start is None else start
            prev = n
    return ",".join(parts + others)


def _age_band_of(option: str, labels: Sequence[str]) -> str:
    """The target label whose age range holds the option's lowest age ('' when none does)."""
    band = age_range(option)
    if band is None:
        return ""
    for label in labels:
        wanted = age_range(label)
        if wanted and not _NO_ANSWER.search(label) and wanted[0] <= band[0] <= wanted[1]:
            return label
    return ""


def _sex_of(text: str) -> str:
    words = set(_words(text))
    if words & {"women", "woman", "female", "females"}:
        return "female"
    if words & {"men", "man", "male", "males"}:
        return "male"
    return ""


def codes_for(labels: Sequence[str], question: Question, concept: str | None = None) -> dict[str, str]:
    """Each target label's codes from the question's answer options ('' where none match).

    Age labels take the age options that start inside their range (any banding:
    18-34, 35-49, 50-64, 65+ or 18-44, 45-59, 60-69, 70+); a Refused / Don't know label the
    parenthesised no-answer options; other labels the option they start (Dem ->
    Democrat, Didn't Vote -> (I did not vote in 2024)).
    """
    result: dict[str, str] = {}
    used: set[str] = set()
    options = [(code, text) for code, text in question.options]
    for label in labels:
        found: list[str] = []
        if _NO_ANSWER.search(label):
            found = [code for code, text in options if _NO_ANSWER.search(text)]
        elif concept == SEX and (sex := _sex_of(label)):
            found = [code for code, text in options if _sex_of(text) == sex]
        elif concept == AGE and age_range(label):
            # Any banding: each age option goes to the band holding its lowest age, so
            # 18-34 takes 18-29 and 30-34, and 65+ takes 65-69 and 70+.
            found = [code for code, text in options if _age_band_of(text, labels) == label]
        else:
            key = _normal(label)
            # The Democratic candidate: Biden and Harris stand for each other, Harris first.
            keys = list(_DEM_CANDIDATES) if concept == VOTE and key in _DEM_CANDIDATES else [key]
            for key in keys:
                if not key or key.isdigit():
                    continue
                found = [code for code, text in options if _normal(text).startswith(key)
                         or (key.startswith(_normal(text)) and _normal(text))]
                if not found:
                    contains = [code for code, text in options if f" {key} " in f" {_normal(text)} "]
                    found = contains if len(contains) == 1 else []
                if found:
                    break
        found = [code for code in found if code not in used]
        used.update(found)
        result[label] = compress_codes(found)
    return result
