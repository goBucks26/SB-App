from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest
import uuid

from sheetMerging_gui import (
    SheetMergeGUI,
    _dialog_initial_directory,
    _record_folders,
    _scoped_launch_path,
    merge_check_issues,
    merge_records_folder,
    preview_block_line,
    test_table_gen_json,
)
from sheet_merge_core import MergeOptions, latest_merge_run, previous_merge_mapping


class _FakeVar:
    def __init__(self, value: str) -> None:
        self.value = value

    def get(self) -> str:
        return self.value


class _FakeMappingTree:
    def __init__(self, rows: dict[str, tuple[str, str, str]]) -> None:
        self.rows = dict(rows)

    def get_children(self, _item: str = "") -> tuple[str, ...]:
        return tuple(self.rows)

    def item(self, row_id: str, option: str | None = None, **kwargs):
        if "values" in kwargs:
            self.rows[row_id] = tuple(kwargs["values"])
        if option == "values":
            return self.rows[row_id]
        return {"values": self.rows[row_id]}


class SheetMergingGuiTests(unittest.TestCase):
    def _tmpdir(self):
        root = Path(__file__).resolve().parents[2] / ".tmp_tests" / "table_merger"
        root.mkdir(parents=True, exist_ok=True)
        path = root / f"case_{uuid.uuid4().hex}"
        path.mkdir(parents=True, exist_ok=False)
        return path

    def _parse(self, lines: list[str]) -> dict[str, str]:
        gui = SheetMergeGUI.__new__(SheetMergeGUI)
        return gui._parse_repo_link_write_summary(lines)

    def test_launcher_context_discards_saved_paths_from_another_project(self) -> None:
        project = self._tmpdir()
        data = project / "Data"
        data.mkdir()
        current = data / "current.csv"
        outside = project.parent / "other-project.csv"

        self.assertEqual(_scoped_launch_path(str(current), project), str(current))
        self.assertEqual(_scoped_launch_path(str(outside), project), "")
        self.assertEqual(_dialog_initial_directory("", data), str(data.resolve()))

    def test_test_run_uses_this_waves_questionnaire_from_the_test_table_gen_run(self) -> None:
        test_dir = self._tmpdir() / "PlatformTest"
        self.assertIsNone(test_table_gen_json(test_dir, "NPA3889"))  # no test Table Gen run
        self.assertIsNone(test_table_gen_json(None, "NPA3889"))
        extra = test_dir / "Job" / "Table Gen" / "Extra Outputs"
        extra.mkdir(parents=True)
        (extra / "NPA3880 Week 1 FinalJSON.json").write_text("{}", encoding="utf-8")  # another survey's
        mine = extra / "NPA3889 Week 2 FinalJSON.json"
        mine.write_text("{}", encoding="utf-8")
        self.assertEqual(test_table_gen_json(test_dir, "NPA3889"), mine)
        self.assertIsNone(test_table_gen_json(test_dir, ""))

    def test_reports_and_archived_inputs_go_to_data_merge(self) -> None:
        project = self._tmpdir()
        merge = project / "Data" / "Merge"
        merge.mkdir(parents=True)
        output = merge / "NPA9999ts.csv"
        test_folder = project / "PlatformTest" / "Data" / "Merge"

        self.assertEqual(merge_records_folder(project, output, None), merge)
        self.assertEqual(merge_records_folder(project, output, test_folder), test_folder)
        elsewhere = self._tmpdir() / "out.csv"
        self.assertEqual(merge_records_folder(None, elsewhere, None), elsewhere.parent)
        self.assertEqual(merge_records_folder(self._tmpdir(), elsewhere, None), elsewhere.parent)  # no Data\Merge
        self.assertEqual(_record_folders(merge), {"report_dir": merge / "compilingReports", "archive_dir": merge / "surveyInput"})
        self.assertEqual(_record_folders(None), {})

    def test_ab_companions_update_after_base_mapping_changes(self) -> None:
        gui = SheetMergeGUI.__new__(SheetMergeGUI)
        gui.primary_cols = ["id", "q14a", "q14b", "q14"]
        gui.secondary_cols = ["sid", "q7a", "q7b", "q7", "q8a", "q8b", "q8"]
        gui.primary_join_var = _FakeVar("id")
        gui.secondary_join_var = _FakeVar("sid")
        gui.mapping_tree = _FakeMappingTree(
            {
                "join": ("id", "sid", "join"),
                "a": ("q14a", "q7a", "auto_ab_follow"),
                "b": ("q14b", "", "blocked"),
                "base": ("q14", "q8", "manual"),
            }
        )

        changed = gui._apply_ab_dependent_mapping_to_table()

        self.assertEqual(changed, 1)
        self.assertEqual(gui.mapping_tree.rows["a"], ("q14a", "q8a", "auto_ab_follow"))
        self.assertEqual(gui.mapping_tree.rows["b"], ("q14b", "", "blocked"))

    def test_ab_companions_preserve_manual_gui_mapping(self) -> None:
        gui = SheetMergeGUI.__new__(SheetMergeGUI)
        gui.primary_cols = ["id", "q14a", "q14b", "q14"]
        gui.secondary_cols = ["sid", "q7a", "q7b", "q7", "q8a", "q8b", "q8"]
        gui.primary_join_var = _FakeVar("id")
        gui.secondary_join_var = _FakeVar("sid")
        gui.mapping_tree = _FakeMappingTree(
            {
                "join": ("id", "sid", "join"),
                "a": ("q14a", "q7a", "manual"),
                "b": ("q14b", "", ""),
                "base": ("q14", "q8", "manual"),
            }
        )

        changed = gui._apply_ab_dependent_mapping_to_table()

        self.assertEqual(changed, 1)
        self.assertEqual(gui.mapping_tree.rows["a"], ("q14a", "q7a", "manual"))
        self.assertEqual(gui.mapping_tree.rows["b"], ("q14b", "q8b", "auto_ab_follow"))

    def test_run_blocks_every_visible_unmapped_primary_column(self) -> None:
        gui = SheetMergeGUI.__new__(SheetMergeGUI)
        gui.primary_join_var = _FakeVar("id")
        gui.secondary_join_var = _FakeVar("sid")
        gui.mapping_tree = _FakeMappingTree(
            {
                "join": ("id", "sid", "join"),
                "q9": ("q9", "", ""),
                "q10": ("q10", "", "blocked"),
                "q11": ("q11", "q8", "semantic(100)"),
                "q12": ("q12", "", ""),
            }
        )

        blocked = gui._run_blocked_primary_columns()

        self.assertEqual(blocked, {"q9", "q10", "q12"})

    def test_parse_repo_link_write_summary_full_block(self) -> None:
        lines = [
            "Merge complete.",
            "Output: C:\\tmp\\merged.csv",
            "Repo links from merge mappings:",
            "  inserted: 21",
            "    approved: 21",
            "    suggested: 0",
            "  upgraded_existing: 3",
            "  skipped_existing: 5",
            "  skipped_non_question: 2",
            "  skipped_missing_code: 1",
            "  skipped_same_survey: 0",
            "  links file: C:\\repo\\links.json",
            "Done.",
        ]
        parsed = self._parse(lines)
        self.assertEqual(parsed["found"], "1")
        self.assertEqual(parsed["inserted"], "21")
        self.assertEqual(parsed["approved"], "21")
        self.assertEqual(parsed["suggested"], "0")
        self.assertEqual(parsed["upgraded_existing"], "3")
        self.assertEqual(parsed["skipped_existing"], "5")
        self.assertEqual(parsed["skipped_non_question"], "2")
        self.assertEqual(parsed["skipped_missing_code"], "1")
        self.assertEqual(parsed["skipped_same_survey"], "0")
        self.assertEqual(parsed["links_file"], "C:\\repo\\links.json")
        self.assertEqual(parsed["warning"], "")

    def test_parse_repo_link_write_summary_warning_only(self) -> None:
        lines = [
            "Merge complete.",
            "[merge] repo link write warning: Merge run JSON path not available; cannot write repo links.",
        ]
        parsed = self._parse(lines)
        self.assertEqual(parsed["found"], "0")
        self.assertIn("cannot write repo links", parsed["warning"])

    def test_parse_repo_link_write_summary_handles_no_block(self) -> None:
        lines = [
            "Merge complete.",
            "Output: C:\\tmp\\merged.csv",
        ]
        parsed = self._parse(lines)
        self.assertEqual(parsed["found"], "0")
        self.assertEqual(parsed["warning"], "")
        self.assertEqual(parsed["inserted"], "")

    def test_format_question_preview_panel_text(self) -> None:
        gui = SheetMergeGUI.__new__(SheetMergeGUI)
        entry = {
            "question_text": "Do you approve or disapprove?",
            "item_text": "",
            "options": ["Approve", "Disapprove", "Not sure"],
        }
        text = gui._format_question_preview_panel_text("7", entry)
        self.assertIn("Question ID: 7", text)
        self.assertIn("Question: Do you approve or disapprove?", text)
        self.assertIn("Responses:", text)
        self.assertIn("- Approve", text)

    def test_load_question_preview_map_filters_by_needed_qids(self) -> None:
        gui = SheetMergeGUI.__new__(SheetMergeGUI)
        payload = {
            "elements": [
                {
                    "type": "question",
                    "qnum": "1",
                    "text": "Question one",
                    "item_text": "",
                    "response_options": [{"text": "Yes"}],
                },
                {
                    "type": "question",
                    "qnum": "2",
                    "text": "Question two",
                    "item_text": "",
                    "response_options": [{"text": "No"}],
                },
            ]
        }

        tmp = self._tmpdir()
        path = Path(tmp) / "survey.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        preview = gui._load_question_preview_map(path, needed_qids={"2"})
        self.assertIn("2", preview)
        self.assertNotIn("1", preview)

    def test_semantic_matching_requires_battery_item_similarity(self) -> None:
        platform_root = Path(__file__).resolve().parents[2]
        if str(platform_root) not in sys.path:
            sys.path.insert(0, str(platform_root))
        import survey_tool_cli as semantic

        prompt = (
            "now i would like to tell you what critics say for each statement "
            "tell me if it makes you much less likely"
        )
        options = ("1", "2", "3", "4", "5", "6")
        primary_sigs = {
            "16a": semantic.QuestionSignature(
                qid="16a",
                question_text=prompt,
                item_text=(
                    "morales is proposing millions of dollars of new spending "
                    "which will increase property taxes"
                ),
                option_texts=options,
            ),
            "16b": semantic.QuestionSignature(
                qid="16b",
                question_text=prompt,
                item_text="morales was deeply involved in the defund the police movement",
                option_texts=options,
            ),
        }
        secondary_sigs = {
            "23a": semantic.QuestionSignature(
                qid="23a",
                question_text=prompt,
                item_text="morales has never worked in city government",
                option_texts=options,
            ),
            "23d": semantic.QuestionSignature(
                qid="23d",
                question_text=prompt,
                item_text="morales was deeply involved in the defund the police movement",
                option_texts=options,
            ),
        }

        filtered, low_pairs, _additions = semantic.evaluate_mapping_with_json(
            mapping={"id": "id", "q16a": "q23a", "q16b": "q23d"},
            primary_cols=["id", "q16a", "q16b"],
            secondary_cols=["id", "q23a", "q23d"],
            primary_join="id",
            secondary_join="id",
            primary_sigs=primary_sigs,
            secondary_sigs=secondary_sigs,
            threshold=60,
        )

        self.assertNotIn("q16a", filtered)
        self.assertEqual(filtered["q16b"], "q23d")
        self.assertTrue(any(primary == "q16a" for primary, _secondary, _score in low_pairs))

    def test_referenced_client_named_json_found_without_year_folders(self) -> None:
        """HMP jobs: questionnaires named HMP26-TX15-P01 ...JSON.json, jobs directly under TX-15."""
        platform_root = Path(__file__).resolve().parents[2]
        if str(platform_root) not in sys.path:
            sys.path.insert(0, str(platform_root))
        import survey_tool_cli as semantic

        def write(path: Path, instrument: str) -> Path:
            path.parent.mkdir(parents=True, exist_ok=True)
            question = {"type": "question", "qnum": "106", "qid": "106", "text": "How much Spanish TV do you watch?",
                        "response_options": [{"value": "1", "text": "All Spanish"}, {"value": "2", "text": "All English"}]}
            path.write_text(json.dumps({"survey_level_metadata": {"instrument_name": instrument},
                                        "elements": [question]}), encoding="utf-8")
            return path

        client = Path(self._tmpdir()) / "Archive" / "House Majority PAC" / "TX-15"
        write(client / "NPA4833 Benchmark" / "Job" / "Table gen" / "HMP26-TX15-P01 FINALJSON.json", "NPA4833 July 2026 HMP TX-15")
        merge = client / "NPA4879 Track Week 3" / "Job" / "OG Clean" / "NPA4879pt" / "Data" / "Merge"
        primary_json = write(merge / "HMP26-TX15-P04 FINALJSON.json", "NPA4879 October 2026 HMP TX-15")
        secondary_json = write(merge / "HMP26-TX15-P03 FINALJSON.json", "NPA4866 September 2026 HMP TX-15")

        self.assertEqual(semantic._survey_code_from_json_path(secondary_json), "4866")  # not the job folder's 4879
        _by_col, found, missing = semantic.discover_prefixed_secondary_signatures(
            ["id", "q105", "4833_Q106"], primary_json, secondary_json
        )
        self.assertEqual(found["4833"].name, "HMP26-TX15-P01 FINALJSON.json")
        self.assertEqual(missing, [])

    def test_semantic_matching_finds_older_wave_json_in_the_archive(self) -> None:
        """NPA3887 brings back a question the last wave dropped: q3 must match 3869_q3, not q3."""
        platform_root = Path(__file__).resolve().parents[2]
        if str(platform_root) not in sys.path:
            sys.path.insert(0, str(platform_root))
        import survey_tool_cli as semantic

        motivation = {
            "type": "question", "qnum": "3", "qid": "3",
            "text": "Please rate your level of motivation to vote on a scale from zero to ten.",
            "response_options": [{"value": str(v), "text": str(v)} for v in range(11)],
        }
        direction = {
            "type": "question", "qnum": "4", "qid": "4",
            "text": "Would you say things in the nation today are headed in the right direction or off on the wrong track?",
            "response_options": [{"value": "1", "text": "Right direction"}, {"value": "2", "text": "Wrong track"}],
        }

        def write(path: Path, *questions: dict) -> Path:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"elements": list(questions)}), encoding="utf-8")
            return path

        year = Path(self._tmpdir()) / "Archive" / "Client" / "2026"
        write(year / "NPA4900 Week 5" / "Job" / "Table Gen" / "NPA4900 Client Week 5 FinalJSON.json", motivation, direction)
        # A test copy under OG Clean with different wording must not be used.
        write(year / "NPA4900 Week 5" / "Job" / "OG Clean" / "NPA4900pt" / "NPA4900 bad JSON.json", direction)
        merge = year / "NPA4910 Week 2" / "Data" / "Merge"
        primary_json = write(merge / "NPA4910 Client Week 2 FinalJSON.json", motivation, direction)
        secondary_json = write(merge / "NPA4905 Client Week 3 FinalJSON.json", dict(direction, qnum="3", qid="3"))

        secondary_cols = ["id", "q3", "4900_q3"]
        by_col, found, missing = semantic.discover_prefixed_secondary_signatures(
            secondary_cols, primary_json, secondary_json
        )
        self.assertEqual(found["4900"].name, "NPA4900 Client Week 5 FinalJSON.json")
        self.assertEqual(missing, [])

        filtered, _low, _additions = semantic.evaluate_mapping_with_json(
            mapping={"id": "id", "q3": "q3"},  # what name-only matching proposes
            primary_cols=["id", "q3", "q4"],
            secondary_cols=secondary_cols,
            primary_join="id",
            secondary_join="id",
            primary_sigs=semantic.load_question_signatures(primary_json),
            secondary_sigs=semantic.load_question_signatures(secondary_json),
            threshold=60,
            secondary_sigs_by_col=by_col,
        )
        self.assertEqual(filtered["q3"], "4900_q3")
        self.assertEqual(filtered["q4"], "q3")

    def test_check_before_merging_lists_only_what_needs_review(self) -> None:
        from types import SimpleNamespace

        def analysis(**changes):
            values = dict(
                primary_join="survnum", secondary_join="survnum",
                primary_duplicate_rows=0, secondary_duplicate_rows=0,
                unmapped_primary_columns=["survnum", "timeseries"],
                unused_secondary_columns=["survnum", "3700_q1", "3778_q9"],  # earlier waves' scoped columns
            )
            values.update(changes)
            return SimpleNamespace(**values)

        self.assertEqual(merge_check_issues(analysis()), [])  # a clean merge goes straight on

        issues = merge_check_issues(analysis(
            secondary_duplicate_rows=2,
            unmapped_primary_columns=["timeseries", "q12", "q13"],
            unused_secondary_columns=["3700_q1", "q11"],
        ))
        self.assertEqual(issues, [
            "Duplicate respondent IDs: 0 row(s) in the primary file, 2 in the secondary.",
            "2 primary column(s) not mapped (blank for the earlier wave's rows): q12, q13",
            "1 secondary column(s) not mapped (added as extra columns): q11",
        ])

        many = merge_check_issues(analysis(unmapped_primary_columns=[f"q{n}" for n in range(1, 26)]))
        self.assertTrue(many[0].endswith("q19, q20 and 5 more"))

    def test_json_preview_finds_the_selected_questions_block(self) -> None:
        lines = [
            "JSON Mapping Preview",
            "Mapped question columns: 3",
            "",
            "1. q1 -> q1",
            "  Primary NPA3889: Q1 ...",
            "",
            "2. q10 -> q9",
            "",
            "3. q1a -> q1a",
        ]
        self.assertEqual(preview_block_line(lines, "q1"), 4)
        self.assertEqual(preview_block_line(lines, "q10"), 7)  # not confused with q1
        self.assertEqual(preview_block_line(lines, "q1a"), 9)
        self.assertIsNone(preview_block_line(lines, "survnum"))  # join or unmapped: opens at the top
        self.assertIsNone(preview_block_line(lines, ""))  # nothing selected

    def test_reopened_merge_starts_from_the_last_merges_mapping(self) -> None:
        import json

        merge = self._tmpdir() / "Data" / "Merge"
        (merge / "merge_runs").mkdir(parents=True)

        def record(name: str, secondary: str, rows: list[tuple[str, str, str]], **extra) -> None:
            payload = {
                "secondary_path": str(merge / secondary),
                "column_mappings": [
                    {"primary_col": p, "secondary_col": s, "method": m, "linked": True} for p, s, m in rows
                ],
                **extra,
            }
            (merge / "merge_runs" / f"{name}.json").write_text(json.dumps(payload), encoding="utf-8")

        record("merge_20261101T000000Z", "NPA3880ts.csv", [("q4", "q4", "manual")])  # another trend file
        record(
            "merge_20261102T000000Z",
            "NPA3778SB.csv",
            [("survnum", "survnum", "join"), ("q1", "q1", "auto_exact"), ("q4", "q3", "manual"),
             ("timeseries", "timeseries", "timeseries_system"), ("3778_q9", "q9", "timeseries_extra")],
            manual_mapping_input=[{"primary_col": "q5", "secondary_col": "q6"}],
            blocked_primary_columns=["q7"],
        )
        self.assertEqual(
            previous_merge_mapping(latest_merge_run([merge], "NPA3778SB.csv")),
            ({"q1": "q1", "q4": "q3", "q5": "q6"}, {"q7"}),  # derived rows left to the merge
        )
        self.assertIsNone(latest_merge_run([merge], "NPA3700SB.csv"))

        gui = SheetMergeGUI.__new__(SheetMergeGUI)
        logged: list[str] = []
        gui.log = logged.append
        gui.primary_path_var = _FakeVar(str(merge / "NPA3889PT.csv"))
        gui.secondary_path_var = _FakeVar(str(merge / "NPA3778SB.csv"))
        gui.output_path_var = _FakeVar(str(merge / "NPA3889ts.csv"))
        gui.primary_join_var = _FakeVar("survnum")
        gui.secondary_join_var = _FakeVar("survnum")
        gui.secondary_cols = ["survnum", "q1", "q3", "q4", "q6", "q8"]
        gui.mapping_tree = _FakeMappingTree(
            {
                "join": ("survnum", "survnum", "join"),
                "q1": ("q1", "q1", "auto_exact"),
                "q4": ("q4", "q4", "auto_exact"),  # the last merge mapped it to q3
                "q5": ("q5", "", ""),
                "q7": ("q7", "", ""),
                "q8": ("q8", "q8", "auto_exact"),  # new since the last merge: kept
                "q9": ("q9", "q3", "auto_fuzzy"),  # its secondary now belongs to q4: cleared
            }
        )

        gui._restore_last_merge_mapping()

        self.assertEqual(
            gui.mapping_tree.rows,
            {
                "join": ("survnum", "survnum", "join"),
                "q1": ("q1", "q1", "manual"),
                "q4": ("q4", "q3", "manual"),
                "q5": ("q5", "q6", "manual"),
                "q7": ("q7", "", "blocked"),
                "q8": ("q8", "q8", "auto_exact"),
                "q9": ("q9", "", ""),
            },
        )
        self.assertEqual(logged, ["Mapping from the last merge (merge_20261102T000000Z): 3 column(s) set, 1 blocked."])

    def test_launch_fills_empty_paths_from_merge_folder(self) -> None:
        import os
        import tkinter as tk
        from unittest.mock import patch

        project = Path(self._tmpdir()) / "NPA3887 Track Week 2"
        merge = project / "Data" / "Merge"
        merge.mkdir(parents=True)
        for name in ("NPA3887.csv", "NPA3880tsSB.csv", "NPA3887 FinalJSON.json", "NPA3880 FinalJSON.json"):
            (merge / name).write_text("survnum\n1\n", encoding="utf-8")
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("No display for Tk")
        root.withdraw()
        self.addCleanup(root.destroy)
        environment = {"SURVEY_PLATFORM_PROJECT_ROOT": str(project), "SURVEY_PLATFORM_SURVEY_ID": "NPA3887"}
        with patch.dict(os.environ, environment), patch("sheetMerging_gui.load_config", return_value={}):
            gui = SheetMergeGUI(root)

        self.assertEqual(Path(gui.primary_path_var.get()), merge / "NPA3887.csv")
        self.assertEqual(Path(gui.secondary_path_var.get()), merge / "NPA3880tsSB.csv")
        self.assertEqual(Path(gui.output_path_var.get()), merge / "NPA3887ts.csv")
        self.assertEqual(Path(gui.primary_survey_json_var.get()).name, "NPA3887 FinalJSON.json")
        self.assertEqual(Path(gui.secondary_survey_json_var.get()).name, "NPA3880 FinalJSON.json")

    def test_build_preview_export_text(self) -> None:
        gui = SheetMergeGUI.__new__(SheetMergeGUI)
        rows = [
            {
                "primary_col": "q7",
                "secondary_col": "q8",
                "primary_qid": "7",
                "secondary_qid": "8",
                "primary_label": "NPA3789",
                "secondary_label": "NPA3777",
                "primary_entry": {
                    "question_text": "Primary question",
                    "item_text": "",
                    "options": ["Yes", "No"],
                },
                "secondary_entry": {
                    "question_text": "Secondary question",
                    "item_text": "",
                    "options": ["Yes", "No"],
                },
                "note": "Referenced NPA3777 JSON not found; using secondary JSON fallback.",
            }
        ]
        text = gui._build_preview_export_text(
            preview_rows=rows,
            primary_json=Path(r"C:\repo\NPA3789JSON.json"),
            secondary_json=Path(r"C:\repo\NPA3777JSON.json"),
            missing_prefixed={"3777"},
            selected_only=False,
        )
        self.assertIn("Mapped question columns: 1", text)
        self.assertIn("Missing referenced JSONs: NPA3777", text)
        self.assertIn("Mode: all mapped rows", text)
        self.assertIn("1. q7 -> q8", text)
        self.assertIn("Note: Referenced NPA3777 JSON not found", text)

    def test_prefixed_survey_codes_from_cols(self) -> None:
        gui = SheetMergeGUI.__new__(SheetMergeGUI)
        codes = gui._prefixed_survey_codes_from_cols(
            ["3777_q1", "3777_q2", "3789-age", "q5", "notes"]
        )
        self.assertEqual(codes, ["3777", "3789"])

    def test_prefixed_repo_warning_lines(self) -> None:
        gui = SheetMergeGUI.__new__(SheetMergeGUI)
        gui.secondary_cols = ["3777_q1", "9999_q2", "q3"]

        tmp = self._tmpdir()
        surveys_dir = Path(tmp) / "surveys"
        (surveys_dir / "NPA3777").mkdir(parents=True)
        gui._repo_surveys_dir_for_checks = lambda: surveys_dir  # type: ignore[method-assign]
        options = MergeOptions(
            primary_path=Path("missing_primary.csv"),
            secondary_path=Path("missing_secondary.csv"),
        )
        lines = gui._prefixed_repo_warning_lines(options)
        self.assertTrue(lines)
        self.assertIn("NPA9999", "\n".join(lines))
        self.assertNotIn("NPA3777", "\n".join(lines))

    def test_prefixed_repo_warning_lines_missing_repo_dir(self) -> None:
        gui = SheetMergeGUI.__new__(SheetMergeGUI)
        gui.secondary_cols = ["3777_q1"]
        gui._repo_surveys_dir_for_checks = lambda: Path(r"C:\definitely_missing_repo_dir_987654321\surveys")  # type: ignore[method-assign]
        options = MergeOptions(
            primary_path=Path("missing_primary.csv"),
            secondary_path=Path("missing_secondary.csv"),
        )
        lines = gui._prefixed_repo_warning_lines(options)
        self.assertTrue(lines)
        text = "\n".join(lines)
        self.assertIn("NPA3777", text)
        self.assertIn("Repository surveys directory not found", text)

    def test_guess_json_for_data_path_uses_cross_root_npa_surveys(self) -> None:
        gui = SheetMergeGUI.__new__(SheetMergeGUI)
        root = self._tmpdir()
        data_path = root / "inputs" / "NPA3777tsSB.csv"
        data_path.parent.mkdir(parents=True, exist_ok=True)
        data_path.write_text("respondent_id\n1\n", encoding="utf-8")

        expected_json = root / "NPA_Surveys" / "NPA3777" / "NPA3777JSON.json"
        expected_json.parent.mkdir(parents=True, exist_ok=True)
        expected_json.write_text('{"elements":[]}', encoding="utf-8")

        gui._repo_root_candidates = lambda: []  # type: ignore[method-assign]
        gui._survey_json_search_roots = lambda _path: [root / "NPA_Surveys"]  # type: ignore[method-assign]
        found = gui._guess_json_for_data_path(data_path)
        self.assertEqual(found, expected_json)

    def test_guess_json_for_data_path_uses_repo_metadata_outputs(self) -> None:
        gui = SheetMergeGUI.__new__(SheetMergeGUI)
        root = self._tmpdir()
        repo_root = root / "SurveyPlatform" / "repository"
        expected_json = repo_root / "materialized_surveys_csv_priority" / "NPA3777" / "NPA3777JSON.json"
        expected_json.parent.mkdir(parents=True, exist_ok=True)
        expected_json.write_text('{"elements":[]}', encoding="utf-8")

        meta_path = repo_root / "surveys" / "NPA3777" / "survey.meta.json"
        meta_path.parent.mkdir(parents=True, exist_ok=True)
        meta_path.write_text(
            json.dumps(
                {
                    "survey_code": "3777",
                    "survey_id": "NPA3777",
                    "stages": {
                        "wincross": {
                            "outputs": {
                                "survey_json": [
                                    "repository\\materialized_surveys_csv_priority\\NPA3777\\NPA3777JSON.json"
                                ]
                            }
                        }
                    },
                }
            ),
            encoding="utf-8",
        )

        data_path = root / "inputs" / "NPA3777tsSB.csv"
        data_path.parent.mkdir(parents=True, exist_ok=True)
        data_path.write_text("respondent_id\n1\n", encoding="utf-8")

        gui._repo_root_candidates = lambda: [repo_root]  # type: ignore[method-assign]
        gui._survey_json_search_roots = lambda _path: []  # type: ignore[method-assign]
        found = gui._guess_json_for_data_path(data_path)
        self.assertEqual(found, expected_json)

    def test_guess_json_for_data_path_prefers_repo_metadata_over_loose_local_glob(self) -> None:
        gui = SheetMergeGUI.__new__(SheetMergeGUI)
        root = self._tmpdir()
        repo_root = root / "SurveyPlatform" / "repository"
        expected_json = repo_root / "materialized_surveys_csv_priority" / "NPA3777" / "NPA3777JSON.json"
        expected_json.parent.mkdir(parents=True, exist_ok=True)
        expected_json.write_text('{"elements":[]}', encoding="utf-8")

        meta_path = repo_root / "surveys" / "NPA3777" / "survey.meta.json"
        meta_path.parent.mkdir(parents=True, exist_ok=True)
        meta_path.write_text(
            json.dumps(
                {
                    "survey_code": "3777",
                    "survey_id": "NPA3777",
                    "stages": {
                        "wincross": {
                            "outputs": {
                                "survey_json": [
                                    "repository\\materialized_surveys_csv_priority\\NPA3777\\NPA3777JSON.json"
                                ]
                            }
                        }
                    },
                }
            ),
            encoding="utf-8",
        )

        data_path = root / "inputs" / "NPA3777sb.csv"
        data_path.parent.mkdir(parents=True, exist_ok=True)
        data_path.write_text("respondent_id\n1\n", encoding="utf-8")
        misleading_local_json = data_path.parent / "NPA3777_q9_all_codes_codebook.reconcile.json"
        misleading_local_json.write_text('{"wrong":true}', encoding="utf-8")

        gui._repo_root_candidates = lambda: [repo_root]  # type: ignore[method-assign]
        gui._survey_json_search_roots = lambda _path: []  # type: ignore[method-assign]
        found = gui._guess_json_for_data_path(data_path)
        self.assertEqual(found, expected_json)

    def test_survey_json_search_roots_include_repo_materialized_dirs(self) -> None:
        gui = SheetMergeGUI.__new__(SheetMergeGUI)
        repo_root = self._tmpdir() / "SurveyPlatform" / "repository"
        repo_root.mkdir(parents=True, exist_ok=True)
        gui._repo_root_candidates = lambda: [repo_root]  # type: ignore[method-assign]
        roots = gui._survey_json_search_roots(repo_root / "dummy.csv")
        self.assertIn(repo_root / "materialized_surveys_csv_priority", roots)
        self.assertIn(repo_root / "materialized_surveys", roots)


if __name__ == "__main__":
    unittest.main()
