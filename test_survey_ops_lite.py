from __future__ import annotations

import json
import os
import shutil
import sys
import unittest
import uuid
from datetime import date
from pathlib import Path
from unittest.mock import patch

from docx import Document
from docx.enum.text import WD_BREAK


APP_ROOT = Path(__file__).resolve().parent
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

import survey_launcher_core as core
from survey_ops_lite import normalize_survey_id_from_path


class SurveyLauncherTests(unittest.TestCase):
    def _case_dir(self) -> Path:
        root = APP_ROOT / ".tmp_tests" / "survey_launcher"
        root.mkdir(parents=True, exist_ok=True)
        case = root / f"case_{uuid.uuid4().hex}"
        case.mkdir()
        self.addCleanup(lambda path=case: shutil.rmtree(path, ignore_errors=True))
        return case

    def test_normalize_survey_id(self) -> None:
        self.assertEqual(core.normalize_survey_id("1234"), "NPA1234")
        self.assertEqual(core.normalize_survey_id(" npa 3820! "), "NPA3820")
        self.assertEqual(normalize_survey_id_from_path(Path("Client/NPA3818 Track/Job")), "NPA3818")

    def test_context_does_not_create_folders_until_requested(self) -> None:
        root = self._case_dir() / "NPA9999 Project"
        root.mkdir()

        context = core.ProjectContext.from_values("9999", root)

        self.assertEqual(context.survey_id, "NPA9999")
        self.assertFalse((root / "Job").exists())
        self.assertFalse(context.manifest_path.exists())

    def test_project_startup_creates_layout_and_copies_latest_final_docx(self) -> None:
        root = self._case_dir() / "NPA9998 Project"
        qst = root / "Qst"
        later_folder = qst / "Revised"
        later_folder.mkdir(parents=True)
        older = qst / "NPA9998 Draft Final.docx"
        latest = later_folder / "NPA9998 Revised Final.docx"
        ignored = later_folder / "NPA9998 Final - Phone.docx"
        older.write_bytes(b"older")
        latest.write_bytes(b"latest")
        ignored.write_bytes(b"ignored")
        os.utime(older, (100, 100))
        os.utime(latest, (200, 200))
        os.utime(ignored, (300, 300))
        context = core.ProjectContext.from_values("NPA9998", root)

        result = core.run_project_startup(context)

        self.assertEqual(len(result.created_directories), 8)
        self.assertTrue((root / "Job").is_dir())
        self.assertTrue((root / "Data").is_dir())
        self.assertTrue((root / "Data" / "Partial").is_dir())
        for name in ("Banners", "OEs", "Results"):
            self.assertTrue((root / "Data" / "Partial" / name).is_dir(), name)
        self.assertTrue((root / "Job" / "Table Gen").is_dir())
        self.assertTrue((root / "Reports").is_dir())
        self.assertEqual(result.source_docx, latest)
        self.assertEqual(result.docx_action, "copied")
        expected_docs = [
            root / f"NPA9998 Revised {suffix}.docx"
            for suffix in ("Tab", "Trend Marginals", "Trend Tables", "Cover", "Results")
        ]
        self.assertEqual(list(result.created_documents), expected_docs)
        tab, trend_marginals, trend_tables, cover, results = expected_docs
        for path in (tab, trend_tables):
            self.assertEqual("".join(p.text for p in Document(str(path)).paragraphs), "")
        self.assertIn("NPA9998", "".join(p.text for p in Document(str(cover)).paragraphs))  # generic cover
        # The fixture questionnaire is not a real DOCX, so the template's XX-NN stays.
        self.assertEqual([p.text for p in Document(str(trend_marginals)).paragraphs[:2]], ["XX-NN", "Trend Marginals"])
        self.assertEqual(results.read_bytes(), b"latest")  # Results starts as the Final questionnaire
        self.assertEqual((root / "Job" / "Table Gen" / latest.name).read_bytes(), b"latest")
        self.assertEqual(result.check.status_label, "Ready")

        startup_tool = core.TOOL_BY_KEY["project_startup"]
        manifest_path = core.record_tool_launch(context, startup_tool, context.project_root)
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(payload["project_root"], ".")
        self.assertEqual(payload["tools"]["project_startup"]["work_dir"], ".")

    def test_project_startup_reuses_folders_and_preserves_newer_conflict(self) -> None:
        root = self._case_dir() / "NPA9988 Project"
        qst = root / "Qst"
        table_gen = root / "Job" / "Table Gen"
        partial = root / "Data" / "Partial"
        qst.mkdir(parents=True)
        table_gen.mkdir(parents=True)
        for name in ("Banners", "OEs", "Results"):
            (partial / name).mkdir(parents=True)
        (root / "Reports").mkdir()
        marker = partial / "keep.txt"
        marker.write_text("keep", encoding="utf-8")
        source = qst / "NPA9988 Final.docx"
        destination = table_gen / source.name
        source.write_bytes(b"source")
        destination.write_bytes(b"local edit")
        os.utime(source, (100, 100))
        os.utime(destination, (200, 200))
        context = core.ProjectContext.from_values("NPA9988", root)

        result = core.run_project_startup(context)

        self.assertEqual(result.created_directories, ())
        self.assertEqual(len(result.existing_directories), 9)  # the standard folders, Qst included
        self.assertEqual(result.docx_action, "destination_conflict")
        self.assertEqual(destination.read_bytes(), b"local edit")
        self.assertEqual(marker.read_text(encoding="utf-8"), "keep")
        self.assertEqual(result.check.status_label, "Review DOCX conflict")

    def test_project_startup_updates_older_final_copy(self) -> None:
        root = self._case_dir() / "NPA9987 Project"
        qst = root / "Qst"
        table_gen = root / "Job" / "Table Gen"
        qst.mkdir(parents=True)
        table_gen.mkdir(parents=True)
        (root / "Data" / "Partial").mkdir(parents=True)
        source = qst / "NPA9987 Final.docx"
        destination = table_gen / source.name
        source.write_bytes(b"new source")
        destination.write_bytes(b"old copy")
        os.utime(destination, (100, 100))
        os.utime(source, (200, 200))
        context = core.ProjectContext.from_values("NPA9987", root)

        result = core.run_project_startup(context)

        self.assertEqual(result.docx_action, "updated")
        self.assertEqual(destination.read_bytes(), b"new source")
        self.assertEqual(result.check.status_label, "Ready")

    def test_startup_document_names_drop_final_and_date(self) -> None:
        cases = {
            "NPA3887 Stelson PA-10 Track Week 2 Final 10.19.26": "NPA3887 Stelson PA-10 Track Week 2",
            "NPA3830 Benchmark FINAL 9.30.26": "NPA3830 Benchmark",
            "NPA3801 Poll_Final_20261019": "NPA3801 Poll",
            "NPA3802 Survey Final": "NPA3802 Survey",
            "Final": "NPA9999",
        }
        for stem, expected in cases.items():
            self.assertEqual(core.questionnaire_base_name(stem, "NPA9999"), expected, stem)

    def _questionnaire(self, path: Path, title_line: str) -> None:
        document = Document()
        document.add_paragraph("Hello, my name is ...")
        document.add_paragraph(title_line)
        document.add_paragraph("Democrat\t1")
        document.save(str(path))

    def test_trend_marginals_uses_template_with_the_questionnaire_area(self) -> None:
        cases = {
            "NPA9979\tOctober 20-22, 2026\tPA-10": "PA-10",
            "NPA9979  July 2026\tIllinois": "Illinois",
            "NPA9979 May 2026\t\tIA-01": "IA-01",
        }
        for title_line, area in cases.items():
            root = self._case_dir() / "NPA9979 Project"
            (root / "Qst").mkdir(parents=True)
            self._questionnaire(root / "Qst" / "NPA9979 Poll Final.docx", title_line)
            context = core.ProjectContext.from_values("NPA9979", root)

            result = core.run_project_startup(context)

            marginals = Document(str(root / "NPA9979 Poll Trend Marginals.docx"))
            self.assertEqual(marginals.paragraphs[0].text, area, title_line)
            self.assertTrue(marginals.paragraphs[0].runs[0].bold)  # template formatting kept
            self.assertEqual(marginals.paragraphs[1].text, "Trend Marginals")
            self.assertIn(f"for {area}", " ".join(result.document_notes))
            shutil.rmtree(root)

    def test_trend_marginals_falls_back_to_blank_without_template(self) -> None:
        root = self._case_dir() / "NPA9978 Project"
        (root / "Qst").mkdir(parents=True)
        self._questionnaire(root / "Qst" / "NPA9978 Poll Final.docx", "NPA9978\tJune 2026\tNV-03")
        context = core.ProjectContext.from_values("NPA9978", root)

        with patch.object(core, "TREND_MARGINALS_TEMPLATE", root / "missing.docx"):
            result = core.run_project_startup(context)

        marginals = root / "NPA9978 Poll Trend Marginals.docx"
        self.assertEqual("".join(p.text for p in Document(str(marginals)).paragraphs), "")
        self.assertIn("template not found", " ".join(result.document_notes))

    def _job(self, folder: Path, cover_name: str | None = None) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        if cover_name:
            (folder / cover_name).write_bytes(f"cover of {folder.name}".encode())
        return folder

    def test_prior_cover_is_the_latest_earlier_job_for_the_client(self) -> None:
        client = self._case_dir() / "Archive" / "Client"
        self._job(client / "2025" / "NPA9950 Benchmark", "NPA9950 Client XX-01 Cover.docx")
        self._job(client / "2026" / "NPA9960 Week 5", "NPA9960 Client XX-01 Week 5 Cover.docx")
        self._job(client / "2026" / "NPA9965 Week 4", "NPA9965 Client XX-01 Week 4 Cover DRAFT.docx")
        self._job(client / "2026" / "NPA9990 Week 1", "NPA9990 Client XX-01 Week 1 Cover.docx")  # later job
        self._job(client.parent / "Other Client" / "2026" / "NPA9969", "NPA9969 Other Cover.docx")
        current = self._job(client / "2026" / "NPA9970 Week 3")

        self.assertEqual(
            core.find_prior_cover(current, "NPA9970"),
            client / "2026" / "NPA9960 Week 5" / "NPA9960 Client XX-01 Week 5 Cover.docx",
        )
        first_of_year = self._job(client / "2026" / "NPA9955 Benchmark")
        self.assertEqual(
            core.find_prior_cover(first_of_year, "NPA9955"),
            client / "2025" / "NPA9950 Benchmark" / "NPA9950 Client XX-01 Cover.docx",
        )

    def test_prior_cover_from_a_test_folder_inside_the_job(self) -> None:
        year = self._case_dir() / "Archive" / "Client" / "2026"
        self._job(year / "NPA9920 Week 3", "NPA9920 Client Week 3 Cover.docx")
        job = self._job(year / "NPA9925 Week 2", "NPA9925 Client Week 2 Cover.docx")  # the real job's own cover
        test_folder = self._job(job / "Job" / "OG Clean" / "NPA9925pt")

        self.assertEqual(
            core.find_prior_cover(test_folder, "NPA9925"),
            year / "NPA9920 Week 3" / "NPA9920 Client Week 3 Cover.docx",
        )

    def _cover(self, path: Path) -> None:
        from docx.enum.section import WD_SECTION

        document = Document()
        for text in ("\tTABULAR REPORT", "\tNPA9900", "\tPREPARED FOR:", "PA-10", "\tOCTOBER 13-15, 2026"):
            document.add_paragraph(text)
        document.add_section(WD_SECTION.NEW_PAGE)
        document.add_paragraph("OVERVIEW")
        first = document.add_paragraph("The following is a survey among 400 likely voters in Iowa’s 1st ")
        first.add_run("Congressional District (the 10th District, not District 5) using landline (1")
        first.add_run("3%) and text (87%).  It was conducted September 29-October 1, 2026.")
        document.add_paragraph("In 95 cases out of 100, results fall within ±4.9 percentage points of the population.")
        document.add_paragraph("As with any survey, the release of selected figures could be damaging.")
        document.add_paragraph(
            "The data have been weighted by sex, age, and 2024 vote to better reflect the composition of the electorate."
        )
        document.add_paragraph("SUBGROUP DEFINITIONS").runs[0].add_break(WD_BREAK.PAGE)
        document.add_paragraph("3+\tVoters who voted in 3 or more of the 2024, 2022, 2020 or 2018 elections.")
        document.save(str(path))

    def test_copied_cover_gets_new_survey_id_and_highlights(self) -> None:
        import cover_prep

        path = self._case_dir() / "cover.docx"
        self._cover(path)

        changes = cover_prep.prepare_copied_cover(path, "NPA9905")

        document = Document(str(path))
        texts = [p.text for p in document.paragraphs]
        highlighted = {
            p.text[:12]: "".join(r.text for r in p.runs if r.font.highlight_color)
            for p in document.paragraphs
            if any(r.font.highlight_color for r in p.runs)
        }
        self.assertIn("\tNPA9905", texts)
        self.assertNotIn("\tNPA9900", texts)
        self.assertEqual(changes.survey_ids_replaced, 1)
        self.assertEqual(highlighted["\tOCTOBER 13-"], "OCTOBER 13-15, 2026")
        # District numbers ("1st Congressional District", "10th District", "District 5") are left alone.
        self.assertEqual(highlighted["The followin"], "40013%87%September 29-October 1, 2026")
        self.assertEqual(highlighted["In 95 cases "], "±4.9")  # 95 and 100 are not touched
        self.assertEqual(highlighted["The data hav"], "weighted by sex, age, and 2024 vote")
        self.assertNotIn("3+\tVoters who", highlighted)  # page 3 is left alone
        self.assertNotIn("As with any ", highlighted)
        self.assertEqual(changes.notes, ())

    def _intake_project(self, survey_id: str) -> core.ProjectContext:
        root = self._case_dir() / "Archive" / "Stelson" / "2026" / f"{survey_id} Track Week 2"
        (root / "Qst").mkdir(parents=True)
        self._questionnaire(root / "Qst" / f"{survey_id} Stelson PA-10 Final.docx", f"{survey_id}\tOctober 2026\tPA-10")
        return core.ProjectContext.from_values(survey_id, root)

    def test_data_intake_names_reports_with_todays_date(self) -> None:
        import data_intake

        context = self._intake_project("NPA9910")
        downloads = self._case_dir()
        report_target, zip_target = data_intake.TARGETS
        first = downloads / "p3794 PA-10 1315Oct2026 1.xlsx"
        first.write_bytes(b"night 1")
        second = downloads / "p3794 PA-10 1315Oct2026 2.xlsx"
        second.write_bytes(b"night 2")

        self.assertIsNotNone(data_intake.check_source(zip_target, first))  # only .zip goes in the zip box
        self.assertEqual(data_intake.report_name_stem(context), "NPA9910 Stelson PA-10")
        first_dest = data_intake.destination_for(context, report_target, first)
        today = date.today().strftime("%m.%d.%y")
        self.assertEqual(first_dest, context.project_root / "Reports" / f"NPA9910 Stelson PA-10 {today}.xlsx")
        self.assertEqual(data_intake.place_file(first, first_dest), "copied")
        self.assertTrue(first.exists())  # copied, not moved

        second_dest = data_intake.destination_for(context, report_target, second)
        self.assertEqual(second_dest.name, f"NPA9910 Stelson PA-10 {today} (2).xlsx")  # second report, same day
        data_intake.place_file(second, second_dest)
        # Dropping the first report again finds its copy instead of making a third.
        again = data_intake.destination_for(context, report_target, first)
        self.assertEqual(again, first_dest)
        self.assertEqual(data_intake.place_file(first, again), "identical")

    def test_data_import_drops_quotes_commas_and_cell_line_breaks(self) -> None:
        import data_intake

        data = self._case_dir() / "NPA9915.csv"
        rows = [
            "survnum,q14,q15",
            '1,"Good, honest ""straight"" talker",2',
            '2,"Two\r\nlines",1',
            '3,"garbled \x85 text, really",',
            "4,fine,3",
        ]
        data.write_bytes("\r\n".join(rows).encode("utf-8") + b"\r\n")  # U+0085 survives only in UTF-8
        self.assertEqual(data_intake.clean_data_csv(data), 3)
        raw = data.read_bytes()
        self.assertNotIn(b'"', raw)
        self.assertEqual(raw.decode("utf-8").split("\r\n"), [
            "survnum,q14,q15",
            "1,Good honest straight talker,2",
            "2,Two lines,1",
            "3,garbled   text really,",
            "4,fine,3",
            "",
        ])
        self.assertEqual(data_intake.clean_data_csv(data), 0)  # nothing left to clean: not rewritten

    def test_clear_input_oe_codes_blanks_only_open_end_code_columns(self) -> None:
        import data_intake

        data = self._case_dir() / "NPA9913.csv"
        rows = [
            "survnum,q14,c14_1,c14_2,c14_3,q15,c99_1,3787_q18,3787_c18_1",
            '1,"Good, honest",5,11,,2,7,"Tough",4',
            "2,Caf\xe9 owner,98,,,1,8,,",
        ]
        data.write_bytes(b"\xef\xbb\xbf" + "\r\n".join(rows).encode("utf-8") + b"\r\n")
        columns, cleared = data_intake.clear_open_end_codes(data)
        self.assertEqual(columns, ["c14_1", "c14_2", "c14_3", "3787_c18_1"])
        self.assertEqual(cleared, 4)
        raw = data.read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))  # its own encoding and line endings kept
        self.assertEqual(raw[3:].decode("utf-8").split("\r\n"), [
            "survnum,q14,c14_1,c14_2,c14_3,q15,c99_1,3787_q18,3787_c18_1",
            '1,"Good, honest",,,,2,7,Tough,',  # c99_1 has no q99 open end: kept
            "2,Caf\xe9 owner,,,,1,8,,",
            "",
        ])
        self.assertEqual(data_intake.clear_open_end_codes(data), (columns, 0))  # nothing left to clear

        windows = self._case_dir() / "NPA9914.csv"
        windows.write_bytes("survnum,q14,c14_1\n1,Caf\xe9,5\n".encode("cp1252"))
        self.assertEqual(data_intake.clear_open_end_codes(windows), (["c14_1"], 1))
        self.assertEqual(windows.read_bytes(), "survnum,q14,c14_1\n1,Caf\xe9,\n".encode("cp1252"))

    def test_data_intake_unzips_and_renames_csv_and_codelist(self) -> None:
        import zipfile

        import data_intake

        context = self._intake_project("NPA9912")
        archive = self._case_dir() / "export.zip"
        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.writestr("export/p3794_data.csv", "a,b\n1,2\n")
            bundle.writestr("export/p3794 codes.xlsx", b"xlsx bytes")
            bundle.writestr("export/readme.txt", "notes")
            bundle.writestr("__MACOSX/export/._p3794_data.csv", "junk")
        data = context.project_root / "Data"
        data.mkdir()
        (data / "NPA9912.csv").write_text("older delivery", encoding="utf-8")

        kept = data_intake.unzip_data(context, archive)  # existing different CSV is not replaced
        self.assertEqual((data / "NPA9912.csv").read_text(encoding="utf-8"), "older delivery")
        self.assertEqual(kept.kept, [data / "NPA9912.csv"])
        self.assertEqual((data / "NPA9912 Working Codelist - Dynata.xlsx").read_bytes(), b"xlsx bytes")
        self.assertTrue((data / "readme.txt").exists())
        self.assertFalse(any("MACOSX" in p.name or p.name.startswith("._") for p in data.iterdir()))

        replaced = data_intake.unzip_data(context, archive, replace=lambda _path: True)
        self.assertEqual((data / "NPA9912.csv").read_text(encoding="utf-8"), "a,b\n1,2\n")
        self.assertIn(("p3794_data.csv", data / "NPA9912.csv"), replaced.renamed)

        two_csvs = self._case_dir() / "two.zip"
        with zipfile.ZipFile(two_csvs, "w") as bundle:
            bundle.writestr("one.csv", "1")
            bundle.writestr("two.csv", "2")
        result = data_intake.unzip_data(context, two_csvs)
        self.assertTrue((data / "one.csv").exists() and (data / "two.csv").exists())
        self.assertTrue(any("2 .csv files" in note for note in result.notes))

    def test_data_intake_window_adds_dropped_files(self) -> None:
        import tkinter as tk

        import data_intake

        import zipfile

        context = self._intake_project("NPA9911")
        root_dir = context.project_root
        downloads = self._case_dir()
        (downloads / "report.xlsx").write_bytes(b"r")
        with zipfile.ZipFile(downloads / "data.zip", "w") as bundle:
            bundle.writestr("data.csv", "x")
            bundle.writestr("codes.xlsx", "c")
        try:
            tk_root = tk.Tk()
        except tk.TclError:
            self.skipTest("No display for Tk")
        tk_root.withdraw()
        self.addCleanup(tk_root.destroy)
        logged: list[str] = []

        dialog = data_intake.DataIntakeDialog(tk_root, context, log=logged.append)
        report_target, zip_target = data_intake.TARGETS
        dialog._choose(report_target, [downloads / "report.xlsx"])
        dialog._choose(zip_target, [downloads / "data.zip"])
        dialog.add_files()

        today = date.today().strftime("%m.%d.%y")
        self.assertEqual((root_dir / "Reports" / f"NPA9911 Stelson PA-10 {today}.xlsx").read_bytes(), b"r")
        self.assertFalse((root_dir / "Data" / "data.zip").exists())  # removed after unzipping
        self.assertTrue((downloads / "data.zip").exists())  # the original stays
        self.assertEqual((root_dir / "Data" / "NPA9911.csv").read_text(encoding="utf-8"), "x")
        self.assertTrue((root_dir / "Data" / "NPA9911 Working Codelist - Dynata.xlsx").exists())
        self.assertTrue(any("NPA9911.csv" in line for line in logged))
        self.assertTrue((root_dir / "Data" / "Partial" / "NPA9911 Stelson PA-10 Day 1.docx").exists())
        self.assertEqual(dialog.new_data, root_dir / "Data" / "NPA9911.csv")  # the launcher's daily checks follow
        dialog.destroy()

    def test_daily_quota_check_runs_in_its_own_process(self) -> None:
        root = self._case_dir() / "NPA9910 Track"
        (root / "Data").mkdir(parents=True)
        context = core.ProjectContext.from_values("9910", root)
        no_files = core.run_daily_quota_check(context)
        self.assertEqual(no_files["status"], "no_files")
        self._write_csv(root / "Data" / "NPA9910.csv", [["regioncode", "gendergrp"], ["1", "1"]])
        from openpyxl import Workbook

        wb = Workbook()
        ws = wb.active
        ws.title = "Quotas"
        for col, value in enumerate(["Region", "Region Code", "Men", "Women", "Total"], start=1):
            ws.cell(3, col).value = value
        for col, value in enumerate(["North", 1, 2, 2, 4], start=1):
            ws.cell(4, col).value = value
        wb.save(root / "Data" / "NPA9910 Quotas.xlsx")
        summary = core.run_daily_quota_check(context)  # a fresh pair: nothing confirmed yet
        self.assertEqual(summary["status"], "not_confirmed")
        self.assertIn("Run Check to confirm", summary["message"])
        import project_status

        row = project_status.quota_status(context)  # the launcher's Quota check row follows the saved result
        self.assertEqual((row.key, row.state), ("quota_checker", project_status.TODO))
        self.assertIn("Run Check once", row.summary)

    def test_quota_check_row_shows_the_latest_result(self) -> None:
        import os

        import project_status as ps

        root = self._case_dir() / "NPA9909 Track"
        (root / "Data").mkdir(parents=True)
        sample = root / "Data" / "NPA9909.csv"
        sample.write_text("x", encoding="utf-8")
        context = core.ProjectContext.from_values("9909", root)
        row = ps.quota_status(context)
        self.assertEqual(row.state, ps.INFO)
        self.assertIn("Runs after Add Data", row.summary)
        self.assertIn("quota_checker", {item.key for item in ps.project_status(context)})

        ran = {"status": "ran", "message": "Quota check on NPA9909.csv (n=40): 2 issue(s).", "sample": str(sample),
               "issues": 2, "lines": ["Base cells: 3 open, 1 full, 1 over", "Over: North Men (5 of 4)"]}
        core.save_quota_result(context, ran)
        row = ps.quota_status(context)
        self.assertEqual(row.state, ps.ATTENTION)
        self.assertIn("2 quota(s) over or under their limits; 3 open, 1 full, 1 over", row.summary)
        self.assertEqual((row.path, row.tool_key), (sample, "quota_checker"))
        sys.path.insert(0, str(Path(core.__file__).parent / "pipelines" / "sample_quota_checker"))
        from quota_daily import LAUNCHER_RESULT  # the Quota Checker window saves to the same file

        self.assertEqual(LAUNCHER_RESULT, core.QUOTA_RESULT_RELATIVE_PATH)

        core.save_quota_result(context, {**ran, "issues": 0, "lines": ["Base cells: 5 open, 0 full, 0 over"]})
        self.assertEqual(ps.quota_status(context).state, ps.DONE)
        self.assertIn("no quota over or under its limit", ps.quota_status(context).summary)

        later = sample.stat().st_mtime + 3600
        os.utime(sample, (later, later))  # new data since the check
        self.assertEqual(ps.quota_status(context).state, ps.ATTENTION)
        self.assertIn("changed after the last quota check", ps.quota_status(context).summary)

        core.save_quota_result(context, {"status": "failed", "message": "Quota check stopped: no column q9.",
                                         "sample": str(sample)})
        self.assertEqual(ps.quota_status(context).state, ps.ATTENTION)
        self.assertIn("no column q9", ps.quota_status(context).summary)

    def test_partial_day_document_counts_field_days(self) -> None:
        import data_intake

        context = self._intake_project("NPA9914")
        partial = context.project_root / "Data" / "Partial"
        base = "NPA9914 Stelson PA-10"

        day1, created = data_intake.partial_day_document(context, date(2026, 10, 20))
        self.assertEqual((day1, created), (partial / f"{base} Day 1.docx", True))
        again, created = data_intake.partial_day_document(context, date(2026, 10, 20))
        self.assertEqual((again, created), (partial / f"{base} Day 2.docx", True))  # same day: still the next Day

        (partial / f"{base} Day 3 SB1.docx").write_bytes(b"made by hand")  # variants count
        day4, created = data_intake.partial_day_document(context, date(2026, 10, 21))
        self.assertEqual((day4, created), (partial / f"{base} Day 4.docx", True))
        self.assertEqual("".join(p.text for p in Document(str(day4)).paragraphs), "")
        self.assertEqual((partial / f"{base} Day 3 SB1.docx").read_bytes(), b"made by hand")

        day4.unlink()  # deleted by hand: the manifest still has Day 4, so its number is not reused
        day5, _created = data_intake.partial_day_document(context, date(2026, 10, 22))
        self.assertEqual(day5.name, f"{base} Day 5.docx")

    def _first_merge(self, data: Path) -> None:
        """Run one real merge the way the Table Merger window does, leaving a merge_runs record."""
        import subprocess

        merge = data / "Merge"
        merge.mkdir(parents=True)
        (merge / "NPA9915.csv").write_text("survnum,q1,q2,qold\n1,1,2,x\n2,2,1,y\n", encoding="utf-8")
        (merge / "NPA9900ts.csv").write_text(
            "survnum,TIMESERIES,q1,q2,legacy\n10,1,1,1,a\n11,1,2,2,b\n", encoding="utf-8"
        )
        subprocess.run(
            [
                sys.executable, str(APP_ROOT / "pipelines" / "table_merger" / "unified_merge.py"),
                "--primary", str(merge / "NPA9915.csv"), "--secondary", str(merge / "NPA9900ts.csv"),
                "--primary-join", "survnum", "--secondary-join", "survnum",
                "--output", str(merge / "NPA9915ts.csv"), "--map", "q2=q2", "--block-primary", "qold",
                "--report-dir", str(merge / "compilingReports"), "--archive-dir", str(merge / "surveyInput"),
                "--ignore-config",
            ],
            cwd=str(merge), check=True, capture_output=True,
        )

    def test_table_gen_json_is_copied_to_merge_for_the_trend_mapping(self) -> None:
        import merge_autorun

        root = self._case_dir() / "NPA9929 Track"
        json_path = root / "Job" / "Table Gen" / "Extra Outputs" / "NPA9929 FinalJSON.json"
        json_path.parent.mkdir(parents=True)
        json_path.write_text('{"v": 1}', encoding="utf-8")
        context = core.ProjectContext.from_values("NPA9929", root)
        self.assertIsNone(merge_autorun.copy_table_gen_json(context, json_path))  # not a trend job: no Data\Merge

        merge = root / "Data" / "Merge"
        merge.mkdir(parents=True)
        (merge / "merge_runs").mkdir()
        (merge / "merge_runs" / "merge_1.json").write_text("{}", encoding="utf-8")  # after a merge too
        self.assertIn("Copied NPA9929 FinalJSON.json", merge_autorun.copy_table_gen_json(context, json_path))
        self.assertEqual((merge / json_path.name).read_text(encoding="utf-8"), '{"v": 1}')
        self.assertIsNone(merge_autorun.copy_table_gen_json(context, json_path))  # the same: nothing to do

        json_path.write_text('{"v": 2}', encoding="utf-8")  # tables regenerated
        note = merge_autorun.copy_table_gen_json(context, json_path)
        self.assertIn("older copy", note)
        self.assertEqual((merge / json_path.name).read_text(encoding="utf-8"), '{"v": 2}')
        self.assertEqual([p.read_text(encoding="utf-8") for p in (merge / "Backups").glob("*/NPA9929 FinalJSON.json")],
                         ['{"v": 1}'])

    def test_this_waves_files_are_staged_in_merge_before_the_first_merge(self) -> None:
        sys.path.insert(0, str(APP_ROOT / "pipelines" / "table_merger"))
        import merge_autorun
        from sheet_merge_core import merge_folder_defaults

        root = self._case_dir() / "NPA9930 Track Week 2"
        merge = root / "Data" / "Merge"
        merge.mkdir(parents=True)
        (merge / "NPA9920tsSB.csv").write_text("earlier wave", encoding="utf-8")
        (merge / "NPA9920 Client Week 1 FinalJSON.json").write_text("{}", encoding="utf-8")
        (root / "Data" / "NPA9930.csv").write_text("day 1", encoding="utf-8")
        table_gen = root / "Job" / "Table Gen"
        table_gen.mkdir(parents=True)
        (table_gen / "NPA9930 Client Week 2 FinalJSON.json").write_text('{"elements": []}', encoding="utf-8")
        context = core.ProjectContext.from_values("NPA9930", root)

        notes = merge_autorun.seed_first_merge(context)

        self.assertEqual(len(notes), 2)
        self.assertEqual((merge / "NPA9930.csv").read_text(encoding="utf-8"), "day 1")
        self.assertTrue((merge / "NPA9930 Client Week 2 FinalJSON.json").exists())
        self.assertEqual(merge_autorun.seed_first_merge(context), [])  # nothing new
        defaults = merge_folder_defaults(merge, "NPA9930")
        self.assertEqual(defaults["primary"].name, "NPA9930.csv")
        self.assertEqual(defaults["secondary"].name, "NPA9920tsSB.csv")
        self.assertEqual(defaults["primary_survey_json"].name, "NPA9930 Client Week 2 FinalJSON.json")
        self.assertEqual(defaults["secondary_survey_json"].name, "NPA9920 Client Week 1 FinalJSON.json")

        day2 = root / "Data" / "NPA9930.csv"
        day1_stamp = day2.stat().st_mtime_ns
        day2.write_text("day 2", encoding="utf-8")
        # Same size and same modified time as day 1 (a rewrite within one clock tick): it must
        # still be seen as new. This used to fail now and then, when filecmp's cache answered.
        os.utime(day2, ns=(day1_stamp, day1_stamp))
        [note] = merge_autorun.seed_first_merge(context, day2)
        self.assertIn("older copy", note)
        self.assertEqual((merge / "NPA9930.csv").read_text(encoding="utf-8"), "day 2")
        backups = list((merge / "Backups").glob("*/NPA9930.csv"))
        self.assertEqual([b.read_text(encoding="utf-8") for b in backups], ["day 1"])
        self.assertEqual((merge / "NPA9920tsSB.csv").read_text(encoding="utf-8"), "earlier wave")

        (merge / "merge_runs").mkdir()
        (merge / "merge_runs" / "merge_20261102_100000.json").write_text("{}", encoding="utf-8")
        day2.write_text("day 3", encoding="utf-8")
        self.assertEqual(merge_autorun.seed_first_merge(context, day2), [])  # the rerun takes over

    def test_new_data_reruns_last_merge_with_same_mapping_and_columns(self) -> None:
        import pandas as pd

        import merge_autorun

        context = self._intake_project("NPA9915")
        data = context.project_root / "Data"
        self.assertEqual(merge_autorun.rerun_last_merge(context, data / "NPA9915.csv").status, "no_previous_merge")
        self._first_merge(data)
        first_run = merge_autorun.latest_merge_run(context)
        # The analyst renamed a column in the trend file after the first merge.
        trend = data / "Merge" / "NPA9915ts.csv"
        frame = pd.read_csv(trend, dtype=str, keep_default_na=False)
        renamed_from = frame.columns[-1]
        frame.rename(columns={renamed_from: "LEGACY_RENAMED"}).to_csv(trend, index=False)
        previous_columns = list(pd.read_csv(trend, nrows=0).columns)

        new_day = data / "NPA9915.csv"
        new_day.write_text("survnum,q1,q2,qold\n1,1,2,x\n2,2,1,y\n3,1,1,z\n", encoding="utf-8")
        result = merge_autorun.rerun_last_merge(context, new_day)

        self.assertEqual(result.status, "merged", result.detail)
        self.assertEqual(result.mapping_differences, [])
        self.assertNotEqual(merge_autorun.latest_merge_run(context), first_run)
        merged = pd.read_csv(trend, dtype=str, keep_default_na=False)
        self.assertEqual(list(merged.columns), previous_columns)  # names and order kept
        self.assertEqual(len(merged), 2 + 3)  # earlier wave + all of today's rows
        self.assertTrue((result.backup_dir / "NPA9915ts.csv").exists())
        # The main Data folder gets the realigned trend file, not the pre-alignment one.
        self.assertEqual((data / "NPA9915ts.csv").read_bytes(), trend.read_bytes())
        self.assertTrue(any(line.startswith("Copied to Data: ") for line in result.log_lines))
        self.assertEqual((data / "Merge" / "NPA9915.csv").read_text(encoding="utf-8"), new_day.read_text(encoding="utf-8"))
        self.assertTrue(any("LEGACY_RENAMED" in line for line in result.log_lines))

    def test_rerun_in_a_copied_project_never_writes_to_the_original_job(self) -> None:
        # Dec 3 2026: a copy whose merge record still named the original job's files (its
        # trend output not in the copy yet) reran the merge into the original job's folder.
        import hashlib

        import merge_autorun

        original = self._intake_project("NPA9915")
        self._first_merge(original.project_root / "Data")

        def snapshot(root: Path) -> dict[str, tuple[int, str]]:
            return {str(p.relative_to(root)): (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
                    for p in sorted(root.rglob("*")) if p.is_file()}

        before = snapshot(original.project_root)
        copy_root = self._case_dir() / "Desktop" / "Demo" / "NPA9915pt"
        shutil.copytree(original.project_root, copy_root)
        merge = copy_root / "Data" / "Merge"
        (merge / "NPA9915ts.csv").unlink()  # not merged in the copy yet
        (merge / "NPA9915.csv").unlink()
        new_day = copy_root / "Data" / "NPA9915.csv"
        new_day.write_text("survnum,q1,q2,qold\n1,1,2,x\n2,2,1,y\n3,1,1,z\n", encoding="utf-8")
        context = core.ProjectContext.from_values("NPA9915", copy_root)

        result = merge_autorun.rerun_last_merge(context, new_day)

        self.assertEqual(result.status, "merged", result.detail)
        self.assertEqual(result.output_path, merge / "NPA9915ts.csv")
        self.assertTrue((merge / "NPA9915.csv").is_file())  # this wave's copy written in the copy
        self.assertEqual(snapshot(original.project_root), before)  # the original job: not one byte or date changed

        # The command itself only names the copy's folder for anything it writes.
        run = json.loads(merge_autorun.latest_merge_run(context).read_text(encoding="utf-8"))
        command = merge_autorun.build_rerun_command(run, merge, python=["py"])
        for flag in ("--primary", "--output", "--report-dir", "--archive-dir"):
            self.assertFalse(merge_autorun._outside(Path(command[command.index(flag) + 1]), copy_root), flag)
        self.assertIsNotNone(merge_autorun.check_writes_inside(copy_root, [original.project_root / "Data" / "x.csv"]))

    @unittest.skipUnless(sys.platform == "win32", "Windows file locks")
    def test_rerun_with_the_merge_copy_open_in_excel_fails_with_a_message(self) -> None:
        import ctypes

        import merge_autorun

        context = self._intake_project("NPA9916")
        data = context.project_root / "Data"
        self._first_merge(data)
        new_day = data / "NPA9916.csv"
        new_day.write_text("survnum,q1,q2,qold\n1,1,2,x\n", encoding="utf-8")
        locked = data / "Merge" / "NPA9915.csv"  # the merge's primary copy (_first_merge names it)
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateFileW.restype = ctypes.c_void_p
        handle = kernel32.CreateFileW(str(locked), 0x80000000, 0, None, 3, 0x80, None)  # no sharing, like Excel
        try:
            result = merge_autorun.rerun_last_merge(context, new_day)
        finally:
            kernel32.CloseHandle(ctypes.c_void_p(handle))
        self.assertEqual(result.status, "failed")
        self.assertIn("NPA9915.csv is open in another program", result.detail)

    def test_shared_error_handler_shows_and_logs_errors_from_buttons(self) -> None:
        import tkinter as tk

        import brand

        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        lines: list[str] = []
        brand.apply_theme(root)
        brand.install_error_handler(root, log=lines.append)  # the launcher adds its Activity log
        with patch("tkinter.messagebox.showerror") as shown, \
                patch.object(brand, "error_log_path", return_value=self._case_dir() / "errors.log"):
            root.report_callback_exception(PermissionError, PermissionError(13, "denied", "C:\\x\\NPA1.csv"), None)
        self.assertIn("NPA1.csv is open in another program", shown.call_args.args[1])
        self.assertEqual(lines, [f"Error: {brand.describe_error(PermissionError(13, 'denied', 'C:/x/NPA1.csv'))}"])

    def test_rerun_button_merges_the_data_csv_with_the_saved_mapping(self) -> None:
        import tkinter as tk

        import pandas as pd

        import data_intake

        context = self._intake_project("NPA9915")
        data = context.project_root / "Data"
        try:
            tk_root = tk.Tk()
        except tk.TclError:
            self.skipTest("No display for Tk")
        tk_root.withdraw()
        self.addCleanup(tk_root.destroy)
        dialog = data_intake.DataIntakeDialog(tk_root, context)
        with patch.object(data_intake.messagebox, "showinfo") as info:
            dialog.rerun_trend_merge()  # no merge yet
        self.assertIn("Table Merger once", info.call_args.args[1])

        self._first_merge(data)
        (data / "NPA9915.csv").write_text("survnum,q1,q2,qold\n1,1,2,x\n2,2,1,y\n3,1,1,z\n", encoding="utf-8")
        with patch.object(data_intake.messagebox, "askyesno", return_value=True), \
                patch.object(data_intake.messagebox, "showinfo") as info, \
                patch.object(data_intake.messagebox, "showwarning") as warning:
            dialog.rerun_trend_merge()
        warning.assert_not_called()
        info.assert_called_once()
        self.assertEqual(dialog.last_merge_status, "merged")
        self.assertEqual(len(pd.read_csv(data / "Merge" / "NPA9915ts.csv")), 2 + 3)

    def test_from_outlook_fills_boxes_from_attachments(self) -> None:
        import tkinter as tk

        import data_intake

        context = self._intake_project("NPA9913")
        saved = self._case_dir()
        report = saved / "PA-10 1315Oct2026 1.xlsx"
        report.write_bytes(b"r")
        archive = saved / "p3794 export.zip"
        archive.write_bytes(b"z")
        self.assertEqual(data_intake.sort_attachments([report, archive]), {"zip": [archive], "report": [report]})
        try:
            tk_root = tk.Tk()
        except tk.TclError:
            self.skipTest("No display for Tk")
        tk_root.withdraw()
        self.addCleanup(tk_root.destroy)
        dialog = data_intake.DataIntakeDialog(tk_root, context)

        with patch.object(data_intake, "save_outlook_attachments", return_value=("Nightly", [report, archive])):
            dialog.from_outlook()
        self.assertEqual(dialog.chosen, {"report": report, "zip": archive})

        dialog.chosen = {"report": None, "zip": None}
        with patch.object(data_intake, "save_outlook_attachments", side_effect=RuntimeError("Outlook is not open.")), \
                patch.object(data_intake.messagebox, "showwarning") as warning:
            dialog.from_outlook()
        warning.assert_called_once()
        self.assertEqual(dialog.chosen, {"report": None, "zip": None})

        second = saved / "PA-10 1315Oct2026 2.xlsx"
        second.write_bytes(b"r2")
        with patch.object(data_intake, "save_outlook_attachments", return_value=("Nightly", [report, second])), \
                patch.object(dialog, "_pick", return_value=second) as pick:
            dialog.from_outlook()
        pick.assert_called_once()
        self.assertEqual(dialog.chosen["report"], second)
        dialog.destroy()

    def test_startup_creates_merge_folder_when_client_has_earlier_job(self) -> None:
        from project_status import merge_status

        year = self._case_dir() / "Archive" / "Client" / "2026"
        prior = self._job(year / "NPA9890 Week 3")
        (prior / "Job" / "Table Gen").mkdir(parents=True)
        (prior / "Job" / "Table Gen" / "NPA9890 Client Week 3 FinalJSON.json").write_text("{}", encoding="utf-8")
        (prior / "Data").mkdir()
        for name in ("NPA9890.csv", "NPA9890ts.csv", "NPA9890tsSB.csv", "NPA9890tsSBw2018added.csv"):
            (prior / "Data" / name).write_text(name, encoding="utf-8")
        tracking = self._job(year / "NPA9895 Week 2")
        context = core.ProjectContext.from_values("NPA9895", tracking)

        result = core.run_project_startup(context)

        self.assertEqual(result.prior_job, prior)
        merge = tracking / "Data" / "Merge"
        self.assertIn(merge, result.created_directories)
        self.assertEqual(
            sorted(p.name for p in merge.iterdir()), ["NPA9890 Client Week 3 FinalJSON.json", "NPA9890tsSB.csv"]
        )
        self.assertTrue((prior / "Data" / "NPA9890tsSB.csv").exists())  # copied, not moved
        self.assertTrue(any("Copied NPA9890tsSB.csv" in note for note in result.document_notes))
        status = merge_status(context)
        self.assertEqual(status.state, "todo")
        self.assertIn("earlier job: NPA9890 Week 3", status.summary)
        self.assertEqual(core.run_project_startup(context).created_directories, ())  # second run: nothing new

        first = self._job(self._case_dir() / "Archive" / "New Client" / "2026" / "NPA9896")
        first_context = core.ProjectContext.from_values("NPA9896", first)
        self.assertIsNone(core.run_project_startup(first_context).prior_job)
        self.assertFalse((first / "Data" / "Merge").exists())
        self.assertEqual(merge_status(first_context).state, "info")

    def test_prior_merge_inputs_pick_the_sample_balanced_file(self) -> None:
        job = self._job(self._case_dir() / "NPA9880 Week 4")
        (job / "Data").mkdir()
        for name in ("NPA9880tsRR.csv", "NPA9880tsRR - backup sb.csv", "NPA9880tsRRsb.csv"):
            (job / "Data" / name).write_text("x", encoding="utf-8")
        files, notes = core.prior_merge_inputs(job)
        self.assertEqual([p.name for p in files], ["NPA9880tsRRsb.csv"])
        self.assertIn("no questionnaire JSON", notes[0])

        (job / "Data" / "NPA9880tsSB1sb.csv").write_text("x", encoding="utf-8")
        files, notes = core.prior_merge_inputs(job)
        self.assertEqual(files, [])
        self.assertTrue(any("several sample-balanced files" in note for note in notes))

    def test_client_named_questionnaires_and_benchmark_files_are_detected(self) -> None:
        sys.path.insert(0, str(APP_ROOT / "pipelines" / "table_merger"))
        from sheet_merge_core import merge_folder_defaults

        benchmark = self._job(self._case_dir() / "NPA9833 Benchmark")
        (benchmark / "Data").mkdir()
        (benchmark / "Data" / "NPA9833SB.csv").write_text("x", encoding="utf-8")
        files, _notes = core.prior_merge_inputs(benchmark)
        self.assertEqual([p.name for p in files], ["NPA9833SB.csv"])

        merge = self._case_dir() / "Merge"
        merge.mkdir()
        for name in ("NPA9879.csv", "NPA9833SB.csv", "NPA9866.csv", "NPA9866tsSB.csv", "NPA9866tsSB backup.csv",
                     "NPA9866_merged_20260925.csv"):
            (merge / name).write_text("x", encoding="utf-8")
        for name, instrument in (("HMP26-TX15-P04 FINAL JSON.json", "NPA9879 October 2026 HMP TX-15"),
                                 ("HMP26-TX15-P03 FINAL JSON.json", "NPA9866 September 2026 HMP TX-15")):
            (merge / name.replace(" JSON", "JSON")).write_text(
                json.dumps({"survey_level_metadata": {"instrument_name": instrument}, "elements": []}), encoding="utf-8")
        found = {key: path.name for key, path in merge_folder_defaults(merge, "NPA9879").items()}
        self.assertEqual(found["primary"], "NPA9879.csv")
        self.assertEqual(found["secondary"], "NPA9866tsSB.csv")  # latest earlier survey, trend + balanced first
        self.assertEqual(found["primary_survey_json"], "HMP26-TX15-P04 FINALJSON.json")
        self.assertEqual(found["secondary_survey_json"], "HMP26-TX15-P03 FINALJSON.json")

    def test_prior_cover_searches_sibling_year_subfolders(self) -> None:
        year = self._case_dir() / "Archive" / "Client" / "2026"
        self._job(year / "Primary" / "NPA9940", "NPA9940 Client Primary Cover.docx")
        current = self._job(year / "General" / "NPA9945")

        self.assertEqual(core.find_prior_cover(current, "NPA9945"), year / "Primary" / "NPA9940" / "NPA9940 Client Primary Cover.docx")

    def test_prior_cover_without_a_year_folder_stays_with_the_siblings(self) -> None:
        archive = self._case_dir() / "Archive"
        self._job(archive / "Other Client" / "Polls" / "NPA9905", "NPA9905 Other Client Cover.docx")
        current = self._job(archive / "New Client" / "NPA9911")
        self.assertIsNone(core.find_prior_cover(current, "NPA9911"))

        self._job(archive / "New Client" / "NPA9908", "NPA9908 New Client Cover.docx")
        self.assertEqual(core.find_prior_cover(current, "NPA9911"),
                         archive / "New Client" / "NPA9908" / "NPA9908 New Client Cover.docx")

    def test_prior_job_without_year_folders_is_found_inside_a_client_folder_only(self) -> None:
        archive = self._case_dir() / "NPA Archive - Documents"
        district = archive / "HMP" / "TX15"
        prior = self._job(district / "NPA9861")
        current = self._job(district / "NPA9866")
        self.assertEqual(core.find_prior_job(current, "NPA9866"), prior)  # HMP\District\Job

        gallego = self._job(archive / "Gallego" / "NPA9870")
        self.assertEqual(core.find_prior_job(self._job(archive / "Gallego" / "NPA9874"), "NPA9874"), gallego)

        # Straight under the archive, or outside it, the siblings are other clients' jobs.
        self._job(archive / "NPA9880")
        self.assertIsNone(core.find_prior_job(self._job(archive / "NPA9884"), "NPA9884"))
        demo = self._case_dir() / "Desktop" / "Demo"
        self._job(demo / "NPA9890")
        self.assertIsNone(core.find_prior_job(self._job(demo / "NPA9894"), "NPA9894"))

    def test_build_job_skips_an_earlier_folder_without_a_job_file(self) -> None:
        year = self._case_dir() / "Archive" / "Client" / "2026"
        track = self._job(year / "NPA9850 Track")
        (track / "Job").mkdir()
        (track / "Job" / "NPA9850.job").write_text("[TABLES]\n", encoding="utf-8")
        focus_group = self._job(year / "NPA9855 FG")
        current = self._job(year / "NPA9858 Track")
        context = core.ProjectContext.from_values("NPA9858", current)

        self.assertEqual(core.find_prior_job(current, "NPA9858"), focus_group)
        self.assertEqual(core.prior_job_file(context, "9850"), (track / "Job" / "NPA9850.job", False))

    def test_project_startup_copies_prior_cover_or_starts_generic(self) -> None:
        year = self._case_dir() / "Archive" / "Client" / "2026"
        self._job(year / "NPA9930 Week 4", "NPA9930 Client Week 4 Cover.docx")
        root = self._job(year / "NPA9935 Week 3")
        (root / "Qst").mkdir()
        (root / "Qst" / "NPA9935 Client Week 3 Final.docx").write_bytes(b"qst")
        context = core.ProjectContext.from_values("NPA9935", root)

        result = core.run_project_startup(context)

        self.assertEqual((root / "NPA9935 Client Week 3 Cover.docx").read_bytes(), b"cover of NPA9930 Week 4")
        self.assertIn("Cover copied from the prior job", " ".join(result.document_notes))

        lonely = self._job(self._case_dir() / "Archive" / "New Client" / "2026" / "NPA9936")
        (lonely / "Qst").mkdir()
        (lonely / "Qst" / "NPA9936 New Final.docx").write_bytes(b"qst")
        generic = core.run_project_startup(core.ProjectContext.from_values("NPA9936", lonely))
        text = "\n".join(p.text for p in Document(str(lonely / "NPA9936 New Cover.docx")).paragraphs)
        self.assertIn("NPA9936", text)
        self.assertNotIn("NPAXXXX", text)
        self.assertIn("TABULAR REPORT", text)
        self.assertIn("started from the generic cover (NPA9936 filled in)", " ".join(generic.document_notes))

    def test_project_startup_keeps_existing_documents_and_skips_without_final(self) -> None:
        root = self._case_dir() / "NPA9984 Project"
        (root / "Qst").mkdir(parents=True)
        context = core.ProjectContext.from_values("NPA9984", root)

        without_final = core.run_project_startup(context)
        self.assertEqual(without_final.created_documents, ())
        self.assertEqual(list(root.glob("*.docx")), [])

        (root / "Qst" / "NPA9984 Poll Final 10.1.26.docx").write_bytes(b"qst")
        tab = root / "NPA9984 Poll Tab.docx"
        tab.write_bytes(b"analyst edits")
        result = core.run_project_startup(context)

        self.assertEqual(result.existing_documents, (tab,))
        self.assertEqual(len(result.created_documents), 4)
        self.assertEqual(tab.read_bytes(), b"analyst edits")
        self.assertEqual(core.run_project_startup(context).created_documents, ())

    def test_project_startup_empties_only_a_new_results_copy_with_word(self) -> None:
        root = self._case_dir() / "NPA9983 Project"
        (root / "Qst").mkdir(parents=True)
        (root / "Qst" / "NPA9983 Poll Final.docx").write_bytes(b"qst")
        context = core.ProjectContext.from_values("NPA9983", root)

        with patch.object(core, "run_word_macro", return_value=(True, "Ran it.")) as word, patch.object(
            core, "export_pdf_with_word", return_value=(False, "no Word in tests")
        ):
            first = core.run_project_startup(context, use_word=True)
            second = core.run_project_startup(context, use_word=True)

        word.assert_called_once_with(root / "NPA9983 Poll Results.docx", core.RESULTS_EMPTY_MACRO)
        self.assertEqual(first.results_macro_status, "emptied")
        self.assertEqual(second.results_macro_status, "not_run")
        self.assertIn("already existed", second.results_macro_detail)

    def test_project_startup_reports_word_failure_and_keeps_results_copy(self) -> None:
        root = self._case_dir() / "NPA9982 Project"
        (root / "Qst").mkdir(parents=True)
        (root / "Qst" / "NPA9982 Poll Final.docx").write_bytes(b"qst")
        context = core.ProjectContext.from_values("NPA9982", root)

        with patch.object(core, "run_word_macro", return_value=(False, "Word could not run it.")), patch.object(
            core, "export_pdf_with_word", return_value=(False, "no Word in tests")
        ):
            result = core.run_project_startup(context, use_word=True)

        self.assertEqual(result.results_macro_status, "failed")
        self.assertEqual((root / "NPA9982 Poll Results.docx").read_bytes(), b"qst")

    def test_project_startup_saves_questionnaire_pdf_in_qst_and_table_gen(self) -> None:
        root = self._case_dir() / "NPA9981 Project"
        (root / "Qst").mkdir(parents=True)
        source = root / "Qst" / "NPA9981 Poll Final 10.1.26.docx"
        source.write_bytes(b"qst")
        context = core.ProjectContext.from_values("NPA9981", root)

        def fake_export(document, pdf):
            pdf.write_bytes(b"%PDF from " + document.name.encode())
            return True, f"Saved {pdf.name}."

        with patch.object(core, "export_pdf_with_word", side_effect=fake_export) as export, patch.object(
            core, "run_word_macro", return_value=(True, "Ran it.")
        ):
            first = core.run_project_startup(context, use_word=True)
            second = core.run_project_startup(context, use_word=True)

        qst_pdf = source.with_suffix(".pdf")
        table_gen_pdf = root / "Job" / "Table Gen" / qst_pdf.name
        export.assert_called_once_with(source, qst_pdf)
        self.assertEqual(first.pdf_status, "created")
        self.assertEqual(first.pdf_paths, (qst_pdf, table_gen_pdf))
        self.assertEqual(table_gen_pdf.read_bytes(), qst_pdf.read_bytes())
        self.assertEqual(second.pdf_status, "exists")
        self.assertEqual(second.pdf_paths, ())

    def test_project_startup_never_replaces_an_older_pdf(self) -> None:
        root = self._case_dir() / "NPA9980 Project"
        (root / "Qst").mkdir(parents=True)
        source = root / "Qst" / "NPA9980 Poll Final.docx"
        source.write_bytes(b"qst")
        pdf = source.with_suffix(".pdf")
        pdf.write_bytes(b"old pdf")
        os.utime(pdf, (100, 100))
        context = core.ProjectContext.from_values("NPA9980", root)

        with patch.object(core, "export_pdf_with_word") as export, patch.object(
            core, "run_word_macro", return_value=(True, "Ran it.")
        ):
            result = core.run_project_startup(context, use_word=True)

        export.assert_not_called()
        self.assertEqual(result.pdf_status, "stale")
        self.assertEqual(pdf.read_bytes(), b"old pdf")
        self.assertFalse((root / "Job" / "Table Gen" / pdf.name).exists())

    def test_project_startup_reuses_open_ends_instead_of_adding_oes(self) -> None:
        root = self._case_dir() / "NPA9985 Project"
        open_ends = root / "Data" / "Partial" / "Open Ends"
        open_ends.mkdir(parents=True)
        context = core.ProjectContext.from_values("NPA9985", root)

        result = core.run_project_startup(context)

        self.assertFalse((root / "Data" / "Partial" / "OEs").exists())
        self.assertIn(open_ends, result.existing_directories)
        self.assertTrue((root / "Data" / "Partial" / "Banners").is_dir())
        self.assertTrue((root / "Data" / "Partial" / "Results").is_dir())
        self.assertEqual(core.inspect_project_startup(context).missing_directories, ())

    def test_dependent_tools_require_project_startup(self) -> None:
        root = self._case_dir() / "NPA9986 Project"
        root.mkdir()
        context = core.ProjectContext.from_values("NPA9986", root)

        with self.assertRaisesRegex(FileNotFoundError, "Run Project Startup"):
            context.ensure_work_dir(core.TOOL_BY_KEY["wincross"])
        with self.assertRaisesRegex(FileNotFoundError, "Run Project Startup"):
            context.ensure_work_dir(core.TOOL_BY_KEY["table_merger"])

    def test_existing_folder_casing_is_reused(self) -> None:
        root = self._case_dir() / "NPA9997 Project"
        existing = root / "Job" / "table gen"
        existing.mkdir(parents=True)
        context = core.ProjectContext.from_values("NPA9997", root)

        work_dir = context.ensure_work_dir(core.TOOL_BY_KEY["wincross"])

        self.assertEqual(work_dir, existing)
        self.assertFalse((root / "Job" / "Table Gen").exists() and work_dir != root / "Job" / "Table Gen")

    def test_existing_open_end_convention_is_preferred(self) -> None:
        root = self._case_dir() / "NPA9996 Project"
        existing = root / "Data" / "Partial" / "OEs"
        existing.mkdir(parents=True)
        context = core.ProjectContext.from_values("NPA9996", root)

        work_dir = context.ensure_work_dir(core.TOOL_BY_KEY["open_end_coder"])

        self.assertEqual(work_dir, existing)

    def test_open_end_coder_creates_oes_folder_when_job_has_none(self) -> None:
        root = self._case_dir() / "NPA9990 Project"
        (root / "Data").mkdir(parents=True)
        context = core.ProjectContext.from_values("NPA9990", root)
        tool = core.TOOL_BY_KEY["open_end_coder"]

        self.assertIsNone(context.existing_work_dir(tool))  # the launcher shows "Creates on launch"
        work_dir = context.ensure_work_dir(tool)

        self.assertEqual(work_dir, root / "Data" / "Partial" / "OEs")
        self.assertTrue(work_dir.is_dir())

    def test_open_end_coder_keeps_a_session_already_in_data(self) -> None:
        root = self._case_dir() / "NPA9989 Project"
        data = root / "Data"
        data.mkdir(parents=True)
        (data / "NPA9989.oe_session.sqlite").write_bytes(b"")
        context = core.ProjectContext.from_values("NPA9989", root)

        work_dir = context.ensure_work_dir(core.TOOL_BY_KEY["open_end_coder"])

        self.assertEqual(work_dir, data)
        self.assertFalse((data / "Partial" / "OEs").exists())

    def test_trend_updater_works_in_job_without_creating_it(self) -> None:
        root = self._case_dir() / "NPA9991 Project"
        root.mkdir()
        context = core.ProjectContext.from_values("NPA9991", root)
        tool = core.TOOL_BY_KEY["trend_table_updater"]

        with self.assertRaisesRegex(FileNotFoundError, "Run Project Startup"):
            context.ensure_work_dir(tool)

        core.run_project_startup(context)
        self.assertEqual(context.ensure_work_dir(tool), root / "Job")
        self.assertEqual(tool.internal_action, "trend_tables")

    def _trend_job(self) -> tuple[core.ProjectContext, Path, Path]:
        root = self._case_dir() / "NPA9984 Track"
        job = root / "Job" / "NPA9984.job"
        job.parent.mkdir(parents=True)
        table = (
            "TTREND^5073\r\n OV,OI2,FU,O%,BR,RV,S2,P0,SA,SP\r\n Trend Table - Approval\r\n TOTAL ANSWERING^TN^1\r\n"
            " SEP 2026^TIMESERIES (1)^NS,DV\r\n Approve^TIMESERIES (1) AND Q1 (1-2)^1,NS\r\n"
            " Disapprove^TIMESERIES (1) AND Q1 (3-4)^1,NS\r\n  ^ ^NS,DV\r\n"
            " OCT 2026^TIMESERIES (2)^NS,DV\r\n Approve^TIMESERIES (2) AND Q1 (1-2)^5,NS\r\n"
            " Disapprove^TIMESERIES (2) AND Q1 (3-4)^5,NS\r\n  ^ ^NS,DV\r\n NET CHANGE^ ^NS,DV\r\n"
            " Approve^CALC V6 - V2^NS\r\n Disapprove^CALC V7 - V3^NS\r\n"
        )
        older = (  # a question last trended in wave 1
            "TTREND^5074\r\n OV,OI2,FU,O%,BR,RV,S2,P0,SA,SP\r\n Trend Table - Old Question\r\n TOTAL ANSWERING^TN^1\r\n"
            " SEP 2026^TIMESERIES (1)^NS,DV\r\n Yes^TIMESERIES (1) AND Q2 (1)^1,NS\r\n No^TIMESERIES (1) AND Q2 (2)^1,NS\r\n"
        )
        job.write_bytes(("[VERSION]\r\n 26.0\r\n[TABLES]\r\n" + table + older + "[BANNERS]\r\n OV\r\n").encode("cp1252"))
        data = root / "Data" / "NPA9984ts.csv"
        self._write_csv(data, [["Survnum", "Timeseries", "Q1", "Q2"], ["1", "2", "1", ""], ["2", "3", "4", ""]])
        return core.ProjectContext.from_values("9984", root), job, data

    def test_older_trend_tables_are_suggested_from_the_merge_mapping(self) -> None:
        context, job, _data = self._trend_job()
        run = core.plan_trend_tables(context)
        self.assertIsNone(run.merge_record)
        # No merge record: the data decides, and Q2 has no answers in wave 3.
        [older] = core.trend_table_choices(run)
        self.assertEqual((older.title, older.last_series, older.suggested),
                         ("Trend Table - Old Question", 1, False))

        record = context.project_root / "Data" / "Merge" / "merge_runs" / "merge_20261201T000000Z.json"
        record.parent.mkdir(parents=True)
        record.write_text(json.dumps({"column_mappings": [
            {"primary_col": "q2", "secondary_col": "q7", "method": "manual", "manual_confirmed": True},
        ]}), encoding="utf-8")
        run = core.plan_trend_tables(context)
        self.assertEqual(run.merge_record, record)
        [older] = core.trend_table_choices(run)
        self.assertTrue(older.suggested)
        self.assertEqual(older.evidence, ("Q2: mapped this wave (confirmed, earlier waves' q7)",))

        result, _backup = core.run_trend_tables(context, run, "NOV 3-5", add_older={older.title})
        self.assertEqual(len(result.updated), 2)
        self.assertIn(b" NOV 3-5^TIMESERIES (3)^NS,DV\r\n Yes^TIMESERIES (3) AND Q2 (1)^", job.read_bytes())

    def test_trend_tables_add_the_merged_datas_new_wave_to_the_job(self) -> None:
        import project_status

        context, job, data = self._trend_job()
        original = job.read_bytes()
        trends = project_status.trend_tables_status(context)
        self.assertEqual(trends.state, project_status.TODO)
        self.assertIn("has wave 3", trends.summary)
        # The job is built, so the WinCross job step's button is Update Trends.
        self.assertEqual(project_status.wincross_job_action(context), "trend_tables")
        status = {item.key: item for item in project_status.project_status(context)}
        self.assertEqual(status["wincross_job"].state, project_status.TODO)
        self.assertIn("trend tables: NPA9984ts.csv has wave 3", status["wincross_job"].summary)

        run = core.plan_trend_tables(context)
        self.assertEqual((run.source, run.output, run.data, run.new_series), (job, job, data, 3))
        result, backup = core.run_trend_tables(context, run, "nov 3-5")

        self.assertEqual(len(result.updated), 1)
        self.assertEqual(backup.parent, job.parent / "Backups")
        self.assertTrue(backup.name.startswith("NPA9984(TrendBackup "))
        self.assertEqual(backup.read_bytes(), original)
        updated = job.read_bytes()
        self.assertIn(b" NOV 3-5^TIMESERIES (3)^NS,DV\r\n Approve^TIMESERIES (3) AND Q1 (1-2)^9,NS\r\n", updated)
        self.assertIn(b" Approve^CALC V10 - V6^NS\r\n", updated)
        self.assertTrue(updated.endswith(b"[BANNERS]\r\n OV\r\n"))
        self.assertEqual(project_status.trend_tables_status(context).state, project_status.DONE)
        self.assertEqual(project_status.wincross_job_action(context), "build_job")  # trends done
        status = {item.key: item for item in project_status.project_status(context)}
        self.assertEqual(status["wincross_job"].state, project_status.DONE)

        again, second_backup = core.run_trend_tables(context, core.plan_trend_tables(context), "NOV 3-5")
        self.assertFalse(again.changed)
        self.assertIsNone(second_backup)
        self.assertEqual(job.read_bytes(), updated)

    def test_build_job_consumes_the_prior_job_and_adds_the_trend_wave(self) -> None:
        import project_status

        root = self._case_dir() / "NPA9983 Track"
        job_dir = root / "Job"
        (job_dir / "Table Gen").mkdir(parents=True)
        prior = job_dir / "NPA3880.job"
        prior.write_bytes((
            "[VERSION]\r\n 25.0\r\n[GLOSSARY]\r\n IF Q7 (1-2) ASSIGN VOTESPLIT = (1)\r\n[TABLES]\r\n"
            "TQ7^9011\r\n OV,OI\r\n Q7. Vote for Congress\r\n TOTAL ANSWERING^TN^1\r\n Stelson^Q7(1-2)^NS\r\n"
            "TTREND^5073\r\n OV,OI2\r\n Trend Table - Vote\r\n TOTAL ANSWERING^TN^1\r\n"
            " MAY 2024^TIMESERIES (1)^NS,DV\r\n Stelson^TIMESERIES (1) AND Q7 (1-2)^1,NS\r\n"
            "[BANNERS]\r\n Q7(1-2)^W70\r\n"
        ).encode("utf-8"))
        (job_dir / "NPA3880.cht").write_text("chart", encoding="utf-8")
        (job_dir / "Table Gen" / "NPA9983 FinalTABLES.autogen.txt").write_text(
            "[TABLES]\nTQ8^9010\n OV,OI,BR\n Q8. Vote for Congress\n TOTAL ANSWERING^TN^1\n Stelson^Q8(1-2)^NS\n",
            encoding="utf-8")
        record = root / "Data" / "Merge" / "merge_runs" / "merge_20261201T000000Z.json"
        record.parent.mkdir(parents=True)
        record.write_text(json.dumps({"secondary_code": "3880", "column_mappings": [
            {"primary_col": "q8", "secondary_col": "q7", "method": "manual", "manual_confirmed": True},
        ]}), encoding="utf-8")
        self._write_csv(root / "Data" / "NPA9983ts.csv", [["Survnum", "Timeseries", "Q8"], ["1", "1", "1"], ["2", "2", "3"]])
        context = core.ProjectContext.from_values("9983", root)

        job_status = project_status.wincross_job_status(context)
        self.assertEqual(job_status.state, project_status.TODO)
        self.assertIn("NPA3880.job is in Job", job_status.summary)
        self.assertEqual(project_status.wincross_job_action(context), "build_job")
        status = {item.key: item for item in project_status.project_status(context)}
        self.assertIn("Prior job NPA3880.job is in Job", status["wincross_job"].summary)

        run = core.plan_build_job(context)
        self.assertEqual((run.prior, run.consume, run.output), (prior, True, job_dir / "NPA9983.job"))
        built = core.build_job_text(run)
        self.assertEqual((built.new_series, built.older), (2, []))
        outcome = core.finish_build_job(context, run, built)

        job = (job_dir / "NPA9983.job").read_bytes()
        self.assertIn(b" IF Q8 (1-2) ASSIGN VOTESPLIT = (1)\r\n", job)
        self.assertIn(b"TQ8^9011\r\n OV,OI\r\n Q8. Vote for Congress\r\n", job)
        self.assertIn(b" PLACEHOLDER_DATE^TIMESERIES (2)^NS,DV\r\n Stelson^TIMESERIES (2) AND Q8 (1-2)^", job)
        self.assertIn(b" Q8(1-2)^W70", job)
        self.assertFalse(prior.exists())
        self.assertTrue(outcome.consumed.name.startswith("NPA3880(PriorJob "))
        self.assertEqual(outcome.consumed.parent, job_dir / "Backups")
        self.assertTrue((job_dir / "NPA9983.cht").is_file())
        self.assertEqual(outcome.renamed, ("NPA3880.cht -> NPA9983.cht",))
        self.assertEqual((job_dir / "NPA9983.run").read_bytes(),
                         b"[MISC]\r\nRunBoxPlainReport:1\r\nRunBoxEnhancedReport:0\r\n")  # plain text report
        self.assertIn("Tables from the prior job, adapted (1)", outcome.report.read_text(encoding="utf-8"))
        self.assertIn("plain text report in NPA9983.run", outcome.report.read_text(encoding="utf-8"))
        self.assertEqual(project_status.wincross_job_status(context).state, project_status.DONE)
        self.assertEqual(project_status.trend_tables_status(context).state, project_status.DONE)
        status = {item.key: item for item in project_status.project_status(context)}
        self.assertEqual(status["wincross_job"].state, project_status.DONE)

    def test_run_tables_defaults_to_the_plain_text_report(self) -> None:
        folder = self._case_dir()
        bare = folder / "bare.run"  # what WinCross writes before any run: comments only
        bare.write_bytes(b"// If there are no banners selected...\r\n\r\n")
        self.assertIn("plain text report", core.set_plain_text_report(bare))
        self.assertEqual(bare.read_bytes(),
                         b"// If there are no banners selected...\r\n\r\n[MISC]\r\n"
                         b"RunBoxPlainReport:1\r\nRunBoxEnhancedReport:0\r\n")

        used = folder / "used.run"
        used.write_bytes(b"[BANNER/TABLE SELECTIONS]\r\nBanner Name:Marginal\r\n[MISC]\r\nRunBoxBannerItemIndex:2\r\n"
                         b"RunBoxPlainReport:0\r\nRunBoxEnhancedReport:1\r\nAdvancedSelectionOption:0\r\n")
        core.set_plain_text_report(used)
        self.assertEqual(used.read_bytes(),
                         b"[BANNER/TABLE SELECTIONS]\r\nBanner Name:Marginal\r\n[MISC]\r\nRunBoxBannerItemIndex:2\r\n"
                         b"RunBoxPlainReport:1\r\nRunBoxEnhancedReport:0\r\nAdvancedSelectionOption:0\r\n")
        self.assertEqual(core.set_plain_text_report(used), "")  # already plain: left alone

    def test_a_waiting_prior_job_is_info_until_the_trend_merge(self) -> None:
        import project_status

        root = self._case_dir() / "NPA9981 Track"
        (root / "Job").mkdir(parents=True)
        (root / "Job" / "NPA3880.job").write_text("[TABLES]\n", encoding="utf-8")
        context = core.ProjectContext.from_values("9981", root)
        job_status = project_status.wincross_job_status(context)
        self.assertEqual(job_status.state, project_status.INFO)  # a waiting prior job is not To do yet
        self.assertIn("once the trend merge has run", job_status.summary)

    def test_test_run_build_job_writes_to_platform_test_and_keeps_the_prior_job(self) -> None:
        root = self._case_dir() / "NPA9982 Track"
        (root / "Job" / "Table Gen").mkdir(parents=True)
        prior = root / "Job" / "NPA3880.job"
        prior.write_text("[TABLES]\nTQ1^9001\n OV\n Q1. Party\n TOTAL^TN^1\n Dem^Q1(1)^NS\n", encoding="utf-8")
        (root / "Job" / "Table Gen" / "XTABLES.autogen.txt").write_text(
            "[TABLES]\nTQ1^9001\n OV\n Q1. Party\n TOTAL^TN^1\n Dem^Q1(1)^NS\n", encoding="utf-8")
        record = root / "Data" / "Merge" / "merge_runs" / "merge_1.json"
        record.parent.mkdir(parents=True)
        record.write_text(json.dumps({"secondary_code": "3880", "column_mappings": []}), encoding="utf-8")
        context = core.ProjectContext.from_values("9982", root)
        run = core.plan_build_job(context, test_run=True)
        self.assertEqual((run.consume, run.backup_dir), (False, None))
        outcome = core.finish_build_job(context, run, core.build_job_text(run))
        self.assertEqual(outcome.output, root / "PlatformTest" / "Job" / "NPA9982.job")
        self.assertTrue(prior.is_file())
        self.assertIsNone(outcome.trends)  # no merged data: no trend wave
        self.assertFalse((root / "Job" / "Backups").exists())

    def test_folded_phases_stay_folded_through_refreshes_and_sessions(self) -> None:
        import tkinter as tk

        from survey_ops_lite import PHASE_PREFIX, SurveyLauncherApp

        settings = self._case_dir() / "launcher_settings.json"
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("No display for Tk")
        root.withdraw()
        app = SurveyLauncherApp(root, settings_path=settings)
        tree = app.step_tree
        tree.item(PHASE_PREFIX + "Fielding", open=False)  # the user folds Fielding
        app._refresh_steps()  # e.g. after running a step
        self.assertFalse(tree.item(PHASE_PREFIX + "Fielding", "open"))
        self.assertTrue(tree.item(PHASE_PREFIX + "Setup", "open"))
        app.on_close()  # saves the folded phases and closes the window

        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        again = SurveyLauncherApp(root, settings_path=settings)
        self.assertFalse(again.step_tree.item(PHASE_PREFIX + "Fielding", "open"))
        self.assertTrue(again.step_tree.item(PHASE_PREFIX + "Delivery", "open"))

    def test_qc_results_window_reads_a_qc_run(self) -> None:
        import qc_results

        qc_dir = self._case_dir() / "NPA9978 Track" / "Job" / "QC" / "20261201_133118"
        qc_dir.mkdir(parents=True)
        (qc_dir / "prelim_qc_issues.csv").write_text(
            "\ufeffIssue ID,Severity,Status,File/source,Exact location,Issue description,Conflicting evidence,"
            "Recommended fix\n"
            "QC-001,Minor,Human review,data.csv,q5,Value 9 not a code,9 x 2,Check q5\n"
            "QC-002,Critical,Confirmed error,NPA9978.job,BANNERS line 12,`qstype` is not a column,1 row,Fix the name\n"
            "QC-003,Major,Human review,NPA9978.job,TQ11 line 40,`q11` code 4 not a response code,codes 1-3,Check\n",
            encoding="utf-8")
        (qc_dir / "prelim_qc_report.md").write_text(
            "| Input | Path |\n|---|---|\n| WinCross job / TABLES | C:\\job\\NPA9978.job |\n"
            "| Questionnaire JSON | C:\\tg\\NPA9978JSON.json |\n| Data | C:\\data\\NPA9978ts.csv |\n", encoding="utf-8")
        results = qc_results.load_qc_results(qc_dir)
        self.assertEqual(results.counts(), {"Critical": 1, "Major": 1, "Minor": 1})
        self.assertEqual([i.id for i in results.shown()], ["QC-002", "QC-003", "QC-001"])  # Critical first
        self.assertEqual([i.id for i in results.shown("Major")], ["QC-003"])
        self.assertEqual([i.id for i in results.shown(search="QSTYPE")], ["QC-002"])
        self.assertEqual(results.inputs["Data"], "C:\\data\\NPA9978ts.csv")
        self.assertEqual(results.when, "Dec 1 13:31")
        self.assertEqual(qc_results.latest_qc_folder(qc_dir.parents[1]), qc_dir)

    def test_a_current_qc_is_viewed_and_a_stale_one_run_again(self) -> None:
        import time

        import project_status

        root = self._case_dir() / "NPA9977 Track"
        qc_dir = root / "Job" / "QC" / "20261201_100000"
        qc_dir.mkdir(parents=True)
        issues = qc_dir / "prelim_qc_issues.csv"
        issues.write_text("Issue ID,Severity\n", encoding="utf-8")
        (qc_dir / "prelim_qc_report.md").write_text("report", encoding="utf-8")
        self._write_csv(root / "Data" / "NPA9977ts.csv", [["survnum"], ["1"]])
        context = core.ProjectContext.from_values("9977", root)
        now = time.time()
        os.utime(root / "Data" / "NPA9977ts.csv", (now - 600, now - 600))
        os.utime(issues, (now - 300, now - 300))
        self.assertEqual(project_status.current_qc_folder(context), qc_dir)  # View QC
        os.utime(root / "Data" / "NPA9977ts.csv", (now, now))  # new data after the QC
        self.assertIsNone(project_status.current_qc_folder(context))  # Run QC again

    def test_a_suffixed_survey_id_finds_the_job_numbers_merged_data(self) -> None:
        import project_status

        root = self._case_dir() / "NPA9979pt"
        data = root / "Data"
        data.mkdir(parents=True)
        self._write_csv(data / "NPA9979PT.csv", [["survnum", "q1"], ["1", "1"]])
        self._write_csv(data / "NPA9979ts.csv", [["survnum", "timeseries", "q1"], ["1", "2", "1"]])
        context = core.ProjectContext.from_values("NPA9979PT", root)
        self.assertEqual(core.data_file_prefix(context), "NPA9979")
        self.assertEqual(core.merged_data_file(context), data / "NPA9979ts.csv")
        current, timeseries, files = project_status._data_files(context)
        self.assertEqual((current.name, timeseries.name), ("NPA9979PT.csv", "NPA9979ts.csv"))

        # Weighting's output, the coded open ends and backups are made from it: never the merged data.
        for name in ("NPA9979ts_weighted.csv", "NPA9979ts-OEcoded.csv", "NPA9979ts_backup.csv", "NPA9979ts_bak.csv"):
            self._write_csv(data / name, [["survnum"], ["1"]])
        self.assertEqual(core.merged_data_file(context), data / "NPA9979ts.csv")
        self.assertEqual(project_status._data_files(context)[1].name, "NPA9979ts.csv")
        self.assertFalse(core.is_derived_data_file(data / "NPA9979tsSB.csv"))
        self.assertFalse(core.is_derived_data_file(data / "NPA9979ts_appendSB.csv"))

    def test_test_run_trend_tables_write_to_platform_test_and_leave_the_job(self) -> None:
        context, job, _data = self._trend_job()
        original = job.read_bytes()
        run = core.plan_trend_tables(context, test_run=True)
        test_job = context.project_root / "PlatformTest" / "Job" / "NPA9984.job"
        self.assertEqual((run.source, run.output, run.backup_dir), (job, test_job, None))
        result, backup = core.run_trend_tables(context, run, "NOV 3-5")
        self.assertTrue(result.changed)
        self.assertIsNone(backup)
        self.assertEqual(job.read_bytes(), original)
        self.assertIn(b"NOV 3-5^TIMESERIES (3)", test_job.read_bytes())
        self.assertEqual(core.plan_trend_tables(context, test_run=True).source, test_job)
        self.assertFalse((job.parent / "Backups").exists())

    def test_open_end_coder_command_passes_project_context(self) -> None:
        case = self._case_dir()
        project_root = case / "NPA9996 Project"
        work_dir = project_root / "Data" / "Partial" / "Open Ends"
        work_dir.mkdir(parents=True)
        fake_app = case / "app"
        entry = fake_app / "pipelines" / "open_end_coder" / "oe_record_coder_gui.py"
        entry.parent.mkdir(parents=True)
        entry.write_text("", encoding="utf-8")
        context = core.ProjectContext.from_values("9996", project_root)
        tool = core.TOOL_BY_KEY["open_end_coder"]

        command = core.build_tool_command(
            context,
            tool,
            work_dir,
            app_root=fake_app,
            python_executable="python-test",
        )

        self.assertEqual(command[:2], ["python-test", str(entry)])
        self.assertEqual(command[command.index("--survey-id") + 1], "NPA9996")
        self.assertEqual(command[command.index("--project-root") + 1], str(project_root))
        self.assertEqual(command[command.index("--work-dir") + 1], str(work_dir))

    def test_tool_command_passes_shared_context(self) -> None:
        from dataclasses import replace

        case = self._case_dir()
        project_root = case / "NPA9995 Project"
        qst = project_root / "Qst"
        qst.mkdir(parents=True)
        fake_app = case / "app"
        entry = fake_app / "pipelines" / "wincross_table_generator" / "survey_pipeline_gui.py"
        entry.parent.mkdir(parents=True)
        entry.write_text("", encoding="utf-8")
        context = core.ProjectContext.from_values("9995", project_root)
        # Table Gen now runs inside the launcher; a windowed tool taking the launch
        # context (as the Table Gen window once did) still gets it on its command line.
        tool = replace(
            core.TOOL_BY_KEY["wincross"], internal_action="", accepts_launch_context=True,
            entry_candidates=(("pipelines", "wincross_table_generator", "survey_pipeline_gui.py"),),
        )
        core.run_project_startup(context)
        work_dir = context.ensure_work_dir(tool)

        command = core.build_tool_command(
            context,
            tool,
            work_dir,
            app_root=fake_app,
            python_executable="python-test",
        )

        self.assertEqual(command[:2], ["python-test", str(entry)])
        self.assertEqual(command[command.index("--survey-id") + 1], "NPA9995")
        self.assertEqual(command[command.index("--work-dir") + 1], str(work_dir))
        self.assertEqual(command[command.index("--source-root") + 1], str(qst))

    def test_python_tools_run_with_this_python_from_source(self) -> None:
        with patch.object(core.sys, "frozen", False, create=True):
            self.assertEqual(core.python_command(), [sys.executable])

    def test_packaged_launcher_runs_python_tools_with_installed_python(self) -> None:
        # Frozen, sys.executable is the launcher EXE, so a real Python is looked up instead.
        found = {"py": r"C:\Windows\py.exe", "python": r"C:\Python\python.exe"}
        with patch.object(core.sys, "frozen", True, create=True), \
                patch.dict(os.environ, {core.PYTHON_OVERRIDE_ENV: ""}), \
                patch.object(core.shutil, "which", side_effect=found.get):
            self.assertEqual(core.python_command(), [r"C:\Windows\py.exe", "-3"])

    def test_packaged_launcher_reruns_the_merge_with_installed_python(self) -> None:
        # Packaged, the launcher EXE must not be handed the merge's arguments.
        import merge_autorun

        run = {"primary_path": "a.csv", "secondary_path": "b.csv", "output_path": "ts.csv"}
        found = {"py": r"C:\Windows\py.exe"}
        with patch.object(core.sys, "frozen", True, create=True),                 patch.dict(os.environ, {core.PYTHON_OVERRIDE_ENV: ""}),                 patch.object(core.shutil, "which", side_effect=found.get):
            command = merge_autorun.build_rerun_command(run, Path("C:/job/Data/Merge"))
        self.assertEqual(command[:2], [r"C:\Windows\py.exe", "-3"])
        self.assertTrue(command[2].endswith("unified_merge.py"))

    def test_packaged_launcher_skips_store_python_and_explains_when_none(self) -> None:
        store = {"python": r"C:\Users\x\AppData\Local\Microsoft\WindowsApps\python.exe"}
        with patch.object(core.sys, "frozen", True, create=True), \
                patch.dict(os.environ, {core.PYTHON_OVERRIDE_ENV: ""}), \
                patch.object(core.shutil, "which", side_effect=store.get):
            with self.assertRaises(FileNotFoundError) as caught:
                core.python_command()
        self.assertIn("no Python 3 was found", str(caught.exception))

    def test_packaged_launcher_does_not_pass_its_own_tcl_paths_to_tools(self) -> None:
        bundle = r"C:\Temp\_MEI12345"
        environ = {
            "TCL_LIBRARY": bundle + r"\_tcl_data", "TK_LIBRARY": bundle + r"\_tk_data",
            "_PYI_APPLICATION_HOME_DIR": bundle, "PATH": r"C:\Windows", "OTHER_TCL": "kept",
        }
        env = core.tool_base_environment(environ, bundle)
        self.assertNotIn("TCL_LIBRARY", env)
        self.assertNotIn("TK_LIBRARY", env)
        self.assertNotIn("_PYI_APPLICATION_HOME_DIR", env)
        self.assertEqual(env["PATH"], r"C:\Windows")
        self.assertEqual(env["PYINSTALLER_RESET_ENVIRONMENT"], "1")

    def test_tool_environment_is_untouched_from_source(self) -> None:
        environ = {"TCL_LIBRARY": r"C:\Python\tcl\tcl8.6"}
        self.assertEqual(core.tool_base_environment(environ, ""), environ)

    def test_packaged_launcher_honours_python_override(self) -> None:
        with patch.object(core.sys, "frozen", True, create=True), \
                patch.dict(os.environ, {core.PYTHON_OVERRIDE_ENV: sys.executable}):
            self.assertEqual(core.python_command(), [sys.executable])

    def test_recent_project_pairing_is_reused_and_deduplicated(self) -> None:
        case = self._case_dir()
        settings_path = case / "launcher_settings.json"
        first_root = case / "NPA9994"
        second_root = case / "NPA9993"
        first_root.mkdir()
        second_root.mkdir()
        first = core.ProjectContext.from_values("9994", first_root)
        second = core.ProjectContext.from_values("9993", second_root)

        core.remember_project(first, settings_path=settings_path)
        core.remember_project(second, settings_path=settings_path)
        settings = core.remember_project(first, settings_path=settings_path)

        self.assertEqual(settings["last_survey_id"], "NPA9994")
        self.assertEqual(len(settings["recent_projects"]), 2)
        self.assertEqual(settings["recent_projects"][0]["project_root"], str(first_root.resolve()))

    def test_launch_is_process_isolated_and_records_context(self) -> None:
        case = self._case_dir()
        project_root = case / "NPA9990 Project"
        project_root.mkdir()
        fake_app = case / "app"
        entry = fake_app / "pipelines" / "table_merger" / "sheetMerging_GUI.py"
        entry.parent.mkdir(parents=True)
        entry.write_text("", encoding="utf-8")
        context = core.ProjectContext.from_values("9990", project_root)
        tool = core.TOOL_BY_KEY["table_merger"]
        core.run_project_startup(context)

        with patch.object(core.subprocess, "Popen") as popen:
            process, work_dir, command = core.launch_tool(context, tool, app_root=fake_app)

        self.assertIs(process, popen.return_value)
        self.assertEqual(work_dir, project_root / "Data")
        self.assertEqual(command[1], str(entry))
        call = popen.call_args
        self.assertEqual(call.kwargs["cwd"], str(work_dir))
        self.assertEqual(call.kwargs["env"]["SURVEY_PLATFORM_SURVEY_ID"], "NPA9990")
        self.assertEqual(call.kwargs["env"]["SURVEY_PLATFORM_PROJECT_ROOT"], str(project_root))
        self.assertEqual(call.kwargs["env"]["SURVEY_PLATFORM_WORK_DIR"], str(work_dir))
        self.assertEqual(call.kwargs["env"]["SURVEY_PLATFORM_SOURCE_ROOT"], str(project_root))
        self.assertTrue(context.manifest_path.exists())

    def test_startup_creates_a_missing_qst_folder(self) -> None:
        project_root = self._case_dir() / "NPA9987 Project"
        (project_root / "Data").mkdir(parents=True)
        context = core.ProjectContext.from_values("9987", project_root)
        self.assertIn(project_root / "Qst", core.inspect_project_startup(context).missing_directories)

        result = core.run_project_startup(context)

        self.assertTrue((project_root / "Qst").is_dir())
        self.assertIn(project_root / "Qst", result.created_directories)
        self.assertEqual(result.docx_action, "no_final_docx")
        self.assertEqual(result.check.docx_status, "no_final_docx")
        self.assertEqual(core.run_project_startup(context).created_directories, ())

    def test_header_runner_runs_while_an_opened_app_is_open(self) -> None:
        from types import SimpleNamespace

        from survey_ops_lite import SurveyLauncherApp

        class Process:
            def __init__(self) -> None:
                self.code = None

            def poll(self):
                return self.code

        class Runner:
            text = ""

            def start(self, text: str = "") -> None:
                self.text = text

            def stop(self) -> None:
                self.text = ""

        scheduled: list[object] = []
        root = SimpleNamespace(after=lambda _ms, callback: scheduled.append(callback) or "job",
                               after_cancel=lambda _job: None)
        logged: list[str] = []
        merger, weighting = Process(), Process()
        refreshed: list[bool] = []
        app = SimpleNamespace(root=root, runner=Runner(), log=logged.append, _watch_job=None,
                              TOOL_WATCH_MS=500, running_tools=[("Table Merger", merger), ("Weighting", weighting)],
                              context=object(), _refresh_steps=lambda: refreshed.append(True))
        app.running_tools_text = lambda: SurveyLauncherApp.running_tools_text(app)
        app._watch_tools = lambda: SurveyLauncherApp._watch_tools(app)

        SurveyLauncherApp._watch_tools(app)
        self.assertEqual(app.runner.text, "Running: Table Merger, Weighting")
        self.assertEqual(len(scheduled), 1)  # checks again shortly
        self.assertEqual(refreshed, [])

        merger.code = 0
        SurveyLauncherApp._watch_tools(app)
        self.assertEqual(app.runner.text, "Running: Weighting")
        self.assertEqual(logged, ["Table Merger closed."])
        self.assertEqual(refreshed, [True])  # the step list re-reads what the app saved

        weighting.code = 0
        SurveyLauncherApp._watch_tools(app)
        self.assertEqual(app.runner.text, "")  # stopped once nothing is open
        self.assertIsNone(app._watch_job)
        self.assertEqual(len(scheduled), 2)  # no more checks

    def _table_gen_job(self) -> tuple[core.ProjectContext, Path]:
        project_root = self._case_dir() / "NPA9988 Project"
        table_gen = project_root / "Job" / "Table Gen"
        table_gen.mkdir(parents=True)
        return core.ProjectContext.from_values("9988", project_root), table_gen

    def test_table_gen_runs_on_the_final_questionnaire_with_extras_in_their_own_folder(self) -> None:
        context, table_gen = self._table_gen_job()
        with self.assertRaisesRegex(FileNotFoundError, "Project Startup"):
            core.plan_table_gen(context)  # no final questionnaire yet
        for name in ("NPA9988 Draft 2.docx", "NPA9988 Final.docx", "~$A9988 Final.docx"):
            (table_gen / name).write_bytes(b"d")
        with self.assertRaisesRegex(FileNotFoundError, "no PDF"):
            core.plan_table_gen(context)
        (table_gen / "NPA9988 Final.pdf").write_bytes(b"p")

        run = core.plan_table_gen(context)
        extra = table_gen / "Extra Outputs"
        self.assertEqual(run.docx, table_gen / "NPA9988 Final.docx")
        self.assertEqual(run.tables, table_gen / "NPA9988 FinalTABLES.autogen.txt")
        self.assertEqual(run.output_dir, table_gen)
        self.assertEqual(
            [run.raw, run.banners, run.cover, run.log],
            [extra / "NPA9988 FinalRAW.txt", extra / "NPA9988 FinalBANNERS.autogen.txt",
             extra / "NPA9988 FinalCOVER.autogen.docx", extra / "Table Gen log.txt"],
        )
        self.assertEqual(run.json, table_gen / "NPA9988 FinalJSON.json")  # beside TABLES, not in Extra Outputs
        args = run.arguments()
        self.assertEqual(args[args.index("--json-out") + 1], str(run.json))
        self.assertIn("--ignore-config", args)

        test_run = core.plan_table_gen(context, test_run=True)
        self.assertEqual(test_run.docx, run.docx)  # inputs from the live folder
        self.assertEqual(test_run.tables, context.project_root / "PlatformTest" / "Job" / "Table Gen" / run.tables.name)
        self.assertEqual(test_run.json.parent, context.project_root / "PlatformTest" / "Job" / "Table Gen")

    def test_run_table_gen_runs_the_pipeline_without_a_window_and_keeps_a_log(self) -> None:
        context, table_gen = self._table_gen_job()
        (table_gen / "NPA9988 Final.docx").write_bytes(b"d")
        (table_gen / "NPA9988 Final.pdf").write_bytes(b"p")
        run = core.plan_table_gen(context)
        fake_app = self._case_dir() / "app"
        wrapper = fake_app / "pipelines" / "wincross_table_generator" / "unified_pipeline.py"
        wrapper.parent.mkdir(parents=True)
        wrapper.write_text("", encoding="utf-8")

        def finished(command, **kwargs):
            run.tables.write_text("tables", encoding="utf-8")
            return core.subprocess.CompletedProcess(command, 0, stdout="[pipeline] done\n")

        with patch.object(core.subprocess, "run", side_effect=finished) as called:
            code, output = core.run_table_gen(run, app_root=fake_app)
        command = called.call_args.args[0]
        self.assertEqual(command[-len(run.arguments()):], run.arguments())
        self.assertIn(str(wrapper), command)
        self.assertEqual((code, output), (0, "[pipeline] done\n"))
        self.assertIn("[pipeline] done", run.log.read_text(encoding="utf-8"))

        run.tables.unlink()
        with patch.object(core.subprocess, "run",
                          return_value=core.subprocess.CompletedProcess([], 0, stdout="")):
            code, output = core.run_table_gen(run, app_root=fake_app)
        self.assertEqual(code, 1)  # a clean exit without the tables file is a failure
        self.assertIn("not written", output)

    def test_fixed_tables_without_data_columns_are_removed_after_table_gen(self) -> None:
        root = self._case_dir() / "NPA9977 Job"
        tables = root / "Job" / "Table Gen" / "NPA9977 FinalTABLES.autogen.txt"
        tables.parent.mkdir(parents=True)
        text = "\n".join([
            "```", "[TABLES]",
            "TQ1^9001", " BANNER1", " Q1 header", " TOTAL^TN^1", " Yes^Q1 (1)^NS",
            "TGVOTEHIST^9002", " BANNER1", " General Vote History", " TOTAL^TN^0", " 2024^VF_G2024 (A)^NS",
            " 0/4^VOTEHIST (0)^NS",
            "TLANG^9003", " BANNER2", " Interview language", " TOTAL ANSWERING^TN^1", " English^QLANG (1,499)^NS",
            "TINTERVIEWTYPE^9004", " BANNER2", " Interview type", " TOTAL ANSWERING^TN^1", " Landline^INTTYPE (1)^NS",
            "```", "",
        ])
        tables.write_text(text, encoding="utf-8")
        context = core.ProjectContext.from_values("NPA9977PT", root)

        self.assertIn("no data in Data or Data\\Merge", core.check_static_tables(context, tables)[0])
        self.assertEqual(tables.read_text(encoding="utf-8"), text)  # nothing to check against: all kept

        merge = root / "Data" / "Merge"
        merge.mkdir(parents=True)
        (merge / "NPA9970tsSB.csv").write_text("survnum,Q1,qlang,VOTEHIST\n1,1,1,2\n", encoding="cp1252")
        self.assertEqual(core.static_table_data_file(context), merge / "NPA9970tsSB.csv")  # the earlier wave
        (root / "Data" / "NPA9977.csv").write_text("survnum,Q1,VOTEHIST,inttype\n1,1,2,1\n", encoding="utf-8")
        self.assertEqual(core.static_table_data_file(context), root / "Data" / "NPA9977.csv")  # this wave first

        notes = core.check_static_tables(context, tables)
        self.assertEqual(notes[0], "Removed 1 table(s) with no column in NPA9977.csv: Interview language (no QLANG)")
        self.assertIn("Kept General Vote History, but the data has no VF_G2024", notes[1])
        result = tables.read_text(encoding="utf-8")
        self.assertNotIn("TLANG^9003", result)
        self.assertNotIn("QLANG", result)
        for kept in ("TQ1^9001", "TGVOTEHIST^9002", "TINTERVIEWTYPE^9004", " Landline^INTTYPE (1)^NS"):
            self.assertIn(kept, result)
        self.assertTrue(result.rstrip().endswith("```"))

    def test_test_run_qc_checks_the_test_table_gen_outputs(self) -> None:
        context, table_gen = self._table_gen_job()
        (table_gen / "Extra Outputs").mkdir()
        live_tables = table_gen / "NPA9988 FinalTABLES.autogen.txt"
        live_json = table_gen / "Extra Outputs" / "NPA9988 FinalJSON.json"
        live_tables.write_text("t", encoding="utf-8")
        live_json.write_text("{}", encoding="utf-8")
        sys.path.insert(0, str(Path(__file__).resolve().parent / "pipelines" / "qc_checker"))
        import prelim_qc

        live = prelim_qc.find_inputs(context.project_root, context.survey_id)
        # No test Table Gen run yet: the live files.
        self.assertEqual(core.prefer_test_table_gen(context, live, prelim_qc.find_inputs), live)

        test_gen = context.project_root / "PlatformTest" / "Job" / "Table Gen"
        (test_gen / "Extra Outputs").mkdir(parents=True)
        test_tables = test_gen / live_tables.name
        test_json = test_gen / "Extra Outputs" / live_json.name
        test_tables.write_text("t", encoding="utf-8")
        test_json.write_text("{}", encoding="utf-8")
        chosen = core.prefer_test_table_gen(context, live, prelim_qc.find_inputs)
        self.assertEqual((chosen.tables_path, chosen.questionnaire_json), (test_tables, test_json))
        self.assertEqual(chosen.data_path, live.data_path)

        finished = context.project_root / "Job" / "NPA9988.job"  # a hand-finished job file still wins
        finished.write_text("j", encoding="utf-8")
        live = prelim_qc.find_inputs(context.project_root, context.survey_id)
        chosen = core.prefer_test_table_gen(context, live, prelim_qc.find_inputs)
        self.assertEqual((chosen.tables_path, chosen.questionnaire_json), (finished, test_json))

    def test_questionnaire_json_is_found_in_table_gen_extra_outputs(self) -> None:
        context, table_gen = self._table_gen_job()
        self.assertEqual(core.table_gen_folders(table_gen), [table_gen])
        extra = table_gen / "Extra Outputs"
        extra.mkdir()
        (extra / "NPA9988 FinalJSON.json").write_text("{}", encoding="utf-8")
        self.assertEqual(core.table_gen_folders(table_gen), [table_gen, extra])
        self.assertEqual(core.table_gen_folders(None), [])

        sys.path.insert(0, str(Path(__file__).resolve().parent / "pipelines" / "qc_checker"))
        import prelim_qc

        inputs = prelim_qc.find_inputs(context.project_root, context.survey_id)
        self.assertEqual(inputs.questionnaire_json, extra / "NPA9988 FinalJSON.json")

    def test_test_run_sends_outputs_to_the_platform_test_folder(self) -> None:
        case = self._case_dir()
        project_root = case / "NPA9989 Project"
        project_root.mkdir()
        fake_app = case / "app"
        for parts in (("table_merger", "sheetMerging_GUI.py"),):
            entry = fake_app / "pipelines" / parts[0] / parts[1]
            entry.parent.mkdir(parents=True)
            entry.write_text("", encoding="utf-8")
        context = core.ProjectContext.from_values("9989", project_root)
        core.run_project_startup(context)
        test_root = project_root / "PlatformTest"
        self.assertEqual(core.test_output_dir(context, create=False), test_root)
        self.assertFalse(test_root.exists())
        expected = test_root / "Data"  # the merger's usual folder, inside PlatformTest

        with patch.object(core.subprocess, "Popen") as popen:
            _process, work_dir, _command = core.launch_tool(
                context, core.TOOL_BY_KEY["table_merger"], app_root=fake_app, test_run=True)
        env = popen.call_args.kwargs["env"]
        self.assertEqual(work_dir, project_root / "Data")  # inputs still come from Data
        self.assertEqual(env["SURVEY_PLATFORM_OUTPUT_DIR"], str(expected))
        self.assertEqual(env["SURVEY_PLATFORM_TEST_RUN"], "1")
        self.assertEqual(env["SURVEY_PLATFORM_TEST_DIR"], str(test_root))
        self.assertTrue(expected.is_dir())

        table_gen = test_root / "Job" / "Table Gen"
        self.assertEqual(core.mirror_in_test_dir(context, project_root / "Job" / "Table Gen"), table_gen)
        self.assertEqual(core.mirror_in_test_dir(context, table_gen), table_gen)  # already inside

        with patch.object(core.subprocess, "Popen") as popen:
            core.launch_tool(context, core.TOOL_BY_KEY["table_merger"], app_root=fake_app)
        env = popen.call_args.kwargs["env"]
        self.assertEqual(env["SURVEY_PLATFORM_OUTPUT_DIR"], str(project_root / "Data"))
        self.assertEqual(env["SURVEY_PLATFORM_TEST_RUN"], "")

    def test_survey_id_path_mismatch_is_reported(self) -> None:
        root = self._case_dir() / "NPA9992 Project"
        root.mkdir()
        context = core.ProjectContext.from_values("NPA9991", root)

        self.assertIn("NPA9992", context.warnings()[0])
        self.assertIn("NPA9991", context.warnings()[0])

    def test_project_startup_accepts_final_followed_by_a_date(self) -> None:
        root = self._case_dir() / "NPA9994 Track Week 2"
        qst = root / "Qst"
        qst.mkdir(parents=True)
        files = {
            "NPA9994 Track Week 2 Draft 1.docx": 100,
            "NPA9994 Track Week 2 Final 10.19.26.docx": 200,
            "NPA9994 Track Week 2 Final - Phone.docx": 300,
            "NPA9994 Track Week 2 Final - SMS.docx": 400,
            "NPA9994 SPANISH FINAL 10.19.26.docx": 500,
        }
        for name, stamp in files.items():
            (qst / name).write_bytes(name.encode())
            os.utime(qst / name, (stamp, stamp))
        context = core.ProjectContext.from_values("NPA9994", root)

        self.assertEqual(core.find_latest_final_docx(context), qst / "NPA9994 Track Week 2 Final 10.19.26.docx")

        for stem in ("X FINAL 9.30.26", "X Final 10-19-2026", "X Final_20261019", "X Final", "X FINALFINAL"):
            self.assertTrue(core.is_final_questionnaire_name(stem), stem)
        for stem in ("X Final - Phone", "X Spanish Final", "X Semifinal", "X Final 2", "X Finalized"):
            self.assertFalse(core.is_final_questionnaire_name(stem), stem)

    def test_tomas_is_off_by_default_and_can_be_turned_on(self) -> None:
        import platform_features

        case = self._case_dir()
        config = case / "survey_tool_config.json"
        with patch.dict(os.environ, {"SURVEYPLATFORM_TOMAS": ""}):
            self.assertFalse(platform_features.tomas_enabled(config))
            config.write_text(json.dumps({"features": {"tomas": "yes"}}), encoding="utf-8")
            self.assertFalse(platform_features.tomas_enabled(config))
            config.write_text(json.dumps({"features": {"tomas": True}}), encoding="utf-8")
            self.assertTrue(platform_features.tomas_enabled(config))
        with patch.dict(os.environ, {"SURVEYPLATFORM_TOMAS": "0"}):
            self.assertFalse(platform_features.tomas_enabled(config))

        with patch.dict(os.environ, {"SURVEYPLATFORM_TOMAS": "0"}):
            self.assertNotIn("tomas", [tool.key for tool in core.active_tools()])
        with patch.dict(os.environ, {"SURVEYPLATFORM_TOMAS": "1"}):
            self.assertIn("tomas", [tool.key for tool in core.active_tools()])
        self.assertIn("tomas", core.TOOL_BY_KEY)

    def _write_csv(self, path: Path, rows: list[list[str]]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(",".join(row) for row in rows) + "\n", encoding="utf-8")

    def test_launcher_lists_every_daily_tool(self) -> None:
        keys = [tool.key for tool in core.TOOLS]
        for key in (
            "project_startup", "wincross", "table_merger", "open_end_coder", "quota_checker",
            "weighting", "trend_table_updater", "auto_results", "prelim_qc", "dashboard",
        ):
            self.assertIn(key, keys)
        self.assertNotIn("browser_workbench", keys)  # the launcher's own steps cover its tools
        self.assertEqual(core.resolve_tool_entry(core.TOOL_BY_KEY["weighting"]).name, "weighting_gui.py")
        self.assertEqual(core.resolve_tool_entry(core.TOOL_BY_KEY["dashboard"]).name, "survey_platform_gui.py")

    def test_one_step_list_covers_every_tool_and_status_line(self) -> None:
        import project_status
        from survey_ops_lite import JOB_PHASES, MORE_TOOLS, WINCROSS_JOB_TOOLS

        steps = [step for _phase, phase_steps in JOB_PHASES for step in phase_steps]
        step_keys = [step.key for step in steps]
        self.assertEqual(len(step_keys), len(set(step_keys)))
        self.assertEqual([phase for phase, _steps in JOB_PHASES], ["Setup", "Fielding", "Delivery"])
        # Setup in dependency order: Table Gen's JSON -> the trend mapping -> the WinCross job.
        self.assertEqual([step.key for step in JOB_PHASES[0][1]], ["questionnaire", "table_gen", "merge", "wincross_job"])
        self.assertEqual(next(step.label for step in steps if step.key == "merge"), "Trend mapping")
        # Every tool is a job step, a WinCross job step action, or under More tools, once.
        listed = [step.tool_key for step in steps if step.tool_key] + list(MORE_TOOLS)
        self.assertEqual(len(listed), len(set(listed)))
        self.assertEqual(set(listed) | set(WINCROSS_JOB_TOOLS.values()), {tool.key for tool in core.TOOLS})
        # Every status line is a step's row, and a step with a status runs the tool its line names.
        root = self._case_dir() / "NPA9987 Project"
        root.mkdir(parents=True)
        items = project_status.project_status(core.ProjectContext.from_values("9987", root))
        by_key = {step.key: step for step in steps}
        for item in items:
            self.assertIn(item.key, by_key)
            if item.tool_key:
                self.assertEqual(by_key[item.key].tool_key, item.tool_key)

    def test_question_browser_opens_the_dashboard_on_its_tab(self) -> None:
        root = self._case_dir() / "NPA9986 Project"
        root.mkdir(parents=True)
        context = core.ProjectContext.from_values("9986", root)
        tool = core.TOOL_BY_KEY["dashboard"]
        command = core.build_tool_command(context, tool, context.project_root, python_executable="python")
        self.assertEqual(tool.label, "Question Browser")
        self.assertEqual(command[-2:], ["--tab", "Question Browser"])

    def test_prelim_qc_writes_report_under_job_qc(self) -> None:
        root = self._case_dir() / "NPA9996 Track"
        (root / "Job").mkdir(parents=True)
        (root / "Job" / "NPA9996.job").write_text(
            "[TABLES]\nTQ1^1\n OV,OI\n Q1. Test\n Yes^Q1(1)^NS\n Ghost^MISSING(1)^NS\n", encoding="utf-8"
        )
        self._write_csv(root / "Data" / "NPA9996.csv", [["q1"], ["1"]])
        context = core.ProjectContext.from_values("NPA9996", root)

        report_path, counts, inputs = core.run_prelim_qc(context)

        self.assertEqual(report_path.parent.parent, root / "Job" / "QC")
        self.assertEqual(counts.get("Critical"), 1)
        self.assertEqual(inputs.data_path.name, "NPA9996.csv")
        self.assertIn("prelim_qc", json.loads(context.manifest_path.read_text(encoding="utf-8"))["tools"])


if __name__ == "__main__":
    unittest.main()
