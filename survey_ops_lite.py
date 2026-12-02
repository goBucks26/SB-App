#!/usr/bin/env python3
"""Lightweight survey launcher for the SurveyPlatform specialist tools."""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from survey_launcher_core import (
    APP_ROOT,
    SETTINGS_PATH,
    active_tools,
    ensure_relative_directory,
    ProjectContext,
    ToolSpec,
    inspect_project_startup,
    load_launcher_settings,
    normalize_survey_id,
    build_job_text,
    finish_build_job,
    plan_build_job,
    check_static_tables,
    plan_table_gen,
    plan_trend_tables,
    record_tool_launch,
    remember_project,
    resolve_tool_entry,
    TOOL_BY_KEY,
    run_daily_quota_check,
    run_prelim_qc,
    run_project_startup,
    run_table_gen,
    run_trend_tables,
    save_launcher_settings,
    trend_table_choices,
    stale_packaged_apps,
    launch_tool,
    test_output_dir,
)

from project_status import (
    STATE_LABELS,
    StatusItem,
    current_qc_folder,
    next_step,
    project_status,
    wincross_job_action,
)

sys.path.insert(0, str(APP_ROOT / "pipelines" / "common"))
import brand  # noqa: E402  (Normington Petts colours and logo header)

@dataclass(frozen=True)
class Step:
    """A row of the launcher's step list. Its status is project_status's item with
    the same key (none for a tool-only step); tool_key is the TOOLS entry it runs
    ("" for Data, which opens Data intake, and for check-only steps)."""

    key: str
    label: str
    tool_key: str = ""


# The job in order, by phase. Data covers the Day N partials too: adding a data
# zip makes that day's partial document.
JOB_PHASES: tuple[tuple[str, tuple[Step, ...]], ...] = (
    ("Setup", (
        Step("questionnaire", "Project Startup", "project_startup"),
        Step("table_gen", "Table Gen", "wincross"),
        # The Table Merger's trend merge: maps this wave's questions (Table Gen's JSON)
        # onto the earlier waves'. The WinCross job is built from that mapping.
        Step("merge", "Trend mapping", "table_merger"),
        # Build Job, or Update Trends once built (WINCROSS_JOB_TOOLS).
        Step("wincross_job", "WinCross job", "wincross_job"),
    )),
    ("Fielding", (
        Step("data", "Data"),
        Step("quota_checker", "Quota check", "quota_checker"),
        Step("open_ends", "Open ends", "open_end_coder"),
        Step("qc", "Preliminary QC", "prelim_qc"),
    )),
    ("Delivery", (
        Step("weighting", "Weighting", "weighting"),
        Step("auto_results", "Auto Results", "auto_results"),
        Step("deliverables", "Final deliverables"),
    )),
)
# The WinCross job step's button: wincross_job_action -> the tool it runs.
WINCROSS_JOB_TOOLS = {"build_job": "wincross_job", "trend_tables": "trend_table_updater"}
# Tools that are not job steps, under "More tools" (TOMAS only while turned on).
MORE_TOOLS = ("dashboard", "tomas")
PHASE_PREFIX = "phase:"

ACTION_BUTTON_LABELS = {
    "project_startup": "Run Startup",
    "prelim_qc": "Run QC",
    "table_gen": "Run Table Gen",
    "trend_tables": "Update Trends",
    "build_job": "Build Job",
}


class BackgroundJob:
    """Launcher work on a worker thread, watched like an app's process: poll() is
    None while it runs, then 0 (finished) or 1 (raised). quiet: the header's
    runner shows it, but no "closed" line is logged."""

    quiet = True

    def __init__(self, work) -> None:
        self.result = None
        self.error: BaseException | None = None
        self.thread = threading.Thread(target=self._run, args=(work,), daemon=True)
        self.thread.start()

    def _run(self, work) -> None:
        try:
            self.result = work()
        except BaseException as exc:  # reported on the launcher's thread
            self.error = exc

    def poll(self) -> int | None:
        if self.thread.is_alive():
            return None
        return 1 if self.error is not None else 0


def open_path(path: Path) -> None:
    if not path.exists():
        raise FileNotFoundError(path)
    if sys.platform.startswith("win"):
        os.startfile(str(path))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


GEOMETRY_RE = re.compile(r"^(?P<w>\d+)x(?P<h>\d+)(?P<xsign>[+-])(?P<x>\d+)(?P<ysign>[+-])(?P<y>\d+)$")


def safe_window_geometry(root: tk.Tk, geometry: object, default: str = "1000x900") -> str:
    text = str(geometry or "").strip()
    match = GEOMETRY_RE.match(text)
    if not match:
        return default
    width = int(match.group("w"))
    height = int(match.group("h"))
    x = int(match.group("x")) * (-1 if match.group("xsign") == "-" else 1)
    y = int(match.group("y")) * (-1 if match.group("ysign") == "-" else 1)
    root.update_idletasks()
    screen_width = max(root.winfo_screenwidth(), 1)
    screen_height = max(root.winfo_screenheight(), 1)
    if x + width >= 80 and y + height >= 80 and x <= screen_width - 80 and y <= screen_height - 80:
        return text
    width = min(max(width, 780), max(screen_width - 80, 780))
    height = min(max(height, 520), max(screen_height - 80, 520))
    return f"{width}x{height}+{max((screen_width - width) // 2, 0)}+{max((screen_height - height) // 2, 0)}"


class SurveyLauncherApp:
    def __init__(
        self,
        root: tk.Tk,
        *,
        app_root: Path = APP_ROOT,
        settings_path: Path = SETTINGS_PATH,
        initial_survey_id: str = "",
        initial_project_root: str = "",
    ) -> None:
        self.root = root
        self.app_root = app_root
        self.settings_path = settings_path
        self.settings = load_launcher_settings(settings_path)
        self.context: ProjectContext | None = None
        self.recent_lookup: dict[str, dict[str, str]] = {}

        survey_id = initial_survey_id or str(self.settings.get("last_survey_id", ""))
        project_root = initial_project_root or str(self.settings.get("last_project_root", ""))
        self.survey_id_var = tk.StringVar(value=survey_id)
        self.project_root_var = tk.StringVar(value=project_root)
        self.recent_var = tk.StringVar(value="")
        self.status_var = tk.StringVar(value="Select a survey and project folder.")
        self.next_step_var = tk.StringVar(value="Select a project to see its status.")
        self.status_items: dict[str, StatusItem] = {}
        self.steps: dict[str, Step] = {}
        self.job_action = "build_job"  # what the WinCross job step's button does
        self.qc_view_folder: Path | None = None  # a current QC's folder: the QC button views it
        # Phases folded in the step list: kept through refreshes and remembered between sessions.
        self.collapsed_phases: set[str] = {str(p) for p in self.settings.get("collapsed_phases", []) or []}
        self.tools: tuple[ToolSpec, ...] = ()
        self.test_run_var = tk.BooleanVar(value=bool(self.settings.get("test_run", False)))
        self.test_run_note_var = tk.StringVar(value="")
        self.clear_oe_codes_var = tk.BooleanVar(value=bool(self.settings.get("clear_oe_codes", False)))
        self.running_tools: list[tuple[str, Any]] = []  # (label, process) opened from here and still open
        self._watch_job: str | None = None

        self._build_ui()
        self._refresh_recent_projects()
        self._refresh_steps()
        self._update_test_run_note()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        stale = stale_packaged_apps(self.app_root)
        if stale:
            self.log(
                f"Out of date: {', '.join(stale)} (the app is older than its source). "
                "Run rebuild_apps.bat in the SurveyPlatform folder to update."
            )

    def _build_ui(self) -> None:
        self.root.title("Survey Launcher")
        self.root.geometry(safe_window_geometry(self.root, self.settings.get("window_geometry")))
        self.root.minsize(780, 760)
        brand.apply_theme(self.root)
        brand.set_app_icon(self.root, "launcher")
        header = brand.add_header(self.root, "Survey Launcher", "Pick a survey, then run each step of the job from here")
        self.runner = brand.Runner(header)  # runs while an app opened from here is still open

        shell = ttk.Frame(self.root, padding=12)
        shell.pack(fill=tk.BOTH, expand=True)

        project = ttk.LabelFrame(shell, text="Survey", padding=10)
        project.pack(fill=tk.X)
        ttk.Label(project, text="Recent").grid(row=0, column=0, sticky="w", pady=(0, 6))
        self.recent_combo = ttk.Combobox(project, textvariable=self.recent_var, state="readonly")
        self.recent_combo.grid(row=0, column=1, columnspan=3, sticky="ew", pady=(0, 6))
        self.recent_combo.bind("<<ComboboxSelected>>", self._select_recent)

        ttk.Label(project, text="Survey ID").grid(row=1, column=0, sticky="w", padx=(0, 8), pady=4)
        ttk.Entry(project, textvariable=self.survey_id_var, width=18).grid(row=1, column=1, sticky="w", pady=4)

        ttk.Label(project, text="Project root").grid(row=2, column=0, sticky="w", padx=(0, 8), pady=4)
        ttk.Entry(project, textvariable=self.project_root_var).grid(row=2, column=1, columnspan=2, sticky="ew", pady=4)
        ttk.Button(project, text="Browse", command=self.browse_project_root).grid(row=2, column=3, padx=(8, 0), pady=4)

        ttk.Button(project, text="Use Project", command=self.use_project).grid(row=1, column=2, sticky="e", padx=(8, 0), pady=4)
        ttk.Button(project, text="Open Project", command=self.open_project).grid(row=1, column=3, sticky="e", padx=(8, 0), pady=4)
        ttk.Checkbutton(
            project, text="Test run", variable=self.test_run_var, command=self._test_run_changed,
        ).grid(row=3, column=0, sticky="w", pady=(4, 0))
        self.test_run_label = tk.Label(project, textvariable=self.test_run_note_var, anchor="w")
        self.test_run_label.grid(row=3, column=1, columnspan=3, sticky="ew", pady=(4, 0))
        ttk.Checkbutton(
            project, text="Clear input OE codes", variable=self.clear_oe_codes_var, command=self._clear_oe_codes_changed,
        ).grid(row=4, column=0, sticky="w", pady=(2, 0))
        tk.Label(project, text="On: Add Data blanks the open-end code columns (c##_1-3) in the day's data CSV",
                 anchor="w", fg="#555555").grid(row=4, column=1, columnspan=3, sticky="ew", pady=(2, 0))
        project.columnconfigure(2, weight=1)

        # One list of the job's steps, by phase: each row shows where the step
        # stands (read from the project's files) and runs its tool.
        steps_frame = ttk.LabelFrame(shell, text="Job steps", padding=8)
        steps_frame.pack(fill=tk.BOTH, expand=True, pady=(10, 0))
        steps_bar = ttk.Frame(steps_frame)
        steps_bar.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(steps_bar, textvariable=self.next_step_var, font=("Segoe UI", 9, "bold")).pack(side=tk.LEFT)
        ttk.Button(steps_bar, text="Refresh Status", command=self._refresh_steps).pack(side=tk.RIGHT)
        tree_row = ttk.Frame(steps_frame)
        tree_row.pack(fill=tk.BOTH, expand=True)
        self.step_tree = ttk.Treeview(
            tree_row,
            columns=("state", "detail"),
            show="tree headings",
            selectmode="browse",
            height=16,
        )
        self.step_tree.heading("#0", text="Step")
        self.step_tree.heading("state", text="Status")
        self.step_tree.heading("detail", text="Details (double-click to run the step)")
        self.step_tree.column("#0", width=190, minwidth=160, stretch=False)
        self.step_tree.column("state", width=70, minwidth=60, stretch=False)
        self.step_tree.column("detail", width=560, minwidth=260, stretch=True)
        self.step_tree.tag_configure("attention", foreground="#b45309")
        self.step_tree.tag_configure("todo", foreground="#1d4ed8")
        self.step_tree.tag_configure("done", foreground="#15803d")
        self.step_tree.tag_configure("info", foreground="#6b7280")
        self.step_tree.tag_configure("phase", foreground=brand.INK, font=(brand.FONT, 9, "bold"))
        self.step_tree.tag_configure("next", font=(brand.FONT, 9, "bold"))
        self.step_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar = ttk.Scrollbar(tree_row, orient=tk.VERTICAL, command=self.step_tree.yview)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.step_tree.configure(yscrollcommand=scrollbar.set)
        self.step_tree.bind("<<TreeviewSelect>>", self._step_selected)
        self.step_tree.bind("<Double-1>", self._step_double_clicked)

        selected = ttk.Frame(shell)
        selected.pack(side=tk.BOTTOM, fill=tk.X, pady=(8, 0), before=steps_frame)
        more_button = ttk.Menubutton(selected, text="More tools ▾")
        self.more_menu = tk.Menu(more_button, tearoff=False)
        more_button.configure(menu=self.more_menu)
        more_button.pack(side=tk.LEFT)
        ttk.Button(selected, text="Open Folder", command=self.open_step_folder).pack(side=tk.RIGHT)
        self.launch_button = ttk.Button(selected, text="Open Tool", command=self.run_selected_step,
                                        style="Accent.TButton")
        self.launch_button.pack(side=tk.RIGHT, padx=(0, 8))

        log_frame = ttk.LabelFrame(shell, text="Activity", padding=6)
        log_frame.pack(side=tk.BOTTOM, fill=tk.BOTH, expand=False, pady=(10, 0), before=selected)
        self.log_text = tk.Text(log_frame, height=4, wrap=tk.WORD, state=tk.DISABLED)
        self.log_text.pack(fill=tk.BOTH, expand=True)

        # The bottom rows are packed ahead of the step list, so the list is what shrinks on a small screen.
        ttk.Label(shell, textvariable=self.status_var, anchor="w").pack(side=tk.BOTTOM, fill=tk.X, pady=(8, 0), before=log_frame)

    def _test_run_changed(self) -> None:
        self.settings["test_run"] = bool(self.test_run_var.get())
        save_launcher_settings(self.settings, self.settings_path)
        self._update_test_run_note()
        self._refresh_steps()  # e.g. the QC step runs (not views) during a test run
        self.log("Test run on: app outputs go to the project's test folder." if self.test_run_var.get()
                 else "Test run off: apps use their usual output folders.")

    def _clear_oe_codes_changed(self) -> None:
        self.settings["clear_oe_codes"] = bool(self.clear_oe_codes_var.get())
        save_launcher_settings(self.settings, self.settings_path)
        self.log("Clear input OE codes on: Add Data blanks the open-end code columns in the day's data."
                 if self.clear_oe_codes_var.get() else "Clear input OE codes off: the day's data keeps its codes.")

    def _update_test_run_note(self) -> None:
        """Explain where outputs go; the line turns amber while test runs are on."""
        if not self.test_run_var.get():
            self.test_run_note_var.set("Off: apps save to their usual folders.")
            self.test_run_label.configure(bg=self.root.cget("bg"), fg="#555555")
            self.root.title("Survey Launcher")
            return
        if self.context is not None:
            target = test_output_dir(self.context, create=False)
            self.test_run_note_var.set(
                f"Outputs go to {self.context.relative_display(target)}, in the usual subfolders (created when needed)"
            )
        else:
            self.test_run_note_var.set(r"Outputs go to the project's PlatformTest folder once a project is selected")
        self.test_run_label.configure(bg="#fef3c7", fg="#92400e")
        self.root.title("Survey Launcher - TEST RUN")

    def log(self, message: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.insert(tk.END, f"[{stamp}] {message}\n")
        self.log_text.see(tk.END)
        self.log_text.configure(state=tk.DISABLED)

    def _context_from_fields(self) -> ProjectContext:
        return ProjectContext.from_values(self.survey_id_var.get(), self.project_root_var.get())

    def _activate_context(self, *, confirm_warning: bool) -> ProjectContext | None:
        try:
            context = self._context_from_fields()
        except Exception as exc:
            messagebox.showerror("Survey Launcher", str(exc))
            return None

        warnings = context.warnings()
        if warnings and confirm_warning:
            proceed = messagebox.askyesno(
                "Confirm Survey",
                "\n\n".join(warnings) + "\n\nContinue with this project?",
            )
            if not proceed:
                return None

        self.context = context
        self.survey_id_var.set(context.survey_id)
        self.project_root_var.set(str(context.project_root))
        self.settings = remember_project(context, settings_path=self.settings_path)
        self._refresh_recent_projects()
        self._refresh_steps()
        self.status_var.set(f"Using {context.survey_id}: {context.project_root}")
        self._update_test_run_note()
        return context

    def use_project(self) -> None:
        context = self._activate_context(confirm_warning=True)
        if context is not None:
            self.log(f"Selected {context.survey_id}: {context.project_root}")

    def browse_project_root(self) -> None:
        initial = self.project_root_var.get().strip() or str(Path.home())
        chosen = filedialog.askdirectory(title="Select survey project folder", initialdir=initial)
        if chosen:
            self.project_root_var.set(chosen)
            match = normalize_survey_id_from_path(Path(chosen))
            if match and not self.survey_id_var.get().strip():
                self.survey_id_var.set(match)

    def _refresh_recent_projects(self) -> None:
        self.recent_lookup.clear()
        labels: list[str] = []
        recent = self.settings.get("recent_projects", [])
        if isinstance(recent, list):
            for item in recent:
                if not isinstance(item, dict):
                    continue
                survey_id = str(item.get("survey_id", "")).strip()
                root = str(item.get("project_root", "")).strip()
                if not survey_id or not root:
                    continue
                label = f"{survey_id} | {root}"
                labels.append(label)
                self.recent_lookup[label] = {"survey_id": survey_id, "project_root": root}
        self.recent_combo.configure(values=labels)

    def _select_recent(self, _event: tk.Event[Any] | None = None) -> None:
        selected = self.recent_lookup.get(self.recent_var.get())
        if not selected:
            return
        self.survey_id_var.set(selected["survey_id"])
        self.project_root_var.set(selected["project_root"])
        self._activate_context(confirm_warning=False)

    def _tool_note(self, tool: ToolSpec) -> str:
        """Details for a step with no status check: where its app opens, or why it can't."""
        if self.context is None:
            return "Select a project"
        if not tool.internal_action:
            try:
                resolve_tool_entry(tool, self.app_root)
            except (FileNotFoundError, ValueError):
                return "App unavailable"
        existing = self.context.existing_work_dir(tool)
        if existing is not None:
            return f"Opens in {self.context.relative_display(existing)}"
        if tool.create_on_launch:
            return f"Opens in {tool.folder_label} (created when opened)"
        return "Run Project Startup first"

    def _refresh_steps(self) -> None:
        """Re-read the project's files into the step list; nothing here is ticked by hand."""
        selected = self.selected_step_key()
        self.tools = active_tools(self.app_root)
        tools = {tool.key: tool for tool in self.tools}
        items = project_status(self.context) if self.context is not None else []
        try:
            self.job_action = wincross_job_action(self.context) if self.context is not None else "build_job"
        except Exception:
            self.job_action = "build_job"
        # A current QC (nothing it checked has changed since) is viewed, not run again.
        # A test run always runs: its QC goes to PlatformTest.
        try:
            self.qc_view_folder = (current_qc_folder(self.context)
                                   if self.context is not None and not self.test_run_var.get() else None)
        except Exception:
            self.qc_view_folder = None
        self.status_items = {item.key: item for item in items}
        upcoming = next_step(items) if items else None
        tree = self.step_tree
        self.collapsed_phases = self._collapsed_phases()  # as the user left them, before the rebuild
        tree.delete(*tree.get_children())
        self.steps = {}
        for phase, steps in JOB_PHASES:
            parent = tree.insert("", tk.END, iid=PHASE_PREFIX + phase, text=phase,
                                 open=phase not in self.collapsed_phases, tags=("phase",))
            for step in steps:
                if step.tool_key and step.tool_key not in tools:
                    continue  # an optional tool that is turned off
                item = self.status_items.get(step.key)
                if item is not None:
                    values, tags = (STATE_LABELS[item.state], item.summary), (item.state,)
                elif step.tool_key and self.context is not None:
                    values, tags = ("", self._tool_note(tools[step.tool_key])), ("info",)
                else:
                    values, tags = ("", "Select a project"), ("info",)
                if upcoming is not None and upcoming.key == step.key:
                    tags += ("next",)
                self.steps[step.key] = step
                tree.insert(parent, tk.END, iid=step.key, text=step.label, values=values, tags=tags)
        if self.context is None:
            self.next_step_var.set("Select a project to see where it stands.")
        elif upcoming is not None:
            label = self.steps[upcoming.key].label if upcoming.key in self.steps else upcoming.label
            self.next_step_var.set(f"Next: {label} - {upcoming.summary}")
        else:
            self.next_step_var.set("Next: nothing outstanding")
        target = selected if selected in self.steps else (
            upcoming.key if upcoming is not None and upcoming.key in self.steps else next(iter(self.steps), "")
        )
        if target:
            tree.selection_set(target)
            tree.focus(target)
            if tree.item(tree.parent(target), "open"):
                tree.see(target)  # see() would open a collapsed phase
        self._step_selected()
        self.more_menu.delete(0, tk.END)
        for key in MORE_TOOLS:
            if key in tools:
                self.more_menu.add_command(label=tools[key].label, command=lambda tool=tools[key]: self.open_tool(tool))

    def selected_step_key(self) -> str:
        selected = self.step_tree.selection() if hasattr(self, "step_tree") else ()
        key = str(selected[0]) if selected else ""
        return "" if key.startswith(PHASE_PREFIX) else key

    def selected_step(self) -> Step | None:
        return self.steps.get(self.selected_step_key())

    def _step_tool(self, step: Step | None) -> ToolSpec | None:
        if step is None or not step.tool_key:
            return None
        key = step.tool_key
        if step.key == "wincross_job":  # Build Job, or Update Trends once the job is built
            key = WINCROSS_JOB_TOOLS.get(self.job_action, key)
        return next((tool for tool in self.tools if tool.key == key), None)

    def _step_selected(self, _event: tk.Event[Any] | None = None) -> None:
        step = self.selected_step()
        tool = self._step_tool(step)
        if step is None:
            label = "Run Step"
        elif step.key == "data":
            label = "Add Data"
        elif step.key == "qc" and self.qc_view_folder is not None:
            label = "View QC"
        elif tool is not None:
            label = ACTION_BUTTON_LABELS.get(tool.internal_action, "Open Tool")
        else:
            label = "Open"
        self.launch_button.configure(text=label, state=tk.NORMAL if step is not None else tk.DISABLED)

    def _step_double_clicked(self, event: tk.Event[Any]) -> str | None:
        row = self.step_tree.identify_row(event.y)
        if not row or row.startswith(PHASE_PREFIX):
            return None  # a phase heading folds and unfolds as usual
        self.run_selected_step()
        return "break"

    def run_selected_step(self) -> None:
        """The step's action: Data adds the day's files, a step with a tool runs or
        opens it, and a check-only step (WinCross job, final deliverables) opens its file."""
        step = self.selected_step()
        if step is None:
            messagebox.showerror("Survey Launcher", "Select a step first.")
            return
        if step.key == "data":
            self.open_data_intake()
            return
        if step.key == "qc" and self.qc_view_folder is not None:
            context = self._require_context()
            if context is not None:
                self.show_qc_results(context, self.qc_view_folder)
            return
        tool = self._step_tool(step)
        if tool is not None:
            self.open_tool(tool)
            return
        if self._require_context() is None:
            return
        item = self.status_items.get(step.key)
        if item is None or item.path is None:
            messagebox.showinfo("Survey Launcher", f"{step.label}: nothing to open yet.")
            return
        try:
            open_path(item.path)
            self.log(f"Opened {item.path}")
        except Exception as exc:
            messagebox.showerror("Survey Launcher", str(exc))

    def open_data_intake(self) -> None:
        """Data step: drop the field report (to Reports) and the data zip (to Data)."""
        from data_intake import DataIntakeDialog

        context = self._require_context()
        if context is None:
            return
        dialog = DataIntakeDialog(self.root, context, log=self.log,
                                  clear_oe_codes=bool(self.clear_oe_codes_var.get()))
        self.root.wait_window(dialog)
        self._refresh_steps()
        if dialog.new_data is not None:
            self.run_daily_checks(context)

    def run_daily_checks(self, context: ProjectContext) -> None:
        """After a day's data: Preliminary QC every time, and the quota check once its
        columns are confirmed (a Run Check in the Quota Checker). One popup sums up both."""
        self.status_var.set("Running the daily checks (Preliminary QC, quota check)...")
        self.root.config(cursor="watch")
        self.root.update_idletasks()
        lines: list[str] = []
        buttons = []
        try:
            try:
                report_path, counts, _inputs = run_prelim_qc(
                    context, app_root=self.app_root, test_run=bool(self.test_run_var.get()))
            except Exception as exc:
                lines.append(f"Preliminary QC failed: {exc}")
            else:
                found = sum(counts.values())
                qc_line = (f"Preliminary QC: {counts.get('Critical', 0)} critical, {counts.get('Major', 0)} major, "
                           f"{counts.get('Minor', 0)} minor" if found else "Preliminary QC: no issues")
                lines.append(qc_line)
                self.log(f"{qc_line}. Report: {report_path}")
                if found:
                    buttons.append(("View QC", lambda: self.show_qc_results(context, report_path.parent)))
            quota = run_daily_quota_check(context, app_root=self.app_root)
            lines += ["", quota.get("message", "")] + [f"  {line}" for line in quota.get("lines", [])]
            self.log(quota.get("message", ""))
            for line in quota.get("lines", []):
                self.log(f"Quota: {line}")
            tool = TOOL_BY_KEY.get("quota_checker")
            if tool is not None and quota.get("status") in {"ran", "not_confirmed", "failed"}:
                buttons.append(("Open Quota Checker", lambda: self.open_tool(tool)))
        finally:
            self.root.config(cursor="")
        self._refresh_steps()
        self.status_var.set("Daily checks done")
        self._result_dialog("Daily checks", "\n".join(lines).strip(), buttons)

    def _require_context(self) -> ProjectContext | None:
        fields_changed = (
            self.context is None
            or self.survey_id_var.get().strip().upper() != self.context.survey_id
            or self.project_root_var.get().strip() != str(self.context.project_root)
        )
        if fields_changed:
            return self._activate_context(confirm_warning=True)
        return self.context

    def open_tool(self, tool: ToolSpec) -> None:
        context = self._require_context()
        if context is None:
            return
        if tool.internal_action == "project_startup":
            self.run_project_startup(context, tool)
            return
        if tool.internal_action == "prelim_qc":
            self.run_prelim_qc(context)
            return
        if tool.internal_action == "table_gen":
            self.run_table_gen(context, tool)
            return
        if tool.internal_action == "trend_tables":
            self.run_trend_tables(context)
            return
        if tool.internal_action == "build_job":
            self.run_build_job(context)
            return
        if tool.key == "table_merger" and not self.test_run_var.get():
            self._seed_first_merge(context)
        try:
            process, work_dir, _command = launch_tool(
                context, tool, app_root=self.app_root, test_run=bool(self.test_run_var.get()),
            )
        except Exception as exc:
            messagebox.showerror("Survey Launcher", f"Could not launch {tool.label}:\n{exc}")
            return
        self.settings = remember_project(context, settings_path=self.settings_path)
        self._refresh_recent_projects()
        self._refresh_steps()
        self.status_var.set(f"Opened {tool.label}")
        self.running_tools.append((tool.label, process))
        self._watch_tools()
        self.log(f"Opened {tool.label} in {work_dir}"
                 + (f" (test run: outputs under {test_output_dir(context, create=False)})" if self.test_run_var.get() else ""))

    def _seed_first_merge(self, context: ProjectContext) -> None:
        """Before the first trend merge, stage this wave's data and questionnaire file in Data\\Merge."""
        try:
            from merge_autorun import seed_first_merge

            notes = seed_first_merge(context)
        except Exception as exc:  # the Table Merger still opens; the paths can be browsed to
            self.log(f"Could not stage this wave's files in Data\\Merge: {exc}")
            return
        for note in notes:
            self.log(note)

    STARTUP_POLL_MS = 300

    def run_project_startup(self, context: ProjectContext, tool: ToolSpec) -> None:
        """Run Startup on a worker thread, so the header's runner animates while Word works."""
        if any(label == tool.label for label, _process in self.running_tools):
            self.status_var.set("Project Startup is already running.")
            return
        self.status_var.set("Running Project Startup (Word saves the questionnaire PDF and empties Results)...")
        job = BackgroundJob(lambda: run_project_startup(context, use_word=True))
        self.running_tools.append((tool.label, job))
        self._watch_tools()
        self._await_project_startup(context, tool, job)

    def _await_project_startup(self, context: ProjectContext, tool: ToolSpec, job: BackgroundJob) -> None:
        if job.poll() is None:
            self.root.after(self.STARTUP_POLL_MS, lambda: self._await_project_startup(context, tool, job))
            return
        self._watch_tools()  # stops the runner if nothing else is open
        if job.error is not None:
            self.status_var.set("Project Startup failed")
            messagebox.showerror("Project Startup", f"Project startup failed:\n{job.error}")
            return
        result = job.result
        try:
            record_tool_launch(context, tool, context.project_root)
        except Exception as exc:
            self.log(f"Could not record the Project Startup run: {exc}")

        for path in result.created_directories:
            self.log(f"Created folder: {path}")
        if result.prior_job is not None:
            self.log(f"Earlier job for this client: {result.prior_job.name} (Data\\Merge is ready for the trend merge)")
        if not result.created_directories:
            self.log("All required project folders already existed.")

        action_messages = {
            "copied": "Copied Final DOCX",
            "updated": "Updated Final DOCX copy",
            "already_current": "Final DOCX copy is current",
            "destination_conflict": "Kept newer or conflicting Table Gen DOCX",
            "no_final_docx": "No DOCX ending in Final (or Final plus a date) was found under Qst. "
                             "Put the Final questionnaire in Qst and run Startup again",
        }
        docx_message = action_messages.get(result.docx_action, result.docx_action)
        if result.destination_docx is not None:
            self.log(f"{docx_message}: {result.destination_docx}")
        else:
            self.log(docx_message)
        for path in result.pdf_paths:
            self.log(f"Saved questionnaire PDF: {path}")
        if result.pdf_detail:
            self.log(f"Questionnaire PDF: {result.pdf_detail}")
        pdf_messages = {
            "created": "Saved questionnaire PDF",
            "exists": "Questionnaire PDF already existed",
            "stale": "Questionnaire PDF is older than the DOCX (not replaced)",
            "failed": f"Questionnaire PDF NOT saved: {result.pdf_detail}",
        }
        if result.pdf_status in pdf_messages:
            docx_message += f"\n{pdf_messages[result.pdf_status]}"
        for path in result.created_documents:
            self.log(f"Created document: {path}")
        for path in result.existing_documents:
            self.log(f"Kept existing document: {path}")
        for note in result.document_notes:
            self.log(note)
        if result.source_docx is None:
            documents_message = "Working documents not created (no Final questionnaire to name them from)"
        else:
            documents_message = (
                f"Created documents: {len(result.created_documents)} "
                f"(kept existing: {len(result.existing_documents)})"
            )
            if result.results_macro_status == "emptied":
                documents_message += "\nResults document emptied with EmptyResults_Safe_v2_Silent"
            elif result.results_macro_status == "failed":
                documents_message += f"\nResults document NOT emptied: {result.results_macro_detail}"
        if result.results_macro_detail:
            self.log(f"Results macro: {result.results_macro_detail}")

        self.settings = remember_project(context, settings_path=self.settings_path)
        self._refresh_recent_projects()
        self._refresh_steps()
        self.status_var.set(f"Project Startup: {result.check.status_label}")
        messagebox.showinfo(
            "Project Startup",
            f"Created folders: {len(result.created_directories)}\n"
            f"Existing folders: {len(result.existing_directories)}\n"
            f"{docx_message}\n"
            f"{documents_message}\n\n"
            f"Status: {result.check.status_label}",
        )

    def run_prelim_qc(self, context: ProjectContext) -> None:
        self.status_var.set("Running preliminary QC...")
        self.root.update_idletasks()
        try:
            report_path, counts, inputs = run_prelim_qc(
                context, app_root=self.app_root, test_run=bool(self.test_run_var.get()),
            )
        except Exception as exc:
            self.status_var.set("Preliminary QC failed")
            messagebox.showerror("Preliminary QC", f"The QC check failed:\n{exc}")
            return
        for label, path in (
            ("Job/TABLES", inputs.tables_path),
            ("Questionnaire JSON", inputs.questionnaire_json),
            ("Data", inputs.data_path),
        ):
            self.log(f"QC input {label}: {path or 'not found'}")
        summary = (
            f"Critical {counts.get('Critical', 0)}, Major {counts.get('Major', 0)}, Minor {counts.get('Minor', 0)}"
        )
        self.log(f"Preliminary QC: {summary}. Report: {report_path}")
        self.status_var.set(f"Preliminary QC: {summary}")
        self._refresh_steps()
        self.show_qc_results(context, report_path.parent)

    def show_qc_results(self, context: ProjectContext, folder: Path) -> None:
        """The QC results window for one run's folder, with Run Again."""
        from qc_results import load_qc_results, show_qc_results

        try:
            results = load_qc_results(folder)
        except Exception as exc:
            messagebox.showerror("Preliminary QC", f"Could not read the QC results in {folder}:\n{exc}")
            return
        show_qc_results(self.root, results, title=f"Preliminary QC - {context.survey_id}", open_path=open_path,
                        run_again=lambda: self.run_prelim_qc(context))

    def run_trend_tables(self, context: ProjectContext) -> None:
        """Add the merged data's newest wave to the job's "Trend Table - " tables
        (Job\\NPA####.job, backed up first), then list what changed."""
        test_run = bool(self.test_run_var.get())
        try:
            run = plan_trend_tables(context, test_run=test_run, app_root=self.app_root)
        except Exception as exc:
            messagebox.showerror("Trend tables", str(exc))
            return
        label = simpledialog.askstring(
            "Trend tables",
            f"Label for wave {run.new_series} (as it heads the wave in each table, e.g. OCT 20-22):\n\n"
            f"Close {run.source.name} in WinCross first: saving it there afterwards would undo this.",
            parent=self.root,
        )
        if label is None or not label.strip():
            return
        try:
            older = trend_table_choices(run, app_root=self.app_root)
        except Exception as exc:
            messagebox.showerror("Trend tables", str(exc))
            return
        add_older: set[str] = set()
        if older:
            chosen = self._choose_older_trend_tables(run.new_series, run.merge_record, run.data, older)
            if chosen is None:
                return
            add_older = chosen
        try:
            result, backup = run_trend_tables(context, run, label, add_older=add_older, app_root=self.app_root)
        except Exception as exc:
            self.status_var.set("Trend tables not updated")
            messagebox.showerror("Trend tables", f"The job was not changed:\n{exc}")
            return
        self._refresh_steps()
        for line in result.updated:
            self.log(f"Trend tables: {line}")
        for line in result.skipped:
            self.log(f"Trend tables skipped: {line}")
        if not result.changed:
            self.status_var.set("Trend tables: nothing to add")
            self._result_dialog(
                "Trend tables",
                f"No trend table needed wave {run.new_series}; {run.source.name} was not changed.\n\n"
                + "\n".join(result.skipped[:15]),
                [("Open Job Folder", lambda: open_path(run.output.parent))],
            )
            return
        self.status_var.set(f"Trend tables: wave {run.new_series} added to {len(result.updated)} table(s)")
        self.log(f"Trend tables saved to {run.output}" + (f"; backup {backup}" if backup else ""))
        skipped = "\n".join(f"  {line}" for line in result.skipped[:12])
        more = f"\n  ... and {len(result.skipped) - 12} more (see the log)" if len(result.skipped) > 12 else ""
        message = (
            f"Added wave {run.new_series} ({result.new_label}) to {len(result.updated)} trend table(s) in "
            f"{run.output.name}.\nNew wave from {run.data.name}."
            + (f"\nBackup: {backup.name} in Job\\{backup.parent.name}" if backup else "")
            + (f"\n\nLeft as they were ({len(result.skipped)}):\n{skipped}{more}" if result.skipped else "")
        )
        buttons = [("Open Job Folder", lambda: open_path(run.output.parent))]
        if backup is not None:
            buttons.append(("Open Backups", lambda: open_path(backup.parent)))
        self._result_dialog("Trend tables", message, buttons)

    def run_build_job(self, context: ProjectContext) -> None:
        """Build Job\\NPA####.job from the prior wave's job (consumed), the trend
        merge's mapping and this wave's Table Gen tables; add the new wave to the
        trend tables (labelled PLACEHOLDER_DATE), choosing older tables first."""
        test_run = bool(self.test_run_var.get())
        try:
            run = plan_build_job(context, test_run=test_run, app_root=self.app_root)
        except Exception as exc:
            messagebox.showerror("Build Job", str(exc))
            return
        if run.output.is_file() and not test_run and not messagebox.askyesno(
            "Build Job",
            f"{run.output.name} is already in Job. Build it again from {run.prior.name}?\n\n"
            f"The current {run.output.name} is backed up to Job\\{run.backup_dir.name} first. "
            "Close it in WinCross before going on.",
        ):
            return
        try:
            built = build_job_text(run, app_root=self.app_root)
        except Exception as exc:
            messagebox.showerror("Build Job", f"The job was not built:\n{exc}")
            return
        add_older: set[str] = set()
        if built.older:
            chosen = self._choose_older_trend_tables(built.new_series, run.merge_record, run.data, built.older)
            if chosen is None:
                return
            add_older = chosen
        try:
            outcome = finish_build_job(context, run, built, add_older=add_older, app_root=self.app_root)
        except Exception as exc:
            self.status_var.set("Build Job failed")
            messagebox.showerror("Build Job", f"The job was not written:\n{exc}")
            return
        self._refresh_steps()
        build = outcome.build
        self.log(f"Build Job: {outcome.output} from {run.prior.name}. Report: {outcome.report}")
        trends = outcome.trends
        trend_line = (f"Trend tables: wave {trends.new_series} ({trends.new_label}) added to {len(trends.updated)}."
                      if trends is not None else "Trend tables: no new wave added.")
        message = (
            f"Built {outcome.output.name} from {run.prior.name}:\n"
            f"  {len(build.matched)} prior tables adapted, {len(build.new)} new from Table Gen, "
            f"{len(build.kept)} kept beside their neighbour, {len(build.dropped)} dropped\n"
            f"  {build.renamed} variable names swapped to this wave's\n"
            f"  {len(build.unmapped_lines)} glossary/banner line(s) read a column the merged data does not have\n"
            f"  {len(build.extended)} glossary TIMESERIES list(s) extended to this wave"
            + (f" ({len(build.not_extended)} not: they read a column not asked this wave)"
               if build.not_extended else "") + "\n"
            f"{trend_line}"
            + (f"\nPrior job moved to Job\\{outcome.consumed.parent.name}\\{outcome.consumed.name}"
               if outcome.consumed else "")
            + (f"\nBackup of the old {outcome.output.name}: {outcome.backup.name}" if outcome.backup else "")
            + "\n\nThe report lists every table. Replace PLACEHOLDER_DATE with the field dates in WinCross."
        )
        self.status_var.set(f"Build Job: {outcome.output.name} written")
        self._result_dialog("Build Job", message, [
            ("Open Report", lambda: open_path(outcome.report)),
            ("Open Job Folder", lambda: open_path(outcome.output.parent)),
        ])

    def _choose_older_trend_tables(self, new_series, merge_record, data, older) -> set[str] | None:
        """A checklist of the trend tables that end before the job's latest wave:
        ticked when the merge mapped (or the data answered) their questions this
        wave. Returns the ticked titles, or None if cancelled."""
        dialog = tk.Toplevel(self.root)
        dialog.title("Trend tables: older tables")
        dialog.transient(self.root)
        dialog.grab_set()
        frame = ttk.Frame(dialog, padding=14)
        frame.pack(fill=tk.BOTH, expand=True)
        source = (f"the merge mapping ({merge_record.name})" if merge_record is not None
                  else f"{data.name} (no merge record found)")
        tk.Label(
            frame, justify=tk.LEFT, anchor="w", wraplength=620, background=brand.BACKGROUND, foreground=brand.INK,
            font=(brand.FONT, 9),
            text=(f"These trend tables end before the job's latest wave. Tick the ones to add wave "
                  f"{new_series} to (after their own last wave). Ticks come from {source}: "
                  "ticked when every question the table reads was mapped this wave."),
        ).pack(fill=tk.X, pady=(0, 10))
        rows = ttk.Frame(frame)
        rows.pack(fill=tk.BOTH, expand=True)
        ticks: dict[str, tk.BooleanVar] = {}
        for table in older:
            var = tk.BooleanVar(value=table.suggested)
            ticks[table.title] = var
            ttk.Checkbutton(rows, variable=var,
                            text=f"{table.title}  (ends at wave {table.last_series})").pack(anchor="w")
            tk.Label(rows, text="\n".join(table.evidence), justify=tk.LEFT, anchor="w",
                     background=brand.BACKGROUND, foreground="#6b7280",
                     font=(brand.FONT, 8)).pack(anchor="w", padx=(24, 0), pady=(0, 6))
        chosen: dict[str, set[str] | None] = {"titles": None}

        def apply() -> None:
            chosen["titles"] = {title for title, var in ticks.items() if var.get()}
            dialog.destroy()

        buttons = ttk.Frame(frame)
        buttons.pack(fill=tk.X, pady=(10, 0))
        ttk.Button(buttons, text="Update Trends", style="Accent.TButton", command=apply).pack(side=tk.LEFT)
        ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side=tk.RIGHT)
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        dialog.lift()
        dialog.focus_set()
        self.root.wait_window(dialog)
        return chosen["titles"]

    TABLE_GEN_POLL_MS = 300

    def run_table_gen(self, context: ProjectContext, tool: ToolSpec) -> None:
        """Run Table Gen on the job's final questionnaire in the background (no
        Table Gen window); a popup says when it is done, with the way to its output."""
        if any(label == tool.label for label, _process in self.running_tools):
            messagebox.showinfo("Table Gen", "Table Gen is already running for this job.")
            return
        test_run = bool(self.test_run_var.get())
        try:
            run = plan_table_gen(context, test_run=test_run)
        except Exception as exc:
            messagebox.showerror("Table Gen", str(exc))
            return
        self.log(f"Table Gen: running on {run.docx.name}. Tables go to {run.output_dir}")
        self.status_var.set("Running Table Gen...")
        job = BackgroundJob(lambda: run_table_gen(run, app_root=self.app_root))
        self.running_tools.append((tool.label, job))
        self._watch_tools()
        self._await_table_gen(context, tool, run, job, test_run)

    def _await_table_gen(self, context: ProjectContext, tool: ToolSpec, run, job: BackgroundJob,
                         test_run: bool = False) -> None:
        if job.poll() is None:
            self.root.after(self.TABLE_GEN_POLL_MS, lambda: self._await_table_gen(context, tool, run, job, test_run))
            return
        code, output = job.result if job.error is None else (1, str(job.error))
        record_tool_launch(context, tool, run.output_dir)
        self.settings = remember_project(context, settings_path=self.settings_path)
        if code == 0:
            json_note = None if test_run else self._copy_json_to_merge(context, run.json)
            try:
                table_notes = check_static_tables(context, run.tables)
            except Exception as exc:  # the tables are still usable as generated
                table_notes = [f"Could not check the fixed tables against the data: {exc}"]
            self._refresh_steps()
            self.status_var.set("Table Gen finished")
            self.log(f"Table Gen finished: {run.tables.name}. Other outputs in {run.raw.parent.name}.")
            for note in table_notes:
                self.log(note)
            removed_note = next((note for note in table_notes if note.startswith("Removed ")), None)
            self._result_dialog(
                "Table Gen",
                f"Tables generated:\n{run.tables.name}\n\nRAW, JSON, banners and cover are in "
                f"{run.raw.parent.name}.\nFolder: {run.output_dir}"
                + (f"\n\n{json_note}." if json_note else "")
                + (f"\n\n{removed_note}" if removed_note else ""),
                [("Open Folder", lambda: open_path(run.output_dir)), ("Open Tables", lambda: open_path(run.tables))],
            )
            return
        self._refresh_steps()
        tail = "\n".join(output.strip().splitlines()[-12:]) or "No output."
        self.status_var.set("Table Gen failed")
        self.log(f"Table Gen failed. Log: {run.log}")
        buttons = [("Open Log", lambda: open_path(run.log))] if run.log.is_file() else []
        self._result_dialog("Table Gen failed", f"Table Gen did not finish:\n\n{tail}", buttons, error=True)

    def _copy_json_to_merge(self, context: ProjectContext, json_path: Path) -> str | None:
        """Put Table Gen's new questionnaire JSON in Data\\Merge for the Trend mapping
        (a trend job only); the note, or None. A failure is logged, never raised."""
        try:
            from merge_autorun import copy_table_gen_json

            note = copy_table_gen_json(context, json_path)
        except Exception as exc:
            self.log(f"Could not copy {json_path.name} to Data\\Merge: {exc}")
            return None
        if note:
            self.log(note)
        return note

    def _result_dialog(self, title: str, message: str, buttons, *, error: bool = False) -> tk.Toplevel:
        """A small popup: the message, a button per (label, action), and Close."""
        dialog = tk.Toplevel(self.root)
        dialog.title(title)
        dialog.transient(self.root)
        dialog.resizable(False, False)
        frame = ttk.Frame(dialog, padding=14)
        frame.pack(fill=tk.BOTH, expand=True)
        tk.Label(frame, text=message, justify=tk.LEFT, anchor="w", wraplength=520,
                 foreground="#b91c1c" if error else brand.INK, background=brand.BACKGROUND,
                 font=(brand.FONT, 9)).pack(fill=tk.X)
        row = ttk.Frame(frame)
        row.pack(fill=tk.X, pady=(12, 0))

        def run_and_close(action) -> None:
            dialog.destroy()
            try:
                action()
            except Exception as exc:
                messagebox.showerror(title, str(exc))

        for index, (label, action) in enumerate(buttons):
            ttk.Button(row, text=label, style="Accent.TButton" if index == 0 else "TButton",
                       command=lambda action=action: run_and_close(action)).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(row, text="Close", command=dialog.destroy).pack(side=tk.RIGHT)
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        dialog.lift()
        dialog.focus_set()
        return dialog

    def open_project(self) -> None:
        context = self._require_context()
        if context is None:
            return
        try:
            open_path(context.project_root)
        except Exception as exc:
            messagebox.showerror("Survey Launcher", str(exc))

    def open_step_folder(self) -> None:
        """The selected step's folder: its tool's working folder, Data for the Data
        step, or the folder of a check-only step's file."""
        step = self.selected_step()
        if step is None:
            messagebox.showerror("Survey Launcher", "Select a step first.")
            return
        context = self._require_context()
        if context is None:
            return
        tool = self._step_tool(step)
        item = self.status_items.get(step.key)
        try:
            if tool is not None:
                folder = context.ensure_work_dir(tool)
            elif step.key == "data":
                folder = ensure_relative_directory(context.project_root, ("Data",))
            elif item is not None and item.path is not None:
                folder = item.path if item.path.is_dir() else item.path.parent
            else:
                folder = context.project_root
            open_path(folder)
            self._refresh_steps()
            self.log(f"Opened folder: {folder}")
        except Exception as exc:
            messagebox.showerror("Survey Launcher", str(exc))

    TOOL_WATCH_MS = 500

    def running_tools_text(self) -> str:
        """'Running: Table Merger' (or 'Running: Table Merger, Weighting'), or ''."""
        labels = list(dict.fromkeys(label for label, _process in self.running_tools))
        return f"Running: {', '.join(labels)}" if labels else ""

    def _watch_tools(self) -> None:
        """Keep the header's runner going while any app opened from here is open."""
        if self._watch_job is not None:
            self.root.after_cancel(self._watch_job)
            self._watch_job = None
        still_open = []
        app_closed = False
        for label, process in self.running_tools:
            if process.poll() is None:
                still_open.append((label, process))
            elif not getattr(process, "quiet", False):
                self.log(f"{label} closed.")
                app_closed = True
        self.running_tools = still_open
        if app_closed and self.context is not None:
            self._refresh_steps()  # e.g. the Quota Checker's Run Check, shown in its row
        if still_open:
            self.runner.start(self.running_tools_text())
            self._watch_job = self.root.after(self.TOOL_WATCH_MS, self._watch_tools)
        else:
            self.runner.stop()

    def _collapsed_phases(self) -> set[str]:
        """The phases folded in the step list now (before it is first filled: the saved ones)."""
        tree = self.step_tree
        phases = [iid for iid in tree.get_children() if iid.startswith(PHASE_PREFIX)]
        if not phases:
            return set(self.collapsed_phases)
        return {iid[len(PHASE_PREFIX):] for iid in phases if not tree.item(iid, "open")}

    def on_close(self) -> None:
        if self._watch_job is not None:
            self.root.after_cancel(self._watch_job)
        self.runner.stop()
        self.settings["window_geometry"] = self.root.winfo_geometry()
        self.settings["collapsed_phases"] = sorted(self._collapsed_phases())
        save_launcher_settings(self.settings, self.settings_path)
        self.root.destroy()


def normalize_survey_id_from_path(path: Path) -> str:
    matches = re.findall(r"NPA\s*[-_]?\s*(\d+)", str(path), flags=re.IGNORECASE)
    return normalize_survey_id(matches[-1]) if matches else ""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Open the SurveyPlatform workflow launcher.")
    parser.add_argument("--survey-id", default="")
    parser.add_argument("--project-root", default="")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = tk.Tk()
    SurveyLauncherApp(
        root,
        initial_survey_id=args.survey_id,
        initial_project_root=args.project_root,
    )
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
