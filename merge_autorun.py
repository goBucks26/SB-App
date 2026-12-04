"""Rerun the project's last trend merge with the same mapping after new data arrives.

The Table Merger records each run in Data\\Merge\\merge_runs\\merge_*.json. When a
new Data\\NPA####.csv is delivered, rerun_last_merge() copies it over the merge's
copy of the current wave (Data\\Merge\\NPA####.csv) and runs the merge again
through the same command-line merge the Table Merger window uses. The rerun
pins the previous run's whole column mapping (reviewed manual mappings and
exact-name matches) in manual_only mode with the same blocked columns, joins,
row order and output, so the mapping set cannot drift; the previous trend
outputs are backed up first, and the new run's mapping is compared with the
last one. If a trend file (NPA####ts.csv) already existed, the new one keeps
its column names and order.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from survey_launcher_core import APP_ROOT, ProjectContext, python_command, resolve_relative_directory, table_gen_folders

# Mappings the merge derives by itself every run; everything else is pinned.
_DERIVED_METHODS = {"join", "timeseries_extra", "timeseries_system", "secondary_extra"}


@dataclass
class AutorunResult:
    status: str  # merged | no_previous_merge | failed
    detail: str
    output_path: Path | None = None
    backup_dir: Path | None = None
    mapping_count: int = 0
    mapping_differences: list[str] = field(default_factory=list)
    log_lines: list[str] = field(default_factory=list)


def merge_folder(context: ProjectContext) -> Path | None:
    return resolve_relative_directory(context.project_root, ("Data", "Merge"))


def latest_merge_run(context: ProjectContext) -> Path | None:
    folder = merge_folder(context)
    runs = sorted((folder / "merge_runs").glob("merge_*.json")) if folder else []
    return max(runs, key=lambda p: (p.stat().st_mtime_ns, p.name)) if runs else None


def _local(path_text: str, folder: Path) -> Path:
    """A file the rerun only READS (the earlier wave): this project's Merge folder copy,
    else the path the run recorded (it may be another job's file; it is never written)."""
    path = Path(path_text)
    local = folder / path.name
    return local if local.exists() or not path.exists() else path


def _written_here(path_text: str, folder: Path) -> Path:
    """A file the rerun WRITES (this wave's copy, the trend output): always in this
    project's Merge folder, never the recorded path. A run record copied with a project
    (a test copy, a Desktop demo) still names the original job's files, and following
    it would overwrite that job."""
    return folder / Path(path_text).name


def _outside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return False
    except (OSError, ValueError):
        return True


def check_writes_inside(project_root: Path, paths: list[Path]) -> str | None:
    """None when every path is inside the project; else why the rerun must not start."""
    outside = [p for p in paths if _outside(p, project_root)]
    if not outside:
        return None
    return (f"The merge was not rerun: it would write outside this project ({outside[0]}). "
            "Run the Table Merger for this project instead.")


def _mapping_pairs(run: dict) -> set[tuple[str, str]]:
    return {
        (str(item.get("primary_col")), str(item.get("secondary_col")))
        for item in run.get("column_mappings", [])
        if item.get("linked", True)
    }


def build_rerun_command(run: dict, folder: Path, python: list[str] | None = None) -> list[str]:
    """The merge command for a rerun in ``folder`` (a project's Data\\Merge). Everything it
    writes (this wave's data, the output and, beside it, the catalog, record and Data
    copy; reports and archive copies) is in ``folder`` or its project's Data folder."""
    primary = _written_here(run["primary_path"], folder)
    secondary = _local(run["secondary_path"], folder)
    output = _written_here(run["output_path"], folder)
    # Packaged, sys.executable is survey_launcher.exe, so run the merge with a real Python.
    command = [
        *(python if python is not None else python_command()),
        str(APP_ROOT / "pipelines" / "table_merger" / "unified_merge.py"),
        "--primary", str(primary),
        "--secondary", str(secondary),
        "--mapping-mode", "manual_only",
        "--primary-duplicate-policy", "continue",
        "--secondary-duplicate-policy", "continue",
        "--conflict-policy", "append",
        "--output-mode", "new_file",
        "--output", str(output),
        "--row-order", str(run.get("row_order") or "secondary_first"),
        "--report-dir", str(folder / "compilingReports"),
        "--archive-dir", str(folder / "surveyInput"),
        "--report-enabled",
        "--archive-secondary",
        "--ignore-config",
    ]
    if run.get("primary_join"):
        command += ["--primary-join", str(run["primary_join"])]
    if run.get("secondary_join"):
        command += ["--secondary-join", str(run["secondary_join"])]
    pinned = {
        str(item["primary_col"]): str(item["secondary_col"])
        for item in run.get("column_mappings", [])
        if item.get("linked", True) and item.get("method") not in _DERIVED_METHODS
    }
    for item in run.get("manual_mapping_input", []):  # reviewed mappings win
        pinned[str(item["primary_col"])] = str(item["secondary_col"])
    for primary_col, secondary_col in pinned.items():
        command += ["--map", f"{primary_col}={secondary_col}"]
    for primary_col in sorted(run.get("blocked_primary_columns", []), key=str.casefold):
        command += ["--block-primary", str(primary_col)]
    return command


def keep_previous_columns(output: Path, previous: Path) -> list[str]:
    """Give the new trend file the previous trend file's column names and order.

    Columns in both keep the previous order. With the same number of columns,
    a column found only in one file at the same position as one found only in
    the other is taken as renamed in the previous file and gets that name.
    New columns go at the end; ones that disappeared are only reported. Values
    are read and written as text, so nothing but the header changes.
    """
    import pandas as pd

    if not previous.exists() or not output.exists():
        return []
    old_cols = list(pd.read_csv(previous, dtype=str, nrows=0, encoding="utf-8").columns)
    frame = pd.read_csv(output, dtype=str, keep_default_na=False, na_filter=False, encoding="utf-8")
    new_cols = list(frame.columns)
    if new_cols == old_cols:
        return []
    notes: list[str] = []
    renames: dict[str, str] = {}
    if len(new_cols) == len(old_cols):
        old_set, new_set = set(old_cols), set(new_cols)
        for index, (new_name, old_name) in enumerate(zip(new_cols, old_cols)):
            if new_name not in old_set and old_name not in new_set:
                renames[new_name] = old_name
                notes.append(f"kept the trend file's name {old_name} for column {index + 1} (merge called it {new_name})")
    frame = frame.rename(columns=renames)
    present = [c for c in old_cols if c in frame.columns]
    added = [c for c in frame.columns if c not in old_cols]
    missing = [c for c in old_cols if c not in frame.columns]
    if added:
        notes.append(f"new column(s) added at the end: {', '.join(added)}")
    if missing:
        notes.append(f"column(s) in the previous trend file but not the new one: {', '.join(missing)}")
    frame[present + added].to_csv(output, index=False, encoding="utf-8")
    if not notes:
        notes.append("put the columns back in the previous trend file's order")
    return notes


def _file_problem(error: OSError) -> str:
    """'NPA3887ts.csv is open in another program (often Excel) ...' for a locked file."""
    name = Path(error.filename).name if getattr(error, "filename", None) else "A file"
    if isinstance(error, PermissionError):
        return f"{name} is open in another program (often Excel) or is read-only. Close it and try again."
    return f"{name}: {error.strerror or error}."


def _backup(folder: Path, files: list[Path]) -> Path:
    backup = folder / "Backups" / datetime.now().strftime("%Y%m%d_%H%M%S")
    backup.mkdir(parents=True, exist_ok=True)
    for path in files:
        if path.exists():
            _copy(path, backup / path.name, blame=path)
    return backup


def _copy(source: Path, target: Path, blame: Path) -> None:
    """shutil.copy2, naming ``blame`` in the error (Windows' fast copy leaves the filename out)."""
    try:
        shutil.copy2(source, target)
    except OSError as error:
        if not error.filename:
            error.filename = str(blame)
        raise


def _same_bytes(a: Path, b: Path) -> bool:
    """True when two files hold the same bytes.

    filecmp remembers earlier answers by size and modified time, so in a long-running
    launcher a file rewritten with the same size inside one clock tick looked unchanged
    and was not copied. Clearing that memory makes it compare the bytes every time.
    """
    import filecmp

    filecmp.clear_cache()
    return filecmp.cmp(a, b, shallow=False)


def copy_table_gen_json(context: ProjectContext, json_path: Path) -> str | None:
    """After Table Gen, put this wave's questionnaire JSON in Data\\Merge for the
    Trend mapping, whether or not a merge has run (regenerated tables keep it
    current). Only for a trend job (Data\\Merge exists). A different copy already
    there is backed up to Data\\Merge\\Backups first. Returns a note, or None when
    nothing was copied."""
    folder = merge_folder(context)
    if folder is None or not json_path.is_file():
        return None
    target = folder / json_path.name
    if target.exists():
        if _same_bytes(json_path, target):
            return None
        backup = _backup(folder, [target])
        shutil.copy2(json_path, target)
        return (f"Updated {target.name} in Data\\Merge for the Trend mapping "
                f"(the older copy is in {backup.relative_to(folder.parent.parent)})")
    shutil.copy2(json_path, target)
    return f"Copied {json_path.name} to Data\\Merge for the Trend mapping"


def seed_first_merge(context: ProjectContext, new_data: Path | None = None) -> list[str]:
    """Before the first trend merge, put this wave's files in Data\\Merge.

    Project Startup copies the earlier wave's files there; this adds the
    current wave's: the data (``new_data``, else Data\\<survey id>.csv/.xlsx)
    and this survey's newest questionnaire file from Job\\Table Gen or its
    Extra Outputs subfolder (*JSON.json), so the Table Merger opens with every path filled. A
    different copy already there is backed up to Data\\Merge\\Backups first;
    the earlier wave's files are never touched. Once a merge has run,
    rerun_last_merge() keeps the data current instead. Returns one note per
    file copied.
    """
    folder = merge_folder(context)
    if folder is None or latest_merge_run(context) is not None:
        return []
    sources: list[Path] = []
    data = new_data
    if data is None:
        data_dir = resolve_relative_directory(context.project_root, ("Data",))
        candidates = [data_dir / f"{context.survey_id}{ext}" for ext in (".csv", ".xlsx")] if data_dir else []
        data = next((path for path in candidates if path.is_file()), None)
    if data is not None:
        sources.append(data)
    table_gen = resolve_relative_directory(context.project_root, ("Job", "Table Gen"))
    jsons = [p for folder in table_gen_folders(table_gen) for p in folder.glob("*JSON.json") if p.is_file()]
    if jsons:
        sources.append(max(jsons, key=lambda p: p.stat().st_mtime_ns))

    notes: list[str] = []
    for source in sources:
        target = folder / source.name
        if target.exists():
            if _same_bytes(source, target):
                continue
            backup = _backup(folder, [target])
            shutil.copy2(source, target)
            notes.append(f"Updated {target.name} in Data\\Merge for the first trend merge "
                         f"(the older copy is in {backup.relative_to(folder.parent.parent)})")
        else:
            shutil.copy2(source, target)
            notes.append(f"Copied {source.name} to Data\\Merge for the first trend merge")
    return notes


def rerun_last_merge(context: ProjectContext, new_data: Path, timeout: int = 900) -> AutorunResult:
    run_path = latest_merge_run(context)
    if run_path is None:
        return AutorunResult(
            "no_previous_merge", "No earlier merge in Data\\Merge; run Table Merger once to set the mapping."
        )
    folder = run_path.parent.parent
    try:
        run = json.loads(run_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return AutorunResult("failed", f"Could not read the last merge run {run_path.name}: {exc}")
    primary = _written_here(run["primary_path"], folder)
    secondary = _local(run["secondary_path"], folder)
    output = _written_here(run["output_path"], folder)
    # Every file the rerun writes: this wave's copy, the output and what the merge puts
    # beside it (catalog, record, reports, archive copy), and the copy in Data.
    problem = check_writes_inside(context.project_root, [primary, output, folder, output.parent.parent / output.name])
    if problem is not None:
        return AutorunResult("failed", problem)
    if not secondary.exists():
        return AutorunResult("failed", f"The earlier wave's file {secondary.name} is no longer in Data\\Merge.")
    if primary.suffix.casefold() != new_data.suffix.casefold():
        return AutorunResult(
            "failed", f"The last merge used {primary.name}, which is not a {new_data.suffix} like {new_data.name}."
        )

    try:
        command = build_rerun_command(run, folder)  # before any file is touched
    except FileNotFoundError as error:
        return AutorunResult("failed", str(error))
    # The catalog files: in Data\Merge\Catalog, or loose in Data\Merge for merges made before Nov 2026.
    catalogs = [
        base / name
        for base in (folder / "Catalog", folder)
        for name in (f"{output.stem}.catalog.json", "timeseries_master.json")
    ]
    try:
        backup = _backup(folder, [primary, output, *catalogs])
        _copy(new_data, primary, blame=primary)
    except OSError as error:
        # Most often the merge's copy of this wave, or the trend file, is open in Excel.
        return AutorunResult("failed", f"The merge was not rerun: {_file_problem(error)}")

    try:
        proc = subprocess.run(
            command,
            cwd=str(folder),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        return AutorunResult("failed", f"The merge did not finish within {timeout} seconds.", backup_dir=backup)
    lines = (proc.stdout + proc.stderr).splitlines()
    if proc.returncode != 0:
        tail = " | ".join(line for line in lines[-6:] if line.strip())
        return AutorunResult(
            "failed",
            f"The merge failed (previous files are in {backup}): {tail}",
            backup_dir=backup,
            log_lines=lines,
        )

    try:
        column_notes = keep_previous_columns(output, backup / output.name)
        if column_notes:
            # The merge already copied its output to Data; refresh that copy with the realigned columns.
            sys.path.insert(0, str(APP_ROOT / "pipelines" / "table_merger"))
            from sheet_merge_core import copy_trend_file_to_data

            copy_trend_file_to_data(output)
    except OSError as error:
        return AutorunResult(
            "failed",
            f"The merge ran, but its trend file could not be finished: {_file_problem(error)} "
            f"Then rerun the merge (previous files are in {backup}).",
            output_path=output, backup_dir=backup, log_lines=lines,
        )
    new_run_path = latest_merge_run(context)
    new_run = json.loads(new_run_path.read_text(encoding="utf-8")) if new_run_path and new_run_path != run_path else {}
    before, after = _mapping_pairs(run), _mapping_pairs(new_run)
    differences = [f"no longer mapped: {p} <- {s}" for p, s in sorted(before - after)]
    differences += [f"newly mapped: {p} <- {s}" for p, s in sorted(after - before)]
    keep = [line for line in lines if line.startswith(("Output: ", "Copied to Data: ", "Appended rows: ", "Carry-over"))]
    keep += [f"Trend file columns: {note}" for note in column_notes]
    detail = (
        f"Reran the last merge into {output.name} with the same mapping ({len(after)} columns)."
        if not differences
        else f"Reran the last merge into {output.name}, but the mapping changed in {len(differences)} place(s)."
    )
    return AutorunResult(
        "merged",
        detail,
        output_path=output,
        backup_dir=backup,
        mapping_count=len(after),
        mapping_differences=differences,
        log_lines=keep,
    )
