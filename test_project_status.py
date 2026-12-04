from __future__ import annotations

import os
import shutil
import sys
import time
import unittest
import uuid
from pathlib import Path


APP_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_ROOT))
sys.path.insert(0, str(APP_ROOT / "pipelines" / "open_end_coder"))

import oe_record_coder_core as oe  # noqa: E402
import project_status as ps  # noqa: E402
import survey_launcher_core as core  # noqa: E402


def _touch(path: Path, stamp: float, text: str = "x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    os.utime(path, (stamp, stamp))
    return path


class ProjectStatusTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = APP_ROOT / ".tmp_tests" / "project_status" / uuid.uuid4().hex / "NPA9993 Track"
        self.addCleanup(lambda: shutil.rmtree(self.root.parent, ignore_errors=True))
        self.root.mkdir(parents=True)
        self.context = core.ProjectContext.from_values("NPA9993", self.root)
        self.now = time.time()

    def _status(self) -> dict[str, ps.StatusItem]:
        return {item.key: item for item in ps.project_status(self.context)}

    def test_empty_project_lists_steps_to_do(self) -> None:
        status = self._status()
        self.assertEqual(status["questionnaire"].state, ps.TODO)
        self.assertEqual(status["table_gen"].state, ps.TODO)
        self.assertEqual(status["merge"].state, ps.INFO)
        self.assertEqual(status["weighting"].state, ps.TODO)
        self.assertEqual(status["weighting"].tool_key, "weighting")

    def _weighting_run(self, stamp: float, max_error: float = 0.033, warnings: tuple[str, ...] = ()) -> Path:
        import json

        import pandas as pd

        data_dir = self.root / "Data"
        targets = _touch(data_dir / "NPA9993 Weighting combos.xlsx", stamp - 100)
        config = {
            "targets_path": targets.as_posix(), "targets_sheet": "Weighting 2018",
            "variables": {"Region": {"column": "regioncode"}, "Sex": {"column": "q100"},
                          "Men / Women": {"column": "Q100"}, "Party": {"column": "party"},
                          "EDU": {"column": "q102"}, "IMP": {"column": "q108"}},
            "blocks": [{"rows": "Region", "cols": "Sex", "enabled": True},
                       {"rows": "Party", "cols": "Men / Women", "enabled": True},  # q100 again
                       {"rows": "Age", "cols": "Sex", "enabled": False}],
            "manual_targets": [{"variable": "EDU", "enabled": True}, {"variable": "IMP", "enabled": False}],
        }
        _touch(data_dir / "NPA9993ts_weighting.json", stamp, json.dumps(config))
        report = data_dir / "NPA9993ts_weight_report.xlsx"
        measures = [("sample_filter", "timeseries(MAX) [timeseries (MAX) = 12]"), ("respondents", 400),
                    ("converged", True), ("max_error_pts", max_error), ("at_cap", 0), ("efficiency_pct", 76.7)]
        with pd.ExcelWriter(report) as writer:
            pd.DataFrame(measures, columns=["Measure", "Value"]).to_excel(writer, sheet_name="Summary", index=False)
            pd.DataFrame({"Warning": list(warnings) or ["None"]}).to_excel(writer, sheet_name="Warnings", index=False)
        os.utime(report, (stamp, stamp))
        return report

    def test_weighting_shows_when_it_ran_and_how_many_variables(self) -> None:
        _touch(self.root / "Data" / "NPA9993ts.csv", self.now - 900)
        report = self._weighting_run(self.now - 500, warnings=("Sex within Age: no respondents in 'Refused | Men'",))

        item = self._status()["weighting"]

        self.assertEqual(item.state, ps.DONE)
        self.assertEqual(item.path, report)
        # Region, Sex (q100, also "Men / Women"), Party and EDU; Age and IMP are turned off.
        self.assertEqual(item.summary, f"{ps._when(report)}: 4 variables")

    def test_weighting_needs_a_look_when_data_changes_or_a_target_is_missed(self) -> None:
        data = _touch(self.root / "Data" / "NPA9993ts.csv", self.now - 900)
        self._weighting_run(self.now - 500, max_error=2.5,
                            warnings=("Blocks disagree on Sex: Women is 53.00% in Sex within Region; 52.87% in ...",))
        missed = self._status()["weighting"]
        self.assertEqual(missed.state, ps.ATTENTION)
        self.assertIn("a target missed by 2.5 pts", missed.summary)
        self.assertIn("blocks disagree on Sex (Edit Targets)", missed.summary)

        os.utime(data, (self.now, self.now))
        changed = self._status()["weighting"]
        self.assertEqual(changed.state, ps.ATTENTION)
        self.assertIn("NPA9993ts.csv changed after the last weighting", changed.summary)
        self.assertIn("re-run", changed.summary)

        # Open ends coded after the run: Weighting now reads NPA9993ts-OEcoded.csv, so run it again.
        os.utime(data, (self.now - 900, self.now - 900))
        _touch(self.root / "Data" / "NPA9993ts-OEcoded.csv", self.now)
        coded = self._status()["weighting"]
        self.assertEqual(coded.state, ps.ATTENTION)
        self.assertIn("NPA9993ts-OEcoded.csv changed after the last weighting", coded.summary)

    def test_stale_inputs_need_attention(self) -> None:
        final = "NPA9993 Track Final 10.19.26.docx"
        _touch(self.root / "Qst" / final, self.now - 500, "v2")
        _touch(self.root / "Job" / "Table Gen" / final, self.now - 900, "v1")
        _touch(self.root / "Job" / "Table Gen" / "NPA9993 Track Final 10.19.26TABLES.autogen.txt", self.now - 1000)
        _touch(self.root / "Job" / "NPA9993.job", self.now - 800)
        _touch(self.root / "Data" / "Merge" / "merge_runs" / "merge_1.json", self.now - 700)
        _touch(self.root / "Data" / "NPA9993ts.csv", self.now - 700)
        _touch(self.root / "Data" / "NPA9993.csv", self.now - 100)
        qc_dir = self.root / "Job" / "QC" / "20261021_000000"
        _touch(qc_dir / "prelim_qc_issues.csv", self.now - 300,
               "Issue ID,Severity,Status\nQC-001,Major,Human review\nQC-002,Minor,Human review\n")

        status = self._status()

        self.assertEqual(status["questionnaire"].state, ps.ATTENTION)
        self.assertEqual(status["table_gen"].state, ps.ATTENTION)
        self.assertIn("Questionnaire changed after tables", status["table_gen"].summary)
        self.assertEqual(status["merge"].state, ps.ATTENTION)
        self.assertIn("re-merge", status["merge"].summary)
        self.assertEqual(status["qc"].state, ps.ATTENTION)
        self.assertIn("0 critical, 1 major, 1 minor", status["qc"].summary)
        self.assertEqual(status["qc"].tool_key, "prelim_qc")

    def test_finished_steps_and_open_end_progress(self) -> None:
        final = "NPA9993 Track Final.docx"
        _touch(self.root / "Qst" / final, self.now - 2000, "same")
        _touch(self.root / "Job" / "Table Gen" / final, self.now - 2000, "same")
        _touch(self.root / "Job" / "Table Gen" / "NPA9993 Track FinalTABLES.autogen.txt", self.now - 1900)
        _touch(self.root / "Job" / "NPA9993.job", self.now - 1850, "[TABLES]\n")  # the other half of the step
        _touch(self.root / "Data" / "NPA9993.csv", self.now - 1800)
        _touch(self.root / "Data" / "NPA9993ts.csv", self.now - 1700)
        _touch(self.root / "Data" / "Partial" / "NPA9993 Day 1.docx", self.now - 1600)
        _touch(self.root / "Data" / "Partial" / "NPA9993 Day 3 SB1.docx", self.now - 1500)
        for name in ("NPA9993 Results.docx", "NPA9993 Tab.docx"):
            _touch(self.root / name, self.now - 1000)
        data = _touch(
            self.root / "Data" / "Partial" / "OEs" / "oe.csv", self.now - 1400,
            "Survnum,Timeseries,q16,c16_1,c16_2,c16_3\n1,1,Old,10,,\n1,2,New,98,,\n2,2,Other,98,,\n",
        )
        with oe.CodingSession(data.parent / "NPA9993.oe_session.sqlite") as session:
            session.import_data(data)
            question = session.questions()[0]
            latest = session.list_responses(question.id, timeseries=2)
            session.set_assignment(latest[0].id, ["500"])

        status = self._status()

        self.assertEqual(status["questionnaire"].state, ps.DONE)
        self.assertEqual(status["table_gen"].state, ps.DONE)
        self.assertEqual(status["wincross_job"].state, ps.DONE)
        self.assertIn("NPA9993.job saved", status["wincross_job"].summary)
        self.assertEqual(status["merge"].label, "Trend mapping")
        self.assertEqual(status["merge"].state, ps.DONE)
        self.assertEqual(status["open_ends"].state, ps.TODO)
        self.assertIn("wave 2: 1/2 responses coded", status["open_ends"].summary)
        self.assertIn("Day 3; NPA9993.csv", status["data"].summary)  # Day partials are part of the Data step
        self.assertNotIn("partials", status)
        self.assertEqual(status["deliverables"].state, ps.TODO)
        self.assertIn("missing Cover", status["deliverables"].summary)
        self.assertEqual(status["qc"].state, ps.TODO)


if __name__ == "__main__":
    unittest.main()
