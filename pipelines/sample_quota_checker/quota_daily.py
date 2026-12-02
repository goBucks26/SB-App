"""The quota check the launcher runs after each day's data (Add Data), without a window.

It runs only once the user has confirmed the setup: a Run Check in the Quota Checker
saves the column mapping for the quota workbook and the data file, and that saved
mapping is the confirmation. Day 1 (no saved mapping) is skipped with a note. The
quota definition is the one the window would use: the reviewed quotas saved from
Review / Edit Quotas, else the workbook, with the questionnaire's guesses filling any
quota without a column. Nothing is written.

    py -3 quota_daily.py --data-dir "<job>\\Data" --survey-id NPA3887   (prints JSON)
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from quota_matching import find_questionnaire, load_questions, suggest_matches
from sample_quota_checker_core import (
    CheckResult,
    check_sample_against_quota,
    find_launch_inputs,
    load_quota_spec,
    quota_spec_from_dict,
    read_sample,
)
from sample_quota_checker_settings import load_quota_override, load_saved_mapping


@dataclass
class DailyQuotaCheck:
    status: str  # "ran", "not_confirmed", "no_files", "failed"
    message: str
    lines: list[str] = field(default_factory=list)  # issues worth reading, one per line
    quota: str = ""
    sample: str = ""
    issues: int = 0  # quotas over or under their limits


def summarize(result: CheckResult) -> list[str]:
    """The counts by status, then each row that needs attention."""
    base = [row for row in result.rows if row.section == "Base Sample"]
    lines = []
    if base:
        counts = {status: sum(1 for row in base if row.status == status) for status in ("Open", "Full", "Over")}
        lines.append(f"Base cells: {counts['Open']} open, {counts['Full']} full, {counts['Over']} over")
    lines += [f"Over: {row.group} ({row.current} of {row.target})" for row in base if row.status == "Over"]
    lines += [f"{row.status}: {row.section} {row.group} ({row.delta})" for row in result.rows
              if row.status in {"Under Min", "Over Max"}]
    lines += [message for message in result.messages if "not matched to a data column" in message]
    return lines


def run_daily_quota_check(data_dir: Path | str | None, survey_id: str = "",
                          store_path: Path | str | None = None) -> DailyQuotaCheck:
    quota, sample = find_launch_inputs(data_dir, survey_id)
    if quota is None or sample is None:
        missing = "quota workbook" if quota is None else "data file"
        return DailyQuotaCheck("no_files", f"Quota check skipped: no {missing} in Data.")
    mapping = load_saved_mapping(quota, sample, store_path)
    if not any(value for value in mapping.values()):
        return DailyQuotaCheck(
            "not_confirmed",
            "Quota check skipped: open the Quota Checker once and Run Check to confirm its columns; "
            "later days run automatically.",
            quota=str(quota), sample=str(sample))
    try:
        saved = load_quota_override(quota, store_path)
        spec = quota_spec_from_dict(saved) if saved else load_quota_spec(quota)
        frame = read_sample(sample)
        questionnaire = find_questionnaire(sample)
        questions = load_questions(questionnaire) if questionnaire is not None else []
        suggestion = suggest_matches(spec, list(frame.columns), questions, frame)
        result = check_sample_against_quota(frame, suggestion.spec, {**suggestion.roles, **mapping})
    except Exception as exc:  # e.g. a confirmed column the new data no longer has
        return DailyQuotaCheck("failed", f"Quota check stopped: {exc}. Open the Quota Checker to fix it.",
                               quota=str(quota), sample=str(sample))
    return ran_check(result, quota, sample)


def ran_check(result: CheckResult, quota: Path | str, sample: Path | str) -> DailyQuotaCheck:
    """The summary of a finished check (the daily check's or the window's Run Check)."""
    lines = summarize(result)
    issues = sum(1 for row in result.rows if row.status in {"Over", "Under Min", "Over Max"})
    message = (f"Quota check on {Path(sample).name} (n={result.sample_count}): "
               + (f"{issues} issue(s)." if issues else "no quota over or under its limit."))
    return DailyQuotaCheck("ran", message, lines, str(quota), str(sample), issues)


# The launcher's Quota check row reads the latest check from here (survey_launcher_core
# keeps the same path as QUOTA_RESULT_RELATIVE_PATH).
LAUNCHER_RESULT = Path("Job") / ".surveyplatform" / "quota_check.json"


def save_for_launcher(check: DailyQuotaCheck, project_root: Path | str | None) -> Path | None:
    """Save a check for the launcher's Quota check row; None without a project or on error."""
    if not project_root:
        return None
    path = Path(project_root) / LAUNCHER_RESULT
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({**asdict(check), "checked_at": stamp}, indent=2), encoding="utf-8")
    except OSError:
        return None
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--survey-id", default="")
    args = parser.parse_args(argv)
    print(json.dumps(asdict(run_daily_quota_check(args.data_dir, args.survey_id))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
