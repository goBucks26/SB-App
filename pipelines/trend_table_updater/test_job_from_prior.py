from __future__ import annotations

import json
import shutil
import unittest
import uuid
from pathlib import Path

from job_from_prior import (
    JobMapping,
    build_job,
    extend_line_waves,
    extend_series_list,
    rename_expression,
    rename_label,
    table_gen_tables,
)

PRIOR = """[VERSION]
 25.0
[PREFERENCES]
 170,160,25
[SIGFOOTER]
 footer line
[GLOSSARY]
 DECLARE VOTESPLIT:1,X:1,Y:1,FILEPTY:1,AVAIL:1=0
 IF Q7 (1-2) ASSIGN VOTESPLIT = (1)
 IF Q8 (1) ASSIGN X = (2)
 IF Q19 (1) ASSIGN Y = (1)
 if c13_1(98) and {not c13_2( )} assign c13_1 = ( )
 IF party (D) ASSIGN FILEPTY = (1)
 IF Q7 (5) AND Q8 (1) ASSIGN AVAIL = (1)
[TABLES]
TQ1^9001
 OV,OI,O%
 Q1. Party Registration
 TOTAL ANSWERING^TN^1
 Democrat^Q1(1)^NS
 Republican^(2)^NS
TQ3^9003
 OV,OI,O%
 Q3. Right Direction/Wrong Track
 TOTAL ANSWERING^TN^1
 Right direction^Q3(1)^NS
 Wrong track^(2)^NS
TQ4^9004
 OV,OI,O%
 Q4. How do you feel
 TOTAL ANSWERING^TN^1
 Enthusiastic^Q4(1)^NS
TQ3/4^9005
 OV,OI,O%
 Q3/Q4. Summary Table - Direction
 TOTAL ANSWERING^TN^1
 Right/Positive^Q3(1) AND Q4(1,2)^NS
TQ7^9011
 OV,OI,O%
 Q7. Vote for Congress
 TOTAL ANSWERING^TN^1
 Stelson^Q7(1-2)^NS
TQ8^9012
 OV,OI,O%
 Q8. Vote Certainty
 TOTAL ANSWERING^TN^1
 Certain^Q8(1) AND Q7(1-4)^NS
TAVAIL^9941
 OV,OI,O%
 Q9/10. Summary Table - Available Voters
 TOTAL ANSWERING^TN^1
 Available^AVAIL(1)^NS
TQ19^9025
 OV,OI,O%
 Q19. Vote for Congress II
 TOTAL ANSWERING^TN^1
 Stelson^Q19(1-2)^NS
TXXX^9950
 OV,OI,O%
 XXXXXXXXXX
 TOTAL ANSWERING^TN^1
TTREND^5073
 OV,OI2,O%
 Trend Table - Vote for U.S. Congress
 TOTAL ANSWERING^TN^1
 MAY 2024^TIMESERIES (1)^NS,DV
 Stelson^TIMESERIES (1) AND Q7 (1-2)^1,NS
[BANNERS]
*Vote
 SW:1,5
 ST:^  ,0
 Q7(1-2)^W70
 timeseries(11)^W70
[SIDEBYSIDE]
[TITLE]
 ~PN||
""".replace("\n", "\r\n")

TABLE_GEN = """```
[TABLES]
TQ1^9001
 OV,OI,O%,BR
 Q1. How are you registered?
 TOTAL ANSWERING^TN^1
 Democrat^Q1(1)^NS
TQ2^9002
 OV,OI,O%,BR
 Q2. Likelihood to Vote
 TOTAL ANSWERING^TN^1
 Definitely^Q2(1)^NS
TQ3^9003
 OV,OI,O%,BR
 Q3. Motivation to Vote
 TOTAL ANSWERING^TN^1
 Extremely motivated^Q3 (10)^NS
TQ4^9004
 OV,OI,O%,BR
 Q4. Right Direction/Wrong Track - UNITED STATES
 TOTAL ANSWERING^TN^1
 Right direction^Q4(1)^NS
TQ5^9005
 OV,OI,O%,BR
 Q5. How do you feel
 TOTAL ANSWERING^TN^1
 Enthusiastic^Q5(1)^NS
TQ4/5^9006
 OV,OI,O%,BR
 Q4/Q5. Summary Table - Direction of the Country
 TOTAL ANSWERING^TN^1
 Right/Positive^Q4(1) AND Q5(1,2)^NS
TQ8^9010
 OV,OI,O%,BR
 Q8. Vote for Congress
 TOTAL ANSWERING^TN^1
 Stelson^Q8(1-2)^NS
TQ9^9011
 OV,OI,O%,BR
 Q9. Vote Certainty
 TOTAL ANSWERING^TN^1
 Certain^Q9(1) AND Q8(1-4)^NS
```
"""


def mapping() -> JobMapping:
    return JobMapping(
        renames={"q1": "q1", "q3": "q4", "q4": "q5", "q7": "q8", "q8": "q9", "c13_1": "c14_1",
                 "c13_2": "c14_2", "party": "party"},
        carried=frozenset(),
        earlier_columns=frozenset({"q1", "q3", "q4", "q7", "q8", "q19", "c13_1", "c13_2", "party"}),
        earlier_code="3880",
    )


def section(text: str, name: str) -> str:
    start = text.index(f"[{name}]")
    following = text.find("\r\n[", start + 1)
    return text[start: following if following != -1 else len(text)]


class JobFromPriorTests(unittest.TestCase):
    def test_renames_happen_at_once_and_never_inside_parentheses(self) -> None:
        renames = {"q7": "q8", "q8": "q9", "party": "file_party", "d": "x"}
        self.assertEqual(rename_expression(" IF Q7 (1-2) AND Q8 (1) AND party(D,R)", renames),
                         " IF Q8 (1-2) AND Q9 (1) AND file_party(D,R)")
        self.assertEqual(rename_label("Q3/Q4", {"q3": "q4", "q4": "q5"}), "Q4/Q5")
        self.assertEqual(rename_label("Q9/10", {"q9": "q10", "q10": "q11"}), "Q10/11")

    def test_timeseries_lists_ending_at_the_prior_wave_reach_this_wave(self) -> None:
        self.assertEqual(extend_series_list("8-11", 11, 12), "8-12")
        self.assertEqual(extend_series_list("2-4,8-11", 11, 12), "2-4,8-12")
        self.assertEqual(extend_series_list("8,9,10,11", 11, 12), "8,9,10,11,12")
        self.assertEqual(extend_series_list("8, 9, 10, 11", 11, 12), "8, 9, 10, 11, 12")
        self.assertEqual(extend_series_list("8-11", 11, 13), "8-11,13")  # a skipped wave stays out
        self.assertIsNone(extend_series_list("11", 11, 12))  # one wave: wave-specific (its weight)
        self.assertIsNone(extend_series_list("2-4", 11, 12))
        self.assertIsNone(extend_series_list("8-10", 11, 12))
        self.assertEqual(extend_line_waves(" IF TIMESERIES (8-11) AND Q8 (5) ASSIGN A = (2)", 11, 12),
                         " IF TIMESERIES (8-12) AND Q8 (5) ASSIGN A = (2)")
        self.assertEqual(extend_line_waves(" if timeseries(11) assign WEIGHT = 3880_WEIGHT", 11, 12),
                         " if timeseries(11) assign WEIGHT = 3880_WEIGHT")

    def test_build_extends_glossary_waves_unless_a_column_was_not_asked(self) -> None:
        prior = PRIOR.replace(
            " IF Q7 (5) AND Q8 (1) ASSIGN AVAIL = (1)\r\n",
            " IF TIMESERIES (8-11) AND Q7 (5) AND Q8 (1) ASSIGN AVAIL = (1)\r\n"
            " if timeseries(10,11) assign Y = Q19\r\n"
            " if timeseries(11) assign X = (1)\r\n",
        )
        result = build_job(prior, TABLE_GEN, mapping(), waves=(11, 12))
        glossary = section(result.text, "GLOSSARY")
        self.assertIn(" IF TIMESERIES (8-12) AND Q8 (5) AND Q9 (1) ASSIGN AVAIL = (1)\r\n", glossary)
        self.assertIn(" if timeseries(10,11) assign Y = Q19\r\n", glossary)  # Q19 not asked this wave
        self.assertIn(" if timeseries(11) assign X = (1)", glossary)
        self.assertEqual(result.extended, ["IF TIMESERIES (8-12) AND Q8 (5) AND Q9 (1) ASSIGN AVAIL = (1)"])
        self.assertEqual(len(result.not_extended), 1)
        self.assertIn("(Q19)", result.not_extended[0])
        self.assertIn("Glossary TIMESERIES lists extended to this wave (1)", result.report())
        without = build_job(prior, TABLE_GEN, mapping())
        self.assertIn(" IF TIMESERIES (8-11) AND Q8 (5)", section(without.text, "GLOSSARY"))

    def test_build_gives_this_wave_a_weight_of_one_after_the_declarations(self) -> None:
        prior = PRIOR.replace(
            " DECLARE VOTESPLIT:1,X:1,Y:1,FILEPTY:1,AVAIL:1=0\r\n",
            " DECLARE VOTESPLIT:1,X:1,Y:1,FILEPTY:1,AVAIL:1=0\r\n DECLARE WEIGHT:12\r\n \r\n"
            " if timeseries(11) assign WEIGHT = (1)\r\n if timeseries(11) assign WEIGHT = 3880_WEIGHT\r\n",
        )
        result = build_job(prior, TABLE_GEN, mapping(), waves=(11, 12))
        glossary = section(result.text, "GLOSSARY")
        self.assertIn(" DECLARE WEIGHT:12\r\n \r\n if timeseries(12) assign WEIGHT = (1)\r\n \r\n"
                      " if timeseries(11) assign WEIGHT = (1)\r\n if timeseries(11) assign WEIGHT = 3880_WEIGHT\r\n",
                      glossary)
        self.assertEqual(result.weight_line, "if timeseries(12) assign WEIGHT = (1)")
        self.assertIn("if timeseries(12) assign WEIGHT = (1)", result.report())

        again = build_job(result.text, TABLE_GEN, mapping(), waves=(11, 12))  # already there: not added twice
        self.assertEqual(section(again.text, "GLOSSARY").count("timeseries(12) assign WEIGHT"), 1)
        self.assertEqual(again.weight_line, "")
        self.assertNotIn("assign WEIGHT", section(build_job(prior, TABLE_GEN, mapping()).text, "GLOSSARY")
                         .replace("timeseries(11) assign WEIGHT", ""))  # no waves given: nothing added

    def test_table_gen_file_fences_and_section_are_dropped(self) -> None:
        tables = table_gen_tables(TABLE_GEN)
        self.assertEqual([t.name for t in tables], ["TQ1", "TQ2", "TQ3", "TQ4", "TQ5", "TQ4/5", "TQ8", "TQ9"])
        self.assertNotIn("```", tables[-1].text)

    def test_builds_this_waves_job_from_the_prior_job(self) -> None:
        result = build_job(PRIOR, TABLE_GEN, mapping())
        text = result.text
        for name in ("VERSION", "PREFERENCES", "SIGFOOTER", "TITLE"):
            self.assertEqual(section(text, name), section(PRIOR, name))
        self.assertNotIn("\n", text.replace("\r\n", ""))  # the prior job's CRLF throughout

        glossary = section(text, "GLOSSARY")
        self.assertIn(" IF Q8 (1-2) ASSIGN VOTESPLIT = (1)", glossary)
        self.assertIn(" IF Q9 (1) ASSIGN X = (2)", glossary)  # Q7 -> Q8 and Q8 -> Q9 at once
        self.assertIn(" IF Q19 (1) ASSIGN Y = (1)", glossary)  # unmapped: as it was
        self.assertIn(" if c14_1(98) and {not c14_2( )} assign c14_1 = ( )", glossary)
        self.assertIn(" IF party (D) ASSIGN FILEPTY = (1)", glossary)
        self.assertEqual(len(result.unmapped_lines), 1)
        self.assertIn("Q19", result.unmapped_lines[0])

        banners = section(text, "BANNERS")
        self.assertIn(" Q8(1-2)^W70", banners)
        self.assertIn(" ST:^  ,0", banners)

        tables = section(text, "TABLES")
        ids = [line for line in tables.split("\r\n") if line.startswith("T") and "^" in line]
        self.assertEqual(ids, [
            "TQ1^9001", "TQ2^9002", "TQ3^9006", "TQ4^9003", "TQ5^9004", "TQ4/5^9005", "TQ8^9011", "TQ9^9012",
            "TAVAIL^9941", "TXXX^9950", "TTREND^5073",
        ])
        # Prior formatting kept, with the title's question number and the variables swapped.
        self.assertIn("TQ4^9003\r\n OV,OI,O%\r\n Q4. Right Direction/Wrong Track\r\n TOTAL ANSWERING^TN^1\r\n"
                      " Right direction^Q4(1)^NS\r\n", tables)
        self.assertIn(" Q4/Q5. Summary Table - Direction\r\n TOTAL ANSWERING^TN^1\r\n Right/Positive^Q4(1) AND Q5(1,2)^NS",
                      tables)
        self.assertIn(" Certain^Q9(1) AND Q8(1-4)^NS", tables)
        # A new question comes from Table Gen, at the next unused number.
        self.assertIn("TQ3^9006\r\n OV,OI,O%,BR\r\n Q3. Motivation to Vote", tables)
        self.assertIn("TQ3^9006 Q3. Motivation to Vote (Table Gen's 9003 was taken)", result.new)
        # Trend tables keep their title and name; their variables follow the merge.
        self.assertIn(" Stelson^TIMESERIES (1) AND Q8 (1-2)^1,NS", tables)
        self.assertNotIn("Q19", tables)
        self.assertEqual(len(result.dropped), 1)
        self.assertIn("TQ19^9025", result.dropped[0])
        self.assertEqual(len(result.matched), 6)
        self.assertEqual(len(result.kept), 3)
        self.assertIn("Prior tables dropped (1)", result.report())

    def test_a_table_gen_file_from_another_job_is_flagged(self) -> None:
        other = table_gen_tables(TABLE_GEN)[0].text.replace("TQ1^", "TZ7^").replace("Q1.", "Z7.").replace("Q1(", "ZZ9(")
        result = build_job(PRIOR, "[TABLES]\n" + other, mapping())
        self.assertEqual(result.matched, [])
        self.assertIn("None of the prior job's tables matched", result.warning)
        self.assertTrue(result.report().startswith("WARNING:"))
        self.assertEqual(build_job(PRIOR, TABLE_GEN, mapping()).warning, "")
        self.assertNotIn("WARNING", build_job(PRIOR, TABLE_GEN, mapping()).report())

    def test_a_soft_line_break_in_a_table_gen_title_stays_on_one_line(self) -> None:
        soft = TABLE_GEN.replace("Q2. Likelihood to Vote", "Q2. Likelihood\u2028to Vote")
        tables = section(build_job(PRIOR, soft, mapping()).text, "TABLES")
        self.assertIn("TQ2^9002\r\n OV,OI,O%,BR\r\n Q2. Likelihood to Vote\r\n", tables)
        self.assertNotIn("\u2028", tables)

    def test_mapping_reads_a_merge_record(self) -> None:
        folder = Path(__file__).resolve().parent / ".tmp_tests" / f"case_{uuid.uuid4().hex}"
        folder.mkdir(parents=True)
        self.addCleanup(lambda: shutil.rmtree(folder, ignore_errors=True))
        earlier = folder / "NPA3880tsSB.csv"
        earlier.write_text("survnum,q3,q19,q22,3787_q18a\n1,1,2,3,4\n", encoding="utf-8")
        record = folder / "merge_1.json"
        record.write_text(json.dumps({"secondary_code": "3880", "secondary_path": str(earlier), "column_mappings": [
            {"primary_col": "q4", "secondary_col": "q3", "method": "manual"},
            {"primary_col": "3787_q18a", "secondary_col": "3787_q18a", "method": "timeseries_extra"},
            # Carried over under a new name, as this wave has its own q19.
            {"primary_col": "3880_q19", "secondary_col": "q19", "method": "timeseries_extra"},
            # An old merge renamed the earlier wave's TIMESERIES: every wave reads the merged TIMESERIES.
            {"primary_col": "secondary_TIMESERIES", "secondary_col": "TIMESERIES", "method": "timeseries_extra"},
        ]}), encoding="utf-8")
        read = JobMapping.read(record)
        self.assertEqual(read.renames, {"q3": "q4", "3787_q18a": "3787_q18a", "q19": "3880_q19"})
        self.assertEqual(rename_expression(" IF Q19 (1-2) ASSIGN VOTESPLIT = (1)", read.renames),
                         " IF 3880_Q19 (1-2) ASSIGN VOTESPLIT = (1)")
        self.assertFalse(read.is_missing_column("Q19", frozenset()))  # carried over: still in the merged data
        self.assertEqual(read.earlier_code, "3880")
        self.assertTrue(read.is_dropped_question("Q19", frozenset()))  # carried, not asked this wave
        self.assertTrue(read.is_dropped_question("Q22", frozenset()))  # an earlier column, not mapped at all
        self.assertTrue(read.is_missing_column("Q22", frozenset()))
        self.assertTrue(read.is_dropped_question("3787_Q18A", frozenset()))  # carried, not asked this wave
        self.assertFalse(read.is_dropped_question("Q3", frozenset()))
        self.assertFalse(read.is_dropped_question("AVAIL", frozenset({"avail"})))
        self.assertFalse(read.is_dropped_question("REGIONCODE", frozenset()))  # not an earlier data column


if __name__ == "__main__":
    unittest.main()
