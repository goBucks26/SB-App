# Survey Launcher

The Survey Launcher is the single starting point for daily work. It selects an
existing survey folder and lists the job's steps in one list, by phase (see
[Job steps](#job-steps)): each row shows where the step stands and runs its tool.
Processing logic remains inside each specialist application or pipeline module.

| Workflow | Runs as | Working folder |
|---|---|---|
| Project Startup | launcher action | project root |
| WinCross Job | launcher action (**Build Job**): builds `Job\NPA####.job` from the prior wave's job, the trend merge's mapping and Table Gen's tables, then adds the new wave to the trend tables; see [Build Job](#build-job) | `Job` |
| WinCross Table Generator | launcher action (**Run Table Gen**): runs Table Gen's pipeline in the background on the newest final questionnaire DOCX and its PDF in `Job\Table Gen` (Project Startup puts them there), then shows a popup with **Open Folder** / **Open Tables**. `TABLES.autogen.txt` and the questionnaire `JSON.json` go in `Job\Table Gen`; RAW, BANNERS, COVER and `Table Gen log.txt` go in `Job\Table Gen\Extra Outputs`. On a trend job (`Data\Merge` exists) the new questionnaire JSON is also copied into `Data\Merge` for the Trend mapping, a different copy there backed up to `Data\Merge\Backups` first (not in a test run). The Table Gen window (`survey_pipeline_gui.py`) still works on its own for several surveys at once. | `Job\Table Gen` |
| Table Merger | Sheet Merge app (writes the Combined Demographics carry-over after a timeseries merge) | `Data` |
| Open-End Coder | OE app (drafts first code lists through **Prepare Claude Review**) | `Data\Partial\Open Ends` or `Data\Partial\OEs` (created on launch) |
| Sample Quota Checker | Quota app | `Data` |
| Sample Weighting | Weighting app (`pipelines\weighting\weighting_gui.py`) | `Data` |
| Trend Table Updater | launcher action (**Update Trends**): adds the merged data's newest wave to the "Trend Table - " tables in `Job\NPA####.job`, see [Trend tables](#trend-tables). The Trend Table Updater window still works on its own for glossary text. | `Job` |
| Auto Results | Auto Results app | `Data\Partial\Results` or `Data` |
| Preliminary QC | launcher action over `pipelines\qc_checker\prelim_qc.py`; report in `Job\QC\<timestamp>`. **Run QC** opens a results window (`qc_results.py`): the Critical/Major/Minor counts, the files checked, the issues Critical first with a severity filter and search, and the selected issue's evidence and recommended fix, with Run Again, Open Report, Open CSV and Open Folder. While the latest QC is current (nothing it checked changed since; not in a test run) the step's button is **View QC**, which reopens that window. | `Job` |
| TOMAS (hidden unless turned on, see below) | TOMAS app | `Qst\Spanish Ver` |
| Question Browser (**More tools**) | the repository dashboard (`survey_platform_gui.py --tab "Question Browser"`), opened on its Question Browser tab | project root |

While an app opened from the launcher is still open, a small figure in
Normington blue runs at the right of the launcher's header, next to
"Running: <app names>". The log notes each app as it closes. The frames are
`pipelines\common\runner\runner_0..3.png`.

## Test runs

Tick **Test run** under the survey to try the platform on a real job without
touching its live folders. While it is on (it is remembered between sessions):

- every app opened from the launcher saves into the project's `PlatformTest`
  folder, created when needed, in the same subfolder it would normally use:
  `Job\Table Gen` becomes `PlatformTest\Job\Table Gen`, `Data\Merge` becomes
  `PlatformTest\Data\Merge`, and so on. Inputs still come from the usual
  folders, except Table Gen's outputs: once a test run has made them, later
  steps use the `PlatformTest` copies (see below). Apps show an amber "Test run"
  line and their save dialogs start in the matching test folder;
- Run Table Gen writes to `PlatformTest\Job\Table Gen` (TABLES and JSON) and
  its `Extra Outputs` (RAW, banners, cover). In a test run, Preliminary QC
  checks those tables and that questionnaire (a finished `Job\NPA####.job` in
  the live job still wins over generated tables), the Table Merger fills in
  this wave's questionnaire from there, and the Open-End Coder reads question
  wording from whichever of the test and live questionnaires is newer;
- Table Gen's output folder is `PlatformTest\Job\Table Gen`;
- the Table Merger writes the merge, its report (`compilingReports`) and the
  archived earlier-wave copy (`surveyInput`) under `PlatformTest\Data\Merge`.
  It never overwrites the primary file (overwrite mode is switched off), and so
  never copies into the live `Data`;
- the Open-End Coder keeps its session and coded CSV in its usual OEs folder
  inside `PlatformTest`, apart from real coding;
- Auto Results saves the filled document to the template's folder inside `PlatformTest`;
- Preliminary QC writes `PlatformTest\Job\QC\<timestamp>`;
- Sample Weighting saves the weighted data, its report and the weighting setup
  (`<data>_weighting.json`) to the data's folder inside `PlatformTest`. A setup
  already saved beside the live data is read as the starting point but never
  written to.

TOMAS does not follow the switch yet. Project Startup always writes to the
project as usual.

## Build Job

**Build Job** (the WinCross job step, after Trend mapping) makes this wave's
WinCross job from the prior wave's:

1. Put the prior wave's job in this job's `Job` folder under its own name
   (e.g. `NPA3880.job`). Without one there, the client's previous job's
   `Job\*.job` is read (and left where it is).
2. It needs the trend merge's record (`Data\Merge\merge_runs\merge_*.json`,
   earlier waves' column -> this wave's) and Table Gen's
   `Job\Table Gen\*TABLES.autogen.txt` (a test run's own first).
3. `[VERSION]`, `[PREFERENCES]`, `[SIGFOOTER]`, `[SIDEBYSIDE]` and `[TITLE]`
   are kept. `[GLOSSARY]` and `[BANNERS]` are kept line for line with every
   variable the merge renamed swapped to this wave's name, all at once (Q7 ->
   Q8 and Q8 -> Q9 never chain; codes inside parentheses are never touched).
   Columns the merge only carried over are swapped too when it renamed them
   (`Q19` -> `3880_Q19` when this wave has its own q19), so old-wave lines keep
   reading them; a name the merged data does not have at all stays as it is and
   is listed.
4. `[TABLES]` follows Table Gen's question order. Each Table Gen table uses the
   prior job's matching table (same variables after the mapping; else the same
   table name, title question or first variable): its formatting, number and
   rows, with variables and the title's question number swapped and Table Gen's
   table name (`TQ3^9003 Q3. Right Direction` becomes `TQ4^9003 Q4. ...`). A
   question new this wave is Table Gen's table, at its number or the next unused
   one.
5. A prior table that matches nothing is dropped when it reads an earlier-wave
   question not mapped this wave; any other (trend tables, separators, derived
   tables such as Available Voters) stays right after the table it followed in
   the prior job, with its variables swapped.
6. The merged data's newest wave is then added to the trend tables as in
   [Trend tables](#trend-tables), labelled `PLACEHOLDER_DATE` (replace it with
   the field dates in WinCross); the older-tables checklist comes up first.
7. The job is written to `Job\NPA####.job` (an existing one is backed up to
   `Job\Backups\NPA####(BuildBackup ...).job` after a confirm). The prior job
   is moved to `Job\Backups\NPA3880(PriorJob ...).job`, and its companion
   files (`.cht`, `.css`, `.run`, ...) are renamed to this job's name unless
   that name is taken. The job's `.run` file gets `RunBoxPlainReport:1` and
   `RunBoxEnhancedReport:0` under `[MISC]` (made if missing), so Run Tables
   opens on the plain text report. A report of every table matched, new, kept and dropped
   is saved beside them (`NPA####(Build report ...).txt`).

In a test run the job and report go to `PlatformTest\Job` and the prior job
stays where it is.

Glossary `TIMESERIES (...)` lists that end at the prior job's wave are extended
to this one: `(8-11)` -> `(8-12)`, `(8,9,10,11)` -> `(8,9,10,11,12)`,
`(2-4,8-11)` -> `(2-4,8-12)` (a skipped wave stays out: `(8-11,13)`). A list
naming one wave only (`if timeseries(11) assign WEIGHT = 3880_WEIGHT`) is
wave-specific and left as it is, as is a line reading a column not asked this
wave (e.g. `qsplit`, only carried over); the report lists both kinds.

After the glossary's `DECLARE` lines, Build Job adds this wave's weight
placeholder, `if timeseries(12) assign WEIGHT = (1)` (the newest wave in the
merged data), unless the glossary already assigns that wave's `WEIGHT`.

Not done yet: this wave's own glossary lines (e.g. `if timeseries(12) assign
WEIGHT = 3887_WEIGHT`) and the new banner column.

## Trend tables

**Update Trends** (the WinCross job step's button once the job is built and its
trend tables are behind the merged data; Build Job does it too) adds this wave to the job's trend
tables, in `Job\NPA####.job` itself:

- Only tables in the job's `[TABLES]` section whose title (the line after the
  banner line) starts with `Trend Table - ` are read or changed. Every other
  table, and the rest of the job, is written back byte for byte.
- The new wave's number is the newest TIMESERIES in the merged data
  (`Data\NPA####ts*.csv`), so run the trend merge first. A box asks for the
  wave's label (as it heads the wave in each table, e.g. `OCT 27-29`).
- A table ending at the newest wave any trend table reaches gets the new wave: its
  rows copied from the last wave with positions and `NET CHANGE` formulas
  recalculated (as the Trend Table Updater window always did).
- Tables ending at an earlier wave (a question not asked every wave) are listed
  in a checklist before anything is written; a ticked one gets the new wave
  after its own last wave. Each shows why it is ticked or not, from the trend
  merge's record (`Data\Merge\merge_runs\merge_*.json`, a test run's own merge
  first): ticked when every variable its last wave reads was one of this wave's
  columns in the merge mapping (the merged data keeps this wave's names; e.g.
  `Q3: mapped this wave (confirmed, earlier waves' 3869_q3)`), unticked when the
  merge only carried the column over. A
  variable the job's glossary computes (e.g. `PID` from Q104-Q106) counts when
  every variable its most recent glossary lines read was mapped, following
  glossary variables down to data columns (`PID: computed in the glossary from
  Q104, Q105, Q106, all mapped this wave`). A variable the mapping does not list
  is checked in the merged data (answered this wave or not); one in neither is
  "can't tell" and unticked. Untick or tick, then Update Trends; Cancel changes nothing.
- `[YYYY]` archive tables are skipped. A table that already has the wave is
  left alone, so running again changes nothing.
- Before saving, the job is copied to `Job\Backups\NPA####(TrendBackup
  MM-DD-YYYY_HHMMSS).job`, beside WinCross's own AutoBackups. A popup lists
  the tables changed and those left as they were (also in the Activity log).
- Close the job in WinCross first: saving it there afterwards writes its old
  copy back over the update.
- In a test run the updated job goes to `PlatformTest\Job\NPA####.job` (a
  second test run builds on it); the live job and Backups are not touched.

## Folders the apps remember

Apps opened from the launcher remember, per project and per app, the folder you
last picked for each kind of file, and open their dialogs there next time
(stored in `%LOCALAPPDATA%\SurveyPlatform\remembered_folders.json`). Most apps
have an **Open Output Folder** button for the folder its last output went to;
the Open-End Coder has **Export Codebook** in its place (its exports all go to
the OEs folder).

## Drafting open-end code lists

First code lists are drafted inside the Open-End Coder: with no code list in
the session, **Prepare Claude Review** drafts one on this PC using each open
end's wording and lead-in question from Table Gen's questionnaire file
(`Job\Table Gen\*JSON.json`, found from the session's own job folder, or a
test run's folder). See `pipelines\open_end_coder\README.md`.

## Job steps

The launcher's one list holds the job's steps under three phase headings:

| Phase | Steps |
|---|---|
| Setup | Project Startup, Table Gen, Trend mapping, WinCross job |
| Fielding | Data, Quota check, Open ends, Preliminary QC |
| Delivery | Weighting, Auto Results, Final deliverables |

Setup runs in dependency order: **Table Gen** makes the questionnaire JSON,
**Trend mapping** (the Table Merger's trend merge) uses it to map this wave's
questions onto the earlier waves', and **WinCross job** uses that mapping. The
WinCross job step's button is **Build Job**, or **Update Trends** once the job
is built and only its trend tables are behind the merged data. A prior job
waiting in Job before the trend mapping has run shows as `-`, not To do.

Table Gen adds a fixed set of tables to every job: Region (`REGIONCODE`),
Urbanicity (`REG_URBANICITY`), General and Primary Vote History (`VF_G*` /
`VOTEHIST`, `VF_P*` / `PVOTEHIST`), Partisanship Score (`PARTISANSCORE`),
College Graduate Score (`TS_COLGRADSCR`), Interview language (`QLANG`) and
Interview type (`INTTYPE`). After a launcher run, each one whose columns are
all missing from the data is removed from the TABLES file; one missing only
some (say `VF_G2018`) is kept and the log names the missing columns. The data
checked is this wave's `Data\NPA####.csv`, else the earlier wave's file in
`Data\Merge`; with neither, all are kept and the log says so.

Tools that are not job steps are under **More tools**: the Question Browser,
and TOMAS while it is turned on. The browser workbench
(`run_survey_browser.bat`) still runs on its own but is not in the launcher.

Select a step, then use the main button (Run Startup, Run Table Gen / Build Job /
Update Trends, Add Data, Open Tool, Run QC / View QC, or Open for a check-only step) or double-click the row.
**Open Folder** opens the step's working folder.

Each step's status is read from the project's files, so nothing is ticked by
hand and it cannot drift out of date. Lines are Done, To do, Check (an input
changed after the step ran), or `-` (not used in this project); a step with no
status check (Weighting, Auto Results) shows where
its app opens. There is no suggested next step: the tools are used in no
fixed order.

| Step | Read from | Check when |
|---|---|---|
| Project Startup | Qst Final vs. `Job\Table Gen` copy (Project Startup's content comparison) | Qst holds a newer, different Final |
| Table Gen | `Job\Table Gen\*TABLES.autogen.txt` | the questionnaire changed after the tables were generated |
| Trend mapping | `Data\Merge\merge_runs`, `Data\NPA####ts*.csv`, carry-over review file | current data delivered after the last merge |
| WinCross job | `Job\NPA####.job` and any other `.job` in Job (a prior wave's job waiting for Build Job); once built, the newest TIMESERIES in the merged data vs. the newest wave its "Trend Table - " tables reach | To do: a prior job waiting after the trend mapping, or trend tables behind the data |
| Data | `Data\NPA####*.csv`, and the highest Day N in `Data\Partial\*Day N*.docx` (adding a data zip makes that day's partial) | |
| Quota check | the last quota check, `Job\.surveyplatform\quota_check.json`, saved by the daily check after Add Data and by Run Check in a Quota Checker opened from the launcher (the row updates when it closes): when it ran, quotas over or under their limits, and the base cells' open/full/over counts (To do until its columns are confirmed in the Quota Checker) | a quota over or under its limit, the check stopped, or the data file changed after it |
| Open ends | `*.oe_session.sqlite` under `Data` (read-only): latest-wave coded / total | |
| Preliminary QC | newest `Job\QC\*\prelim_qc_issues.csv` | data or job changed after the QC, or critical issues |
| Final deliverables | `Results`, `Tab`, `Cover` DOCX in the project folder | |

Running the **Data** step (Add Data) opens an "Add data files" window
(`data_intake.py`) with two boxes; drag a file from Explorer onto each, or use
Browse, then Add Files. Files are copied, never moved.

- **Field report** is copied to `Reports` as `NPA#### {Client} {District}
  MM.DD.YY` with its own extension and today's date
  (`NPA3887 Stelson PA-10 10.29.26.xlsx`); a second, different report on the
  same day gets ` (2)`. The client is the folder above the year folder; the
  district is the Final questionnaire's title-line area. Dropping a report that
  is already there (same content) does not add another copy.
- **Data zip** is copied to `Data` and unzipped there, flattening folders and
  skipping `__MACOSX` extras. Its one `.csv` becomes `NPA####.csv` and its one
  `.xlsx` becomes `NPA#### Working Codelist - Dynata.xlsx`; with several of either, none
  are renamed and the log says so. A different file already in `Data` with the
  same name is only replaced after asking. The copied zip is then removed from
  `Data` (the original is untouched); a zip that cannot be read is left there.
- **Cleaned cells**: every day's new `NPA####.csv` has each `"` and `,` removed
  from its cells, and line breaks inside a cell (including rare ones such as
  `\x85` or Word's U+2028) turned into a space, so no cell needs quoting. This
  happens right after unzipping, before the codes are cleared and the trend merge
  reruns. The file keeps its encoding and line endings; the log says how many
  cells changed.
- **Daily checks**: when the Add data window closes after bringing in a day's
  data, the launcher runs Preliminary QC (every time) and the quota check, then
  shows one "Daily checks" popup (View QC, Open Quota Checker). The quota check
  runs only once its columns are confirmed: open the Quota Checker, check its
  guesses (Review / Edit Quotas), and Run Check; that saves the column mapping,
  and later days use it (`pipelines\sample_quota_checker\quota_daily.py`, in its
  own Python process). Day 1, before that, it is skipped with a note; a confirmed
  column the new data no longer has stops it with a message instead of guessing.
- **Clear input OE codes** (a checkbox under Test run in the launcher's Survey
  box, remembered between sessions): when on, the new `NPA####.csv` has its
  open-end code columns blanked right after unzipping, before the trend merge
  reruns. Code columns are the Open-End Coder's: `c##_1`-`c##_3` (or
  `####_c##_1`-`3`) beside an open end's `q##` text column; the verbatims and
  every other column stay as they are, and the file keeps its encoding and line
  endings. The log says how many codes were cleared.
- **Trend merge**: when the zip updates `Data\NPA####.csv` and the Table
  Merger has been run before (a `Data\Merge\merge_runs\merge_*.json` exists),
  the last merge is rerun automatically (`merge_autorun.py`). The new data is
  copied over the merge's copy of the current wave, then the same
  command-line merge the Table Merger window uses runs with the previous run's
  whole column mapping pinned (`manual_only`: reviewed manual mappings plus
  exact matches), the same blocked columns, joins, row order and output, so
  the mapping set cannot drift. The previous merge input, trend file, its
  catalog and `timeseries_master.json` are first copied to
  `Data\Merge\Backups\<date_time>`. (Merges keep those two catalog files in
  `Data\Merge\Catalog` and their run records in `Data\Merge\merge_runs`; an
  older job's loose catalog files move into `Catalog` on its next merge.) If a trend file already existed, the new
  one keeps its column names and order: shared columns keep the old order, a
  column renamed by hand keeps its name when it is in the same position and
  the column count is unchanged, new columns go at the end, and missing ones
  are reported. The window and Activity log say whether the mapping stayed
  the same (or list what changed). With no earlier merge, nothing runs; see
  the next point instead. Like
  any trend merge in `Data\Merge`, the result is also copied to
  `Data\NPA####ts.csv` (after the column realignment; a different copy
  already there is backed up first).
- **First trend merge**: when the zip updates `Data\NPA####.csv`, `Data\Merge`
  exists and no merge has run yet, the new data and this survey's newest
  questionnaire file from `Job\Table Gen` are copied into `Data\Merge`
  (`merge_autorun.seed_first_merge`), beside the earlier wave's files that
  Project Startup put there. Opening the Table Merger from the launcher does
  the same (not during a test run), so a questionnaire file Table Gen made
  later is picked up. The Table Merger then opens with all four paths filled.
  A different copy already in `Data\Merge` (e.g. Day 1's data) is first backed
  up to `Data\Merge\Backups\<date_time>`; the earlier wave's files are never
  touched. Once the first merge has run, the rerun above keeps the data current.
- **Day document**: adding a zip also creates a blank
  `Data\Partial\<questionnaire name> Day N.docx`
  (`NPA3887 Stelson PA-10 Track Week 2 Day 1.docx`). N is one past the highest
  Day already in `Data\Partial` or recorded in the manifest (`partial_days`,
  which also records the date each Day was made), with variants such as
  `Day 2 SB1` counted. Every zip added gets the next Day, even a second one on
  the same day: data comes once a day per job, and tests and demos add it more
  often. Existing Day documents are never changed.

Outlook attachments cannot be dragged straight in: Outlook sends them as
virtual files rather than real ones. Instead, select the email in Outlook and
click **From Outlook (selected email)**. The window reads that email's
attachments from the Outlook already open (it never starts Outlook), skipping
pictures in the body and signatures, saves them to a temporary folder, and puts
the `.zip` in the zip box and the other file in the report box, asking which
one when there are several. Add Files then works as above. This needs classic
Outlook: the new Outlook app (`olk.exe`) does not let other programs read
emails, so with it the button says so and attachments have to be dragged to the
Desktop or a folder first.

When any packaged EXE is older than its source, the Activity log says so and
points to `rebuild_apps.bat`.

TOMAS is off by default: it is hidden from the launcher and dashboard (buttons,
panel, survey-table column, and checklist steps) and skipped by the health
check and packaged-app launch check. To turn it on, add this to the
machine-local `survey_tool_config.json`:

```json
{"features": {"tomas": true}}
```

or set `SURVEYPLATFORM_TOMAS=1` for one session. The TOMAS code and its tests
are unchanged, and `rebuild_apps.bat` rebuilds it only when named.

## Launch

Run:

```bat
SurveyPlatform\run_survey_ops_lite.bat
```

An initial project can also be supplied from the command line:

```powershell
py -3 .\survey_ops_lite.py --survey-id NPA3827 --project-root "C:\path\to\NPA3827 Benchmark"
```

## Project Model

The selected archive survey folder is the operational project root. The
launcher does not copy files into `workspace` or `lite_workspace`.

Run `Project Startup` once after selecting a new project. It creates only the
missing folders in this layout:

```text
<project root>\
  Data\
    Partial\
      Banners\
      OEs\
      Results\
  Job\
    Table Gen\
  Reports\
```

When the client has an earlier job (found the same way as the prior cover,
below, but only inside a client folder of the archive: its year folders, or
the job's sibling folders for a client without them, such as
`Gallego\NPA3889` or `House Majority PAC\TX-15\NPA3879`), Project Startup
also creates `Data\Merge` for the trend merge and copies the earlier wave's
merge inputs into it (copied, so the earlier job keeps them): its Table Gen
questionnaire JSON (`Job\Table Gen\*JSON.json`, newest if several) and its
sample-balanced trend file (`NPA####tsSB.csv`, else its one other
`NPA####ts...sb` file such as `NPA3864tsRRsb.csv`, ignoring backups; with
several candidates none is copied and the log says so). This only happens when
startup creates the folder, and never overwrites a file. Until the first merge runs, the
step list's Trend mapping line is then To do ("Trend merge not run yet
(earlier job: ...)") instead of `-`.

Existing folders and their contents are preserved. A job that already keeps its
open ends in `Data\Partial\Open Ends` keeps using it; no empty `OEs` folder is
added beside it. Project Startup recursively
searches `Qst` for DOCX filenames whose stem ends in `Final`, optionally followed by
a date (`Final 10.19.26`, `FINAL 9.30.26`, `Final 10-19-2026`), skips Spanish
versions, selects the most
recently modified match, and copies it into `Job\Table Gen`. It updates an older
copy, leaves an identical copy alone, and does not overwrite a newer differing
Table Gen copy.

When run from the launcher, Project Startup also saves that questionnaire as
PDF with Word's own PDF export (the same as Word's Save as PDF, which made most
existing questionnaire PDFs; Acrobat is not needed). The PDF goes beside the
Final DOCX in `Qst` with the same name, because the launcher's WinCross pairs a
DOCX with the same-named PDF in `Qst`. It is also copied beside the Table Gen
DOCX when that copy is the same questionnaire. An existing PDF is never
replaced; one older than its DOCX is reported in the log so it can be re-saved.

Using that Final questionnaire's name with `Final` and any date after it
removed (`NPA3887 Stelson PA-10 Track Week 2 Final 10.19.26` becomes
`NPA3887 Stelson PA-10 Track Week 2`), Project Startup also adds five Word
documents to the project root: blank `<name> Tab.docx` and `<name> Trend
Tables.docx`; `<name> Cover.docx`, copied from the client's previous job (see
below); `<name> Trend Marginals.docx`, made from
`templates\Trend Marginals Template.docx` with its `XX-NN` title set to the
questionnaire's area; and `<name> Results.docx`, which starts as a copy of the
Final questionnaire. The area is the last field of the questionnaire's title
line, the one starting with the survey ID: a district such as `PA-10`, or a
state or city such as `Illinois` or `Providence, RI`. If there is no such line,
`XX-NN` is left in; if the template is missing, Trend Marginals starts blank. A
document that already exists is never overwritten, and none are created when
no Final questionnaire is found.

The Cover is copied from the most recent earlier job for the same client: the
hand-made `<name> Cover.docx` in that job's project root (drafts such as
`Cover DRAFT` and Table Gen's `COVER.autogen.docx` are not used). Startup looks
at the sibling job folders first (`Stelson\2026\NPA3880 Track Week 3` for
NPA3887), then widens one level at a time up to the client folder above the
year folders, so the first job of a year uses last year's cover and
`Bean\2026\General` finds `Bean\2026\Primary`. At each level the highest NPA
number below the current job with a cover wins. A job not inside a year folder
only searches its sibling folders, since the folders above it hold other
clients' jobs. With no earlier cover, Cover starts from
`templates\NPAXXXX Generic Cover.docx` with `NPAXXXX` set to the survey ID;
NAME, LOCATION, MONTH YEAR and the OVERVIEW are left for the analyst (blank if
the template is missing). The launcher log names the cover that was copied.

The copied cover is then marked up for the new survey (`cover_prep.py`), on its
first two pages only: every `NPA####` becomes the new survey ID, and these are
highlighted in yellow for the analyst to update: dates (`OCTOBER 13-15, 2026`,
`SEPTEMBER 29-OCTOBER 1, 2026`, `JULY 2026`); every other number in page 2's
first paragraph (sample size, mode percentages, ...); the margin of error
before "percentage points" in the second paragraph; and, in the last
paragraph, "weighted by ..." up to "to better reflect". Text is otherwise
unchanged. If the cover's page 2 does not have the usual paragraphs, only page
1 is updated and the log says so. A test
project inside a real job, such as `NPA3887 Track Week 2\Job\OG Clean\NPA3887pt`,
searches from the enclosing job folder, so it gets the same prior cover.

When the launcher runs Project Startup and has just created the Results copy,
it opens that copy in a separate hidden Word, runs the `Normal.dotm` macro
`EmptyResults_Safe_v2_Silent`, saves and closes it. The macro must not show
dialogs (Word is hidden, so a message box would hang startup), which is why
startup does not call `EmptyResults_Safe_v2` itself: that one ends with a
`MsgBox`. Add the silent variant to the same module as `EmptyResults_Safe_v2`:

```vb
Public Sub EmptyResults_Safe_v2_Silent()
    Dim prevScreen As Boolean
    prevScreen = Application.ScreenUpdating
    Application.ScreenUpdating = False
    On Error GoTo Fail

    ReplaceParagraphCodeTokens ActiveDocument
    ReplaceNumericOnlyTableCells ActiveDocument

    Application.ScreenUpdating = prevScreen
    Exit Sub

Fail:
    Application.ScreenUpdating = prevScreen
    Err.Raise Err.Number, "EmptyResults_Safe_v2_Silent", Err.Description
End Sub
```

`ReplaceParagraphCodeTokens` should skip the project header line (the one that
starts with the survey ID, such as `NPA3887<tab>October 20-22, 2026<tab>PA-10`),
or its date and district are emptied too. Add
`If IsProjectHeaderLine(Left$(bodyText, tabPos - 1)) Then GoTo NextParagraph`
after the first-tab check, with a small `IsProjectHeaderLine` function that
tests the text before the tab against `^\s*NPA\d+`.

If the macro is missing or Word fails, the Results copy is left as the
questionnaire and the launcher log says why. Startup never quits a Word you
already have open, and an existing Results document is not touched.
`run_project_startup(..., use_word=False)`, the default for scripts and tests,
skips Word entirely (no PDF and no Results emptying).

The launcher searches `<project root>\Qst` for questionnaire DOCX/PDF pairs
and preloads WinCross to write RAW, JSON, TABLES, BANNERS, and COVER outputs to
`Job\Table Gen`. Standalone WinCross launches retain the legacy behavior of
writing outputs beside the questionnaire. WinCross and the Data-based tools no
longer create the shared project folders themselves; they prompt for Project
Startup when a required folder is missing.

Other tools reuse existing archive conventions when present:

- Auto Results prefers `Data\Partial\Results` or `Data\Partial Data\Results`.
- Open-End Coder prefers existing `Open Ends` or `OEs` folders. It creates a
  project-local `*.oe_session.sqlite` database there, preserves assignments by
  `Survnum` (or another confirmed unique key), and exports a new
  coded CSV without modifying the imported datafile: by default
  `Data\<data name>-OEcoded.csv` (`NPA3887.csv` -> `Data\NPA3887-OEcoded.csv`).
  Export Codebook defaults to `Data\NPA#### Working Codelist - OG.xlsx`, named
  by the job number alone (no `ts` or `PT`), beside the vendor's `... - Dynata`
  one. The other open-end outputs
  (WinCross table, audit) stay in `Data\Partial\OEs`.
- Sample Weighting reads the merged `Data\NPA####ts.csv`, or its coded copy
  `NPA####ts-OEcoded.csv` when that is newer (starting from the plain file's
  saved setup). A weighted, OE-coded or backup copy (`_weighted`, `-OEcoded`,
  `backup`, `_bak`) is never taken as the merged trend file.
- Table Merger and Quota Checker use `Data` as their working location.
- Trend tables update `Job\NPA####.job` (see [Trend tables](#trend-tables)).
- TOMAS uses `Qst\Spanish Ver`.

Every launched tool receives the survey ID, project root, and selected work
folder through a small environment contract. File dialogs begin in that work
folder, but the launcher does not guess input files. Explicit selections and
tool-specific saved pairings remain authoritative. When Table Merger is opened
from the launcher, globally saved input paths from another project are cleared
so they cannot be merged accidentally.

## State

A portable project manifest is written only after a tool is launched:

```text
<project root>\Job\.surveyplatform\project.json
```

It stores relative tool folders and launch timestamps. Recent-project history
and window state stay in the machine-local ignored file
`survey_launcher_settings.json`.

## Boundary

The launcher owns survey identity, project-root validation, project startup,
recent projects, and process launching. Merge mapping, table
generation, quota editing, result alignment, open-end coding, and translation
remain in separate GUIs.

## Acceptance Check

`run_acceptance_smoke.bat` exercises the launcher and major data contracts with
the repo-owned synthetic `NPA9999 Acceptance` fixture. The default run never
opens GUIs or touches archive projects. Use `--gui-smoke` after rebuilding EXEs
to add a packaged-startup check. Timestamped outputs and both text and JSON
reports are written under the ignored `acceptance_runs` folder.
