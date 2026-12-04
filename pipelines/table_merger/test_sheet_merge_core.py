from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
import uuid

import pandas as pd

from sheet_merge_core import (
    DEFAULT_ROW_ORDER,
    MergeOptions,
    analyze_merge,
    build_mapping,
    generate_sample_files,
    is_timeseries_stem,
    parse_mapping_text_with_blocks,
    run_merge,
    validate_options,
)


class SheetMergeCoreTests(unittest.TestCase):
    def _tmpdir(self) -> Path:
        root = Path(__file__).resolve().parents[2] / ".tmp_tests" / "table_merger_core"
        root.mkdir(parents=True, exist_ok=True)
        case_dir = root / f"case_{uuid.uuid4().hex}"
        case_dir.mkdir()
        self.addCleanup(lambda path=case_dir: shutil.rmtree(path, ignore_errors=True))
        return case_dir

    def test_is_timeseries_stem_rules(self) -> None:
        self.assertFalse(is_timeseries_stem("NPA3763SB"))
        self.assertFalse(is_timeseries_stem("NPA3763sb"))
        self.assertTrue(is_timeseries_stem("NPA3696sbts"))
        self.assertTrue(is_timeseries_stem("NPA3777ts"))
        self.assertTrue(is_timeseries_stem("NPA3777tsSB"))

    def test_secondary_rows_are_first_by_default(self) -> None:
        options = MergeOptions(
            primary_path=Path("primary.csv"),
            secondary_path=Path("secondary.csv"),
        )
        self.assertEqual(DEFAULT_ROW_ORDER, "secondary_first")
        self.assertEqual(options.row_order, "secondary_first")

    def test_generate_sample_files_csv(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            out_dir = Path(temp_dir)
            result = generate_sample_files(
                output_dir=out_dir,
                file_format="csv",
                prefix="t_csv",
                primary_rows=5,
                secondary_rows=4,
            )
            self.assertTrue(result.primary_path.exists())
            self.assertTrue(result.secondary_path.exists())
            self.assertIsNone(result.primary_sheet)
            self.assertIsNone(result.secondary_sheet)

            primary_df = pd.read_csv(result.primary_path, dtype=str)
            secondary_df = pd.read_csv(result.secondary_path, dtype=str)
            self.assertEqual(len(primary_df), 5)
            self.assertEqual(len(secondary_df), 4)
            self.assertIn("respondent_id", primary_df.columns)
            self.assertIn("respondent_id", secondary_df.columns)

    def test_generate_sample_files_xlsx(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            out_dir = Path(temp_dir)
            result = generate_sample_files(
                output_dir=out_dir,
                file_format="xlsx",
                prefix="t_xlsx",
                primary_rows=6,
                secondary_rows=5,
            )
            self.assertTrue(result.primary_path.exists())
            self.assertTrue(result.secondary_path.exists())
            self.assertEqual(result.primary_sheet, "PrimaryData")
            self.assertEqual(result.secondary_sheet, "SecondaryData")

            primary_df = pd.read_excel(result.primary_path, sheet_name=result.primary_sheet, dtype=str)
            secondary_df = pd.read_excel(result.secondary_path, sheet_name=result.secondary_sheet, dtype=str)
            self.assertEqual(len(primary_df), 6)
            self.assertEqual(len(secondary_df), 5)

    def test_analyze_and_merge_csv(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            out_dir = Path(temp_dir)
            sample = generate_sample_files(
                output_dir=out_dir,
                file_format="csv",
                prefix="merge_case",
                primary_rows=6,
                secondary_rows=4,
            )
            options = MergeOptions(
                primary_path=sample.primary_path,
                secondary_path=sample.secondary_path,
                primary_join="respondent_id",
                secondary_join="respondent_id",
                mapping_mode="manual_only",
                manual_mapping={"first_name": "fname", "last_name": "lname"},
                conflict_policy="skip",
                output_mode="new_file",
                output_path=out_dir / "merged.csv",
                report_enabled=False,
                archive_secondary=False,
            )
            analysis = analyze_merge(options)
            self.assertEqual(analysis.primary_rows, 6)
            self.assertEqual(analysis.secondary_rows, 4)
            self.assertEqual(analysis.conflict_rows, 1)
            self.assertEqual(analysis.mapped_columns, 4)
            self.assertEqual(analysis.primary_duplicate_rows, 0)
            self.assertEqual(analysis.secondary_duplicate_rows, 0)

            result = run_merge(options)
            self.assertTrue(result.output_path.exists())
            self.assertEqual(result.secondary_rows_input, 4)
            self.assertEqual(result.secondary_rows_used, 3)
            self.assertEqual(result.conflict_rows, 1)
            self.assertEqual(result.appended_rows, 3)
            self.assertEqual(result.mapping_count, 4)
            self.assertIsNone(result.report_path)
            self.assertIsNone(result.archive_path)

    def test_secondary_first_row_order_keeps_primary_schema_order(self) -> None:
        out_dir = self._tmpdir()
        primary_path = out_dir / "primary.csv"
        secondary_path = out_dir / "secondary.csv"
        output_path = out_dir / "merged.csv"

        pd.DataFrame(
            {
                "respondent_id": ["1", "2"],
                "first_name": ["Primary 1", "Primary 2"],
                "last_name": ["One", "Two"],
            }
        ).to_csv(primary_path, index=False)
        pd.DataFrame(
            {
                "sid": ["3", "4"],
                "fname": ["Secondary 3", "Secondary 4"],
                "lname": ["Three", "Four"],
            }
        ).to_csv(secondary_path, index=False)

        options = MergeOptions(
            primary_path=primary_path,
            secondary_path=secondary_path,
            primary_join="respondent_id",
            secondary_join="sid",
            mapping_mode="manual_only",
            manual_mapping={"first_name": "fname", "last_name": "lname"},
            row_order="secondary_first",
            output_mode="new_file",
            output_path=output_path,
            report_enabled=False,
            archive_secondary=False,
        )

        run_merge(options)

        merged = pd.read_csv(output_path, dtype=str)
        self.assertEqual(list(merged.columns), ["respondent_id", "first_name", "last_name"])
        self.assertEqual(list(merged["respondent_id"]), ["3", "4", "1", "2"])
        self.assertEqual(list(merged["first_name"]), ["Secondary 3", "Secondary 4", "Primary 1", "Primary 2"])

    def test_manual_only_mapping_enforces_one_to_one_secondary(self) -> None:
        mapping, _methods, _scores = build_mapping(
            primary_cols=["id", "a", "b"],
            secondary_cols=["sid", "x"],
            primary_join="id",
            secondary_join="sid",
            mode="manual_only",
            threshold=85,
            top_n=5,
            manual_mapping={"a": "x", "b": "x"},
        )
        self.assertIn("id", mapping)
        self.assertIn("a", mapping)
        self.assertNotIn("b", mapping)
        self.assertEqual(mapping["a"], "x")

    def test_merge_preflight_rejects_duplicate_reviewed_secondary(self) -> None:
        out_dir = self._tmpdir()
        primary_path = out_dir / "primary.csv"
        secondary_path = out_dir / "secondary.csv"
        pd.DataFrame({"id": ["1"], "a": [""], "b": [""]}).to_csv(
            primary_path, index=False
        )
        pd.DataFrame({"sid": ["2"], "x": ["value"]}).to_csv(
            secondary_path, index=False
        )

        options = MergeOptions(
            primary_path=primary_path,
            secondary_path=secondary_path,
            primary_join="id",
            secondary_join="sid",
            mapping_mode="auto",
            manual_mapping={"a": "x", "b": "x"},
            output_path=out_dir / "merged.csv",
            report_enabled=False,
            archive_secondary=False,
        )

        with self.assertRaisesRegex(ValueError, "secondary column more than once"):
            analyze_merge(options)

    def test_auto_manual_shift_chain_releases_stale_secondary_ownership(self) -> None:
        mapping, methods, _scores = build_mapping(
            primary_cols=["survnum", "q3", "q4", "q5", "q6", "q7"],
            secondary_cols=["survnum", "3801_q3", "q3", "q4", "q5", "q6"],
            primary_join="survnum",
            secondary_join="survnum",
            mode="auto",
            threshold=85,
            top_n=5,
            manual_mapping={
                "q3": "3801_q3",
                "q4": "q3",
                "q5": "q4",
                "q6": "q5",
                "q7": "q6",
            },
        )

        self.assertEqual(
            {
                primary: mapping.get(primary)
                for primary in ("q3", "q4", "q5", "q6", "q7")
            },
            {
                "q3": "3801_q3",
                "q4": "q3",
                "q5": "q4",
                "q6": "q5",
                "q7": "q6",
            },
        )
        self.assertTrue(
            all(
                methods.get(primary) == "manual"
                for primary in ("q3", "q4", "q5", "q6", "q7")
            )
        )

    def test_auto_manual_shift_chain_merges_into_reviewed_columns(self) -> None:
        out_dir = self._tmpdir()
        primary_path = out_dir / "NPA3854.csv"
        secondary_path = out_dir / "NPA3808_history.csv"
        output_path = out_dir / "NPA3854_merged.csv"

        pd.DataFrame(
            {
                "survnum": ["9001"],
                "q3": ["primary q3"],
                "q4": ["primary q4"],
                "q5": ["primary q5"],
                "q6": ["primary q6"],
                "q7": ["primary q7"],
            }
        ).to_csv(primary_path, index=False)
        pd.DataFrame(
            {
                "survnum": ["8001"],
                "3801_q3": ["secondary historical q3"],
                "q3": ["secondary q3"],
                "q4": ["secondary q4"],
                "q5": ["secondary q5"],
                "q6": ["secondary q6"],
                "historical_note": ["preserve me"],
            }
        ).to_csv(secondary_path, index=False)

        run_merge(
            MergeOptions(
                primary_path=primary_path,
                secondary_path=secondary_path,
                primary_join="survnum",
                secondary_join="survnum",
                mapping_mode="auto",
                manual_mapping={
                    "q3": "3801_q3",
                    "q4": "q3",
                    "q5": "q4",
                    "q6": "q5",
                    "q7": "q6",
                },
                output_path=output_path,
                report_enabled=False,
                archive_secondary=False,
            )
        )

        merged = pd.read_csv(output_path, dtype=str)
        secondary_row = merged.iloc[0]
        self.assertEqual(secondary_row["q3"], "secondary historical q3")
        self.assertEqual(secondary_row["q4"], "secondary q3")
        self.assertEqual(secondary_row["q5"], "secondary q4")
        self.assertEqual(secondary_row["q6"], "secondary q5")
        self.assertEqual(secondary_row["q7"], "secondary q6")
        self.assertNotIn("3801_q3", merged.columns)
        self.assertNotIn("3808_q3", merged.columns)
        self.assertNotIn("3808_q4", merged.columns)
        self.assertNotIn("3808_q5", merged.columns)
        # Non-question columns keep their own names when carried forward.
        self.assertEqual(secondary_row["historical_note"], "preserve me")

    def test_auto_mapping_prefers_exact_and_canonical_before_fuzzy(self) -> None:
        mapping, methods, _scores = build_mapping(
            primary_cols=["survnum", "vf_p2025", "vf_p2024", "vf_p2024_party"],
            secondary_cols=["_survnum", "vf_p2024", "vf_p2024party"],
            primary_join="survnum",
            secondary_join="_survnum",
            mode="auto",
            threshold=85,
            top_n=5,
            manual_mapping={},
        )
        self.assertEqual(mapping.get("vf_p2024"), "vf_p2024")
        self.assertEqual(methods.get("vf_p2024"), "auto_exact")
        self.assertEqual(mapping.get("vf_p2024_party"), "vf_p2024party")
        self.assertEqual(methods.get("vf_p2024_party"), "auto_canonical")
        self.assertNotIn("vf_p2025", mapping)

    def test_blank_mapping_lines_mark_blocked_primary_columns(self) -> None:
        mapping, blocked = parse_mapping_text_with_blocks(
            "q1=q9\nq2=\n# comment\nq3=q10\nq1=\n"
        )

        self.assertEqual(mapping, {"q3": "q10"})
        self.assertEqual(blocked, {"q1", "q2"})

    def test_blocked_primary_columns_prevent_auto_mapping(self) -> None:
        mapping, _methods, _scores = build_mapping(
            primary_cols=["survnum", "q1", "q2"],
            secondary_cols=["_survnum", "q1", "q2"],
            primary_join="survnum",
            secondary_join="_survnum",
            mode="auto",
            threshold=85,
            top_n=5,
            manual_mapping={},
            blocked_primary_columns={"q1"},
        )

        self.assertNotIn("q1", mapping)
        self.assertEqual(mapping.get("q2"), "q2")

    def test_blocked_primary_column_stays_empty_in_auto_merge(self) -> None:
        out_dir = self._tmpdir()
        primary_path = out_dir / "primary.csv"
        secondary_path = out_dir / "secondary.csv"
        output_path = out_dir / "merged.csv"

        pd.DataFrame(
            {
                "survnum": ["1"],
                "q1": ["Primary q1"],
                "q2": ["Primary q2"],
            }
        ).to_csv(primary_path, index=False)
        pd.DataFrame(
            {
                "_survnum": ["2"],
                "q1": ["Secondary q1"],
                "q2": ["Secondary q2"],
            }
        ).to_csv(secondary_path, index=False)

        result = run_merge(
            MergeOptions(
                primary_path=primary_path,
                secondary_path=secondary_path,
                primary_join="survnum",
                secondary_join="_survnum",
                mapping_mode="auto",
                blocked_primary_columns={"q1"},
                output_mode="new_file",
                output_path=output_path,
                report_enabled=False,
                archive_secondary=False,
            )
        )

        merged = pd.read_csv(result.output_path, dtype=str)
        appended = merged.loc[merged["survnum"] == "2"].iloc[0]
        self.assertTrue(pd.isna(appended["q1"]))
        self.assertEqual(appended["q2"], "Secondary q2")
        self.assertIn("secondary_q1", merged.columns)
        self.assertEqual(appended["secondary_q1"], "Secondary q1")

    def test_oth1_follows_base_question_mapping(self) -> None:
        mapping, methods, _scores = build_mapping(
            primary_cols=["id", "q108", "q108oth1", "q109oth1"],
            secondary_cols=["sid", "q54", "q54oth1", "q109oth1"],
            primary_join="id",
            secondary_join="sid",
            mode="manual_only",
            threshold=85,
            top_n=5,
            manual_mapping={"q108": "q54"},
        )
        self.assertEqual(mapping.get("q108"), "q54")
        self.assertEqual(mapping.get("q108oth1"), "q54oth1")
        self.assertEqual(methods.get("q108oth1"), "auto_oth1_follow")
        self.assertNotIn("q109oth1", mapping)

    def test_oth1_is_not_independently_fuzzy_mapped(self) -> None:
        mapping, _methods, _scores = build_mapping(
            primary_cols=["id", "q108oth1"],
            secondary_cols=["sid", "q54oth1"],
            primary_join="id",
            secondary_join="sid",
            mode="auto",
            threshold=0,
            top_n=5,
            manual_mapping={},
        )
        self.assertNotIn("q108oth1", mapping)

    def test_ab_companions_follow_base_question_mapping(self) -> None:
        mapping, methods, _scores = build_mapping(
            primary_cols=["id", "q14a", "q14b", "q14"],
            secondary_cols=["sid", "q7a", "q7b", "q7"],
            primary_join="id",
            secondary_join="sid",
            mode="manual_only",
            threshold=85,
            top_n=5,
            manual_mapping={"q14": "q7"},
        )

        self.assertEqual(mapping.get("q14"), "q7")
        self.assertEqual(mapping.get("q14a"), "q7a")
        self.assertEqual(mapping.get("q14b"), "q7b")
        self.assertEqual(methods.get("q14a"), "auto_ab_follow")
        self.assertEqual(methods.get("q14b"), "auto_ab_follow")

    def test_ab_companions_respect_missing_and_blocked_columns(self) -> None:
        mapping, methods, _scores = build_mapping(
            primary_cols=["id", "q14a", "q14b", "q14"],
            secondary_cols=["sid", "q7a", "q7"],
            primary_join="id",
            secondary_join="sid",
            mode="manual_only",
            threshold=85,
            top_n=5,
            manual_mapping={"q14": "q7"},
            blocked_primary_columns={"q14a"},
        )

        self.assertNotIn("q14a", mapping)
        self.assertNotIn("q14b", mapping)
        self.assertNotIn("q14a", methods)

    def test_ab_companions_follow_prefixed_base_question_mapping(self) -> None:
        mapping, methods, _scores = build_mapping(
            primary_cols=["id", "3827_q14a", "3827_q14b", "3827_q14"],
            secondary_cols=["sid", "3815_q7a", "3815_q7b", "3815_q7"],
            primary_join="id",
            secondary_join="sid",
            mode="manual_only",
            threshold=85,
            top_n=5,
            manual_mapping={"3827_q14": "3815_q7"},
        )

        self.assertEqual(mapping.get("3827_q14a"), "3815_q7a")
        self.assertEqual(mapping.get("3827_q14b"), "3815_q7b")
        self.assertEqual(methods.get("3827_q14a"), "auto_ab_follow")

    def test_ab_companions_override_inferred_matches_after_base_remap(self) -> None:
        mapping, methods, _scores = build_mapping(
            primary_cols=["id", "q14a", "q14b", "q14"],
            secondary_cols=["sid", "q14a", "q14b", "q7a", "q7b", "q7"],
            primary_join="id",
            secondary_join="sid",
            mode="auto",
            threshold=85,
            top_n=5,
            manual_mapping={"q14": "q7"},
        )

        self.assertEqual(mapping.get("q14a"), "q7a")
        self.assertEqual(mapping.get("q14b"), "q7b")
        self.assertEqual(methods.get("q14a"), "auto_ab_follow")

    def test_ab_companions_preserve_explicit_manual_mapping(self) -> None:
        mapping, methods, _scores = build_mapping(
            primary_cols=["id", "q14a", "q14b", "q14"],
            secondary_cols=["sid", "q14a", "q14b", "q7a", "q7b", "q7"],
            primary_join="id",
            secondary_join="sid",
            mode="auto",
            threshold=85,
            top_n=5,
            manual_mapping={"q14": "q7", "q14a": "q14a"},
        )

        self.assertEqual(mapping.get("q14a"), "q14a")
        self.assertEqual(methods.get("q14a"), "manual")
        self.assertEqual(mapping.get("q14b"), "q7b")

    def test_auto_mapping_matches_split_and_order_columns_by_name(self) -> None:
        mapping, _methods, _scores = build_mapping(
            primary_cols=["id", "num_ab", "s_ab", "qordera", "qorderb", "q1"],
            secondary_cols=["sid", "num_ab", "s_ab", "qordera", "qorderb", "q1"],
            primary_join="id",
            secondary_join="sid",
            mode="auto",
            threshold=85,
            top_n=5,
            manual_mapping={},
        )
        self.assertEqual(mapping.get("q1"), "q1")
        for column in ("num_ab", "s_ab", "qordera", "qorderb"):
            self.assertEqual((mapping.get(column), _methods.get(column)), (column, "auto_exact"), column)

    def test_split_and_order_columns_merge_onto_same_named_columns(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            out_dir = Path(temp_dir)
            primary_path = out_dir / "NPA3787.csv"
            secondary_path = out_dir / "NPA3731sbts.csv"

            primary_df = pd.DataFrame(
                {
                    "survnum": ["1", "2"],
                    "q1": ["A", "B"],
                    "num_ab": ["1", "2"],
                    "s_ab": ["A", "B"],
                    "qordera": ["M", "N"],
                    "qorderb": ["X", "Y"],
                }
            )
            secondary_df = pd.DataFrame(
                {
                    "_survnum": ["3", "4"],
                    "q1": ["C", "D"],
                    "num_ab": ["9", "8"],
                    "s_ab": ["N", "M"],
                    "qordera": ["U", "V"],
                    "qorderb": ["R", "S"],
                }
            )
            primary_df.to_csv(primary_path, index=False)
            secondary_df.to_csv(secondary_path, index=False)

            options = MergeOptions(
                primary_path=primary_path,
                secondary_path=secondary_path,
                primary_join="survnum",
                secondary_join="_survnum",
                conflict_policy="skip",
                output_mode="new_file",
                report_enabled=False,
                archive_secondary=False,
            )
            result = run_merge(options)
            merged = pd.read_csv(result.output_path, dtype=str)
            cols = list(merged.columns)

            # Split and question-order columns map onto the secondary's own columns
            # instead of being appended under the survey prefix.
            for column in ("num_ab", "s_ab", "qordera", "qorderb"):
                self.assertIn(column, cols)
                self.assertNotIn(f"3731_{column}", cols)
            # The trend file has no timeseries column, so its rows are wave 1 (first) and this survey's wave 2.
            self.assertEqual(list(merged["qordera"]), ["U", "V", "M", "N"])
            self.assertEqual(list(merged["num_ab"]), ["9", "8", "1", "2"])
            self.assertEqual(list(merged["timeseries"]), ["1", "1", "2", "2"])

    def test_validate_options_blocks_mismatched_output_extension(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            out_dir = Path(temp_dir)
            sample = generate_sample_files(
                output_dir=out_dir,
                file_format="csv",
                prefix="ext_case",
                primary_rows=5,
                secondary_rows=4,
            )
            bad_options = MergeOptions(
                primary_path=sample.primary_path,
                secondary_path=sample.secondary_path,
                output_mode="new_file",
                output_path=out_dir / "bad_output.xlsx",
                report_enabled=False,
                archive_secondary=False,
            )
            with self.assertRaises(ValueError):
                validate_options(bad_options)

    def test_conflict_policy_behaviors(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            out_dir = Path(temp_dir)
            sample = generate_sample_files(
                output_dir=out_dir,
                file_format="csv",
                prefix="conflict_case",
                primary_rows=6,
                secondary_rows=5,
            )

            base_kwargs = dict(
                primary_path=sample.primary_path,
                secondary_path=sample.secondary_path,
                primary_join="respondent_id",
                secondary_join="respondent_id",
                mapping_mode="manual_only",
                manual_mapping={"first_name": "fname", "last_name": "lname"},
                output_mode="new_file",
                report_enabled=False,
                archive_secondary=False,
            )

            skip_opts = MergeOptions(
                **base_kwargs,
                conflict_policy="skip",
                output_path=out_dir / "skip.csv",
            )
            skip_result = run_merge(skip_opts)
            self.assertEqual(skip_result.conflict_rows, 1)
            self.assertEqual(skip_result.secondary_rows_input, 5)
            self.assertEqual(skip_result.secondary_rows_used, 4)

            append_opts = MergeOptions(
                **base_kwargs,
                conflict_policy="append",
                output_path=out_dir / "append.csv",
            )
            append_result = run_merge(append_opts)
            self.assertEqual(append_result.conflict_rows, 1)
            self.assertEqual(append_result.secondary_rows_used, 5)

            abort_opts = MergeOptions(
                **base_kwargs,
                conflict_policy="abort",
                output_path=out_dir / "abort.csv",
            )
            with self.assertRaises(ValueError):
                run_merge(abort_opts)

    def test_secondary_duplicate_abort_policy(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            out_dir = Path(temp_dir)
            sample = generate_sample_files(
                output_dir=out_dir,
                file_format="csv",
                prefix="dup_abort_case",
                primary_rows=6,
                secondary_rows=5,
            )
            secondary_df = pd.read_csv(sample.secondary_path, dtype=str)
            secondary_df.loc[len(secondary_df)] = secondary_df.loc[0]
            secondary_df.to_csv(sample.secondary_path, index=False)

            options = MergeOptions(
                primary_path=sample.primary_path,
                secondary_path=sample.secondary_path,
                primary_join="respondent_id",
                secondary_join="respondent_id",
                duplicate_policy_secondary="abort",
                conflict_policy="skip",
                output_mode="new_file",
                output_path=out_dir / "out.csv",
                report_enabled=False,
                archive_secondary=False,
            )
            with self.assertRaises(ValueError):
                run_merge(options)

    def test_duplicate_policies_use_survnum_timeseries_identity(self) -> None:
        out_dir = self._tmpdir()
        primary_path = out_dir / "primary.csv"
        secondary_path = out_dir / "secondary.csv"

        pd.DataFrame(
            {
                "survnum": ["1", "1", "2"],
                "timeseries": ["1", "2", "1"],
                "q1": ["A", "B", "C"],
            }
        ).to_csv(primary_path, index=False)
        pd.DataFrame(
            {
                "survnum": ["4", "4"],
                "timeseries": ["1", "1"],
                "q1": ["D", "E"],
            }
        ).to_csv(secondary_path, index=False)

        base_kwargs = dict(
            primary_path=primary_path,
            secondary_path=secondary_path,
            primary_join="survnum",
            secondary_join="survnum",
            mapping_mode="manual_only",
            manual_mapping={"timeseries": "timeseries", "q1": "q1"},
            duplicate_policy_primary="abort",
            conflict_policy="skip",
            output_mode="new_file",
            report_enabled=False,
            archive_secondary=False,
        )
        options = MergeOptions(**base_kwargs, output_path=out_dir / "merged.csv")

        analysis = analyze_merge(options)
        self.assertEqual(analysis.primary_duplicate_rows, 0)
        self.assertEqual(analysis.secondary_duplicate_rows, 2)

        result = run_merge(options)
        self.assertEqual(result.primary_duplicate_rows, 0)
        self.assertEqual(result.secondary_duplicate_rows, 2)

        abort_options = MergeOptions(
            **base_kwargs,
            duplicate_policy_secondary="abort",
            output_path=out_dir / "abort.csv",
        )
        with self.assertRaises(ValueError):
            run_merge(abort_options)

    def test_conflict_policy_uses_survnum_timeseries_identity(self) -> None:
        out_dir = self._tmpdir()
        primary_path = out_dir / "primary.csv"
        secondary_path = out_dir / "secondary.csv"
        output_path = out_dir / "merged.csv"

        pd.DataFrame(
            {
                "survnum": ["1", "2"],
                "timeseries": ["1", "1"],
                "q1": ["A", "B"],
            }
        ).to_csv(primary_path, index=False)
        pd.DataFrame(
            {
                "survnum": ["1", "2", "3"],
                "timeseries": ["2", "1", "1"],
                "q1": ["C", "D", "E"],
            }
        ).to_csv(secondary_path, index=False)

        options = MergeOptions(
            primary_path=primary_path,
            secondary_path=secondary_path,
            primary_join="survnum",
            secondary_join="survnum",
            mapping_mode="manual_only",
            manual_mapping={"timeseries": "timeseries", "q1": "q1"},
            conflict_policy="skip",
            output_mode="new_file",
            output_path=output_path,
            report_enabled=False,
            archive_secondary=False,
        )

        analysis = analyze_merge(options)
        self.assertEqual(analysis.conflict_rows, 1)

        result = run_merge(options)
        self.assertEqual(result.conflict_rows, 1)
        self.assertEqual(result.secondary_rows_used, 2)

        merged = pd.read_csv(output_path, dtype=str)
        identity_pairs = set(zip(merged["survnum"], merged["timeseries"]))
        self.assertIn(("1", "2"), identity_pairs)
        self.assertIn(("3", "1"), identity_pairs)

    def test_join_auto_normalizes_survnum_underscore_variant(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            out_dir = Path(temp_dir)
            primary_path = out_dir / "primary.csv"
            secondary_path = out_dir / "secondary.csv"
            out_path = out_dir / "merged.csv"

            primary_df = pd.DataFrame(
                {
                    "survnum": ["1", "2"],
                    "q1": ["A", "B"],
                }
            )
            secondary_df = pd.DataFrame(
                {
                    "_survnum": ["3", "4"],
                    "q1": ["C", "D"],
                }
            )
            primary_df.to_csv(primary_path, index=False)
            secondary_df.to_csv(secondary_path, index=False)

            options = MergeOptions(
                primary_path=primary_path,
                secondary_path=secondary_path,
                primary_join="survnum",
                # Intentionally request survnum (without underscore) while
                # secondary file stores _survnum.
                secondary_join="survnum",
                conflict_policy="skip",
                row_order="primary_first",
                output_mode="new_file",
                output_path=out_path,
                report_enabled=False,
                archive_secondary=False,
            )
            result = run_merge(options)
            merged = pd.read_csv(result.output_path, dtype=str)

            self.assertEqual(len(merged), 4)
            self.assertIn("survnum", merged.columns)
            self.assertEqual(merged.iloc[2]["survnum"], "3")
            self.assertEqual(merged.iloc[3]["q1"], "D")

    def test_xlsx_write_modes_preserve_and_replace(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            out_dir = Path(temp_dir)
            sample = generate_sample_files(
                output_dir=out_dir,
                file_format="xlsx",
                prefix="xlsx_mode_case",
                primary_rows=6,
                secondary_rows=5,
            )

            meta_df = pd.DataFrame({"meta_key": ["a", "b"], "meta_value": ["1", "2"]})
            with pd.ExcelWriter(
                sample.primary_path,
                engine="openpyxl",
                mode="a",
                if_sheet_exists="replace",
            ) as writer:
                meta_df.to_excel(writer, index=False, sheet_name="meta")

            preserve_options = MergeOptions(
                primary_path=sample.primary_path,
                secondary_path=sample.secondary_path,
                primary_sheet="PrimaryData",
                secondary_sheet="SecondaryData",
                primary_join="respondent_id",
                secondary_join="respondent_id",
                conflict_policy="skip",
                output_mode="new_file",
                output_path=out_dir / "preserve.xlsx",
                xlsx_write_mode="preserve_sheets",
                report_enabled=False,
                archive_secondary=False,
            )
            run_merge(preserve_options)
            with pd.ExcelFile(preserve_options.output_path) as xls:
                preserve_sheets = xls.sheet_names
            self.assertIn("meta", preserve_sheets)
            self.assertIn("merged", preserve_sheets)

            replace_options = MergeOptions(
                primary_path=sample.primary_path,
                secondary_path=sample.secondary_path,
                primary_sheet="PrimaryData",
                secondary_sheet="SecondaryData",
                primary_join="respondent_id",
                secondary_join="respondent_id",
                conflict_policy="skip",
                output_mode="new_file",
                output_path=out_dir / "replace.xlsx",
                xlsx_write_mode="replace_workbook",
                report_enabled=False,
                archive_secondary=False,
            )
            run_merge(replace_options)
            with pd.ExcelFile(replace_options.output_path) as xls:
                replace_sheets = xls.sheet_names
            self.assertEqual(replace_sheets, ["merged"])

    def test_timeseries_secondary_layers_primary_and_prefixes_unmapped_columns(self) -> None:
        out_dir = self._tmpdir()
        primary_path = out_dir / "NPA3789.csv"
        secondary_path = out_dir / "NPA3777tsSB.csv"

        primary_df = pd.DataFrame(
            {
                "survnum": ["1", "2"],
                "q1": ["A", "B"],
            }
        )
        secondary_df = pd.DataFrame(
            {
                "survnum": ["1", "3"],
                "timeseries": ["1", "2"],
                "q1": ["C", "D"],
                "q2": ["X", "Y"],
                "3777_legacy": ["L1", "L2"],
                "legacy_flag": ["A", "B"],
            }
        )
        primary_df.to_csv(primary_path, index=False)
        secondary_df.to_csv(secondary_path, index=False)

        options = MergeOptions(
            primary_path=primary_path,
            secondary_path=secondary_path,
            primary_join="survnum",
            secondary_join="survnum",
            conflict_policy="skip",
            output_mode="new_file",
            report_enabled=False,
            archive_secondary=False,
        )
        result = run_merge(options)
        self.assertEqual(result.output_path.name, "NPA3789ts.csv")
        self.assertEqual(result.conflict_rows, 0)
        self.assertEqual(result.secondary_rows_used, 2)
        self.assertEqual(result.secondary_rows_input, 2)

        merged = pd.read_csv(result.output_path, dtype=str)
        self.assertIn("timeseries", merged.columns)
        self.assertIn("3777_q2", merged.columns)
        self.assertIn("3777_legacy", merged.columns)
        # Only question columns get the survey prefix; legacy_flag keeps its name.
        self.assertIn("legacy_flag", merged.columns)
        self.assertNotIn("3777_legacy_flag", merged.columns)
        self.assertEqual(merged.iloc[0]["timeseries"], "1")
        self.assertEqual(merged.iloc[1]["timeseries"], "2")
        self.assertEqual(merged.iloc[2]["timeseries"], "3")
        self.assertEqual(merged.iloc[3]["timeseries"], "3")
        self.assertEqual(merged.iloc[0]["3777_q2"], "X")
        self.assertEqual(merged.iloc[1]["3777_legacy"], "L2")
        self.assertEqual(merged.iloc[0]["legacy_flag"], "A")

    def _merge_without_timeseries(self, primary_name: str, secondary_name: str, **extra) -> pd.DataFrame:
        """Merge two files that have no timeseries column; returns the merged rows."""
        out_dir = self._tmpdir()
        primary_path = out_dir / primary_name
        secondary_path = out_dir / secondary_name
        pd.DataFrame({"survnum": ["1", "2"], "q1": ["A", "B"]}).to_csv(primary_path, index=False)
        pd.DataFrame({"survnum": ["1", "3", "4"], "q1": ["C", "D", "E"]}).to_csv(secondary_path, index=False)
        options = MergeOptions(
            primary_path=primary_path,
            secondary_path=secondary_path,
            primary_join="survnum",
            secondary_join="survnum",
            conflict_policy="skip",
            output_mode="new_file",
            report_enabled=False,
            archive_secondary=False,
            **extra,
        )
        result = run_merge(options)
        self.assertEqual(pd.read_csv(secondary_path, dtype=str).columns.tolist(), ["survnum", "q1"])  # input untouched
        merged = pd.read_csv(result.output_path, dtype=str)
        merged.attrs["output_name"] = result.output_path.name
        return merged

    def test_first_merge_onto_a_benchmark_without_timeseries_numbers_both_waves(self) -> None:
        """NPA3889 onto the NPA3778SB benchmark, neither with a timeseries column."""
        merged = self._merge_without_timeseries("NPA3889.csv", "NPA3778SB.csv")

        self.assertEqual(merged.attrs["output_name"], "NPA3889ts.csv")
        self.assertEqual(merged["timeseries"].tolist(), ["1", "1", "1", "2", "2"])  # benchmark first, then this wave
        self.assertEqual(merged["q1"].tolist(), ["C", "D", "E", "A", "B"])
        self.assertEqual(merged["survnum"].tolist(), ["1", "3", "4", "1", "2"])  # survnum 1 in both waves: kept

    def test_trend_file_without_timeseries_becomes_wave_one(self) -> None:
        for row_order in ("secondary_first", "primary_first"):
            with self.subTest(row_order=row_order):
                merged = self._merge_without_timeseries("NPA3889.csv", "NPA3880ts.csv", row_order=row_order)
                self.assertEqual(merged["timeseries"].tolist(), ["1", "1", "1", "2", "2"])
                self.assertEqual(merged["q1"].tolist(), ["C", "D", "E", "A", "B"])

    def test_same_survey_files_without_timeseries_are_not_a_trend(self) -> None:
        merged = self._merge_without_timeseries("NPA3889.csv", "NPA3889 Day 1.csv")

        self.assertNotIn("timeseries", merged.columns)
        self.assertTrue(merged.attrs["output_name"].startswith("NPA3889_merged_"))

    def test_sb_secondary_file_is_treated_like_regular_non_ts_data(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            out_dir = Path(temp_dir)
            primary_path = out_dir / "NPA3789.csv"
            secondary_path = out_dir / "NPA3763SB.csv"

            primary_df = pd.DataFrame(
                {
                    "survnum": ["1", "2"],
                    "q1": ["A", "B"],
                }
            )
            secondary_df = pd.DataFrame(
                {
                    "survnum": ["3", "4"],
                    "timeseries": ["1", "2"],
                    "q1": ["C", "D"],
                }
            )
            primary_df.to_csv(primary_path, index=False)
            secondary_df.to_csv(secondary_path, index=False)

            options = MergeOptions(
                primary_path=primary_path,
                secondary_path=secondary_path,
                primary_join="survnum",
                secondary_join="survnum",
                mapping_mode="manual_only",
                manual_mapping={"q1": "q1"},
                conflict_policy="skip",
                output_mode="new_file",
                report_enabled=False,
                archive_secondary=False,
            )
            result = run_merge(options)

            self.assertNotEqual(result.output_path.name, "NPA3789ts.csv")
            self.assertTrue(result.output_path.name.startswith("NPA3789_merged_"))
            merged = pd.read_csv(result.output_path, dtype=str)
            self.assertIn("3763_timeseries", merged.columns)
            ts_values = sorted([v for v in merged["3763_timeseries"].dropna().tolist()])
            self.assertEqual(ts_values, ["1", "2"])

    def test_timeseries_next_code_defaults_to_one_when_secondary_is_blank(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            out_dir = Path(temp_dir)
            primary_path = out_dir / "NPA3789.csv"
            secondary_path = out_dir / "NPA3777ts.csv"

            primary_df = pd.DataFrame(
                {
                    "survnum": ["1", "2"],
                    "q1": ["A", "B"],
                }
            )
            secondary_df = pd.DataFrame(
                {
                    "survnum": ["3", "4"],
                    "timeseries": ["", ""],
                    "q1": ["C", "D"],
                }
            )
            primary_df.to_csv(primary_path, index=False)
            secondary_df.to_csv(secondary_path, index=False)

            options = MergeOptions(
                primary_path=primary_path,
                secondary_path=secondary_path,
                primary_join="survnum",
                secondary_join="survnum",
                conflict_policy="skip",
                output_mode="new_file",
                report_enabled=False,
                archive_secondary=False,
            )
            result = run_merge(options)
            self.assertEqual(result.output_path.name, "NPA3789ts.csv")
            merged = pd.read_csv(result.output_path, dtype=str)
            self.assertEqual(merged.iloc[0]["timeseries"], "1")
            self.assertEqual(merged.iloc[1]["timeseries"], "1")

    def test_timeseries_unmapped_open_end_companions_are_prefixed_with_secondary_code(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            out_dir = Path(temp_dir)
            primary_path = out_dir / "NPA3787.csv"
            secondary_path = out_dir / "NPA3731ts.csv"

            primary_df = pd.DataFrame(
                {
                    "survnum": ["1", "2"],
                    "q1": ["A", "B"],
                    "q15": ["p1", "p2"],
                    "c15_1": ["pa", "pb"],
                    "c15_2": ["pc", "pd"],
                    "c15_3": ["pe", "pf"],
                }
            )
            secondary_df = pd.DataFrame(
                {
                    "survnum": ["3", "4"],
                    "timeseries": ["1", "2"],
                    "q1": ["C", "D"],
                    "q15oe": ["s1", "s2"],
                    "c15_1": ["sa", "sb"],
                    "c15_2": ["sc", "sd"],
                    "c15_3": ["se", "sf"],
                }
            )
            primary_df.to_csv(primary_path, index=False)
            secondary_df.to_csv(secondary_path, index=False)

            options = MergeOptions(
                primary_path=primary_path,
                secondary_path=secondary_path,
                primary_join="survnum",
                secondary_join="survnum",
                mapping_mode="manual_only",
                manual_mapping={"q1": "q1"},
                conflict_policy="skip",
                output_mode="new_file",
                report_enabled=False,
                archive_secondary=False,
            )
            result = run_merge(options)
            merged = pd.read_csv(result.output_path, dtype=str)
            cols = list(merged.columns)

            self.assertIn("3731_q15oe", cols)
            self.assertIn("3731_c15_1", cols)
            self.assertIn("3731_c15_2", cols)
            self.assertIn("3731_c15_3", cols)
            self.assertNotIn("c15_1_2", cols)
            self.assertNotIn("c15_2_2", cols)
            self.assertNotIn("c15_3_2", cols)

            idx_q = cols.index("3731_q15oe")
            idx_c1 = cols.index("3731_c15_1")
            idx_c2 = cols.index("3731_c15_2")
            idx_c3 = cols.index("3731_c15_3")
            self.assertLess(idx_q, idx_c1)
            self.assertLess(idx_c1, idx_c2)
            self.assertLess(idx_c2, idx_c3)

    def test_unmapped_secondary_columns_sort_by_code_desc_then_other(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            out_dir = Path(temp_dir)
            primary_path = out_dir / "NPA4000.csv"
            secondary_path = out_dir / "NPA3999ts.csv"

            primary_df = pd.DataFrame(
                {
                    "survnum": ["1", "2"],
                    "q1": ["A", "B"],
                }
            )
            secondary_df = pd.DataFrame(
                {
                    "survnum": ["3", "4"],
                    "timeseries": ["1", "2"],
                    "q1": ["C", "D"],
                    "3710_q7aw": ["w1", "w2"],
                    "3696_q22aw": ["u1", "u2"],
                    "3634_q12a": ["x1", "x2"],
                    "3710_q9": ["y1", "y2"],
                    "3777_c5_1": ["z1", "z2"],
                    "3777_c5_2": ["z3", "z4"],
                    "legacy_flag": ["L1", "L2"],
                    "misc_note": ["M1", "M2"],
                }
            )
            primary_df.to_csv(primary_path, index=False)
            secondary_df.to_csv(secondary_path, index=False)

            options = MergeOptions(
                primary_path=primary_path,
                secondary_path=secondary_path,
                primary_join="survnum",
                secondary_join="survnum",
                conflict_policy="skip",
                output_mode="new_file",
                report_enabled=False,
                archive_secondary=False,
            )
            result = run_merge(options)
            merged = pd.read_csv(result.output_path, dtype=str)
            cols = list(merged.columns)

            idx_3777_c1 = cols.index("3777_c5_1")
            idx_3777_c2 = cols.index("3777_c5_2")
            idx_3710_q7aw = cols.index("3710_q7aw")
            idx_3696_q22aw = cols.index("3696_q22aw")
            idx_3710_q9 = cols.index("3710_q9")
            idx_3634_q12a = cols.index("3634_q12a")
            idx_legacy = cols.index("legacy_flag")  # non-question: no survey prefix
            idx_misc = cols.index("misc_note")

            self.assertLess(idx_legacy, idx_3777_c1)
            self.assertLess(idx_misc, idx_3777_c1)
            self.assertLess(idx_3777_c1, idx_3710_q9)
            self.assertLess(idx_3777_c2, idx_3710_q9)
            self.assertLess(idx_3710_q7aw, idx_3696_q22aw)
            self.assertLess(idx_3710_q9, idx_3634_q12a)

    def test_timeseries_unmapped_collision_raises_and_requires_debug(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            out_dir = Path(temp_dir)
            primary_path = out_dir / "NPA3787.csv"
            secondary_path = out_dir / "NPA3731ts.csv"

            primary_df = pd.DataFrame(
                {
                    "survnum": ["1", "2"],
                    "q1": ["A", "B"],
                    "3731_q2": ["X", "Y"],
                }
            )
            secondary_df = pd.DataFrame(
                {
                    "survnum": ["3", "4"],
                    "timeseries": ["1", "2"],
                    "q1": ["C", "D"],
                    "q2": ["M", "N"],
                }
            )
            primary_df.to_csv(primary_path, index=False)
            secondary_df.to_csv(secondary_path, index=False)

            options = MergeOptions(
                primary_path=primary_path,
                secondary_path=secondary_path,
                primary_join="survnum",
                secondary_join="survnum",
                mapping_mode="manual_only",
                manual_mapping={"q1": "q1"},
                conflict_policy="skip",
                output_mode="new_file",
                report_enabled=False,
                archive_secondary=False,
            )
            with self.assertRaisesRegex(ValueError, "Unmapped secondary column collision"):
                run_merge(options)

    def test_non_timeseries_duplicate_question_collision_is_prefixed(self) -> None:
        out_dir = self._tmpdir()
        primary_path = out_dir / "NPA3787.csv"
        secondary_path = out_dir / "NPA3787sb.csv"

        primary_df = pd.DataFrame(
            {
                "survnum": ["1", "2"],
                "q1": ["A", "B"],
                "q5a": ["X", "Y"],
            }
        )
        secondary_df = pd.DataFrame(
            {
                "survnum": ["3", "4"],
                "q1": ["C", "D"],
                "q5a": ["M", "N"],
            }
        )
        primary_df.to_csv(primary_path, index=False)
        secondary_df.to_csv(secondary_path, index=False)

        options = MergeOptions(
            primary_path=primary_path,
            secondary_path=secondary_path,
            primary_join="survnum",
            secondary_join="survnum",
            mapping_mode="manual_only",
            manual_mapping={"q1": "q1"},
            conflict_policy="skip",
            output_mode="new_file",
            report_enabled=False,
            archive_secondary=False,
        )
        result = run_merge(options)
        merged = pd.read_csv(result.output_path, dtype=str)
        cols = list(merged.columns)

        self.assertIn("q5a", cols)
        self.assertIn("3787_q5a", cols)
        self.assertNotIn("secondary_q5a", cols)
        self.assertEqual(cols.count("q5a"), 1)

    def test_current_series_wa_wb_extras_come_last_in_their_block(self) -> None:
        from sheet_merge_core import build_timeseries_extra_mapping

        extras = build_timeseries_extra_mapping(
            primary_cols=["survnum", "q1"],
            secondary_cols=["survnum", "q19wa", "q19wb", "qsplit", "q18", "3880_WEIGHT", "q21wa", "3869_q22wa", "3869_q5"],
            mapping={"survnum": "survnum"},
            secondary_join="survnum",
            secondary_code="3880",
        )
        self.assertEqual(
            list(extras),
            ["qsplit", "3880_q18", "3880_WEIGHT", "3880_q19wa", "3880_q19wb", "3880_q21wa", "3869_q22wa", "3869_q5"],
        )

    def test_split_and_sample_type_columns_keep_their_names_when_carried(self) -> None:
        # num_ab / num_cd / qstype are one column across waves; questions keep their job code.
        from sheet_merge_core import build_timeseries_extra_mapping

        extras = build_timeseries_extra_mapping(
            primary_cols=["survnum", "q1"],
            secondary_cols=["survnum", "qstype", "num_ab", "num_cd", "q6", "c16_1"],
            mapping={"survnum": "survnum"},
            secondary_join="survnum",
            secondary_code="3880",
        )
        self.assertEqual(extras, {"qstype": "qstype", "num_ab": "num_ab", "num_cd": "num_cd",
                                  "3880_q6": "q6", "3880_c16_1": "c16_1"})

    def test_open_end_codes_follow_their_question_or_take_the_job_code(self) -> None:
        # Earlier q16 is this wave's q14: its codes c16_k go to c14_k. This wave's own
        # c16_k (another question) must not take the earlier c16_k by name.
        mapping, methods, _scores = build_mapping(
            primary_cols=["id", "q14", "c14_1", "c14_2", "q16", "c16_1"],
            secondary_cols=["sid", "q16", "c16_1", "c16_2", "q18"],
            primary_join="id",
            secondary_join="sid",
            mode="auto",
            threshold=85,
            top_n=5,
            manual_mapping={"q14": "q16"},
        )
        self.assertEqual(mapping.get("c14_1"), "c16_1")
        self.assertEqual(mapping.get("c14_2"), "c16_2")
        self.assertEqual(methods.get("c14_1"), "auto_code_follow")
        self.assertNotIn("c16_1", mapping)

        # A manual mapping of a code column stays.
        mapping, methods, _scores = build_mapping(
            primary_cols=["id", "q14", "c14_1"], secondary_cols=["sid", "q16", "c16_1", "c9_1"],
            primary_join="id", secondary_join="sid", mode="manual_only", threshold=85, top_n=5,
            manual_mapping={"q14": "q16", "c14_1": "c9_1"},
        )
        self.assertEqual((mapping.get("c14_1"), methods.get("c14_1")), ("c9_1", "manual"))

    def test_open_end_codes_without_a_column_this_wave_follow_a_txt_mapping(self) -> None:
        from sheet_merge_core import build_timeseries_extra_mapping

        # NPA3886: the earlier Q16_TXT is this wave's Q14_TXT, its Q18_TXT this wave's Q16_TXT;
        # this wave's codes are not in the data yet. Q20 was not asked: its codes keep the job code.
        extras = build_timeseries_extra_mapping(
            primary_cols=["survnum", "Q14_TXT", "Q16_TXT"],
            secondary_cols=["survnum", "Q16_TXT", "C16_1", "C16_2", "Q18_TXT", "C18_1", "Q20", "C20_1",
                            "3711_C16_1"],
            mapping={"survnum": "survnum", "Q14_TXT": "Q16_TXT", "Q16_TXT": "Q18_TXT"},
            secondary_join="survnum",
            secondary_code="3860",
        )
        self.assertEqual(extras["C14_1"], "C16_1")
        self.assertEqual(extras["C14_2"], "C16_2")
        self.assertEqual(extras["C16_1"], "C18_1")
        self.assertEqual(extras["3860_C20_1"], "C20_1")
        self.assertEqual(extras["3711_C16_1"], "3711_C16_1")  # older waves' codes keep their own code

    def test_trend_merge_in_data_merge_is_copied_to_data(self) -> None:
        from sheet_merge_core import copy_trend_file_to_data

        with tempfile.TemporaryDirectory() as temp_dir:
            merge = Path(temp_dir) / "NPA4000 Week 2" / "Data" / "Merge"
            merge.mkdir(parents=True)
            pd.DataFrame({"survnum": ["1"], "q1": ["A"]}).to_csv(merge / "NPA4000.csv", index=False)
            pd.DataFrame({"survnum": ["2"], "timeseries": ["1"], "q1": ["B"]}).to_csv(
                merge / "NPA3999ts.csv", index=False
            )
            data_copy = merge.parent / "NPA4000ts.csv"
            data_copy.write_text("edited by hand", encoding="utf-8")

            result = run_merge(
                MergeOptions(
                    primary_path=merge / "NPA4000.csv",
                    secondary_path=merge / "NPA3999ts.csv",
                    primary_join="survnum",
                    secondary_join="survnum",
                    output_path=merge / "NPA4000ts.csv",
                    report_enabled=False,
                    archive_secondary=False,
                )
            )

            self.assertEqual(result.data_copy_path, data_copy)
            self.assertEqual(data_copy.read_bytes(), result.output_path.read_bytes())
            backups = list((merge / "Backups").glob("*/Data_NPA4000ts.csv"))
            self.assertEqual([p.read_text(encoding="utf-8") for p in backups], ["edited by hand"])

            # Outputs outside Data\Merge are not copied anywhere.
            elsewhere = Path(temp_dir) / "loose" / "NPA4000ts.csv"
            elsewhere.parent.mkdir()
            elsewhere.write_text("x", encoding="utf-8")
            self.assertIsNone(copy_trend_file_to_data(elsewhere))

    def test_wa_wb_columns_follow_their_base_question_not_exact_names(self) -> None:
        from sheet_merge_core import apply_w_dependent_mapping, build_mapping

        primary = ["survnum", "q7", "q7wa", "q7wb", "q8", "q8wa", "q8wb"]
        secondary = ["survnum", "q6", "q6wa", "q6wb", "q7", "q7wa", "q7wb", "3869_q22wa"]

        # Name-only: wa/wb are not matched by name, they follow q7 <- q7 and q8 (unmapped).
        mapping, method, _score = build_mapping(primary, secondary, "survnum", "survnum", "auto", 85, 5, {})
        self.assertEqual((mapping["q7wa"], method["q7wa"]), ("q7wa", "auto_w_follow"))
        self.assertNotIn("q8wa", mapping)

        # The NPA3887 case: q7 <- q6 and q8 <- q7 (reviewed), so the wa/wb pairs shift with them.
        mapping, method, _score = build_mapping(
            primary, secondary, "survnum", "survnum", "auto", 85, 5, {"q7": "q6", "q8": "q7"}
        )
        self.assertEqual(
            {col: mapping.get(col) for col in ("q7wa", "q7wb", "q8wa", "q8wb")},
            {"q7wa": "q6wa", "q7wb": "q6wb", "q8wa": "q7wa", "q8wb": "q7wb"},
        )
        self.assertEqual(method["q8wb"], "auto_w_follow")

        # A manual wa mapping wins; a stale automatic one is replaced.
        mapping = {"survnum": "survnum", "q7": "q6", "q7wa": "q7wa", "q7wb": "q7wb"}
        method = {"q7wa": "manual", "q7wb": "auto_exact"}
        apply_w_dependent_mapping(
            primary_cols=primary, secondary_cols=secondary, primary_join="survnum",
            mapping=mapping, method=method, score={}, protected_primary_columns={"q7wa"},
        )
        self.assertEqual((mapping["q7wa"], mapping["q7wb"]), ("q7wa", "q6wb"))

        # Prefixed bases follow into the same survey's columns.
        mapping = {"survnum": "survnum", "q22": "3869_q22"}
        apply_w_dependent_mapping(
            primary_cols=["survnum", "q22", "q22wa"], secondary_cols=secondary + ["3869_q22"],
            primary_join="survnum", mapping=mapping, method={}, score={},
        )
        self.assertEqual(mapping["q22wa"], "3869_q22wa")

    def test_merge_folder_defaults_pick_current_and_earlier_wave_files(self) -> None:
        from sheet_merge_core import merge_folder_defaults

        with tempfile.TemporaryDirectory() as temp_dir:
            merge = Path(temp_dir) / "Merge"
            merge.mkdir()
            for name in (
                "NPA3887.csv",
                "NPA3887ts.csv",  # last run's output: not a secondary candidate
                "NPA3880ts.csv",
                "NPA3880tsSB.csv",
                "NPA3880tsSB - backup.csv",
                "NPA3887 Stelson PA-10 Track Week 2 Final 10.19.26JSON.json",
                "NPA3880 Stelson PA-10 Track Week 3 FinalJSON.json",
            ):
                (merge / name).write_text("x", encoding="utf-8")

            found = merge_folder_defaults(merge, "NPA3887")

            self.assertEqual(
                {key: path.name for key, path in found.items()},
                {
                    "primary": "NPA3887.csv",
                    "secondary": "NPA3880tsSB.csv",
                    "output": "NPA3887ts.csv",
                    "primary_survey_json": "NPA3887 Stelson PA-10 Track Week 2 Final 10.19.26JSON.json",
                    "secondary_survey_json": "NPA3880 Stelson PA-10 Track Week 3 FinalJSON.json",
                },
            )
            self.assertEqual(merge_folder_defaults(Path(temp_dir) / "missing", "NPA3887"), {})

            # A test copy opened as NPA3887PT keeps its data as NPA3887pt.csv.
            (merge / "NPA3887.csv").unlink()
            (merge / "NPA3887pt.csv").write_text("x", encoding="utf-8")
            self.assertEqual(merge_folder_defaults(merge, "NPA3887PT")["primary"].name, "NPA3887pt.csv")

    def test_merge_writes_master_and_survey_catalog_json_with_history(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir) / "NPA_Surveys"
            primary_dir = root / "NPA5000"
            secondary_dir = root / "NPA4999"
            primary_dir.mkdir(parents=True, exist_ok=True)
            secondary_dir.mkdir(parents=True, exist_ok=True)

            primary_path = primary_dir / "NPA5000.csv"
            secondary_path = secondary_dir / "NPA4999ts.csv"

            primary_df = pd.DataFrame(
                {
                    "survnum": ["1", "2"],
                    "q1": ["A", "B"],
                    "region": ["North", "South"],
                }
            )
            secondary_df = pd.DataFrame(
                {
                    "survnum": ["3", "4"],
                    "timeseries": ["1", "2"],
                    "q1": ["C", "D"],
                    "q2": ["M", "N"],
                    "region": ["East", "West"],
                    "source_bucket": ["S1", "S2"],
                }
            )
            primary_df.to_csv(primary_path, index=False)
            secondary_df.to_csv(secondary_path, index=False)

            options = MergeOptions(
                primary_path=primary_path,
                secondary_path=secondary_path,
                primary_join="survnum",
                secondary_join="survnum",
                mapping_mode="manual_only",
                manual_mapping={"q1": "q1", "region": "region"},
                conflict_policy="skip",
                output_mode="new_file",
                report_enabled=False,
                archive_secondary=False,
            )
            result = run_merge(options)

            self.assertIsNotNone(result.catalog_master_path)
            self.assertIsNotNone(result.catalog_survey_path)
            self.assertIsNotNone(result.catalog_run_path)
            assert result.catalog_master_path is not None
            assert result.catalog_survey_path is not None
            assert result.catalog_run_path is not None

            self.assertTrue(result.catalog_master_path.exists())
            self.assertTrue(result.catalog_survey_path.exists())
            self.assertTrue(result.catalog_run_path.exists())
            self.assertEqual(result.catalog_master_path, root / "Catalog" / "timeseries_master.json")
            # The output's own catalog sits in Catalog beside the output.
            self.assertEqual(result.catalog_survey_path.parent, result.output_path.parent / "Catalog")

            master = json.loads(result.catalog_master_path.read_text(encoding="utf-8"))
            self.assertIn("runs", master)
            self.assertEqual(len(master["runs"]), 1)
            self.assertIn("surveys", master)
            self.assertIn("5000", master["surveys"])

            survey_entry = master["surveys"]["5000"]
            self.assertIn("linked_columns", survey_entry)
            self.assertIn("q1", survey_entry["linked_columns"])
            self.assertIn("source_bucket", survey_entry["linked_columns"])  # non-question: no prefix
            self.assertTrue(survey_entry["linked_columns"]["q1"]["manual_confirmed"])

            survey_json = json.loads(result.catalog_survey_path.read_text(encoding="utf-8"))
            self.assertEqual(survey_json["primary_code"], "5000")
            self.assertIn("linked_columns", survey_json)
            self.assertIn("q1", survey_json["linked_columns"])

            run_json = json.loads(result.catalog_run_path.read_text(encoding="utf-8"))
            self.assertEqual(run_json["primary_code"], "5000")
            self.assertEqual(run_json["secondary_code"], "4999")
            self.assertGreaterEqual(run_json["linked_count"], 1)
            self.assertEqual(run_json["manual_link_count"], 2)

    def test_merge_moves_an_older_jobs_loose_catalog_files_into_catalog(self) -> None:
        merge = self._tmpdir() / "Data" / "Merge"
        merge.mkdir(parents=True)
        primary_path = merge / "NPA3889.csv"
        secondary_path = merge / "NPA3880ts.csv"
        pd.DataFrame({"survnum": ["1"], "q1": ["A"]}).to_csv(primary_path, index=False)
        pd.DataFrame({"survnum": ["2"], "timeseries": ["1"], "q1": ["B"]}).to_csv(secondary_path, index=False)
        earlier_run = {"version": 1, "updated_at": "", "runs": [{"run_id": "merge_earlier"}], "surveys": {}}
        (merge / "timeseries_master.json").write_text(json.dumps(earlier_run), encoding="utf-8")
        (merge / "NPA3889ts.catalog.json").write_text("{}", encoding="utf-8")

        result = run_merge(MergeOptions(
            primary_path=primary_path,
            secondary_path=secondary_path,
            primary_join="survnum",
            secondary_join="survnum",
            output_mode="new_file",
            report_enabled=False,
            archive_secondary=False,
        ))

        catalog = merge / "Catalog"
        self.assertEqual(result.catalog_master_path, catalog / "timeseries_master.json")
        self.assertEqual(result.catalog_survey_path, catalog / "NPA3889ts.catalog.json")
        self.assertFalse((merge / "timeseries_master.json").exists())  # moved, not copied
        self.assertFalse((merge / "NPA3889ts.catalog.json").exists())
        master = json.loads(result.catalog_master_path.read_text(encoding="utf-8"))
        self.assertEqual([run["run_id"] for run in master["runs"]][0], "merge_earlier")  # history kept
        self.assertEqual(len(master["runs"]), 2)
        self.assertTrue((merge / "merge_runs").is_dir())  # run records stay where they were


if __name__ == "__main__":
    unittest.main()
