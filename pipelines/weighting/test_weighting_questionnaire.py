from __future__ import annotations

import json
import shutil
import sys
import unittest
import uuid
from pathlib import Path

import pandas as pd

THIS_DIR = Path(__file__).resolve().parent
if str(THIS_DIR) not in sys.path:
    sys.path.insert(0, str(THIS_DIR))

import weighting_core as wc  # noqa: E402
import weighting_questionnaire as wq  # noqa: E402
from weighting_core import TargetBlock, draft_config, extend_config  # noqa: E402


def _question(qnum, kind, text, options):
    return {"type": "question", "qnum": qnum, "question_type": kind, "text": text,
            "response_options": [{"value": str(i), "text": t} for i, t in enumerate(options, start=1)]}


QUESTIONNAIRE = {"elements": [
    _question("8", "rating", "Rate the candidate", ["Good", "Bad"]),
    _question("100", "gender_binary", "SEX", ["Male", "Female"]),
    _question("101", "demographics_age", "What is your age?",
              ["18-29", "30-34", "35-39", "40-44", "45-49", "50-54", "55-59", "60-64", "65-69", "70+", "(Refused)"]),
    _question("102", "demographics_education", "What is the last grade you completed in school?",
              ["Some grade school (1-8)", "Graduated high school", "Bachelors degree", "Graduate school",
               "(Don't know/Refused)"]),
    _question("107", "demographics_race_ethnicity", "Race?", ["White", "Black or African American", "Hispanic"]),
    _question("108", "importance_4pt", "How important is politics to your personal identity?",
              ["Very important", "Somewhat important", "Not that important", "Not important at all", "(Don't know)"]),
    _question("109", "past_vote_recall", "In the 2024 race for President, did you vote for Donald Trump ...",
              ["Trump", "Harris", "(Other, specify: ______)", "(I did not vote in 2024)", "(Refused)"]),
]}


def _block(title, cell_range, rows, cols):
    return TargetBlock(title, cell_range, list(rows), list(cols), [[0.1] * len(cols) for _ in rows])


SEX_BY_AGE = _block("Sex within Age", "H23:I27", ["18-44", "45-59", "60-69", "70+", "Refused"], ["Men", "Women"])
SEX_BY_RACE = _block("Sex within Race", "G44:H47", ["White", "Black", "Hispanic", "Other"], ["Men", "Women"])
RACE_BY_SEX = _block("Sex within Race", "W44:Z45", ["Men", "Women"], ["White", "Black", "Hispanic", "Other"])
VOTE_BY_REGION = _block("2024 Pres within Region", "L58:M62", ["Trump", "Harris", "Other", "Didn't Vote", "Refused"],
                        ["Region 1", "Region 2"])


class QuestionnaireWeightingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = THIS_DIR.parent.parent / ".tmp_tests" / "weighting_questionnaire" / uuid.uuid4().hex / "NPA9990"
        self.addCleanup(lambda: shutil.rmtree(self.root.parent, ignore_errors=True))
        extra = self.root / "Job" / "Table Gen"
        extra.mkdir(parents=True)
        (self.root / "Data").mkdir()
        self.json_path = extra / "NPA9990 FinalJSON.json"
        self.json_path.write_text(json.dumps(QUESTIONNAIRE), encoding="utf-8")
        self.questions = wq.load_questions(self.json_path)
        self.df = pd.DataFrame({
            "q100": [1, 2, 1, 2], "q101": [1, 5, 10, 11], "q107": [1, 2, 3, 1], "q109": [1, 2, 4, 5],
            "race": ["W", "B", "H", "O"], "regioncode": [1, 2, 1, 2],
        })

    def test_finds_the_job_questionnaire_from_the_data_file(self) -> None:
        self.assertEqual(wq.find_questionnaire(self.root / "Data" / "NPA9990ts.csv"), self.json_path)
        self.assertEqual([q.number for q in self.questions], [8, 100, 101, 102, 107, 108, 109])

    def test_q100_series_gives_column_and_codes(self) -> None:
        config = draft_config([SEX_BY_AGE, VOTE_BY_REGION], self.df, self.questions)
        sex, age, vote = config.variables["Sex"], config.variables["Age"], config.variables["2024 Pres"]
        self.assertEqual((sex.column, sex.labels), ("q100", {"Men": "1", "Women": "2"}))
        self.assertEqual(age.column, "q101")
        self.assertEqual(age.labels, {"18-44": "1-4", "45-59": "5-7", "60-69": "8-9", "70+": "10", "Refused": "11"})
        self.assertEqual(vote.column, "q109")
        self.assertEqual(vote.labels, {"Trump": "1", "Harris": "2", "Other": "3", "Didn't Vote": "4", "Refused": "5"})

    def test_any_age_banding_maps_onto_the_age_question(self) -> None:
        age = next(q for q in self.questions if q.number == 101)
        self.assertEqual(
            wq.codes_for(["18-34", "35-49", "50-64", "65+", "Ref"], age, wq.AGE),
            {"18-34": "1-2", "35-49": "3-5", "50-64": "6-8", "65+": "9-10", "Ref": "11"},
        )
        self.assertEqual(
            wq.codes_for(["Under 35", "35 to 54", "55 and older", "DK/Ref"], age, wq.AGE),
            {"Under 35": "1-2", "35 to 54": "3-6", "55 and older": "7-10", "DK/Ref": "11"},
        )
        self.assertEqual(wq.codes_for(["44 and under", "45+"], age, wq.AGE), {"44 and under": "1-4", "45+": "5-10"})
        self.assertEqual(wq.axis_concept("", ["Under 35", "35-54", "55+"]), wq.AGE)

    def test_race_is_never_read_from_the_q100_series(self) -> None:
        config = draft_config([SEX_BY_RACE], self.df, self.questions)
        self.assertEqual(config.variables["Race"].column, "race")

    def test_importance_and_education_codes_from_answer_options(self) -> None:
        importance = next(q for q in self.questions if q.number == 108)
        self.assertEqual(wq.codes_for(["Very important", "Somewhat important", "Not that important"], importance),
                         {"Very important": "1", "Somewhat important": "2", "Not that important": "3"})
        education = next(q for q in self.questions if q.number == 102)
        self.assertEqual(wq.codes_for(["Graduate school", "Refused"], education),
                         {"Graduate school": "4", "Refused": "5"})

    def test_blocks_added_later_reuse_the_one_sex_and_race_variable(self) -> None:
        config = draft_config([SEX_BY_AGE, SEX_BY_RACE], self.df, self.questions)
        extend_config(config, [SEX_BY_AGE, SEX_BY_RACE, RACE_BY_SEX, VOTE_BY_REGION], self.df, self.questions)
        self.assertEqual(sorted(config.variables), ["2024 Pres", "Age", "Race", "Region", "Sex"])
        added = config.blocks[-2]
        self.assertEqual((added.block_key, added.row_variable, added.col_variable),
                         (RACE_BY_SEX.key, "Sex", "Race"))
        self.assertEqual(config.variables["2024 Pres"].column, "q109")

    def test_biden_and_harris_stand_for_each_other_harris_first(self) -> None:
        vote = next(q for q in self.questions if q.number == 109)
        labels = ["Trump", "Biden", "Other", "Didn't Vote", "Refused"]
        self.assertEqual(wq.codes_for(labels, vote, wq.VOTE),
                         {"Trump": "1", "Biden": "2", "Other": "3", "Didn't Vote": "4", "Refused": "5"})
        both = wq.Question(109, "past_vote_recall", "President", (("1", "Trump"), ("2", "Biden"), ("3", "Harris")))
        self.assertEqual(wq.codes_for(["Trump", "Biden"], both, wq.VOTE), {"Trump": "1", "Biden": "3"})
        old = wq.Question(109, "past_vote_recall", "President", (("1", "Trump"), ("2", "Biden")))
        self.assertEqual(wq.codes_for(["Trump", "Harris"], old, wq.VOTE), {"Trump": "1", "Harris": "2"})
        config = draft_config([_block("2020 Pres within Region", "L58:M62", labels, ["Region 1", "Region 2"])],
                              self.df, self.questions)
        vote_variable = next(v for v in config.variables.values() if "Biden" in v.labels)
        self.assertEqual((vote_variable.column, vote_variable.labels["Biden"]), ("q109", "2"))

    def test_race_other_takes_every_code_outside_white_black_hispanic_asian(self) -> None:
        race = pd.Series(["W", "Caucasian", "B", "African-American", "H", "A", "Asian", "N", "U", "O", ""])
        self.assertEqual(
            wc.race_codes(["White", "Black", "Hispanic", "AAPI", "Other", "Refused"], race),
            {"White": "Caucasian,W", "Black": "African-American,B", "Hispanic": "H", "AAPI": "A,Asian",
             "Other": "*", "Refused": "U,blank"})
        # Main races without a label of their own go to Other with N, O and U.
        self.assertEqual(wc.race_codes(["White", "Hispanic", "Other"], race),
                         {"White": "Caucasian,W", "Hispanic": "H", "Other": "*"})
        self.assertEqual(wc.race_codes(["Black", "White", "Hispanic", "Asian", "Other/Refused"], race)["Other/Refused"],
                         "*")
        self.assertEqual(wc.race_codes(["White", "Black", "Hispanic", "Asian", "Uncoded"], race)["Uncoded"], "*")
        self.assertEqual(wc.race_codes(["White", "Black", "Hispanic", "AAPI/Oth"], race)["AAPI/Oth"], "A,Asian,*")
        self.assertEqual(wc.race_codes(["White", "Black", "Hispanic", "A,N,O", "U"], race),
                         {"White": "Caucasian,W", "Black": "African-American,B", "Hispanic": "H",
                          "A,N,O": "A,Asian,N,O", "U": "U"})
        self.assertEqual(wc.race_codes(["White/U/O", "Black", "Asian", "Hisp"], race)["White/U/O"], "Caucasian,W,U,O")
        self.assertFalse(wc.is_letter_race_column(pd.Series(["D", "R", "A", "I"])))
        variable = wc.Variable("Race", "race", wc.race_codes(["White", "Hispanic", "Other", "Refused"], race))
        self.assertEqual(wc.assign_labels(race, variable).tolist(),
                         ["White", "White", "Other", "Other", "Hispanic", "Other", "Other", "Other", "Refused",
                          "Other", "Refused"])

    def test_race_column_is_found_when_the_sheet_lacks_a_main_race(self) -> None:
        df = self.df.assign(race=["W", "H", "N", "B"], racegrp=[1, 2, 3, 1])
        block = _block("Sex within Race", "G44:H48", ["White", "Hispanic", "Other", "Row 52"], ["Men", "Women"])
        race = draft_config([block], df, self.questions).variables["Race"]
        self.assertEqual((race.column, race.labels["Other"]), ("race", "*"))

    def test_gop_maps_to_republican(self) -> None:
        self.assertEqual(wc.suggest_labels(["Dem", "Ind", "GOP"], pd.Series(["D", "R", "I", ""]), positional=False),
                         {"Dem": "D", "Ind": "I", "GOP": "R"})
        self.assertEqual(
            wc.suggest_labels(["Dem", "GOP"], pd.Series(["Democrat", "Republican", "No Party"]), positional=False),
            {"Dem": "Democrat", "GOP": "Republican"})

    def test_party_ind_takes_everyone_else_and_the_full_party_column_wins(self) -> None:
        party = pd.Series(["Democrat", "Republican", "Independent", "No Party", "Libertarian", "Democrat"])
        self.assertEqual(wc.party_codes(["Dem", "Ind", "GOP"], party),
                         {"Dem": "Democrat", "Ind": "Independent,*", "GOP": "Republican"})
        self.assertEqual(wc.party_codes(["Democrats", "Republicans", "Other"], party),
                         {"Democrats": "Democrat", "Republicans": "Republican", "Other": "*"})
        df = self.df.assign(vf_p2026_party=["", "D", "", "R"], party=["Democrat", "Republican", "Unaffiliated", "Democrat"])
        block = _block("Sex within Party", "G6:H8", ["Dem", "Ind", "GOP"], ["Men", "Women"])
        variable = draft_config([block], df, self.questions).variables["Party"]
        self.assertEqual((variable.column, variable.labels),
                         ("party", {"Dem": "Democrat", "Ind": "*", "GOP": "Republican"}))

    def test_columns_are_judged_on_the_current_wave(self) -> None:
        df = self.df.assign(TIMESERIES=[1, 1, 2, 2], old_tsmr_race=["W", "H", "W", ""], race=["", "", "W", "H"],
                            vf_p2020_party=["D", "R", "D", ""], party=["", "", "Democrat", "Republican"])
        blocks = [_block("Sex within Race", "G44:H46", ["White", "Hispanic", "Other"], ["Men", "Women"]),
                  _block("Sex within Party", "G6:H8", ["Dem", "Ind", "GOP"], ["Men", "Women"])]
        config = draft_config(blocks, df, self.questions)
        self.assertEqual((config.variables["Race"].column, config.variables["Party"].column), ("race", "party"))
        self.assertEqual(wc.current_wave(df).tolist(), [False, False, True, True])
        # Equally good columns: the one named exactly for the variable wins.
        tie = self.df.assign(codedracename=["White", "Black", "Hispanic", "Other"]).iloc[:, ::-1]
        race = draft_config([blocks[0]], tie, self.questions).variables["Race"]
        self.assertEqual(race.column, "race")

    def test_concepts_from_labels_and_names(self) -> None:
        self.assertEqual(wq.axis_concept("", ["Men", "Women"]), wq.SEX)
        self.assertEqual(wq.axis_concept("", ["18-44", "45+", "Refused"]), wq.AGE)
        self.assertEqual(wq.axis_concept("", ["White", "Black", "Other"]), wq.RACE)
        self.assertEqual(wq.axis_concept("EDU", ["1", "7", "9"]), wq.EDUCATION)
        self.assertIsNone(wq.axis_concept("", ["Split A", "Split B"]))
        self.assertEqual(wq.compress_codes(["1", "2", "3", "4", "7", "9", "10"]), "1-4,7,9-10")


if __name__ == "__main__":
    unittest.main()
