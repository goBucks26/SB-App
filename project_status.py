#!/usr/bin/env python3
"""Read where a survey project stands from its files, with no manual checklist.

Every status line is derived from the archive project folder (and the launcher
manifest), so it cannot drift out of date the way a ticked checklist can. Each
line says whether the step is done, still to do, or needs attention (usually
because an input changed after the step ran), and which tool or file to open.
"""

from __future__ import annotations

import csv
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from survey_launcher_core import (
    ProjectContext,
    data_file_prefix,
    find_prior_job,
    inspect_project_startup,
    is_derived_data_file,
    is_final_questionnaire_name,
    job_file,
    load_quota_result,
    merge_record_file,
    merged_data_file,
    resolve_relative_directory,
)

DONE = "done"
TODO = "todo"
ATTENTION = "attention"
INFO = "info"
STATE_LABELS = {DONE: "Done", TODO: "To do", ATTENTION: "Check", INFO: "-"}
DAY_RE = re.compile(r"\bDay\s*(\d+)\b", re.IGNORECASE)


@dataclass(frozen=True)
class StatusItem:
    key: str
    label: str
    state: str
    summary: str
    path: Path | None = None
    tool_key: str = ""


def _mtime(path: Path | None) -> float:
    try:
        return path.stat().st_mtime if path is not None else 0.0
    except OSError:
        return 0.0


def _when(path: Path | None) -> str:
    stamp = _mtime(path)
    return datetime.fromtimestamp(stamp).strftime("%b %d %H:%M").replace(" 0", " ") if stamp else ""


def _newest(paths: Iterable[Path]) -> Path | None:
    files = [p for p in paths if p.is_file() and not p.name.startswith("~$")]
    return max(files, key=_mtime) if files else None


def _glob(folder: Path | None, pattern: str) -> list[Path]:
    if folder is None or not folder.is_dir():
        return []
    try:
        return list(folder.glob(pattern))
    except OSError:
        return []


def _data_name_re(context: ProjectContext) -> re.Pattern[str]:
    # By the job number: a test copy NPA3887PT has NPA3887PT.csv and the merge's NPA3887ts.csv.
    return re.compile(rf"^{re.escape(data_file_prefix(context))}[A-Za-z0-9_]*$", re.IGNORECASE)


def questionnaire_status(context: ProjectContext) -> StatusItem:
    # Same rule Project Startup uses (content comparison, not timestamps).
    check = inspect_project_startup(context)
    label = "Final questionnaire"
    source, copy = check.source_docx, check.destination_docx
    if check.docx_status in {"missing_qst", "no_final_docx"} or source is None:
        return StatusItem("questionnaire", label, TODO, "No Final questionnaire in Qst yet", None, "project_startup")
    if check.docx_status == "not_copied":
        return StatusItem("questionnaire", label, TODO,
                          f"{source.name} ({_when(source)}) not copied to Job\\Table Gen; run Project Startup",
                          source, "project_startup")
    if check.docx_status == "source_newer":
        return StatusItem("questionnaire", label, ATTENTION,
                          f"Qst has a newer {source.name} ({_when(source)}); run Project Startup",
                          source, "project_startup")
    if check.docx_status == "destination_conflict":
        return StatusItem("questionnaire", label, ATTENTION,
                          f"Table Gen copy of {source.name} differs and is newer; review it", copy, "project_startup")
    return StatusItem("questionnaire", label, DONE, f"{source.name} in Table Gen ({_when(copy or source)})",
                      copy or source, "project_startup")


def table_gen_status(context: ProjectContext) -> StatusItem:
    table_gen = resolve_relative_directory(context.project_root, ("Job", "Table Gen"))
    tables = _newest(_glob(table_gen, "*TABLES.autogen.txt"))
    final = _newest(p for p in _glob(table_gen, "*.docx") if is_final_questionnaire_name(p.stem))
    if tables is None:
        return StatusItem("table_gen", "Table Gen", TODO, "Tables not generated yet", table_gen, "wincross")
    if final is not None and _mtime(final) > _mtime(tables) + 1:
        return StatusItem("table_gen", "Table Gen", ATTENTION,
                          f"Questionnaire changed after tables were generated ({_when(tables)}); regenerate",
                          tables, "wincross")
    return StatusItem("table_gen", "Table Gen", DONE, f"Tables generated {_when(tables)}", tables, "wincross")


def wincross_job_status(context: ProjectContext) -> StatusItem:
    """The WinCross job. Build Job needs the trend merge's record, which only exists
    once this wave's data is merged: until then a waiting prior job is info, not
    to do, so Next does not point back at Setup during fielding."""
    job_dir = resolve_relative_directory(context.project_root, ("Job",))
    wanted = f"{context.survey_id}.job".casefold()
    job = next((p for p in _glob(job_dir, "*") if p.name.casefold() == wanted), None)
    others = [p for p in _glob(job_dir, "*.job") if p.stem.casefold() != context.survey_id.casefold()]
    merged = merge_record_file(context) is not None
    trend_job = merged or resolve_relative_directory(context.project_root, ("Data", "Merge")) is not None
    if others:  # the prior wave's job, put here for Build Job to consume
        prior = _newest(others)
        what = f"rebuild {job.name}" if job is not None else f"make Job\\{context.survey_id}.job"
        if not merged:
            return StatusItem("wincross_job", "WinCross job", INFO,
                              f"Prior job {prior.name} is in Job; Build Job can {what} once the trend merge has run",
                              prior, "wincross_job")
        return StatusItem("wincross_job", "WinCross job", TODO,
                          f"Prior job {prior.name} is in Job; Build Job will {what} from it", prior, "wincross_job")
    if job is None:
        if trend_job:
            return StatusItem("wincross_job", "WinCross job", INFO,
                              "Put the prior wave's job in Job; Build Job makes this job after the trend merge",
                              job_dir, "wincross_job")
        return StatusItem("wincross_job", "WinCross job", TODO,
                          f"Job\\{context.survey_id}.job not saved yet", job_dir, "wincross_job")
    return StatusItem("wincross_job", "WinCross job", DONE, f"{job.name} saved {_when(job)}", job, "wincross_job")


def _trends_or_none(context: ProjectContext) -> StatusItem | None:
    try:
        return trend_tables_status(context)
    except Exception:
        return None


def wincross_job_action(context: ProjectContext) -> str:
    """What the WinCross job step's button does: "trend_tables" when the job is built
    and only its trend tables are behind the merged data, else "build_job"."""
    if wincross_job_status(context).state == DONE:
        trends = _trends_or_none(context)
        if trends is not None and trends.state == TODO:
            return "trend_tables"
    return "build_job"


def job_and_trends_status(context: ProjectContext) -> StatusItem:
    """The WinCross job, and once it is built, whether its trend tables have the
    merged data's newest wave (Update Trends, the same step's button, adds it)."""
    job = wincross_job_status(context)
    if job.state != DONE:
        return job
    trends = _trends_or_none(context)
    if trends is None or trends.state == INFO:
        return job
    summary = f"{job.summary}; trend tables: {trends.summary}"
    return StatusItem("wincross_job", "WinCross job", trends.state, summary, job.path, "wincross_job")


def _data_files(context: ProjectContext) -> tuple[Path | None, Path | None, list[Path]]:
    """(current wave file, newest timeseries file, all NPA#### data files) in Data\\."""
    data_dir = resolve_relative_directory(context.project_root, ("Data",))
    name_re = _data_name_re(context)
    files = [p for p in _glob(data_dir, "*.csv") if name_re.match(p.stem)]
    current = next((p for p in files if p.stem.casefold() == context.survey_id.casefold()), None)
    ts_prefix = f"{data_file_prefix(context)}ts".casefold()
    timeseries = _newest(p for p in files if p.stem.casefold().startswith(ts_prefix) and not is_derived_data_file(p))
    return current, timeseries, files


def _latest_day(context: ProjectContext) -> int | None:
    """The highest Day N among Data\\Partial's Day documents (Data intake makes one per zip)."""
    partial = resolve_relative_directory(context.project_root, ("Data", "Partial"))
    days = [int(match.group(1)) for p in _glob(partial, "*.docx") if (match := DAY_RE.search(p.stem))]
    return max(days) if days else None


def data_status(context: ProjectContext) -> StatusItem:
    """The Data step, with the field day it has reached: adding a data zip also
    makes that day's Day N partial document, so the two are one step."""
    current, timeseries, files = _data_files(context)
    newest = _newest(files)
    if newest is None:
        return StatusItem("data", "Data", TODO,
                          f"No {context.survey_id} data in Data yet (double-click to add the report and zip)",
                          resolve_relative_directory(context.project_root, ("Data",)))
    day = _latest_day(context)
    parts = [f"Day {day}" if day is not None else "no Day partials yet"]
    if current is not None:
        parts.append(f"{current.name} {_when(current)}")
    if newest is not current:
        parts.append(f"newest {newest.name} {_when(newest)}")
    return StatusItem("data", "Data", DONE, "; ".join(parts), newest)


def merge_status(context: ProjectContext) -> StatusItem:
    current, timeseries, _files = _data_files(context)
    merge_dir = resolve_relative_directory(context.project_root, ("Data", "Merge"))
    run = _newest(_glob(merge_dir, "merge_runs/*.json"))
    if run is None and timeseries is None:
        if merge_dir is not None:
            # Project Startup makes Data\Merge when the client has an earlier job: a trend job.
            prior = find_prior_job(context.project_root, context.survey_id)
            earlier = f" (earlier job: {prior.name})" if prior is not None else ""
            return StatusItem("merge", "Trend mapping", TODO,
                              f"Trend merge not run yet{earlier}; run Table Merger once to set the mapping",
                              merge_dir, "table_merger")
        return StatusItem("merge", "Trend mapping", INFO, "No timeseries merge for this project", None, "table_merger")
    # The newest of the merge record and the ts file (balancing/appends rewrite the ts file).
    last_merge = _newest(p for p in (run, timeseries) if p is not None)
    if current is not None and _mtime(current) > _mtime(last_merge) + 60:
        return StatusItem("merge", "Trend mapping", ATTENTION,
                          f"{current.name} delivered {_when(current)}, after the last merge ({_when(last_merge)}); re-merge",
                          current, "table_merger")
    review = _newest(_glob(merge_dir, "*_carryover_combined_demos.txt") + _glob(
        resolve_relative_directory(context.project_root, ("Data",)), "*_carryover_combined_demos.txt"))
    summary = f"Last merge {_when(last_merge)}"
    if review is not None:
        summary += f"; carry-over review {review.name}"
    return StatusItem("merge", "Trend mapping", DONE, summary, review or last_merge, "table_merger")


def _oe_counts(session_path: Path) -> tuple[int, int, int | None] | None:
    """(coded, total, latest wave) for the latest wave, read without changing the session."""
    try:
        connection = sqlite3.connect(f"file:{session_path.as_posix()}?mode=ro", uri=True)
    except sqlite3.Error:
        return None
    try:
        row = connection.execute("SELECT value FROM meta WHERE key='timeseries_max'").fetchone()
        latest = int(row[0]) if row and str(row[0]).strip() else None
        where = "r.present=1" + (" AND r.timeseries=?" if latest is not None else "")
        params = (latest,) if latest is not None else ()
        total, coded = connection.execute(
            "SELECT COUNT(*), COALESCE(SUM(CASE WHEN s.review_status IN ('coded','reviewed') OR s.override_active=1 "
            "THEN 1 ELSE 0 END), 0) FROM responses r LEFT JOIN response_state s ON s.response_id=r.id WHERE " + where,
            params,
        ).fetchone()
        return int(coded), int(total), latest
    except sqlite3.Error:
        return None
    finally:
        connection.close()


def open_end_status(context: ProjectContext) -> StatusItem:
    data_dir = resolve_relative_directory(context.project_root, ("Data",))
    sessions = _glob(data_dir, "**/*.oe_session.sqlite")
    session = _newest(sessions)
    if session is None:
        return StatusItem("open_ends", "Open ends", INFO, "No coding session yet", None, "open_end_coder")
    counts = _oe_counts(session)
    if counts is None:
        return StatusItem("open_ends", "Open ends", INFO, f"Session {session.name} (could not read counts)",
                          session, "open_end_coder")
    coded, total, latest = counts
    if total == 0:
        return StatusItem("open_ends", "Open ends", TODO,
                          f"Session started {_when(session)}; data not imported yet", session, "open_end_coder")
    wave = f"wave {latest}: " if latest is not None else ""
    state = DONE if total and coded >= total else TODO
    return StatusItem("open_ends", "Open ends", state,
                      f"{wave}{coded}/{total} responses coded (session {_when(session)})", session, "open_end_coder")


def quota_status(context: ProjectContext) -> StatusItem:
    """The latest quota check the launcher ran after Add Data (saved by run_daily_quota_check)."""
    def item(state: str, summary: str, path: Path | None = None) -> StatusItem:
        return StatusItem("quota_checker", "Quota check", state, summary, path, "quota_checker")

    result = load_quota_result(context)
    if result is None:
        return item(INFO, "Runs after Add Data, once its columns are confirmed in the Quota Checker")
    try:
        checked = datetime.strptime(str(result.get("checked_at", "")), "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc).timestamp()
    except ValueError:
        checked = 0.0
    when = datetime.fromtimestamp(checked).strftime("%b %d %H:%M").replace(" 0", " ") if checked else ""
    status = result.get("status")
    message = str(result.get("message", "")).strip()
    sample = Path(result["sample"]) if result.get("sample") else None
    if status == "not_confirmed":
        return item(TODO, "Open the Quota Checker and Run Check once to confirm its columns; "
                          "later days check automatically", sample)
    if status == "no_files":
        return item(INFO, message or "No quota workbook or data file in Data", None)
    if status == "failed":
        return item(ATTENTION, f"{when}: {message}", sample)
    if sample is not None and _mtime(sample) > checked + 60:
        return item(ATTENTION, f"{sample.name} changed after the last quota check ({when}); "
                               "Add Data or open the Quota Checker", sample)
    issues = int(result.get("issues", 0) or 0)
    lines = [str(line) for line in result.get("lines", [])]
    counts = next((line.split(": ", 1)[1] for line in lines if line.startswith("Base cells: ")), "")
    detail = f"{issues} quota(s) over or under their limits" if issues else "no quota over or under its limit"
    summary = f"{when}: {detail}" + (f"; {counts}" if counts else "")
    return item(ATTENTION if issues else DONE, summary, sample)


def qc_status(context: ProjectContext) -> StatusItem:
    qc_dir = resolve_relative_directory(context.project_root, ("Job", "QC"))
    issues_csv = _newest(_glob(qc_dir, "*/prelim_qc_issues.csv"))
    if issues_csv is None:
        return StatusItem("qc", "Preliminary QC", TODO, "Not run yet", None, "prelim_qc")
    counts = {"Critical": 0, "Major": 0, "Minor": 0}
    try:
        with issues_csv.open(encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                severity = row.get("Severity", "")
                if severity in counts:
                    counts[severity] += 1
    except OSError:
        pass
    report = issues_csv.with_name("prelim_qc_report.md")
    _current, _timeseries, files = _data_files(context)
    job_dir = resolve_relative_directory(context.project_root, ("Job",))
    inputs = files + [p for p in _glob(job_dir, "*") if p.suffix.casefold() == ".job"]
    newest_input = _newest(inputs)
    found = f"{counts['Critical']} critical, {counts['Major']} major, {counts['Minor']} minor"
    if newest_input is not None and _mtime(newest_input) > _mtime(issues_csv) + 60:
        return StatusItem("qc", "Preliminary QC", ATTENTION,
                          f"{newest_input.name} changed after the last QC ({_when(issues_csv)}: {found}); re-run",
                          report, "prelim_qc")
    state = ATTENTION if counts["Critical"] else DONE
    return StatusItem("qc", "Preliminary QC", state, f"{_when(issues_csv)}: {found}", report, "prelim_qc")


def current_qc_folder(context: ProjectContext) -> Path | None:
    """The latest QC run's folder (Job\\QC\\<timestamp>) when nothing it checked has
    changed since, so its results can be viewed rather than run again; else None."""
    status = qc_status(context)
    if status.path is None or "re-run" in status.summary:
        return None
    return status.path.parent


_WAVE_CACHE: dict[Path, tuple[float, int]] = {}


def _newest_wave(data: Path) -> int:
    """The merged data's newest TIMESERIES, re-read only when the file changes."""
    stamp = _mtime(data)
    cached = _WAVE_CACHE.get(data)
    if cached is None or cached[0] != stamp:
        cached = (stamp, _trend_core().read_wave_data(data).newest_series)
        _WAVE_CACHE[data] = cached
    return cached[1]


def _trend_core():
    import sys

    folder = str(Path(__file__).resolve().parent / "pipelines" / "trend_table_updater")
    if folder not in sys.path:
        sys.path.insert(0, folder)
    import trend_table_updater_core

    return trend_table_updater_core


def trend_tables_status(context: ProjectContext) -> StatusItem:
    """Whether the job's "Trend Table - " tables have the merged data's newest wave."""
    key, label, tool = "trend_table_updater", "Trend tables", "trend_table_updater"
    job = job_file(context)
    if job is None:
        return StatusItem(key, label, INFO, f"Job\\{context.survey_id}.job not saved yet", None, tool)
    trend = _trend_core()
    text, _encoding = trend.read_glossary_text(job)
    in_job = trend.job_trend_series(text)
    if in_job is None:
        return StatusItem(key, label, INFO, f"No \"Trend Table - \" tables in {job.name}", job, tool)
    data = merged_data_file(context)
    if data is None:
        return StatusItem(key, label, INFO, f"{job.name} trend tables end at wave {in_job}; no merged data yet",
                          job, tool)
    newest = _newest_wave(data)
    if newest > in_job:
        return StatusItem(key, label, TODO,
                          f"{data.name} has wave {newest}; {job.name} trend tables end at wave {in_job}", job, tool)
    return StatusItem(key, label, DONE, f"Trend tables include wave {in_job} ({job.name} {_when(job)})", job, tool)


# A weighted cell further than this from its target (in points) needs a look.
WEIGHT_MISS_LIMIT_PTS = 1.0
_REPORT_CACHE: dict[Path, tuple[float, tuple[dict[str, object], list[str]] | None]] = {}


def _weight_report(report: Path) -> tuple[dict[str, object], list[str]] | None:
    """(Summary measures, warnings) from a weighting report, re-read only when it changes."""
    stamp = _mtime(report)
    cached = _REPORT_CACHE.get(report)
    if cached is not None and cached[0] == stamp:
        return cached[1]
    result: tuple[dict[str, object], list[str]] | None = None
    try:
        import openpyxl

        workbook = openpyxl.load_workbook(report, read_only=True, data_only=True)
        try:
            measures = {str(row[0]): row[1] for row in workbook["Summary"].iter_rows(min_row=2, values_only=True)
                        if row and row[0] is not None}
            warnings = []
            if "Warnings" in workbook.sheetnames:
                warnings = [str(row[0]) for row in workbook["Warnings"].iter_rows(min_row=2, values_only=True)
                            if row and row[0] not in (None, "None")]
            result = (measures, warnings)
        finally:
            workbook.close()
    except Exception:  # missing openpyxl, a locked or half-written report: show dates only
        result = None
    _REPORT_CACHE[report] = (stamp, result)
    return result


def _weighting_config(path: Path) -> dict:
    try:
        import json

        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _number(value: object) -> float | None:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _weighting_variable_count(config: dict) -> int:
    """Distinct data columns in the run's enabled blocks and manual targets. Workbook
    titles can name one column twice (Sex and Men / Women are both q100)."""
    names = [name for block in config.get("blocks", []) if isinstance(block, dict) and block.get("enabled")
             for name in (block.get("rows"), block.get("cols"))]
    names += [target.get("variable") for target in config.get("manual_targets", [])
              if isinstance(target, dict) and target.get("enabled")]
    variables = config.get("variables", {}) if isinstance(config.get("variables"), dict) else {}
    columns = set()
    for name in names:
        if not name or name == "(total)":
            continue
        spec = variables.get(name, {})
        column = str(spec.get("column") or "") if isinstance(spec, dict) else ""
        columns.add((column or str(name)).casefold())
    return len(columns)


def weighting_status(context: ProjectContext) -> StatusItem:
    """The newest weighting run in Data\\ (the Weighting app writes <data>_weight_report.xlsx
    and <data>_weighting.json beside the data): when it ran and how many variables it
    weighted on; Check when the data or targets changed after it ran, or it missed."""
    key, label, tool = "weighting", "Weighting", "weighting"
    data_dir = resolve_relative_directory(context.project_root, ("Data",))
    report = _newest(_glob(data_dir, "*_weight_report.xlsx"))
    if report is None:
        return StatusItem(key, label, TODO, "Not run yet", None, tool)
    stem = report.name[: -len("_weight_report.xlsx")]
    config = _weighting_config(report.with_name(f"{stem}_weighting.json"))
    targets = Path(str(config["targets_path"])) if config.get("targets_path") else None
    when = _when(report)

    data = next((p for p in (report.with_name(f"{stem}.csv"), report.with_name(f"{stem}.xlsx")) if p.is_file()), None)
    # Weighting reads the Open-End Coder's NPA####ts-OEcoded.csv when it is newer than NPA####ts.csv:
    # a coded copy made after a run, or the merged data changing under a coded run, needs a re-run.
    base = re.sub(r"-oe-?coded$", "", stem, flags=re.IGNORECASE)
    related = [report.with_name(f"{base}-OEcoded.csv")] if base == stem else [report.with_name(f"{base}.csv")]
    changed = [p for p in (data, targets, *related) if p is not None and p.is_file()
               and _mtime(p) > _mtime(report) + 60]
    if changed:
        names = " and ".join(p.name for p in changed)
        return StatusItem(key, label, ATTENTION,
                          f"{names} changed after the last weighting ({when}); re-run", report, tool)

    count = _weighting_variable_count(config)
    summary = f"{when}: {count} variable{'' if count == 1 else 's'}" if count else when
    read = _weight_report(report)
    if read is None:
        return StatusItem(key, label, DONE, summary, report, tool)
    measures, warnings = read
    miss = _number(measures.get("max_error_pts"))
    converged = str(measures.get("converged", "True")).casefold() not in ("false", "0")

    problems = []
    if not converged:
        problems.append("did not converge")
    # "Blocks disagree on Sex: ..." is the usual reason a run cannot converge.
    conflicts = [w.split(":", 1)[0].removeprefix("Blocks disagree on ") for w in warnings
                 if w.startswith("Blocks disagree on ")]
    if conflicts:
        problems.append(f"blocks disagree on {', '.join(conflicts)} (Edit Targets)")
    if miss is not None and miss > WEIGHT_MISS_LIMIT_PTS:
        problems.append(f"a target missed by {miss:g} pts")
    if problems:
        return StatusItem(key, label, ATTENTION, f"{summary}; {', '.join(problems)} - see the report", report, tool)
    return StatusItem(key, label, DONE, summary, report, tool)


def deliverables_status(context: ProjectContext) -> StatusItem:
    kinds = ("Results", "Tab", "Cover")
    found = []
    newest: Path | None = None
    for kind in kinds:
        hit = _newest(p for p in _glob(context.project_root, "*.docx") if re.search(rf"\b{kind}\b", p.stem, re.I))
        if hit is not None:
            found.append(kind)
            newest = hit if _mtime(hit) > _mtime(newest) else newest
    if not found:
        return StatusItem("deliverables", "Final deliverables", TODO, "Results, Tab, and Cover not in the project folder yet",
                          context.project_root)
    missing = [kind for kind in kinds if kind not in found]
    state = DONE if not missing else TODO
    summary = f"{', '.join(found)} present (latest {_when(newest)})"
    if missing:
        summary += f"; missing {', '.join(missing)}"
    return StatusItem("deliverables", "Final deliverables", state, summary, newest)


STATUS_READERS = (
    questionnaire_status,
    table_gen_status,
    merge_status,  # "Trend mapping": needs Table Gen's JSON
    job_and_trends_status,  # needs the trend mapping
    data_status,
    quota_status,
    open_end_status,
    qc_status,
    weighting_status,
    deliverables_status,
)


def project_status(context: ProjectContext) -> list[StatusItem]:
    items: list[StatusItem] = []
    for reader in STATUS_READERS:
        try:
            items.append(reader(context))
        except Exception as exc:  # one unreadable step must not hide the others
            items.append(StatusItem(reader.__name__.removesuffix("_status"), reader.__name__, INFO, f"Could not read: {exc}"))
    return items
