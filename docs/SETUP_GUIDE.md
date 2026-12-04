# Setup Guide

How to set SurveyPlatform up on a new Windows PC, from nothing to a working
Survey Launcher. For what each step of a job does, see `docs\SURVEY_LAUNCHER.md`;
for the code and its contracts, see `AGENT_HANDOFF.md`.

## The quick way: the installer

If you were given `SurveyPlatform-Setup-<version>.exe`, run it. It needs no
admin rights and installs to `%LOCALAPPDATA%\Programs\SurveyPlatform` with its
own Python and packages, so steps 1–4 below are not needed. It adds a **Survey
Launcher** Start Menu shortcut (and Desktop, if ticked), and lists the four
things it cannot do: the Word macro (step 5), WinCross, the OneDrive archive
sync and the optional Claude Code CLI. Running a newer installer upgrades in
place and keeps the launcher's settings.

The rest of this guide is the developer setup: a git checkout you can change,
test and rebuild.

### Building the installer

On a PC set up as below (steps 1–4), plus Inno Setup 6
(`winget install JRSoftware.InnoSetup`):

1. Commit your changes: the installer packs the committed code (`HEAD`).
2. Build the apps: `.\rebuild_apps.bat`. A missing or stale EXE stops the
   build; `--allow-stale` packs a stale one with a warning. TOMAS is
   deprecated and left out of the installer (EXEs and source).
3. Build:

```powershell
py -3 installer\build_installer.py
```

The installer lands in `installer\dist\SurveyPlatform-Setup-<date>-<commit>.exe`.
It copies this PC's Python without its packages and installs the pinned ones
from `installer\requirements-installer.txt` (internet needed). Change a version
there only together with a full `.\run_tests.bat --acceptance`. Add
`--reuse-python` to skip re-staging Python on a rebuild. Test a new installer
on a Windows user account that has never had Python or the repo.

## 1. What you need

| Item | Why | Notes |
|---|---|---|
| Windows 10 or 11, 64-bit | Everything runs on Windows | |
| Python 3.14, 64-bit, from python.org | The launcher and several steps run from source | In the installer, tick **Add python.exe to PATH** and keep the **py launcher** option on |
| Git for Windows | To get and update the code | git-scm.com |
| Microsoft Word (desktop) | Project Startup fills the cover and empties the Results copy; Auto Results writes Word files | Needs the `EmptyResults_Safe_v2_Silent` macro, step 5 |
| WinCross | Runs the `.job` files Table Gen and Build Job write | Installed and licensed separately |
| OneDrive sync of the NPA Archive | Project Startup searches the archive for prior jobs and covers | The jobs must be synced locally, not only online |
| Claude Code CLI (optional) | **Run with Claude** in the Open-End Coder | Without it the coder still works with the local drafter |
| OpenAI API key (optional) | Only TOMAS calls OpenAI; TOMAS is deprecated and off by default | Set `OPENAI_API_KEY` as a user environment variable |

## 2. Get the code

```powershell
git clone https://github.com/goBucks26/SB-App.git "$env:USERPROFILE\venv\SurveyPlatform"
```

Any folder works; the rest of this guide calls it the *repo folder*. Keep it
out of a OneDrive-synced folder: builds write thousands of temporary files.

## 3. Install the Python packages

From the repo folder:

```powershell
py -3 -m pip install -r requirements-platform.txt
```

```powershell
py -3 -m pip install numpy pillow pywin32 pyreadstat pyinstaller
```

`fastembed` is optional (local embedding for the open-end drafter):

```powershell
py -3 -m pip install fastembed
```

The per-app list is in `pipelines\README.md`. Check that Python is the one you
expect:

```powershell
py -3 --version
```

If several Pythons are installed, point the launcher at one by setting the
user environment variable `SURVEY_PLATFORM_PYTHON` to its `pythonw.exe`.

## 4. Build the apps

The tools the launcher opens (Table Gen, Sheet Merge, Open-End Coder, Auto
Results, Quota Checker, Trend Table Updater, TOMAS) are PyInstaller EXEs built
into each pipeline's `dist` folder. Build every stale one:

```powershell
.\rebuild_apps.bat
```

Or rebuild one by key (`launcher`, `wincross`, `merge`, `oe`, `auto_results`,
`quota`, `trend`, `tomas`):

```powershell
py -3 rebuild_apps.py oe
```

- Close an app before rebuilding it: the build skips an EXE that is running.
- TOMAS is only rebuilt when named (`py -3 rebuild_apps.py tomas`).
- The launcher itself runs from source, so launcher fixes need no rebuild.

## 5. Add the Word macro

Project Startup runs `EmptyResults_Safe_v2_Silent` from `Normal.dotm` on the
new Results copy. In Word, press Alt+F11, open the module that holds
`EmptyResults_Safe_v2` (or insert a new module under Normal), and paste the
macro `EmptyResults_Safe_v2_Silent` from `docs\SURVEY_LAUNCHER.md` (under
*Job steps*, Project Startup). Save
Normal.dotm. Without it, startup still runs but logs that the Results copy was
not emptied.

## 6. First run

```powershell
.\run_survey_ops_lite.bat
```

1. Enter the **Survey ID** (for example `NPA3887`) and **Browse** to the job
   folder.
2. Turn on **Test run** to send every output to a `PlatformTest` folder inside
   the job instead of the real folders. Use this until you trust a step.
3. Run **Project Startup**, then the tools in whatever order the job needs.
   The status table refreshes when a tool closes.

Optional: make a Desktop shortcut to `run_survey_ops_lite.bat`, or to
`dist\survey_launcher.exe` after `py -3 rebuild_apps.py launcher`.

## 7. Check the install

```powershell
.\run_tests.bat --acceptance
```

This runs the unit suites and the synthetic end-to-end job. Everything should
pass; a failure names the suite and test.

## Where settings live

| File | Holds |
|---|---|
| `<repo>\survey_launcher_settings.json` | Launcher: last project, tool paths |
| `<repo>\survey_tool_config.json` | Tool registry overrides (see `docs\SURVEY_LAUNCHER.md`) |
| `%LOCALAPPDATA%\SurveyPlatform\` | Folders each tool remembers |
| `%APPDATA%\NormingtonPetts\sample_quota_checker\` | Quota Checker settings |
| `<job>\Job\.surveyplatform\quota_check.json` | Last quota check, shown in the launcher |

## Troubleshooting

| Symptom | Fix |
|---|---|
| A tool behaves like an old version | Its EXE is stale: close it and `py -3 rebuild_apps.py <key>` |
| Rebuild says it skipped an app | The EXE was open; close it and rerun |
| "No Python 3 found" | Install Python with the py launcher, or set `SURVEY_PLATFORM_PYTHON` |
| Project Startup hangs or the Results copy is not emptied | The macro is missing or shows a dialog; use the silent variant (step 5) and close stray `WINWORD.EXE` processes |
| `PermissionError` in a temp folder during tests or builds | A file is held by an open app or OneDrive; close it, or move the repo out of OneDrive |
| Project Startup finds no prior job | The archive is not synced locally, or the job folder sits straight in the archive or outside it (it needs a client folder above it, with or without year folders) |
| Run with Claude is greyed out or fails | Install the Claude Code CLI and sign in once from a terminal (`claude`) |
