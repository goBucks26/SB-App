"""The launcher's Preliminary QC results window.

Reads one QC run's folder (Job\\QC\\<timestamp>: prelim_qc_issues.csv and
prelim_qc_report.md) and shows the counts, the files that were checked, and the
issues, Critical first, with a filter, a search box and the selected issue's
full evidence and recommended fix.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

SEVERITIES = ("Critical", "Major", "Minor")
SEVERITY_COLOURS = {"Critical": "#b91c1c", "Major": "#b45309", "Minor": "#4b5563"}
ISSUES_CSV = "prelim_qc_issues.csv"
REPORT_MD = "prelim_qc_report.md"
# The report's "| WinCross job / TABLES | <path> |" lines: what the QC checked.
INPUT_ROWS = (("WinCross job / TABLES", "Job / TABLES"), ("Questionnaire JSON", "Questionnaire"), ("Data", "Data"))


@dataclass(frozen=True)
class QcIssue:
    id: str
    severity: str
    status: str
    source: str
    location: str
    description: str
    evidence: str
    fix: str

    def matches(self, text: str) -> bool:
        needle = text.casefold()
        return any(needle in value.casefold() for value in
                   (self.id, self.source, self.location, self.description, self.evidence, self.fix))


@dataclass
class QcResults:
    folder: Path
    issues: list[QcIssue]
    inputs: dict[str, str] = field(default_factory=dict)  # "Data" -> path, ...

    @property
    def report(self) -> Path:
        return self.folder / REPORT_MD

    @property
    def issues_csv(self) -> Path:
        return self.folder / ISSUES_CSV

    @property
    def when(self) -> str:
        """'Dec 1 13:31', from the folder's timestamp name (else the CSV's time)."""
        try:
            stamp = datetime.strptime(self.folder.name, "%Y%m%d_%H%M%S")
        except ValueError:
            stamp = datetime.fromtimestamp(self.issues_csv.stat().st_mtime) if self.issues_csv.exists() else None
        return stamp.strftime("%b %d %H:%M").replace(" 0", " ") if stamp else ""

    def counts(self) -> dict[str, int]:
        return {severity: sum(1 for issue in self.issues if issue.severity == severity) for severity in SEVERITIES}

    def shown(self, severity: str = "All", search: str = "") -> list[QcIssue]:
        """The issues to list: one severity (or All), matching the search text, Critical first."""
        rank = {name: index for index, name in enumerate(SEVERITIES)}
        picked = [issue for issue in self.issues
                  if (severity == "All" or issue.severity == severity) and (not search or issue.matches(search))]
        return sorted(picked, key=lambda issue: (rank.get(issue.severity, len(SEVERITIES)), issue.id))


def load_qc_results(folder: Path) -> QcResults:
    """One QC run's results from its folder (the issues CSV, and the report's inputs)."""
    folder = Path(folder)
    issues: list[QcIssue] = []
    with (folder / ISSUES_CSV).open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            issues.append(QcIssue(
                id=row.get("Issue ID", ""), severity=row.get("Severity", ""), status=row.get("Status", ""),
                source=row.get("File/source", ""), location=row.get("Exact location", ""),
                description=row.get("Issue description", ""), evidence=row.get("Conflicting evidence", ""),
                fix=row.get("Recommended fix", ""),
            ))
    inputs: dict[str, str] = {}
    report = folder / REPORT_MD
    if report.is_file():
        text = report.read_text(encoding="utf-8", errors="replace")
        for row_label, shown in INPUT_ROWS:
            match = re.search(rf"^\|\s*{re.escape(row_label)}\s*\|\s*(.+?)\s*\|\s*$", text, re.MULTILINE)
            if match:
                inputs[shown] = match.group(1)
    return QcResults(folder, issues, inputs)


def latest_qc_folder(job_dir: Path | None) -> Path | None:
    """The newest Job\\QC\\<timestamp> folder that has an issues CSV."""
    if job_dir is None:
        return None
    runs = [p.parent for p in (Path(job_dir) / "QC").glob(f"*/{ISSUES_CSV}") if p.is_file()]
    return max(runs, key=lambda p: (p / ISSUES_CSV).stat().st_mtime) if runs else None


def show_qc_results(parent, results: QcResults, *, title: str = "Preliminary QC",
                    open_path: Callable[[Path], None], run_again: Callable[[], None] | None = None):
    """The results window (Tk). ``run_again`` closes it and runs the QC again."""
    import tkinter as tk
    from tkinter import messagebox, ttk

    window = tk.Toplevel(parent)
    window.title(f"{title} - {results.when}" if results.when else title)
    window.transient(parent)
    window.geometry("1000x620")
    window.minsize(760, 480)
    outer = ttk.Frame(window, padding=12)
    outer.pack(fill=tk.BOTH, expand=True)

    # Counts, then what was checked.
    counts = results.counts()
    top = ttk.Frame(outer)
    top.pack(fill=tk.X)
    if not results.issues:
        tk.Label(top, text="No issues found", fg="#15803d", font=("Segoe UI", 12, "bold")).pack(side=tk.LEFT)
    for severity in SEVERITIES:
        tk.Label(top, text=f"{counts[severity]} {severity}", fg=SEVERITY_COLOURS[severity] if counts[severity] else "#9ca3af",
                 font=("Segoe UI", 12, "bold")).pack(side=tk.LEFT, padx=(0, 18))
    for label, path in results.inputs.items():
        ttk.Label(outer, text=f"{label}: {path}", foreground="#555555").pack(anchor="w")

    # Filter and search.
    bar = ttk.Frame(outer)
    bar.pack(fill=tk.X, pady=(10, 6))
    severity_var = tk.StringVar(master=window, value="All")
    search_var = tk.StringVar(master=window, value="")
    shown_var = tk.StringVar(master=window, value="")
    window.qc_vars = (severity_var, search_var, shown_var)  # Tk variables die with Python's last reference
    ttk.Label(bar, text="Show").pack(side=tk.LEFT)
    ttk.Combobox(bar, textvariable=severity_var, values=("All", *SEVERITIES), state="readonly",
                 width=10).pack(side=tk.LEFT, padx=(4, 12))
    ttk.Label(bar, text="Search").pack(side=tk.LEFT)
    ttk.Entry(bar, textvariable=search_var, width=36).pack(side=tk.LEFT, padx=(4, 12))
    ttk.Label(bar, textvariable=shown_var, foreground="#555555").pack(side=tk.LEFT)

    # The issues, and the selected one in full.
    panes = ttk.PanedWindow(outer, orient=tk.VERTICAL)
    panes.pack(fill=tk.BOTH, expand=True)
    list_frame = ttk.Frame(panes)
    tree = ttk.Treeview(list_frame, columns=("severity", "status", "location", "issue"), show="headings",
                        selectmode="browse", height=12)
    for column, heading, width, stretch in (("severity", "Severity", 80, False), ("status", "Status", 120, False),
                                            ("location", "Where", 260, False), ("issue", "Issue", 480, True)):
        tree.heading(column, text=heading)
        tree.column(column, width=width, minwidth=60, stretch=stretch)
    for severity, colour in SEVERITY_COLOURS.items():
        tree.tag_configure(severity, foreground=colour)
    scroll = ttk.Scrollbar(list_frame, orient=tk.VERTICAL, command=tree.yview)
    tree.configure(yscrollcommand=scroll.set)
    tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
    scroll.pack(side=tk.RIGHT, fill=tk.Y)
    panes.add(list_frame, weight=3)
    detail = tk.Text(panes, height=9, wrap=tk.WORD, relief=tk.FLAT, background="#f8fafc", font=("Segoe UI", 9),
                     padx=8, pady=6)
    detail.tag_configure("head", font=("Segoe UI", 9, "bold"))
    panes.add(detail, weight=2)
    by_id: dict[str, QcIssue] = {}

    def show_detail(_event=None) -> None:
        detail.configure(state=tk.NORMAL)
        detail.delete("1.0", tk.END)
        selected = tree.selection()
        issue = by_id.get(selected[0]) if selected else None
        if issue is None:
            detail.insert(tk.END, "Select an issue to see its evidence and recommended fix.")
        else:
            detail.insert(tk.END, f"{issue.id}  {issue.severity}  ({issue.status})\n", "head")
            for label, value in (("Where", f"{issue.source}, {issue.location}"), ("Issue", issue.description),
                                 ("Evidence", issue.evidence), ("Recommended fix", issue.fix)):
                if value.strip(" ,"):
                    detail.insert(tk.END, f"{label}: ", "head")
                    detail.insert(tk.END, f"{value}\n")
        detail.configure(state=tk.DISABLED)

    def fill(*_args) -> None:
        tree.delete(*tree.get_children())
        by_id.clear()
        issues = results.shown(severity_var.get(), search_var.get().strip())
        for issue in issues:
            by_id[issue.id] = issue
            tree.insert("", tk.END, iid=issue.id, values=(issue.severity, issue.status, issue.location,
                                                          issue.description), tags=(issue.severity,))
        shown_var.set(f"{len(issues)} of {len(results.issues)} issue(s)")
        if issues:
            tree.selection_set(issues[0].id)
            tree.focus(issues[0].id)
        show_detail()

    tree.bind("<<TreeviewSelect>>", show_detail)
    severity_var.trace_add("write", fill)
    search_var.trace_add("write", fill)

    def opener(path: Path) -> Callable[[], None]:
        def run() -> None:
            try:
                open_path(path)
            except Exception as exc:
                messagebox.showerror(title, str(exc), parent=window)
        return run

    def again() -> None:
        window.destroy()
        run_again()

    buttons = ttk.Frame(outer)
    buttons.pack(fill=tk.X, pady=(10, 0))
    if run_again is not None:
        ttk.Button(buttons, text="Run Again", command=again).pack(side=tk.LEFT)
    ttk.Button(buttons, text="Open Report", command=opener(results.report)).pack(side=tk.LEFT, padx=(6, 0))
    ttk.Button(buttons, text="Open CSV", command=opener(results.issues_csv)).pack(side=tk.LEFT, padx=(6, 0))
    ttk.Button(buttons, text="Open Folder", command=opener(results.folder)).pack(side=tk.LEFT, padx=(6, 0))
    ttk.Button(buttons, text="Close", command=window.destroy).pack(side=tk.RIGHT)
    window.bind("<Escape>", lambda _event: window.destroy())
    fill()
    window.lift()
    window.focus_set()
    return window
