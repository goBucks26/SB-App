# Sheet Merge GUI Quickstart

This app merges rows from a **secondary** survey sheet into a **primary** survey sheet using a join key and column mapping.
The primary file remains the schema authority: output columns follow the
primary/current file first. On the **Settings** tab, **Row order** controls whether
primary rows or secondary rows appear first.

## 1. Launch

From the repo-local pipeline folder:

```powershell
cd .\pipelines\table_merger
.\open_sheet_merge_gui.bat
```

Launcher behavior:

- if `dist\sheet_merge_gui.exe` exists, it opens that EXE
- otherwise it falls back to `sheetMerging_gui.py`

## 2. Basic Workflow

The window has two tabs. **Run Merge** holds the files, the column mapping
table and the merge buttons (Run Merge, Open Output Folder);
**Settings** holds the sheets and join keys, question matching (survey JSON
files, similarity threshold and policy), the other merge options and **Save
Defaults**.

1. On **Run Merge**, set the **Primary** file (CSV/XLSX).
2. Set the **Secondary** file (CSV/XLSX).
3. Click **Refresh Sheets/Columns**.
4. Check on **Settings** (usually already right):
   - **Primary sheet** / **Secondary sheet** (for XLSX)
   - **Primary join** / **Secondary join** (usually `survnum` or `respondent_id`)
5. Back on **Run Merge**, click **Auto Fill**.
6. Optional: adjust mapping rows manually.
7. Click **Run Merge**.

When a base question such as `q14` is mapped to `q7`, matching `q14a` and
`q14b` columns automatically follow to `q7a` and `q7b`. A companion row that
you map manually or clear remains under your control.

Every merge saves its mapping (`merge_runs\merge_*.json` beside the output).
When the window opens on a job that has merged the same secondary file before,
the mapping table starts from that merge's mapping: its reviewed rows and
blocked columns, with new columns left to Auto Fill's suggestions. There is no
mapping file to save or load by hand.

**Run Merge** checks the merge first, without writing anything. When all is
well it goes straight on. When there are duplicate respondent IDs, primary
columns left unmapped (blank for the earlier wave's rows) or secondary columns
left unused (added as extra columns), it lists them and asks before merging.
Columns already scoped to an earlier survey (`3778_q1`) and `timeseries` are
expected and not listed.

The mapping table is authoritative when you run the merge. Any row
left blank stays unmapped; its secondary column is preserved separately using
the secondary survey prefix instead of filling the blank primary column.

## 3. JSON/Semantic Matching (Optional but Recommended)

For question-aware mapping and JSON previews, set:

- **Primary survey JSON**
- **Secondary survey JSON**

Then:

- Use **Auto Fill** for semantic mapping
- Use **Preview JSON** to read every mapped question's wording side by side; with
  a row selected, the window opens scrolled to that question (highlighted)

For battery questions, semantic matching is item-focused. A shared lead-in and
response scale can support a match, but cannot make different battery
statements map to one another.

Columns carried forward from older waves (such as `3869_q3` in a trend file)
are scored against that older survey's own questionnaire. Its JSON is looked
for in an `NPA_Surveys\NPA####` folder, then beside the two JSONs above, then
in the client's archive job folders (`<client>\<year>\NPA####...\Job\Table
Gen\*JSON.json`). So a question the last wave dropped but this wave brought
back, like NPA3887's motivation question, maps to the older wave's column
instead of whatever the last wave numbered the same. Surveys from before the
platform have no JSON and still need manual mapping.

Ballot follow-up columns (`qNwa`, `qNwb`, also prefixed ones like
`3869_q22wa`) are never matched by name. After the questions are mapped, each
follows its base question: if `q7 <- q6`, then `q7wa <- q6wa` and
`q7wb <- q6wb` (method `auto_w_follow`). A manual mapping for a w column is
kept; with its base unmapped, the w column is left unmapped.

Unmapped columns from the earlier wave's file are carried forward. Only
question variables (`qN`, `qNwa`/`qNwb`, `qNoth1`, `cN_#`) and `timeseries`
get its survey prefix (`3880_q21wa`); sample and file fields such as `qsplit`,
`sfilenum`, `SB` or the weights keep their own names, unless that name is
already used by the current wave, in which case they are prefixed too. Columns
already carrying a prefix (`3880_WEIGHT`, `3801_num_ab`) are left as they are.
Non-question columns come first, then each survey's tagged columns, newest
first; within the earlier wave's own block, its `qNwa`/`qNwb` columns come
last (`... 3880_q21, 3880_WEIGHT, 3880_q19wa, 3880_q19wb, 3869_...`).

A trend merge whose output is in `Data\Merge` (`Data\Merge\NPA####ts.csv`) is
also copied to the project's main `Data` folder under the same name. A
different `Data\NPA####ts.csv` already there is first backed up to
`Data\Merge\Backups\<date_time>\Data_NPA####ts.csv`.

If JSON files are not set, Auto Fill still works in non-semantic mode.

## 4. Output Behavior

- **new_file** mode: writes a new merged file.
- **overwrite** mode: writes back to the primary file.
- **Row order**: defaults to `secondary_first`, so older secondary rows appear
  above the current primary delivery. Select `primary_first` when needed.

You can change these on the **Settings** tab before running.

- **TIMESERIES**: a trend merge numbers each wave in a `timeseries` column. When
  the secondary has none (a trend file without it, or the first merge onto an
  earlier survey's benchmark such as `NPA3778SB.csv`), all its rows become wave
  1 and this survey wave 2. Two files of the same survey are not a trend merge
  and get no `timeseries` column.

### Combined Demographics carry-over

After a timeseries merge (a new wave stacked onto `NPA####ts`), the app looks
for the previous wave's WinCross job (`<previous project>\Job\NPA####.job`) and
writes two review files next to the merged output:

- `<output>_carryover_combined_demos.txt`: the previous job's Combined
  Demographics table(s), copied verbatim except for variables the merge mapped
  to a new column name.
- `<output>_carryover_report.md`: every variable and code checked against the
  merged data by wave, with Major/Minor issues marked for human review (for
  example a variable blank for a whole wave, or not asked in the new wave).

Nothing is pasted into a job automatically; review the report, then copy the
table into the new job.

### Sample append (replaces per-project R append scripts)

`sample_append.py` fills data columns from a sample file by ID, for the latest
wave only unless told otherwise, and writes `<data stem>_append.csv`:

```powershell
py -3 sample_append.py "..\Data\NPA3857ts.csv" "..\Sample\NPA3857 Sample wCSM.csv" --column Bohannan_CSM_2026=csm_score
```

- ID columns that differ only by underscores/case are matched automatically
  (`voterbaseid` = `voterbase_id`); otherwise pass `--data-key`/`--sample-key`.
- The input file is never changed and every other value is copied as text.
- An existing output is moved to `Data\Backups\<name>.<timestamp>.csv` first.
- A sample ID repeated with different values stops the run if a respondent has it.
- In trended data the data ID must be unique within each filled wave, and
  `survnum`-style IDs (which restart every wave) can fill only one wave at a time.
- `<output>_report.md` lists matched/unmatched IDs and values changed.

Checked against the NPA3857 CSM append: the same 600 wave-11 respondents and
589 changed values as the R script, without its side effects (renamed ID
column, `csm_score.x`) and with the sample's full precision.

## 5. Troubleshooting

### Auto Fill crash or app closes unexpectedly

Check:

- `pipelines\table_merger\dist\sheet_merge_gui_errors.log`
- `%TEMP%\sheet_merge_gui_faulthandler.log`

### If GUI does not open

Rebuild EXE:

```powershell
cd .\pipelines\table_merger
.\build_gui_exe.bat
```

### Run from source (fallback)

```powershell
cd .\pipelines\table_merger
.\run_sheetMerging_gui.ps1
```

## 6. Recommended Daily Use

Use the repo-local launcher every time:

```powershell
.\pipelines\table_merger\open_sheet_merge_gui.bat
```

It uses the local `dist\sheet_merge_gui.exe` when present and falls back to source otherwise.
