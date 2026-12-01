from __future__ import annotations

import json
from pathlib import Path
import shutil
import unittest
import uuid

from trend_table_updater_core import (
    MergeMapping,
    WaveData,
    clean_line_breaks,
    infer_prior_series,
    latest_wave_variables,
    older_trend_tables,
    read_glossary_text,
    read_wave_data,
    split_lines,
    suggested_output_path,
    table_latest_series,
    tables_section,
    update_job_trend_tables,
    update_trend_tables,
    wave_evidence,
    with_glossary,
    write_glossary_text,
)
from trend_table_updater_gui import _dialog_initial_directory


ACTIVE_TABLE = """TTREND2^9001
 OV,OI,FU,O%,BR,RV,S2,P0,SA,SP
 Trend Table - Example Approval
 TOTAL^TN^0
 APRIL 2026^TIMESERIES (9)^NS,DV
 Approve^TIMESERIES (9) AND Q1(1-2)^1,NS
 Disapprove^TIMESERIES (9) AND Q1(3-4)^1,NS
  ^ ^NS,DV
 JUNE 2026^TIMESERIES (10)^NS,DV
 Approve^TIMESERIES (10) AND Q1(1-2)^5,NS
 Disapprove^TIMESERIES (10) AND Q1(3-4)^5,NS
  ^ ^NS,DV
 NET CHANGE^ ^NS,DV
 Approve^CALC V6 - V2^NS
 Disapprove^CALC V7 - V3^NS
"""

ARCHIVE_TABLE = """TTREND1^8001
 OV,OI,FU,O%,BR,RV,S2,P0,SA,SP
 Trend Table - [2022] Archived Vote
 TOTAL^TN^0
 JULY 2022^TIMESERIES (5)^NS,DV
 Candidate^TIMESERIES (5) AND Q2(1)^1,NS
  ^ ^NS,DV
 AUGUST 2022^TIMESERIES (6)^NS,DV
 Candidate^TIMESERIES (6) AND Q2(1)^4,NS
  ^ ^NS,DV
 NET CHANGE^ ^NS,DV
 Candidate^CALC V5 - V2^NS
"""

NO_NET_TABLE = """TTREND2^9003
 OV,OI,FU,O%,BR,RV,S2,P0,SA,SP
 Trend Table - Demographic
 TOTAL^TN^0
 JUNE 2026^TIMESERIES (10)^NS,DV
 Group A^TIMESERIES (10) AND Q3(1)^1,NS
 Group B^TIMESERIES (10) AND Q3(2)^1,NS
  ^ ^NS,DV
 JULY 2026^TIMESERIES (11)^NS,DV
 Group A^TIMESERIES (11) AND Q3(1)^5,NS
 Group B^TIMESERIES (11) AND Q3(2)^5,NS
 hidden^ ^HR,NS
"""

FILTERED_SUBGROUP_TABLE = """TTrend^9437
 OV,OI2,FU,O%,BR,RV,S2,P0,SA,SP
 Trend Table - Vote for President
 TOTAL ANSWERING^TN^1
 JUNE 2026^TIMESERIES (10)^NS,DV
 Trump^TIMESERIES (10) AND Q107(1)^1,NS
 Harris^TIMESERIES (10) AND Q107(2)^1,NS
  ^ ^NS,DV
 JULY 2026^TIMESERIES (11)^NS,DV
 Trump^TIMESERIES (11) AND Q107(1)^5,NS
 Harris^TIMESERIES (11) AND Q107(2)^5,NS
  ^ ^NS,DV
 AMONG VOTERS^ ^NS,NP,DV
 JUNE 2026^TIMESERIES (10) AND Q107(1-2)^NS,DV
 Trump^TIMESERIES (10) AND Q107(1)^9,NS
 Harris^TIMESERIES (10) AND Q107(2)^9,NS
  ^ ^NS,DV
 JULY 2026^TIMESERIES (11) AND Q107(1-2)^NS,DV
 Trump^TIMESERIES (11) AND Q107(1)^13,NS
 Harris^TIMESERIES (11) AND Q107(2)^13,NS
"""

SPECIAL_TREND_TABLE = """TALLOCTREND^9943
 OV,OI2,FU,O%,BR,RV,S2,P0,SA,SP
 Trend Table - Allocated Vote for U.S. Congress
 TOTAL ANSWERING^TIMESERIES (2-4,8-10)^1
 OCTOBER 1, 2026^TIMESERIES (10)^NS,DV
 Firm Stelson^TIMESERIES (10) AND ALLOCATED (1)^46,NS
 (Allocated Stelson)^TIMESERIES (10) AND ALLOCATED (2)^46,NS
 Firm Perry^TIMESERIES (10) AND ALLOCATED (4)^46,NS
 (Allocated Perry)^TIMESERIES (10) AND ALLOCATED (3)^46,NS
  ^ ^NS,DV
 TOTAL STELSON^TIMESERIES (10) AND ALLOCATED (1-2)^46,NS
 TOTAL PERRY^TIMESERIES (10) AND ALLOCATED (3-4)^46,NS
  ^ ^NS,DV
 NET CHANGE^ ^NS,DV
 Firm Stelson^CALC V47 - V38^NS
 (Allocated Stelson)^CALC V48 - V39^NS
 Firm Perry^CALC V49 - V40^NS
 (Allocated Perry)^CALC V50 - V41^NS
  ^ ^NS,DV
 TOTAL STELSON^CALC V52 - V43^NS
 TOTAL PERRY^CALC V53 - V44^NS
"""

GENERIC_TREND_WITH_BOUNDARY = """TXX^9946
 OV,OI2,O%,BR,RV,S2,P0,SA,SP
 XX
 TOTAL ANSWERING^TN^1
TTT^9947
 OV,OI2,FU,O%,BR,RV,S2,P0,SA,SP
 Trend Table - Party ID w/Leans
 TOTAL ANSWERING^TN^1
 AUG 2026^TIMESERIES (1)^NS,DV
 Democrat^TIMESERIES (1) AND PID (1-3)^1,NS
 Republican^TIMESERIES (1) AND PID (5-7)^1,NS
 Independent^TIMESERIES (1) AND PID (4,8)^1,NS
  ^ ^NS,DV
 SEP 29^TIMESERIES (2)^NS,DV
 Democrat^TIMESERIES (2) AND PID (1-3)^6,NS
 Republican^TIMESERIES (2) AND PID (5-7)^6,NS
 Independent^TIMESERIES (2) AND PID (4,8)^6,NS
"""


DESCRIBES_TABLE = """TTREND^9579
 OV,OI2,O%,BR,RV,S2,P0,SA,SP
 Trend Table - Describes - Shares your values
 TOTAL ANSWERING^TN^1
 MAY 2024^TIMESERIES (1)^NS,DV
 Well^TIMESERIES (1) AND 3787_Q18A (1-2)^1,NS
 Not well^ TIMESERIES (1) AND 3787_Q18A (3)^1,NS
  ^ ^NS,DV
 FEBRUARY 2026^TIMESERIES (5)^NS,DV
 Well^TIMESERIES (5) AND 3787_Q18A (1-2)^5,NS
 Not well^ TIMESERIES (5) AND 3787_Q18A (3)^5,NS
  ^ ^NS,DV
 NET CHANGE^ ^NS,DV
 Well^CALC V6 - V2^NS
 Not well^CALC V7 - V3^NS
"""


class TrendTableUpdaterCoreTests(unittest.TestCase):
    def test_launcher_work_directory_is_used_as_dialog_fallback(self) -> None:
        fallback = self._tmpdir()
        self.assertEqual(_dialog_initial_directory("", fallback), str(fallback.resolve()))

    def _tmpdir(self) -> Path:
        root = Path(__file__).resolve().parent / ".tmp_tests"
        root.mkdir(parents=True, exist_ok=True)
        path = root / f"case_{uuid.uuid4().hex}"
        path.mkdir()
        self.addCleanup(lambda: shutil.rmtree(path, ignore_errors=True))
        return path

    def test_infers_dominant_latest_series(self) -> None:
        text = ACTIVE_TABLE + ACTIVE_TABLE.replace("9001", "9002") + ARCHIVE_TABLE
        self.assertEqual(infer_prior_series(text), 10)

    def test_adds_wave_and_recalculates_positions_and_nets(self) -> None:
        result = update_trend_tables(
            ACTIVE_TABLE,
            prior_series=10,
            new_series=11,
            new_label="July 2026",
        )
        self.assertEqual(result.updated_tables, 1)
        self.assertIn(" JULY 2026^TIMESERIES (11)^NS,DV", result.text)
        self.assertIn(" Approve^TIMESERIES (11) AND Q1(1-2)^9,NS", result.text)
        self.assertIn(" Approve^CALC V10 - V6^NS", result.text)
        self.assertIn(" Disapprove^CALC V11 - V7^NS", result.text)

    def test_accepts_compact_field_date_labels(self) -> None:
        compact = ACTIVE_TABLE.replace("JUNE 2026", "SEP 15-17")
        self.assertEqual(infer_prior_series(compact), 10)

        result = update_trend_tables(
            compact,
            prior_series=10,
            new_series=11,
            new_label="OCT 1",
        )

        self.assertEqual(result.updated_tables, 1)
        self.assertIn(" OCT 1^TIMESERIES (11)^NS,DV", result.text)
        self.assertIn(" Approve^TIMESERIES (11) AND Q1(1-2)^9,NS", result.text)
        self.assertIn(" Approve^CALC V10 - V6^NS", result.text)

    def test_accepts_mixed_case_ttrend_and_tq_trend_table_ids(self) -> None:
        mixed_case = ACTIVE_TABLE.replace("TTREND2^9001", "TTrend1^9001")
        tq_table = ACTIVE_TABLE.replace("TTREND2^9001", "TQ5^9002").replace(
            "Q1(", "Q5("
        )
        result = update_trend_tables(
            mixed_case + tq_table,
            prior_series=10,
            new_series=11,
            new_label="JULY 2026",
        )
        self.assertEqual(result.updated_tables, 2)
        self.assertEqual(result.text.count(" JULY 2026^TIMESERIES (11)^NS,DV"), 2)
        self.assertIn("TTrend1^9001", result.text)
        self.assertIn("TQ5^9002", result.text)

    def test_accepts_legacy_ttrend_id_without_numeric_suffix(self) -> None:
        legacy = ACTIVE_TABLE.replace("TTREND2^9001", "TTREND^9001")

        result = update_trend_tables(
            legacy,
            prior_series=10,
            new_series=11,
            new_label="JULY 2026",
        )

        self.assertEqual(result.updated_tables, 1)
        self.assertIn("TTREND^9001", result.text)
        self.assertIn(" JULY 2026^TIMESERIES (11)^NS,DV", result.text)

    def test_accepts_special_trend_ids_and_preserves_internal_row_offsets(self) -> None:
        result = update_trend_tables(
            SPECIAL_TREND_TABLE,
            prior_series=10,
            new_series=11,
            new_label="OCT 13-15",
        )

        self.assertEqual(result.updated_tables, 1)
        self.assertIn("TOTAL ANSWERING^TIMESERIES (2-4,8-11)^1", result.text)
        self.assertIn(" OCT 13-15^TIMESERIES (11)^NS,DV", result.text)
        self.assertIn(
            " Firm Stelson^TIMESERIES (11) AND ALLOCATED (1)^55,NS",
            result.text,
        )
        self.assertIn(" Firm Stelson^CALC V56 - V47^NS", result.text)
        self.assertIn(" TOTAL STELSON^CALC V61 - V52^NS", result.text)

    def test_splits_generic_table_ids_and_leaves_non_trend_boundaries_untouched(self) -> None:
        result = update_trend_tables(
            GENERIC_TREND_WITH_BOUNDARY,
            prior_series=2,
            new_series=3,
            new_label="OCT 12-14",
        )

        self.assertEqual(result.updated_tables, 1)
        self.assertIn("TXX^9946\n OV,OI2,O%,BR,RV,S2,P0,SA,SP\n XX", result.text)
        self.assertIn("TTT^9947", result.text)
        self.assertIn(" OCT 12-14^TIMESERIES (3)^NS,DV", result.text)
        self.assertIn(
            " Democrat^TIMESERIES (3) AND PID (1-3)^11,NS",
            result.text,
        )
        self.assertNotIn("SEP 29^TIMESERIES (2-3)", result.text)

    def test_splits_an_indented_table_id(self) -> None:
        indented = GENERIC_TREND_WITH_BOUNDARY.replace("TTT^9947", " TTT^9947")
        result = update_trend_tables(
            indented,
            prior_series=2,
            new_series=3,
            new_label="OCT 12-14",
        )

        self.assertEqual(result.updated_tables, 1)
        self.assertIn(" TTT^9947", result.text)
        self.assertIn(" OCT 12-14^TIMESERIES (3)^NS,DV", result.text)

    def test_updates_filtered_only_latest_wave_when_primary_sequence_is_older(self) -> None:
        filtered_only = FILTERED_SUBGROUP_TABLE.replace(
            " JULY 2026^TIMESERIES (11)^NS,DV\n"
            " Trump^TIMESERIES (11) AND Q107(1)^5,NS\n"
            " Harris^TIMESERIES (11) AND Q107(2)^5,NS\n"
            "  ^ ^NS,DV\n",
            "",
            1,
        ).rstrip("\n")
        result = update_trend_tables(
            filtered_only,
            prior_series=11,
            new_series=12,
            new_label="AUG 2026",
        )

        self.assertEqual(result.updated_tables, 1)
        self.assertIn("filtered row(s) only", result.messages[0])
        self.assertNotIn(" AUG 2026^TIMESERIES (12)^NS,DV", result.text)
        self.assertIn(
            " AUG 2026^TIMESERIES (12) AND Q107(1-2)^NS,DV",
            result.text,
        )
        self.assertIn(" Trump^TIMESERIES (12) AND Q107(1)^17,NS", result.text)
        self.assertIn(
            " Harris^TIMESERIES (11) AND Q107(2)^13,NS\n  ^ ^NS,DV\n",
            result.text,
        )

    def test_updates_table_composed_entirely_of_filtered_waves(self) -> None:
        filtered_only = """TTrend^5097
 OV,OI2,FU,O%,BR,RV,S2,P0,SA,SP
 Trend Table - Vote for President Among Voters
 TOTAL ANSWERING^TN^1
 SEP 2026^TIMESERIES (11) AND Q108 (1-3)^NS,DV
 Trump^TIMESERIES (11) AND Q108 (1)^51,NS
 Harris^TIMESERIES (11) AND Q108 (2)^51,NS
 Other^TIMESERIES (11) AND Q108 (3)^51,NS
  ^ ^NS,DV
 OCT 7^TIMESERIES (12) AND Q108 (1-3)^NS,DV
 Trump^TIMESERIES (12) AND Q108 (1)^56,NS
 Harris^TIMESERIES (12) AND Q108 (2)^56,NS
 Other^TIMESERIES (12) AND Q108 (3)^56,NS
"""
        result = update_trend_tables(
            filtered_only,
            prior_series=12,
            new_series=13,
            new_label="OCT 19-21",
        )

        self.assertEqual(result.updated_tables, 1)
        self.assertIn("filtered row(s) only", result.messages[0])
        self.assertIn(
            " OCT 19-21^TIMESERIES (13) AND Q108 (1-3)^NS,DV",
            result.text,
        )
        self.assertIn(" Trump^TIMESERIES (13) AND Q108 (1)^61,NS", result.text)

    def test_adds_wave_to_table_without_net_change_section(self) -> None:
        result = update_trend_tables(
            NO_NET_TABLE,
            prior_series=11,
            new_series=12,
            new_label="AUG 2026",
        )
        self.assertEqual(result.updated_tables, 1)
        self.assertIn(" JULY 2026^TIMESERIES (11)^NS,DV", result.text)
        self.assertIn("  ^ ^NS,DV\n AUG 2026^TIMESERIES (12)^NS,DV", result.text)
        self.assertIn(" Group A^TIMESERIES (12) AND Q3(1)^9,NS", result.text)
        self.assertIn(" Group B^TIMESERIES (12) AND Q3(2)^9,NS", result.text)
        self.assertTrue(result.text.rstrip().endswith("hidden^ ^HR,NS"))
        self.assertNotIn("NET CHANGE", result.text)

    def test_adds_wave_to_primary_and_filtered_subgroup_sequences(self) -> None:
        result = update_trend_tables(
            FILTERED_SUBGROUP_TABLE,
            prior_series=11,
            new_series=12,
            new_label="AUG 2026",
        )

        self.assertEqual(result.updated_tables, 1)
        self.assertIn(" AUG 2026^TIMESERIES (12)^NS,DV", result.text)
        self.assertIn(" Trump^TIMESERIES (12) AND Q107(1)^9,NS", result.text)
        self.assertIn(
            " AUG 2026^TIMESERIES (12) AND Q107(1-2)^NS,DV",
            result.text,
        )
        self.assertIn(" Trump^TIMESERIES (12) AND Q107(1)^17,NS", result.text)
        self.assertLess(
            result.text.index(" AUG 2026^TIMESERIES (12)^NS,DV"),
            result.text.index(" AMONG VOTERS^ ^NS,NP,DV"),
        )

    def test_skips_archive_and_table_not_at_prior_series(self) -> None:
        text = ACTIVE_TABLE + ARCHIVE_TABLE
        result = update_trend_tables(
            text,
            prior_series=None,
            new_series=11,
            new_label="JULY 2026",
        )
        self.assertEqual(result.updated_tables, 1)
        self.assertEqual(result.skipped_tables, 1)
        self.assertIn(ARCHIVE_TABLE, result.text)

    def test_supports_net_subset_by_response_label(self) -> None:
        table = ACTIVE_TABLE.replace(" Disapprove^CALC V7 - V3^NS\n", "")
        result = update_trend_tables(
            table,
            prior_series=10,
            new_series=11,
            new_label="JULY 2026",
        )
        self.assertIn(" Approve^CALC V10 - V6^NS", result.text)
        self.assertNotIn("Disapprove^CALC", result.text)

    def test_matches_current_response_inside_slash_separated_historical_net_label(self) -> None:
        table = ACTIVE_TABLE.replace(
            " Disapprove^CALC V7 - V3^NS",
            " Prior name/Disapprove^CALC V7 - V3^NS",
        )
        result = update_trend_tables(
            table,
            prior_series=10,
            new_series=11,
            new_label="JULY 2026",
        )
        self.assertIn(" Prior name/Disapprove^CALC V11 - V7^NS", result.text)

    def test_rejects_unmatched_net_label(self) -> None:
        table = ACTIVE_TABLE.replace(" Approve^CALC", " Total approve^CALC")
        with self.assertRaisesRegex(ValueError, "NET row does not match"):
            update_trend_tables(
                table,
                prior_series=10,
                new_series=11,
                new_label="JULY 2026",
            )

    def test_read_write_round_trip_and_output_name(self) -> None:
        source = self._tmpdir() / "Trends.txt"
        output = suggested_output_path(source, "JULY 2026")
        self.assertEqual(output.name, "Trends - July 2026.txt")
        write_glossary_text(source, ACTIVE_TABLE)
        restored, encoding = read_glossary_text(source)
        self.assertEqual(restored, ACTIVE_TABLE)
        self.assertEqual(encoding, "utf-8-sig")

    @staticmethod
    def _mentioned() -> str:
        # Not a trend table: "Trend Table - " is in a row, not in its title.
        return ACTIVE_TABLE.replace("TTREND2^9001", "TQ5^9010").replace(
            " Trend Table - Example Approval\n", " Q5. Approval\n Trend Table - mentioned^ ^NS,DV\n")

    def _job(self) -> str:
        describes = DESCRIBES_TABLE
        mentioned = self._mentioned()
        not_asked = describes.replace("9579", "9180").replace("3787_Q18A", "3787_Q18B").replace(
            "Shares your values", "Fights for people like you")
        unknown = describes.replace("9579", "9182").replace("3787_Q18A", "ALLOC").replace(
            "Shares your values", "Sides with special interests")
        return (
            "[VERSION]\n 26.0\n[GLOSSARY]\n" + ACTIVE_TABLE.replace("9001", "9100")
            + "[TABLES]\n" + ACTIVE_TABLE + ACTIVE_TABLE.replace("9001", "9002") + mentioned
            + describes + not_asked + unknown
            + "[BANNERS]\n Trend Table - not a table^TIMESERIES (10)^NS,DV\n"
        )

    def _wave_data(self) -> WaveData:
        return WaveData(
            newest_series=11,
            columns=frozenset({"timeseries", "q1", "3787_q18a", "3787_q18b"}),
            answered={10: frozenset({"timeseries", "q1", "3787_q18b"}),
                      11: frozenset({"timeseries", "q1", "3787_q18a"})},
        )

    DESCRIBES_A = "Trend Table - Describes - Shares your values"

    def test_job_update_touches_only_trend_titled_tables_in_tables_section(self) -> None:
        job = self._job()
        result = update_job_trend_tables(job, new_series=11, new_label="Oct 27-29", add_older={self.DESCRIBES_A})
        start, end = tables_section(result.text)
        self.assertEqual(result.text[:start], job[: tables_section(job)[0]])  # [GLOSSARY] untouched
        self.assertEqual(result.text[end:], job[tables_section(job)[1]:])  # [BANNERS] untouched
        tables = result.text[start:end]
        self.assertEqual(result.prior_series, 10)
        self.assertEqual(tables.count(" OCT 27-29^TIMESERIES (11)^NS,DV"), 3)
        self.assertIn(" Approve^CALC V10 - V6^NS", tables)
        self.assertIn(self._mentioned(), tables)  # "Trend Table - " outside the title: left as it was
        self.assertEqual(tables.count(" Approve^TIMESERIES (11) AND Q1(1-2)^9,NS"), 2)
        # A chosen older table gets the wave after its own last wave.
        self.assertIn(" Well^TIMESERIES (11) AND 3787_Q18A (1-2)^9,NS", tables)
        self.assertIn(" Well^CALC V10 - V6^NS", tables)
        self.assertIn(" Not well^CALC V11 - V7^NS", tables)
        self.assertTrue(any("added after wave 5" in line for line in result.updated))
        self.assertEqual(len(result.updated), 3)
        skipped = "\n".join(result.skipped)
        self.assertIn("Fights for people like you (ends at wave 5; not chosen)", skipped)
        self.assertIn("Sides with special interests (ends at wave 5; not chosen)", skipped)
        self.assertNotIn("Q5. Approval", skipped)

        again = update_job_trend_tables(result.text, new_series=11, new_label="OCT 27-29", add_older={self.DESCRIBES_A})
        self.assertFalse(again.changed)
        self.assertEqual(again.text, result.text)
        self.assertIn("already has wave 11", "\n".join(again.skipped))

        none_chosen = update_job_trend_tables(job, new_series=11, new_label="OCT 27-29")
        self.assertEqual(len(none_chosen.updated), 2)  # only the tables at the job's latest wave

        with self.assertRaisesRegex(ValueError, "already reach wave 10"):
            update_job_trend_tables(job, new_series=9, new_label="X")

    def test_older_tables_are_suggested_from_the_merge_mapping_then_the_data(self) -> None:
        record = self._tmpdir() / "merge_1.json"
        record.write_text(json.dumps({"column_mappings": [
            # The merged data keeps this wave's names: 3787_Q18A is this wave's column, q18 the earlier waves'.
            {"primary_col": "3787_q18a", "secondary_col": "q18", "method": "manual", "manual_confirmed": True},
            {"primary_col": "3787_q18b", "secondary_col": "3787_q18b", "method": "timeseries_extra"},
        ]}), encoding="utf-8")
        mapping = MergeMapping.read(record)
        # 3787_Q18B was answered in wave 10 only; the mapping says carried over either way.
        older = older_trend_tables(
            self._job(), new_series=11, evidence=wave_evidence(mapping, self._wave_data(), 11),
        )
        by_title = {table.title: table for table in older}
        self.assertEqual(set(by_title), {
            self.DESCRIBES_A, "Trend Table - Describes - Fights for people like you",
            "Trend Table - Describes - Sides with special interests",
        })
        shares = by_title[self.DESCRIBES_A]
        self.assertTrue(shares.suggested)
        self.assertEqual(shares.last_series, 5)
        self.assertEqual(shares.evidence, ("3787_Q18A: mapped this wave (confirmed, earlier waves' q18)",))
        fights = by_title["Trend Table - Describes - Fights for people like you"]
        self.assertFalse(fights.suggested)
        self.assertIn("carried over", fights.evidence[0])
        sides = by_title["Trend Table - Describes - Sides with special interests"]
        self.assertFalse(sides.suggested)
        self.assertIn("can't tell", sides.evidence[0])

        # Without a merge record the data decides: 3787_Q18A answered in wave 11.
        no_record = {t.title: t for t in older_trend_tables(
            self._job(), new_series=11, evidence=wave_evidence(None, self._wave_data(), 11))}
        self.assertTrue(no_record[self.DESCRIBES_A].suggested)
        self.assertIn("answered in this wave's data", no_record[self.DESCRIBES_A].evidence[0])
        self.assertFalse(no_record["Trend Table - Describes - Fights for people like you"].suggested)

    def test_glossary_computed_variables_follow_their_sources(self) -> None:
        job = (
            "[GLOSSARY]\n DECLARE PID:1,AVAIL:1=0,ALLOC:1=0\n *** PID from Q104 (a comment)\n"
            " IF Q104 (1) AND Q105 (1) ASSIGN PID = (1)\n IF Q104 (2,4) AND Q106 (1) ASSIGN PID = (3)\n"
            " IF TIMESERIES (2-4) AND OLDQ (5) ASSIGN AVAIL = (1)\n"  # an older definition: not read
            " IF TIMESERIES (8-11) AND Q8 (5) ASSIGN AVAIL = (1)\n"
            " IF TIMESERIES (8-11) AND AVAIL (1) AND PID (1-3) ASSIGN ALLOC = (2)\n"
            " IF TIMESERIES (8-11) AND GONE (1) ASSIGN BROKEN = (1)\n"
            "[TABLES]\n" + ACTIVE_TABLE
        )
        mapped = {"q104", "q105", "q106", "q8"}

        def base(variable):
            if variable.casefold() == "gone":
                return False, "GONE: carried over in the merge, not asked this wave"
            if variable.casefold() in mapped:
                return True, f"{variable}: mapped this wave (confirmed)"
            return None, f"{variable}: not in the merge mapping or the data (can't tell)"

        check = with_glossary(job, base)
        asked, note = check("PID")
        self.assertTrue(asked)
        self.assertEqual(note, "PID: computed in the glossary from Q104, Q105, Q106, all mapped this wave")
        self.assertTrue(check("ALLOC")[0])  # through AVAIL (its 8-11 definition) and PID
        self.assertTrue(check("AVAIL")[0])
        asked, note = check("BROKEN")
        self.assertFalse(asked)
        self.assertIn("GONE: carried over", note)
        self.assertEqual(check("Q104"), (True, "Q104: mapped this wave (confirmed)"))  # not computed: as before

    def test_divider_between_prior_and_new_wave_is_not_hidden(self) -> None:
        table = """TTREND^5073
 OV,OI2,FU,O%,BR,RV,S2,P0,SA,SP
 Trend Table - Vote for U.S. Congress
 TOTAL ANSWERING^TN^1
 OCT 13-15^TIMESERIES (11)^NS,DV
 Stelson^TIMESERIES (11) AND Q8 (1-2)^1,NS
 Perry^TIMESERIES (11) AND Q8 (3-4)^1,NS
  ^ ^NS,DV
 OCT 20-22^TIMESERIES (12)^NS,DV
 Stelson^TIMESERIES (12) AND Q8 (1-2)^5,NS
 Perry^TIMESERIES (12) AND Q8 (3-4)^5,NS
  ^ ^HR,NS,DV
 NET CHANGE^ ^HR,NS,DV
 Stelson^CALC V6 - V2^HR,NS
 Perry^CALC V7 - V3^HR,NS
"""
        result = update_trend_tables(table, prior_series=12, new_series=13, new_label="OCT 27-29")
        self.assertIn(
            " Perry^TIMESERIES (12) AND Q8 (3-4)^5,NS\n  ^ ^NS,DV\n OCT 27-29^TIMESERIES (13)^NS,DV\n", result.text,
        )  # between the prior wave and the new one: a plain divider
        self.assertIn(" Perry^TIMESERIES (13) AND Q8 (3-4)^9,NS\n  ^ ^HR,NS,DV\n NET CHANGE^ ^HR,NS,DV\n",
                      result.text)  # the last divider, before NET CHANGE, keeps its HR
        self.assertEqual(result.text.count("^ ^HR,NS,DV"), 2)  # that divider and NET CHANGE's own row

    def test_rare_line_break_characters_do_not_split_lines(self) -> None:
        text = "a\u2028b\nc\x85d\r\ne\x0bf\rg"
        self.assertEqual(split_lines(text), ["a\u2028b", "c\x85d", "e\x0bf", "g"])
        self.assertEqual("".join(split_lines(text, keepends=True)), text)
        self.assertEqual(clean_line_breaks(text), "a b\nc d\r\nef\rg")

        # A trend table whose title holds Word's soft line break still gets its wave, title on one line.
        soft = ACTIVE_TABLE.replace("Trend Table - Example Approval", "Trend Table - Example\u2028Approval")
        result = update_trend_tables(soft, prior_series=10, new_series=11, new_label="July 2026")
        self.assertEqual(result.updated_tables, 1)
        self.assertIn(" Trend Table - Example Approval\n", result.text)
        self.assertIn(" Approve^CALC V10 - V6^NS", result.text)

        path = self._tmpdir() / "job.txt"
        path.write_bytes("[TABLES]\r\n Q1. Title\u2028more\r\n".encode("utf-8"))
        self.assertEqual(read_glossary_text(path)[0], "[TABLES]\r\n Q1. Title more\r\n")

    def test_wave_data_keeps_rows_whole_across_quoted_and_rare_line_breaks(self) -> None:
        data = self._tmpdir() / "NPA9999ts.csv"
        rows = ('Survnum,Timeseries,Q1,q14\r\n1,10,1,"Fine"\r\n2,11,2,"Two\r\nlines"\r\n'
                '3,11,,"garbled \x85 text"\r\n4,11,1,ok\r\n')
        data.write_bytes(rows.encode("latin-1"))
        waves = read_wave_data(data)
        self.assertEqual(waves.newest_series, 11)
        self.assertEqual(sorted(waves.answered), [10, 11])  # no stray wave from a split row
        self.assertTrue(waves.asked(11)({"Q1", "q14"}))

    def test_variables_of_the_latest_wave(self) -> None:
        self.assertEqual(latest_wave_variables(DESCRIBES_TABLE), {"3787_Q18A"})
        self.assertEqual(table_latest_series(DESCRIBES_TABLE), 5)
        self.assertEqual(table_latest_series(ACTIVE_TABLE), 10)
        self.assertEqual(table_latest_series(FILTERED_SUBGROUP_TABLE), 11)

    def test_wave_data_reads_the_newest_wave_and_answered_columns(self) -> None:
        data = self._tmpdir() / "NPA9999ts.csv"
        data.write_text("Survnum,Timeseries,Q1,Q18B\n1,10,1,2\n2,11,2,\n3,11,1, \n", encoding="utf-8")
        waves = read_wave_data(data)
        self.assertEqual(waves.newest_series, 11)
        self.assertTrue(waves.asked(11)({"Q1"}))
        self.assertFalse(waves.asked(11)({"Q1", "Q18B"}))
        self.assertTrue(waves.asked(10)({"q18b"}))
        self.assertIsNone(waves.asked(11)({"ALLOCATED"}))

    def test_plain_utf8_round_trip_does_not_add_a_byte_order_mark(self) -> None:
        source = self._tmpdir() / "Plain Trends.txt"
        source.write_bytes(ACTIVE_TABLE.encode("utf-8"))
        restored, encoding = read_glossary_text(source)
        self.assertEqual(encoding, "utf-8")
        write_glossary_text(source, restored, encoding)
        self.assertFalse(source.read_bytes().startswith(b"\xef\xbb\xbf"))


if __name__ == "__main__":
    unittest.main()
