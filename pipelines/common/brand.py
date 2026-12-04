#!/usr/bin/env python3
"""Normington Petts look for the platform's windows: colours, ttk theme and a logo header.

Colours come from the logo: Normington blue (#00539B, the lettering), a deeper
blue (#005287, the crosshair lines) and slate grey (#6A737B, the small square).

    import brand
    brand.apply_theme(root)
    brand.add_header(root, "Sheet Merge", "Merge this wave onto the trend file")

Accent buttons (the window's main action) use style "Accent.TButton".
"""

from __future__ import annotations

import sys
from pathlib import Path

BLUE = "#00539B"
DEEP_BLUE = "#005287"
GREY = "#6A737B"
INK = "#1F2A37"
BACKGROUND = "#F4F6F9"
TINT = "#E6EEF7"  # light blue for hover and alternate rows
WHITE = "#FFFFFF"
HEADER_LOGO = "npa_logo_header.png"
FONT = "Segoe UI"


def _asset(name: str) -> Path | None:
    """A file shipped beside this module (or inside a packaged EXE)."""
    for folder in (getattr(sys, "_MEIPASS", None), Path(__file__).resolve().parent):
        if folder:
            path = Path(folder) / name
            if path.exists():
                return path
    return None


# Each app's window and taskbar icon, in icons/ beside this module. Regenerate
# them with make_app_icons.py after adding a key here.
APP_ICONS = (
    "launcher", "wincross", "table_merger", "open_end_coder", "oe_codebook",
    "quota_checker", "weighting", "trend_table_updater", "auto_results", "tomas",
    "dashboard", "question_browser", "survey_writer",
)
ICON_PNG_SIZES = (16, 32, 48, 256)


def set_app_icon(root, key: str) -> bool:
    """Give the window (and the dialogs it opens) this app's icon. Never raises.

    On Windows it also gives the process its own taskbar identity, so apps
    started with the same python.exe get separate taskbar buttons, each with
    its own icon instead of Python's.
    """
    if key not in APP_ICONS:
        return False
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(f"NormingtonPetts.SurveyPlatform.{key}")
        except Exception:
            pass
    # Windows: the .ico, sharpest at every size it asks for. Use one or the other:
    # iconphoto followed by iconbitmap leaves Windows showing a blank icon.
    if sys.platform == "win32":
        ico = _asset(f"icons/{key}.ico")
        if ico is not None:
            try:
                root.iconbitmap(default=str(ico))  # this window and every dialog it opens
                return True
            except Exception:
                pass
    try:
        import tkinter as tk

        images = []
        for size in ICON_PNG_SIZES:
            path = _asset(f"icons/{key}_{size}.png")
            if path is not None:
                images.append(tk.PhotoImage(master=root, file=str(path)))
        if images:
            root.iconphoto(True, *images)
            root._app_icon_images = images  # keep references so Tk does not drop them
            return True
    except Exception:
        pass
    return False


def error_log_path() -> Path:
    """Where unexpected errors are written: %LOCALAPPDATA%\\SurveyPlatform\\errors.log."""
    import os
    import tempfile

    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    return Path(base) / "SurveyPlatform" / "errors.log"


def describe_error(exc: BaseException) -> str:
    """A plain sentence for the error popup; a file another program has open gets its own."""
    if isinstance(exc, PermissionError):
        name = Path(exc.filename).name if getattr(exc, "filename", None) else "a file"
        return (f"{name} is open in another program (often Excel) or is read-only, so it could not be "
                "changed. Close it and try again.")
    return f"{type(exc).__name__}: {exc}"


def install_error_handler(root, log=None) -> None:
    """Show errors raised inside a button or menu action instead of losing them.

    The apps run without a console (packaged EXEs, pythonw), so Tk's default of
    printing the traceback shows the user nothing and the action just stops. This
    shows a popup, writes the traceback to error_log_path() and passes a line to
    ``log`` (the launcher's Activity log) when given. A window that installed its
    own handler keeps it."""
    import tkinter as tk
    import traceback
    from datetime import datetime
    from tkinter import messagebox

    current = root.report_callback_exception
    default = getattr(current, "__func__", None) is tk.Tk.report_callback_exception
    if not default and not getattr(current, "survey_platform", False):
        return  # the app's own handler (installing again, e.g. to add the log, replaces ours)

    def handler(exc_type, exc, tb) -> None:
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        path = error_log_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(f"--- {datetime.now():%Y-%m-%d %H:%M:%S} {root.title()}\n{text}\n")
        except OSError:
            pass
        message = describe_error(exc)
        if log is not None:
            try:
                log(f"Error: {message}")
            except Exception:
                pass
        try:
            messagebox.showerror("Something went wrong",
                                 f"{message}\n\nThe action stopped before it finished. Details: {path}",
                                 parent=root)
        except tk.TclError:
            pass

    handler.survey_platform = True
    root.report_callback_exception = handler


def apply_theme(root) -> None:
    """Brand colours on ttk widgets ("clam" lets buttons and headings take colours),
    and the shared error popup (install_error_handler)."""
    from tkinter import ttk

    install_error_handler(root)
    style = ttk.Style(root)
    style.theme_use("clam")
    root.configure(background=BACKGROUND)
    style.configure(".", background=BACKGROUND, foreground=INK, font=(FONT, 9))
    style.configure("TFrame", background=BACKGROUND)
    style.configure("TLabel", background=BACKGROUND, foreground=INK)
    style.configure("TCheckbutton", background=BACKGROUND)
    style.configure("TRadiobutton", background=BACKGROUND)
    style.configure("TLabelframe", background=BACKGROUND, bordercolor="#C9D3DE")
    style.configure("TLabelframe.Label", background=BACKGROUND, foreground=BLUE, font=(FONT, 9, "bold"))
    style.configure("TNotebook", background=BACKGROUND, bordercolor="#C9D3DE")
    style.configure("TNotebook.Tab", padding=(10, 4), foreground=INK)
    style.map("TNotebook.Tab", background=[("selected", WHITE)], foreground=[("selected", BLUE)])
    style.configure("TButton", padding=(10, 4), foreground=INK, background="#E9EDF2", bordercolor="#B8C3CF")
    style.map("TButton", background=[("active", TINT), ("pressed", "#D5E2F0")])
    style.configure("Accent.TButton", foreground=WHITE, background=BLUE, bordercolor=DEEP_BLUE)
    style.map("Accent.TButton", background=[("disabled", "#8FA9C6"), ("active", DEEP_BLUE), ("pressed", DEEP_BLUE)],
              foreground=[("disabled", "#EEF2F6")])
    style.configure("Treeview", background=WHITE, fieldbackground=WHITE, foreground=INK, rowheight=20,
                    bordercolor="#C9D3DE")
    style.map("Treeview", background=[("selected", BLUE)], foreground=[("selected", WHITE)])
    style.configure("Treeview.Heading", background=DEEP_BLUE, foreground=WHITE, font=(FONT, 9, "bold"),
                    bordercolor=DEEP_BLUE, relief="flat")
    style.map("Treeview.Heading", background=[("active", BLUE)])
    style.configure("TEntry", fieldbackground=WHITE, bordercolor="#B8C3CF")
    style.configure("TCombobox", fieldbackground=WHITE, bordercolor="#B8C3CF")
    style.map("TCombobox", fieldbackground=[("readonly", WHITE)])
    style.configure("TSpinbox", fieldbackground=WHITE)
    style.configure("Brand.TFrame", background=WHITE)
    style.configure("BrandTitle.TLabel", background=WHITE, foreground=BLUE, font=(FONT, 14, "bold"))
    style.configure("BrandSubtitle.TLabel", background=WHITE, foreground=GREY, font=(FONT, 9))


def add_header(parent, title: str, subtitle: str = ""):
    """Pack a white strip at the top: logo, title, subtitle, and a blue rule under it.
    Returns the strip, so a window can add to its right-hand side (e.g. a Runner)."""
    import tkinter as tk
    from tkinter import ttk

    strip = ttk.Frame(parent, style="Brand.TFrame", padding=(12, 6))
    strip.pack(side=tk.TOP, fill=tk.X)
    logo_path = _asset(HEADER_LOGO)
    if logo_path is not None:
        try:
            image = tk.PhotoImage(file=str(logo_path))
            label = tk.Label(strip, image=image, background=WHITE, borderwidth=0)
            label.image = image  # keep a reference so Tk does not drop it
            label.pack(side=tk.LEFT, padx=(0, 14))
        except tk.TclError:
            pass
    words = ttk.Frame(strip, style="Brand.TFrame")
    words.pack(side=tk.LEFT, fill=tk.X, expand=True)
    ttk.Label(words, text=title, style="BrandTitle.TLabel").pack(anchor="w")
    if subtitle:
        ttk.Label(words, text=subtitle, style="BrandSubtitle.TLabel").pack(anchor="w")
    tk.Frame(parent, height=2, background=DEEP_BLUE).pack(side=tk.TOP, fill=tk.X)
    return strip


# A running figure in Normington blue, made from a black GIF (4 frames, 70 ms each).
RUNNER_FRAMES = tuple(f"runner/runner_{index}.png" for index in range(4))
RUNNER_FRAME_MS = 70


class Runner:
    """The running figure on the right of a header, with a line of text beside it.

    It keeps its space while idle, so the header does not jump when it starts:

        runner = brand.Runner(brand.add_header(root, "Survey Launcher"))
        runner.start("Running: Table Merger")
        runner.stop()
    """

    def __init__(self, strip, background: str = WHITE) -> None:
        import tkinter as tk

        self._tk = tk
        self.images = []
        for name in RUNNER_FRAMES:
            path = _asset(name)
            try:
                self.images.append(tk.PhotoImage(master=strip, file=str(path)))
            except (tk.TclError, TypeError):  # a frame is missing: show the text alone
                self.images = []
                break
        size = (self.images[0].width(), self.images[0].height()) if self.images else (1, 1)
        self.blank = tk.PhotoImage(master=strip, width=size[0], height=size[1])
        self.frame = tk.Frame(strip, background=background)
        self.frame.pack(side=tk.RIGHT, padx=(14, 0))
        self.text = tk.Label(self.frame, background=background, foreground=BLUE, font=(FONT, 9, "bold"))
        self.text.pack(side=tk.LEFT, padx=(0, 6))
        self.picture = tk.Label(self.frame, image=self.blank, background=background, borderwidth=0)
        self.picture.pack(side=tk.LEFT)
        self.index = 0
        self._job = None

    @property
    def running(self) -> bool:
        return self._job is not None

    def start(self, text: str = "") -> None:
        """Show the text and start (or keep) the figure running."""
        self.text.configure(text=text)
        if self._job is None and self.images:
            self._tick()

    def stop(self) -> None:
        if self._job is not None:
            try:
                self.frame.after_cancel(self._job)
            except self._tk.TclError:
                pass
            self._job = None
        self.text.configure(text="")
        self.picture.configure(image=self.blank)

    def _tick(self) -> None:
        if self._job is not None:  # never two timers at once
            self.frame.after_cancel(self._job)
        self.picture.configure(image=self.images[self.index])
        self.index = (self.index + 1) % len(self.images)
        self._job = self.frame.after(RUNNER_FRAME_MS, self._tick)
