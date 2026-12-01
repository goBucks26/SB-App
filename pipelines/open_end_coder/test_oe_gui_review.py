"""Tests for the Open-End Coder's Claude review steps (no model download, no Claude; data invented)."""

import csv
import json
import shutil
import sys
import unittest
import uuid
from pathlib import Path
from unittest import mock

THIS_DIR = Path(__file__).resolve().parent
if str(THIS_DIR) not in sys.path:
    sys.path.insert(0, str(THIS_DIR))

import oe_codelist_embed as embed_drafter  # noqa: E402
import oe_gui_review as gui_review  # noqa: E402
import oe_record_coder_core as oe  # noqa: E402
from test_oe_codelist_draft import fake_embed  # noqa: E402

TMP_ROOT = THIS_DIR / ".tmp_tests_gui_review"
TEXTS = (
    ["He is too old", "Too old to serve", "His age, he is old", "He is old and tired", "Old age"]
    + ["Gas prices", "Inflation and gas prices", "Cost of groceries and gas prices", "Gas prices are too high"]
    + ["Nothing", "Don't know", "Purple"]
)


class GuiReviewTests(unittest.TestCase):
    def setUp(self):
        self.folder = TMP_ROOT / uuid.uuid4().hex
        self.folder.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, self.folder, True)
        data = self.folder / "day1.csv"
        with data.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["survnum", "phone_1", "q6", "c6_1", "c6_2", "c6_3"])
            for k, text in enumerate(TEXTS, 1):
                writer.writerow([k, "5550000", text, "", "", ""])
        self.session_path = self.folder / "JOB.oe_session.sqlite"
        with oe.CodingSession(self.session_path) as session:
            session.import_data(data, key_column="survnum")

    def test_a_test_session_looks_in_the_test_and_live_table_gen_folders(self):
        project = self.folder / "NPA9999 Project"
        live = project / "Job" / "Table Gen"
        session_dir = project / "PlatformTest" / "Data" / "Partial" / "OEs"
        session_dir.mkdir(parents=True)
        live.mkdir(parents=True)
        session = session_dir / "NPA9999.oe_session.sqlite"
        data = project / "Data" / "NPA9999.csv"
        self.assertEqual(gui_review._questionnaire_folders(session, data), [session_dir, live])

        test_gen = project / "PlatformTest" / "Job" / "Table Gen"
        test_gen.mkdir(parents=True)
        self.assertEqual(gui_review._questionnaire_folders(session, data), [session_dir, test_gen, live])

    def test_whether_the_job_uses_96_comes_from_its_code_list(self):
        with oe.CodingSession(self.session_path) as session:
            question = session.questions()[0]
            self.assertFalse(gui_review.session_uses_96(session))  # no code list yet: not heard is 97
            session.upsert_code(question.id, "96", label="Climate change")  # 96 as a theme (Stelson tracks)
            self.assertFalse(gui_review.session_uses_96(session))
            session.upsert_code(question.id, "96", label="Have not heard enough / need more info")
            self.assertTrue(gui_review.session_uses_96(session))
            session.upsert_code(question.id, "96", label="Haven't heard anything")
            self.assertTrue(gui_review.session_uses_96(session))

    def test_no_code_list_drafts_from_scratch(self):
        with mock.patch.object(embed_drafter, "embed", fake_embed), \
                mock.patch("oe_codelist_eval.load_questions", return_value=[]):
            prepared = gui_review.prepare_review(self.session_path, folder=self.folder / "review")
        self.assertEqual(prepared.mode, "scratch")
        self.assertEqual(prepared.questions, {"q6": len(TEXTS)})
        self.assertEqual(prepared.prompt, f'/oe-review "{self.folder / "review"}"')
        job = json.loads((self.folder / "review" / "job.json").read_text(encoding="utf-8"))
        self.assertEqual((job["mode"], job["session"], job["unused_codes"]), ("scratch", str(self.session_path.resolve()), ["96"]))
        self.assertTrue((self.folder / "review" / "JOB Draft Code Lists.xlsx").exists())
        text = (self.folder / "review" / "q6 draft.md").read_text(encoding="utf-8")
        self.assertIn("Gas prices", text)
        self.assertNotIn("5550000", text)  # only verbatims leave the session

    def test_capitalised_question_names_draft_from_scratch(self):
        data = self.folder / "upper.csv"
        with data.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["survnum", "Q12", "C12_1", "C12_2", "C12_3"])
            for k, text in enumerate(TEXTS, 1):
                writer.writerow([k, text, "", "", ""])
        session_path = self.folder / "UPPER.oe_session.sqlite"
        with oe.CodingSession(session_path) as session:
            session.import_data(data, key_column="survnum")
            self.assertEqual([q.name for q in session.questions()], ["Q12"])
        with mock.patch.object(embed_drafter, "embed", fake_embed), \
                mock.patch("oe_codelist_eval.load_questions", return_value=[]):
            prepared = gui_review.prepare_review(session_path, folder=self.folder / "upper review")
        self.assertEqual(prepared.questions, {"q12": len(TEXTS)})
        self.assertIn("Gas prices", (self.folder / "upper review" / "q12 draft.md").read_text(encoding="utf-8"))

    def test_preliminary_list_continues_with_reused_codes(self):
        codelist = self.folder / "preliminary.csv"
        codelist.write_text("question_col,code,label,supercategory\nq6,1,Too old,Age\nq6,2,Gas prices,Costs\n", encoding="utf-8")
        with oe.CodingSession(self.session_path) as session:
            session.load_codelist(codelist)
        prepared = gui_review.prepare_review(self.session_path, uses_96=True, folder=self.folder / "review")
        self.assertEqual(prepared.mode, "continue")
        job = json.loads((self.folder / "review" / "job.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(job["questions"][0]["fixed"]), ["1", "2"])
        self.assertEqual(job["unused_codes"], [])
        self.assertIn("1 | AGE | 0 | Too old", (self.folder / "review" / "q6 draft.md").read_text(encoding="utf-8"))

    def test_individual_questions(self):
        data = self.folder / "two.csv"
        with data.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["survnum", "q6", "c6_1", "c6_2", "c6_3", "q7", "c7_1", "c7_2", "c7_3"])
            for k, text in enumerate(TEXTS, 1):
                writer.writerow([k, text, "", "", "", text, "", "", ""])
        session_path = self.folder / "TWO.oe_session.sqlite"
        codelist = self.folder / "preliminary.csv"
        codelist.write_text("question_col,code,label,supercategory\nq6,1,Too old,Age\n", encoding="utf-8")
        with oe.CodingSession(session_path) as session:
            session.import_data(data, key_column="survnum")
            session.load_codelist(codelist)
            self.assertEqual(gui_review.question_status(session), [("q6", True), ("q7", False)])

        with mock.patch.object(embed_drafter, "embed", fake_embed), \
                mock.patch("oe_codelist_eval.load_questions", return_value=[]):
            scratch = gui_review.prepare_review(session_path, questions=("Q7",), folder=self.folder / "q7 review")
        self.assertEqual((scratch.mode, scratch.questions), ("scratch", {"q7": len(TEXTS)}))
        self.assertFalse((self.folder / "q7 review" / "q6 draft.md").exists())

        cont = gui_review.prepare_review(session_path, questions=("q6",), folder=self.folder / "q6 review")
        self.assertEqual((cont.mode, list(cont.questions)), ("continue", ["q6"]))
        self.assertIn("q6", gui_review.review_folder(session_path, "continue", ["q6"]).name)

        with self.assertRaisesRegex(ValueError, "separately"):
            gui_review.prepare_review(session_path, questions=("q6", "q7"), folder=self.folder / "mixed")
        with self.assertRaisesRegex(ValueError, "Not in the session"):
            gui_review.prepare_review(session_path, questions=("q99",), folder=self.folder / "missing")

    def test_preliminary_list_with_repeated_labels_and_a_96_theme(self):
        import oe_llm_review as llm

        codelist = self.folder / "preliminary.csv"
        codelist.write_text("question_col,code,label,supercategory\nq6,1,Too old,\nq6,2,Gas prices,\nq6,3,Too old,\n"
                            "q6,96,Stance on taxing tips,\n", encoding="utf-8")
        with oe.CodingSession(self.session_path) as session:
            session.load_codelist(codelist)
        folder = self.folder / "review"
        gui_review.prepare_review(self.session_path, folder=folder)  # "Job uses 96" not ticked
        job = json.loads((folder / "job.json").read_text(encoding="utf-8"))
        self.assertEqual(job["unused_codes"], [])  # 96 is a theme on this list
        (folder / "q6 list.tsv").write_text("1\tToo old\t\n2\tGas prices\t\n3\tToo old\t\n96\tStance on taxing tips\t\n",
                                            encoding="utf-8")
        codes = ["1", "1", "1", "1", "1", "2", "2,96", "2", "2", "97", "99", "98"]
        (folder / "q6 recode.tsv").write_text("".join(f"{k}\t{c}\n" for k, c in enumerate(codes, 1)), encoding="utf-8")
        out, problems, _ = llm.build(folder, ("96",))
        self.assertEqual(problems, {"q6": []})  # the list's own repeated label and 96 theme are not problems
        report = gui_review.import_review(self.session_path, out)
        self.assertNotIn("does not use 96", report)
        with oe.CodingSession(self.session_path) as session:
            coded = {r.record_key: r.final_codes for r in session.list_responses(session.questions()[0].id)}
        self.assertEqual(coded["7"], ("2", "96"))
        # A label this review repeats is still a problem.
        (folder / "q6 list.tsv").write_text("1\tToo old\t\n2\tGas prices\t\n3\tToo old\t\n96\tStance on taxing tips\t\n"
                                            "4\tGas prices\t\n", encoding="utf-8")
        _out, problems, _ = llm.build(folder, ("96",))
        self.assertTrue(any("share the label 'gas prices'" in p for p in problems["q6"]))

    def test_claude_command_runs_the_skill_on_the_folder(self):
        prepared = gui_review.PreparedReview(self.folder, "scratch", f'/oe-review "{self.folder}"')
        (self.folder / "job.json").write_text(json.dumps({"session": str(self.session_path)}), encoding="utf-8")
        command = gui_review.claude_command("claude", prepared)
        self.assertEqual(command[:3], ["claude", "-p", prepared.prompt])
        self.assertIn("Bash(py -3:*)", command)
        self.assertIn(str(self.folder), command)
        # The click is the go-ahead: the run is told to build and import without asking.
        approval = command[command.index("--append-system-prompt") + 1]
        self.assertIn("including the build check and the import", approval)

    def test_a_run_that_coded_but_did_not_import_can_be_finished(self):
        codelist = self.folder / "preliminary.csv"  # an analyst's preliminary list, 96 a theme
        codelist.write_text("question_col,code,label,supercategory\nq6,1,Too old,\nq6,2,Gas prices,\nq6,3,Too old,\n"
                            "q6,96,Stance on taxing tips,\n", encoding="utf-8")
        with oe.CodingSession(self.session_path) as session:
            session.load_codelist(codelist)
        folder = self.folder / "review"
        gui_review.prepare_review(self.session_path, folder=folder)
        self.assertEqual(gui_review.review_state(folder), "incomplete")  # nothing coded yet
        (folder / "q6 list.tsv").write_text("1\tToo old\t\n2\tGas prices\t\n3\tToo old\t\n96\tStance on taxing tips\t\n",
                                            encoding="utf-8")
        codes = ["1", "1", "1", "1", "1", "2", "2,96", "2", "2", "97", "99", "98"]
        (folder / "q6 recode.tsv").write_text("".join(f"{k}\t{c}\n" for k, c in enumerate(codes, 1)), encoding="utf-8")
        self.assertEqual(gui_review.review_state(folder), "coded")  # coded, never imported

        report = gui_review.finish_review(folder)
        self.assertIn("Applied", report)
        self.assertEqual(gui_review.review_state(folder), "imported")
        with oe.CodingSession(self.session_path) as session:
            coded = {r.record_key: r.final_codes for r in session.list_responses(session.questions()[0].id)}
        self.assertEqual(coded["7"], ("2", "96"))

        # A build with problems imports nothing and says why (a label this review repeats).
        (folder / "q6 list.tsv").write_text("1\tToo old\t\n2\tGas prices\t\n3\tToo old\t\n96\tStance on taxing tips\t\n"
                                            "4\tGas prices\t\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "nothing was imported"):
            gui_review.finish_review(folder)

    def _job_with_lead_in(self):
        """A job folder with a Table Gen questionnaire where q5 (approve/disapprove) leads into q6."""
        project = self.folder / "NPA0001 Job"
        table_gen = project / "Job" / "Table Gen"
        table_gen.mkdir(parents=True)
        elements = [
            {"type": "question", "qnum": "5", "qid": "5", "text": "Do you approve or disapprove of Smith?",
             "question_type": "approve_disapprove_4pt", "instructions": [],
             "response_options": [{"value": str(v), "text": t} for v, t in enumerate(
                 ("Strongly approve", "Somewhat approve", "Somewhat disapprove", "Strongly disapprove"), 1)]},
            {"type": "question", "qnum": "6", "qid": "6", "text": "Why do you say that?", "question_type": "unknown",
             "instructions": [], "response_options": []},
        ]
        (table_gen / "NPA0001 JSON.json").write_text(json.dumps({"elements": elements}), encoding="utf-8")
        oes = project / "Data" / "Partial" / "OEs"
        oes.mkdir(parents=True)
        data = oes / "lead.csv"
        with data.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["survnum", "q5", "q6", "c6_1", "c6_2", "c6_3"])
            for k, text in enumerate(TEXTS, 1):
                writer.writerow([k, 1 if k % 2 else 4, text, "", "", ""])
        session_path = oes / "LEAD.oe_session.sqlite"
        # The saved project folder is another job's (as when the launcher last had that job open).
        with oe.CodingSession(session_path, survey_id="NPA0001", project_root=self.folder / "Other Job") as session:
            session.import_data(data, key_column="survnum")
        return session_path

    def test_session_drafts_use_the_questionnaire_and_lead_in(self):
        session_path = self._job_with_lead_in()
        with oe.CodingSession(session_path) as session:
            specs, extra, notes = gui_review.session_question_specs(session, session_path)
        self.assertEqual(specs[0]["column"], "q6")
        self.assertEqual(specs[0]["text"], "Why do you say that?")
        self.assertEqual(specs[0]["lead"]["column"], "q5")
        self.assertEqual(notes, [])

        import oe_draft_codelist as runner

        seen = {}
        real_draft = runner.draft_question

        def drafted(rows, question, *args):
            seen["rows"], seen["question"] = rows, question
            return real_draft(rows, question, *args)

        with mock.patch.object(embed_drafter, "embed", fake_embed), \
                mock.patch("oe_codelist_eval.load_questions", return_value=[]), \
                mock.patch.object(runner, "draft_question", drafted):
            prepared = gui_review.prepare_review(session_path, folder=self.folder / "lead review")
        self.assertEqual(prepared.mode, "scratch")
        self.assertEqual(seen["question"]["lead"]["column"], "q5")
        self.assertEqual({row["q5"] for row in seen["rows"]}, {"1", "4"})  # each respondent's lead-in answer
        spec = json.loads((self.folder / "lead review" / "oe_draft_spec.json").read_text(encoding="utf-8"))
        self.assertEqual(spec["questions"][0]["lead"]["column"], "q5")

    def test_session_without_questionnaire_says_so(self):
        with oe.CodingSession(self.session_path) as session:
            specs, _extra, notes = gui_review.session_question_specs(session, self.session_path)
        self.assertEqual(specs, [{"column": "q6", "text": ""}])
        self.assertIn("No Table Gen questionnaire", notes[0])

    def test_continue_review_shows_lead_in_answers(self):
        session_path = self._job_with_lead_in()
        codelist = self.folder / "preliminary.csv"
        codelist.write_text("question_col,code,label,supercategory\nq6,1,Too old,Age\n", encoding="utf-8")
        with oe.CodingSession(session_path) as session:
            session.load_codelist(codelist)
        prepared = gui_review.prepare_review(session_path, uses_96=True, folder=self.folder / "lead continue")
        self.assertEqual(prepared.mode, "continue")
        job = json.loads((self.folder / "lead continue" / "job.json").read_text(encoding="utf-8"))
        leads = {r.get("lead") for r in job["questions"][0]["responses"]}
        self.assertEqual(leads, {"Strongly approve", "Strongly disapprove"})

    def test_session_needs_data_first(self):
        empty = self.folder / "EMPTY.oe_session.sqlite"
        with self.assertRaises(ValueError):
            gui_review.prepare_review(empty)


if __name__ == "__main__":
    unittest.main()
