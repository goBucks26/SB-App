#!/usr/bin/env python3
"""Build SurveyPlatform-Setup-<version>.exe, a per-user Windows installer.

The installer carries everything a new PC needs to run the Survey Launcher:

    python\\   a private copy of this PC's Python with the packages in
               installer\\requirements-installer.txt (so nothing else is installed)
    app\\      the committed code at HEAD (git archive: no job data, settings or
               scratch files) plus each packaged app's built EXE in its dist folder

Steps:
    1. Stage the Python runtime: copy sys.base_prefix without site-packages,
       tests and docs, then pip-install the pinned packages into the copy.
    2. Stage the code from `git archive HEAD`.
    3. Copy the EXEs. Every packaged app must be built and fresh; a stale or
       missing EXE stops the build (run rebuild_apps.bat first).
    4. Compile installer\\SurveyPlatform.iss with Inno Setup's ISCC.exe.

    py -3 installer\\build_installer.py              stage and compile
    py -3 installer\\build_installer.py --stage-only stage without compiling
    py -3 installer\\build_installer.py --reuse-python keep an existing staged Python
    py -3 installer\\build_installer.py --allow-stale  pack stale EXEs with a warning

Output: installer\\dist\\SurveyPlatform-Setup-<version>.exe. The version is
the date of the HEAD commit plus its short hash (2026.12.03-ce234c2).
Uncommitted changes are not included: commit first.
"""

from __future__ import annotations

import argparse
import io
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO))

from packaged_apps import APPS, freshness  # noqa: E402

STAGE = HERE / "build" / "stage"
OUTPUT = HERE / "dist"
ISS = HERE / "SurveyPlatform.iss"
# Deprecated pipelines left out of the installer: neither their EXEs nor their source.
# TOMAS is also off in the launcher by default (platform_features.tomas_enabled).
EXCLUDED_APPS = {"tomas"}
EXCLUDED_SOURCE = ("pipelines/thomas_in_a_box",)
REQUIREMENTS = HERE / "requirements-installer.txt"

# Left out of the private Python: the system's packages (pinned ones are
# installed fresh), the test suite, docs, headers and import libs.
PYTHON_SKIP_DIRS = {"site-packages", "test", "idle_test", "__pycache__", "Doc", "include", "libs", "Scripts"}
PYTHON_SKIP_FILES = {"NEWS.txt"}

ISCC_CANDIDATES = (
    Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Inno Setup 6" / "ISCC.exe",
    Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Inno Setup 6" / "ISCC.exe",
    Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe",
)


def log(message: str) -> None:
    print(message, flush=True)


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=REPO, check=True, capture_output=True, text=True).stdout.strip()


def version() -> str:
    date, short = git("log", "-1", "--format=%cs %h").split()
    return f"{date.replace('-', '.')}-{short}"


def stage_python(target: Path) -> Path:
    source = Path(sys.base_prefix)
    log(f"Copying Python {sys.version.split()[0]} from {source}")

    def ignore(folder: str, names: list[str]) -> set[str]:
        return {n for n in names if n in PYTHON_SKIP_DIRS or n in PYTHON_SKIP_FILES}

    shutil.copytree(source, target, ignore=ignore)
    (target / "Lib" / "site-packages").mkdir(exist_ok=True)
    python = target / "python.exe"
    # -I: ignore PYTHONPATH and the user's site-packages, so only the copy is used.
    log("Installing pip into the private Python")
    subprocess.run([str(python), "-I", "-m", "ensurepip", "--default-pip"], check=True)
    log(f"Installing packages from {REQUIREMENTS.name}")
    subprocess.run(
        [str(python), "-I", "-m", "pip", "install", "--no-warn-script-location",
         "--disable-pip-version-check", "-r", str(REQUIREMENTS)],
        check=True,
    )
    for cache in target.rglob("__pycache__"):
        shutil.rmtree(cache, ignore_errors=True)
    return python


def check_python(python: Path) -> None:
    imports = "import tkinter, docx, pdfplumber, pandas, numpy, openpyxl, rapidfuzz, PIL, fastembed"
    subprocess.run([str(python), "-I", "-c", imports], check=True)
    log("Private Python imports every bundled package")


def stage_code(target: Path) -> None:
    log("Exporting the committed code (git archive HEAD)")
    excludes = [f":(exclude){path}" for path in EXCLUDED_SOURCE]
    archive = subprocess.run(["git", "archive", "--format=tar", "HEAD", "--", ".", *excludes],
                             cwd=REPO, check=True, capture_output=True).stdout
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(target, filter="data")


def stage_exes(target: Path, allow_stale: bool = False) -> None:
    problems = []
    for app in APPS:
        if app.key in EXCLUDED_APPS:
            log(f"  Skipping {app.label} (deprecated)")
            continue
        state = freshness(app)
        if state.status == "missing" or (state.status == "stale" and not allow_stale):
            problems.append(f"  {app.label}: {state.status} (py -3 rebuild_apps.py {app.key})")
            continue
        if state.status == "stale":
            log(f"  Warning: {app.label} is stale; packing it anyway (--allow-stale)")
        for exe in app.exe_paths:
            destination = target / exe.relative_to(REPO)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(exe, destination)
            log(f"  {exe.relative_to(REPO)}")
    if problems:
        raise SystemExit("These apps need building before the installer:\n" + "\n".join(problems))


def find_iscc() -> Path | None:
    found = shutil.which("iscc")
    if found:
        return Path(found)
    return next((p for p in ISCC_CANDIDATES if p.is_file()), None)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--stage-only", action="store_true", help="Stage the files but do not compile the installer.")
    parser.add_argument("--reuse-python", action="store_true", help="Keep an already staged Python and its packages.")
    parser.add_argument("--allow-stale", action="store_true",
                        help="Pack an EXE older than its source, with a warning (a missing EXE still stops the build).")
    args = parser.parse_args()

    if git("status", "--porcelain", "--untracked-files=no"):
        log("Note: there are uncommitted changes; the installer packs HEAD only.")
    iscc = None if args.stage_only else find_iscc()
    if not args.stage_only and iscc is None:
        raise SystemExit("Inno Setup 6 was not found. Install it (winget install JRSoftware.InnoSetup) "
                         "or run with --stage-only.")

    app_dir, python_dir = STAGE / "app", STAGE / "python"
    if app_dir.exists():
        shutil.rmtree(app_dir)
    if python_dir.exists() and not args.reuse_python:
        shutil.rmtree(python_dir)
    STAGE.mkdir(parents=True, exist_ok=True)

    log("Checking the packaged apps")
    stage_exes(app_dir, args.allow_stale)  # first, so a stale EXE stops the build before the slow steps
    stage_code(app_dir)
    python = python_dir / "python.exe" if python_dir.exists() else stage_python(python_dir)
    check_python(python)

    ver = version()
    log(f"Staged version {ver} in {STAGE}")
    if iscc is None:
        return 0
    OUTPUT.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [str(iscc), f"/DAppVersion={ver}", f"/DStageDir={STAGE}", f"/O{OUTPUT}", str(ISS)],
        check=True,
    )
    log(f"Built {OUTPUT / f'SurveyPlatform-Setup-{ver}.exe'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
