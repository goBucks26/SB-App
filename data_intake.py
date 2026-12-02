"""'Add data files' window for the launcher's Data step.

Two drop boxes. The field report is copied to <project>\\Reports as
"NPA3887 Stelson PA-10 10.29.26.xlsx" (survey ID, client, district, today's
date). The data zip is copied to <project>\\Data and unzipped there; its CSV
becomes "NPA3887.csv" and its XLSX "NPA3887 Working Codelist - Dynata.xlsx", and a blank
"Data\\Partial\\<questionnaire name> Day N.docx" is made for the day. Files are
copied, never moved, and an existing different file is only replaced after
asking. Files can be dragged in from Explorer (Windows' own WM_DROPFILES, so no
extra package is needed) or picked with Browse.
"""
from __future__ import annotations

import ctypes
import filecmp
import re
import shutil
import sys
import tkinter as tk
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Callable

from survey_launcher_core import (
    ProjectContext,
    ensure_relative_directory,
    find_latest_final_docx,
    questionnaire_area,
    questionnaire_base_name,
    resolve_relative_directory,
)

_YEAR_FOLDER_RE = re.compile(r"^(19|20)\d{2}$")
_JOB_FOLDER_RE = re.compile(r"^NPA\d+\b", re.IGNORECASE)


def _same_bytes(a, b) -> bool:
    """True when two files hold the same bytes (filecmp's remembered answers are cleared
    first: they are keyed by size and modified time, so a same-size rewrite within one
    clock tick could look unchanged in a long-running process)."""
    filecmp.clear_cache()
    return filecmp.cmp(a, b, shallow=False)


@dataclass(frozen=True)
class IntakeTarget:
    key: str
    label: str
    folder: tuple[str, ...]
    suffixes: tuple[str, ...] = ()  # empty = any file type
    hint: str = ""


TARGETS: tuple[IntakeTarget, ...] = (
    IntakeTarget("report", "Field report", ("Reports",), hint="Copied to Reports as NPA#### Client District MM.DD.YY"),
    IntakeTarget("zip", "Data zip", ("Data",), (".zip",), hint=".zip; copied to Data and unzipped"),
)


def destination_for(context: ProjectContext, target: IntakeTarget, source: Path) -> Path:
    folder = ensure_relative_directory(context.project_root, target.folder)
    if target.key == "report":
        # The same report dropped again maps to its existing copy, not a new number.
        for existing in folder.iterdir():
            if existing.is_file() and existing.suffix.casefold() == source.suffix.casefold():
                if _same_bytes(source, existing):
                    return existing
        return folder / next_report_name(context, folder, source.suffix)
    return folder / source.name


def client_name(context: ProjectContext) -> str:
    """The client folder above the year folder: Stelson\\2026\\NPA3887 -> 'Stelson'.

    A test project inside a job (...\\NPA3887 Track Week 2\\Job\\OG Clean\\NPA3887pt)
    uses the job's client. Falls back to the questionnaire name's second word.
    """
    root = context.project_root
    base = next((p for p in root.parents if _JOB_FOLDER_RE.match(p.name)), root)
    for ancestor in base.parents:
        if _YEAR_FOLDER_RE.match(ancestor.name):
            return ancestor.parent.name
    source = find_latest_final_docx(context)
    words = questionnaire_base_name(source.stem, context.survey_id).split() if source else []
    return words[1] if len(words) > 1 else ""


def report_name_stem(context: ProjectContext) -> str:
    """'NPA3887 Stelson PA-10' (the parts that are known)."""
    source = find_latest_final_docx(context)
    area = questionnaire_area(source) if source else None
    return " ".join(part for part in (context.survey_id, client_name(context), area) if part)


def next_report_name(
    context: ProjectContext, reports_folder: Path, suffix: str, today: date | None = None
) -> str:
    """'NPA3887 Stelson PA-10 10.29.26.xlsx' (today's date, MM.DD.YY).

    A second, different report on the same day becomes '... 10.29.26 (2).xlsx'.
    """
    name = f"{report_name_stem(context)} {(today or date.today()).strftime('%m.%d.%y')}"
    candidate, copy = f"{name}{suffix}", 2
    while (reports_folder / candidate).exists():
        candidate, copy = f"{name} ({copy}){suffix}", copy + 1
    return candidate


def partial_day_document(context: ProjectContext, today: date | None = None) -> tuple[Path, bool]:
    """Today's 'Data\\Partial\\<questionnaire name> Day N.docx'; returns (path, created).

    N is one past the highest Day already in Data\\Partial (variants such as
    'Day 2 SB1' count) or recorded in the project manifest, so every data zip
    added gets the next number, even a second one on the same day (data comes
    once a day per job; testing and demos add it more often). The manifest
    records the date each Day was made.
    """
    from docx import Document

    from survey_launcher_core import load_manifest, save_manifest

    today = today or date.today()
    partial = ensure_relative_directory(context.project_root, ("Data", "Partial"))
    source = find_latest_final_docx(context)
    base = questionnaire_base_name(source.stem, context.survey_id) if source else context.survey_id
    manifest = load_manifest(context)
    days = manifest.setdefault("partial_days", {})
    pattern = re.compile(rf"^{re.escape(base)} Day (\d+)\b", re.IGNORECASE)
    on_disk = [int(m.group(1)) for p in partial.glob("*.docx") if (m := pattern.match(p.stem))]
    number = max([*on_disk, *(int(n) for n in days if n.isdigit())], default=0) + 1
    path = partial / f"{base} Day {number}.docx"
    if path.exists():
        return path, False
    Document().save(str(path))
    days[str(number)] = today.isoformat()
    save_manifest(context, manifest)
    return path, True


@dataclass
class UnzipResult:
    extracted: list[Path] = field(default_factory=list)
    renamed: list[tuple[str, Path]] = field(default_factory=list)  # (name in zip, new path)
    kept: list[Path] = field(default_factory=list)  # existing different files not replaced
    notes: list[str] = field(default_factory=list)


def unzip_data(
    context: ProjectContext,
    archive: Path,
    replace: Callable[[Path], bool] = lambda _path: False,
) -> UnzipResult:
    """Unzip into Data; the one CSV becomes NPA####.csv, the one XLSX NPA#### Working Codelist - Dynata.xlsx.

    Folders inside the zip are flattened and Mac '__MACOSX' extras skipped.
    replace(path) decides whether an existing different file is overwritten.
    """
    data = ensure_relative_directory(context.project_root, ("Data",))
    result = UnzipResult()
    with zipfile.ZipFile(archive) as bundle:
        members = [
            info
            for info in bundle.infolist()
            if not info.is_dir() and "__MACOSX" not in info.filename and not Path(info.filename).name.startswith(".")
        ]
        by_suffix: dict[str, list[zipfile.ZipInfo]] = {}
        for info in members:
            by_suffix.setdefault(Path(info.filename).suffix.casefold(), []).append(info)
        new_names: dict[str, str] = {}
        for suffix, name in ((".csv", f"{context.survey_id}.csv"), (".xlsx", f"{context.survey_id} Working Codelist - Dynata.xlsx")):
            found = by_suffix.get(suffix, [])
            if len(found) == 1:
                new_names[found[0].filename] = name
            elif len(found) > 1:
                result.notes.append(
                    f"The zip has {len(found)} {suffix} files, so none were renamed to {name}."
                )
            else:
                result.notes.append(f"The zip has no {suffix} file to rename to {name}.")
        for info in members:
            destination = data / new_names.get(info.filename, Path(info.filename).name)
            payload = bundle.read(info)
            if destination.exists():
                if destination.read_bytes() == payload:
                    result.extracted.append(destination)
                    continue
                if not replace(destination):
                    result.kept.append(destination)
                    continue
            destination.write_bytes(payload)
            result.extracted.append(destination)
            if info.filename in new_names:
                result.renamed.append((Path(info.filename).name, destination))
    return result


@dataclass
class CsvFile:
    """A data CSV's rows, read the way a CSV reader should be (quoted line breaks
    stay in their row), with the encoding and line endings to write it back in."""

    path: Path
    rows: list[list[str]]
    encoding: str
    newline: str

    @classmethod
    def read(cls, path: Path) -> "CsvFile":
        import csv
        import io

        raw = path.read_bytes()
        bom = raw.startswith(b"\xef\xbb\xbf")
        for encoding in ("utf-8-sig" if bom else "utf-8", "cp1252", "latin-1"):
            try:
                text = raw.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        newline = "\r\n" if b"\r\n" in raw[:65536] else "\n"
        return cls(path, list(csv.reader(io.StringIO(text, newline=""))), encoding, newline)

    def write(self) -> None:
        import csv
        import io

        out = io.StringIO()
        csv.writer(out, lineterminator=self.newline).writerows(self.rows)
        self.path.write_bytes(out.getvalue().encode(self.encoding))


# In a cell: quotes and commas (they make WinCross and other readers quote or split
# the cell), and line breaks, including the rare ones (\x85, U+2028, ...) that split
# rows for readers going line by line. Breaks become a space, the rest is dropped.
_CELL_BREAKS_RE = re.compile("\r\n|[\r\n\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029]")


def clean_cell(value: str) -> str:
    return _CELL_BREAKS_RE.sub(" ", value).replace('"', "").replace(",", "")


def clean_data_csv(path: Path) -> int:
    """Drop every " and , from a data CSV's cells and turn line breaks inside a cell
    into a space, so no cell needs quoting. Returns the cells changed; the file is
    rewritten only when one was, in its own encoding and line endings."""
    data = CsvFile.read(path)
    changed = 0
    for row in data.rows:
        for index, value in enumerate(row):
            cleaned = clean_cell(value)
            if cleaned != value:
                row[index] = cleaned
                changed += 1
    if changed:
        data.write()
    return changed


def clear_open_end_codes(path: Path) -> tuple[list[str], int]:
    """Blank the open-end code columns in a data CSV: c##_1-3 beside an open end's
    q## text column (the Open-End Coder's own rule), so the job's coding starts
    from empty codes. The verbatims and every other column are left as they are.
    Returns (code columns, cells cleared); the file is rewritten only when a cell
    was cleared, in its own encoding and line endings."""
    if str(Path(__file__).resolve().parent / "pipelines" / "open_end_coder") not in sys.path:
        sys.path.insert(0, str(Path(__file__).resolve().parent / "pipelines" / "open_end_coder"))
    from oe_record_coder_core import detect_open_end_questions

    data = CsvFile.read(path)
    rows = data.rows
    if not rows:
        return [], 0
    header = rows[0]
    columns = [column for spec in detect_open_end_questions(header) for column in spec.companion_columns]
    indexes = [header.index(column) for column in columns]
    cleared = 0
    for row in rows[1:]:
        for index in indexes:
            if index < len(row) and row[index].strip():
                row[index] = ""
                cleared += 1
    if cleared:
        data.write()
    return columns, cleared


def check_source(target: IntakeTarget, source: Path) -> str | None:
    """Reason the file can't go in this box, or None."""
    if not source.is_file():
        return f"{source.name} is not a file."
    if target.suffixes and source.suffix.casefold() not in target.suffixes:
        return f"{target.label} must be a {' or '.join(target.suffixes)} file, not {source.name}."
    return None


def place_file(source: Path, destination: Path, replace: bool = False) -> str:
    """Copy source to destination. Returns 'copied', 'identical' or 'exists' (different, not replaced)."""
    if destination.exists():
        if _same_bytes(source, destination):
            return "identical"
        if not replace:
            return "exists"
    shutil.copy2(source, destination)
    return "copied"


# --------------------------------------------------------------------------- Outlook

# Saves the attachments of the email selected in the Outlook that is already
# open (it never starts Outlook). Pictures in the email body and signatures
# are skipped. Prints one "FILE:<path>" line per saved attachment.
_OUTLOOK_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$out = $env:SURVEYPLATFORM_OUT
try {
    $outlook = [Runtime.InteropServices.Marshal]::GetActiveObject('Outlook.Application')
} catch {
    if (Get-Process olk -ErrorAction SilentlyContinue) {
        # The new Outlook app has no automation interface, so no program can read its emails.
        Write-Output 'ERROR:You are using the new Outlook, which does not let other programs read emails. Drag the attachments to the Desktop (or a folder) first and drop them from there, or switch to classic Outlook to use this button.'
    } else {
        Write-Output 'ERROR:Outlook is not open. Open Outlook, select the email, and try again.'
    }
    exit 2
}
$explorer = $outlook.ActiveExplorer()
if ($explorer -eq $null -or $explorer.Selection.Count -ne 1) {
    Write-Output 'ERROR:Select exactly one email in Outlook, then try again.'
    exit 3
}
$mail = $explorer.Selection.Item(1)
Write-Output "SUBJECT:$($mail.Subject)"
$pictures = '.png', '.jpg', '.jpeg', '.gif', '.bmp', '.emz', '.wmf'
foreach ($attachment in $mail.Attachments) {
    if ($attachment.Type -ne 1) { continue }  # only real files (olByValue)
    $name = $attachment.FileName
    if ($pictures -contains [IO.Path]::GetExtension($name).ToLower()) { continue }
    $target = Join-Path $out $name
    $attachment.SaveAsFile($target)
    Write-Output "FILE:$target"
}
"""


def save_outlook_attachments(folder: Path, timeout: int = 120) -> tuple[str, list[Path]]:
    """Save the selected Outlook email's attachments to folder. Returns (subject, paths).

    Raises RuntimeError with a message for the user when Outlook isn't open or
    no single email is selected.
    """
    import os
    import subprocess

    folder.mkdir(parents=True, exist_ok=True)
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", _OUTLOOK_SCRIPT],
            env=dict(os.environ, SURVEYPLATFORM_OUT=str(folder)),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except FileNotFoundError as exc:
        raise RuntimeError("PowerShell is not available, so Outlook could not be read.") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Outlook did not answer in time (a dialog may be open in Outlook).") from exc
    subject, paths = "", []
    for line in proc.stdout.splitlines():
        if line.startswith("ERROR:"):
            raise RuntimeError(line[len("ERROR:"):].strip())
        if line.startswith("SUBJECT:"):
            subject = line[len("SUBJECT:"):].strip()
        elif line.startswith("FILE:"):
            paths.append(Path(line[len("FILE:"):].strip()))
    if proc.returncode != 0 and not paths:
        detail = (proc.stderr.strip().splitlines() or [f"exit code {proc.returncode}"])[-1]
        raise RuntimeError(f"Could not read the email's attachments: {detail}")
    return subject, [p for p in paths if p.is_file()]


def sort_attachments(paths: list[Path]) -> dict[str, list[Path]]:
    """Which attachments could go in each box: .zip files for the zip box, the rest for the report."""
    zip_target = next(t for t in TARGETS if t.key == "zip")
    zips = [p for p in paths if p.suffix.casefold() in zip_target.suffixes]
    return {"zip": zips, "report": [p for p in paths if p not in zips]}


# --------------------------------------------------------------------------- Windows drag and drop


_WM_DROPFILES = 0x0233
_GWLP_WNDPROC = -4


def enable_file_drop(widget: tk.Widget, on_drop: Callable[[list[Path]], None]) -> bool:
    """Let Explorer files be dropped on widget (Windows only). Returns False where unsupported.

    Windows delivers WM_DROPFILES in the middle of Tk's event processing, where
    calling back into Tkinter crashes Python ("PyEval_RestoreThread ... GIL").
    So the window procedure only reads the file names into a list, and a Tk
    timer hands them to on_drop from Tk's own side.
    """
    if sys.platform != "win32":
        return False
    try:
        user32 = ctypes.windll.user32
        shell32 = ctypes.windll.shell32
    except AttributeError:
        return False
    lresult = ctypes.c_ssize_t
    wndproc_type = ctypes.WINFUNCTYPE(lresult, ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t)
    user32.CallWindowProcW.restype = lresult
    user32.CallWindowProcW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
    user32.DefWindowProcW.restype = lresult
    user32.DefWindowProcW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
    set_proc = getattr(user32, "SetWindowLongPtrW", None) or user32.SetWindowLongW
    set_proc.restype = ctypes.c_void_p
    set_proc.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
    shell32.DragQueryFileW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_wchar_p, ctypes.c_uint]
    shell32.DragQueryFileW.restype = ctypes.c_uint
    shell32.DragFinish.argtypes = [ctypes.c_void_p]
    shell32.DragAcceptFiles.argtypes = [ctypes.c_void_p, ctypes.c_bool]

    widget.update_idletasks()
    hwnd = widget.winfo_id()
    old_proc = None
    pending: list[list[Path]] = []

    def proc(window, message, wparam, lparam):
        if message == _WM_DROPFILES:
            count = shell32.DragQueryFileW(wparam, 0xFFFFFFFF, None, 0)
            paths = []
            for index in range(count):
                length = shell32.DragQueryFileW(wparam, index, None, 0) + 1
                buffer = ctypes.create_unicode_buffer(length)
                shell32.DragQueryFileW(wparam, index, buffer, length)
                paths.append(Path(buffer.value))
            shell32.DragFinish(wparam)
            pending.append(paths)  # no Tkinter calls here; see the docstring
            return 0
        if old_proc is None:
            return user32.DefWindowProcW(window, message, wparam, lparam)
        return user32.CallWindowProcW(old_proc, window, message, wparam, lparam)

    def deliver() -> None:
        while pending:
            on_drop(pending.pop(0))
        try:
            widget.after(100, deliver)
        except tk.TclError:  # widget destroyed
            pass

    callback = wndproc_type(proc)
    old_proc = set_proc(hwnd, _GWLP_WNDPROC, ctypes.cast(callback, ctypes.c_void_p))
    shell32.DragAcceptFiles(hwnd, True)
    widget._file_drop_callback = callback  # keep the callback alive as long as the widget
    widget.after(100, deliver)
    return True


# --------------------------------------------------------------------------- window


class DataIntakeDialog(tk.Toplevel):
    def __init__(self, parent: tk.Misc, context: ProjectContext, log: Callable[[str], None] | None = None,
                 clear_oe_codes: bool = False):
        super().__init__(parent)
        self.title(f"Add data files - {context.survey_id}")
        self.transient(parent)
        self.resizable(False, False)
        self.context = context
        self.log = log or (lambda _message: None)
        # The launcher's "Clear input OE codes": blank the day's open-end codes on unzip.
        self.clear_oe_codes = clear_oe_codes
        # The day's new NPA####.csv, once a zip brought one in: the launcher then runs
        # the daily checks (Preliminary QC, and the quota check once confirmed).
        self.new_data: Path | None = None
        self.chosen: dict[str, Path | None] = {target.key: None for target in TARGETS}
        self.labels: dict[str, tk.StringVar] = {}

        body = ttk.Frame(self, padding=12)
        body.pack(fill=tk.BOTH, expand=True)
        ttk.Label(
            body,
            text=(
                "Drag each file onto its box (or use Browse), or select the email in Outlook and click "
                "From Outlook. Then Add Files. Files are copied; the originals stay put."
            ),
            wraplength=520,
        ).pack(fill=tk.X, pady=(0, 10))
        boxes = ttk.Frame(body)
        boxes.pack(fill=tk.X)
        drag_ok = True
        for column, target in enumerate(TARGETS):
            drag_ok &= self._box(boxes, column, target)
        boxes.columnconfigure(0, weight=1)
        boxes.columnconfigure(1, weight=1)
        if not drag_ok:
            ttk.Label(body, text="Drag and drop is not available here; use Browse.", foreground="#b45309").pack(
                fill=tk.X, pady=(6, 0)
            )

        buttons = ttk.Frame(body)
        buttons.pack(fill=tk.X, pady=(12, 0))
        ttk.Button(buttons, text="From Outlook (selected email)", command=self.from_outlook).pack(side=tk.LEFT)
        ttk.Button(buttons, text="Rerun Trend Merge", command=self.rerun_trend_merge).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(buttons, text="Close", command=self.destroy).pack(side=tk.RIGHT)
        ttk.Button(buttons, text="Add Files", command=self.add_files).pack(side=tk.RIGHT, padx=(0, 8))

    def from_outlook(self) -> None:
        """Fill the boxes from the attachments of the email selected in Outlook."""
        import tempfile

        folder = Path(tempfile.mkdtemp(prefix="SurveyPlatform_outlook_"))
        self.config(cursor="watch")
        self.update_idletasks()
        try:
            subject, paths = save_outlook_attachments(folder)
        except RuntimeError as exc:
            messagebox.showwarning("Add data files", str(exc), parent=self)
            return
        finally:
            self.config(cursor="")
        if not paths:
            messagebox.showinfo("Add data files", f"The selected email ({subject}) has no file attachments.", parent=self)
            return
        self.log(f"Outlook: {len(paths)} attachment(s) from '{subject}'")
        for target in TARGETS:
            candidates = sort_attachments(paths)[target.key]
            if len(candidates) > 1:
                picked = self._pick(target, candidates)
                candidates = [picked] if picked else []
            if candidates:
                self._choose(target, candidates[:1])

    def _pick(self, target: IntakeTarget, candidates: list[Path]) -> Path | None:
        """Ask which attachment goes in a box when the email has several."""
        chooser = tk.Toplevel(self)
        chooser.title(target.label)
        chooser.transient(self)
        chooser.grab_set()
        ttk.Label(chooser, text=f"Which attachment is the {target.label.lower()}?", padding=8).pack(fill=tk.X)
        listbox = tk.Listbox(chooser, height=min(8, len(candidates)), width=60, exportselection=False)
        for path in candidates:
            listbox.insert(tk.END, path.name)
        listbox.selection_set(0)
        listbox.pack(padx=8, fill=tk.BOTH, expand=True)
        choice: list[Path] = []

        def ok() -> None:
            selected = listbox.curselection()
            if selected:
                choice.append(candidates[selected[0]])
            chooser.destroy()

        row = ttk.Frame(chooser, padding=8)
        row.pack(fill=tk.X)
        ttk.Button(row, text="Skip", command=chooser.destroy).pack(side=tk.RIGHT)
        ttk.Button(row, text="OK", command=ok).pack(side=tk.RIGHT, padx=(0, 8))
        listbox.bind("<Double-1>", lambda _e: ok())
        self.wait_window(chooser)
        return choice[0] if choice else None

    def _box(self, parent: ttk.Frame, column: int, target: IntakeTarget) -> bool:
        frame = tk.Frame(parent, width=250, height=130, bd=2, relief=tk.GROOVE, bg="#f8fafc")
        frame.grid(row=0, column=column, padx=6, sticky="nsew")
        frame.grid_propagate(False)
        tk.Label(frame, text=target.label, font=("Segoe UI", 10, "bold"), bg="#f8fafc").pack(pady=(10, 0))
        tk.Label(frame, text=target.hint, fg="#6b7280", bg="#f8fafc").pack()
        var = tk.StringVar(value="Drop file here")
        self.labels[target.key] = var
        tk.Label(frame, textvariable=var, wraplength=220, bg="#f8fafc", fg="#1d4ed8").pack(pady=(8, 4))
        ttk.Button(frame, text="Browse...", command=lambda: self._browse(target)).pack()
        # Every part of the box is its own window, so each one accepts the drop.
        on_drop = lambda paths, t=target: self._choose(t, paths)  # noqa: E731
        return all([enable_file_drop(w, on_drop) for w in (frame, *frame.winfo_children())])

    def _browse(self, target: IntakeTarget) -> None:
        types = [(target.label, " ".join(f"*{s}" for s in target.suffixes))] if target.suffixes else []
        path = filedialog.askopenfilename(parent=self, title=target.label, filetypes=types + [("All files", "*.*")])
        if path:
            self._choose(target, [Path(path)])

    def _choose(self, target: IntakeTarget, paths: list[Path]) -> None:
        if len(paths) != 1:
            messagebox.showwarning("Add data files", f"Drop one file on the {target.label} box.", parent=self)
            return
        problem = check_source(target, paths[0])
        if problem:
            messagebox.showwarning("Add data files", problem, parent=self)
            return
        self.chosen[target.key] = paths[0]
        self.labels[target.key].set(paths[0].name)

    def add_files(self) -> None:
        if not any(self.chosen.values()):
            messagebox.showinfo("Add data files", "Drop or browse for at least one file first.", parent=self)
            return
        for target in TARGETS:
            source = self.chosen[target.key]
            if source is None:
                continue
            destination = destination_for(self.context, target, source)
            outcome = place_file(source, destination)
            if outcome == "exists" and messagebox.askyesno(
                "Add data files",
                f"{destination.name} is already in {destination.parent.name} and is different.\nReplace it?",
                parent=self,
            ):
                outcome = place_file(source, destination, replace=True)
            message = {
                "copied": f"Copied to {destination.parent.name}\\{destination.name}",
                "identical": f"Already in {destination.parent.name} (identical)",
                "exists": f"Kept the existing {destination.name}",
            }[outcome]
            self.log(f"{target.label}: {message}")
            if target.key == "zip" and outcome != "exists":
                message += "\n" + self._unzip(destination)
                day_doc, created = partial_day_document(self.context)
                self.log(f"Partial: {'created' if created else 'already there:'} Data\\Partial\\{day_doc.name}")
                message += f"\n{'Created' if created else 'Already there:'} {day_doc.name}"
            self.labels[target.key].set(message)
            self.chosen[target.key] = None

    def _unzip(self, archive: Path) -> str:
        def ask(path: Path) -> bool:
            return messagebox.askyesno(
                "Add data files",
                f"{path.name} is already in Data and is different.\nReplace it with the one from the zip?",
                parent=self,
            )

        try:
            result = unzip_data(self.context, archive, replace=ask)
        except zipfile.BadZipFile:
            self.log(f"Data zip: {archive.name} is not a readable zip; not unzipped.")
            return "Not a readable zip; not unzipped."
        # The files are out, so the copied zip in Data is no longer needed (the original stays put).
        archive.unlink(missing_ok=True)
        self.log(f"Data zip: removed the copied {archive.name} from Data after unzipping")
        for original, renamed in result.renamed:
            self.log(f"Data zip: {original} -> Data\\{renamed.name}")
        for path in result.kept:
            self.log(f"Data zip: kept the existing {path.name}")
        for note in result.notes:
            self.log(f"Data zip: {note}")
        summary = f"Unzipped {len(result.extracted)} file(s)"
        if result.renamed:
            summary += ": " + ", ".join(path.name for _original, path in result.renamed)
        new_data = next((p for _o, p in result.renamed if p.name == f"{self.context.survey_id}.csv"), None)
        if new_data is not None:
            # Every day's data: no quotes, commas or line breaks inside cells (before the
            # codes are cleared and the trend merge reruns, so both use the cleaned file).
            try:
                changed = clean_data_csv(new_data)
            except Exception as exc:
                self.log(f"Data zip: could not clean {new_data.name}: {exc}")
                summary += f"\nQuotes and commas NOT removed: {exc}"
            else:
                self.log(f"Data zip: removed quotes, commas and line breaks from {changed} cell(s) in {new_data.name}")
                if changed:
                    summary += f"\nRemoved quotes, commas and line breaks from {changed} cell(s)"
        if new_data is not None:
            self.new_data = new_data
        if new_data is not None and self.clear_oe_codes:
            # Before the trend merge reruns, so the merged data has empty codes too.
            try:
                columns, cleared = clear_open_end_codes(new_data)
            except Exception as exc:
                self.log(f"Data zip: could not clear the open-end codes in {new_data.name}: {exc}")
                summary += f"\nOpen-end codes NOT cleared: {exc}"
            else:
                shown = f"{columns[0]}...{columns[-1]}" if len(columns) > 1 else ", ".join(columns) or "none found"
                self.log(f"Data zip: cleared {cleared} open-end code(s) in {new_data.name} ({len(columns)} "
                         f"code column(s): {shown})")
                summary += f"\nCleared {cleared} open-end code(s) in {len(columns)} code column(s)"
        if new_data is not None:
            from merge_autorun import latest_merge_run, merge_folder, seed_first_merge

            if merge_folder(self.context) is not None and latest_merge_run(self.context) is None:
                # No trend merge yet: stage this wave's files in Data\Merge for the first one.
                notes = seed_first_merge(self.context, new_data)
                for note in notes:
                    self.log(f"Merge: {note}")
                summary += "\n" + ("; ".join(notes) if notes else "Data\\Merge already has this wave's files")
                summary += "\nRun the Table Merger once to set the trend mapping."
            else:
                summary += "\n" + self._rerun_merge(new_data)
        return summary

    def rerun_trend_merge(self) -> None:
        """Rerun the last trend merge on the survey's Data CSV now, without unzipping new data."""
        from merge_autorun import latest_merge_run

        title = "Rerun trend merge"
        run = latest_merge_run(self.context)
        if run is None:
            messagebox.showinfo(
                title, "No earlier merge in Data\\Merge; run the Table Merger once to set the mapping.", parent=self
            )
            return
        data_dir = resolve_relative_directory(self.context.project_root, ("Data",))
        new_data = data_dir / f"{self.context.survey_id}.csv" if data_dir else None
        if new_data is None or not new_data.is_file():
            messagebox.showinfo(title, f"There is no Data\\{self.context.survey_id}.csv to merge.", parent=self)
            return
        if not messagebox.askyesno(
            title,
            f"Merge Data\\{new_data.name} into the trend file with the mapping saved on "
            f"{datetime.fromtimestamp(run.stat().st_mtime):%d %b %H:%M}?\n\n"
            "The current files are backed up first.",
            parent=self,
        ):
            return
        detail = self._rerun_merge(new_data)
        if self.last_merge_status == "merged" and not self.last_merge_differences:
            messagebox.showinfo(title, detail, parent=self)

    def _rerun_merge(self, new_data: Path) -> str:
        """New current-wave data arrived: rerun the last trend merge with the same mapping."""
        from merge_autorun import rerun_last_merge

        self.config(cursor="watch")
        self.update_idletasks()
        try:
            result = rerun_last_merge(self.context, new_data)
        finally:
            self.config(cursor="")
        self.last_merge_status = result.status
        self.last_merge_differences = list(result.mapping_differences)
        self.log(f"Merge: {result.detail}")
        if result.backup_dir:
            self.log(f"Merge: previous files backed up in {result.backup_dir}")
        for line in result.log_lines:
            self.log(f"Merge: {line}")
        for difference in result.mapping_differences:
            self.log(f"Merge: mapping {difference}")
        if result.status == "failed":
            messagebox.showwarning("Add data files", f"The trend merge was not rerun:\n\n{result.detail}", parent=self)
        elif result.mapping_differences:
            messagebox.showwarning(
                "Add data files",
                f"{result.detail}\nSee the launcher's Activity log for the changes.",
                parent=self,
            )
        return result.detail
