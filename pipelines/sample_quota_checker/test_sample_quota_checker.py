from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

import pandas as pd
from openpyxl import Workbook


THIS_DIR = Path(__file__).resolve().parent
if str(THIS_DIR) not in sys.path:
    sys.path.insert(0, str(THIS_DIR))

from sample_quota_checker_core import (  # noqa: E402
    BaseQuota,
    QuotaSpec,
    RangeQuota,
    check_sample_against_quota,
    load_quota_spec,
    quota_spec_from_dict,
    quota_spec_to_dict,
    suggest_column_mapping,
)
from sample_quota_checker_settings import (  # noqa: E402
    clear_quota_override,
    load_quota_override,
    load_saved_mapping,
    load_saved_quota_for_sample,
    save_mapping,
    save_quota_override,
)
from sample_quota_checker_gui import _dialog_initial_directory  # noqa: E402


class SampleQuotaCheckerTests(unittest.TestCase):
    def test_launcher_work_directory_is_used_as_dialog_fallback(self) -> None:
        fallback = THIS_DIR / ".tmp_tests"
        fallback.mkdir(exist_ok=True)
        self.assertEqual(_dialog_initial_directory("", fallback), str(fallback.resolve()))

    def test_parse_quota_workbook_and_check_sample(self) -> None:
        tmp_dir = THIS_DIR / ".tmp_tests"
        tmp_dir.mkdir(exist_ok=True)
        quota_path = tmp_dir / "quota.xlsx"

        wb = Workbook()
        ws = wb.active
        ws.title = "Quotas"
        ws["A5"] = ""
        ws["C5"] = "Split A/C"
        ws["E5"] = "Split A/D"
        ws["G5"] = "Split B/C"
        ws["I5"] = "Split B/D"
        headers = ["Region", "Region Code", "Men", "Women", "Men", "Women", "Men", "Women", "Men", "Women", "Total"]
        for col, value in enumerate(headers, start=1):
            ws.cell(6, col).value = value
        ws.append(["Cincinnati", 1, 2, 3, 4, 5, 6, 7, 8, 9, 44])
        ws.append(["The Neck", 2, 1, 1, 1, 1, 1, 1, 1, 1, 8])
        ws.append(["Rest of CD1", 3, 1, 1, 1, 1, 1, 1, 1, 1, 8])
        ws["A13"] = "Race"
        ws["B13"] = "Minimum"
        ws["C13"] = "Maximum"
        ws["E13"] = "Race"
        ws["F13"] = "Minimum"
        ws["G13"] = "Maximum"
        ws["A14"] = "White"
        ws["C14"] = 52
        ws["E14"] = "White"
        ws["G14"] = 0.87
        ws["A15"] = "Black"
        ws["B15"] = 4
        ws["E15"] = "Black"
        ws["F15"] = 0.07
        wb.save(quota_path)

        spec = load_quota_spec(quota_path)
        self.assertEqual(len(spec.base_quotas), 24)
        self.assertEqual(spec.target_total, 60)
        self.assertTrue(any(q.label == "White" and q.maximum == 52 for q in spec.range_quotas))
        self.assertTrue(any(q.label == "Black" and q.minimum == 4 for q in spec.range_quotas))

        sample = pd.DataFrame(
            [
                {"regioncode": 1, "gendergrp": 1, "num_ab": 1, "num_cd": 1, "race": "W", "stype": 1},
                {"regioncode": 1, "gendergrp": 1, "num_ab": 1, "num_cd": 1, "race": "W", "stype": 1},
                {"regioncode": 1, "gendergrp": 1, "num_ab": 1, "num_cd": 1, "race": "B", "stype": 1},
                {"regioncode": 1, "gendergrp": 1, "num_ab": 1, "num_cd": 1, "race": "B", "stype": 2},
                {"regioncode": 1, "gendergrp": 2, "num_ab": 1, "num_cd": 1, "race": "B", "stype": 1},
            ]
        )
        result = check_sample_against_quota(sample, spec)
        over = [row for row in result.rows if row.group == "Cincinnati | Split A/C | Men"][0]
        self.assertEqual(over.current, 3)
        self.assertEqual(over.status, "Over")
        oversample = [row for row in result.rows if row.section == "Sample Type" and row.group == "Oversample"][0]
        self.assertEqual(oversample.current, 1)
        black = [row for row in result.rows if row.section == "Race" and row.group == "Black"][0]
        # Judged on the share of completes: 2 of 4 base completes (50%) against a 7% minimum.
        self.assertEqual(black.status, "OK")
        self.assertIn("50% now; 2 of 4 for the final", black.delta)

    def test_launch_finds_the_quota_workbook_and_this_waves_data(self) -> None:
        import os
        import shutil
        import time

        from sample_quota_checker_core import find_launch_inputs

        data = THIS_DIR / ".tmp_tests" / "launch_inputs" / "Data"
        shutil.rmtree(data.parent, ignore_errors=True)
        data.mkdir(parents=True)
        self.addCleanup(lambda: shutil.rmtree(data.parent, ignore_errors=True))
        for name in ("NPA9999 Quotas Mins.xlsx", "~$NPA9999 Quotas Mins.xlsx", "NPA9999 Working Codelist.xlsx",
                     "NPA9999PT.csv", "NPA9999ts.csv", "NPA9999tsSB.csv"):
            (data / name).write_text("x", encoding="utf-8")
        now = time.time()
        os.utime(data / "NPA9999PT.csv", (now - 100, now - 100))  # the trended files are newer
        quota, sample = find_launch_inputs(data, "NPA9999PT")
        self.assertEqual((quota.name, sample.name), ("NPA9999 Quotas Mins.xlsx", "NPA9999PT.csv"))
        (data / "NPA9999.csv").write_text("x", encoding="utf-8")
        self.assertEqual(find_launch_inputs(data, "NPA9999")[1].name, "NPA9999.csv")
        (data / "NPA9999.csv").unlink()
        self.assertEqual(find_launch_inputs(data, "NPA9999")[1].name, "NPA9999PT.csv")  # by the job number, not ts
        self.assertEqual(find_launch_inputs(None, "NPA9999"), (None, None))

    def test_daily_check_runs_only_once_the_columns_are_confirmed(self) -> None:
        import shutil

        from quota_daily import run_daily_quota_check

        data = THIS_DIR / ".tmp_tests" / "daily_job" / "Data"
        shutil.rmtree(data.parent, ignore_errors=True)
        data.mkdir(parents=True)
        self.addCleanup(lambda: shutil.rmtree(data.parent, ignore_errors=True))
        store = data.parent / "settings.json"
        wb = Workbook()
        ws = wb.active
        ws.title = "Quotas"
        for col, value in enumerate(["Region", "Region Code", "Men", "Women", "Total"], start=1):
            ws.cell(3, col).value = value
        for col, value in enumerate(["North", 1, 1, 2, 3], start=1):
            ws.cell(4, col).value = value
        quota = data / "NPA9997 Quotas.xlsx"
        wb.save(quota)
        sample = data / "NPA9997.csv"
        sample.write_text("regioncode,gendergrp\n1,1\n1,1\n1,2\n", encoding="utf-8")

        day1 = run_daily_quota_check(data, "NPA9997", store_path=store)
        self.assertEqual(day1.status, "not_confirmed")  # no Run Check yet

        save_mapping(quota, sample, {"region": "regioncode", "gender": "gendergrp"}, store_path=store)
        later = run_daily_quota_check(data, "NPA9997", store_path=store)
        self.assertEqual(later.status, "ran")
        self.assertIn("n=3", later.message)
        self.assertIn("Base cells: 1 open, 0 full, 1 over", later.lines)  # Men 2 of 1, Women 1 of 2
        self.assertIn("Over: North | Men (2 of 1)", later.lines)
        self.assertEqual(later.issues, 1)

        from quota_daily import LAUNCHER_RESULT, save_for_launcher

        self.assertIsNone(save_for_launcher(later, ""))  # not opened from the launcher
        saved = save_for_launcher(later, data.parent)  # what the window's Run Check does
        self.assertEqual(saved, data.parent / LAUNCHER_RESULT)
        record = json.loads(saved.read_text(encoding="utf-8"))
        self.assertEqual((record["status"], record["issues"], record["sample"]), ("ran", 1, str(sample)))
        self.assertTrue(record["checked_at"].endswith("Z"))

        save_mapping(quota, sample, {"region": "regioncode", "gender": "sex_gone"}, store_path=store)
        broken = run_daily_quota_check(data, "NPA9997", store_path=store)
        self.assertEqual(broken.status, "failed")  # a confirmed column the data no longer has
        self.assertIn("sex_gone", broken.message)

    def test_window_builds_and_fills_its_inputs_from_the_launch(self) -> None:
        import os
        import shutil
        import tkinter as tk
        from unittest.mock import patch

        from sample_quota_checker_gui import QuotaCheckerApp

        project = THIS_DIR / ".tmp_tests" / "window_job"
        shutil.rmtree(project, ignore_errors=True)
        (project / "Data").mkdir(parents=True)
        self.addCleanup(lambda: shutil.rmtree(project, ignore_errors=True))
        wb = Workbook()
        ws = wb.active
        ws.title = "Quotas"
        for col, value in enumerate(["Region", "Region Code", "Men", "Women", "Total"], start=1):
            ws.cell(3, col).value = value
        for col, value in enumerate(["North", 1, 2, 2, 4], start=1):
            ws.cell(4, col).value = value
        wb.save(project / "Data" / "NPA9998 Quotas.xlsx")
        (project / "Data" / "NPA9998.csv").write_text("regioncode,gendergrp\n1,1\n1,2\n", encoding="utf-8")

        try:
            root = tk.Tk()
        except tk.TclError as exc:  # no display
            self.skipTest(str(exc))
        root.withdraw()
        try:
            with patch.dict(os.environ, {"SURVEY_PLATFORM_PROJECT_ROOT": str(project),
                                         "SURVEY_PLATFORM_SURVEY_ID": "NPA9998"}):
                app = QuotaCheckerApp(root)
                app._autodetect_inputs()
            self.assertEqual(Path(app.quota_var.get()).name, "NPA9998 Quotas.xlsx")
            self.assertEqual(Path(app.sample_var.get()).name, "NPA9998.csv")
            self.assertEqual(len(app.quota_spec.base_quotas), 2)
            self.assertIn("Found", app.summary_var.get())
            app.run_check()
            self.assertEqual(len(app.tree.get_children()), 2)
        finally:
            root.destroy()

    def test_sample_with_windows_encoded_text_is_read(self) -> None:
        from sample_quota_checker_core import read_sample

        tmp_dir = THIS_DIR / ".tmp_tests"
        tmp_dir.mkdir(exist_ok=True)
        sample = tmp_dir / "windows_sample.csv"
        # Not valid UTF-8: a Windows-encoded curly apostrophe and accent in a verbatim.
        sample.write_bytes("regioncode,q14\n1,She’s caf\xe9 owner\n2,fine\n".encode("cp1252"))
        frame = read_sample(sample)
        self.assertEqual(list(frame["regioncode"]), [1, 2])
        self.assertEqual(frame["q14"][0], "She’s caf\xe9 owner")

    def test_npa3887_style_workbook_without_splits_reads_every_block(self) -> None:
        tmp_dir = THIS_DIR / ".tmp_tests"
        tmp_dir.mkdir(exist_ok=True)
        quota_path = tmp_dir / "quota_no_splits.xlsx"
        wb = Workbook()
        ws = wb.active
        ws.title = "Quotas"
        ws["A1"] = "NPA9999 Quotas"
        for col, value in enumerate(["Region", "Region Code", "Men", "Women", "Total"], start=1):
            ws.cell(3, col).value = value
        for row, (region, code, men, women) in enumerate((("North", 1, 30, 30), ("South", 2, 20, 20)), start=4):
            for col, value in enumerate([region, code, men, women, men + women], start=1):
                ws.cell(row, col).value = value
        blocks = ((8, "Race", (("White", None, 90, None, 0.9), ("Black", 5, None, 0.05, None))),
                  (12, "Age", (("18-34", 20, None, 0.2, None), ("65+", None, 30, None, 0.3))),
                  (16, "Education", (("College grad", None, 45, None, 0.45),)))
        for row, name, quotas in blocks:
            for col, value in zip("ABCEFG", (name, "Minimum", "Maximum", name, "Minimum", "Maximum")):
                ws[f"{col}{row}"] = value
            for offset, (label, low, high, low_share, high_share) in enumerate(quotas, start=1):
                ws[f"A{row + offset}"], ws[f"E{row + offset}"] = label, label
                for col, value in zip("BCFG", (low, high, low_share, high_share)):
                    if value is not None:
                        ws[f"{col}{row + offset}"] = value
        wb.save(quota_path)

        spec = load_quota_spec(quota_path)
        self.assertEqual(len(spec.base_quotas), 4)
        self.assertEqual({q.split for q in spec.base_quotas}, {""})
        self.assertEqual(spec.target_total, 100)
        by_label = {q.label: q for q in spec.range_quotas}
        self.assertEqual(set(by_label), {"White", "Black", "18-34", "65+", "College grad"})
        self.assertEqual((by_label["18-34"].category, by_label["18-34"].minimum, by_label["18-34"].minimum_share),
                         ("Age", 20, 0.2))
        self.assertEqual((by_label["College grad"].category, by_label["College grad"].maximum), ("Education", 45))

    def test_questionnaire_guesses_columns_and_codes(self) -> None:
        from quota_matching import Question, suggest_matches

        questions = [
            Question("100", "SEX", "gender_binary", (("1", "Male"), ("2", "Female"))),
            Question("101", "What is your age?", "demographics_age",
                     (("1", "18-29"), ("2", "30-34"), ("3", "35-49"), ("4", "50-64"), ("5", "65-69"), ("6", "70+"),
                      ("7", "(Refused)"))),
            Question("102", "What is the last grade you completed in school?", "demographics_education",
                     (("3", "Graduated high school"), ("7", "Bachelors degree"), ("8", "Graduate school"),
                      ("9", "(Don't know/Refused)"))),
            Question("107", "Race?", "demographics_race_ethnicity",
                     (("1", "White"), ("2", "Black or African American"), ("3", "Asian"), ("4", "Hispanic or Latino"))),
        ]
        spec = QuotaSpec(
            base_quotas=[BaseQuota("North", "1", "", "Men", 30)],
            range_quotas=[RangeQuota("Age", "18-34", 20, None), RangeQuota("Age", "65+", None, 30),
                          RangeQuota("Education", "College grad", None, 45), RangeQuota("Race", "Black", 5, None),
                          RangeQuota("Party", "Democrat", 1, None),
                          RangeQuota("Race", "White", None, 9, sample_column="race", match_values="W")],
            target_total=100,
        )
        columns = ["regioncode", "gendergrp", "q100", "q101", "q102", "q107", "race", "age"]
        suggestion = suggest_matches(spec, columns, questions)
        matched = {q.label: (q.sample_column, q.match_values) for q in suggestion.spec.range_quotas}
        self.assertEqual(matched["18-34"], ("q101", "1,2"))
        self.assertEqual(matched["65+"], ("q101", "5,6"))
        self.assertEqual(matched["College grad"], ("q102", "7,8"))
        self.assertEqual(matched["Black"], ("q107", "2"))
        self.assertEqual(matched["White"], ("race", "W"))  # already set: left alone
        self.assertEqual(matched["Democrat"], ("", ""))  # no question to match
        self.assertEqual(suggestion.roles, {"gender": "q100"})
        self.assertEqual(suggestion.spec.gender_codes, {"1": "Men", "2": "Women"})
        self.assertTrue(any("Party Democrat: no match" in note for note in suggestion.notes))

        # Without the questionnaire, an age column takes the label's range.
        fallback = suggest_matches(spec, columns, [])
        self.assertEqual({q.label: (q.sample_column, q.match_values) for q in fallback.spec.range_quotas}["65+"],
                         ("age", "65+"))

    def test_mins_and_maxes_are_judged_on_share_of_completes(self) -> None:
        spec = QuotaSpec(
            base_quotas=[BaseQuota("North", "1", "", "Men", 30), BaseQuota("North", "1", "", "Women", 30)],
            range_quotas=[
                RangeQuota("Age", "18-34", 20, None, "q101", "1,2", minimum_share=0.2),
                RangeQuota("Age", "65+", None, 30, "age", "65+", maximum_share=0.3),
                RangeQuota("Education", "College grad", None, 45),  # not matched: skipped with a note
            ],
            target_total=60,
            gender_codes={"1": "Women", "2": "Men"},  # this questionnaire codes women first
        )
        sample = pd.DataFrame([
            {"regioncode": 1, "q100": 2, "q101": 1, "age": 22},
            {"regioncode": 1, "q100": 2, "q101": 5, "age": 70},
            {"regioncode": 1, "q100": 1, "q101": 6, "age": 81},
            {"regioncode": 1, "q100": 1, "q101": 3, "age": 40},
        ])
        result = check_sample_against_quota(sample, spec, mapping={"region": "regioncode", "gender": "q100"})
        rows = {row.group: row for row in result.rows}
        self.assertEqual(rows["North | Men"].current, 2)  # q100=2 is Men here; no split columns needed
        self.assertEqual(rows["North | Women"].current, 2)
        self.assertEqual(rows["18-34"].status, "OK")  # 1 of 4 = 25% against a 20% minimum
        self.assertEqual(rows["18-34"].delta, "25% now; 1 of 20 for the final")
        self.assertEqual(rows["18-34"].target, "min 20% (20)")
        self.assertEqual(rows["65+"].status, "Over Max")  # ages 70 and 81: 50% against a 30% maximum
        self.assertEqual(rows["65+"].delta, "50% now, max 30%; 2 of 30 for the final")
        self.assertNotIn("College grad", rows)
        self.assertTrue(any("Education / College grad" in msg for msg in result.messages))

    def test_custom_column_mapping_and_saved_mapping(self) -> None:
        spec = QuotaSpec(
            base_quotas=[BaseQuota("Cincinnati", "1", "A/C", "Men", 1)],
            range_quotas=[RangeQuota("Race", "Black", 1, None)],
            target_total=1,
        )
        sample = pd.DataFrame(
            [
                {
                    "region_custom": 1,
                    "sex_custom": "M",
                    "ab_custom": "A",
                    "cd_custom": "C",
                    "race_custom": "B",
                    "sample_kind": 1,
                },
                {
                    "region_custom": 1,
                    "sex_custom": "M",
                    "ab_custom": "A",
                    "cd_custom": "C",
                    "race_custom": "B",
                    "sample_kind": 2,
                },
            ]
        )
        mapping = {
            "region": "region_custom",
            "gender": "sex_custom",
            "split_ab": "ab_custom",
            "split_cd": "cd_custom",
            "race": "race_custom",
            "stype": "sample_kind",
        }
        result = check_sample_against_quota(sample, spec, mapping=mapping)
        cell = [row for row in result.rows if row.section == "Base Sample"][0]
        self.assertEqual(cell.current, 1)
        self.assertEqual(cell.status, "Full")
        oversample = [row for row in result.rows if row.section == "Sample Type" and row.group == "Oversample"][0]
        self.assertEqual(oversample.current, 1)

        tmp_dir = THIS_DIR / ".tmp_tests"
        tmp_dir.mkdir(exist_ok=True)
        store_path = tmp_dir / "column_mappings.json"
        quota_path = tmp_dir / "quota_custom.xlsx"
        sample_path = tmp_dir / "sample_custom.csv"
        save_mapping(quota_path, sample_path, mapping, store_path=store_path)
        self.assertEqual(load_saved_mapping(quota_path, sample_path, store_path=store_path), mapping)
        self.assertEqual(
            load_saved_quota_for_sample(sample_path, store_path=store_path),
            str(quota_path.resolve(strict=False)),
        )

    def test_suggest_column_mapping(self) -> None:
        sample = pd.DataFrame(columns=["regnum", "sex", "s_ab", "s_cd", "qracegrp", "sample_type"])
        mapping = suggest_column_mapping(sample)
        self.assertEqual(mapping["region"], "regnum")
        self.assertEqual(mapping["gender"], "sex")
        self.assertEqual(mapping["split_ab"], "s_ab")
        self.assertEqual(mapping["split_cd"], "s_cd")
        self.assertEqual(mapping["race"], "qracegrp")
        self.assertEqual(mapping["stype"], "sample_type")

    def test_blank_base_columns_allowed_when_only_range_quotas_exist(self) -> None:
        spec = QuotaSpec(
            base_quotas=[],
            range_quotas=[RangeQuota("Race", "Black", 2, None)],
            target_total=0,
        )
        sample = pd.DataFrame(
            [
                {"race_only": "B"},
                {"race_only": "Black"},
                {"race_only": "W"},
            ]
        )
        result = check_sample_against_quota(
            sample,
            spec,
            mapping={
                "region": "",
                "gender": "",
                "split_ab": "",
                "split_cd": "",
                "race": "race_only",
                "stype": "",
            },
        )

        black = [row for row in result.rows if row.section == "Race" and row.group == "Black"][0]
        self.assertEqual(black.current, 2)
        self.assertEqual(black.status, "OK")
        self.assertTrue(any("region/gender/split mappings are optional" in msg for msg in result.messages))

    def test_blank_race_column_allowed_when_no_range_quotas_exist(self) -> None:
        spec = QuotaSpec(
            base_quotas=[BaseQuota("Cincinnati", "1", "A/C", "Men", 1)],
            range_quotas=[],
            target_total=1,
        )
        sample = pd.DataFrame(
            [
                {"regioncode": 1, "gendergrp": 1, "num_ab": 1, "num_cd": 1},
            ]
        )
        result = check_sample_against_quota(
            sample,
            spec,
            mapping={
                "region": "regioncode",
                "gender": "gendergrp",
                "split_ab": "num_ab",
                "split_cd": "num_cd",
                "race": "",
                "stype": "",
            },
        )

        cell = [row for row in result.rows if row.section == "Base Sample"][0]
        self.assertEqual(cell.current, 1)
        self.assertEqual(cell.status, "Full")
        self.assertTrue(any("race mapping is optional" in msg for msg in result.messages))

    def test_custom_quota_can_use_sample_column_and_scope(self) -> None:
        spec = QuotaSpec(
            base_quotas=[],
            range_quotas=[
                RangeQuota("Age", "Under 50", 1, 1, "agegrp", "1, 2", "base"),
                RangeQuota("Age", "Under 50 - All", 2, 2, "agegrp", "1, 2", "all"),
            ],
            target_total=0,
        )
        sample = pd.DataFrame(
            [
                {"agegrp": 1, "stype": 1},
                {"agegrp": 2, "stype": 2},
                {"agegrp": 3, "stype": 1},
            ]
        )

        result = check_sample_against_quota(sample, spec)
        rows = {row.group: row for row in result.rows if row.section == "Age"}
        self.assertEqual(rows["Under 50"].current, 1)
        self.assertEqual(rows["Under 50"].status, "OK")
        self.assertIn("base sample rows", rows["Under 50"].detail)
        self.assertEqual(rows["Under 50 - All"].current, 2)
        self.assertEqual(rows["Under 50 - All"].status, "OK")
        self.assertIn("all sample rows", rows["Under 50 - All"].detail)

    def test_quota_definition_round_trip_and_override_storage(self) -> None:
        spec = QuotaSpec(
            base_quotas=[BaseQuota("North", "10", "A/C", "Women", 12)],
            range_quotas=[RangeQuota("Age", "18-34", 8, 20, "agegrp", "1", "all")],
            target_total=999,
        )
        definition = quota_spec_to_dict(spec)
        restored = quota_spec_from_dict(definition)
        self.assertEqual(restored.target_total, 12)
        self.assertEqual(restored.base_quotas, spec.base_quotas)
        self.assertEqual(restored.range_quotas, spec.range_quotas)

        tmp_dir = THIS_DIR / ".tmp_tests"
        tmp_dir.mkdir(exist_ok=True)
        store_path = tmp_dir / "quota_overrides.json"
        quota_path = tmp_dir / "reviewed_quota.xlsx"
        save_quota_override(quota_path, definition, store_path=store_path)
        self.assertEqual(load_quota_override(quota_path, store_path=store_path), definition)
        self.assertTrue(clear_quota_override(quota_path, store_path=store_path))
        self.assertEqual(load_quota_override(quota_path, store_path=store_path), {})


if __name__ == "__main__":
    unittest.main()
