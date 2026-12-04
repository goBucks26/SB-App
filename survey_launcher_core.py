#!/usr/bin/env python3
"""Survey-aware project context and specialist-tool launching helpers."""

from __future__ import annotations

import filecmp
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


APP_ROOT = Path(__file__).resolve().parent
MANIFEST_RELATIVE_PATH = Path("Job") / ".surveyplatform" / "project.json"
SETTINGS_PATH = APP_ROOT / "survey_launcher_settings.json"
RECENT_PROJECT_LIMIT = 15
STARTUP_DIRECTORIES: tuple[tuple[str, ...], ...] = (
    ("Qst",),
    ("Job",),
    ("Data",),
    ("Data", "Partial"),
    ("Data", "Partial", "Banners"),
    ("Data", "Partial", "OEs"),
    ("Data", "Partial", "Results"),
    ("Job", "Table Gen"),
    ("Reports",),
)
# Older jobs keep open ends in "Open Ends"; startup reuses that instead of adding an empty OEs beside it.
STARTUP_DIRECTORY_ALIASES: dict[tuple[str, ...], tuple[tuple[str, ...], ...]] = {
    ("Data", "Partial", "OEs"): (("Data", "Partial", "Open Ends"),),
}


def _same_bytes(a, b) -> bool:
    """True when two files hold the same bytes (filecmp's remembered answers are cleared
    first: they are keyed by size and modified time, so a same-size rewrite within one
    clock tick could look unchanged in a long-running process)."""
    filecmp.clear_cache()
    return filecmp.cmp(a, b, shallow=False)


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def normalize_survey_id(value: str) -> str:
    compact = "".join(ch for ch in str(value).strip() if ch.isalnum() or ch in {"_", "-"}).upper()
    if not compact:
        raise ValueError("Survey ID is required.")
    if compact.isdigit():
        return f"NPA{compact}"
    match = re.fullmatch(r"NPA(\d+)", compact)
    if match:
        return f"NPA{match.group(1)}"
    return compact


def normalize_project_root(value: str | Path) -> Path:
    raw = str(value).strip()
    if not raw:
        raise ValueError("Project root is required.")
    root = Path(raw).expanduser()
    if not root.exists():
        raise FileNotFoundError(f"Project root does not exist: {root}")
    if not root.is_dir():
        raise NotADirectoryError(f"Project root is not a folder: {root}")
    return root.resolve()


def _find_child_case_insensitive(parent: Path, name: str) -> Path | None:
    direct = parent / name
    if direct.exists():
        return direct
    if not parent.exists() or not parent.is_dir():
        return None
    folded = name.casefold()
    try:
        for child in parent.iterdir():
            if child.is_dir() and child.name.casefold() == folded:
                return child
    except OSError:
        return None
    return None


def resolve_relative_directory(root: Path, parts: Iterable[str]) -> Path | None:
    current = root
    for part in parts:
        child = _find_child_case_insensitive(current, part)
        if child is None:
            return None
        current = child
    return current


def ensure_relative_directory(root: Path, parts: Iterable[str]) -> Path:
    current = root
    for part in parts:
        existing = _find_child_case_insensitive(current, part)
        current = existing if existing is not None else current / part
        current.mkdir(exist_ok=True)
    return current


@dataclass(frozen=True)
class ToolSpec:
    key: str
    label: str
    create_work_dir: tuple[str, ...] | None
    existing_work_dirs: tuple[tuple[str, ...], ...]
    entry_candidates: tuple[tuple[str, ...], ...]
    accepts_launch_context: bool = False
    create_on_launch: bool = True
    internal_action: str = ""
    # The app writes its outputs into its work folder (Table Gen), so a test
    # run points the work folder itself at the test folder.
    output_in_work_dir: bool = False
    # Older folders still used when they already hold one of the app's files
    # (folder parts, file pattern), checked before a new work folder is made.
    work_dirs_holding: tuple[tuple[tuple[str, ...], str], ...] = ()
    # Arguments always passed to the app (the dashboard opens on its Question Browser tab).
    extra_args: tuple[str, ...] = ()

    @property
    def folder_label(self) -> str:
        if self.create_work_dir is None:
            return "Project root"
        return str(Path(*self.create_work_dir))


TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        key="project_startup",
        label="Project Startup",
        create_work_dir=None,
        existing_work_dirs=(),
        entry_candidates=(),
        internal_action="project_startup",
    ),
    ToolSpec(
        # Run from the launcher (run_table_gen) on the job's final questionnaire,
        # without opening the Table Gen window.
        key="wincross",
        label="WinCross Table Generator",
        create_work_dir=("Job", "Table Gen"),
        existing_work_dirs=(("Job", "Table Gen"),),
        entry_candidates=(),
        create_on_launch=False,
        internal_action="table_gen",
    ),
    ToolSpec(
        # Run from the launcher (finish_build_job): builds Job\NPA####.job from the
        # prior wave's job, the trend merge's mapping and this wave's Table Gen
        # tables, then adds the new wave to the trend tables.
        key="wincross_job",
        label="WinCross Job",
        create_work_dir=("Job",),
        existing_work_dirs=(("Job",),),
        entry_candidates=(),
        create_on_launch=False,
        internal_action="build_job",
    ),
    ToolSpec(
        key="table_merger",
        label="Table Merger",
        create_work_dir=("Data",),
        existing_work_dirs=(("Data",),),
        entry_candidates=(
            ("pipelines", "table_merger", "dist", "sheet_merge_gui.exe"),
            ("pipelines", "table_merger", "sheetMerging_GUI.py"),
        ),
        create_on_launch=False,
    ),
    ToolSpec(
        key="open_end_coder",
        label="Open-End Coder",
        # The coding session is created in Data\Partial\OEs when the job has no open-end folder yet.
        create_work_dir=("Data", "Partial", "OEs"),
        existing_work_dirs=(
            ("Data", "Partial", "Open Ends"),
            ("Data", "Partial", "OEs"),
            ("Data", "Partial Data", "Open Ends"),
            ("Data", "Partial Data", "OEs"),
        ),
        entry_candidates=(
            ("pipelines", "open_end_coder", "dist", "oe_record_coder_gui.exe"),
            ("pipelines", "open_end_coder", "oe_record_coder_gui.py"),
            ("pipelines", "open_end_coder", "dist", "oe_codebook_gui.exe"),
            ("pipelines", "open_end_coder", "oe_codebook_gui.py"),
        ),
        accepts_launch_context=True,
        # A session an earlier launch made in Data stays there; coding is never moved.
        work_dirs_holding=((("Data",), "*.oe_session.sqlite"),),
    ),
    ToolSpec(
        key="quota_checker",
        label="Sample Quota Checker",
        create_work_dir=("Data",),
        existing_work_dirs=(("Data",),),
        entry_candidates=(
            ("pipelines", "sample_quota_checker", "dist", "sample_quota_checker.exe"),
            ("pipelines", "sample_quota_checker", "sample_quota_checker_gui.py"),
        ),
        create_on_launch=False,
    ),
    ToolSpec(
        key="weighting",
        label="Sample Weighting",
        create_work_dir=("Data",),
        existing_work_dirs=(("Data",),),
        entry_candidates=(("pipelines", "weighting", "weighting_gui.py"),),
        create_on_launch=False,
    ),
    ToolSpec(
        # Run from the launcher (run_trend_tables): adds the merged data's newest
        # wave to the "Trend Table - " tables in Job\NPA####.job, with no window.
        # The Trend Table Updater window still works on its own for glossary text.
        key="trend_table_updater",
        label="Trend Table Updater",
        create_work_dir=("Job",),
        existing_work_dirs=(("Job",),),
        entry_candidates=(),
        create_on_launch=False,
        internal_action="trend_tables",
    ),
    ToolSpec(
        key="auto_results",
        label="Auto Results",
        create_work_dir=("Data",),
        existing_work_dirs=(
            ("Data", "Partial", "Results"),
            ("Data", "Partial Data", "Results"),
            ("Data",),
        ),
        entry_candidates=(
            ("pipelines", "auto_results", "dist", "autoResults_gui.exe"),
            ("pipelines", "auto_results", "autoResults_GUI.py"),
        ),
        create_on_launch=False,
    ),
    ToolSpec(
        key="prelim_qc",
        label="Preliminary QC",
        create_work_dir=("Job",),
        existing_work_dirs=(("Job",),),
        entry_candidates=(),
        create_on_launch=False,
        internal_action="prelim_qc",
    ),
    ToolSpec(
        key="tomas",
        label="TOMAS",
        create_work_dir=("Qst", "Spanish Ver"),
        existing_work_dirs=(("Qst", "Spanish Ver"),),
        entry_candidates=(
            ("pipelines", "thomas_in_a_box", "dist", "tomas_pipeline_gui.exe"),
            ("pipelines", "thomas_in_a_box", "tomas_pipeline_gui.py"),
        ),
    ),
    ToolSpec(
        # The repository dashboard, opened on its Question Browser tab (searching
        # earlier jobs' questions). The browser workbench (run_survey_browser.bat)
        # is not listed: the launcher's own steps cover its tools.
        key="dashboard",
        label="Question Browser",
        create_work_dir=None,
        existing_work_dirs=(),
        entry_candidates=(("survey_platform_gui.py",),),
        create_on_launch=False,
        extra_args=("--tab", "Question Browser"),
    ),
)

TOOL_BY_KEY = {tool.key: tool for tool in TOOLS}
# Tools hidden unless their platform feature is turned on (see platform_features.py).
OPTIONAL_TOOL_FEATURES = {"tomas": "tomas"}


def active_tools(app_root: Path = APP_ROOT) -> tuple[ToolSpec, ...]:
    """TOOLS without optional tools whose feature is off (TOMAS is off by default)."""
    try:
        if str(app_root) not in sys.path:
            sys.path.insert(0, str(app_root))
        from platform_features import feature_enabled
    except Exception:
        return tuple(tool for tool in TOOLS if tool.key not in OPTIONAL_TOOL_FEATURES)
    return tuple(
        tool for tool in TOOLS
        if tool.key not in OPTIONAL_TOOL_FEATURES
        or feature_enabled(OPTIONAL_TOOL_FEATURES[tool.key], app_root / "survey_tool_config.json")
    )


@dataclass(frozen=True)
class ProjectContext:
    survey_id: str
    project_root: Path

    @classmethod
    def from_values(cls, survey_id: str, project_root: str | Path) -> "ProjectContext":
        return cls(normalize_survey_id(survey_id), normalize_project_root(project_root))

    @property
    def manifest_path(self) -> Path:
        return self.project_root / MANIFEST_RELATIVE_PATH

    def warnings(self) -> list[str]:
        found = {match.upper() for match in re.findall(r"NPA\d+", str(self.project_root), flags=re.IGNORECASE)}
        if found and self.survey_id not in found:
            values = ", ".join(sorted(found))
            return [f"The selected path contains {values}, but the survey ID is {self.survey_id}."]
        return []

    def existing_work_dir(self, tool: ToolSpec) -> Path | None:
        for parts in tool.existing_work_dirs:
            existing = resolve_relative_directory(self.project_root, parts)
            if existing is not None:
                return existing
        for parts, pattern in tool.work_dirs_holding:
            folder = resolve_relative_directory(self.project_root, parts)
            if folder is not None and any(path.is_file() for path in folder.glob(pattern)):
                return folder
        return self.project_root if tool.create_work_dir is None else None

    def ensure_work_dir(self, tool: ToolSpec) -> Path:
        existing = self.existing_work_dir(tool)
        if existing is not None:
            return existing
        if tool.create_work_dir is None:
            return self.project_root
        if not tool.create_on_launch:
            raise FileNotFoundError(
                f"Required folder is missing: {self.project_root.joinpath(*tool.create_work_dir)}\n"
                "Run Project Startup first."
            )
        return ensure_relative_directory(self.project_root, tool.create_work_dir)

    def source_root_for(self, tool: ToolSpec) -> Path:
        if tool.key == "wincross":
            qst = resolve_relative_directory(self.project_root, ("Qst",))
            if qst is not None:
                return qst
        return self.project_root

    def relative_display(self, path: Path) -> str:
        try:
            relative = path.resolve().relative_to(self.project_root)
        except (OSError, ValueError):
            return str(path)
        return str(relative) if relative.parts else "."


@dataclass(frozen=True)
class ProjectStartupCheck:
    missing_directories: tuple[Path, ...]
    source_docx: Path | None
    destination_docx: Path | None
    docx_status: str

    @property
    def status_label(self) -> str:
        if self.missing_directories:
            count = len(self.missing_directories)
            return f"{count} path{'s' if count != 1 else ''} missing"
        labels = {
            "missing_qst": "Qst folder missing",
            "no_final_docx": "Final DOCX not found",
            "not_copied": "Final DOCX pending",
            "source_newer": "Final DOCX update pending",
            "destination_conflict": "Review DOCX conflict",
            "current": "Ready",
        }
        return labels.get(self.docx_status, "Check project")


@dataclass(frozen=True)
class ProjectStartupResult:
    created_directories: tuple[Path, ...]
    existing_directories: tuple[Path, ...]
    source_docx: Path | None
    destination_docx: Path | None
    docx_action: str
    check: ProjectStartupCheck
    created_documents: tuple[Path, ...] = ()
    existing_documents: tuple[Path, ...] = ()
    results_macro_status: str = "not_run"  # emptied | not_run | failed
    results_macro_detail: str = ""
    pdf_status: str = "not_run"  # created | exists | stale | failed | not_run
    pdf_detail: str = ""
    pdf_paths: tuple[Path, ...] = ()  # questionnaire PDFs written or copied by this run
    document_notes: tuple[str, ...] = ()
    prior_job: Path | None = None  # the client's earlier job, when one was found


# Word documents Project Startup adds to the project root, named
# "<questionnaire name before Final> <suffix>.docx". Results starts as a copy of
# the Final questionnaire, Trend Marginals from its template, Cover as a copy of
# the client's previous job's cover; Tab and Trend Tables are blank.
STARTUP_DOCUMENT_SUFFIXES: tuple[str, ...] = ("Tab", "Trend Marginals", "Trend Tables", "Cover", "Results")
RESULTS_DOCUMENT_SUFFIX = "Results"
TREND_MARGINALS_SUFFIX = "Trend Marginals"
TREND_MARGINALS_TEMPLATE = APP_ROOT / "templates" / "Trend Marginals Template.docx"
# The cover for a client with no earlier job: NPAXXXX becomes the survey ID.
GENERIC_COVER_TEMPLATE = APP_ROOT / "templates" / "NPAXXXX Generic Cover.docx"
COVER_SUFFIX = "Cover"
_PROJECT_FOLDER_RE = re.compile(r"^NPA(\d+)\b", re.IGNORECASE)
_YEAR_FOLDER_RE = re.compile(r"^(19|20)\d{2}$")
# Template text replaced with the questionnaire's area: a district ("PA-10"),
# or a state or city on statewide and local polls ("Illinois", "Providence, RI").
AREA_PLACEHOLDER = "XX-NN"
# The questionnaire's title line starts with the survey ID and ends with the
# area: "NPA3887<tab>October 20-22, 2026<tab>PA-10", "NPA3830  July 2026<tab>Illinois".
_TITLE_LINE_RE = re.compile(r"^\s*NPA\d+", re.IGNORECASE)
# Normal.dotm macro run on a new Results copy. It must not show dialogs: Word
# runs hidden, so a MsgBox would hang startup. EmptyResults_Safe_v2 itself ends
# in a MsgBox; the Silent variant calls the same replacement routines without it.
RESULTS_EMPTY_MACRO = "EmptyResults_Safe_v2_Silent"
WORD_MACRO_TIMEOUT_SECONDS = 300

# Opens one document in a separate hidden Word and either runs a macro (then
# saves) or exports it to PDF (opened read-only, so the DOCX is never changed).
# If COM hands back a Word the user already has open, only this document is
# closed and Word is left running. Close and Quit take [ref] arguments because
# PowerShell otherwise binds them to Word's Close/Quit events and Word stays
# running in the background.
_WORD_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$path = $env:SURVEYPLATFORM_DOC
$action = $env:SURVEYPLATFORM_ACTION
$macro = $env:SURVEYPLATFORM_MACRO
$pdf = $env:SURVEYPLATFORM_PDF
$code = 0
$word = New-Object -ComObject Word.Application
$ownsWord = ($word.Documents.Count -eq 0)
$doc = $null
try {
    if ($ownsWord) { $word.Visible = $false }
    $word.DisplayAlerts = 0
    if ($action -eq 'pdf') {
        $doc = $word.Documents.Open($path, $false, $true, $false)
        $doc.ExportAsFixedFormat($pdf, 17)
        Write-Output 'OK'
    } else {
        $doc = $word.Documents.Open($path, $false, $false, $false)
        $doc.Activate()
        $ran = $true
        try {
            [void]$word.Run($macro)
        } catch {
            Write-Output "MACRO_ERROR: $($_.Exception.Message)"
            $ran = $false
            $code = 3
        }
        if ($ran) {
            $doc.Save()
            Write-Output 'OK'
        }
    }
} catch {
    Write-Output "WORD_ERROR: $($_.Exception.Message)"
    $code = 4
} finally {
    $noSave = 0
    if ($doc -ne $null) { try { $doc.Close([ref]$noSave) } catch { Write-Output "CLOSE_ERROR: $($_.Exception.Message)" } }
    if ($ownsWord) { try { $word.Quit([ref]$noSave) } catch { Write-Output "QUIT_ERROR: $($_.Exception.Message)" } }
    [void][Runtime.InteropServices.Marshal]::ReleaseComObject($word)
    [GC]::Collect()
    [GC]::WaitForPendingFinalizers()
}
exit $code
"""


def _run_word(env_extra: dict[str, str], what: str, timeout: int) -> tuple[bool, str, str]:
    """Run _WORD_SCRIPT; returns (ok, output, error detail)."""
    env = dict(os.environ, **env_extra)
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", _WORD_SCRIPT],
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except FileNotFoundError:
        return False, "", "PowerShell is not available, so Word could not be run."
    except subprocess.TimeoutExpired:
        return False, "", (
            f"Word did not finish {what} within {timeout} seconds (a Word dialog may be open). "
            "Check Task Manager for a leftover WINWORD.EXE."
        )
    output = (proc.stdout + proc.stderr).strip()
    if proc.returncode == 0 and "OK" in proc.stdout:
        leftover = " Word may still be running in the background." if "QUIT_ERROR" in output else ""
        return True, output, leftover
    if "WORD_ERROR" in output:
        detail = output.split("WORD_ERROR:", 1)[1].strip().splitlines()[0]
        return False, output, f"Word could not open or save the document: {detail}"
    last_line = output.splitlines()[-1] if output else f"exit code {proc.returncode}"
    return False, output, f"Word automation failed: {last_line}"


def export_pdf_with_word(document: Path, pdf: Path, timeout: int = WORD_MACRO_TIMEOUT_SECONDS) -> tuple[bool, str]:
    """Save document as pdf with Word's own PDF export (Word's Save as PDF). Returns (ok, detail)."""
    ok, _output, detail = _run_word(
        {"SURVEYPLATFORM_DOC": str(document), "SURVEYPLATFORM_ACTION": "pdf", "SURVEYPLATFORM_PDF": str(pdf)},
        "the PDF export",
        timeout,
    )
    if ok and not pdf.exists():
        return False, "Word reported success but no PDF was written."
    return (True, f"Saved {pdf.name}.{detail}") if ok else (False, detail)


def run_word_macro(document: Path, macro: str, timeout: int = WORD_MACRO_TIMEOUT_SECONDS) -> tuple[bool, str]:
    """Run a Word macro (e.g. from Normal.dotm) on document and save it. Returns (ok, detail)."""
    ok, output, detail = _run_word(
        {"SURVEYPLATFORM_DOC": str(document), "SURVEYPLATFORM_ACTION": "macro", "SURVEYPLATFORM_MACRO": macro},
        macro,
        timeout,
    )
    if ok:
        return True, f"Ran {macro}.{detail}"
    if "MACRO_ERROR" in output:
        macro_detail = output.split("MACRO_ERROR:", 1)[1].strip().splitlines()[0]
        return False, f"Word could not run {macro} (is it in Normal.dotm?): {macro_detail}"
    return False, detail


# "... Final", optionally followed by a date: "Final 10.19.26", "FINAL 9.30.26",
# "Final 10-19-2026", "Final_20261019". Phone/SMS versions end in another word.
FINAL_QUESTIONNAIRE_RE = re.compile(
    r"(?<![a-z])(?:final)+(?:[\s_-]+(?:\d{1,2}[./_-]\d{1,2}(?:[./_-]\d{2,4})?|\d{6}|\d{8}))?$",
    re.IGNORECASE,
)
NON_ENGLISH_QUESTIONNAIRE_RE = re.compile(r"\b(?:spanish|espa[nñ]ol)\b", re.IGNORECASE)


def is_final_questionnaire_name(stem: str) -> bool:
    stem = stem.strip()
    return bool(FINAL_QUESTIONNAIRE_RE.search(stem)) and not NON_ENGLISH_QUESTIONNAIRE_RE.search(stem)


def find_latest_final_docx(context: ProjectContext) -> Path | None:
    qst = resolve_relative_directory(context.project_root, ("Qst",))
    if qst is None:
        return None
    candidates: list[Path] = []
    try:
        paths = qst.rglob("*")
        for path in paths:
            if (
                path.is_file()
                and path.suffix.casefold() == ".docx"
                and not path.name.startswith("~$")
                and is_final_questionnaire_name(path.stem)
            ):
                candidates.append(path)
    except OSError:
        return None
    if not candidates:
        return None

    def sort_key(path: Path) -> tuple[int, str]:
        try:
            modified = path.stat().st_mtime_ns
        except OSError:
            modified = 0
        return modified, str(path).casefold()

    return max(candidates, key=sort_key)


def questionnaire_base_name(stem: str, fallback: str) -> str:
    """'NPA3887 Stelson PA-10 Track Week 2 Final 10.19.26' -> 'NPA3887 Stelson PA-10 Track Week 2'."""
    match = FINAL_QUESTIONNAIRE_RE.search(stem.strip())
    base = stem.strip()[: match.start()] if match else stem.strip()
    return base.rstrip(" _-") or fallback


def startup_document_paths(context: ProjectContext, source_docx: Path) -> tuple[Path, ...]:
    base = questionnaire_base_name(source_docx.stem, context.survey_id)
    return tuple(context.project_root / f"{base} {suffix}.docx" for suffix in STARTUP_DOCUMENT_SUFFIXES)


def questionnaire_area(source_docx: Path) -> str | None:
    """Last field of the questionnaire's title line: 'PA-10', 'Illinois', 'Providence, RI'."""
    from docx import Document

    try:
        paragraphs = Document(str(source_docx)).paragraphs[:10]
    except Exception:
        return None
    for paragraph in paragraphs:
        if _TITLE_LINE_RE.match(paragraph.text):
            fields = [f.strip() for f in paragraph.text.split("\t") if f.strip()]
            return fields[-1] if len(fields) > 1 else None
    return None


def _cover_in(project_folder: Path) -> Path | None:
    """The hand-made '<name> Cover.docx' in a project root (not drafts, not Table Gen output)."""
    try:
        covers = [
            p
            for p in project_folder.iterdir()
            if p.is_file()
            and p.suffix.casefold() == ".docx"
            and not p.name.startswith("~$")
            and p.stem.casefold().endswith(f" {COVER_SUFFIX.casefold()}")
        ]
    except OSError:
        return None
    return max(covers, key=lambda p: p.stat().st_mtime_ns) if covers else None


def find_prior_cover(project_root: Path, survey_id: str) -> Path | None:
    """Cover of the most recent earlier job for the same client.

    Looks at the sibling project folders first (Stelson\\2026\\NPA3880 for
    NPA3887), then widens one level at a time, up to the client folder (the one
    holding the year folders), so the first job of a year finds last year's
    cover and Bean\\2026\\General finds Bean\\2026\\Primary. At each level the
    highest NPA number below the current job that has a cover wins. Without a
    year folder only the sibling folders are searched: further up are other clients.

    A test project inside a real job, such as
    Stelson\\2026\\NPA3887 Track Week 2\\Job\\OG Clean\\NPA3887pt, searches from
    the enclosing job folder, so it finds the same prior cover the job would.
    """
    return _search_prior_jobs(project_root, survey_id, _cover_in)


def _client_search_levels(project_root: Path) -> tuple[list[Path], bool]:
    """Folders to search for earlier jobs, nearest first, and whether a year folder was found.

    From the job's parent up to and including the client folder above the year
    folder, at most three levels. A test project inside a job searches from
    the enclosing job folder.
    """
    base = next((p for p in project_root.parents if _PROJECT_FOLDER_RE.match(p.name)), project_root)
    levels: list[Path] = []
    level = base.parent
    while len(levels) < 3:
        levels.append(level)
        if _YEAR_FOLDER_RE.match(level.name):
            if len(levels) < 3:
                levels.append(level.parent)
            return levels, True
        level = level.parent
    return levels, False


def _archive_roots(app_root: Path = APP_ROOT) -> list[Path]:
    """The job archive's top folder: the configured repo source_root, if set and present."""
    try:
        config = json.loads((app_root / "survey_tool_config.json").read_text(encoding="utf-8"))
        configured = str((config.get("repo") or {}).get("source_root") or "").strip()
    except (OSError, ValueError, AttributeError):
        configured = ""
    return [Path(configured)] if configured and Path(configured).is_dir() else []


def _inside_client_folder(folder: Path) -> bool:
    """Whether folder sits inside the archive below its top level (a client folder,
    e.g. Gallego, or a district under one, e.g. HMP\\TX15), so its other jobs are
    the same client's. The archive's top folder is the configured source_root or
    a synced SharePoint library ("NPA Archive - Documents")."""
    def same(a: Path, b: Path) -> bool:
        try:
            return os.path.normcase(str(a.resolve())) == os.path.normcase(str(b.resolve()))
        except OSError:
            return False

    roots = _archive_roots()
    for ancestor in folder.parents:
        if any(same(ancestor, root) for root in roots) or ancestor.name.casefold().endswith(" - documents"):
            return True
    return False


def _search_prior_jobs(project_root: Path, survey_id: str, accept, require_year_layout: bool = False):
    """accept(folder) for the highest-numbered earlier job that it accepts, at the nearest level.

    With require_year_layout, a job outside a client\\year layout is searched only
    among its siblings, and only inside a client folder of the archive."""
    match = re.search(r"\d+", survey_id)
    if match is None:
        return None
    current = int(match.group(0))
    levels, has_year = _client_search_levels(project_root)
    if not has_year:
        if require_year_layout and not (levels and _inside_client_folder(levels[0])):
            return None
        # Without a client/year layout, the folders further up hold other clients' jobs.
        levels = levels[:1]
    for level in levels:
        best = None
        for pattern in ("*", "*/*", "*/*/*"):
            try:
                folders = list(level.glob(pattern))
            except OSError:
                continue
            for folder in folders:
                number_match = _PROJECT_FOLDER_RE.match(folder.name)
                if not number_match or not folder.is_dir():
                    continue
                number = int(number_match.group(1))
                if number >= current or (best is not None and number <= best[0]):
                    continue
                found = accept(folder)
                if found is not None:
                    best = (number, found)
        if best is not None:
            return best[1]
    return None


def prior_merge_inputs(prior_job: Path) -> tuple[list[Path], list[str]]:
    """The earlier job's files the first trend merge needs, and notes on any not found.

    - Its Table Gen questionnaire JSON (Job\\Table Gen\\*JSON.json or its Extra Outputs
      subfolder, newest if several).
    - Its sample-balanced trend file: NPA####tsSB.csv, else the one other
      NPA####ts...sb file (e.g. NPA3864tsRRsb.csv), ignoring backups; for a
      benchmark (no trend file yet), its NPA####SB.csv.
    """
    files: list[Path] = []
    notes: list[str] = []
    table_gen = resolve_relative_directory(prior_job, ("Job", "Table Gen"))
    jsons = [p for folder in table_gen_folders(table_gen) for p in folder.glob("*JSON.json") if p.is_file()]
    if jsons:
        files.append(max(jsons, key=lambda p: p.stat().st_mtime_ns))
    else:
        notes.append(f"{prior_job.name} has no questionnaire JSON in Job\\Table Gen to copy.")

    number = _PROJECT_FOLDER_RE.match(prior_job.name)
    data = resolve_relative_directory(prior_job, ("Data",))
    if number and data:
        prefix = f"npa{number.group(1)}ts"
        trend = [p for p in data.glob("*.csv") if p.stem.casefold().startswith(prefix)]
        exact = [p for p in trend if p.stem.casefold() == f"{prefix}sb"]
        variants = [
            p for p in trend if p.stem.casefold().endswith("sb") and "backup" not in p.stem.casefold() and p not in exact
        ]
        chosen = exact or (variants if len(variants) == 1 else [])
        if not chosen and not variants:
            # A benchmark has no trend file yet: its sample-balanced NPA####SB file is the earlier wave.
            chosen = [p for p in data.glob("*.csv") if p.stem.casefold() == f"npa{number.group(1)}sb"]
        if chosen:
            files.append(chosen[0])
        elif variants:
            notes.append(
                f"{prior_job.name} has several sample-balanced files ({', '.join(p.name for p in variants)}); "
                "copy the right one to Data\\Merge by hand."
            )
        else:
            notes.append(f"{prior_job.name} has no sample-balanced trend file (NPA####tsSB.csv) to copy.")
    else:
        notes.append(f"{prior_job.name} has no Data folder to copy a trend file from.")
    return files, notes


def find_prior_job(project_root: Path, survey_id: str, needs_job_file: bool = False) -> Path | None:
    """The client's most recent earlier job folder (NPA3880 Track Week 3 for NPA3887).

    Searches like find_prior_cover inside the archive's client/year layout. A
    client without year folders (Gallego\\NPA####, HMP\\TX15\\NPA####) searches
    the job's sibling folders; a job outside a client folder of the archive
    (e.g. a demo folder on the Desktop) finds none. With needs_job_file, an
    earlier folder without a WinCross job in Job (a focus group) is skipped.
    """
    def accept(folder: Path) -> Path | None:
        if not needs_job_file:
            return folder
        job_dir = resolve_relative_directory(folder, ("Job",))
        return folder if job_dir is not None and any(p.is_file() for p in job_dir.glob("*.job")) else None

    return _search_prior_jobs(project_root, survey_id, accept, require_year_layout=True)


def _write_cover(path: Path, project_root: Path, survey_id: str) -> str:
    from docx import Document

    prior = find_prior_cover(project_root, survey_id)
    if prior is None:
        if not GENERIC_COVER_TEMPLATE.is_file():
            Document().save(str(path))
            return (f"No cover found in an earlier job for this client, and the generic cover "
                    f"template not found ({GENERIC_COVER_TEMPLATE}); created a blank Cover.")
        shutil.copy2(GENERIC_COVER_TEMPLATE, path)
        note = "No cover found in an earlier job for this client; started from the generic cover"
        try:
            from cover_prep import fill_generic_cover

            replaced = fill_generic_cover(path, survey_id)
        except Exception as exc:  # the copy is still usable; report and move on
            return f"{note}. Could not fill in the survey ID: {exc}"
        filled = f"{survey_id} filled in" if replaced else "survey ID not filled in"
        return f"{note} ({filled}). Fill in NAME, LOCATION, MONTH YEAR and the OVERVIEW by hand."
    shutil.copy2(prior, path)
    note = f"Cover copied from the prior job: {prior}"
    try:
        from cover_prep import prepare_copied_cover

        changes = prepare_copied_cover(path, survey_id)
    except Exception as exc:  # the copy is still usable; report and move on
        return f"{note}. Could not mark it up for this survey: {exc}"
    note += (
        f". Survey ID updated in {changes.survey_ids_replaced} place(s); "
        f"{changes.highlights} item(s) highlighted to update (dates, sample numbers, "
        "margin of error, weighting)."
    )
    return " ".join([note, *changes.notes])


def _write_trend_marginals(path: Path, source_docx: Path) -> str:
    """Create Trend Marginals from its template with XX-NN set to the area; returns a log note."""
    from docx import Document

    if not TREND_MARGINALS_TEMPLATE.exists():
        Document().save(str(path))
        return f"Trend Marginals template not found ({TREND_MARGINALS_TEMPLATE}); created a blank document."
    area = questionnaire_area(source_docx)
    document = Document(str(TREND_MARGINALS_TEMPLATE))
    if area:
        for paragraph in document.paragraphs:
            for run in paragraph.runs:
                if AREA_PLACEHOLDER in run.text:
                    run.text = run.text.replace(AREA_PLACEHOLDER, area)
    document.save(str(path))
    if area:
        return f"Trend Marginals made from the template for {area}."
    return (
        "Trend Marginals made from the template; the questionnaire has no title line "
        f"ending in a district or area, so {AREA_PLACEHOLDER} was left in."
    )


def _create_startup_documents(
    paths: Iterable[Path], source_docx: Path, context: ProjectContext
) -> tuple[list[Path], list[Path], list[str]]:
    from docx import Document

    created: list[Path] = []
    existing: list[Path] = []
    notes: list[str] = []
    for path in paths:
        if path.exists():
            existing.append(path)
            continue
        if path.stem.endswith(f" {RESULTS_DOCUMENT_SUFFIX}"):
            shutil.copy2(source_docx, path)
        elif path.stem.endswith(f" {TREND_MARGINALS_SUFFIX}"):
            notes.append(_write_trend_marginals(path, source_docx))
        elif path.stem.endswith(f" {COVER_SUFFIX}"):
            notes.append(_write_cover(path, context.project_root, context.survey_id))
        else:
            Document().save(str(path))
        created.append(path)
    return created, existing, notes


def _find_startup_directory(root: Path, parts: tuple[str, ...]) -> Path | None:
    for candidate in (parts, *STARTUP_DIRECTORY_ALIASES.get(parts, ())):
        found = resolve_relative_directory(root, candidate)
        if found is not None:
            return found
    return None


def inspect_project_startup(context: ProjectContext) -> ProjectStartupCheck:
    missing: list[Path] = []
    for parts in STARTUP_DIRECTORIES:
        if _find_startup_directory(context.project_root, parts) is None:
            missing.append(context.project_root.joinpath(*parts))

    qst = resolve_relative_directory(context.project_root, ("Qst",))
    source = find_latest_final_docx(context)
    if qst is None:
        return ProjectStartupCheck(tuple(missing), None, None, "missing_qst")
    if source is None:
        return ProjectStartupCheck(tuple(missing), None, None, "no_final_docx")

    table_gen = resolve_relative_directory(context.project_root, ("Job", "Table Gen"))
    destination = (table_gen / source.name) if table_gen is not None else None
    if destination is None or not destination.exists():
        return ProjectStartupCheck(tuple(missing), source, destination, "not_copied")
    try:
        if _same_bytes(source, destination):
            status = "current"
        elif source.stat().st_mtime_ns > destination.stat().st_mtime_ns:
            status = "source_newer"
        else:
            status = "destination_conflict"
    except OSError:
        status = "destination_conflict"
    return ProjectStartupCheck(tuple(missing), source, destination, status)


def _questionnaire_pdf(
    source: Path, table_gen_copy: Path | None, use_word: bool
) -> tuple[str, str, list[Path]]:
    """Make "<Final>.pdf" beside the Final DOCX in Qst (where the launcher's
    Table Gen looks for DOCX/PDF pairs) and copy it beside the Table Gen DOCX.
    An existing PDF is never replaced; one older than the DOCX is reported."""
    pdf = source.with_suffix(".pdf")
    written: list[Path] = []
    if pdf.exists():
        if pdf.stat().st_mtime_ns < source.stat().st_mtime_ns:
            status, detail = "stale", f"{pdf.name} is older than the DOCX; left as is. Re-save it from Word if the DOCX changed."
        else:
            status, detail = "exists", f"{pdf.name} already exists."
    elif use_word:
        ok, detail = export_pdf_with_word(source, pdf)
        status = "created" if ok else "failed"
        if ok:
            written.append(pdf)
    else:
        return "not_run", "PDF not made (Word step not requested).", written
    if status in ("created", "exists") and table_gen_copy is not None:
        copy = table_gen_copy.with_suffix(".pdf")
        if not copy.exists():
            shutil.copy2(pdf, copy)
            written.append(copy)
            detail += f" Copied to {copy.parent.name}."
    return status, detail, written


def run_project_startup(context: ProjectContext, use_word: bool = False) -> ProjectStartupResult:
    """Create the standard layout, copy the Final DOCX, and add the working documents.

    With use_word, Word also saves the Final questionnaire as PDF (Qst and
    Table Gen) and empties a newly created Results copy with RESULTS_EMPTY_MACRO.
    The launcher turns this on; tests and scripted runs leave it off so they
    never start Word.
    """
    created: list[Path] = []
    existing: list[Path] = []
    for parts in STARTUP_DIRECTORIES:
        found = _find_startup_directory(context.project_root, parts)
        if found is not None:
            existing.append(found)
            continue
        created.append(ensure_relative_directory(context.project_root, parts))

    # A client with an earlier job is a trend job: give it Data\Merge for the merge.
    prior_job = find_prior_job(context.project_root, context.survey_id)
    merge_notes: list[str] = []
    if prior_job is not None:
        merge = resolve_relative_directory(context.project_root, ("Data", "Merge"))
        if merge is None:
            merge = ensure_relative_directory(context.project_root, ("Data", "Merge"))
            created.append(merge)
            # A new Merge folder gets the earlier wave's inputs (copied; the earlier job keeps its files).
            inputs, merge_notes = prior_merge_inputs(prior_job)
            for source_file in inputs:
                target = merge / source_file.name
                if not target.exists():
                    shutil.copy2(source_file, target)
                    merge_notes.append(f"Copied {source_file.name} from {prior_job.name} to Data\\Merge.")
        else:
            existing.append(merge)

    source = find_latest_final_docx(context)
    destination: Path | None = None
    action = "no_final_docx"
    if source is not None:
        table_gen = resolve_relative_directory(context.project_root, ("Job", "Table Gen"))
        assert table_gen is not None
        destination = table_gen / source.name
        if not destination.exists():
            shutil.copy2(source, destination)
            action = "copied"
        else:
            try:
                same = _same_bytes(source, destination)
                source_is_newer = source.stat().st_mtime_ns > destination.stat().st_mtime_ns
            except OSError:
                same = False
                source_is_newer = False
            if same:
                action = "already_current"
            elif source_is_newer:
                shutil.copy2(source, destination)
                action = "updated"
            else:
                action = "destination_conflict"

    created_docs: list[Path] = []
    existing_docs: list[Path] = []
    document_notes: list[str] = []
    macro_status, macro_detail = "not_run", ""
    pdf_status, pdf_detail, pdf_paths = "not_run", "", []
    if source is not None:
        # The Table Gen DOCX only gets the PDF when it is the same questionnaire.
        table_gen_copy = destination if action in ("copied", "updated", "already_current") else None
        pdf_status, pdf_detail, pdf_paths = _questionnaire_pdf(source, table_gen_copy, use_word)
        created_docs, existing_docs, document_notes = _create_startup_documents(
            startup_document_paths(context, source), source, context
        )
        new_results = [p for p in created_docs if p.stem.endswith(f" {RESULTS_DOCUMENT_SUFFIX}")]
        if new_results and use_word:
            ok, macro_detail = run_word_macro(new_results[0], RESULTS_EMPTY_MACRO)
            macro_status = "emptied" if ok else "failed"
        elif new_results:
            macro_detail = "Results copy left as the questionnaire (Word step not requested)."
        else:
            macro_detail = "Results document already existed; left unchanged."

    return ProjectStartupResult(
        created_directories=tuple(created),
        existing_directories=tuple(existing),
        source_docx=source,
        destination_docx=destination,
        docx_action=action,
        check=inspect_project_startup(context),
        created_documents=tuple(created_docs),
        existing_documents=tuple(existing_docs),
        results_macro_status=macro_status,
        results_macro_detail=macro_detail,
        pdf_status=pdf_status,
        pdf_detail=pdf_detail,
        pdf_paths=tuple(pdf_paths),
        document_notes=tuple(document_notes) + tuple(merge_notes),
        prior_job=prior_job,
    )


def _default_manifest(context: ProjectContext) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "survey_id": context.survey_id,
        "project_root": ".",
        "created_at": utc_now(),
        "updated_at": utc_now(),
        "tools": {},
    }


def load_manifest(context: ProjectContext) -> dict[str, Any]:
    path = context.manifest_path
    if not path.exists():
        return _default_manifest(context)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Could not read project manifest: {path}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"Invalid project manifest: {path}")
    data.setdefault("schema_version", 1)
    data["survey_id"] = context.survey_id
    data["project_root"] = "."
    data.setdefault("created_at", utc_now())
    data.setdefault("tools", {})
    return data


def save_manifest(context: ProjectContext, data: dict[str, Any]) -> Path:
    data["survey_id"] = context.survey_id
    data["project_root"] = "."
    data["updated_at"] = utc_now()
    path = context.manifest_path
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2), encoding="utf-8")
    temporary.replace(path)
    return path


def record_tool_launch(context: ProjectContext, tool: ToolSpec, work_dir: Path) -> Path:
    manifest = load_manifest(context)
    tools = manifest.setdefault("tools", {})
    if not isinstance(tools, dict):
        tools = {}
        manifest["tools"] = tools
    tools[tool.key] = {
        "work_dir": context.relative_display(work_dir),
        "last_launched_at": utc_now(),
    }
    return save_manifest(context, manifest)


def resolve_tool_entry(tool: ToolSpec, app_root: Path = APP_ROOT) -> Path:
    if tool.internal_action:
        raise ValueError(f"{tool.label} is an internal launcher action.")
    for parts in tool.entry_candidates:
        candidate = app_root.joinpath(*parts)
        if candidate.exists() and candidate.is_file():
            return candidate
    tried = "\n".join(str(app_root.joinpath(*parts)) for parts in tool.entry_candidates)
    raise FileNotFoundError(f"No launcher was found for {tool.label}. Tried:\n{tried}")


PYTHON_OVERRIDE_ENV = "SURVEY_PLATFORM_PYTHON"
# Tried in order when the launcher runs as an EXE: windowless first, like run_survey_ops_lite.bat.
PYTHON_CANDIDATES: tuple[tuple[str, ...], ...] = (("pyw", "-3"), ("py", "-3"), ("pythonw",), ("python",))


def python_command() -> list[str]:
    """How to run a .py tool. From source that is this Python. In the packaged
    launcher sys.executable is the launcher EXE itself, so use an installed
    Python: SURVEY_PLATFORM_PYTHON if set, else the first of pyw / py / pythonw
    / python on PATH (skipping the Microsoft Store stub)."""
    if not getattr(sys, "frozen", False):
        return [sys.executable]
    override = os.environ.get(PYTHON_OVERRIDE_ENV, "").strip().strip('"')
    if override:
        if Path(override).is_file() or shutil.which(override):
            return [override]
        raise FileNotFoundError(f"{PYTHON_OVERRIDE_ENV} is set to {override}, but that Python was not found.")
    for name, *args in PYTHON_CANDIDATES:
        found = shutil.which(name)
        if found and "windowsapps" not in found.casefold():
            return [found, *args]
    raise FileNotFoundError(
        "This tool runs from its Python source, but no Python 3 was found on this PC.\n"
        "Install Python 3 from python.org (tick \"Add python.exe to PATH\"), "
        f"or set {PYTHON_OVERRIDE_ENV} to the full path of python.exe."
    )


def build_tool_command(
    context: ProjectContext,
    tool: ToolSpec,
    work_dir: Path,
    *,
    app_root: Path = APP_ROOT,
    python_executable: str | None = None,
) -> list[str]:
    entry = resolve_tool_entry(tool, app_root)
    if entry.suffix.casefold() == ".py":
        python = [python_executable] if python_executable else python_command()
        command = [*python, str(entry)]
    elif entry.suffix.casefold() in {".bat", ".cmd"}:
        command = ["cmd", "/c", str(entry)]
    else:
        command = [str(entry)]
    command.extend(tool.extra_args)

    if tool.accepts_launch_context:
        command.extend(
            [
                "--survey-id",
                context.survey_id,
                "--project-root",
                str(context.project_root),
                "--work-dir",
                str(work_dir),
                "--source-root",
                str(context.source_root_for(tool)),
            ]
        )
    return command


TEST_RUN_FOLDER = "PlatformTest"


def test_output_dir(context: ProjectContext, *, create: bool = True) -> Path:
    """Where test runs write: <project>/PlatformTest. Inside it each app keeps
    its usual layout (Job\\Table Gen, Data\\Merge, ...), as in the project."""
    folder = resolve_relative_directory(context.project_root, (TEST_RUN_FOLDER,))
    if folder is None:
        folder = context.project_root / TEST_RUN_FOLDER
    if create:
        folder.mkdir(parents=True, exist_ok=True)
    return folder


def mirror_in_test_dir(context: ProjectContext, path: Path, *, create: bool = True) -> Path:
    """The test-run copy of a project folder: <project>\\Data\\Merge becomes
    <project>\\PlatformTest\\Data\\Merge. A folder outside the project maps to
    the test folder itself."""
    root = test_output_dir(context, create=create)
    try:
        relative = path.resolve().relative_to(context.project_root.resolve())
    except (OSError, ValueError):
        relative = None
    if relative is not None and relative.parts and relative.parts[0].casefold() == TEST_RUN_FOLDER.casefold():
        target = path  # already inside the test folder
    else:
        target = root.joinpath(*relative.parts) if relative is not None else root
    if create:
        target.mkdir(parents=True, exist_ok=True)
    return target


def tool_work_parts(context: ProjectContext, tool: ToolSpec) -> tuple[str, ...]:
    """The app's usual work folder, relative to the project, without creating it."""
    existing = context.existing_work_dir(tool)
    if existing is not None:
        try:
            return existing.resolve().relative_to(context.project_root.resolve()).parts
        except (OSError, ValueError):
            pass
    return tool.create_work_dir or ()


def tool_base_environment(environ: dict[str, str] | None = None, bundle: str | None = None) -> dict[str, str]:
    """This process's environment, minus what the packaged launcher EXE set for
    itself: Tcl/Tk paths into its temporary unpack folder (gone once the
    launcher closes, so a Python tool's Tk would fail to start) and
    PyInstaller's own variables (which would confuse a packaged tool)."""
    env = dict(os.environ if environ is None else environ)
    bundle = bundle if bundle is not None else getattr(sys, "_MEIPASS", None)
    if not bundle:
        return env
    folded = os.path.normcase(os.path.abspath(bundle))
    for key in list(env):
        if key.startswith(("_PYI", "_MEIPASS")):
            del env[key]
        elif key in {"TCL_LIBRARY", "TK_LIBRARY"} and os.path.normcase(os.path.abspath(env[key])).startswith(folded):
            del env[key]
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"  # a packaged tool unpacks its own copy
    return env


def build_launch_environment(
    context: ProjectContext, tool: ToolSpec, work_dir: Path, *, output_dir: Path | None = None,
) -> dict[str, str]:
    """Environment for an app: the project, its work folder, and where outputs go
    (``output_dir`` is the app's folder inside PlatformTest during a test run)."""
    env = tool_base_environment()
    env.update(
        {
            "SURVEY_PLATFORM_SURVEY_ID": context.survey_id,
            "SURVEY_PLATFORM_PROJECT_ROOT": str(context.project_root),
            "SURVEY_PLATFORM_WORK_DIR": str(work_dir),
            "SURVEY_PLATFORM_SOURCE_ROOT": str(context.source_root_for(tool)),
            "SURVEY_PLATFORM_TOOL": tool.key,
            "SURVEY_PLATFORM_OUTPUT_DIR": str(output_dir or work_dir),
            "SURVEY_PLATFORM_TEST_RUN": "1" if output_dir is not None else "",
            "SURVEY_PLATFORM_TEST_DIR": str(test_output_dir(context, create=False)) if output_dir is not None else "",
        }
    )
    return env


def launch_tool(
    context: ProjectContext,
    tool: ToolSpec,
    *,
    app_root: Path = APP_ROOT,
    test_run: bool = False,
) -> tuple[subprocess.Popen[Any], Path, list[str]]:
    """Open an app for the project. With ``test_run`` its outputs go to the
    same place inside the project's PlatformTest folder (Job\\Table Gen becomes
    PlatformTest\\Job\\Table Gen); inputs still come from the usual folders."""
    if tool.internal_action:
        raise ValueError(f"{tool.label} must be run inside the Survey Launcher.")
    output_dir = (
        mirror_in_test_dir(context, context.project_root.joinpath(*tool_work_parts(context, tool)))
        if test_run else None
    )
    work_dir = output_dir if output_dir is not None and tool.output_in_work_dir else context.ensure_work_dir(tool)
    command = build_tool_command(context, tool, work_dir, app_root=app_root)
    process = subprocess.Popen(
        command,
        cwd=str(work_dir),
        env=build_launch_environment(context, tool, work_dir, output_dir=output_dir),
    )
    record_tool_launch(context, tool, work_dir)
    return process, work_dir, command


def load_launcher_settings(path: Path = SETTINGS_PATH) -> dict[str, Any]:
    if not path.exists():
        return {"schema_version": 1, "recent_projects": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"schema_version": 1, "recent_projects": []}
    if not isinstance(data, dict):
        return {"schema_version": 1, "recent_projects": []}
    data.setdefault("schema_version", 1)
    data.setdefault("recent_projects", [])
    return data


def save_launcher_settings(data: dict[str, Any], path: Path = SETTINGS_PATH) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2), encoding="utf-8")
    temporary.replace(path)
    return path


def remember_project(
    context: ProjectContext,
    *,
    settings_path: Path = SETTINGS_PATH,
    limit: int = RECENT_PROJECT_LIMIT,
) -> dict[str, Any]:
    settings = load_launcher_settings(settings_path)
    recent = settings.get("recent_projects")
    if not isinstance(recent, list):
        recent = []
    root_key = os.path.normcase(str(context.project_root))
    filtered = [
        item
        for item in recent
        if isinstance(item, dict) and os.path.normcase(str(item.get("project_root", ""))) != root_key
    ]
    filtered.insert(
        0,
        {
            "survey_id": context.survey_id,
            "project_root": str(context.project_root),
            "last_opened_at": utc_now(),
        },
    )
    settings["recent_projects"] = filtered[: max(limit, 1)]
    settings["last_survey_id"] = context.survey_id
    settings["last_project_root"] = str(context.project_root)
    save_launcher_settings(settings, settings_path)
    return settings


def _import_pipeline_module(folder: str, module: str, app_root: Path = APP_ROOT) -> Any:
    path = str(app_root / "pipelines" / folder)
    if path not in sys.path:
        sys.path.insert(0, path)
    return __import__(module)


def run_prelim_qc(
    context: ProjectContext, *, app_root: Path = APP_ROOT, test_run: bool = False,
) -> tuple[Path, dict[str, int], Any]:
    """Run the preliminary QC into Job/QC/<timestamp> (PlatformTest/Job/QC/<timestamp>
    during a test run) and return the report path. A test run checks the tables and
    questionnaire a test Table Gen run wrote to PlatformTest, when there are any."""
    prelim_qc = _import_pipeline_module("qc_checker", "prelim_qc", app_root)
    inputs = prelim_qc.find_inputs(context.project_root, context.survey_id)
    if test_run:
        inputs = prefer_test_table_gen(context, inputs, prelim_qc.find_inputs)
    report = prelim_qc.run_checks(inputs)
    job_dir = ensure_relative_directory(context.project_root, ("Job",))
    base = mirror_in_test_dir(context, job_dir) if test_run else job_dir
    out_dir = base / "QC" / datetime.now().strftime("%Y%m%d_%H%M%S")
    md_path, _csv_path = prelim_qc.write_report(report, out_dir, context.survey_id)
    counts: dict[str, int] = {}
    for issue in report.issues:
        counts[issue.severity] = counts.get(issue.severity, 0) + 1
    record_tool_launch(context, TOOL_BY_KEY["prelim_qc"], job_dir)
    return md_path, counts, inputs


def prefer_test_table_gen(context: ProjectContext, inputs: Any, find_inputs) -> Any:
    """QC inputs for a test run: Table Gen's tables and questionnaire from
    PlatformTest when a test run made them. A finished Job\\NPA####.job in the
    live job still wins over generated tables."""
    test_root = resolve_relative_directory(context.project_root, (TEST_RUN_FOLDER,))
    if test_root is None:
        return inputs
    test = find_inputs(test_root, context.survey_id)
    live_job = inputs.tables_path is not None and inputs.tables_path.suffix.casefold() == ".job"
    return replace(
        inputs,
        tables_path=inputs.tables_path if live_job or test.tables_path is None else test.tables_path,
        questionnaire_json=test.questionnaire_json or inputs.questionnaire_json,
    )


TABLE_GEN_EXTRA_FOLDER = "Extra Outputs"
TABLE_GEN_LOG = "Table Gen log.txt"


def table_gen_folders(table_gen: Path | None) -> list[Path]:
    """Where Table Gen's files may be: Job\\Table Gen and its Extra Outputs
    subfolder (RAW, BANNERS and COVER since Nov 2026; the JSON went there too
    until Dec 2026, and is in Table Gen itself before and after)."""
    if table_gen is None:
        return []
    extra = resolve_relative_directory(table_gen, (TABLE_GEN_EXTRA_FOLDER,))
    return [table_gen, extra] if extra is not None else [table_gen]


@dataclass(frozen=True)
class TableGenRun:
    """One Table Gen run: the final questionnaire (DOCX and its PDF) and every output.
    TABLES and the questionnaire JSON go in Job\\Table Gen, everything else in
    Job\\Table Gen\\Extra Outputs (both inside PlatformTest during a test run)."""

    docx: Path
    pdf: Path
    tables: Path
    raw: Path
    json: Path
    banners: Path
    cover: Path
    log: Path

    @property
    def output_dir(self) -> Path:
        return self.tables.parent

    def arguments(self) -> list[str]:
        return [
            "--docx", str(self.docx), "--pdf", str(self.pdf),
            "--raw-out", str(self.raw), "--json-out", str(self.json), "--tables-out", str(self.tables),
            "--banners-out", str(self.banners), "--cover-out", str(self.cover), "--ignore-config",
        ]


def plan_table_gen(context: ProjectContext, *, test_run: bool = False) -> TableGenRun:
    """The run for this job: its newest final questionnaire DOCX in Job\\Table Gen
    (Project Startup copies it there with its PDF)."""
    table_gen = resolve_relative_directory(context.project_root, ("Job", "Table Gen"))
    if table_gen is None:
        raise FileNotFoundError("Job\\Table Gen is missing. Run Project Startup first.")
    finals = [
        p for p in table_gen.glob("*.docx")
        if p.is_file() and not p.name.startswith("~$") and is_final_questionnaire_name(p.stem)
    ]
    if not finals:
        raise FileNotFoundError(
            "No final questionnaire DOCX in Job\\Table Gen. Run Project Startup to copy it from Qst."
        )
    docx = max(finals, key=lambda p: p.stat().st_mtime)
    pdf = docx.with_suffix(".pdf")
    if not pdf.is_file():
        raise FileNotFoundError(
            f"{docx.name} has no PDF beside it in Job\\Table Gen. Run Project Startup to make it."
        )
    out = mirror_in_test_dir(context, table_gen) if test_run else table_gen
    extra = resolve_relative_directory(out, (TABLE_GEN_EXTRA_FOLDER,)) or out / TABLE_GEN_EXTRA_FOLDER
    stem = docx.stem
    return TableGenRun(
        docx=docx,
        pdf=pdf,
        tables=out / f"{stem}TABLES.autogen.txt",
        raw=extra / f"{stem}RAW.txt",
        json=out / f"{stem}JSON.json",
        banners=extra / f"{stem}BANNERS.autogen.txt",
        cover=extra / f"{stem}COVER.autogen.docx",
        log=extra / TABLE_GEN_LOG,
    )


def run_table_gen(run: TableGenRun, *, app_root: Path = APP_ROOT) -> tuple[int, str]:
    """Run Table Gen's pipeline for one questionnaire, with no window. Returns
    (exit code, output); the output is also saved to the run's log file."""
    wrapper = app_root / "pipelines" / "wincross_table_generator" / "unified_pipeline.py"
    if not wrapper.is_file():
        raise FileNotFoundError(f"Table Gen's pipeline was not found: {wrapper}")
    command = [*python_command(), str(wrapper), *run.arguments()]
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    result = subprocess.run(
        command, cwd=str(wrapper.parent), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", creationflags=flags,
    )
    output = result.stdout or ""
    try:
        run.log.parent.mkdir(parents=True, exist_ok=True)
        run.log.write_text(f"{' '.join(command)}\n\n{output}", encoding="utf-8")
    except OSError:
        pass
    if result.returncode == 0 and not run.tables.is_file():
        return 1, output + f"\nThe tables file was not written: {run.tables}"
    return result.returncode, output


QUOTA_RESULT_RELATIVE_PATH = Path("Job") / ".surveyplatform" / "quota_check.json"


def run_daily_quota_check(context: ProjectContext, *, app_root: Path = APP_ROOT, timeout: int = 300) -> dict:
    """The Quota Checker's daily check on the job's live Data (quota_daily.py), in its own
    Python process (the packaged launcher has no pandas). Returns its summary:
    {"status": "ran" | "not_confirmed" | "no_files" | "failed", "message", "lines", ...},
    also saved (with when it ran) for the launcher's Quota check row."""
    summary = _daily_quota_summary(context, app_root, timeout)
    save_quota_result(context, summary)
    return summary


def save_quota_result(context: ProjectContext, summary: dict) -> Path | None:
    """Keep the latest quota check in Job\\.surveyplatform\\quota_check.json; None if it can't."""
    path = context.project_root / QUOTA_RESULT_RELATIVE_PATH
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({**summary, "checked_at": utc_now()}, indent=2), encoding="utf-8")
    except OSError:
        return None
    return path


def load_quota_result(context: ProjectContext) -> dict | None:
    path = context.project_root / QUOTA_RESULT_RELATIVE_PATH
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and "status" in data else None


def _daily_quota_summary(context: ProjectContext, app_root: Path, timeout: int) -> dict:
    script = app_root / "pipelines" / "sample_quota_checker" / "quota_daily.py"
    data_dir = resolve_relative_directory(context.project_root, ("Data",))
    if data_dir is None or not script.is_file():
        return {"status": "no_files", "message": "Quota check skipped: no Data folder.", "lines": []}
    command = [*python_command(), str(script), "--data-dir", str(data_dir), "--survey-id", context.survey_id]
    try:
        done = subprocess.run(
            command, cwd=str(script.parent), capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"status": "failed", "message": f"Quota check could not run: {exc}", "lines": []}
    for line in reversed(done.stdout.strip().splitlines()):
        try:
            summary = json.loads(line)
        except ValueError:
            continue
        if isinstance(summary, dict) and "status" in summary:
            return summary
    tail = (done.stderr or done.stdout).strip().splitlines()[-1:] or [f"exit code {done.returncode}"]
    return {"status": "failed", "message": f"Quota check could not run: {tail[0]}", "lines": []}


TREND_BACKUP_FOLDER = "Backups"


def job_file(context: ProjectContext) -> Path | None:
    """The job's WinCross job file, Job\\NPA####.job, if it is there."""
    job_dir = resolve_relative_directory(context.project_root, ("Job",))
    wanted = f"{context.survey_id}.job".casefold()
    if job_dir is None:
        return None
    return next((p for p in job_dir.iterdir() if p.is_file() and p.name.casefold() == wanted), None)


def data_file_prefix(context: ProjectContext) -> str:
    """'NPA3887': data files are named by the job number, also for a test copy of a
    job whose survey ID has a suffix (NPA3887PT's trend merge writes NPA3887ts.csv)."""
    match = re.search(r"\d{4,}", context.survey_id)
    return f"NPA{match.group(0)}" if match else context.survey_id


# Files made from the merged data that are not the merged data itself: Weighting's
# NPA####ts_weighted.csv, the Open-End Coder's NPA####ts-OEcoded.csv, and backups.
_DERIVED_DATA_RE = re.compile(r"weighted|oe[-_ ]?coded|backup|(?:^|[-_ .])(?:bak|copy)(?:$|[-_ .()\d])", re.IGNORECASE)


def is_derived_data_file(path: Path) -> bool:
    """Whether a data file is a weighted, OE-coded or backup copy rather than the
    data itself (never picked as the merged trend file)."""
    return bool(_DERIVED_DATA_RE.search(path.stem)) or path.suffix.casefold() == ".bak"


def merged_data_file(context: ProjectContext, *, test_run: bool = False) -> Path | None:
    """The newest merged (timeseries) data, Data\\NPA####ts*.csv; a test run's
    own merge output in PlatformTest\\Data first. Weighted, OE-coded and backup
    copies are skipped (is_derived_data_file)."""
    pattern = f"{data_file_prefix(context)}ts*.csv"

    def newest(paths) -> Path | None:
        files = [p for p in paths if p.is_file() and not is_derived_data_file(p)]
        return max(files, key=lambda p: p.stat().st_mtime) if files else None

    if test_run:
        test_data = resolve_relative_directory(context.project_root, (TEST_RUN_FOLDER, "Data"))
        found = newest(test_data.rglob(pattern)) if test_data is not None else None
        if found is not None:
            return found
    data_dir = resolve_relative_directory(context.project_root, ("Data",))
    return newest(data_dir.glob(pattern)) if data_dir is not None else None


# Table Gen adds these tables to every job (append_static_tables in
# wincrossTableCompile.py); each needs at least one of its columns in the data.
STATIC_TABLE_COLUMNS: dict[str, tuple[str, ...]] = {
    "TREGION": ("REGIONCODE",),
    "TURBANICITY": ("REG_URBANICITY",),
    "TGVOTEHIST": ("VF_G2024", "VF_G2022", "VF_G2020", "VF_G2018", "VOTEHIST"),
    "TPVOTEHIST": ("VF_P2024", "VF_P2022", "VF_P2020", "VF_P2018", "PVOTEHIST"),
    "TPARTISANSCORE": ("PARTISANSCORE",),
    "TCOLLEGESCORE": ("TS_COLGRADSCR",),
    "TLANG": ("QLANG",),
    "TINTERVIEWTYPE": ("INTTYPE",),
}
_TABLE_ID_LINE_RE = re.compile(r"^(T[A-Za-z0-9_]+)\^\d+\s*$")


def static_table_data_file(context: ProjectContext) -> Path | None:
    """The data whose columns decide the fixed tables: this wave's Data\\NPA####.csv,
    else the earlier wave's file Project Startup put in Data\\Merge (same columns)."""
    prefix = data_file_prefix(context).casefold()
    data_dir = resolve_relative_directory(context.project_root, ("Data",))
    if data_dir is not None:
        current = [p for p in data_dir.glob("*.csv") if p.stem.casefold() == prefix]
        if current:
            return current[0]
    merge = resolve_relative_directory(context.project_root, ("Data", "Merge"))
    if merge is None:
        return None
    earlier = [p for p in merge.glob("*.csv")
               if re.match(r"npa\d+", p.stem.casefold()) and not p.stem.casefold().startswith(prefix)
               and "backup" not in p.stem.casefold()]
    return max(earlier, key=lambda p: p.stat().st_mtime) if earlier else None


def csv_columns(path: Path) -> set[str]:
    """The data file's column names, upper-cased."""
    import csv

    for encoding in ("utf-8-sig", "cp1252"):
        try:
            with path.open(encoding=encoding, newline="") as handle:
                header = next(csv.reader(handle), [])
            return {name.strip().upper() for name in header if name.strip()}
        except UnicodeDecodeError:
            continue
    return set()


def drop_static_tables_without_data(tables_path: Path, columns: set[str]) -> tuple[list[str], list[str]]:
    """Remove from Table Gen's TABLES file each fixed table none of whose columns
    is in the data. Returns (removed table headers, notes on tables kept with some
    columns missing)."""
    lines = tables_path.read_text(encoding="utf-8").split("\n")
    kept: list[str] = []
    removed: list[str] = []
    notes: list[str] = []
    index = 0
    while index < len(lines):
        match = _TABLE_ID_LINE_RE.match(lines[index])
        end = index + 1
        if match:
            while end < len(lines) and not _TABLE_ID_LINE_RE.match(lines[end]) and lines[end].strip() != "```":
                end += 1
        needed = STATIC_TABLE_COLUMNS.get(match.group(1).upper()) if match else None
        if needed:
            header = lines[index + 2].strip() if index + 2 < end else match.group(1)
            missing = [name for name in needed if name not in columns]
            if len(missing) == len(needed):
                removed.append(f"{header} (no {needed[-1]})")
                index = end
                continue
            if missing:
                notes.append(f"Kept {header}, but the data has no {', '.join(missing)}.")
        kept.extend(lines[index:end])
        index = end
    if removed:
        tables_path.write_text("\n".join(kept), encoding="utf-8")
    return removed, notes


def check_static_tables(context: ProjectContext, tables_path: Path) -> list[str]:
    """After Table Gen: drop the fixed tables the job's data has no columns for. Log lines."""
    data = static_table_data_file(context)
    if data is None:
        return ["Kept Table Gen's fixed tables (Region, vote history, Interview language, ...): "
                "no data in Data or Data\\Merge yet to check their columns against."]
    columns = csv_columns(data)
    if not columns:
        return [f"Kept Table Gen's fixed tables: could not read the columns of {data.name}."]
    removed, notes = drop_static_tables_without_data(tables_path, columns)
    lines = [f"Removed {len(removed)} table(s) with no column in {data.name}: {'; '.join(removed)}"] if removed else []
    return lines + notes


@dataclass(frozen=True)
class TrendTablesRun:
    """Adding this wave to the job's "Trend Table - " tables: read ``source``, write
    ``output`` (the same Job\\NPA####.job, or its PlatformTest copy in a test run),
    backing the live job up in Job\\Backups first."""

    source: Path
    output: Path
    data: Path
    new_series: int
    backup_dir: Path | None
    merge_record: Path | None = None  # the trend merge's mapping, evidence for older tables


def merge_record_file(context: ProjectContext, *, test_run: bool = False) -> Path | None:
    """The newest trend merge record, Data\\Merge\\merge_runs\\merge_*.json; a test
    run's own merge in PlatformTest first."""
    roots = [(TEST_RUN_FOLDER, "Data", "Merge")] if test_run else []
    for parts in [*roots, ("Data", "Merge")]:
        merge_dir = resolve_relative_directory(context.project_root, parts)
        runs = [p for p in merge_dir.glob("merge_runs/merge_*.json") if p.is_file()] if merge_dir is not None else []
        if runs:
            return max(runs, key=lambda p: p.stat().st_mtime)
    return None


def plan_trend_tables(
    context: ProjectContext, *, test_run: bool = False, app_root: Path = APP_ROOT,
) -> TrendTablesRun:
    trend = _import_pipeline_module("trend_table_updater", "trend_table_updater_core", app_root)
    live = job_file(context)
    if live is None:
        raise FileNotFoundError(f"Job\\{context.survey_id}.job is missing. Save the WinCross job there first.")
    data = merged_data_file(context, test_run=test_run)
    if data is None:
        raise FileNotFoundError(
            f"No merged data (Data\\{context.survey_id}ts*.csv) yet. Run the trend merge first: "
            "the new wave's number comes from it."
        )
    wave_data = trend.read_wave_data(data)
    if test_run:
        output = mirror_in_test_dir(context, live.parent) / live.name
        source = output if output.is_file() else live  # a second test run builds on the first
        backup_dir = None
    else:
        output = source = live
        backup_dir = live.parent / TREND_BACKUP_FOLDER
    return TrendTablesRun(source=source, output=output, data=data,
                          new_series=wave_data.newest_series, backup_dir=backup_dir,
                          merge_record=merge_record_file(context, test_run=test_run))


def trend_table_choices(run: TrendTablesRun, *, app_root: Path = APP_ROOT) -> list[Any]:
    """The job's older trend tables (ending before its latest wave), each suggested
    or not from the merge mapping (else the merged data): for the user to choose."""
    trend = _import_pipeline_module("trend_table_updater", "trend_table_updater_core", app_root)
    text, _encoding = trend.read_glossary_text(run.source)
    mapping = trend.MergeMapping.read(run.merge_record) if run.merge_record is not None else None
    evidence = trend.with_glossary(text, trend.wave_evidence(mapping, trend.read_wave_data(run.data), run.new_series))
    return trend.older_trend_tables(text, new_series=run.new_series, evidence=evidence)


def run_trend_tables(
    context: ProjectContext, run: TrendTablesRun, label: str, *, add_older=(), app_root: Path = APP_ROOT,
) -> tuple[Any, Path | None]:
    """Add wave ``run.new_series`` (labelled ``label``) to the trend tables at the
    job's latest wave, and to the older tables titled in ``add_older``, then save
    the job. Returns (the result, the backup path or None). Nothing is written when
    no table changes."""
    trend = _import_pipeline_module("trend_table_updater", "trend_table_updater_core", app_root)
    text, encoding = trend.read_glossary_text(run.source)
    result = trend.update_job_trend_tables(
        text, new_series=run.new_series, new_label=label, add_older=add_older,
    )
    backup = None
    if result.changed:
        if run.backup_dir is not None:
            run.backup_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime("%m-%d-%Y_%H%M%S")
            backup = run.backup_dir / f"{run.source.stem}(TrendBackup {stamp}){run.source.suffix}"
            shutil.copy2(run.source, backup)
        trend.write_glossary_text(run.output, result.text, encoding=encoding)
    record_tool_launch(context, TOOL_BY_KEY["trend_table_updater"], run.output.parent)
    return result, backup


# Build Job writes this as the new wave's label in the trend tables; replace it
# with the field dates in WinCross.
TREND_PLACEHOLDER_LABEL = "PLACEHOLDER_DATE"


@dataclass(frozen=True)
class BuildJobRun:
    """Building Job\\NPA####.job from the prior wave's job: ``prior`` (consumed, i.e.
    moved to Job\\Backups, when it sits in this job's Job folder), the trend merge's
    record, this wave's Table Gen TABLES and the merged data (for the trend wave)."""

    prior: Path
    consume: bool
    tables: Path
    merge_record: Path
    output: Path
    data: Path | None
    backup_dir: Path | None


def _newest_file(paths) -> Path | None:
    files = [p for p in paths if p.is_file()]
    return max(files, key=lambda p: p.stat().st_mtime) if files else None


def prior_job_file(context: ProjectContext, earlier_code: str) -> tuple[Path, bool] | None:
    """(the prior wave's job, whether it sits in this job's Job folder). A job file
    in Job other than NPA####.job comes first (NPA<earlier code>.job preferred);
    else the job file in the client's previous job's Job folder."""
    job_dir = resolve_relative_directory(context.project_root, ("Job",))
    wanted = f"npa{earlier_code}".casefold() if earlier_code else ""
    if job_dir is not None:
        others = [p for p in job_dir.glob("*.job")
                  if p.is_file() and p.stem.casefold() != context.survey_id.casefold()]
        if others:
            named = [p for p in others if p.stem.casefold() == wanted]
            return (named[0] if named else _newest_file(others)), True
    prior_project = find_prior_job(context.project_root, context.survey_id, needs_job_file=True)
    prior_dir = resolve_relative_directory(prior_project, ("Job",)) if prior_project is not None else None
    if prior_dir is not None:
        jobs = [p for p in prior_dir.glob("*.job") if p.is_file()]
        named = [p for p in jobs if p.stem.casefold() == wanted]
        found = named[0] if named else _newest_file(jobs)
        if found is not None:
            return found, False
    return None


def plan_build_job(
    context: ProjectContext, *, test_run: bool = False, app_root: Path = APP_ROOT,
) -> BuildJobRun:
    build = _import_pipeline_module("trend_table_updater", "job_from_prior", app_root)
    record = merge_record_file(context, test_run=test_run)
    if record is None:
        raise FileNotFoundError("No trend merge record (Data\\Merge\\merge_runs). Run the trend merge first: "
                                "its mapping says how the prior job's variables are named this wave.")
    mapping = build.JobMapping.read(record)
    found = prior_job_file(context, mapping.earlier_code)
    if found is None:
        raise FileNotFoundError(
            f"No prior job file. Put the prior wave's job (e.g. NPA{mapping.earlier_code or '####'}.job) "
            "in this job's Job folder."
        )
    prior, in_job_folder = found
    table_gen = resolve_relative_directory(context.project_root, ("Job", "Table Gen"))
    folders = []
    if test_run and table_gen is not None:
        test_table_gen = resolve_relative_directory(context.project_root, (TEST_RUN_FOLDER, "Job", "Table Gen"))
        folders += table_gen_folders(test_table_gen)
    tables = None
    for folder in [*folders, *table_gen_folders(table_gen)]:
        tables = _newest_file(folder.glob("*TABLES.autogen.txt"))
        if tables is not None:
            break
    if tables is None:
        raise FileNotFoundError("No Table Gen tables (Job\\Table Gen\\*TABLES.autogen.txt). Run Table Gen first.")
    job_dir = prior.parent if in_job_folder else ensure_relative_directory(context.project_root, ("Job",))
    name = f"{context.survey_id}.job"
    existing = job_file(context)
    if test_run:
        output = mirror_in_test_dir(context, job_dir) / name
    else:
        output = existing if existing is not None else job_dir / name
    merged = Path(mapping.merged_path) if mapping.merged_path else None
    return BuildJobRun(
        prior=prior, consume=in_job_folder and not test_run, tables=tables, merge_record=record,
        output=output,
        # The merge's own output first: it is this wave's merged data whatever its name.
        data=merged if merged is not None and merged.is_file() else merged_data_file(context, test_run=test_run),
        backup_dir=None if test_run else job_dir / TREND_BACKUP_FOLDER,
    )


@dataclass
class BuiltJob:
    """A job built in memory (not written yet), and what the trend step can add."""

    text: str
    encoding: str
    build: Any  # job_from_prior.BuildResult
    new_series: int | None  # the merged data's newest wave, None without data
    older: list[Any]  # trend tables ending before the job's latest wave (to choose from)


def build_job_text(run: BuildJobRun, *, app_root: Path = APP_ROOT) -> BuiltJob:
    build = _import_pipeline_module("trend_table_updater", "job_from_prior", app_root)
    trend = _import_pipeline_module("trend_table_updater", "trend_table_updater_core", app_root)
    prior_text, encoding = trend.read_glossary_text(run.prior)
    tables_text, _tables_encoding = trend.read_glossary_text(run.tables)
    wave_data = trend.read_wave_data(run.data) if run.data is not None else None
    prior_wave = trend.job_trend_series(prior_text) if "[TABLES]" in prior_text else None
    # Glossary TIMESERIES lists ending at the prior job's wave are extended to this one.
    waves = (prior_wave, wave_data.newest_series) if (
        wave_data is not None and prior_wave is not None and wave_data.newest_series > prior_wave) else None
    built = build.build_job(prior_text, tables_text, build.JobMapping.read(run.merge_record), waves=waves)
    new_series = None
    older: list[Any] = []
    if wave_data is not None and trend.job_trend_series(built.text) is not None:
        new_series = wave_data.newest_series
        mapping = trend.MergeMapping.read(run.merge_record)
        try:
            older = trend.older_trend_tables(
                built.text, new_series=new_series,
                evidence=trend.with_glossary(built.text, trend.wave_evidence(mapping, wave_data, new_series)),
            )
        except ValueError:
            new_series, older = None, []  # the data is older than the job's trend tables: leave them
    return BuiltJob(text=built.text, encoding=encoding, build=built, new_series=new_series, older=older)


@dataclass(frozen=True)
class BuildJobOutcome:
    output: Path
    report: Path
    build: Any
    trends: Any  # trend_table_updater_core.JobTrendResult, or None
    backup: Path | None  # the replaced NPA####.job
    consumed: Path | None  # where the prior job went
    renamed: tuple[str, ...]  # companion files renamed to this job's name


# WinCross's Run Tables dialog remembers its report format in the job's .run file.
PLAIN_TEXT_RUN_SETTINGS = (("RunBoxPlainReport", "1"), ("RunBoxEnhancedReport", "0"))


def set_plain_text_report(run_file: Path) -> str:
    """Make Run Tables default to the plain text report: RunBoxPlainReport:1 and
    RunBoxEnhancedReport:0 in the .run file's [MISC] section (the file is made if
    missing). Returns a note for the build report, or "" when already set."""
    if run_file.is_file():
        text = run_file.read_bytes().decode("latin-1")
    else:
        text = ""
    newline = "\r\n" if "\r\n" in text or not text else "\n"
    lines = text.splitlines()
    misc = next((i for i, line in enumerate(lines) if line.strip().upper() == "[MISC]"), None)
    if misc is None:
        if lines and lines[-1].strip():
            lines.append("")
        lines.append("[MISC]")
        misc = len(lines) - 1
    end = next((i for i in range(misc + 1, len(lines)) if lines[i].strip().startswith("[")), len(lines))
    changed = False
    for key, value in PLAIN_TEXT_RUN_SETTINGS:
        found = next((i for i in range(misc + 1, end) if lines[i].split(":", 1)[0].strip() == key), None)
        wanted = f"{key}:{value}"
        if found is None:
            lines.insert(end, wanted)
            end += 1
            changed = True
        elif lines[found].strip() != wanted:
            lines[found] = wanted
            changed = True
    if not changed:
        return ""
    run_file.parent.mkdir(parents=True, exist_ok=True)
    run_file.write_bytes((newline.join(lines) + newline).encode("latin-1"))
    return f"Run Tables set to the plain text report in {run_file.name}."


def finish_build_job(
    context: ProjectContext, run: BuildJobRun, built: BuiltJob, *, add_older=(), app_root: Path = APP_ROOT,
) -> BuildJobOutcome:
    """Add the trend wave (labelled PLACEHOLDER_DATE) to the built job, write it to
    Job\\NPA####.job (backing up one already there) and consume the prior job."""
    trend = _import_pipeline_module("trend_table_updater", "trend_table_updater_core", app_root)
    text = built.text
    trends = None
    if built.new_series is not None:
        trends = trend.update_job_trend_tables(
            text, new_series=built.new_series, new_label=TREND_PLACEHOLDER_LABEL, add_older=add_older,
        )
        text = trends.text
    stamp = datetime.now().strftime("%m-%d-%Y_%H%M%S")
    backup = consumed = None
    renamed: list[str] = []
    if run.backup_dir is not None:
        run.backup_dir.mkdir(parents=True, exist_ok=True)
        if run.output.is_file():
            backup = run.backup_dir / f"{run.output.stem}(BuildBackup {stamp}){run.output.suffix}"
            shutil.copy2(run.output, backup)
    run.output.parent.mkdir(parents=True, exist_ok=True)
    trend.write_glossary_text(run.output, text, encoding=built.encoding)
    if run.consume and run.backup_dir is not None and run.prior.resolve() != run.output.resolve():
        consumed = run.backup_dir / f"{run.prior.stem}(PriorJob {stamp}){run.prior.suffix}"
        shutil.move(str(run.prior), str(consumed))
        # WinCross keeps a job's chart, style and run files beside it under the same name.
        for companion in sorted(run.prior.parent.glob(f"{run.prior.stem}.*")):
            target = run.output.with_suffix(companion.suffix)
            if companion.is_file() and companion.suffix.casefold() != ".job" and not target.exists():
                companion.rename(target)
                renamed.append(f"{companion.name} -> {target.name}")
    run_note = set_plain_text_report(run.output.with_suffix(".run"))
    report_dir = run.backup_dir if run.backup_dir is not None else run.output.parent
    report = report_dir / f"{run.output.stem}(Build report {stamp}).txt"
    lines = [f"Built {run.output.name} from {run.prior.name}", f"Table Gen: {run.tables.name}",
             f"Merge record: {run.merge_record.name}", ""]
    lines.append(built.build.report())
    if trends is not None:
        lines += [f"Trend tables: wave {trends.new_series} ({trends.new_label}) added to {len(trends.updated)}:",
                  *[f"  {line}" for line in trends.updated], "Trend tables left as they were:",
                  *([f"  {line}" for line in trends.skipped] or ["  (none)"])]
    else:
        lines.append("Trend tables: no new wave added (no merged data, or no trend tables).")
    if consumed is not None:
        lines += ["", f"Prior job moved to {consumed}", *renamed]
    if run_note:
        lines += ["", run_note]
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    record_tool_launch(context, TOOL_BY_KEY["wincross_job"], run.output.parent)
    return BuildJobOutcome(output=run.output, report=report, build=built.build, trends=trends,
                           backup=backup, consumed=consumed, renamed=tuple(renamed))


def stale_packaged_apps(app_root: Path = APP_ROOT) -> list[str]:
    """Labels of packaged EXEs older than their source (empty if the registry is unavailable)."""
    try:
        if str(app_root) not in sys.path:
            sys.path.insert(0, str(app_root))
        import packaged_apps
    except Exception:
        return []
    return [
        app.label for app in packaged_apps.APPS
        if app.auto_rebuild and packaged_apps.freshness(app).status != "fresh"
    ]
