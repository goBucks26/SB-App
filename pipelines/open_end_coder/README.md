# Record-Level Open-End Coder

The production Open-End Coder assigns final codes to specific respondent rows
using `Survnum` or another user-confirmed unique key. The imported survey file
is read-only. The primary output is a new `Data\<data name>-OEcoded.csv` with only the
applicable `cN_1..3` values changed.

## Project State

Each project uses one `*.oe_session.sqlite` database. It stores:

- imported datafile history and fingerprints
- detected `qN`/`qNoe` questions and `cN_1..3` code slots
- record-specific ordered code assignments
- category labels, supercategories, direction, source, and active status
- flags, notes, review status, and an audit log

Daily appended data can be imported into the same session. Existing overrides
are preserved by record key. Each import is matched by the selected unique key
and question, normally `Survnum` plus `qN`.

In trended (`ts`) files `Survnum` restarts every wave, so when the file has a
`Timeseries` column the record key is the pair `Timeseries + Survnum` (shown as
`2|1002` for survnum 1002 in wave 2). The pair must be unique; the same survnum
in different waves is expected. A session saved with a plain `Survnum` key is
converted on its next import using each response's stored wave, so earlier
overrides stay with the same respondent.

Prior waves are read-only. Only the latest `Timeseries` can be coded, reset, or
changed by bulk actions; the response list shows the latest wave. For a
correction, click **Unlock Prior Waves...** and give a reason: the list then
shows every wave until **Lock Prior Waves** is clicked or the session is
reopened. Unlocking and relocking are recorded in the audit log. The browser
workbench lists the latest wave by default and shows prior waves read-only.

The first imported file is the session baseline, so all of its responses are
marked **New**. On later cumulative imports:

- **New** means that record/question pair did not exist in the prior import.
- **Source changed** means its verbatim or supplied `cN_1..3` codes changed.
- **Existing** means the source response is unchanged.

**New or changed** is the default Code Responses queue. **All active** remains
available for reviewing the complete current file. A user override is never
silently replaced by a new source value; the response is flagged when its
source changes so the coder can review it.

## Views

1. **Code Responses** is the primary workspace. Codes are assigned in slot
   order to one respondent record at a time. **Save Assignment** saves the
   record's codes, flag and note, then moves to the next Pending record (the
   next one below in the list, else the first above; with none in the current
   filters it switches to the Pending filter; with none left it stays put).
2. **Codebook** manages category labels and supercategory grouping as secondary
   metadata. Renaming a category does not alter respondent assignments.
   **Import Codes...** (in Project Inputs) takes a working code list
   (`.xlsx`/`.xlsm`/`.csv`, every question) or an existing WinCross open-end
   table (`.txt`, into the question shown on this tab). It fills blank labels,
   supercategories and directions and keeps differing nonblank ones, listing
   them in its report; **Overwrite These** in the report imports the same file
   again replacing them, every replacement shown and audited.
   **Clean Up Others** removes a code (the one selected here) from this
   question's latest-wave records only when another final code remains, leaving
   code-only records unchanged.
   **Clear Blank Codes** drops the question's codes that have no label and no
   responses (assigned or in the imported data), after a confirmation; 97-99
   are kept and no code is renumbered.
3. **Review & Export** shows completion (refreshed whenever the tab opens).
   **Export** writes the coded CSV, the formatted WinCross open-end table and
   the coding audit in one go; **Export Codebook** writes the code list
   workbook. Every open-end output goes to the job's `Data\Partial\OEs` folder
   (with the session and the Claude review folders); only the survey data and
   the preliminary and working code lists stay where they are.

The WinCross export is generated from effective record assignments and current
codebook metadata. It includes user codes, edited category labels,
supercategory `NET` groups, and positive/negative summary lines. Used codes
without labels are clearly marked in the output and reported after export.
Codes sharing the same label, supercategory, and direction are rendered on one
multi-code category line such as `Reproductive rights^(103,104)^NS,SK`.
The `OTHER` supercategory is retained at the bottom with `RL`, followed by
ungrouped `None` and `Don't know` categories with `RL` when present.

## Launch

Use `Launch_OE_Codebook_GUI.bat` or select **Open-End Coder** in the Survey
Launcher. The launcher passes the survey ID, project root, and preferred Open
Ends working folder to the app: an existing `Data\Partial\Open Ends` or `OEs`
folder, a session already in `Data`, or else a new `Data\Partial\OEs`.

The former aggregated codebook editor remains available through
`Launch_OE_Codebook_Legacy_GUI.bat`.

## Drafting a first code list (experimental)

For a question not fielded before, `oe_codelist_embed.draft_code_list` drafts a
preliminary code list, with related codes grouped under NETs, for an analyst to
review. Everything runs on this PC; no responses are sent anywhere.

1. Non-answers go to the house codes (have not heard enough, nothing, don't know).
   "I don't know much about her" is Don't know (99). Jobs differ on "have not
   heard anything": by default it is 96, or 97 when it answers a "what are you
   hearing...?" question. Set `"not_heard": "97"` (or `"96"`, `"99"`) in the
   spec's options to file every not-heard answer under the job's code. The
   Stelson tracks use 97 and keep 96 free for a theme. The Open-End Coder
   works this out from the job's code list: a 96 labelled "Have not heard..."
   means the job uses 96; otherwise (no list yet, or 96 is a theme) it is 97. A remark beside the
   non-answer keeps the response a real answer ("not hearing anything good",
   "I don't hear anything, but I know she lies").
2. Words and phrases used by several responses become candidate codes; words
   that only echo the question ("supported", "crypto" for "cryptocurrency") are ignored.
3. A small local sentence-embedding model (`BAAI/bge-small-en-v1.5`, about
   65 MB, run through `fastembed`) then:
   - drops candidates whose responses do not agree in meaning ("never", "instead");
   - merges codes that say the same thing in different words, comparing codes on
     what sets them apart (every answer shares the question's topic);
   - files leftover responses under the closest code;
   - names each code with a short, typical clause ("He is too old" -> "Too old"),
     skipping clauses that only repeat the question; codes that end up with the
     same name are merged;
   - groups related codes under NETs, named after the most central code.

Granularity is a choice, not a fixed answer:

| detail | about | use |
|---|---|---|
| `broad` | 12 codes | a quick first look; never forces unrelated codes together, so it may stop above 12 |
| `standard` | 25 codes | a preliminary list |
| `fine` | 40 codes | closer to a working list |

The knobs underneath can be set directly: `target_codes` (about how many codes),
`relative_merge` (how alike codes must be to merge, instead of a target),
`min_count` (smallest code) and `net` (how alike codes must be to share a NET;
`None` for no NETs). With `draft_keywords_by_meaning_house`, codes that closely
match a past analyst label take the house wording.

Direction from the lead-in question: many open ends follow a closed question
("Has what you have been hearing about X been mostly positive, mostly negative,
or a mix?", approve/disapprove, more/less favorable, or a ballot).
`oe_lead_in.find_lead_in` finds it from the open end's skip instruction
("[IF Q7=1-3]") or the question just before, and gives each respondent's
direction (positive / negative / mixed) or ballot side (the candidate chosen).
Passing those as `leads` to `draft_code_list` splits codes that clearly come
from both sides, as analysts code "good on X" apart from "bad on X": "He wants
to defund the police" becomes a negative code and a positive "He supports law
enforcement". "Mixed" respondents join the side their answer is closer to.
Each split code records its side in `lead`, and the two halves sit under a NET
named after the topic. On 16 recent questions with a varying direction, this
raised the share of a code's responses on one side from 76% to 91% (analysts'
codes: 87%), at the cost of a few more codes.

Some remarks are coded the same whoever makes them ("Republican", "Lowering
taxes", "Seen ads"). Tests against the analysts' coding showed that neither
meaning nor tone reliably spots these: splitting matched the analysts' choice
78% of the time, and those tests did worse. So
`draft_code_list_with_house_lead` keeps a code whole only when its name nearly
matches a past analyst code that drew evenly from both sides (learned at run
time from the coded jobs, so it grows with the corpus). The rest split, with
both halves side by side, so a wrong split is a one-step merge for the reviewer.

Remarks you know are never split go in `oe_never_split.txt` (one per line,
alternatives separated by `|`, a `!word` that must not appear, `#` for notes),
for example `lowering taxes !rich | tax cuts !rich`, `republican`, `seen ads | commercials`.
A listed remark matches a code when its words are all in the code's label or in
at least half of its responses, with loose word forms ("lowered taxes" matches,
"raised taxes" does not). Both lead-in drafters read it on every run.
Open ends asked of one side only (such as "[IF Q8=2]") are left as they are.

The model downloads once into `SurveyPlatform/.models` (git-ignored). Embeddings
are cached in `corpus/oe/embeddings` (git-ignored client data). The same model
runs in a browser through transformers.js. Drafting 150 responses takes about
3 seconds, plus about 1.5 seconds to load the model.

Known limits: without a lead-in question the model is weak on stance and
negation ("would benefit the economy" can collect "I don't see how it would
benefit the economy"), some labels need the reviewer's pen, and small samples
give codes of 3 responses.

To draft a job's open ends into a review workbook (a code list sheet and a
responses sheet per question, codes 96-99 standard), describe the data file, the
open ends and their lead-ins in a small JSON spec (see the docstring) and run:

```bash
py -3 oe_draft_codelist.py ../../workspace/NPA3887/oe_draft_spec.json
```

Only the respondent ID, the verbatims and the lead-in answers are read. Keep the
spec and the workbook in the git-ignored `workspace/` folder. House code lists in
long-running tracks are fine-grained (NPA3887 week 2: 90 codes per question), so
`"detail": "fine", "options": {"target_codes": 60}` suited it better than the
standard 25. Adding `"bundle": 0.5` merges finished codes whose responses are
about the same thing ("Lot of negative ads online" + "Smear campaign on
everybody"), only within the same side of the lead-in; the bundle keeps its
largest code's name and the code list's "Bundled from" column shows what went in.
If the workbook is open in Excel, the runner saves beside it with the time added.

### Review checks on the draft

Before the review, `oe_draft_qa.py` checks the draft on this PC and adds a
`q14 QA` sheet per question, a **Coherence** and **QA flags** column on the code
list, and a **QA check** column on the responses. The checks flag; they never
recode. Each was measured against the analysts' codes on NPA3887pt first:

- **98 rescue:** responses left in Other that share an idea (3 or more) become a
  new, flagged code ("Not any good"). Moving single Other responses into the
  nearest existing code was right about 1 time in 9, so that is not done.
- **Mixed themes:** codes of 5% or more of responses that hold together less
  well than the question's typical code, and the loosest tenth of all codes, are
  flagged with a suggested two-way split ("Horrible ads": "His awful ads" /
  "He lies"). 12 of 16 flagged codes were mixed by the analysts' codes.
- **Direction pairs:** every +/- pair is listed with how alike its halves are;
  halves alike enough to be one remark are flagged.
- **Lead-in contradictions:** a response on the other side of the lead-in from
  the rest of its code is flagged; about 3 in 4 flagged were miscoded.
- **Fit:** the tenth of responses furthest from their code are flagged.

Set `"qa": false` in the spec's options to leave the checks out.

### Reviewing with Claude Code (/oe-review)

The `/oe-review` skill (`.claude/skills/oe-review`) does the qualitative pass
in Claude Code, under the house rules in `oe_review_rules.md`, with
`oe_llm_review.py` handling the files and checks:

- **Day 1 (from scratch):** `export` the draft workbook, review and recode
  every response, `build` (refuses incomplete or invalid coding), then import
  with `oe_review_import.py --session` so the list becomes the job's code list.
- **Day 2 onward:** import the cumulative data into the job's Open-End Coder
  session, then `continue` exports the current list (with uses and examples)
  and only the uncoded responses. A preliminary list made by hand, for example
  for a new wave of a track, is loaded with `--codelist`. The list is
  append-only: `build` refuses a removed or renumbered code, numbers new codes
  after the highest, and changes a label or NET only with `--accept-changes`.
  The import writes today's responses only.
- `score` compares a draft or review with analyst-coded data, for testing.

In the Open-End Coder, **Prepare Claude Review** does the export step for you
(`oe_gui_review.py`): with no code list in the session it drafts one from
scratch on this PC, with each question's wording and lead-in split from the
job's Table Gen questionnaire (`Job\Table Gen\*JSON.json` in the job folder
above the session or its data file, or beside the session in a test run; the
session's saved project folder is not used, since it is whichever job the
launcher last opened it with); with one (an earlier day, or a preliminary list loaded with
**Import Codes...**) it prepares only the uncoded responses, reused codes keeping
their numbers. It first asks which questions to prepare (all, or some: those
picked must all have a code list or all lack one; `prepare --questions Q12,Q14`
on the command line). With **Recheck** ticked, a code held by more than 9% of
a question's respondents is flagged for a split review automatically, once
(its Codebook note starts "Auto:"; after a review, or once you untick its
flag in the Codebook, it is not flagged again).
It copies one `/oe-review "<folder>"` line to paste into Claude
Code, or runs it with **Run with Claude** when the Claude Code command-line
tool is installed; the skill imports the result into the session. The run is
told the click is the go-ahead to build and import without asking (nobody can
answer a question in it). When it ends, the window checks the review folder:
if Claude coded every question but did not import (no import report), it says
so and offers to build and import it there and then. **Import a Finished
Workbook...** brings any finished review (also a browser review) in.
The review folders go in `OE review` beside the session.

### Bringing a review back in

After an analyst or Claude in the browser reviews the draft, import the review
workbook. It needs, per question, a `Q14 final list` sheet (columns Code, Label,
NET; NET rows and notes are skipped) and a `Q14 recoded` sheet (survnum,
Verbatim, New c14_1..3):

```bash
py -3 oe_review_import.py review.xlsx --out ../../workspace/NPA3887 [--session path.oe_session.sqlite]
```

It checks the workbook (codes not on the list, more than 3 codes, duplicate or
missing survnums, missing or shared labels, 96/97/99 given beside other codes,
and with `--unused-codes 96` any use of a code the job does not use) and writes a codelist CSV the
Open-End Coder's codelist import reads, an assignments CSV and a report. With
`--session` it also writes the codes, NETs (NET names with Positive/Negative
set the +/- direction) and respondents' codes into an Open-End Coder session,
matched by survnum in the latest wave after checking the verbatim. Responses an
that already have codes (in the data file or set in the coder) are kept unless `--overwrite-coded` is given; every
change is in the session's audit log.

Supporting modules:

- `oe_codelist_draft.py`: text handling, non-answer rules, word-based drafters.
- `oe_codelist_kb.py`: knowledge learned from past analyst coding.
- `oe_embeddings.py`: local embedding and cache.
- `oe_lead_in.py`: the lead-in question and each respondent's direction or side.
- `oe_never_split.txt`: the editable list of remarks never split by side.
- `oe_draft_codelist.py` / `oe_review_import.py`: draft a job into a review workbook; bring a review back.
- `oe_eval_corpus.py`: builds `corpus/oe/*.json` from analyst-coded archive jobs (read-only).
- `oe_codelist_eval.py`: scores drafters. Past analyst lists are guiding examples,
  not the target, so it reports measures that need no answer key (share coded,
  how tightly codes hold together, how distinct they are) next to how many of
  the analysts' main themes appear.

```bash
py -3 oe_codelist_eval.py code_list_broad code_list_standard code_list_fine --sample 150
```
