#!/usr/bin/env python3
"""Project-aware, record-level open-end coding GUI."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import os
from pathlib import Path
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

import oe_record_coder_core as core

try:
    import launch_paths
except ImportError:  # running from source: shared helpers live in pipelines/common
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "common"))
    import launch_paths
import brand  # noqa: E402  (pipelines/common, beside launch_paths)

APP = "open_end_coder"


APP_TITLE = "Open-End Coder"
STATUS_VALUES = ("All", "Pending", "Coded", "Flagged", "Split check")
ALL_CODE_FILTER = "(all codes)"
BLANK_CODE_FILTER = "(blank)"
CODE_SCOPE_VALUES = ("Original", "Final", "Either")
IMPORT_SCOPE_LABELS = {
    "New or changed": "new_or_changed",
    "New only": "new",
    "Source changed": "changed",
    "All active": "all",
}


@dataclass(frozen=True)
class LaunchContext:
    survey_id: str
    project_root: Path | None
    work_dir: Path | None
    source_root: Path | None


def _optional_path(raw: str | None) -> Path | None:
    value = (raw or "").strip()
    return Path(value).expanduser().resolve() if value else None


def parse_launch_context(argv: list[str] | None = None) -> LaunchContext:
    parser = argparse.ArgumentParser(add_help=True)
    parser.add_argument("--survey-id", default=os.environ.get("SURVEY_PLATFORM_SURVEY_ID", ""))
    parser.add_argument("--project-root", default=os.environ.get("SURVEY_PLATFORM_PROJECT_ROOT", ""))
    parser.add_argument("--work-dir", default=os.environ.get("SURVEY_PLATFORM_WORK_DIR", ""))
    parser.add_argument("--source-root", default="")
    args = parser.parse_args(argv)
    return LaunchContext(
        survey_id=str(args.survey_id).strip(),
        project_root=_optional_path(args.project_root),
        work_dir=_optional_path(args.work_dir),
        source_root=_optional_path(args.source_root),
    )


def default_session_path(context: LaunchContext) -> Path:
    survey_name = context.survey_id or "open_end"
    test_folder = launch_paths.output_dir() if launch_paths.is_test_run() else None
    if test_folder is not None:  # a test run keeps its own session, apart from real coding
        return test_folder / f"{survey_name}.oe_session.sqlite"
    if context.work_dir is not None:
        return context.work_dir / f"{survey_name}.oe_session.sqlite"
    base = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "NormingtonPetts" / "OpenEndCoder"
    return base / f"{survey_name}.oe_session.sqlite"


def next_pending_id(order_before: list[int], responses, saved_id: int) -> int | None:
    """The record Save Assignment moves to: the first Pending one (no codes saved yet,
    not flagged) that came after the saved record in the list as it was, else the first
    Pending one before it. None when there is none."""
    pending = [item.id for item in responses if not item.override_active and not item.flagged and item.id != saved_id]
    if not pending:
        return None
    position = {response_id: index for index, response_id in enumerate(order_before)}
    saved_at = position.get(saved_id, -1)
    later = [response_id for response_id in pending if position.get(response_id, len(order_before)) > saved_at]
    return later[0] if later else pending[0]


def oe_output_folder(session_path: Path, work_dir: Path | None) -> Path:
    """Where every open-end output goes (coded CSV, WinCross table, audit, codebook):
    the job's Data\\Partial\\OEs, i.e. the session's own OEs folder, else the launcher's
    OEs folder, else the session's folder. The survey data and the preliminary and
    working code lists stay where they are."""
    folder = session_path.parent
    if folder.name.casefold().startswith("oes"):
        return folder
    if work_dir is not None and work_dir.is_dir():
        return work_dir
    return folder


def format_code_choice(item: core.CodeInfo) -> str:
    label = item.label or "(label not set)"
    return f"{item.code} | {label}"


def also_text(others: list[str], labels: dict[str, str]) -> str:
    """The "also" note under a response in the code review window: its other codes with
    their labels, e.g. "   also 3 - Cost of living; 7 - Schools" (a code with no label
    shows on its own). Labels can hold commas, so codes are separated by semicolons."""
    if not others:
        return ""
    parts = [f"{code} - {labels[code]}" if labels.get(code) else code for code in others]
    return "   also " + "; ".join(parts)


def parse_code_choice(raw: str) -> str:
    return core.normalize_code(raw.split("|", 1)[0])


def import_scope_key(raw: str) -> str:
    return IMPORT_SCOPE_LABELS.get(raw, "new_or_changed")


class RecordCoderApp:
    def __init__(self, root: tk.Tk, context: LaunchContext) -> None:
        self.root = root
        self.context = context
        self.session: core.CodingSession | None = None
        self.question_by_display: dict[str, core.QuestionInfo] = {}
        self.codebook_question_by_display: dict[str, core.QuestionInfo] = {}
        self.responses: list[core.ResponseInfo] = []
        self.selected_response_id: int | None = None
        self.working_codes: list[str] = []

        self.project_var = tk.StringVar()
        self.session_var = tk.StringVar()
        self.data_var = tk.StringVar()
        self.key_var = tk.StringVar()
        self.codelist_var = tk.StringVar()
        self.status_var = tk.StringVar(value="Ready")

        self.question_var = tk.StringVar()
        self.response_filter_var = tk.StringVar(value="Pending")
        self.response_import_scope_var = tk.StringVar(value="New or changed")
        self.response_code_filter_var = tk.StringVar(value=ALL_CODE_FILTER)
        self.response_code_scope_var = tk.StringVar(value="Either")
        self.response_search_var = tk.StringVar()
        self.response_progress_var = tk.StringVar(value="No data imported")
        self.selected_record_var = tk.StringVar(value="No response selected")
        self.original_codes_var = tk.StringVar(value="Original codes: (none)")
        self.code_choice_var = tk.StringVar()
        self.flagged_var = tk.BooleanVar(value=False)

        self.codebook_question_var = tk.StringVar()
        self.codebook_search_var = tk.StringVar()
        self.edit_code_var = tk.StringVar()
        self.edit_label_var = tk.StringVar()
        self.edit_supercategory_var = tk.StringVar()
        self.edit_direction_var = tk.StringVar(value="o")
        self.edit_active_var = tk.BooleanVar(value=True)
        self.edit_review_flag_var = tk.BooleanVar(value=False)
        self.edit_review_note_var = tk.StringVar()
        self.edit_source_var = tk.StringVar(value="user")
        self.recheck_var = tk.BooleanVar(value=True)

        self.export_var = tk.StringVar()
        self.review_status_var = tk.StringVar(value="Import survey data to begin.")

        self.response_tree: ttk.Treeview | None = None
        self.verbatim_text: tk.Text | None = None
        self.assignment_list: tk.Listbox | None = None
        self.notes_text: tk.Text | None = None
        self.code_choice_combo: ttk.Combobox | None = None
        self.response_code_filter_combo: ttk.Combobox | None = None
        self.codebook_tree: ttk.Treeview | None = None
        self.review_tree: ttk.Treeview | None = None
        self.key_combo: ttk.Combobox | None = None

        self._configure_window()
        self._build_ui()
        self._open_session(default_session_path(context), quiet=True)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.bind("<Control-s>", lambda _event: self.save_assignment())

    def _configure_window(self) -> None:
        self.root.title(APP_TITLE)
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        width = min(1500, max(1120, screen_w - 100))
        height = min(920, max(720, screen_h - 120))
        x = max(0, (screen_w - width) // 2)
        y = max(0, (screen_h - height) // 2)
        self.root.geometry(f"{width}x{height}+{x}+{y}")
        self.root.minsize(1060, 680)

    def _build_ui(self) -> None:
        brand.apply_theme(self.root)
        brand.set_app_icon(self.root, "open_end_coder")
        header_strip = brand.add_header(self.root, 'Open-End Coder', 'Code open-end responses record by record')
        self.runner = brand.Runner(header_strip)  # runs while Claude is coding
        launch_paths.add_test_run_banner(self.root)
        outer = ttk.Frame(self.root, padding=10)
        outer.pack(fill=tk.BOTH, expand=True)

        header = ttk.Frame(outer)
        header.pack(fill=tk.X, pady=(0, 8))
        ttk.Label(header, textvariable=self.project_var).pack(side=tk.LEFT)
        ttk.Label(header, text="   Session:").pack(side=tk.LEFT)
        ttk.Label(header, textvariable=self.session_var).pack(side=tk.LEFT, padx=(4, 0))
        ttk.Button(header, text="Open Session", command=self.open_session).pack(side=tk.RIGHT, padx=(6, 0))
        ttk.Button(header, text="New Session", command=self.new_session).pack(side=tk.RIGHT)

        setup = ttk.LabelFrame(outer, text="Project Inputs")
        setup.pack(fill=tk.X, pady=(0, 8))
        setup.grid_columnconfigure(1, weight=1)

        ttk.Label(setup, text="Survey data").grid(row=0, column=0, sticky="w", padx=6, pady=5)
        ttk.Entry(setup, textvariable=self.data_var).grid(row=0, column=1, sticky="ew", padx=6, pady=5)
        ttk.Button(setup, text="Browse", command=self.browse_data).grid(row=0, column=2, padx=4, pady=5)
        ttk.Label(setup, text="Key").grid(row=0, column=3, sticky="e", padx=(10, 4), pady=5)
        self.key_combo = ttk.Combobox(setup, textvariable=self.key_var, width=18, state="readonly")
        self.key_combo.grid(row=0, column=4, padx=4, pady=5)
        ttk.Button(setup, text="Import / Update", command=self.import_data).grid(row=0, column=5, padx=6, pady=5)

        ttk.Label(setup, text="Code list").grid(row=1, column=0, sticky="w", padx=6, pady=5)
        ttk.Entry(setup, textvariable=self.codelist_var).grid(row=1, column=1, columnspan=4, sticky="ew", padx=6, pady=5)
        ttk.Button(setup, text="Import Codes...", command=self.import_codes).grid(row=1, column=5, padx=6, pady=5)

        ttk.Label(setup, text="Claude review").grid(row=2, column=0, sticky="w", padx=6, pady=5)
        ttk.Label(
            setup,
            text="Drafts a code list, or codes new responses against the existing one.",
        ).grid(row=2, column=1, sticky="w", padx=6, pady=5)
        checks = ttk.Frame(setup)
        checks.grid(row=2, column=2, padx=4, pady=5, sticky="w")
        ttk.Checkbutton(checks, text="Recheck 98s, flagged responses and codes", variable=self.recheck_var).pack(anchor="w")
        ttk.Button(setup, text="Prepare Claude Review", command=self.prepare_claude_review).grid(
            row=2, column=5, padx=6, pady=5
        )

        notebook = ttk.Notebook(outer)
        notebook.pack(fill=tk.BOTH, expand=True)
        coding_tab = ttk.Frame(notebook, padding=8)
        codebook_tab = ttk.Frame(notebook, padding=8)
        review_tab = ttk.Frame(notebook, padding=8)
        notebook.add(coding_tab, text="Code Responses")
        notebook.add(codebook_tab, text="Codebook")
        notebook.add(review_tab, text="Review & Export")
        # The review summary refreshes whenever its tab is opened.
        notebook.bind(
            "<<NotebookTabChanged>>",
            lambda _event: self.refresh_review() if notebook.select() == str(review_tab) else None,
        )
        self._build_coding_tab(coding_tab)
        self._build_codebook_tab(codebook_tab)
        self._build_review_tab(review_tab)

        footer = ttk.Frame(outer)
        footer.pack(fill=tk.X, pady=(8, 0))
        ttk.Label(footer, textvariable=self.status_var).pack(side=tk.LEFT)

    def _build_coding_tab(self, tab: ttk.Frame) -> None:
        controls = ttk.Frame(tab)
        controls.pack(fill=tk.X, pady=(0, 8))
        ttk.Label(controls, text="Question").pack(side=tk.LEFT)
        question_combo = ttk.Combobox(controls, textvariable=self.question_var, state="readonly", width=22)
        question_combo.pack(side=tk.LEFT, padx=(6, 14))
        question_combo.bind("<<ComboboxSelected>>", lambda _event: self.refresh_responses())
        self.question_combo = question_combo
        ttk.Label(controls, text="Import").pack(side=tk.LEFT)
        import_combo = ttk.Combobox(
            controls,
            textvariable=self.response_import_scope_var,
            values=tuple(IMPORT_SCOPE_LABELS),
            state="readonly",
            width=15,
        )
        import_combo.pack(side=tk.LEFT, padx=(6, 14))
        import_combo.bind("<<ComboboxSelected>>", lambda _event: self.refresh_responses())
        ttk.Label(controls, text="Status").pack(side=tk.LEFT)
        status_combo = ttk.Combobox(
            controls,
            textvariable=self.response_filter_var,
            values=STATUS_VALUES,
            state="readonly",
            width=10,
        )
        status_combo.pack(side=tk.LEFT, padx=(6, 14))
        status_combo.bind("<<ComboboxSelected>>", lambda _event: self.refresh_responses())
        ttk.Label(controls, text="Code").pack(side=tk.LEFT)
        self.response_code_filter_combo = ttk.Combobox(
            controls,
            textvariable=self.response_code_filter_var,
            values=(ALL_CODE_FILTER, BLANK_CODE_FILTER),
            state="readonly",
            width=11,
        )
        self.response_code_filter_combo.pack(side=tk.LEFT, padx=(6, 8))
        self.response_code_filter_combo.bind("<<ComboboxSelected>>", lambda _event: self.refresh_responses())
        scope_combo = ttk.Combobox(
            controls,
            textvariable=self.response_code_scope_var,
            values=CODE_SCOPE_VALUES,
            state="readonly",
            width=8,
        )
        scope_combo.pack(side=tk.LEFT, padx=(0, 14))
        scope_combo.bind("<<ComboboxSelected>>", lambda _event: self.refresh_responses())
        ttk.Label(controls, text="Search").pack(side=tk.LEFT)
        search = ttk.Entry(controls, textvariable=self.response_search_var, width=24)
        search.pack(side=tk.LEFT, padx=(6, 6), fill=tk.X, expand=True)
        search.bind("<KeyRelease>", lambda _event: self.refresh_responses())
        self.wave_lock_button = ttk.Button(controls, text="Unlock Prior Waves...", command=self.toggle_prior_waves)
        self.wave_lock_button.pack(side=tk.LEFT, padx=(6, 0))
        ttk.Label(controls, textvariable=self.response_progress_var).pack(side=tk.RIGHT, padx=(12, 0))

        paned = ttk.Panedwindow(tab, orient=tk.HORIZONTAL)
        paned.pack(fill=tk.BOTH, expand=True)
        left = ttk.Frame(paned)
        right = ttk.Frame(paned)
        paned.add(left, weight=3)
        paned.add(right, weight=2)

        tree_wrap = ttk.Frame(left)
        tree_wrap.pack(fill=tk.BOTH, expand=True, padx=(0, 8))
        tree_wrap.grid_rowconfigure(0, weight=1)
        tree_wrap.grid_columnconfigure(0, weight=1)
        columns = ("key", "import", "status", "original", "final", "verbatim")
        self.response_tree = ttk.Treeview(tree_wrap, columns=columns, show="headings", selectmode="browse")
        self.response_tree.tag_configure("split_check", background="#fde9c8")  # left on a code a review split
        headings = {
            "key": ("Record", 100),
            "import": ("Import", 105),
            "status": ("Status", 80),
            "original": ("Original", 85),
            "final": ("Final", 85),
            "verbatim": ("Response", 520),
        }
        for column, (label, width) in headings.items():
            self.response_tree.heading(column, text=label)
            self.response_tree.column(
                column,
                width=width,
                minwidth=width if column != "verbatim" else 220,
                stretch=column == "verbatim",
                anchor="w",
            )
        yscroll = ttk.Scrollbar(tree_wrap, orient=tk.VERTICAL, command=self.response_tree.yview)
        xscroll = ttk.Scrollbar(tree_wrap, orient=tk.HORIZONTAL, command=self.response_tree.xview)
        self.response_tree.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set)
        self.response_tree.grid(row=0, column=0, sticky="nsew")
        yscroll.grid(row=0, column=1, sticky="ns")
        xscroll.grid(row=1, column=0, sticky="ew")
        self.response_tree.bind("<<TreeviewSelect>>", lambda _event: self.response_selected())

        editor = ttk.Frame(right)
        editor.pack(fill=tk.BOTH, expand=True)
        ttk.Label(editor, textvariable=self.selected_record_var, font=("Segoe UI", 11, "bold")).pack(
            anchor="w", pady=(0, 4)
        )
        self.verbatim_text = tk.Text(editor, height=7, wrap=tk.WORD)
        self.verbatim_text.pack(fill=tk.X, pady=(0, 6))
        self.verbatim_text.configure(state=tk.DISABLED)
        ttk.Label(editor, textvariable=self.original_codes_var).pack(anchor="w", pady=(0, 6))

        ttk.Label(editor, text="Final code assignments").pack(anchor="w")
        assignment_wrap = ttk.Frame(editor)
        assignment_wrap.pack(fill=tk.X, pady=(4, 6))
        self.assignment_list = tk.Listbox(assignment_wrap, height=5, exportselection=False)
        self.assignment_list.pack(side=tk.LEFT, fill=tk.X, expand=True)
        assignment_scroll = ttk.Scrollbar(assignment_wrap, orient=tk.VERTICAL, command=self.assignment_list.yview)
        assignment_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.assignment_list.configure(yscrollcommand=assignment_scroll.set)

        add_row = ttk.Frame(editor)
        add_row.pack(fill=tk.X, pady=(0, 6))
        self.code_choice_combo = ttk.Combobox(add_row, textvariable=self.code_choice_var, state="normal")
        self.code_choice_combo.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Button(add_row, text="Add", command=self.add_assignment_code).pack(side=tk.LEFT, padx=(6, 0))
        ttk.Button(add_row, text="New Code", command=self.create_code_from_coding).pack(side=tk.LEFT, padx=(6, 0))

        order_row = ttk.Frame(editor)
        order_row.pack(fill=tk.X, pady=(0, 8))
        ttk.Button(order_row, text="Remove", command=self.remove_assignment_code).pack(side=tk.LEFT)
        ttk.Button(order_row, text="Restore Original", command=self.reset_assignment).pack(side=tk.RIGHT)

        flag_row = ttk.Frame(editor)
        flag_row.pack(fill=tk.X, pady=(0, 4))
        ttk.Checkbutton(flag_row, text="Flag for review", variable=self.flagged_var).pack(side=tk.LEFT)
        ttk.Label(flag_row, text="Notes").pack(side=tk.LEFT, padx=(16, 4))
        self.notes_text = tk.Text(editor, height=3, wrap=tk.WORD)
        self.notes_text.pack(fill=tk.X, pady=(0, 8))

        actions = ttk.Frame(editor)
        actions.pack(fill=tk.X)
        # Saves, then moves to the next Pending record when there is one.
        ttk.Button(actions, text="Save Assignment", command=self.save_assignment, style="Accent.TButton").pack(
            side=tk.LEFT
        )

    def _build_codebook_tab(self, tab: ttk.Frame) -> None:
        controls = ttk.Frame(tab)
        controls.pack(fill=tk.X, pady=(0, 8))
        ttk.Label(controls, text="Question").pack(side=tk.LEFT)
        combo = ttk.Combobox(controls, textvariable=self.codebook_question_var, state="readonly", width=28)
        combo.pack(side=tk.LEFT, padx=(6, 14))
        combo.bind("<<ComboboxSelected>>", lambda _event: self.refresh_codebook())
        self.codebook_question_combo = combo
        ttk.Label(controls, text="Search").pack(side=tk.LEFT)
        search = ttk.Entry(controls, textvariable=self.codebook_search_var, width=34)
        search.pack(side=tk.LEFT, padx=(6, 6), fill=tk.X, expand=True)
        search.bind("<KeyRelease>", lambda _event: self.refresh_codebook())
        ttk.Button(controls, text="New Code", command=self.new_codebook_entry).pack(side=tk.RIGHT)
        ttk.Button(controls, text="Clear Blank Codes", command=self.clear_blank_codes).pack(
            side=tk.RIGHT, padx=(0, 6)
        )
        ttk.Button(controls, text="Clean Up Others", command=self.cleanup_other_code).pack(
            side=tk.RIGHT, padx=(0, 6)
        )

        paned = ttk.Panedwindow(tab, orient=tk.HORIZONTAL)
        paned.pack(fill=tk.BOTH, expand=True)
        left = ttk.Frame(paned)
        right = ttk.Frame(paned)
        paned.add(left, weight=3)
        paned.add(right, weight=2)

        tree_wrap = ttk.Frame(left)
        tree_wrap.pack(fill=tk.BOTH, expand=True, padx=(0, 8))
        tree_wrap.grid_rowconfigure(0, weight=1)
        tree_wrap.grid_columnconfigure(0, weight=1)
        columns = ("code", "label", "supercategory", "direction", "source", "active", "review")
        self.codebook_tree = ttk.Treeview(tree_wrap, columns=columns, show="headings", selectmode="browse")
        widths = {
            "code": 70,
            "label": 260,
            "supercategory": 210,
            "direction": 70,
            "source": 90,
            "active": 60,
            "review": 70,
        }
        for column in columns:
            self.codebook_tree.heading(column, text=column.replace("_", " ").title())
            self.codebook_tree.column(
                column,
                width=widths[column],
                minwidth=widths[column],
                stretch=column in {"label", "supercategory"},
                anchor="w",
            )
        scrollbar = ttk.Scrollbar(tree_wrap, orient=tk.VERTICAL, command=self.codebook_tree.yview)
        self.codebook_tree.configure(yscrollcommand=scrollbar.set)
        self.codebook_tree.bind("<Double-1>", self.show_code_responses)
        self.codebook_tree.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.codebook_tree.bind("<<TreeviewSelect>>", lambda _event: self.codebook_selected())

        editor = ttk.LabelFrame(right, text="Code Metadata")
        editor.pack(fill=tk.X)
        editor.grid_columnconfigure(1, weight=1)
        ttk.Label(editor, text="Code").grid(row=0, column=0, padx=6, pady=6, sticky="w")
        ttk.Entry(editor, textvariable=self.edit_code_var, width=16).grid(row=0, column=1, padx=6, pady=6, sticky="ew")
        ttk.Label(editor, text="Category label").grid(row=1, column=0, padx=6, pady=6, sticky="w")
        ttk.Entry(editor, textvariable=self.edit_label_var).grid(row=1, column=1, padx=6, pady=6, sticky="ew")
        ttk.Label(editor, text="Supercategory").grid(row=2, column=0, padx=6, pady=6, sticky="w")
        ttk.Entry(editor, textvariable=self.edit_supercategory_var).grid(row=2, column=1, padx=6, pady=6, sticky="ew")
        ttk.Label(editor, text="Direction").grid(row=3, column=0, padx=6, pady=6, sticky="w")
        direction_row = ttk.Frame(editor)
        direction_row.grid(row=3, column=1, padx=6, pady=6, sticky="w")
        for value, label in (("+", "Positive"), ("-", "Negative"), ("o", "Neutral")):
            ttk.Radiobutton(direction_row, text=label, variable=self.edit_direction_var, value=value).pack(
                side=tk.LEFT, padx=(0, 10)
            )
        ttk.Label(editor, text="Source").grid(row=4, column=0, padx=6, pady=6, sticky="w")
        ttk.Label(editor, textvariable=self.edit_source_var).grid(row=4, column=1, padx=6, pady=6, sticky="w")
        ttk.Checkbutton(editor, text="Active", variable=self.edit_active_var).grid(
            row=5, column=1, padx=6, pady=6, sticky="w"
        )
        ttk.Checkbutton(
            editor, text="Flag for review (e.g. too broad: split it)", variable=self.edit_review_flag_var
        ).grid(row=6, column=1, padx=6, pady=(6, 0), sticky="w")
        ttk.Label(editor, text="Review note").grid(row=7, column=0, padx=6, pady=6, sticky="w")
        ttk.Entry(editor, textvariable=self.edit_review_note_var).grid(row=7, column=1, padx=6, pady=6, sticky="ew")
        ttk.Label(
            editor,
            text="Flagged codes go to the next Prepare Claude Review with all their responses.",
            foreground="#6b6b6b",
        ).grid(row=8, column=1, padx=6, sticky="w")
        ttk.Button(editor, text="Save Metadata", command=self.save_code_metadata).grid(
            row=9, column=1, padx=6, pady=10, sticky="e"
        )

    def _build_review_tab(self, tab: ttk.Frame) -> None:
        ttk.Label(
            tab,
            text="The coded CSV is generated from record-specific assignments. The imported source is never overwritten.",
        ).pack(anchor="w", pady=(0, 8))

        tree_wrap = ttk.Frame(tab)
        tree_wrap.pack(fill=tk.BOTH, expand=True)
        tree_wrap.grid_rowconfigure(0, weight=1)
        tree_wrap.grid_columnconfigure(0, weight=1)
        columns = ("question", "total", "coded", "pending", "flagged", "blank")
        self.review_tree = ttk.Treeview(tree_wrap, columns=columns, show="headings", height=12)
        widths = {"question": 180, "total": 90, "coded": 90, "pending": 90, "flagged": 90, "blank": 100}
        labels = {
            "question": "Question",
            "total": "Responses",
            "coded": "Reviewed",
            "pending": "Pending",
            "flagged": "Flagged",
            "blank": "Blank Final",
        }
        for column in columns:
            self.review_tree.heading(column, text=labels[column])
            self.review_tree.column(column, width=widths[column], minwidth=widths[column], anchor="w")
        scroll = ttk.Scrollbar(tree_wrap, orient=tk.VERTICAL, command=self.review_tree.yview)
        self.review_tree.configure(yscrollcommand=scroll.set)
        self.review_tree.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")

        ttk.Label(tab, textvariable=self.review_status_var).pack(anchor="w", pady=(8, 8))

        export = ttk.LabelFrame(tab, text="Primary Output")
        export.pack(fill=tk.X, pady=(0, 8))
        export.grid_columnconfigure(1, weight=1)
        ttk.Label(export, text="Coded CSV").grid(row=0, column=0, padx=6, pady=8, sticky="w")
        ttk.Entry(export, textvariable=self.export_var).grid(row=0, column=1, padx=6, pady=8, sticky="ew")
        ttk.Button(export, text="Browse", command=self.browse_export).grid(row=0, column=2, padx=4, pady=8)
        ttk.Button(export, text="Export", command=self.export_coded_csv, style="Accent.TButton").grid(row=0, column=3, padx=6, pady=8)
        ttk.Button(export, text="Export Codebook", command=self.export_codebook).grid(row=0, column=4, padx=(0, 6), pady=8)

        ttk.Label(
            export,
            text="Export writes the coded CSV, the WinCross open-end table and the coding audit to the OEs folder.",
            foreground="#6b6b6b",
        ).grid(row=1, column=1, columnspan=4, padx=6, pady=(0, 6), sticky="w")

    def _session_required(self) -> core.CodingSession:
        if self.session is None:
            raise ValueError("Open or create a coding session first.")
        return self.session

    def _open_session(self, path: Path, *, quiet: bool = False) -> None:
        try:
            if self.session is not None:
                self.session.close()
            self.session = core.CodingSession(
                path,
                survey_id=self.context.survey_id,
                project_root=self.context.project_root,
            )
        except Exception as exc:
            self.session = None
            messagebox.showerror("Session error", str(exc))
            return
        self.session_var.set(str(self.session.path))
        self._update_wave_lock_button()
        survey_label = self.session.get_meta("survey_id") or self.context.survey_id or "Unassigned project"
        self.project_var.set(survey_label)
        dataset = self.session.active_dataset()
        if dataset is not None:
            self.data_var.set(str(dataset["source_path"]))
            self.key_var.set(str(dataset["key_column"]))
            self._load_key_choices(Path(str(dataset["source_path"])), silent=True)
            self._set_default_export(Path(str(dataset["source_path"])))
        else:
            suggestion = core.suggest_latest_data_file(self.context.project_root, self.context.work_dir)
            if suggestion is not None:
                self.data_var.set(str(suggestion))
                self._load_key_choices(suggestion, silent=True)
                self._set_default_export(suggestion)
        self.codelist_var.set(self.session.get_meta("codelist_path"))
        # Codes still without labels get them from the saved code list (a session
        # whose list was loaded before its data, or saved by an older version).
        filled, problem = self.session.fill_labels_from_saved_codelist()
        self.refresh_all()
        if not quiet:
            self.status_var.set(f"Opened session: {self.session.path}")
        if filled:
            self.status_var.set(f"Opened session; filled {filled} code label(s) from {Path(self.codelist_var.get()).name}.")
        if problem:
            self.status_var.set(f"Opened session; code labels not filled: {problem}.")

    def open_session(self) -> None:
        initial = self.session.path.parent if self.session is not None else (self.context.work_dir or Path.home())
        picked = filedialog.askopenfilename(
            title="Open Open-End Coding Session",
            initialdir=str(initial),
            filetypes=[("OE session", "*.oe_session.sqlite"), ("SQLite", "*.sqlite"), ("All files", "*.*")],
        )
        if picked:
            self._open_session(Path(picked))

    def new_session(self) -> None:
        initial = self.context.work_dir or (self.session.path.parent if self.session is not None else Path.home())
        initial_name = f"{self.context.survey_id or 'open_end'}.oe_session.sqlite"
        picked = filedialog.asksaveasfilename(
            title="Create Open-End Coding Session",
            initialdir=str(initial),
            initialfile=initial_name,
            defaultextension=".sqlite",
            filetypes=[("OE session", "*.oe_session.sqlite"), ("SQLite", "*.sqlite")],
        )
        if picked:
            path = Path(picked)
            if path.exists() and not messagebox.askyesno("Open existing session", f"This session already exists:\n{path}\n\nOpen it?"):
                return
            self._open_session(path)

    def browse_data(self) -> None:
        initial = self.context.project_root / "Data" if self.context.project_root else Path.home()
        picked = filedialog.askopenfilename(
            title="Select Survey Data",
            initialdir=str(initial if initial.exists() else Path.home()),
            filetypes=[("Survey data", "*.csv *.xlsx *.xlsm"), ("All files", "*.*")],
        )
        if not picked:
            return
        path = Path(picked)
        self.data_var.set(str(path))
        self._load_key_choices(path)
        self._set_default_export(path)

    def _load_key_choices(self, path: Path, *, silent: bool = False) -> None:
        try:
            headers, _rows = core.read_tabular(path)
        except Exception as exc:
            if not silent:
                messagebox.showerror("Datafile error", str(exc))
            return
        if self.key_combo is not None:
            self.key_combo["values"] = headers
        current = core.resolve_column(headers, self.key_var.get()) if self.key_var.get() else None
        if current:
            self.key_var.set(current)
            return
        suggestion = core.suggest_key_column(headers)
        self.key_var.set(suggestion or "")

    def import_data(self) -> None:
        try:
            session = self._session_required()
            path = Path(self.data_var.get().strip())
            key = self.key_var.get().strip()
            if session.active_dataset() is not None:
                ok = messagebox.askyesno(
                    "Import updated data",
                    "Import this datafile into the current session? Existing record-level overrides will be preserved by key.",
                )
                if not ok:
                    return
            summary = session.import_data(path, key_column=key)
        except Exception as exc:
            messagebox.showerror("Import failed", str(exc))
            return
        self.key_var.set(summary.key_column)
        self._set_default_export(summary.source_path)
        self.refresh_all()
        self.status_var.set(
            f"Imported {summary.row_count} rows, {summary.question_count} open ends, "
            f"{summary.new_response_count} new and {summary.source_changed_response_count} source-changed "
            f"responses; preserved {summary.preserved_override_count} overrides"
            + (
                f"; flagged {summary.changed_override_count} source-changed override(s)"
                if summary.changed_override_count
                else ""
            )
            + (
                f"; filled {summary.codelist_labels_filled} label(s) from "
                f"{Path(session.get_meta('codelist_path')).name}."
                if summary.codelist_labels_filled
                else "."
            )
        )
        if summary.codelist_problem:
            messagebox.showwarning("Code list not applied", f"Code labels were not filled: {summary.codelist_problem}.")

    def import_codes(self) -> None:
        """Import Codes: a working code list (.xlsx/.xlsm/.csv, every question) or a
        WinCross codebook (.txt, into the question shown on the Codebook tab).
        Existing labels are kept; the report lists any that differ, with a button
        to overwrite them."""
        current = self.codelist_var.get().strip()
        if current and Path(current).parent.is_dir():
            initial = Path(current).parent
        elif self.data_var.get().strip():
            initial = Path(self.data_var.get().strip()).parent
        else:
            initial = self.context.work_dir or Path.home()
        picked = filedialog.askopenfilename(
            title="Import Codes",
            initialdir=str(initial if Path(initial).exists() else Path.home()),
            initialfile=Path(current).name if current else "",
            filetypes=[
                ("Code lists", "*.xlsx *.xlsm *.csv *.txt"),
                ("Working code list", "*.xlsx *.xlsm *.csv"),
                ("WinCross codebook", "*.txt"),
                ("All files", "*.*"),
            ],
        )
        if not picked:
            return
        if Path(picked).suffix.casefold() == ".txt":
            self.import_wincross_codebook(Path(picked))
        else:
            self.codelist_var.set(picked)
            self.load_codelist()

    def load_codelist(self, *, overwrite_existing: bool = False) -> None:
        try:
            session = self._session_required()
            summary = session.load_codelist(
                Path(self.codelist_var.get().strip()),
                overwrite_existing=overwrite_existing,
            )
        except Exception as exc:
            messagebox.showerror("Code list import failed", str(exc))
            return
        if not session.questions():
            # No data yet, so no questions to match: the list is remembered and
            # applied when the data is imported (core.import_data).
            self.status_var.set(f"{summary.source_path.name} saved; its labels are applied when you import the data.")
            messagebox.showinfo(
                "Code list saved",
                f"No survey data has been imported yet, so {summary.source_path.name} has no questions to match.\n\n"
                "It is saved with the session and its labels are filled in when you import the data.",
            )
            return
        self.refresh_codebook()
        self.refresh_code_choices()
        self.status_var.set(
            f"Imported {summary.parsed_code_count} code definitions: "
            f"{summary.added_code_count} added, {summary.updated_code_count} updated, "
            f"{len(summary.conflicts)} kept as they were, "
            f"{len(summary.overwrites)} field(s) overwritten."
        )
        overwrite = None if overwrite_existing or not summary.conflicts else (
            lambda: self.load_codelist(overwrite_existing=True)
        )
        self.show_codelist_import_report(summary, overwrite=overwrite)

    # --- Claude review ---------------------------------------------------------

    def prepare_claude_review(self) -> None:
        import threading

        import oe_gui_review as review

        try:
            session = self._session_required()
            if session.active_dataset() is None:
                raise ValueError("Import survey data first.")
            status = review.question_status(session)
        except Exception as exc:
            messagebox.showerror("Claude review", str(exc))
            return
        picked = self.ask_review_questions(status)
        if picked is None:
            return
        session_path = session.path
        questions = () if len(picked) == len(status) else tuple(picked)
        recheck = ("98", "flagged", "codes") if self.recheck_var.get() else ()
        outcome: dict[str, object] = {}

        def work() -> None:
            try:
                outcome["review"] = review.prepare_review_anywhere(session_path, recheck=recheck,
                                                                   questions=questions)
            except Exception as exc:  # shown in the window
                outcome["error"] = exc

        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        self.status_var.set("Preparing the Claude review...")
        self.root.config(cursor="watch")

        def wait() -> None:
            if thread.is_alive():
                self.root.after(500, wait)
                return
            self.root.config(cursor="")
            if "error" in outcome:
                self.status_var.set("Claude review not prepared.")
                messagebox.showerror("Claude review", str(outcome["error"]))
                return
            prepared = outcome["review"]
            self.status_var.set(f"Claude review prepared: {prepared.folder}")
            self.show_claude_review(prepared, review)

        self.root.after(500, wait)

    def ask_review_questions(self, status: list[tuple[str, bool]]) -> list[str] | None:
        """Pick the questions for the review; None when cancelled. Questions with a code list
        continue it (today's new responses); questions without one are drafted from scratch."""
        window = tk.Toplevel(self.root)
        window.title("Prepare Claude review")
        window.transient(self.root)
        window.resizable(False, False)
        body = ttk.Frame(window, padding=12)
        body.pack(fill=tk.BOTH, expand=True)
        recheck = self.recheck_var.get()
        ttk.Label(
            body,
            text="Questions with a code list: today's new responses are coded against it. Reused codes keep "
                 "their numbers; new codes are added after them."
                 + (" Earlier 98s (not edited by hand), flagged responses and flagged codes go back for another look;"
                    " codes held by more than 9% of respondents are flagged automatically (once; a flag you"
                    " untick stays off)."
                    if recheck else "")
                 + "\nQuestions without one: a list is drafted from scratch on this PC (about a minute), "
                   "then every response is reviewed.\nTick the questions to prepare (all with a list, or all without).",
            wraplength=520, justify="left",
        ).pack(anchor="w", pady=(0, 8))
        boxes = ttk.Frame(body)
        boxes.pack(anchor="w", fill=tk.X)
        picks: list[tuple[str, tk.BooleanVar]] = []
        any_list = any(has for _name, has in status)
        for name, has in status:
            # Default: everything when the whole job is in one state, otherwise the questions with a list.
            var = tk.BooleanVar(master=window, value=has or not any_list)
            ttk.Checkbutton(boxes, text=f"{name}  ({'continue its code list' if has else 'no code list yet: from scratch'})",
                            variable=var).pack(anchor="w")
            picks.append((name, var))

        def set_all(value: bool) -> None:
            for _name, var in picks:
                var.set(value)

        result: dict[str, list[str]] = {}

        def ok() -> None:
            chosen = [name for name, var in picks if var.get()]
            if not chosen:
                messagebox.showerror("Claude review", "Tick at least one question.", parent=window)
                return
            states = {has for name, has in status if name in chosen}
            if len(states) > 1:
                messagebox.showerror(
                    "Claude review",
                    "Questions with and without a code list need separate reviews. "
                    "Prepare the ones without a list first (from scratch), then the others.",
                    parent=window,
                )
                return
            result["picked"] = chosen
            window.destroy()

        buttons = ttk.Frame(body)
        buttons.pack(fill=tk.X, pady=(10, 0))
        ttk.Button(buttons, text="All", command=lambda: set_all(True)).pack(side=tk.LEFT)
        ttk.Button(buttons, text="None", command=lambda: set_all(False)).pack(side=tk.LEFT, padx=(6, 0))
        ttk.Button(buttons, text="Cancel", command=window.destroy).pack(side=tk.RIGHT)
        ttk.Button(buttons, text="Prepare", command=ok).pack(side=tk.RIGHT, padx=(0, 6))
        window.bind("<Escape>", lambda _event: window.destroy())
        window.grab_set()
        self.root.wait_window(window)
        return result.get("picked")

    def show_claude_review(self, prepared, review) -> None:
        import os

        window = tk.Toplevel(self.root)
        window.title("Claude Review")
        window.transient(self.root)
        outer = ttk.Frame(window, padding=12)
        outer.pack(fill=tk.BOTH, expand=True)
        mode = "From scratch" if prepared.mode == "scratch" else "Continue from the current code list"
        counts = ", ".join(f"{name}: {count} to code" for name, count in prepared.questions.items())
        ttk.Label(outer, text=mode, font=("Segoe UI", 12, "bold")).pack(anchor="w")
        ttk.Label(outer, text=counts).pack(anchor="w", pady=(2, 6))
        for note in prepared.notes:
            ttk.Label(outer, text=note, wraplength=760).pack(anchor="w")
        cli = review.claude_cli()
        steps = (
            "Click Run with Claude, or paste this line into Claude Code (started in the SurveyPlatform folder):"
            if cli
            else "Paste this line into Claude Code, started in the SurveyPlatform folder. It has been copied:"
        )
        ttk.Label(outer, text=steps, wraplength=760).pack(anchor="w", pady=(8, 2))
        # Tk variables are emptied when Python drops them, so the window keeps them.
        prompt_var = tk.StringVar(master=window, value=prepared.prompt)
        window.prompt_var = prompt_var
        ttk.Entry(outer, textvariable=prompt_var, width=110, state="readonly").pack(fill=tk.X)
        ttk.Label(
            outer,
            text="When it finishes, the coding is already in this session: click Refresh. "
                 "Check it in Code Responses with Import set to 'New or changed'.",
            wraplength=760,
        ).pack(anchor="w", pady=(8, 8))
        status_var = tk.StringVar(master=window, value="")
        window.status_var = status_var
        ttk.Label(outer, textvariable=status_var, wraplength=760).pack(anchor="w")

        def copy() -> None:
            self.root.clipboard_clear()
            self.root.clipboard_append(prepared.prompt)
            status_var.set("Copied.")

        def finish_import() -> bool:
            """Build and import what Claude coded but did not import; True when imported."""
            try:
                report = review.finish_review(prepared.folder)
            except Exception as exc:
                messagebox.showerror("Run with Claude", str(exc), parent=window)
                return False
            self.refresh_all()
            first = next((line for line in report.splitlines() if line.startswith("Applied")), "")
            status_var.set(f"Built and imported the review. {first}".strip())
            return True

        def run() -> None:
            import time

            started = time.time()
            try:
                process = review.run_claude(cli, prepared)
            except Exception as exc:
                messagebox.showerror("Run with Claude", str(exc), parent=window)
                return
            run_button.config(state="disabled")
            status_var.set(f"Claude is coding... (log: {prepared.folder / 'claude run.log'})")
            self._claude_runs = getattr(self, "_claude_runs", 0) + 1
            self.runner.start("Claude is coding")

            def poll() -> None:
                code = process.poll()
                if code is None:
                    # On the main window, so the runner stops even if this window was closed.
                    self.root.after(3000, poll)
                    return
                self._claude_runs -= 1
                if self._claude_runs <= 0:  # another review window's run may still be going
                    self.runner.stop()
                self.refresh_all()
                if not window.winfo_exists():
                    return
                run_button.config(state="normal")
                if code != 0:
                    status_var.set(f"Claude stopped with exit code {code}; see the log in the review folder.")
                    return
                # Claude ending without an error is not proof the coding reached the session.
                state = review.review_state(prepared.folder, since=started - 5)
                if state == "imported":
                    status_var.set("Finished. The session is refreshed.")
                elif state == "coded":
                    status_var.set("Claude coded every question but did not import it into this session.")
                    if not messagebox.askyesno(
                        "Run with Claude",
                        "Claude coded every question but stopped before building and importing the review "
                        "(see 'claude run.log' in the review folder).\n\nBuild and import it into this session now?",
                        parent=window,
                    ) or not finish_import():
                        return
                else:
                    status_var.set("Claude finished without coding every question, so nothing was imported; "
                                   "see 'claude run.log' in the review folder.")
                    return
                self.show_split_summary(prepared.folder, parent=window)

            self.root.after(3000, poll)

        def refresh() -> None:
            self.refresh_all()
            self.show_split_summary(prepared.folder, parent=window)

        buttons = ttk.Frame(outer)
        buttons.pack(fill=tk.X, pady=(6, 0))
        ttk.Button(buttons, text="Copy Line", command=copy).pack(side=tk.LEFT)
        ttk.Button(buttons, text="Open Folder", command=lambda: os.startfile(str(prepared.folder))).pack(side=tk.LEFT, padx=6)
        ttk.Button(buttons, text="Refresh", command=refresh).pack(side=tk.LEFT)
        # For a review whose coding did not reach this session by itself: one done elsewhere
        # (e.g. Claude in the browser), a run that stopped, or a workbook corrected by hand.
        ttk.Button(
            buttons, text="Import a Finished Workbook...",
            command=lambda: self.import_review_workbook(initial_folder=prepared.folder, parent=window),
        ).pack(side=tk.LEFT, padx=6)
        run_button = ttk.Button(buttons, text="Run with Claude", command=run, state="normal" if cli else "disabled")
        run_button.pack(side=tk.RIGHT)
        if not cli:
            ttk.Label(outer, text="Run with Claude needs the Claude Code command-line tool; it was not found.").pack(anchor="w")
        copy()

    def import_review_workbook(self, initial_folder: Path | None = None, parent=None) -> None:
        """A finished review workbook's codes and assignments into the session (from the
        Claude Review window: Import a Finished Workbook)."""
        import oe_gui_review as review

        try:
            session = self._session_required()
        except Exception as exc:
            messagebox.showerror("Import review", str(exc), parent=parent)
            return
        picked = filedialog.askopenfilename(
            title="Select Review Workbook",
            initialdir=str(initial_folder or session.path.parent),
            filetypes=[("Review workbooks", "*.xlsx"), ("All files", "*.*")],
            parent=parent,
        )
        if not picked:
            return
        if not messagebox.askyesno(
            "Import review",
            "Write this review's codes and assignments into the session? Responses that already have codes are left as they are.",
            parent=parent,
        ):
            return
        try:
            report = review.import_review(session.path, Path(picked))  # 96 use read from the code list
        except Exception as exc:
            messagebox.showerror("Import review failed", str(exc))
            return
        self.refresh_all()
        self.status_var.set(f"Imported review: {Path(picked).name}")
        messagebox.showinfo("Review imported", report[:3000])
        self.show_split_summary(Path(picked).parent)

    def show_split_summary(self, folder: Path, parent=None) -> None:
        """Pop up what became of the codes this review was sent to split (nothing is saved)."""
        import oe_gui_review as review

        try:
            text = review.split_summary(self._session_required().path, Path(folder))
        except Exception as exc:  # the summary is a convenience; never block the import
            self.status_var.set(f"Split summary not available: {exc}")
            return
        if not text:
            return
        window = tk.Toplevel(parent or self.root)
        window.title("Split summary")
        window.transient(parent or self.root)
        window.geometry("820x480")
        frame = ttk.Frame(window, padding=10)
        frame.pack(fill=tk.BOTH, expand=True)
        ttk.Label(frame, text="Codes this review was sent to split", font=("Segoe UI", 12, "bold")).pack(anchor="w")
        box = tk.Text(frame, wrap="word", font=("Segoe UI", 10), height=20)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=box.yview)
        box.configure(yscrollcommand=scroll.set)
        scroll.pack(side=tk.RIGHT, fill=tk.Y, pady=(6, 0))
        box.pack(fill=tk.BOTH, expand=True, pady=(6, 0))
        box.tag_configure("head", font=("Segoe UI", 10, "bold"))
        for line in text.splitlines():
            box.insert("end", line + "\n", "head" if line.lstrip().startswith("Code ") or (line and not line.startswith(" ")) else ())
        box.configure(state="disabled")
        ttk.Button(frame, text="Close", command=window.destroy).pack(anchor="e", pady=(8, 0))

    def show_codelist_import_report(self, summary: core.CodelistImportSummary, overwrite=None) -> None:
        differences = [
            ("Kept", item) for item in summary.conflicts
        ] + [
            ("Overwritten", item) for item in summary.overwrites
        ]
        overview = (
            f"Parsed {summary.parsed_code_count} codes | Added {summary.added_code_count} | "
            f"Updated {summary.updated_code_count} | Unchanged {summary.unchanged_code_count} | "
            f"Kept as they were {len(summary.conflicts)} | "
            f"Overwritten fields {len(summary.overwrites)}"
        )
        if not differences:
            messagebox.showinfo(
                "Codelist Import Report",
                f"{overview}\n\nNo metadata differences were found.",
            )
            return

        report = tk.Toplevel(self.root)
        report.title("Codelist Import Report")
        report.transient(self.root)
        report.grab_set()
        width = min(1080, max(820, self.root.winfo_width() - 180))
        height = min(640, max(460, self.root.winfo_height() - 200))
        x = max(0, self.root.winfo_rootx() + (self.root.winfo_width() - width) // 2)
        y = max(0, self.root.winfo_rooty() + (self.root.winfo_height() - height) // 2)
        report.geometry(f"{width}x{height}+{x}+{y}")

        outer = ttk.Frame(report, padding=12)
        outer.pack(fill=tk.BOTH, expand=True)
        ttk.Label(outer, text="Working Codelist Import", font=("Segoe UI", 13, "bold")).pack(
            anchor="w"
        )
        ttk.Label(outer, text=overview).pack(anchor="w", pady=(4, 2))
        ttk.Label(outer, text=str(summary.source_path)).pack(anchor="w", pady=(0, 10))

        tree_wrap = ttk.Frame(outer)
        tree_wrap.pack(fill=tk.BOTH, expand=True)
        tree_wrap.grid_rowconfigure(0, weight=1)
        tree_wrap.grid_columnconfigure(0, weight=1)
        columns = ("question", "action", "code", "field", "existing", "imported")
        tree = ttk.Treeview(tree_wrap, columns=columns, show="headings")
        headings = {
            "question": ("Question", 90),
            "action": ("Action", 100),
            "code": ("Code", 70),
            "field": ("Field", 120),
            "existing": ("Previous", 280),
            "imported": ("Imported", 280),
        }
        for column, (label, column_width) in headings.items():
            tree.heading(column, text=label)
            tree.column(
                column,
                width=column_width,
                minwidth=column_width if column not in {"existing", "imported"} else 160,
                stretch=column in {"existing", "imported"},
                anchor="w",
            )
        for action, difference in differences:
            tree.insert(
                "",
                tk.END,
                values=(
                    difference.question_name,
                    action,
                    difference.code,
                    difference.field.title(),
                    difference.existing,
                    difference.imported,
                ),
            )
        yscroll = ttk.Scrollbar(tree_wrap, orient=tk.VERTICAL, command=tree.yview)
        xscroll = ttk.Scrollbar(tree_wrap, orient=tk.HORIZONTAL, command=tree.xview)
        tree.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set)
        tree.grid(row=0, column=0, sticky="nsew")
        yscroll.grid(row=0, column=1, sticky="ns")
        xscroll.grid(row=1, column=0, sticky="ew")
        self._report_buttons(outer, report, overwrite)

    def import_wincross_codebook(self, path: Path, *, overwrite_existing: bool = False, question=None) -> None:
        """A WinCross codebook (.txt) for one question: the one shown on the Codebook tab."""
        question = question or self._active_codebook_question()
        if self.session is None or question is None:
            messagebox.showerror(
                "Import Codes",
                "A WinCross codebook goes into one question: pick it on the Codebook tab first.",
            )
            return
        if not overwrite_existing and not messagebox.askyesno(
            "Import Codes",
            f"Import the WinCross code labels and NET groups in {path.name} into {question.name}?",
        ):
            return
        try:
            summary = self.session.import_wincross_codebook(path, question.id, overwrite_existing=overwrite_existing)
        except Exception as exc:
            messagebox.showerror("WinCross import failed", str(exc))
            return
        self.refresh_codebook()
        self.refresh_code_choices()
        self.status_var.set(
            f"Imported WinCross codes into {question.name}: {summary.added_code_count} added, "
            f"{summary.updated_code_count} updated, {len(summary.overwrites)} field(s) overwritten, "
            f"{len(summary.conflicts)} kept as they were."
        )
        overwrite = None if overwrite_existing or not summary.conflicts else (
            lambda: self.import_wincross_codebook(path, overwrite_existing=True, question=question)
        )
        self.show_wincross_import_report(summary, overwrite=overwrite)

    def show_wincross_import_report(self, summary: core.WinCrossCodebookImportSummary, overwrite=None) -> None:
        report = tk.Toplevel(self.root)
        report.title("WinCross Codebook Import Report")
        report.transient(self.root)
        report.grab_set()
        width = min(980, max(760, self.root.winfo_width() - 220))
        height = min(620, max(440, self.root.winfo_height() - 220))
        x = max(0, self.root.winfo_rootx() + (self.root.winfo_width() - width) // 2)
        y = max(0, self.root.winfo_rooty() + (self.root.winfo_height() - height) // 2)
        report.geometry(f"{width}x{height}+{x}+{y}")

        outer = ttk.Frame(report, padding=12)
        outer.pack(fill=tk.BOTH, expand=True)
        ttk.Label(
            outer,
            text=f"Imported into {summary.question_name}",
            font=("Segoe UI", 13, "bold"),
        ).pack(anchor="w")
        ttk.Label(
            outer,
            text=(
                f"Parsed {summary.parsed_code_count} codes | Added {summary.added_code_count} | "
                f"Updated {summary.updated_code_count} existing codes | "
                f"Unchanged {summary.unchanged_code_count} | Kept as they were {len(summary.conflicts)} | "
                f"Overwritten fields {len(summary.overwrites)}"
            ),
        ).pack(anchor="w", pady=(4, 2))
        ttk.Label(outer, text=str(summary.source_path)).pack(anchor="w", pady=(0, 10))

        differences = [
            ("Kept", item) for item in summary.conflicts
        ] + [
            ("Overwritten", item) for item in summary.overwrites
        ]
        if differences:
            ttk.Label(
                outer,
                text="Metadata differences handled during this import.",
            ).pack(anchor="w", pady=(0, 5))
            tree_wrap = ttk.Frame(outer)
            tree_wrap.pack(fill=tk.BOTH, expand=True)
            tree_wrap.grid_rowconfigure(0, weight=1)
            tree_wrap.grid_columnconfigure(0, weight=1)
            columns = ("action", "code", "field", "existing", "imported")
            tree = ttk.Treeview(tree_wrap, columns=columns, show="headings")
            headings = {
                "action": ("Action", 100),
                "code": ("Code", 70),
                "field": ("Field", 120),
                "existing": ("Previous", 280),
                "imported": ("Imported", 280),
            }
            for column, (label, column_width) in headings.items():
                tree.heading(column, text=label)
                tree.column(
                    column,
                    width=column_width,
                    minwidth=column_width if column in {"action", "code", "field"} else 160,
                    stretch=column in {"existing", "imported"},
                    anchor="w",
                )
            for action, difference in differences:
                tree.insert(
                    "",
                    tk.END,
                    values=(
                        action,
                        difference.code,
                        difference.field.title(),
                        difference.existing,
                        difference.imported,
                    ),
                )
            yscroll = ttk.Scrollbar(tree_wrap, orient=tk.VERTICAL, command=tree.yview)
            xscroll = ttk.Scrollbar(tree_wrap, orient=tk.HORIZONTAL, command=tree.xview)
            tree.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set)
            tree.grid(row=0, column=0, sticky="nsew")
            yscroll.grid(row=0, column=1, sticky="ns")
            xscroll.grid(row=1, column=0, sticky="ew")
        else:
            ttk.Label(outer, text="No metadata differences were found.").pack(anchor="w", pady=(8, 0))

        self._report_buttons(outer, report, overwrite)

    def _report_buttons(self, outer, report, overwrite) -> None:
        """Close, and (when existing labels were kept) Overwrite These, which imports
        the same file again replacing them."""
        row = ttk.Frame(outer)
        row.pack(fill=tk.X, pady=(10, 0))
        ttk.Button(row, text="Close", command=report.destroy).pack(side=tk.RIGHT)
        if overwrite is not None:
            def run() -> None:
                report.destroy()
                overwrite()

            ttk.Button(row, text="Overwrite These", command=run).pack(side=tk.RIGHT, padx=(0, 6))
            ttk.Label(
                row, text="Kept rows keep their current labels. Overwrite These replaces them with the imported ones.",
                foreground="#6b6b6b",
            ).pack(side=tk.LEFT)

    def refresh_all(self) -> None:
        session = self.session
        questions = session.questions() if session is not None else []
        displays = [question.name for question in questions]
        self.question_by_display = {question.name: question for question in questions}
        self.codebook_question_by_display = dict(self.question_by_display)
        self.question_combo["values"] = displays
        self.codebook_question_combo["values"] = displays
        if displays:
            if self.question_var.get() not in displays:
                self.question_var.set(displays[0])
            if self.codebook_question_var.get() not in displays:
                self.codebook_question_var.set(displays[0])
        else:
            self.question_var.set("")
            self.codebook_question_var.set("")
        self.refresh_responses()
        self.refresh_codebook()
        self.refresh_review()

    def _active_question(self) -> core.QuestionInfo | None:
        return self.question_by_display.get(self.question_var.get())

    def _active_codebook_question(self) -> core.QuestionInfo | None:
        return self.codebook_question_by_display.get(self.codebook_question_var.get())

    def toggle_prior_waves(self) -> None:
        """Prior waves are read-only; unlocking for a correction asks for a reason that is audited."""
        if self.session is None:
            return
        if self.session.prior_waves_unlocked:
            self.session.lock_prior_waves()
            self.status_var.set("Prior waves locked. Only the latest timeseries can be edited.")
        else:
            if self.session.max_timeseries() is None:
                messagebox.showinfo("Prior waves", "This datafile has no Timeseries column; every record is editable.")
                return
            reason = simpledialog.askstring(
                "Unlock prior waves",
                "Prior-wave codes are locked. Reason for this correction (saved in the audit log):",
                parent=self.root,
            )
            if not reason or not reason.strip():
                return
            self.session.unlock_prior_waves(reason)
            self.status_var.set("Prior waves unlocked for this session. All waves are listed.")
        self._update_wave_lock_button()
        self.refresh_responses()

    def _update_wave_lock_button(self) -> None:
        unlocked = self.session is not None and self.session.prior_waves_unlocked
        self.wave_lock_button.configure(text="Lock Prior Waves" if unlocked else "Unlock Prior Waves...")

    def refresh_responses(self, *, preserve_response_id: int | None = None) -> None:
        if self.response_tree is None:
            return
        for item in self.response_tree.get_children():
            self.response_tree.delete(item)
        question = self._active_question()
        if self.session is None or question is None:
            self.responses = []
            self.response_progress_var.set("No responses")
            self.clear_response_editor()
            return
        # Locked (default): list the latest wave only. Unlocked: list every wave for corrections.
        max_timeseries = None if self.session.prior_waves_unlocked else self.session.max_timeseries()
        self.refresh_response_code_filters(question, timeseries=max_timeseries)
        raw_code_filter = self.response_code_filter_var.get()
        code_filter = "" if raw_code_filter == ALL_CODE_FILTER else raw_code_filter
        self.responses = self.session.list_responses(
            question.id,
            status=self.response_filter_var.get(),
            search=self.response_search_var.get(),
            code_filter=code_filter,
            code_scope=self.response_code_scope_var.get(),
            timeseries=max_timeseries,
            import_scope=import_scope_key(self.response_import_scope_var.get()),
        )
        for response in self.responses:
            split_check = response.flagged and response.review_status == core.SPLIT_CHECK
            status = ("Split check" if split_check else "Flagged") if response.flagged else (
                "Coded" if response.override_active else "Pending")
            self.response_tree.insert(
                "",
                tk.END,
                iid=str(response.id),
                tags=("split_check",) if split_check else (),
                values=(
                    response.record_key,
                    response.import_status,
                    status,
                    ",".join(response.original_codes),
                    ",".join(response.final_codes),
                    response.verbatim,
                ),
            )
        import_scope = import_scope_key(self.response_import_scope_var.get())
        scoped_responses = self.session.list_responses(
            question.id,
            timeseries=max_timeseries,
            import_scope=import_scope,
        )
        if scoped_responses:
            coded = sum(response.override_active for response in scoped_responses)
            flagged = sum(response.flagged for response in scoped_responses)
            if max_timeseries is not None:
                prefix = f"Timeseries {max_timeseries} (latest) | "
            elif self.session.prior_waves_unlocked:
                prefix = "All waves (prior waves unlocked) | "
            else:
                prefix = ""
            if import_scope != "all":
                prefix += f"{self.response_import_scope_var.get()} | "
            self.response_progress_var.set(
                f"{prefix}{coded}/{len(scoped_responses)} reviewed | {flagged} flagged"
            )
        else:
            self.response_progress_var.set("No responses")
        target = preserve_response_id or self.selected_response_id
        if target is not None and str(target) in self.response_tree.get_children():
            self.response_tree.selection_set(str(target))
            self.response_tree.focus(str(target))
            self.response_tree.see(str(target))
            self.response_selected()
        elif self.response_tree.get_children():
            first = self.response_tree.get_children()[0]
            self.response_tree.selection_set(first)
            self.response_tree.focus(first)
            self.response_selected()
        else:
            self.clear_response_editor()
        self.refresh_code_choices()

    def refresh_response_code_filters(
        self,
        question: core.QuestionInfo,
        *,
        timeseries: int | None = None,
    ) -> None:
        if self.session is None or self.response_code_filter_combo is None:
            return
        values = [
            ALL_CODE_FILTER,
            BLANK_CODE_FILTER,
            *self.session.available_response_codes(question.id, timeseries=timeseries),
        ]
        self.response_code_filter_combo["values"] = values
        if self.response_code_filter_var.get() not in values:
            self.response_code_filter_var.set(ALL_CODE_FILTER)

    def response_selected(self) -> None:
        if self.response_tree is None or self.session is None:
            return
        selection = self.response_tree.selection()
        if not selection:
            return
        response_id = int(selection[0])
        response = self.session.response(response_id)
        self.selected_response_id = response_id
        self.working_codes = list(response.final_codes)
        timeseries = f" | Timeseries {response.timeseries}" if response.timeseries is not None else ""
        self.selected_record_var.set(
            f"Record {response.record_key} | source row {response.row_number}{timeseries}"
        )
        self.original_codes_var.set(
            "Original codes: " + (", ".join(response.original_codes) if response.original_codes else "(none)")
        )
        self._set_text(self.verbatim_text, response.verbatim, readonly=True)
        self.flagged_var.set(response.flagged)
        self._set_text(self.notes_text, response.note)
        self.refresh_assignment_list()

    def clear_response_editor(self) -> None:
        self.selected_response_id = None
        self.working_codes = []
        self.selected_record_var.set("No response selected")
        self.original_codes_var.set("Original codes: (none)")
        self.flagged_var.set(False)
        self._set_text(self.verbatim_text, "", readonly=True)
        self._set_text(self.notes_text, "")
        self.refresh_assignment_list()

    def _set_text(self, widget: tk.Text | None, value: str, *, readonly: bool = False) -> None:
        if widget is None:
            return
        widget.configure(state=tk.NORMAL)
        widget.delete("1.0", tk.END)
        widget.insert("1.0", value)
        if readonly:
            widget.configure(state=tk.DISABLED)

    def _notes_value(self) -> str:
        return core.clean_text(self.notes_text.get("1.0", tk.END)) if self.notes_text is not None else ""

    def refresh_assignment_list(self) -> None:
        if self.assignment_list is None:
            return
        self.assignment_list.delete(0, tk.END)
        question = self._active_question()
        labels: dict[str, str] = {}
        if self.session is not None and question is not None:
            labels = {item.code: item.label for item in self.session.list_codes(question.id, include_inactive=True)}
        for code in self.working_codes:
            label = labels.get(code, "")
            self.assignment_list.insert(tk.END, f"{code} | {label}" if label else code)

    def refresh_code_choices(self) -> None:
        question = self._active_question()
        if self.session is None or question is None or self.code_choice_combo is None:
            return
        choices = [format_code_choice(item) for item in self.session.list_codes(question.id)]
        self.code_choice_combo["values"] = choices
        if choices and not self.code_choice_var.get():
            self.code_choice_var.set(choices[0])

    def add_assignment_code(self) -> None:
        question = self._active_question()
        raw = self.code_choice_var.get().strip()
        if question is None or not raw:
            return
        try:
            code = core.validate_code(parse_code_choice(raw))
        except Exception as exc:
            messagebox.showerror("Invalid code", str(exc))
            return
        if code in self.working_codes:
            self.status_var.set(f"Code {code} is already assigned.")
            return
        if len(self.working_codes) >= len(question.companion_columns):
            messagebox.showerror(
                "No available slot",
                f"{question.name} has {len(question.companion_columns)} companion code slots.",
            )
            return
        self.working_codes.append(code)
        self.refresh_assignment_list()

    def remove_assignment_code(self) -> None:
        if self.assignment_list is None:
            return
        selection = self.assignment_list.curselection()
        if not selection:
            return
        del self.working_codes[int(selection[0])]
        self.refresh_assignment_list()

    def create_code_from_coding(self) -> None:
        question = self._active_question()
        if self.session is None or question is None:
            return
        suggested = self.session.next_user_code(question.id)
        raw_code = simpledialog.askstring("New user code", "Code:", initialvalue=suggested, parent=self.root)
        if raw_code is None:
            return
        label = simpledialog.askstring("New user code", "Category label:", parent=self.root)
        if label is None or not core.clean_text(label):
            return
        try:
            item = self.session.upsert_code(question.id, raw_code, label=label, source="user")
        except Exception as exc:
            messagebox.showerror("New code failed", str(exc))
            return
        self.refresh_code_choices()
        self.refresh_codebook()
        self.code_choice_var.set(format_code_choice(item))
        self.add_assignment_code()
        self.notify_shared_category_label(question, item)

    def save_assignment(self) -> None:
        """Save this record's codes, flag and note, then move to the next Pending record:
        the next one below it in the list, else the first one above; with none in the
        current filters, the Pending filter's first record; with none left, stay here."""
        if self.session is None or self.selected_response_id is None:
            return
        response_id = self.selected_response_id
        order_before = [item.id for item in self.responses]
        try:
            response = self.session.set_assignment(
                response_id,
                self.working_codes,
                flagged=self.flagged_var.get(),
                note=self._notes_value(),
            )
        except Exception as exc:
            messagebox.showerror("Save failed", str(exc))
            return
        self.status_var.set(
            f"Saved {response.record_key}: {', '.join(response.final_codes) if response.final_codes else '(no codes)'}."
        )
        self.refresh_review()
        self.refresh_responses(preserve_response_id=response_id)
        next_id = next_pending_id(order_before, self.responses, response_id)
        if next_id is None and self.response_filter_var.get() != "Pending":
            # None in the current filters: look among all pending records of this question.
            self.response_filter_var.set("Pending")
            self.refresh_responses(preserve_response_id=response_id)
            next_id = next_pending_id(order_before, self.responses, response_id)
        if next_id is not None:
            self.refresh_responses(preserve_response_id=next_id)
        else:
            self.status_var.set(self.status_var.get() + " No pending records left in this question.")

    def reset_assignment(self) -> None:
        if self.session is None or self.selected_response_id is None:
            return
        response = self.session.response(self.selected_response_id)
        if not messagebox.askyesno(
            "Restore original codes",
            f"Remove the record-level override for {response.record_key} and restore its imported codes?",
        ):
            return
        response = self.session.reset_assignment(response.id)
        self.working_codes = list(response.final_codes)
        self.refresh_responses(preserve_response_id=response.id)
        self.refresh_review()
        self.status_var.set(f"Restored original codes for {response.record_key}.")

    def cleanup_other_code(self) -> None:
        """Codebook tab: remove a code from this question's records wherever another
        final code exists (it starts from the code selected in the codebook)."""
        question = self._active_codebook_question()
        if self.session is None or question is None:
            return
        initial_code = self.edit_code_var.get().strip()
        raw_code = simpledialog.askstring(
            "Clean Up Others",
            "Code to remove when another final code exists:",
            initialvalue=initial_code,
            parent=self.root,
        )
        if raw_code is None:
            return
        try:
            code = core.validate_code(raw_code)
            max_timeseries = self.session.max_timeseries()
            preview = self.session.preview_redundant_code_cleanup(
                question.id,
                code,
                timeseries=max_timeseries,
            )
        except Exception as exc:
            messagebox.showerror("Clean Up Others", str(exc))
            return
        try:
            code_info = self.session.get_code(question.id, code)
            code_label = f" | {code_info.label}" if code_info.label else ""
        except ValueError:
            code_label = ""
        scope = f"Timeseries {max_timeseries}" if max_timeseries is not None else "all current responses"
        if preview.matching_response_count == 0:
            messagebox.showinfo(
                "Clean Up Others",
                f"Code {code}{code_label} does not appear in final coding for {question.name} ({scope}).",
            )
            return
        if preview.changed_response_count == 0:
            messagebox.showinfo(
                "Clean Up Others",
                f"Code {code}{code_label} appears on {preview.matching_response_count} record(s), "
                "but it is always the only final code. No records need cleanup.",
            )
            return
        if not messagebox.askyesno(
            "Clean Up Others",
            f"Remove code {code}{code_label} from {preview.changed_response_count} record(s) in "
            f"{question.name} ({scope}) where another final code exists?\n\n"
            f"{preview.retained_only_code_count} record(s) coded only with {code} will remain unchanged.",
        ):
            return
        try:
            summary = self.session.cleanup_redundant_code(
                question.id,
                code,
                timeseries=max_timeseries,
            )
        except Exception as exc:
            messagebox.showerror("Clean Up Others failed", str(exc))
            return
        self.refresh_responses()
        self.refresh_codebook()
        self.refresh_review()
        self.status_var.set(
            f"Removed code {code} from {summary.changed_response_count} {question.name} record(s); "
            f"left {summary.retained_only_code_count} code-only record(s) unchanged."
        )
        messagebox.showinfo(
            "Clean Up Others complete",
            f"Removed code {code}{code_label} from {summary.changed_response_count} record(s).\n\n"
            f"Records coded only with {code} were not changed.",
        )

    def refresh_codebook(self) -> None:
        if self.codebook_tree is None:
            return
        for item in self.codebook_tree.get_children():
            self.codebook_tree.delete(item)
        question = self._active_codebook_question()
        if self.session is None or question is None:
            self.clear_code_editor()
            return
        search = core.clean_text(self.codebook_search_var.get()).casefold()
        for item in self.session.list_codes(question.id, include_inactive=True):
            haystack = f"{item.code} {item.label} {item.supercategory}".casefold()
            if search and search not in haystack:
                continue
            self.codebook_tree.insert(
                "",
                tk.END,
                iid=item.code,
                values=(
                    item.code,
                    item.label,
                    item.supercategory,
                    item.direction,
                    item.source,
                    "Yes" if item.active else "No",
                    "Flagged" if item.review_flag else "",
                ),
            )

    def show_code_responses(self, event=None) -> None:
        """Double-click on a codebook row: every response given that code, in full,
        with the code's key words in bold. A read-only window for review at a glance."""
        import tkinter.font as tkfont

        import oe_code_glance as glance

        if self.codebook_tree is None or self.session is None:
            return
        code = self.codebook_tree.identify_row(event.y) if event is not None else ""
        code = code or (self.codebook_tree.selection() or ("",))[0]
        question = self._active_codebook_question()
        if not code or question is None:
            return
        info = self.session.get_code(question.id, code)
        responses = self.session.list_responses(question.id, code_filter=code, code_scope="final")
        everyone = [r.verbatim for r in self.session.list_responses(question.id)]
        terms = glance.key_terms(info.label, [r.verbatim for r in responses], everyone)

        window = tk.Toplevel(self.root)
        window.title(f"{question.name} code {code}: {info.label or '(no label)'}")
        window.transient(self.root)
        window.geometry(f"{min(1000, self.root.winfo_width())}x{min(700, self.root.winfo_height())}")
        outer = ttk.Frame(window, padding=10)
        outer.pack(fill=tk.BOTH, expand=True)
        heading = f"{code}  {info.label or '(no label)'}"
        ttk.Label(outer, text=heading, font=("Segoe UI", 12, "bold")).pack(anchor="w")
        net = f"NET: {info.supercategory}   " if info.supercategory else ""
        ttk.Label(outer, text=f"{net}{len(responses)} response(s). Bold: words the code's responses share.").pack(
            anchor="w", pady=(2, 8)
        )
        body = ttk.Frame(outer)
        body.pack(fill=tk.BOTH, expand=True)
        base = tkfont.nametofont("TkTextFont").actual()
        text = tk.Text(body, wrap="word", font=(base["family"], 11), padx=8, pady=6, relief="flat")
        bar = ttk.Scrollbar(body, orient=tk.VERTICAL, command=text.yview)
        text.configure(yscrollcommand=bar.set)
        text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        bar.pack(side=tk.RIGHT, fill=tk.Y)
        text.tag_configure("bold", font=(base["family"], 11, "bold"))
        text.tag_configure("key", foreground="#6b6b6b", font=(base["family"], 9))
        labels = {c.code: c.label for c in self.session.list_codes(question.id, include_inactive=True)}
        for response in responses:
            others = [c for c in response.final_codes if c != code]
            text.insert(tk.END, response.record_key + also_text(others, labels) + "\n", "key")
            verbatim = response.verbatim
            position = 0
            for start, end in glance.bold_spans(verbatim, terms):
                text.insert(tk.END, verbatim[position:start])
                text.insert(tk.END, verbatim[start:end], "bold")
                position = end
            text.insert(tk.END, verbatim[position:] + "\n\n")
        if not responses:
            text.insert(tk.END, "No responses have this code.")
        text.configure(state="disabled")

    def codebook_selected(self) -> None:
        if self.codebook_tree is None or self.session is None:
            return
        selection = self.codebook_tree.selection()
        question = self._active_codebook_question()
        if not selection or question is None:
            return
        item = self.session.get_code(question.id, selection[0])
        self.edit_code_var.set(item.code)
        self.edit_label_var.set(item.label)
        self.edit_supercategory_var.set(item.supercategory)
        self.edit_direction_var.set(item.direction)
        self.edit_source_var.set(item.source)
        self.edit_active_var.set(item.active)
        self.edit_review_flag_var.set(item.review_flag)
        self.edit_review_note_var.set(item.review_note)

    def clear_code_editor(self) -> None:
        self.edit_code_var.set("")
        self.edit_label_var.set("")
        self.edit_supercategory_var.set("")
        self.edit_direction_var.set("o")
        self.edit_source_var.set("user")
        self.edit_active_var.set(True)
        self.edit_review_flag_var.set(False)
        self.edit_review_note_var.set("")

    def clear_blank_codes(self) -> None:
        """Drop this question's codes that have no label and no responses (97-99 stay)."""
        question = self._active_codebook_question()
        if self.session is None or question is None:
            return
        codes = self.session.blank_unused_codes(question.id)
        if not codes:
            messagebox.showinfo("Clear blank codes", f"{question.name} has no blank, unused codes.", parent=self.root)
            return
        shown = ", ".join(codes[:40]) + (f" ... ({len(codes)} in all)" if len(codes) > 40 else "")
        if not messagebox.askyesno(
            "Clear blank codes",
            f"Drop {len(codes)} code(s) from {question.name} that have no label and no responses?\n\n{shown}\n\n"
            "97-99 are kept. Other codes keep their numbers.",
            parent=self.root,
        ):
            return
        dropped = self.session.clear_blank_codes(question.id)
        self.refresh_codebook()
        self.status_var.set(f"{question.name}: dropped {len(dropped)} blank code(s)")

    def new_codebook_entry(self) -> None:
        question = self._active_codebook_question()
        if self.session is None or question is None:
            return
        self.clear_code_editor()
        self.edit_code_var.set(self.session.next_user_code(question.id))

    def save_code_metadata(self) -> None:
        question = self._active_codebook_question()
        if self.session is None or question is None:
            return
        try:
            item = self.session.upsert_code(
                question.id,
                self.edit_code_var.get(),
                label=self.edit_label_var.get(),
                supercategory=self.edit_supercategory_var.get(),
                direction=self.edit_direction_var.get(),
                source=self.edit_source_var.get() or "user",
                active=self.edit_active_var.get(),
            )
            if (item.review_flag, item.review_note) != (self.edit_review_flag_var.get(),
                                                       core.clean_text(self.edit_review_note_var.get())):
                item = self.session.set_code_review_flag(
                    question.id, item.code, self.edit_review_flag_var.get(), self.edit_review_note_var.get()
                )
        except Exception as exc:
            messagebox.showerror("Codebook save failed", str(exc))
            return
        self.refresh_codebook()
        self.refresh_code_choices()
        if self.codebook_tree is not None and item.code in self.codebook_tree.get_children():
            self.codebook_tree.selection_set(item.code)
            self.codebook_tree.see(item.code)
        self.status_var.set(f"Saved metadata for {question.name} code {item.code}.")
        self.notify_shared_category_label(question, item)

    def notify_shared_category_label(
        self,
        question: core.QuestionInfo,
        item: core.CodeInfo,
    ) -> None:
        if self.session is None or not core.clean_text(item.label):
            return
        matches = self.session.codes_sharing_label(question.id, item.label)
        if len(matches) < 2:
            return
        compatible = [
            match
            for match in matches
            if core.clean_text(match.supercategory).casefold()
            == core.clean_text(item.supercategory).casefold()
            and match.direction == item.direction
        ]
        incompatible = [match for match in matches if match not in compatible]
        all_codes = ",".join(match.code for match in matches)
        if incompatible:
            compatible_note = (
                f"Compatible codes {','.join(match.code for match in compatible)} will share one WinCross line.\n\n"
                if len(compatible) > 1
                else ""
            )
            messagebox.showwarning(
                "Shared category label",
                f'"{item.label}" is assigned to codes {all_codes}.\n\n'
                f"{compatible_note}Code(s) {','.join(match.code for match in incompatible)} have a different "
                "supercategory or direction and will remain on separate lines.",
            )
            return
        messagebox.showinfo(
            "Shared category label",
            f'"{item.label}" is assigned to codes {all_codes}.\n\n'
            f"They will export on one WinCross line as ^({all_codes}).",
        )

    def refresh_review(self) -> None:
        if self.review_tree is None:
            return
        for item in self.review_tree.get_children():
            self.review_tree.delete(item)
        if self.session is None:
            return
        summaries = self.session.review_summary()
        totals = {"total": 0, "coded": 0, "pending": 0, "flagged": 0, "blank": 0}
        for item in summaries:
            self.review_tree.insert(
                "",
                tk.END,
                iid=str(item.question_id),
                values=(item.question_name, item.total, item.coded, item.pending, item.flagged, item.blank_final),
            )
            totals["total"] += item.total
            totals["coded"] += item.coded
            totals["pending"] += item.pending
            totals["flagged"] += item.flagged
            totals["blank"] += item.blank_final
        if summaries:
            self.review_status_var.set(
                f"Responses: {totals['total']} | reviewed: {totals['coded']} | pending: {totals['pending']} | "
                f"flagged: {totals['flagged']} | blank final assignments: {totals['blank']}"
            )
        else:
            self.review_status_var.set("Import survey data to begin.")

    def _oe_folder(self, fallback: Path | None = None) -> Path:
        """The OEs folder this session's outputs go to (inside PlatformTest on a test run)."""
        if self.session is not None:
            folder = oe_output_folder(self.session.path, self.context.work_dir)
        else:
            folder = self.context.work_dir or fallback or Path.cwd()
        return launch_paths.test_folder(folder)

    def _set_default_export(self, source_path: Path) -> None:
        """The coded CSV goes to the job's Data folder as <data name>-OEcoded.csv
        (NPA3887.csv -> Data\\NPA3887-OEcoded.csv; inside PlatformTest on a test run)."""
        name = f"{source_path.stem}-OEcoded.csv"
        self.export_var.set(str(launch_paths.test_folder(self._data_folder(source_path)) / name))

    def _data_folder(self, source_path: Path) -> Path:
        """The job's Data folder: the launcher's project Data, else the nearest folder
        named Data above the survey data, else the survey data's own folder."""
        project_root = getattr(self.context, "project_root", None)
        if project_root is not None and (Path(project_root) / "Data").is_dir():
            return Path(project_root) / "Data"
        return next((p for p in source_path.parents if p.name.casefold() == "data"), source_path.parent)

    def browse_export(self) -> None:
        current = Path(self.export_var.get()) if self.export_var.get().strip() else Path.cwd() / "OEcoded.csv"
        picked = filedialog.asksaveasfilename(
            title="Export Coded CSV",
            initialdir=launch_paths.save_dir(APP, self.export_var.get()) or str(current.parent),
            initialfile=current.name,
            defaultextension=".csv",
            filetypes=[("CSV", "*.csv")],
        )
        if picked:
            launch_paths.remember_dir(APP, "output", picked)
            self.export_var.set(picked)

    def export_coded_csv(self) -> None:
        """Export: the coded CSV, the WinCross open-end table and the coding audit, all
        in the OEs folder, in one go."""
        try:
            session = self._session_required()
            summary = session.export_coded_csv(Path(self.export_var.get().strip()))
        except Exception as exc:
            messagebox.showerror("Export failed", str(exc))
            return
        survey = session.get_meta("survey_id") or self.context.survey_id or "open_end"
        details = [
            f"Coded CSV:\n{summary.output_path}",
            f"Rows: {summary.row_count}; modified records: {summary.modified_records}; "
            f"modified code cells: {summary.modified_cells}. The imported source file was not modified.",
        ]
        try:
            table = session.export_wincross_tables(
                self._oe_folder() / f"{survey}.OE-wincross.txt"
            )
            details.append(
                f"WinCross table ({table.question_count} question(s), {table.code_count} code(s)):\n{table.output_path}"
            )
            if table.unlabeled_codes:
                shown = ", ".join(table.unlabeled_codes[:20])
                if len(table.unlabeled_codes) > 20:
                    shown += f", and {len(table.unlabeled_codes) - 20} more"
                details.append(f"Warning: these used codes have no category label (marked in the table): {shown}")
        except Exception as exc:  # the coded CSV is already written
            details.append(f"WinCross table not written: {exc}")
        try:
            audit = session.export_audit_csv(self._oe_folder() / f"{survey}.OE-audit.csv")
            details.append(f"Audit:\n{audit}")
        except Exception as exc:
            details.append(f"Audit not written: {exc}")
        self.status_var.set(
            f"Exported {summary.row_count} rows, the WinCross table and the audit; changed "
            f"{summary.modified_cells} cells across {summary.modified_records} records."
        )
        messagebox.showinfo("Exported", "\n\n".join(details))

    def _default_codebook_path(self) -> tuple[Path, str]:
        """(folder, file name) for Export Codebook: the job's Data folder and
        "NPA#### Working Codelist - OG.xlsx", named by the job number alone (NPA3887ts.csv
        or NPA3887PT.csv -> NPA3887 Working Codelist - OG.xlsx)."""
        import re

        source = None
        dataset = self.session.active_dataset() if self.session is not None else None
        if dataset is not None and dataset["source_path"]:
            source = Path(str(dataset["source_path"]))
        elif self.data_var.get().strip():
            source = Path(self.data_var.get().strip())
        survey = (self.session.get_meta("survey_id") if self.session is not None else "") or \
            self.context.survey_id or ""
        number = re.search(r"NPA\s*(\d{4,})", source.stem if source is not None else "", re.IGNORECASE) \
            or re.search(r"(\d{4,})", survey)
        job = f"NPA{number.group(1)}" if number else (source.stem if source is not None else survey or "open_end")
        folder = launch_paths.test_folder(self._data_folder(source)) if source is not None else self._oe_folder()
        return folder, f"{job} Working Codelist - OG.xlsx"

    def export_codebook(self) -> None:
        if self.session is None:
            return
        base, name = self._default_codebook_path()
        picked = filedialog.asksaveasfilename(
            title="Export Codebook",
            initialdir=str(base),
            initialfile=name,
            defaultextension=".xlsx",
            filetypes=[("Excel", "*.xlsx")],
        )
        if not picked:
            return
        try:
            output = self.session.export_codebook_xlsx(Path(picked))
        except Exception as exc:
            messagebox.showerror("Codebook export failed", str(exc))
            return
        self.status_var.set(f"Exported codebook: {output}")

    def close(self) -> None:
        if self.session is not None:
            self.session.close()
            self.session = None
        self.root.destroy()


def _configure_tcl_env() -> None:
    executable_dir = Path(sys.executable).resolve().parent
    candidates = [
        (executable_dir / "tcl" / "tcl8.6", executable_dir / "tcl" / "tk8.6"),
        (executable_dir / "_tcl_data", executable_dir / "_tk_data"),
    ]
    for tcl_dir, tk_dir in candidates:
        if tcl_dir.exists() and tk_dir.exists():
            os.environ.setdefault("TCL_LIBRARY", str(tcl_dir))
            os.environ.setdefault("TK_LIBRARY", str(tk_dir))
            break


def main(argv: list[str] | None = None) -> None:
    context = parse_launch_context(argv)
    _configure_tcl_env()
    root = tk.Tk()
    RecordCoderApp(root, context)
    root.mainloop()


if __name__ == "__main__":
    main()
