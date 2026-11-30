import sys
import unittest
from pathlib import Path


THIS_DIR = Path(__file__).resolve().parent
if str(THIS_DIR) not in sys.path:
    sys.path.insert(0, str(THIS_DIR))

from wincrossTableCompile import (  # noqa: E402
    Question,
    ResponseOption,
    Table,
    LIKELY_SUMMARY_BANNER,
    RANKED_SUMMARY_BANNER,
    build_battery_summary_tables,
    build_branch_pid_summary_full_additive,
    build_branch_pid_summary_partial,
    build_tables,
    clean_text,
    default_table,
    format_question_title,
    format_question_title_numbers,
    is_age_bucket_10,
    is_importance_0_10_question,
    parse_survey,
    rule_describes_well_5pt,
    rule_candidate_battery_header,
    rule_country_mood_summary,
    rule_convincing_placeholder,
    rule_favorability_0_10,
    rule_focus_importance_0_10,
    rule_importance_0_10,
    rule_more_less_favorability_4pt,
    rule_motivation_to_vote,
    rule_party_on_file,
    rule_persuasion_summary,
    rule_past_presidential_vote,
    rule_race_on_file,
    rule_right_direction_us,
    rule_vote_choice_split_table,
    rule_vote_choice_with_leans,
)


class WincrossTableCompileTests(unittest.TestCase):
    @staticmethod
    def focus_importance_item(qid: str, item_text: str) -> Question:
        return Question(
            qid=qid,
            qnum="14",
            title=(
                "Now, thinking about the priorities for Congress, how important should it be "
                "to focus on each item using a scale from 0 to 10?"
            ),
            item_text=item_text,
            options=[ResponseOption(str(i), str(i)) for i in range(12)],
        )

    @staticmethod
    def importance_item(qid: str, item_text: str | None, title: str = "", top: int = 11) -> Question:
        return Question(
            qid=qid,
            qnum="7",
            title=title or (
                "Here is a list of issues facing the Phoenix Mayor.  Use a scale from 0 to 10 "
                "and let me know how important each is"
            ),
            item_text=item_text,
            options=[ResponseOption(str(i), str(i)) for i in range(top + 1)],
        )

    def test_importance_0_10_groups_the_scale_like_a_finished_job(self) -> None:
        """NPA3889 Q7a, as analysts finish it."""
        q = self.importance_item("7a", "a. Fighting crime and making Phoenix a safe place to raise a family")
        table = default_table(q, "TQ7a^9012")

        rule_importance_0_10(table, q)

        self.assertEqual(
            table.header,
            "Q7a. Important Issues - Fighting crime and making Phoenix a safe place to raise a family",
        )
        self.assertEqual(
            table.lines,
            [
                " TOTAL ANSWERING^TN^1",
                " Very important^Q7a (9-10)^NS",
                " Somewhat important^(6-8)^NS",
                " Neither^(5)^NS",
                " Somewhat not important^(2-4)^NS",
                " Not at all important^(0-1)^NS",
                " (Don't know)^(11)^NS",
                " ^ ^NS,DV",
                " TOTAL IMPORTANT^(6-10)^NS",
                " TOTAL NOT IMPORTANT^(0-4)^NS",
            ],
        )

    def test_importance_battery_gets_three_summary_tables(self) -> None:
        items = [
            self.importance_item("7a", "a. Fighting crime"),
            self.importance_item("7b", "b. Spending tax dollars wisely"),
            self.importance_item("7c", "c. Growing our economy"),
        ]

        tables, idx = build_battery_summary_tables("7", items, 9100)

        self.assertEqual(idx, 9103)
        self.assertEqual([t.table_id for t in tables], ["TQ7sum^9101", "TQ7sum^9102", "TQ7sum^9103"])
        self.assertTrue(all(t.banner == RANKED_SUMMARY_BANNER for t in tables))
        very, total, difference = tables
        self.assertEqual(very.header, "Q7. Summary Table - Very Important")
        self.assertEqual(
            very.lines,
            [
                " TOTAL ANSWERING^TN^0",
                " a. Fighting crime^Q7a (9-10)^NS",
                " b. Spending tax dollars wisely^Q7b (9-10)^NS",
                " c. Growing our economy^Q7c (9-10)^NS",
            ],
        )
        self.assertEqual(total.header, "Q7. Summary Table - Total Important")
        self.assertEqual(total.lines[1:], [
            " a. Fighting crime^Q7a (6-10)^NS",
            " b. Spending tax dollars wisely^Q7b (6-10)^NS",
            " c. Growing our economy^Q7c (6-10)^NS",
        ])
        self.assertEqual(difference.header, "Q7. Summary Table - Very Important minus Total Not Important")
        self.assertEqual(
            difference.lines,
            [
                " TOTAL ANSWERING^TN^0",
                " a. Fighting crime^Q7a (9-10)^HR,NS",
                " b. Spending tax dollars wisely^Q7b (9-10)^HR,NS",
                " c. Growing our economy^Q7c (9-10)^HR,NS",
                " a. Fighting crime^Q7a (0-4)^HR,NS",
                " b. Spending tax dollars wisely^Q7b (0-4)^HR,NS",
                " c. Growing our economy^Q7c (0-4)^HR,NS",
                " a. Fighting crime^CALC V1 - V4^NS",
                " b. Spending tax dollars wisely^CALC V2 - V5^NS",
                " c. Growing our economy^CALC V3 - V6^NS",
            ],
        )

    def test_importance_0_10_keeps_the_question_title_when_it_is_not_a_list_of_issues(self) -> None:
        q = self.importance_item("12", None, title="On a scale from 0 to 10, how important is the water bond to you?")
        table = default_table(q, "TQ12^9030")
        header = table.header

        rule_importance_0_10(table, q)

        self.assertEqual(table.header, header)
        self.assertEqual(table.lines[1], " Very important^Q12 (9-10)^NS")

    def test_importance_0_10_needs_codes_0_to_11_and_an_importance_question(self) -> None:
        for q in (
            self.importance_item("7a", "a. Crime", top=10),  # no (Don't know) code
            self.importance_item("7a", "a. Crime", top=12),  # 12 codes: a favorability-style scale
            self.importance_item("7a", "a. Crime", title="Use a scale from 0 to 10 to rate each issue"),
        ):
            with self.subTest(q=q.title, top=len(q.options) - 1):
                table = default_table(q, "TQ7a^9012")
                lines = list(table.lines)
                rule_importance_0_10(table, q)
                self.assertEqual(table.lines, lines)

    def test_importance_0_10_does_not_overlap_the_other_0_10_rules(self) -> None:
        # Questions other 0-10 rules own: the importance rule leaves them alone ...
        others = {
            "focus": self.focus_importance_item("14a", "a. [A] Lowering health care costs"),
            "favorability": self.importance_item(
                "5a", "a. Kate Gallego",
                title="Using a scale from 0 to 10, where 10 is very favorable, how important and favorable is each?",
            ),
            "motivation": self.importance_item(
                "3", None, title="How important is it to you to vote? Please rate your motivation to vote from 0 to 10.",
            ),
            "likelihood": self.importance_item(
                "4", None, title="On a scale from 0 to 10, how likely are you to vote, and how important is it?",
            ),
        }
        for name, q in others.items():
            with self.subTest(owned_by=name):
                self.assertFalse(is_importance_0_10_question(q))
        # ... and the rules that own those leave an importance question alone.
        q = self.importance_item("7a", "a. Fighting crime and making Phoenix a safe place to raise a family")
        self.assertTrue(is_importance_0_10_question(q))
        for rule in (rule_focus_importance_0_10, rule_favorability_0_10, rule_motivation_to_vote):
            with self.subTest(rule=rule.__name__):
                table = default_table(q, "TQ7a^9012")
                before = (table.header, list(table.lines))
                rule(table, q)
                self.assertEqual((table.header, table.lines), before)

    def test_focus_importance_0_10_uses_grouped_rows_and_dont_know(self) -> None:
        q = self.focus_importance_item("14a", "a. [A] Lowering health care costs")
        table = Table(table_id="TQ14a^9014", banner="", header="", lines=[])

        rule_focus_importance_0_10(table, q)

        self.assertEqual(
            table.lines,
            [
                " TOTAL ANSWERING^TN^1",
                " Extremely focused^Q14a(9-10)^NS",
                " Very focused^(6-8)^NS",
                " Neutral^(5)^NS",
                " Slightly focused^(2-4)^NS",
                " Not at all focused^(0-1)^NS",
                " (Don't know)^(11)^NS",
                " ^ ^NS",
                " TOTAL IMPORTANT FOCUS^(6-10)^NS",
                " TOTAL UNIMPORTANT FOCUS^(0-4)^NS",
            ],
        )

    def test_focus_importance_battery_gets_three_summary_tables(self) -> None:
        items = [
            self.focus_importance_item("14a", "a. [A] Lowering health care costs"),
            self.focus_importance_item("14b", "b. [B] Protecting Social Security"),
        ]

        tables, next_idx = build_battery_summary_tables("14", items, 9040)

        self.assertEqual(next_idx, 9043)
        self.assertEqual(len(tables), 3)
        self.assertTrue(
            all(
                table.banner == "OV,OD,OI,O%,R%,BR,RV,S2,P0,SA,SP"
                for table in tables
            )
        )
        self.assertEqual(tables[0].header, "Q14. Summary Table - Total Important Focus")
        self.assertEqual(
            tables[0].lines,
            [
                " TOTAL^TN^0",
                " a. Lowering health care costs^Q14a(6-10)^NS",
                " b. Protecting Social Security^Q14b(6-10)^NS",
            ],
        )
        self.assertEqual(tables[1].header, "Q14. Summary Table - Total Unimportant Focus")
        self.assertIn(" a. Lowering health care costs^Q14a(0-4)^NS", tables[1].lines)
        self.assertEqual(
            tables[2].header,
            "Q14. Summary Table - Important Focus minus Unimportant Focus",
        )
        self.assertIn(" a. Lowering health care costs^Q14a(6-10)^HR,NS", tables[2].lines)
        self.assertIn(" b. Protecting Social Security^Q14b(0-4)^HR,NS", tables[2].lines)
        self.assertIn(" a. Lowering health care costs^CALC V1 - V3^NS", tables[2].lines)
        self.assertIn(" b. Protecting Social Security^CALC V2 - V4^NS", tables[2].lines)
        self.assertEqual(tables[2].lines[-1], " ^Q14a(0-10)^HR,NS")

    def test_describes_better_battery_gets_candidate_and_difference_summaries(self) -> None:
        def item(qid: str, item_text: str) -> Question:
            return Question(
                qid=qid,
                qnum="14",
                title="Describes Better",
                item_text=item_text,
                options=[
                    ResponseOption("1", "Miller-Meeks"),
                    ResponseOption("2", "Bohannan"),
                    ResponseOption("3", "(Both)"),
                    ResponseOption("4", "(None)"),
                    ResponseOption("5", "(Don't know)"),
                ],
            )

        items = [
            item("14a", "a. Is on the side of the middle class"),
            item("14b", "b. Sides with the special interests"),
            item("14c", "c. Wants to change the way Congress works"),
            item("14d", "d. Shares my values"),
            item("14e", "e. Will work to keep us safe"),
            item("14f", "f. Sides with the health insurance companies"),
        ]

        tables, next_idx = build_battery_summary_tables("14", items, 9034)

        self.assertEqual(next_idx, 9037)
        self.assertEqual(len(tables), 3)
        self.assertTrue(all(table.banner == RANKED_SUMMARY_BANNER for table in tables))
        self.assertEqual(tables[0].table_id, "TQ14sum^9035")
        self.assertEqual(tables[0].header, "Q14. Summary Table - Describes Miller-Meeks")
        self.assertEqual(
            tables[0].lines,
            [
                " TOTAL^TN^0",
                " a. Is on the side of the middle class^Q14a(1)^NS",
                " b. Sides with the special interests^Q14b(1)^NS",
                " c. Wants to change the way Congress works^Q14c(1)^NS",
                " d. Shares my values^Q14d(1)^NS",
                " e. Will work to keep us safe^Q14e(1)^NS",
                " f. Sides with the health insurance companies^Q14f(1)^NS",
            ],
        )
        self.assertEqual(tables[1].header, "Q14. Summary Table - Describes Bohannan")
        self.assertIn(" b. Sides with the special interests^Q14b(2)^NS", tables[1].lines)
        self.assertEqual(
            tables[2].header,
            "Q14. Summary Table - Describes Miller-Meeks minus Bohannan",
        )
        self.assertIn(
            " a. Is on the side of the middle class^Q14a(1)^HR,NS",
            tables[2].lines,
        )
        self.assertIn(
            " f. Sides with the health insurance companies^Q14f(2)^HR,NS",
            tables[2].lines,
        )
        self.assertIn(
            " a. Is on the side of the middle class^CALC V1 - V7^NS",
            tables[2].lines,
        )
        self.assertIn(
            " f. Sides with the health insurance companies^CALC V6 - V12^NS",
            tables[2].lines,
        )
        self.assertEqual(tables[2].lines[-1], " ^Q14a(1-5)^HR,NS")

        workflow_tables = build_tables(items, [])
        self.assertEqual(
            [table.header for table in workflow_tables if table.table_id.startswith("TQ14sum^")],
            [
                "Q14. Summary Table - Describes Miller-Meeks",
                "Q14. Summary Table - Describes Bohannan",
                "Q14. Summary Table - Describes Miller-Meeks minus Bohannan",
            ],
        )

    def test_describes_better_summary_uses_title_items_when_item_text_is_missing(self) -> None:
        options = [
            ResponseOption("1", "Miller-Meeks"),
            ResponseOption("2", "Bohannan"),
            ResponseOption("3", "(Both)"),
            ResponseOption("4", "(None)"),
            ResponseOption("5", "(Don't know)"),
        ]
        items = [
            Question(
                qid="14a",
                qnum="14",
                title="Q14a. Describes Better - Is on the side of the middle class",
                options=options,
            ),
            Question(
                qid="14b",
                qnum="14",
                title="Q14b. Describes Better - Shares my values",
                options=options,
            ),
        ]

        tables, _ = build_battery_summary_tables("14", items, 9034)

        self.assertEqual(len(tables), 3)
        self.assertIn(" a. Is on the side of the middle class^Q14a(1)^NS", tables[0].lines)
        self.assertIn(" b. Shares my values^Q14b(2)^NS", tables[1].lines)

    def test_forced_choice_best_describe_battery_accepts_bracketed_terminal_labels(self) -> None:
        def item(qid: str, item_text: str) -> Question:
            return Question(
                qid=qid,
                qnum="20",
                title=(
                    "Now I'm going to read you some descriptions. Keeping in mind everything you know, "
                    "which of the candidates for Congress fits that description the best. "
                    "Does that best describe Susie Lee or Marty O'Donnell?"
                ),
                item_text=item_text,
                options=[
                    ResponseOption("1", "LEE"),
                    ResponseOption("2", "MOD"),
                    ResponseOption("3", "[BOTH]"),
                    ResponseOption("4", "[NONE]"),
                    ResponseOption("5", "[DK]"),
                ],
                question_type="candidate_trait_forced_choice",
                question_family="candidate_evaluation",
                question_group="candidate_traits",
            )

        items = [
            item("20a", "a. Is on the side of the middle class"),
            item("20b", "b. Shares my values"),
        ]

        tables, _ = build_battery_summary_tables("20", items, 9033)

        self.assertEqual(
            [table.header for table in tables],
            [
                "Q20. Summary Table - Describes LEE",
                "Q20. Summary Table - Describes MOD",
                "Q20. Summary Table - Describes LEE minus MOD",
            ],
        )
        self.assertIn(
            " a. Is on the side of the middle class^Q20a(1)^NS",
            tables[0].lines,
        )
        self.assertIn(" b. Shares my values^Q20b(2)^NS", tables[1].lines)
        self.assertIn(
            " a. Is on the side of the middle class^CALC V1 - V3^NS",
            tables[2].lines,
        )

    def test_describes_better_summary_rejects_inconsistent_candidate_codes(self) -> None:
        first = Question(
            qid="14a",
            qnum="14",
            title="Describes Better",
            item_text="a. Shares my values",
            options=[
                ResponseOption("1", "Miller-Meeks"),
                ResponseOption("2", "Bohannan"),
                ResponseOption("3", "(Both)"),
                ResponseOption("4", "(None)"),
                ResponseOption("5", "(Don't know)"),
            ],
        )
        second = Question(
            qid="14b",
            qnum="14",
            title="Describes Better",
            item_text="b. Will work to keep us safe",
            options=[
                ResponseOption("1", "Bohannan"),
                ResponseOption("2", "Miller-Meeks"),
                ResponseOption("3", "(Both)"),
                ResponseOption("4", "(None)"),
                ResponseOption("5", "(Don't know)"),
            ],
        )

        tables, next_idx = build_battery_summary_tables("14", [first, second], 9034)

        self.assertEqual(tables, [])
        self.assertEqual(next_idx, 9034)

    def test_clean_text_preserves_sentence_double_spaces(self) -> None:
        self.assertEqual(
            clean_text("Sentence one.  Sentence two."),
            "Sentence one.  Sentence two.",
        )
        self.assertEqual(
            clean_text("Sentence one.\nSentence two."),
            "Sentence one. Sentence two.",
        )

    def test_default_table_title_gets_double_spaces_between_sentences(self) -> None:
        q = Question(
            qid="5",
            qnum="5",
            title="Do you approve of the U.S. Congress? Now thinking about Dr. Smith, do you approve.",
            options=[
                ResponseOption("1", "Yes"),
                ResponseOption("2", "No"),
            ],
        )

        table = default_table(q, "TQ5^9005")

        self.assertEqual(
            table.header,
            "Q5. Do you approve of the U.S. Congress?  Now thinking about Dr. Smith, do you approve.",
        )
        self.assertNotIn("U.S.  Congress", table.header)
        self.assertNotIn("Dr.  Smith", table.header)

    def test_question_title_formats_spoken_numeric_quantities(self) -> None:
        self.assertEqual(
            format_question_title_numbers(
                "The plan provides 50 thousand dollars to 200 thousand residents, "
                "and 3 percent qualify for 1.5 million dollars."
            ),
            "The plan provides $50,000 to 200,000 residents, and 3% qualify for $1.5M.",
        )

    def test_question_title_compacts_explicit_million_and_billion_dollars(self) -> None:
        self.assertEqual(
            format_question_title_numbers(
                "Two billion dollars, twenty-five billion dollars, sixty-two million dollars, "
                "500 million dollars, a million dollars, and three-point-three million dollars."
            ),
            "$2B, $25B, $62M, $500M, $1M, and $3.3M.",
        )

    def test_question_title_leaves_approximate_dollar_phrases_unchanged(self) -> None:
        self.assertEqual(
            format_question_title_numbers(
                "They spent thousands of dollars, millions of dollars, and hundreds of millions of dollars."
            ),
            "They spent thousands of dollars, millions of dollars, and hundreds of millions of dollars.",
        )

    def test_title_number_formatting_does_not_change_answer_labels(self) -> None:
        q = Question(
            qid="5",
            qnum="5",
            title="Would you support spending 50 thousand dollars if taxes rose 3 percent?",
            options=[
                ResponseOption("1", "50 thousand dollars"),
                ResponseOption("2", "3 percent"),
            ],
        )

        table = default_table(q, "TQ5^9005")

        self.assertEqual(
            table.header,
            "Q5. Would you support spending $50,000 if taxes rose 3%?",
        )
        self.assertEqual(table.lines[1], " 50 thousand dollars^Q5(1)^NS")
        self.assertEqual(table.lines[2], " 3 percent^(2)^NS")

    def test_question_title_drops_pronunciation_guides_but_keeps_item_tags(self) -> None:
        source = (
            "Q20c. Ciscomani Less Likely - [FARM] Ciscomani supported tariffs.  "
            "A lobbyist helped the Kingdom of Saudi Arabia [SOW-dee uh-RAY-bee-uh] "
            "get a deal from Doug Ducey [DOO-see]."
        )

        self.assertEqual(
            format_question_title(source),
            (
                "Q20c. Ciscomani Less Likely - [FARM] Ciscomani supported tariffs.  "
                "A lobbyist helped the Kingdom of Saudi Arabia get a deal from Doug Ducey."
            ),
        )

    def test_question_title_drops_all_caps_acronym_pronouncer(self) -> None:
        self.assertEqual(
            format_question_title(
                "Q20e. [VETS] He worked with DOGE [DOHJ] after [PAUSE] the announcement."
            ),
            "Q20e. [VETS] He worked with DOGE after [PAUSE] the announcement.",
        )

    def test_question_title_drops_all_caps_syllable_pronouncer(self) -> None:
        self.assertEqual(
            format_question_title("Q12b. Job Approval - MICHELLE LUJAN [LOO-HAHN] GRISHAM as GOVERNOR"),
            "Q12b. Job Approval - MICHELLE LUJAN GRISHAM as GOVERNOR",
        )
        self.assertEqual(
            format_question_title("Q7. [SPLIT-A] Support for the plan"),
            "Q7. [SPLIT-A] Support for the plan",
        )

    def test_pronunciation_cleanup_is_title_only(self) -> None:
        q = Question(
            qid="8d",
            qnum="8",
            title="Please rate each person.",
            item_text="d. Juan Ciscomani [SISS-koh-MAH-nee]",
            options=[ResponseOption("1", "AIPAC [AY-pack]")],
        )

        table = default_table(q, "TQ8d^9005")

        self.assertEqual(table.header, "Q8d. Please rate each person. - Juan Ciscomani")
        self.assertEqual(table.lines[1], " AIPAC [AY-pack]^Q8d(1)^NS")

    def test_vote_certainty_follows_vote_candidates_and_lean_codes(self) -> None:
        vote = Question(
            qid="6",
            qnum="6",
            title="If the Democratic primary election for U.S. Congress were held today, who would you vote for?",
            options=[
                ResponseOption("1", "Berg"),
                ResponseOption("2", "(Lean Berg)"),
                ResponseOption("3", "Klein"),
                ResponseOption("4", "(Lean Klein)"),
                ResponseOption("5", "Little"),
                ResponseOption("6", "(Lean Little)"),
                ResponseOption("7", "(Undecided)"),
            ],
            question_type="head_to_head_ballot",
        )
        certainty = Question(
            qid="7",
            qnum="7",
            title=(
                "How certain are you to support your choice? Are you absolutely certain, "
                "somewhat certain, or not really certain?"
            ),
            options=[
                ResponseOption("1", "Absolutely certain"),
                ResponseOption("2", "Somewhat certain"),
                ResponseOption("3", "Not really certain"),
                ResponseOption("4", "(Don't know)"),
            ],
            question_type="vote_certainty_3pt",
        )

        tables = build_tables([vote, certainty], [rule_vote_choice_with_leans])
        certainty_table = next(table for table in tables if table.table_id.startswith("TQ7^"))

        self.assertEqual(certainty_table.header, "Q7. Vote Certainty")
        self.assertEqual(
            certainty_table.lines,
            [
                " TOTAL ANSWERING^TN^1",
                " BERG^Q6(1,2)^NS",
                " Absolutely certain^Q7(1) And Q6(1,2)^NS,SK",
                " Somewhat certain^Q7(2) And Q6(1,2)^NS,SK",
                " Not really certain^Q7(3) And Q6(1,2)^NS,SK",
                " (Don't know)^Q7(4) And Q6(1,2)^NS,SK",
                " ^ ^NS",
                " KLEIN^Q6(3,4)^NS",
                " Absolutely certain^Q7(1) And Q6(3,4)^NS,SK",
                " Somewhat certain^Q7(2) And Q6(3,4)^NS,SK",
                " Not really certain^Q7(3) And Q6(3,4)^NS,SK",
                " (Don't know)^Q7(4) And Q6(3,4)^NS,SK",
                " ^ ^NS",
                " LITTLE^Q6(5,6)^NS",
                " Absolutely certain^Q7(1) And Q6(5,6)^NS,SK",
                " Somewhat certain^Q7(2) And Q6(5,6)^NS,SK",
                " Not really certain^Q7(3) And Q6(5,6)^NS,SK",
                " (Don't know)^Q7(4) And Q6(5,6)^NS,SK",
                " ^ ^NS,RL,DV",
                " UNDECIDED^Q6(7)^NS,RL",
            ],
        )

    def test_vote_certainty_accepts_not_certain_at_all_wording(self) -> None:
        vote = Question(
            qid="6",
            qnum="6",
            title="If the election were held today, who would you vote for?",
            options=[
                ResponseOption("1", "Berg"),
                ResponseOption("2", "Klein"),
                ResponseOption("3", "(Undecided)"),
            ],
            question_type="head_to_head_ballot",
        )
        certainty = Question(
            qid="7",
            qnum="7",
            title="How certain are you to support your choice?",
            options=[
                ResponseOption("1", "Absolutely certain"),
                ResponseOption("2", "Somewhat certain"),
                ResponseOption("3", "Not certain at all"),
            ],
        )

        tables = build_tables([vote, certainty], [])
        certainty_table = next(table for table in tables if table.table_id.startswith("TQ7^"))

        self.assertEqual(certainty_table.header, "Q7. Vote Certainty")
        self.assertIn(" Not really certain^Q7(3) And Q6(1)^NS,SK", certainty_table.lines)
        self.assertEqual(certainty_table.lines[-1], " UNDECIDED^Q6(3)^NS,RL")

    def test_vote_certainty_accepts_and_preserves_very_certain_wording(self) -> None:
        vote = Question(
            qid="9",
            qnum="9",
            title="If the general election for Congress was held today, for whom would you vote?",
            options=[
                ResponseOption("1", "Lee"),
                ResponseOption("2", "(Lean Lee)"),
                ResponseOption("3", "O'Donnell"),
                ResponseOption("4", "(Lean O'Donnell)"),
                ResponseOption("5", "Kamerath"),
                ResponseOption("6", "(Lean Kamerath)"),
                ResponseOption("11", "(Undecided)"),
            ],
            question_type="head_to_head_ballot",
        )
        certainty = Question(
            qid="10",
            qnum="10",
            title=(
                "How certain are you to support? Are you very certain, somewhat certain, "
                "or not really certain at all?"
            ),
            instructions=["[IF Q9=1-6]", "[CHOICE ON Q9]"],
            options=[
                ResponseOption("1", "Very certain"),
                ResponseOption("2", "Somewhat certain"),
                ResponseOption("3", "Not really certain at all"),
                ResponseOption("4", "(Don't know)"),
            ],
        )

        tables = build_tables([vote, certainty], [rule_vote_choice_with_leans])
        certainty_table = next(table for table in tables if table.table_id.startswith("TQ10^"))

        self.assertEqual(certainty_table.header, "Q10. Vote Certainty")
        self.assertIn(" Very certain^Q10(1) And Q9(1,2)^NS,SK", certainty_table.lines)
        self.assertIn(" Very certain^Q10(1) And Q9(5,6)^NS,SK", certainty_table.lines)
        self.assertEqual(certainty_table.lines[-1], " UNDECIDED^Q9(11)^NS,RL")

    def test_candidate_consideration_adds_vote_and_combined_rows(self) -> None:
        vote = Question(
            qid="7",
            qnum="7",
            title="If the election for Congress was held today, for whom would you vote?",
            options=[
                ResponseOption("1", "Mendoza"),
                ResponseOption("2", "(Lean Mendoza)"),
                ResponseOption("3", "Ciscomani"),
                ResponseOption("4", "(Lean Ciscomani)"),
                ResponseOption("5", "(Undecided)"),
            ],
            question_type="head_to_head_ballot",
        )
        consider_ciscomani = Question(
            qid="9",
            qnum="9",
            title=(
                "Is there a chance you might consider voting for Republican Juan Ciscomani "
                "or would you say there is no chance you would consider voting for him?"
            ),
            instructions=["[IF Q7=1,2,5]"],
            options=[
                ResponseOption("1", "Might consider"),
                ResponseOption("2", "No chance"),
                ResponseOption("3", "(Don't know)"),
            ],
            question_type="candidate_consideration",
        )
        consider_mendoza = Question(
            qid="10",
            qnum="10",
            title=(
                "Is there a chance you might consider voting for Democrat JoAnna Mendoza "
                "or would you say there is no chance you would consider voting for her?"
            ),
            instructions=["[IF Q7=3-5]"],
            options=[
                ResponseOption("1", "Might consider"),
                ResponseOption("2", "No chance"),
                ResponseOption("3", "(Don't know)"),
            ],
            question_type="candidate_consideration",
        )

        tables = build_tables([vote, consider_ciscomani, consider_mendoza], [])
        q9_table = next(table for table in tables if table.table_id.startswith("TQ9^"))
        q10_table = next(table for table in tables if table.table_id.startswith("TQ10^"))

        self.assertEqual(
            q9_table.lines[-4:],
            [
                " ^ ^NS,DV",
                " VOTING CISCOMANI^Q7(3,4)^NS",
                " VOTING FOR/WOULD CONSIDER^Q7(3,4) OR Q9(1)^NS",
                " not CISCOMANI^Q7(1,2,5)^HR,NS",
            ],
        )
        self.assertEqual(
            q10_table.lines[-4:],
            [
                " ^ ^NS,DV",
                " VOTING MENDOZA^Q7(1,2)^NS",
                " VOTING FOR/WOULD CONSIDER^Q7(1,2) OR Q10(1)^NS",
                " not MENDOZA^Q7(3-5)^HR,NS",
            ],
        )
        # The answer rows percent on row 7, the "not <candidate>" row.
        self.assertEqual(
            q9_table.lines[:4],
            [
                " TOTAL ANSWERING^TN^1",
                " Might consider^Q9(1)^7,NS",
                " No chance^(2)^7,NS",
                " (Don't know)^(3)^7,NS",
            ],
        )

    def test_candidate_ad_exposure_pair_gets_summary_table(self) -> None:
        def ad_question(qid: str, candidate: str) -> Question:
            return Question(
                qid=qid,
                qnum=qid,
                title=(
                    "In the last few weeks, have you seen any ads on television, gotten anything in the mail, "
                    f"or seen an ad on your computer or phone that was about {candidate}?"
                ),
                options=[ResponseOption("1", "Yes"), ResponseOption("2", "No"), ResponseOption("3", "(Don't know)")],
                question_type="yes_no_dk",
            )

        tables = build_tables([ad_question("17", "Janelle Stelson"), ad_question("18", "Rosa DeLauro")], [])
        ids = [table.table_id for table in tables if table.table_id.startswith("TQ1")]
        summary = next(table for table in tables if table.table_id == "TQ17-18^9901")

        self.assertEqual(ids, ["TQ17^9001", "TQ18^9002", "TQ17-18^9901"])
        self.assertEqual(summary.banner, "OV,OI,O%,BR,RV,S2,P0,SA,SP")
        self.assertEqual(
            summary.lines,
            [
                " TOTAL ANSWERING^TN^1",
                " Stelson^Q17(1)^NS",
                " DeLauro^Q18(1)^NS",
                " Both^Q17(1) and Q18(1)^NS",
                " Either^Q17(1) or Q18(1)^NS",
                " Neither^Q17(2,3) and Q18(2,3)^NS",
            ],
        )
        self.assertIn("Q17-Q18. Summary Table - Candidate Communication", summary.header)

        # Different wording (not the same question asked per candidate) gets no summary.
        other = ad_question("18", "Rosa DeLauro")
        other.title = "Have you seen any ads online recently about Rosa DeLauro?"
        self.assertEqual(
            [
                t.table_id
                for t in build_tables([ad_question("17", "Janelle Stelson"), other], [])
                if t.table_id.startswith("TQ1")
            ],
            ["TQ17^9001", "TQ18^9002"],
        )

    def test_motivation_to_vote_nets_total_and_extremely_motivated(self) -> None:
        motivation = Question(
            qid="3",
            qnum="3",
            title="Please rate your level of motivation to vote on a scale from zero to ten.",
            options=[ResponseOption(str(v), str(v)) for v in range(0, 11)] + [ResponseOption("11", "(Don't know)")],
        )

        table = next(
            t for t in build_tables([motivation], [rule_motivation_to_vote]) if t.table_id.startswith("TQ3^")
        )

        self.assertEqual(
            table.lines[-3:],
            [
                " ^ ^NS,DV",
                " TOTAL MOTIVATED (6-10)^(6-10)^NS",
                " EXTREMELY MOTIVATED (10)^(10)^NS",
            ],
        )

    def test_candidate_battery_header_gets_double_spaces_between_sentences(self) -> None:
        q = Question(
            qid="16a",
            qnum="16",
            title="Now you are going to hear some reasons to vote against Eric Conroy.",
            item_text=(
                "a. [TRUMP - SPLIT C] Conroy called himself the MAGA candidate and is endorsed by "
                "Donald Trump. He supported Trump's plan. Conroy will be a rubberstamp."
            ),
            options=[
                ResponseOption("1", "Much less likely"),
                ResponseOption("2", "Somewhat less likely"),
                ResponseOption("3", "No difference"),
                ResponseOption("4", "More likely"),
                ResponseOption("5", "Not true"),
                ResponseOption("6", "(Don't know)"),
            ],
        )
        setattr(q, "_stem_common", True)
        table = default_table(q, "TQ16a^9024")

        rule_candidate_battery_header(table, q)

        self.assertIn("Donald Trump.  He supported", table.header)
        self.assertIn("plan.  Conroy will", table.header)
        self.assertNotIn("Q16a.  Conroy", table.header)

    def test_local_mood_scale_gets_positive_negative_summary_lines(self) -> None:
        q = Question(
            qid="4",
            qnum="4",
            title="And how do you feel about the way things are going in Providence today?",
            options=[
                ResponseOption("1", "Enthusiastic"),
                ResponseOption("2", "Satisfied, but not enthusiastic"),
                ResponseOption("3", "Dissatisfied, but not angry"),
                ResponseOption("4", "Angry"),
                ResponseOption("5", "(Don't know)"),
            ],
        )
        table = default_table(q, "TQ4^9004")

        rule_country_mood_summary(table, q)

        self.assertIn(" TOTAL POSITIVE^(1,2)^NS", table.lines)
        self.assertIn(" TOTAL NEGATIVE^(3,4)^NS", table.lines)

    def test_digital_and_mail_questions_get_communication_summary(self) -> None:
        q14 = Question(
            qid="14",
            qnum="14",
            title=(
                "In the last few weeks, have you seen any ads on television, your phone, "
                "or your computer about Brett Smiley?"
            ),
            options=[
                ResponseOption("1", "Yes"),
                ResponseOption("2", "No"),
                ResponseOption("3", "(Don't know)"),
            ],
        )
        q15 = Question(
            qid="15",
            qnum="15",
            title="In the last few weeks, have you gotten anything in the mail about Brett Smiley?",
            options=[
                ResponseOption("1", "Yes"),
                ResponseOption("2", "No"),
                ResponseOption("3", "(Don't know)"),
            ],
        )

        tables = build_tables([q14, q15], [])
        summary = next(t for t in tables if t.header == "Summary Table - Smiley Communication")

        self.assertTrue(summary.table_id.startswith("TQ15sum^"))
        self.assertEqual(summary.banner, "OV,OI,O%,BR,RV,S2,P0,SA,SP")
        self.assertEqual(
            summary.lines,
            [
                " TOTAL ANSWERING^TN^1",
                " Digital^Q14(1)^NS",
                " Mail^Q15(1)^NS",
                " Any^Q14(1) OR Q15(1)^NS",
                " None^NOT Q14(1) AND NOT Q15(1)^NS",
            ],
        )

    def test_four_support_attack_questions_get_candidate_communication_summary(self) -> None:
        def communication_question(qid: str, direction: str, candidate: str) -> Question:
            return Question(
                qid=qid,
                qnum=qid,
                title=(
                    "In the last few weeks, have you seen any ads on television, gotten "
                    "anything in the mail, or seen an ad on your computer or phone "
                    f"{direction} {candidate}?"
                ),
                options=[
                    ResponseOption("1", "Yes"),
                    ResponseOption("2", "No"),
                    ResponseOption("3", "(Don't know)"),
                ],
            )

        questions = [
            communication_question("19", "supporting", "Johnny Garcia"),
            communication_question("20", "attacking", "Johnny Garcia"),
            communication_question("21", "supporting", "Carlos De La Cruz"),
            communication_question("22", "attacking", "Carlos De La Cruz"),
        ]

        tables = build_tables(questions, [])
        summary = next(
            table
            for table in tables
            if table.header == "Q19-Q22. Summary Table - Candidate Communication"
        )

        self.assertTrue(summary.table_id.startswith("TQ19-Q22^"))
        self.assertEqual(summary.banner, "OV,OI,O%,BR,RV,S2,P0,SA,SP")
        self.assertEqual(
            summary.lines,
            [
                " TOTAL ANSWERING^TN^1",
                " GARCIA^ ^NS,DV",
                " Supporting^Q19(1)^NS",
                " Attacking^Q20(1)^NS",
                " Both^Q19(1) AND Q20(1)^NS",
                " Either^Q19(1) OR Q20(1)^NS",
                " Neither^Q19(2,3) AND Q20(2,3)^NS",
                " ^ ^NS,DV",
                " DE LA CRUZ^ ^NS,DV",
                " Supporting^Q21(1)^NS",
                " Attacking^Q22(1)^NS",
                " Both^Q21(1) AND Q22(1)^NS",
                " Either^Q21(1) OR Q22(1)^NS",
                " Neither^Q21(2,3) AND Q22(2,3)^NS",
                " ^ ^NS,DV",
                " BOTH CANDIDATES^ ^NS,DV",
                " Supporting^Q21(1) AND Q19(1)^NS",
                " Attacking^Q22(1) AND Q20(1)^NS",
                " Both^{Q21(1) AND Q22(1)} AND {Q19(1) AND Q20(1)}^NS",
                " Any^Q21(1) OR Q22(1) OR Q19(1) OR Q20(1)^NS",
                " None^Q19(2,3) AND Q20(2,3) AND Q21(2,3) AND Q22(2,3)^NS",
                " hide^Q21(1-3)^HR,NS",
            ],
        )

    def test_candidate_communication_summary_requires_two_complete_candidate_pairs(self) -> None:
        def q(qid: str, direction: str, target: str) -> Question:
            return Question(
                qid=qid,
                qnum=qid,
                title=f"Have you seen any ads supporting {target}?".replace(
                    "supporting", direction
                ),
                options=[
                    ResponseOption("1", "Yes"),
                    ResponseOption("2", "No"),
                    ResponseOption("3", "(Don't know)"),
                ],
            )

        tables = build_tables(
            [
                q("19", "supporting", "Johnny Garcia"),
                q("20", "attacking", "Johnny Garcia"),
                q("21", "supporting", "Johnny Garcia"),
                q("22", "attacking", "Carlos De La Cruz"),
            ],
            [],
        )

        self.assertFalse(
            any("Candidate Communication" in table.header for table in tables)
        )

    def test_second_choice_question_appends_first_choice_combo_sections(self) -> None:
        q5 = Question(
            qid="5",
            qnum="5",
            title="Democratic Primary Vote for Governor",
            options=[
                ResponseOption("1", "Rodriguez"),
                ResponseOption("2", "(Lean Rodriguez)"),
                ResponseOption("3", "Barnes"),
                ResponseOption("4", "(Lean Barnes)"),
                ResponseOption("5", "Brennan"),
                ResponseOption("6", "(Lean Brennan)"),
                ResponseOption("7", "Crowley"),
                ResponseOption("8", "(Lean Crowley)"),
                ResponseOption("9", "Hong"),
                ResponseOption("10", "(Lean Hong)"),
                ResponseOption("13", "Roys"),
                ResponseOption("14", "(Lean Roys)"),
                ResponseOption("16", "(Undecided)"),
            ],
        )
        q6 = Question(
            qid="6",
            qnum="6",
            title=(
                "Sometimes the field of candidates changes. If your first-choice candidate "
                "was not available, who would be your second choice in the Democratic primary "
                "for Governor?"
            ),
            options=[
                ResponseOption("1", "Rodriguez"),
                ResponseOption("2", "Barnes"),
                ResponseOption("3", "Brennan"),
                ResponseOption("4", "Crowley"),
                ResponseOption("5", "Hong"),
                ResponseOption("7", "Roys"),
                ResponseOption("8", "No second choice"),
            ],
        )

        tables = build_tables([q5, q6], [])
        table = next(t for t in tables if t.table_id.startswith("TQ6^"))

        self.assertIn(" RODRIGUEZ VOTERS^Q5(1,2)^NS,SK", table.lines)
        self.assertIn(" Barnes^Q6(2) AND Q5(1,2)^NS", table.lines)
        self.assertIn(" Roys^Q6(7) AND Q5(1,2)^NS", table.lines)
        self.assertIn(" No second choice^Q6(8) AND Q5(1,2)^NS", table.lines)
        self.assertNotIn(" Rodriguez^Q6(1) AND Q5(1,2)^NS", table.lines)
        self.assertIn(" BARNES VOTERS^Q5(3,4)^NS,SK", table.lines)
        self.assertIn(" Rodriguez^Q6(1) AND Q5(3,4)^NS", table.lines)
        self.assertNotIn(" Barnes^Q6(2) AND Q5(3,4)^NS", table.lines)
        self.assertIn(" ROYS VOTERS^Q5(13,14)^NS,SK", table.lines)
        self.assertIn(" Hong^Q6(5) AND Q5(13,14)^NS", table.lines)
        self.assertNotIn(" Roys^Q6(7) AND Q5(13,14)^NS", table.lines)

    def test_second_choice_question_matches_choice_from_q_instruction_and_name_variants(self) -> None:
        q15 = Question(
            qid="15",
            qnum="15",
            title=(
                "Thinking again, if the Democratic primary for Attorney General was held today "
                "and the candidates were: Kim Ahern Keith Hoffmann Jason Knight Joe Solomon Junior "
                "for whom would you vote? well, toward whom do you lean?"
            ),
            options=[
                ResponseOption("1", "Ahern"),
                ResponseOption("2", "(Lean Ahern)"),
                ResponseOption("3", "Hoffmann"),
                ResponseOption("4", "(Lean Hoffmann)"),
                ResponseOption("5", "Knight"),
                ResponseOption("6", "(Lean Knight)"),
                ResponseOption("7", "Solomon"),
                ResponseOption("8", "(Lean Solomon)"),
                ResponseOption("9", "(Undecided)"),
            ],
        )
        q16 = Question(
            qid="16",
            qnum="16",
            title="And who would be your second choice in the Democratic primary for Attorney General?",
            instructions=["[IF Q15=1-8]", "[RANDOMIZE, DO NOT READ CHOICE FROM Q15]"],
            options=[
                ResponseOption("1", "Kim Ahern"),
                ResponseOption("2", "Keith Hoffman"),
                ResponseOption("3", "Jason Knight"),
                ResponseOption("4", "Joe Solomon"),
                ResponseOption("8", "(Undecided)"),
            ],
        )

        tables = build_tables([q15, q16], [])
        table = next(t for t in tables if t.table_id.startswith("TQ16^"))

        self.assertIn(" AHERN VOTERS^Q15(1,2)^NS,SK", table.lines)
        self.assertIn(" Keith Hoffman^Q16(2) AND Q15(1,2)^NS", table.lines)
        self.assertNotIn(" Kim Ahern^Q16(1) AND Q15(1,2)^NS", table.lines)
        self.assertIn(" HOFFMANN VOTERS^Q15(3,4)^NS,SK", table.lines)
        self.assertIn(" Kim Ahern^Q16(1) AND Q15(3,4)^NS", table.lines)
        self.assertNotIn(" Keith Hoffman^Q16(2) AND Q15(3,4)^NS", table.lines)
        self.assertIn(" SOLOMON VOTERS^Q15(7,8)^NS,SK", table.lines)
        self.assertIn(" (Undecided)^Q16(8) AND Q15(7,8)^NS", table.lines)

    def test_standalone_party_registration_uses_party_on_file_rows(self) -> None:
        registration = Question(
            qid="1",
            qnum="1",
            title="How are you registered to vote?",
            options=[
                ResponseOption("1", "Democrat"),
                ResponseOption("2", "Republican"),
                ResponseOption("3", "Independent"),
                ResponseOption("4", "Another party"),
                ResponseOption("TERMINATE", "(Don't know)"),
            ],
            question_type="party_registration",
        )

        tables = build_tables([registration], [rule_party_on_file])

        self.assertEqual(tables[0].table_id, "TQ1^9001")
        self.assertEqual(tables[0].header, "Q1. Party Registration")
        self.assertEqual(
            tables[0].lines,
            [
                " TOTAL ANSWERING^TN^1",
                " Democrat^Q1(1)^NS",
                " Republican^(2)^NS",
                " Independent^(3)^NS",
                " Another party^(4)^NS",
                " (Don't know)^(5)^NS,SK",
                " ^ ^NS,DV",
                " PARTY ON FILE^ ^NS,DV",
                " Democrat^party(Democrat)^NS",
                " Republican^(Republican)^NS",
                " Independent^(Unaffiliated,Other)^NS",
            ],
        )

    def test_party_registration_with_routed_leaner_does_not_use_standalone_rows(self) -> None:
        registration = Question(
            qid="1",
            qnum="1",
            title="How are you registered to vote?",
            options=[
                ResponseOption("1", "Democrat"),
                ResponseOption("2", "Republican"),
                ResponseOption("3", "Independent"),
                ResponseOption("4", "Another party"),
                ResponseOption("TERMINATE", "(Don't know)"),
            ],
            question_type="party_registration",
        )
        leaner = Question(
            qid="2",
            qnum="2",
            title="Which party do you lean toward?",
            instructions=["[IF Q1=3,4]"],
            options=[
                ResponseOption("1", "Democratic Party"),
                ResponseOption("2", "Republican Party"),
                ResponseOption("3", "Neither"),
            ],
            question_type="party_leaner",
        )

        tables = build_tables([registration, leaner], [rule_party_on_file])
        registration_table = next(table for table in tables if table.table_id.startswith("TQ1^"))

        self.assertFalse(any("PARTY ON FILE" in line for line in registration_table.lines))

    def test_standard_pid_sequence_supports_later_consecutive_question_numbers(self) -> None:
        party_id = Question(
            qid="104",
            qnum="104",
            title=(
                "When it comes to politics, do you generally consider yourself to be a "
                "Democrat, a Republican, or an Independent?"
            ),
            options=[
                ResponseOption("1", "Democrat"),
                ResponseOption("2", "Independent"),
                ResponseOption("3", "Republican"),
                ResponseOption("4", "(Don't know)"),
            ],
            question_type="party_id",
        )
        strength = Question(
            qid="105",
            qnum="105",
            title="Do you consider yourself to be a strong or a not very strong?",
            instructions=["[IF Q104=1,3]", "[Democrat/Republican]"],
            options=[
                ResponseOption("1", "Strong"),
                ResponseOption("2", "Not very strong"),
                ResponseOption("3", "(Don't know)"),
            ],
            question_type="party_strength",
        )
        leaner = Question(
            qid="106",
            qnum="106",
            title=(
                "Do you consider yourself closer to the Democratic party or the "
                "Republican party?"
            ),
            instructions=["[IF Q104=2,4]"],
            options=[
                ResponseOption("1", "Democratic party"),
                ResponseOption("2", "Republican party"),
                ResponseOption("3", "(Neither)"),
                ResponseOption("4", "(Don't know)"),
            ],
            question_type="party_leaner",
        )

        tables = build_tables([party_id, strength, leaner], [])
        pid_table = tables[0]

        self.assertEqual(pid_table.table_id, "TQ104-106^9001")
        self.assertEqual(pid_table.header, "Q104. Party Identification")
        self.assertIn(" TOTAL WITH LEANS^ ^NS,DV", pid_table.lines)
        self.assertIn(" Democrat^(1-3)^NS", pid_table.lines)
        self.assertIn(" TOTAL WITHOUT LEANS^ ^NS,DV", pid_table.lines)
        self.assertIn(" Republican^(6,7)^NS", pid_table.lines)
        self.assertFalse(any(table.table_id.startswith("TQ105^") for table in tables))
        self.assertFalse(any(table.table_id.startswith("TQ106^") for table in tables))

    def test_partial_branch_pid_splits_independent_and_another_party(self) -> None:
        q1 = Question(
            qid="1",
            qnum="1",
            title="Party registration",
            options=[
                ResponseOption("1", "Democrat"),
                ResponseOption("2", "Independent"),
                ResponseOption("3", "Republican"),
                ResponseOption("4", "Another party"),
            ],
        )
        q2 = Question(
            qid="2",
            qnum="2",
            title="Democratic strength",
            instructions=["[IF Q1=1]"],
            options=[
                ResponseOption("1", "Strong Democrat"),
                ResponseOption("2", "Not so strong Democrat"),
            ],
        )
        q3 = Question(
            qid="3",
            qnum="3",
            title="Party lean",
            instructions=["[IF Q1=2,4]"],
            options=[
                ResponseOption("1", "Democratic Party"),
                ResponseOption("TERMINATE", "Republican Party"),
                ResponseOption("3", "Neither"),
            ],
        )

        table, _ = build_branch_pid_summary_partial(q1, q2, q3, 9003)

        self.assertEqual(table.header, "Q1/Q2/Q3. Party Identification")
        self.assertIn(" Weak Democrat^Q2(2)^NS", table.lines)
        self.assertIn(" Ind/Lean Democrat^Q3(1)^NS", table.lines)
        self.assertIn(" Independent^Q1(2) AND Q3(3)^NS", table.lines)
        self.assertIn(" Another Party^Q1(4) AND Q3(3)^NS", table.lines)
        self.assertIn(" Ind/Lean Republican^Q3(2)^NS,SK", table.lines)
        self.assertIn(" Republican^Q1(3)^NS", table.lines)
        self.assertNotIn(" Not so strong Democrat^Q2(2)^NS", table.lines)
        self.assertNotIn(" Closer to Democratic Party^Q3(1)^NS", table.lines)
        self.assertNotIn(" Neither^Q3(3)^NS", table.lines)

    def test_full_additive_branch_pid_uses_canonical_labels(self) -> None:
        q1 = Question(
            qid="1",
            qnum="1",
            title="Party registration",
            options=[
                ResponseOption("1", "Democrat"),
                ResponseOption("2", "Independent"),
                ResponseOption("3", "Republican"),
                ResponseOption("4", "Another party"),
            ],
        )
        q2 = Question(
            qid="2",
            qnum="2",
            title="Democratic strength",
            instructions=["[IF Q1=1]"],
            options=[
                ResponseOption("1", "Strong Democrat"),
                ResponseOption("2", "Not so strong Democrat"),
            ],
        )
        q3 = Question(
            qid="3",
            qnum="3",
            title="Republican strength",
            instructions=["[IF Q1=3]"],
            options=[
                ResponseOption("1", "Strong Republican"),
                ResponseOption("2", "Not so strong Republican"),
            ],
        )
        q4 = Question(
            qid="4",
            qnum="4",
            title="Party lean",
            instructions=["[IF Q1=2]"],
            options=[
                ResponseOption("1", "Democratic Party"),
                ResponseOption("2", "Republican Party"),
                ResponseOption("3", "Neither"),
            ],
        )

        table, _ = build_branch_pid_summary_full_additive(q1, q2, q3, q4, 9003)

        self.assertIn(" Weak Democrat^Q2(2)^NS", table.lines)
        self.assertIn(" Ind/Lean Democrat^Q4(1)^NS", table.lines)
        self.assertIn(" Independent^Q4(3)^NS", table.lines)
        self.assertIn(" Ind/Lean Republican^Q4(2)^NS", table.lines)
        self.assertIn(" Weak Republican^Q3(2)^NS", table.lines)
        self.assertIn(" Strong Republican^Q3(1)^NS", table.lines)
        self.assertIn(" Another Party^Q1(4)^NS", table.lines)

    def test_favorability_0_10_uses_cant_rate_then_never_heard(self) -> None:
        q = Question(
            qid="7a",
            qnum="7",
            title="favorability battery",
            item_text="a. Donald Trump",
            options=[ResponseOption(str(i), str(i)) for i in range(11)]
            + [
                ResponseOption("11", "Can't rate"),
                ResponseOption("12", "Never heard"),
            ],
            question_type="favorability_0_10",
            question_group="favorability",
            classification_groups=["favorability"],
        )
        table = Table(table_id="TQ7a^9009", banner="", header="", lines=[])

        rule_favorability_0_10(table, q)

        self.assertIn(" Can't rate^(11)^NS", table.lines)
        self.assertIn(" Never heard^(12)^NS", table.lines)
        self.assertNotIn(" Never heard^(11)^NS", table.lines)
        self.assertNotIn(" Don't know^(12)^NS", table.lines)

    def test_favorability_0_10_battery_gets_no_summary_table(self) -> None:
        # Analysts deleted the former "Extremely Unfavorable (0)" summary from every finished job.
        def fav_item(qid: str, item_text: str) -> Question:
            return Question(
                qid=qid,
                qnum="7",
                title="Now, please read a list of public figures and organizations and select whether you have a favorable or unfavorable opinion of each person or group using a scale that runs from 0 to 10.",
                item_text=item_text,
                options=[ResponseOption(str(i), str(i)) for i in range(11)]
                + [
                    ResponseOption("11", "Can't rate"),
                    ResponseOption("12", "Never heard"),
                ],
                question_type="favorability_0_10",
                question_group="favorability",
                classification_groups=["favorability"],
            )

        items = [
            fav_item("7a", "a. Donald Trump"),
            fav_item("7d", "d. Immigration and Customs Enforcement or ICE"),
            fav_item("7e", "e. The National Rifle Association or NRA"),
            fav_item("7l", "l. The cryptocurrency industry"),
        ]

        tables, idx = build_battery_summary_tables("7", items, 9128)

        self.assertEqual(tables, [])
        self.assertEqual(idx, 9128)

    def test_describes_well_battery_gets_summary_tables(self) -> None:
        def item(qid: str, item_text: str) -> Question:
            return Question(
                qid=qid,
                qnum="15",
                title=(
                    "Please tell me how well it describes Brett Smiley on a 1 to 5 scale, "
                    "where 5 means it describes him extremely well and 1 means that it does not describe him at all."
                ),
                item_text=item_text,
                options=[
                    ResponseOption("1", "1 - Not at all"),
                    ResponseOption("2", "2"),
                    ResponseOption("3", "3"),
                    ResponseOption("4", "4"),
                    ResponseOption("5", "5 - Extremely well"),
                    ResponseOption("6", "(Don't know)"),
                ],
                question_type="candidate_trait_well_4pt",
            )

        tables, _ = build_battery_summary_tables(
            "15",
            [
                item("15a", "a. Cares about people like you"),
                item("15b", "b. Shares your values"),
            ],
            9016,
        )

        self.assertEqual(len(tables), 3)
        self.assertEqual(tables[0].header, "Q15. Summary Table - Extremely Well")
        self.assertIn(" a. Cares about people like you^Q15a(5)^NS", tables[0].lines)
        self.assertEqual(tables[1].header, "Q15. Summary Table - Total Well")
        self.assertIn(" b. Shares your values^Q15b(4,5)^NS", tables[1].lines)
        self.assertEqual(tables[2].header, "Q15. Summary Table - Total Well minus Not Well")
        self.assertIn(" a. Cares about people like you^CALC V1 - V3^NS", tables[2].lines)
        self.assertEqual(tables[2].lines[-1], " ^Q15a(1-5)^HR,NS")

    def test_four_point_describes_well_battery_gets_summary_tables(self) -> None:
        def item(qid: str, item_text: str) -> Question:
            return Question(
                qid=qid,
                qnum="15",
                title=(
                    "Now you will hear some descriptions and I'd like to know how well you think each one "
                    "describes Frank Mrvan.  Here's the first one.  Does that describe him very well, "
                    "somewhat well, or not well?"
                ),
                item_text=item_text,
                options=[
                    ResponseOption("1", "1"),
                    ResponseOption("2", "2"),
                    ResponseOption("3", "3"),
                    ResponseOption("4", "4"),
                ],
            )

        q1 = item("15a", "a. Works hard for the people of the district")
        q2 = item("15b", "b. Stays in touch with the people")
        tables, _ = build_battery_summary_tables("15", [q1, q2], 9026)

        self.assertEqual(len(tables), 3)
        self.assertEqual(tables[0].header, "Q15. Summary Table - Very Well")
        self.assertIn(" a. Works hard for the people of the district^Q15a(1)^NS", tables[0].lines)
        self.assertEqual(tables[1].header, "Q15. Summary Table - Total Well")
        self.assertIn(" b. Stays in touch with the people^Q15b(1,2)^NS", tables[1].lines)
        self.assertEqual(tables[2].header, "Q15. Summary Table - Total Well minus Not Well")
        self.assertIn(" a. Works hard for the people of the district^Q15a(3)^HR,NS", tables[2].lines)
        self.assertEqual(tables[2].lines[-1], " ^Q15a(1-3)^HR,NS")

    def test_four_point_describes_well_item_renders_labels(self) -> None:
        q = Question(
            qid="15a",
            qnum="15",
            title=(
                "Now you will hear some descriptions and I'd like to know how well you think each one "
                "describes Frank Mrvan.  Does that describe him very well, somewhat well, or not well?"
            ),
            item_text="a. Works hard for the people of the district",
            options=[
                ResponseOption("1", "1"),
                ResponseOption("2", "2"),
                ResponseOption("3", "3"),
                ResponseOption("4", "4"),
            ],
        )
        table = default_table(q, "TQ15a^9021")

        rule_describes_well_5pt(table, q)

        self.assertEqual(table.header, "Q15a. Describes Mrvan - Works hard for the people of the district")
        self.assertIn(" Very well^Q15a(1)^NS", table.lines)
        self.assertIn(" Somewhat well^(2)^NS", table.lines)
        self.assertIn(" Not well^(3)^NS", table.lines)
        self.assertIn(" (Don't know)^(4)^NS", table.lines)
        self.assertIn(" TOTAL WELL^(1-2)^NS", table.lines)

    def test_compact_describes_well_matrix_expands_to_items(self) -> None:
        survey = {
            "elements": [
                {
                    "type": "question",
                    "qnum": "12",
                    "qid": "12",
                    "text": (
                        "Please tell me how well it describes Brett Smiley on a 1 to 5 scale, "
                        "where 5 means it describes him extremely well and 1 means that it does not describe him at all."
                    ),
                    "response_options": [
                        {"value": "1", "text": "Cares about people like you"},
                        {"value": "3", "text": "2"},
                        {"value": "6", "text": "4 5"},
                        {"value": "1", "text": "Shares your values"},
                        {"value": "3", "text": "2"},
                        {"value": "6", "text": "4 5"},
                    ],
                    "question_type": "candidate_trait_well_4pt",
                }
            ]
        }

        questions = parse_survey(survey)
        self.assertEqual([q.qid for q in questions], ["12a", "12b"])
        self.assertEqual(questions[0].item_text, "a. Cares about people like you")
        self.assertEqual([opt.value for opt in questions[0].options], ["1", "2", "3", "4", "5", "6"])

    def test_more_less_favorability_5pt_with_not_true_gets_total_lines(self) -> None:
        q = Question(
            qid="17a",
            qnum="17",
            title="More or less favorable battery item",
            options=[
                ResponseOption("1", "Much more favorable"),
                ResponseOption("2", "Somewhat more favorable"),
                ResponseOption("3", "Somewhat less favorable"),
                ResponseOption("4", "Much less favorable"),
                ResponseOption("5", "Not true"),
            ],
        )
        table = Table(table_id="TQ17a^9031", banner="", header="", lines=[])

        rule_more_less_favorability_4pt(table, q)

        self.assertIn(" Not true^(5)^NS", table.lines)
        self.assertIn(" TOTAL MORE FAVORABLE^(1,2)^NS", table.lines)
        self.assertIn(" TOTAL LESS FAVORABLE^(3,4)^NS", table.lines)

    def test_more_likely_battery_with_not_true_before_less_likely_gets_total_line(self) -> None:
        q = Question(
            qid="16a",
            qnum="16",
            title="Now, you will read a little more about one of the candidates for mayor.",
            item_text="a. [SERVICES] Smiley is improving city services",
            options=[
                ResponseOption("1", "Much more likely"),
                ResponseOption("2", "Somewhat more likely"),
                ResponseOption("3", "No difference"),
                ResponseOption("4", "Not true"),
                ResponseOption("5", "Less likely"),
                ResponseOption("6", "(Don't know)"),
            ],
        )
        table = default_table(q, "TQ16a^9040")

        rule_persuasion_summary(table, q)

        self.assertIn(" Much more likely^Q16a(1)^NS", table.lines)
        self.assertIn(" Somewhat more likely^(2)^NS", table.lines)
        self.assertIn(" No difference^(3)^NS", table.lines)
        self.assertIn(" Not true^(4)^NS", table.lines)
        self.assertIn(" Less likely^(5)^NS", table.lines)
        self.assertIn(" TOTAL MORE LIKELY^(1-2)^NS", table.lines)

    def test_more_likely_battery_summary_uses_bare_less_likely_as_opposite(self) -> None:
        def item(qid: str, item_text: str) -> Question:
            return Question(
                qid=qid,
                qnum="16",
                title=(
                    "Now, you will read a little more about one of the candidates for mayor. "
                    "For each one, please select if that statement makes you much more likely to vote for Brett Smiley "
                    "or somewhat more likely to vote for him."
                ),
                item_text=item_text,
                options=[
                    ResponseOption("1", "Much more likely"),
                    ResponseOption("2", "Somewhat more likely"),
                    ResponseOption("3", "No difference"),
                    ResponseOption("4", "Not true"),
                    ResponseOption("5", "Less likely"),
                    ResponseOption("6", "(Don't know)"),
                ],
            )

        tables, _ = build_battery_summary_tables(
            "16",
            [
                item("16a", "a. [SERVICES] Smiley is improving city services"),
                item("16b", "b. [SAFETY] Smiley is improving public safety"),
            ],
            9039,
        )

        self.assertEqual(len(tables), 3)
        self.assertTrue(all(t.banner == LIKELY_SUMMARY_BANNER for t in tables))
        self.assertEqual(tables[0].header, "Q16. Summary Table - Smiley Much More Likely")
        self.assertIn(" a. Services^Q16a(1)^NS", tables[0].lines)
        self.assertEqual(tables[1].header, "Q16. Summary Table - Smiley Total More Likely")
        self.assertIn(" a. Services^Q16a(1,2)^NS", tables[1].lines)
        self.assertEqual(tables[2].header, "Q16. Summary Table - Smiley Total More Likely minus Less Likely")
        self.assertIn(" a. Services^Q16a(5)^HR,NS", tables[2].lines)

    def test_numeric_placeholder_more_likely_battery_gets_summary_tables(self) -> None:
        def item(qid: str, item_text: str) -> Question:
            return Question(
                qid=qid,
                qnum="19",
                title=(
                    "For each, please tell me if that statement makes you much more likely to vote for "
                    "Frank Mrvan, somewhat more likely to vote for him, or whether the statement makes "
                    "no difference to you either way."
                ),
                item_text=item_text,
                options=[
                    ResponseOption("1", "1"),
                    ResponseOption("2", "2"),
                    ResponseOption("3", "3"),
                    ResponseOption("4", "4"),
                    ResponseOption("5", "5"),
                ],
            )

        q1 = item("19a", "a. [INFRASTRUCTURE] Mrvan helped pass infrastructure projects along the Calumet [CAL-you-MET] river")
        q2 = item("19b", "b. [STEEL] Mrvan is endorsed by the United Steelworkers")

        table = default_table(q1, "TQ19a^9033")
        rule_persuasion_summary(table, q1)
        self.assertIn(" Much more likely^Q19a(1)^NS", table.lines)
        self.assertIn(" Somewhat more likely^(2)^NS", table.lines)
        self.assertIn(" No difference^(3)^NS", table.lines)
        self.assertIn(" Less likely^(4)^NS", table.lines)
        self.assertIn(" (Don't know)^(5)^NS", table.lines)
        self.assertIn(" TOTAL MORE LIKELY^(1-2)^NS", table.lines)

        tables, _ = build_battery_summary_tables("19", [q1, q2], 9038)
        self.assertEqual(len(tables), 3)
        self.assertTrue(all(t.banner == LIKELY_SUMMARY_BANNER for t in tables))
        self.assertEqual(tables[0].header, "Q19. Summary Table - Mrvan Much More Likely")
        self.assertIn(" a. Infrastructure^Q19a(1)^NS", tables[0].lines)
        self.assertEqual(tables[1].header, "Q19. Summary Table - Mrvan Total More Likely")
        self.assertIn(" b. Steel^Q19b(1,2)^NS", tables[1].lines)
        self.assertEqual(tables[2].header, "Q19. Summary Table - Mrvan Total More Likely minus Less Likely")
        self.assertIn(" a. Infrastructure^Q19a(4)^HR,NS", tables[2].lines)
        self.assertEqual(tables[2].lines[-1], " ^Q19a(1-4)^HR,NS")

    def test_symmetric_six_code_more_less_likely_battery_gets_tables_and_summaries(self) -> None:
        def item(qid: str, item_text: str) -> Question:
            return Question(
                qid=qid,
                qnum="16",
                title=(
                    "For each one, tell me if that statement makes you much more likely, "
                    "somewhat more likely, somewhat less likely, or much less likely to vote for Bridgford.  "
                    "MUCH SMWT MORE MORE DIFF] LESS LESS"
                ),
                item_text=item_text,
                options=[ResponseOption(str(i), str(i)) for i in range(1, 7)],
                question_type="numeric_scale_placeholder",
            )

        items = [
            item("16a", "a. [INDY] Bridgford is independent"),
            item("16b", "b. [GAZA] Bridgford opposes the war"),
        ]
        table = default_table(items[0], "TQ16a^9024")

        rule_persuasion_summary(table, items[0])
        summaries, _ = build_battery_summary_tables("16", items, 9025)

        self.assertEqual(
            table.lines,
            [
                " TOTAL ANSWERING^TN^1",
                " Much more likely^Q16a(1)^NS",
                " Somewhat more likely^(2)^NS",
                " No difference^(3)^NS",
                " Somewhat less likely^(4)^NS",
                " Much less likely^(5)^NS",
                " (Don't know)^(6)^NS",
                " ^ ^NS,DV",
                " TOTAL MORE LIKELY^(1-2)^NS",
                " TOTAL LESS LIKELY^(4-5)^NS",
            ],
        )
        self.assertEqual(len(summaries), 3)
        self.assertTrue(all(table.banner == RANKED_SUMMARY_BANNER for table in summaries))
        self.assertEqual(summaries[0].header, "Q16. Summary Table - Bridgford Much More Likely")
        self.assertEqual(summaries[1].header, "Q16. Summary Table - Bridgford Total More Likely")
        self.assertEqual(
            summaries[2].header,
            "Q16. Summary Table - Bridgford Total More Likely minus Less Likely",
        )
        self.assertIn(" a. Indy^Q16a(4,5)^HR,NS", summaries[2].lines)

    def test_bracketed_placeholder_no_difference_uses_parentheses(self) -> None:
        bracketed = Question(
            qid="16a",
            qnum="16",
            title=(
                "For each one, tell me if that statement makes you much more likely, "
                "somewhat more likely, somewhat less likely, or much less likely to vote for "
                "Bridgford. MUCH SMWT MORE MORE DIFF] LESS LESS"
            ),
            instructions=["[IF REG DEM]", "[NO SMWT MUCH [RANDOMIZE]", "[DK]"],
            item_text="a. [INDY] Bridgford is independent",
            options=[ResponseOption(str(i), str(i)) for i in range(1, 7)],
            question_type="numeric_scale_placeholder",
        )
        unbracketed = Question(
            qid="17a",
            qnum="17",
            title=(
                "For each one, tell me if that statement makes you much more likely, "
                "somewhat more likely, somewhat less likely, or much less likely to vote for "
                "Bridgford. MUCH SMWT MORE MORE NO DIFF LESS LESS"
            ),
            instructions=["[IF NOT REG DEM]", "[RANDOMIZE]"],
            item_text="a. [INDY] Bridgford is independent",
            options=[ResponseOption(str(i), str(i)) for i in range(1, 7)],
            question_type="numeric_scale_placeholder",
        )

        bracketed_table = default_table(bracketed, "TQ16a^9024")
        unbracketed_table = default_table(unbracketed, "TQ17a^9031")
        rule_persuasion_summary(bracketed_table, bracketed)
        rule_persuasion_summary(unbracketed_table, unbracketed)

        self.assertIn(" (No difference)^(3)^NS", bracketed_table.lines)
        self.assertIn(" No difference^(3)^NS", unbracketed_table.lines)

    def test_battery_summary_bracket_tags_use_sentence_case(self) -> None:
        def item(qid: str, item_text: str, title_extra: str = "") -> Question:
            return Question(
                qid=qid,
                qnum="11",
                title=(
                    "Now, I'd like to tell you a little more about one of the candidates for Congress. "
                    "For each one, please tell me if that statement makes you much more likely to vote for Dorothy McAuliffe, "
                    "somewhat more likely to vote for her, or if the statement makes no difference to you. "
                    f"{title_extra}"
                ),
                item_text=item_text,
                options=[
                    ResponseOption("1", "Much more likely"),
                    ResponseOption("2", "Somewhat more likely"),
                    ResponseOption("3", "No difference"),
                    ResponseOption("4", "Less likely"),
                    ResponseOption("5", "Not true"),
                    ResponseOption("6", "(Don't know)"),
                ],
            )

        tables, _ = build_battery_summary_tables(
            "11",
            [
                item("11a", "a. [HUNGER - SPLIT A] Test item"),
                item("11b", "b. [HEALTH CARE] Another item"),
                item("11c", "c. [ICE - COSTS] Another item", "ICE is mentioned outside the bracket."),
            ],
            9020,
        )

        self.assertIn(" a. Hunger - A^Q11a(1)^NS", tables[0].lines)
        self.assertIn(" b. Health care^Q11b(1)^NS", tables[0].lines)
        self.assertIn(" c. ICE - Costs^Q11c(1)^NS", tables[0].lines)

    def test_less_likely_battery_summary_adds_much_less_minus_not_true_more_likely(self) -> None:
        def item(qid: str, item_text: str) -> Question:
            return Question(
                qid=qid,
                qnum="19",
                title=(
                    "For each one, please tell me if that statement makes you much less likely "
                    "to support Abdul El-Sayed."
                ),
                item_text=item_text,
                options=[
                    ResponseOption("1", "Much less likely"),
                    ResponseOption("2", "Somewhat less likely"),
                    ResponseOption("3", "No difference"),
                    ResponseOption("4", "More likely"),
                    ResponseOption("5", "Not true"),
                    ResponseOption("6", "(Don't know)"),
                ],
            )

        tables, _ = build_battery_summary_tables(
            "19",
            [
                item("19a", "a. [MM - LIAR] Test item"),
                item("19f", "f. [AES - LAWSUIT] Another item"),
            ],
            9044,
        )

        self.assertEqual(len(tables), 4)
        self.assertTrue(all(t.banner == LIKELY_SUMMARY_BANNER for t in tables))
        self.assertEqual(tables[3].header, "Q19. Summary Table - Much Less Likely minus Not True/More Likely")
        self.assertIn(" a. MM - Liar^Q19a(1)^HR,NS", tables[3].lines)
        self.assertIn(" f. AES - Lawsuit^Q19f(4,5)^HR,NS", tables[3].lines)
        self.assertIn(" a. MM - Liar^CALC V1 - V3^NS", tables[3].lines)
        self.assertEqual(tables[3].lines[-1], " ^Q19a(1-5)^HR,NS")

    def test_split_argument_battery_summary_adds_split_conditions_and_combo(self) -> None:
        def item(qid: str, item_text: str) -> Question:
            return Question(
                qid=qid,
                qnum="16",
                title=(
                    "Now you are going to hear some reasons to vote against Eric Conroy. "
                    "After each one, tell me if that statement makes you much less likely "
                    "to vote for him, somewhat less likely to vote for him, or whether the "
                    "statement makes no difference to you either way."
                ),
                item_text=item_text,
                options=[
                    ResponseOption("1", "Much less likely"),
                    ResponseOption("2", "Somewhat less likely"),
                    ResponseOption("3", "No difference"),
                    ResponseOption("4", "More likely"),
                    ResponseOption("5", "Not true"),
                    ResponseOption("6", "(Don't know)"),
                ],
            )

        tables, _ = build_battery_summary_tables(
            "16",
            [
                item("16a", "a. [TRUMP - SPLIT C] Conroy called himself the MAGA candidate"),
                item("16b", "b. [GOP - SPLIT D] Conroy is backed by the Republican establishment"),
                item("16c", "c. [OBBB] Conroy supports Trump's economic agenda"),
                item("16d", "d. [HEALTH CARE] Conroy supported policies"),
                item("16e", "e. [TARIFFS] Conroy called Trump's tariffs needed"),
                item("16f", "f. [RICH KID] Conroy says he grew up blue collar"),
                item("16g", "g. [CRYPTO] Conroy's campaign was bankrolled"),
                item("16h", "h. [SURVEILLANCE] Conroy called for more spending"),
                item("16i", "i. [DATA CENTERS] Conroy supports artificial intelligence"),
                item("16j", "j. [SNAP] Conroy supported tax cuts"),
            ],
            9033,
        )

        self.assertIn(" a. Trump - C^Q16a(1) and num_cd(1)^NS,11", tables[0].lines)
        self.assertIn(" b. GOP - D^Q16b(1) and num_cd(2)^NS,12", tables[0].lines)
        self.assertIn(" c. OBBB^Q16c(1)^NS", tables[0].lines)
        self.assertIn(" f. Rich Kid^Q16f(1)^NS", tables[0].lines)
        self.assertIn(" HIDE^num_cd(1)^hr", tables[0].lines)
        self.assertIn(" HIDE^num_cd(2)^hr", tables[0].lines)
        self.assertIn(
            " a/b. Combo^{Q16a(1) and num_cd(1)} OR {Q16b(1) and num_cd(2)}^NS",
            tables[0].lines,
        )
        self.assertIn(" a. Trump - C^Q16a(1,2) and num_cd(1)^NS,11", tables[1].lines)
        self.assertIn(" b. GOP - D^Q16b(1,2) and num_cd(2)^NS,12", tables[1].lines)
        self.assertIn(
            " a/b. Combo^{Q16a(1,2) and num_cd(1)} OR {Q16b(1,2) and num_cd(2)}^NS",
            tables[1].lines,
        )
        self.assertIn(
            " a/b. Combo^{Q16a(1,2) and num_cd(1)} OR {Q16b(1,2) and num_cd(2)}^HR,NS",
            tables[2].lines,
        )
        self.assertIn(" a. Trump - C^Q16a(1,2) and num_cd(1)^HR,NS,11", tables[2].lines)
        self.assertIn(" b. GOP - D^Q16b(1,2) and num_cd(2)^HR,NS,12", tables[2].lines)
        self.assertIn(" HIDE^num_cd(1)^hr", tables[2].lines)
        self.assertIn(" HIDE^num_cd(2)^hr", tables[2].lines)
        self.assertIn(
            " a/b. Combo^{Q16a(4) and num_cd(1)} OR {Q16b(4) and num_cd(2)}^HR,NS",
            tables[2].lines,
        )
        self.assertIn(" a. Trump - C^Q16a(4) and num_cd(1)^HR,NS,11", tables[2].lines)
        self.assertIn(" b. GOP - D^Q16b(4) and num_cd(2)^HR,NS,12", tables[2].lines)
        self.assertIn(" a. Trump - C^CALC V1 - V14^NS", tables[2].lines)
        self.assertIn(" a/b. Combo^CALC V13 - V24^NS", tables[2].lines)
        self.assertIn(
            " a/b. Combo^{Q16a(1) and num_cd(1)} OR {Q16b(1) and num_cd(2)}^HR,NS",
            tables[3].lines,
        )
        self.assertIn(" a. Trump - C^Q16a(1) and num_cd(1)^HR,NS,11", tables[3].lines)
        self.assertIn(
            " a/b. Combo^{Q16a(4,5) and num_cd(1)} OR {Q16b(4,5) and num_cd(2)}^HR,NS",
            tables[3].lines,
        )
        self.assertIn(" a. Trump - C^Q16a(4,5) and num_cd(1)^HR,NS,11", tables[3].lines)
        self.assertIn(" a/b. Combo^CALC V13 - V24^NS", tables[3].lines)

    def test_repeated_split_cycles_create_separate_combo_rows(self) -> None:
        def item(qid: str, item_text: str) -> Question:
            return Question(
                qid=qid,
                qnum="17",
                title=(
                    "For each one, tell me if that statement makes you much more likely, "
                    "somewhat more likely, somewhat less likely, or much less likely to vote for Bridgford."
                ),
                item_text=item_text,
                options=[ResponseOption(str(i), str(i)) for i in range(1, 7)],
                question_type="numeric_scale_placeholder",
            )

        tables, _ = build_battery_summary_tables(
            "17",
            [
                item("17c", "c. [FARM - SPLIT A] Farm message A"),
                item("17d", "d. [FARM - SPLIT B] Farm message B"),
                item("17e", "e. [IRAN - SPLIT A] Iran message A"),
                item("17f", "f. [IRAN - SPLIT B] Iran message B"),
            ],
            9041,
        )

        self.assertIn(
            " c/d. Farm - Combo^{Q17c(1) and num_ab(1)} OR {Q17d(1) and num_ab(2)}^NS",
            tables[0].lines,
        )
        self.assertIn(
            " e/f. Iran - Combo^{Q17e(1) and num_ab(1)} OR {Q17f(1) and num_ab(2)}^NS",
            tables[0].lines,
        )
        self.assertFalse(any("c/d/e/f. Combo" in line for line in tables[0].lines))
        self.assertIn(
            " c/d. Farm - Combo^{Q17c(1,2) and num_ab(1)} OR {Q17d(1,2) and num_ab(2)}^HR,NS",
            tables[2].lines,
        )
        self.assertIn(" c. Farm - A^Q17c(1,2) and num_ab(1)^HR,NS,5", tables[2].lines)
        self.assertIn(" d. Farm - B^Q17d(1,2) and num_ab(2)^HR,NS,6", tables[2].lines)
        self.assertIn(" HIDE^num_ab(1)^hr", tables[2].lines)
        self.assertIn(" HIDE^num_ab(2)^hr", tables[2].lines)
        self.assertIn(
            " c/d. Farm - Combo^{Q17c(4,5) and num_ab(1)} OR {Q17d(4,5) and num_ab(2)}^HR,NS",
            tables[2].lines,
        )
        self.assertIn(" c. Farm - A^Q17c(4,5) and num_ab(1)^HR,NS,5", tables[2].lines)
        self.assertIn(" d. Farm - B^Q17d(4,5) and num_ab(2)^HR,NS,6", tables[2].lines)
        self.assertIn(" c/d. Farm - Combo^CALC V7 - V13^NS", tables[2].lines)
        self.assertIn(" e/f. Iran - Combo^CALC V8 - V14^NS", tables[2].lines)

    def test_vote_against_title_names_less_likely_battery_from_target_last_name(self) -> None:
        q = Question(
            qid="22a",
            qnum="22",
            title=(
                "Now you are going to hear some reasons to vote against Barb Regnitz. "
                "After each one, tell me if that statement makes you much less likely to vote for her."
            ),
            item_text="a. [CHOICE] Regnitz praised Indiana Right to Life",
            options=[
                ResponseOption("1", "Much less likely"),
                ResponseOption("2", "Somewhat less likely"),
                ResponseOption("3", "No difference"),
                ResponseOption("4", "More likely"),
                ResponseOption("5", "Not true"),
                ResponseOption("6", "(Don't know)"),
            ],
        )
        setattr(q, "_stem_common", True)
        table = default_table(q, "TQ22a^9044")

        rule_candidate_battery_header(table, q)

        self.assertEqual(
            table.header,
            "Q22a. Regnitz Less Likely - [CHOICE] Regnitz praised Indiana Right to Life",
        )

    def test_numeric_placeholder_less_likely_battery_gets_labels_and_header(self) -> None:
        q = Question(
            qid="12a",
            qnum="12",
            title=(
                "Now, I'd like to tell you a little more about the candidates for Congress. "
                "After each one, please tell me if that statement makes you much less likely "
                "to vote for them, somewhat less likely to vote for them, or if the statement "
                "makes no difference to you."
            ),
            item_text="a. [ML - WITH GOP] Time and again, Matt Little sided with Republicans",
            options=[
                ResponseOption("1", "1"),
                ResponseOption("2", "2"),
                ResponseOption("3", "3"),
                ResponseOption("4", "4"),
                ResponseOption("5", "5"),
            ],
        )
        setattr(q, "_stem_common", True)
        table = default_table(q, "TQ12a^9025")

        rule_persuasion_summary(table, q)
        rule_candidate_battery_header(table, q)

        self.assertEqual(
            table.header,
            "Q12a. Little Less Likely - [ML - WITH GOP] Time and again, Matt Little sided with Republicans",
        )
        self.assertIn(" Much less likely^Q12a(1)^NS", table.lines)
        self.assertIn(" Somewhat less likely^(2)^NS", table.lines)
        self.assertIn(" No difference^(3)^NS", table.lines)
        self.assertIn(" More likely^(4)^NS", table.lines)
        self.assertIn(" TOTAL LESS LIKELY^(1-2)^NS", table.lines)

    def test_numeric_placeholder_convincing_battery_gets_rows_and_summaries(self) -> None:
        def item(qid: str, item_text: str) -> Question:
            return Question(
                qid=qid,
                qnum="18",
                title=(
                    "For each one, tell me how convincing it is as a reason to side with "
                    "Susie Lee on this issue-very convincing, somewhat convincing, not very "
                    "convincing, or not at all convincing."
                ),
                item_text=item_text,
                options=[ResponseOption(str(value), str(value)) for value in range(1, 6)],
                question_type="numeric_scale_placeholder",
            )

        items = [
            item("18a", "a. [COSTS] Statement about costs"),
            item("18b", "b. [NAZIS] Statement about extremists"),
            item("18c", "c. [STOCKS] Statement about stocks"),
        ]
        item_table = default_table(items[0], "TQ18a^9024")

        rule_convincing_placeholder(item_table, items[0])
        summaries, next_idx = build_battery_summary_tables("18", items, 9026)

        self.assertEqual(
            item_table.lines,
            [
                " TOTAL ANSWERING^TN^1",
                " Very convincing^Q18a(1)^NS",
                " Somewhat convincing^(2)^NS",
                " Not very convincing^(3)^NS",
                " Not at all convincing^(4)^NS",
                " (Don't know)^(5)^NS",
                " ^ ^NS,DV",
                " TOTAL CONVINCING^(1,2)^NS",
                " TOTAL NOT CONVINCING^(3,4)^NS",
            ],
        )
        self.assertEqual(next_idx, 9029)
        self.assertEqual(len(summaries), 3)
        self.assertEqual(summaries[0].header, "Q18. Summary Table - Very Convincing")
        self.assertEqual(summaries[1].header, "Q18. Summary Table - Total Convincing")
        self.assertEqual(
            summaries[2].header,
            "Q18. Summary Table - Total Convincing minus Not Convincing",
        )
        self.assertIn(" a. Costs^Q18a(1)^NS", summaries[0].lines)
        self.assertIn(" b. Nazis^Q18b(1,2)^NS", summaries[1].lines)
        self.assertIn(" c. Stocks^Q18c(3,4)^HR,NS", summaries[2].lines)
        self.assertIn(" c. Stocks^CALC V3 - V6^NS", summaries[2].lines)
        self.assertEqual(summaries[2].lines[-1], " ^Q18a(1-4)^HR,NS")

    def test_six_code_convincing_batteries_use_directional_reversal_and_summaries(self) -> None:
        def item(qid: str, action: str, reversal: str, item_text: str) -> Question:
            return Question(
                qid=qid,
                qnum=qid[:2],
                title=(
                    "For each one, please tell me if that is a very convincing, somewhat convincing, "
                    "not very convincing, or not at all convincing reason for you to "
                    f"{action} that candidate. If it makes you {reversal} to vote for that "
                    "candidate, please say so."
                ),
                item_text=item_text,
                options=[ResponseOption(str(value), str(value)) for value in range(1, 7)],
                question_type="numeric_scale_placeholder",
            )

        support_items = [
            item("16a", "SUPPORT", "LESS likely", "a. Independent school board"),
            item("16b", "SUPPORT", "LESS likely", "b. Stable budget process"),
        ]
        oppose_items = [
            item("17a", "OPPOSE", "MORE likely", "a. Fiscally reckless"),
            item(
                "17b",
                "OPPOSE",
                "MORE likely",
                "b. Billionaire supports AIPAC [AY-pack] organizations",
            ),
        ]

        support_table = default_table(support_items[0], "TQ16a^9031")
        oppose_table = default_table(oppose_items[0], "TQ17a^9039")
        rule_convincing_placeholder(support_table, support_items[0])
        rule_convincing_placeholder(oppose_table, oppose_items[0])
        support_summaries, support_idx = build_battery_summary_tables(
            "16", support_items, 9046
        )
        oppose_summaries, oppose_idx = build_battery_summary_tables(
            "17", oppose_items, support_idx
        )

        self.assertIn(" Less likely^(5)^NS", support_table.lines)
        self.assertIn(" More likely^(5)^NS", oppose_table.lines)
        self.assertIn(" (Don't know)^(6)^NS", support_table.lines)
        self.assertIn(" TOTAL CONVINCING^(1,2)^NS", support_table.lines)
        self.assertNotIn(" TOTAL NOT CONVINCING^(3,4)^NS", support_table.lines)
        self.assertEqual(len(support_summaries), 3)
        self.assertEqual(len(oppose_summaries), 3)
        self.assertEqual(support_idx, 9049)
        self.assertEqual(oppose_idx, 9052)
        self.assertEqual(support_summaries[0].banner, RANKED_SUMMARY_BANNER)
        self.assertIn(
            " a. Independent school board^Q16a(1)^NS",
            support_summaries[0].lines,
        )
        self.assertIn(
            " b. Billionaire supports AIPAC [AY-pack] organizations^Q17b(1,2)^NS",
            oppose_summaries[1].lines,
        )
        self.assertIn(
            " a. Fiscally reckless^Q17a(3,4)^HR,NS",
            oppose_summaries[2].lines,
        )

    def test_six_code_numeric_placeholder_less_likely_battery_gets_labels(self) -> None:
        q = Question(
            qid="23a",
            qnum="23",
            title=(
                "Now I'd like to tell you a little bit about what the critics say about one of the candidates "
                "for Mayor. You will hear about [PAUSE] David Morales. Others will hear about Brett Smiley. "
                "For each one, please tell me if that statement makes you much less likely to vote for that "
                "candidate, somewhat less likely to vote for them, or if the statement makes no difference to you. "
                "If you do not think the statement is true, please just say so."
            ),
            item_text="a. Morales has never worked in city government",
            options=[
                ResponseOption("1", "1"),
                ResponseOption("2", "2"),
                ResponseOption("3", "3"),
                ResponseOption("4", "4"),
                ResponseOption("5", "5"),
                ResponseOption("6", "6"),
            ],
        )
        table = default_table(q, "TQ23a^9050")

        rule_persuasion_summary(table, q)

        self.assertEqual(
            table.lines,
            [
                " TOTAL ANSWERING^TN^1",
                " Much less likely^Q23a(1)^NS",
                " Somewhat less likely^(2)^NS",
                " No difference^(3)^NS",
                " More likely^(4)^NS",
                " Not true^(5)^NS",
                " (Don't know)^(6)^NS",
                " ^ ^NS,DV",
                " TOTAL LESS LIKELY^(1-2)^NS",
            ],
        )

    def test_numeric_placeholder_less_likely_battery_summary_tables(self) -> None:
        def item(qid: str, item_text: str) -> Question:
            q = Question(
                qid=qid,
                qnum="12",
                title=(
                    "Now, I'd like to tell you a little more about the candidates for Congress. "
                    "After each one, please tell me if that statement makes you much less likely "
                    "to vote for them, somewhat less likely to vote for them, or if the statement "
                    "makes no difference to you."
                ),
                item_text=item_text,
                options=[
                    ResponseOption("1", "1"),
                    ResponseOption("2", "2"),
                    ResponseOption("3", "3"),
                    ResponseOption("4", "4"),
                    ResponseOption("5", "5"),
                ],
            )
            setattr(q, "_stem_common", True)
            return q

        tables, _ = build_battery_summary_tables(
            "12",
            [
                item("12a", "a. [ML - WITH GOP] Time and again, Matt Little sided with Republicans"),
                item("12b", "b. [MK - CON] Matt Klein started the conservative Blue Dog Coalition"),
                item("12c", "c. [KB - WEAK] Kaela Berg is running such a weak campaign"),
            ],
            9027,
        )

        self.assertEqual(len(tables), 3)
        self.assertTrue(all(t.banner == LIKELY_SUMMARY_BANNER for t in tables))
        self.assertEqual(tables[0].header, "Q12. Summary Table - Much Less Likely")
        self.assertEqual(tables[1].header, "Q12. Summary Table - Total Less Likely")
        self.assertEqual(tables[2].header, "Q12. Summary Table - Total Less Likely minus More Likely")
        self.assertIn(" a. ML - With GOP^Q12a(1)^NS", tables[0].lines)
        self.assertIn(" b. MK - CON^Q12b(1,2)^NS", tables[1].lines)
        self.assertIn(" c. KB - Weak^Q12c(4)^HR,NS", tables[2].lines)
        self.assertIn(" c. KB - Weak^CALC V3 - V6^NS", tables[2].lines)

    def test_six_code_numeric_placeholder_less_likely_battery_summary_tables(self) -> None:
        def item(qid: str, item_text: str) -> Question:
            return Question(
                qid=qid,
                qnum="23",
                title=(
                    "Now I'd like to tell you a little bit about what the critics say about one of the candidates "
                    "for Mayor. You will hear about [PAUSE] David Morales. Others will hear about Brett Smiley. "
                    "For each one, please tell me if that statement makes you much less likely to vote for that "
                    "candidate, somewhat less likely to vote for them, or if the statement makes no difference to you. "
                    "If you do not think the statement is true, please just say so."
                ),
                item_text=item_text,
                options=[
                    ResponseOption("1", "1"),
                    ResponseOption("2", "2"),
                    ResponseOption("3", "3"),
                    ResponseOption("4", "4"),
                    ResponseOption("5", "5"),
                    ResponseOption("6", "6"),
                ],
            )

        tables, _ = build_battery_summary_tables(
            "23",
            [
                item("23a", "a. Morales has never worked in city government"),
                item("23b", "b. Morales skipped 185 votes"),
                item("23c", "c. Morales has only lived in Rhode Island for seven years"),
            ],
            9057,
        )

        self.assertEqual(len(tables), 4)
        self.assertTrue(all(t.banner == LIKELY_SUMMARY_BANNER for t in tables))
        self.assertEqual(tables[0].header, "Q23. Summary Table - Much Less Likely")
        self.assertEqual(tables[1].header, "Q23. Summary Table - Total Less Likely")
        self.assertEqual(tables[2].header, "Q23. Summary Table - Total Less Likely minus More Likely")
        self.assertEqual(tables[3].header, "Q23. Summary Table - Much Less Likely minus Not True/More Likely")
        self.assertIn(" a. Morales has never worked in city government^Q23a(1)^NS", tables[0].lines)
        self.assertIn(" b. Morales skipped 185 votes^Q23b(1,2)^NS", tables[1].lines)
        self.assertIn(" c. Morales has only lived in Rhode Island for seven years^Q23c(4)^HR,NS", tables[2].lines)
        self.assertIn(" c. Morales has only lived in Rhode Island for seven years^Q23c(4,5)^HR,NS", tables[3].lines)
        self.assertEqual(tables[2].lines[-1], " ^Q23a(1-5)^HR,NS")
        self.assertEqual(tables[3].lines[-1], " ^Q23a(1-5)^HR,NS")

    def test_race_tables_canonicalize_aapi_label(self) -> None:
        q = Question(
            qid="27",
            qnum="27",
            title="Race",
            options=[
                ResponseOption("1", "White"),
                ResponseOption("2", "Black"),
                ResponseOption("3", "Hispanic"),
                ResponseOption("4", "Asian or Pacific Islander"),
                ResponseOption("5", "Arab"),
                ResponseOption("6", "Other"),
            ],
        )
        table = default_table(q, "TQ27^9069")

        rule_race_on_file(table, q)

        self.assertIn(" AAPI^(4)^NS", table.lines)
        self.assertIn(" AAPI^RACE (4)^NS", table.lines)
        self.assertNotIn(" Asian or Pacific Islander^(4)^NS", table.lines)
        self.assertNotIn(" Asian or Pacific Islander^RACE (4)^NS", table.lines)

    def test_race_tables_canonicalize_black_african_american_label(self) -> None:
        q = Question(
            qid="27",
            qnum="27",
            title="Race",
            options=[
                ResponseOption("1", "White"),
                ResponseOption("2", "Black or African American"),
                ResponseOption("3", "Hispanic"),
                ResponseOption("4", "Asian"),
                ResponseOption("5", "Other"),
                ResponseOption("6", "Refused"),
            ],
        )
        table = default_table(q, "TQ27^9069")

        rule_race_on_file(table, q)

        self.assertIn(" Black^(2)^NS", table.lines)
        self.assertIn(" Black^(B)^NS", table.lines)
        self.assertNotIn(" Black or African American^(2)^NS", table.lines)
        self.assertIn(" AAPI^(4)^NS", table.lines)
        self.assertIn(" AAPI^(A)^NS", table.lines)
        self.assertNotIn(" Asian^(A)^NS", table.lines)

    def test_us_right_direction_header_accepts_not_sure_variant(self) -> None:
        q = Question(
            qid="5",
            qnum="5",
            title="Would you say things in the United States are generally headed in the right direction or would you say things are off on wrong track?",
            options=[
                ResponseOption("1", "Right direction"),
                ResponseOption("2", "Wrong track"),
                ResponseOption("3", "Not sure"),
            ],
        )
        table = default_table(q, "TQ5^9006")

        rule_right_direction_us(table, q)

        self.assertEqual(table.header, "Q5. Right Direction/Wrong Track - UNITED STATES")

    def test_right_direction_summary_keeps_unranked_banner(self) -> None:
        direction = Question(
            qid="5",
            qnum="5",
            title="Would you say things in the United States are generally headed in the right direction or off on the wrong track?",
            options=[
                ResponseOption("1", "Right direction"),
                ResponseOption("2", "Wrong track"),
                ResponseOption("3", "Not sure"),
            ],
        )
        mood = Question(
            qid="6",
            qnum="6",
            title="How do you feel about the way things are going in the United States?",
            options=[
                ResponseOption("1", "Enthusiastic"),
                ResponseOption("2", "Satisfied, but not enthusiastic"),
                ResponseOption("3", "Dissatisfied, but not angry"),
                ResponseOption("4", "Angry"),
                ResponseOption("5", "Not sure"),
            ],
        )

        tables = build_tables([direction, mood], [])
        summary = next(table for table in tables if "Summary Table" in table.header)

        self.assertEqual(summary.banner, "OV,OI,O%,BR,RV,S2,P0,SA,SP")

    def test_past_presidential_vote_adds_among_voters_block(self) -> None:
        q = Question(
            qid="107",
            qnum="107",
            title="In the 2024 race for President, did you vote for Donald Trump, the Republican or Kamala Harris, the Democrat?",
            options=[
                ResponseOption("1", "Trump"),
                ResponseOption("2", "Harris"),
                ResponseOption("3", "(Other, specify: ______)"),
                ResponseOption("4", "(I did not vote in 2024)"),
                ResponseOption("5", "(Refused)"),
            ],
            question_type="past_vote_recall",
        )
        table = default_table(q, "TQ107^9061")

        rule_past_presidential_vote(table, q)

        self.assertEqual(table.banner, "OV,OI,O%,BR,RV,S2,P0,SA,SP")
        self.assertEqual(table.header, "Q107. 2024 Vote for President")
        self.assertEqual(
            table.lines,
            [
                " TOTAL ANSWERING^TN^1",
                " Trump^Q107 (1)^NS",
                " Harris^(2)^NS",
                " Other^(3)^NS",
                " I did not vote in 2024^(4)^NS",
                " (Refused)^(5)^NS,SK",
                " ^ ^NS,DV",
                " AMONG 2024 VOTERS^(1-3)^NS,DV",
                " Trump^(1)^7,NS",
                " Harris^(2)^7,NS",
                " Other^(3)^7,NS",
            ],
        )

    def test_past_presidential_vote_without_refused_matches_standard_layout(self) -> None:
        q = Question(
            qid="39",
            qnum="39",
            title="In the 2024 race for President, did you vote for Donald Trump or Kamala Harris?",
            options=[
                ResponseOption("1", "Trump"),
                ResponseOption("2", "Harris"),
                ResponseOption("3", "Other"),
                ResponseOption("4", "I did not vote in 2024"),
            ],
            question_type="past_vote_recall",
        )
        table = default_table(q, "TQ39^9070")

        rule_past_presidential_vote(table, q)

        self.assertEqual(table.banner, "OV,OI,O%,BR,RV,S2,P0,SA,SP")
        self.assertEqual(table.header, "Q39. 2024 Vote for President")
        self.assertEqual(
            table.lines,
            [
                " TOTAL ANSWERING^TN^1",
                " Trump^Q39 (1)^NS",
                " Harris^(2)^NS",
                " Other^(3)^NS",
                " I did not vote in 2024^(4)^NS",
                " ^ ^NS,DV",
                " AMONG 2024 VOTERS^(1-3)^NS,DV",
                " Trump^(1)^6,NS",
                " Harris^(2)^6,NS",
                " Other^(3)^6,NS",
            ],
        )

    def test_repeated_vote_with_leans_adds_vote_stack_table(self) -> None:
        def vote_q(qid: str, title: str) -> Question:
            return Question(
                qid=qid,
                qnum=qid,
                title=title,
                options=[
                    ResponseOption("1", "McMorrow"),
                    ResponseOption("2", "(Lean McMorrow)"),
                    ResponseOption("3", "Stevens"),
                    ResponseOption("4", "(Lean Stevens)"),
                    ResponseOption("5", "El-Sayed"),
                    ResponseOption("6", "(Lean El-Sayed)"),
                    ResponseOption("7", "(Undecided)"),
                ],
            )

        tables = build_tables(
            [
                vote_q("6", "Initial vote"),
                vote_q("12", "Thinking again, informed vote"),
                vote_q("18", "Thinking again after positives"),
                vote_q("20", "Thinking one last time after negatives"),
            ],
            [],
        )

        stack = next((table for table in tables if table.header == "Q6/12/18/20. Vote Stack"), None)
        self.assertIsNotNone(stack)
        assert stack is not None
        self.assertIs(stack, tables[-1])
        self.assertRegex(stack.table_id, r"^TQ6-12-18-20stack\^\d+$")
        self.assertEqual(stack.lines[0], "FIRST VOTE^ ^NS,DV")
        self.assertEqual(stack.lines[1], "McMorrow^Q6(1-2)^NS")
        self.assertIn("SECOND VOTE^ ^NS,DV", stack.lines)
        self.assertIn("THIRD VOTE^ ^NS,DV", stack.lines)
        self.assertIn("FOURTH VOTE^ ^NS,DV", stack.lines)
        self.assertIn("McMorrow^CALC V8 - V2^NS", stack.lines)
        self.assertIn("Stevens^CALC V9 - V3^NS", stack.lines)
        self.assertIn("El-Sayed^CALC V10 - V4^NS", stack.lines)
        self.assertIn("Undecided^CALC V11 - V5^NS", stack.lines)
        self.assertIn("McMorrow^CALC V20 - V8^NS", stack.lines)
        self.assertIn("McMorrow^CALC V20 - V2^NS", stack.lines)
        self.assertIn("McMorrow^CALC V38 - V20^NS", stack.lines)
        self.assertIn("McMorrow^CALC V38 - V8^NS", stack.lines)
        self.assertIn("McMorrow^CALC V38 - V2^NS", stack.lines)
        self.assertEqual(stack.lines[-1], "Undecided^CALC V41 - V5^NS")

        idx_23 = stack.lines.index("NET CHANGE 2-3^ ^NS,DV")
        self.assertEqual(stack.lines[idx_23 + 5], " ^ ^NS,DV")
        self.assertEqual(stack.lines[idx_23 + 6], "NET CHANGE 1-3^ ^NS,DV")
        idx_34 = stack.lines.index("NET CHANGE 3-4^ ^NS,DV")
        self.assertEqual(stack.lines[idx_34 + 5], " ^ ^NS,DV")
        self.assertEqual(stack.lines[idx_34 + 6], "NET CHANGE 2-4^ ^NS,DV")
        idx_24 = stack.lines.index("NET CHANGE 2-4^ ^NS,DV")
        self.assertEqual(stack.lines[idx_24 + 5], " ^ ^NS,DV")
        self.assertEqual(stack.lines[idx_24 + 6], "NET CHANGE 1-4^ ^NS,DV")

    def test_split_vote_with_leans_stacks_split_tables_and_combined(self) -> None:
        q = Question(
            qid="14",
            qnum="14",
            title="If the election were held today, who would you vote for?",
            instructions=[
                "[RANDOMIZE]",
                "[CORE - SPLIT A]",
                "[BROAD - SPLIT B]",
                "[IF UNDECIDED]",
            ],
            options=[
                ResponseOption("1", "Landsman"),
                ResponseOption("2", "(Lean Landsman)"),
                ResponseOption("3", "Conroy"),
                ResponseOption("4", "(Lean Conroy)"),
                ResponseOption("5", "(Undecided)"),
            ],
        )

        tables = build_tables(
            [q],
            [rule_vote_choice_split_table, rule_vote_choice_with_leans],
        )

        self.assertEqual(
            tables[0].lines,
            [
                " TOTAL ANSWERING^TN^1",
                " SPLIT A - CORE^num_ab(1)^NS,DV",
                " Landsman^Q14(1)and num_ab(1)^1,NS",
                " (Lean Landsman)^Q14(2)and num_ab(1)^1,NS",
                " Conroy^Q14(3)and num_ab(1)^1,NS",
                " (Lean Conroy)^Q14(4)and num_ab(1)^1,NS",
                " (Undecided)^Q14(5)and num_ab(1)^1,NS",
                " ^ ^NS,DV",
                " TOTAL LANDSMAN^Q14(1,2)and num_ab(1)^1,NS",
                " TOTAL CONROY^Q14(3,4)and num_ab(1)^1,NS",
                " ^ ^NS,DV",
                " SPLIT B - BROAD^num_ab(2)^NS,DV",
                " Landsman^Q14(1)and num_ab(2)^11,NS",
                " (Lean Landsman)^Q14(2)and num_ab(2)^11,NS",
                " Conroy^Q14(3)and num_ab(2)^11,NS",
                " (Lean Conroy)^Q14(4)and num_ab(2)^11,NS",
                " (Undecided)^Q14(5)and num_ab(2)^11,NS",
                " ^ ^NS,DV",
                " TOTAL LANDSMAN^Q14(1,2)and num_ab(2)^11,NS",
                " TOTAL CONROY^Q14(3,4)and num_ab(2)^11,NS",
                " ^ ^NS,DV",
                " COMBINED^ ^NS,DV",
                " Landsman^Q14(1)^NS",
                " (Lean Landsman)^(2)^NS",
                " Conroy^(3)^NS",
                " (Lean Conroy)^(4)^NS",
                " (Undecided)^(5)^NS",
                " ^ ^NS",
                " TOTAL LANDSMAN^(1,2)^NS",
                " TOTAL CONROY^(3,4)^NS",
            ],
        )

    def test_vote_table_headers_are_standardized_and_number_repeated_contests(self) -> None:
        def vote_q(qid: str, title: str, options: list[ResponseOption]) -> Question:
            return Question(
                qid=qid,
                qnum=qid,
                title=title,
                options=options,
                question_type="head_to_head_ballot",
            )

        two_way = [
            ResponseOption("1", "Landsman"),
            ResponseOption("2", "(Lean Landsman)"),
            ResponseOption("3", "Conroy"),
            ResponseOption("4", "(Lean Conroy)"),
            ResponseOption("5", "(Undecided)"),
        ]
        tables = build_tables(
            [
                Question(
                    qid="5",
                    qnum="5",
                    title="If the election for U.S. Congress were held today, would you vote for the Democrat or the Republican?",
                    options=[
                        ResponseOption("1", "Democrat"),
                        ResponseOption("2", "Republican"),
                        ResponseOption("3", "(Undecided)"),
                    ],
                    question_type="generic_ballot_party",
                ),
                vote_q(
                    "8",
                    "If the election for Governor was held today and the candidates were Amy Acton and Vivek Ramaswamy, for whom would you vote?",
                    [
                        ResponseOption("1", "Acton"),
                        ResponseOption("2", "(Lean Acton)"),
                        ResponseOption("3", "Ramaswamy"),
                        ResponseOption("4", "(Lean Ramaswamy)"),
                        ResponseOption("5", "(Undecided)"),
                    ],
                ),
                vote_q(
                    "9",
                    "If the election for U.S. Senate was held today and the candidates were Sherrod Brown and Jon Husted, for whom would you vote?",
                    [
                        ResponseOption("1", "Brown"),
                        ResponseOption("2", "(Lean Brown)"),
                        ResponseOption("3", "Husted"),
                        ResponseOption("4", "(Lean Husted)"),
                        ResponseOption("5", "(Undecided)"),
                    ],
                ),
                vote_q(
                    "10",
                    "If the election for Congress was held today and the candidates were Landsman, Conroy, and Hancock, for whom would you vote?",
                    [
                        ResponseOption("1", "Landsman"),
                        ResponseOption("2", "(Lean Landsman)"),
                        ResponseOption("3", "Conroy"),
                        ResponseOption("4", "(Lean Conroy)"),
                        ResponseOption("5", "Hancock"),
                        ResponseOption("6", "(Lean Hancock)"),
                        ResponseOption("7", "(Undecided)"),
                    ],
                ),
                vote_q(
                    "11",
                    "And what if the candidates were Landsman and Conroy, for whom would you vote?",
                    two_way,
                ),
                vote_q(
                    "14",
                    "Thinking again, if the election for Congress was held today and the candidates were Landsman and Conroy, for whom would you vote?",
                    two_way,
                ),
                vote_q(
                    "15",
                    "Having heard this, if the Democratic primary for Attorney General was held today, for whom would you vote?",
                    [
                        ResponseOption("1", "Smith"),
                        ResponseOption("2", "(Lean Smith)"),
                        ResponseOption("3", "Jones"),
                        ResponseOption("4", "(Lean Jones)"),
                        ResponseOption("5", "(Undecided)"),
                    ],
                ),
            ],
            [],
        )

        self.assertEqual(tables[0].header, "Q5. Generic Ballot for Congress")
        self.assertEqual(tables[1].header, "Q8. Vote for Governor")
        self.assertEqual(tables[2].header, "Q9. Vote for U.S. Senate")
        self.assertEqual(tables[3].header, "Q10. Vote for Congress - Three Way")
        self.assertEqual(tables[4].header, "Q11. Vote for Congress")
        self.assertEqual(tables[5].header, "Q14. Vote for Congress II")
        self.assertEqual(tables[6].header, "Q15. Democratic Primary Vote for Attorney General")

    def test_generic_ballot_and_undecided_followup_are_combined(self) -> None:
        ballot = Question(
            qid="7",
            qnum="7",
            title=(
                "If the election for U.S. Senate was held today, would you vote for "
                "the Democrat or the Republican?"
            ),
            instructions=["[RANDOMIZE]"],
            options=[
                ResponseOption("1", "Democrat"),
                ResponseOption("2", "Republican"),
                ResponseOption("3", "(Undecided)"),
            ],
            question_type="generic_ballot_party",
        )
        followup = Question(
            qid="8",
            qnum="8",
            title=(
                "I know you said that you were undecided.  But if the election was held "
                "today and you had to decide, are you more likely to vote for the candidate "
                "for U.S. Senate?"
            ),
            instructions=["[IF Q7=3]", "[RANDOMIZE: Democratic or Republican]"],
            options=[
                ResponseOption("1", "Democratic"),
                ResponseOption("2", "Republican"),
                ResponseOption("3", "(Undecided)"),
            ],
            question_type="undecided_followup_party",
        )

        tables = build_tables([ballot, followup], [])

        self.assertEqual(tables[0].table_id, "TQ7^9001")
        self.assertEqual(tables[0].header, "Q7. Generic Ballot for U.S. Senate")
        self.assertEqual(
            tables[0].lines,
            [
                " TOTAL ANSWERING^TN^1",
                " Democrat^Q7(1)^NS",
                " Lean Democrat^Q8(1)^NS",
                " Republican^Q7(2)^NS",
                " Lean Republican^Q8(2)^NS",
                " (Undecided)^Q8(3)^NS",
                " ^ ^NS,DV",
                " TOTAL DEMOCRAT^Q7(1) OR Q8(1)^NS",
                " TOTAL REPUBLICAN^Q7(2) OR Q8(2)^NS",
            ],
        )
        self.assertFalse(any(table.table_id.startswith("TQ8^") for table in tables))

    def test_vote_table_headers_omit_three_way_when_all_votes_for_office_are_three_way(self) -> None:
        def vote_q(qid: str, title: str) -> Question:
            return Question(
                qid=qid,
                qnum=qid,
                title=title,
                options=[
                    ResponseOption("1", "Berg"),
                    ResponseOption("2", "(Lean Berg)"),
                    ResponseOption("3", "Klein"),
                    ResponseOption("4", "(Lean Klein)"),
                    ResponseOption("5", "Little"),
                    ResponseOption("6", "(Lean Little)"),
                    ResponseOption("7", "(Undecided)"),
                ],
                question_type="head_to_head_ballot",
            )

        tables = build_tables(
            [
                vote_q(
                    "6",
                    "If the Democratic primary for Congress was held today and the candidates were Berg, Klein, and Little, for whom would you vote?",
                ),
                vote_q(
                    "10",
                    "Thinking again, if the Democratic primary for U.S. Congress was held today and the candidates were Berg, Klein, and Little, for whom would you vote?",
                ),
                vote_q(
                    "13",
                    "Thinking one last time, if the Democratic primary for U.S. Congress was held today and the candidates were Berg, Klein, and Little, for whom would you vote?",
                ),
            ],
            [],
        )

        self.assertEqual(tables[0].header, "Q6. Democratic Primary Vote for Congress")
        self.assertEqual(tables[1].header, "Q10. Democratic Primary Vote for Congress II")
        self.assertEqual(tables[2].header, "Q13. Democratic Primary Vote for Congress III")

    def test_build_tables_adds_combined_demographics_for_10_bucket_age(self) -> None:
        gender_q = Question(
            qid="25",
            qnum="25",
            title="What is your sex?",
            options=[
                ResponseOption("1", "Male"),
                ResponseOption("2", "Female"),
            ],
        )
        age_q = Question(
            qid="26",
            qnum="26",
            title="What is your age?",
            options=[
                ResponseOption("1", "18-29"),
                ResponseOption("2", "30-34"),
                ResponseOption("3", "35-39"),
                ResponseOption("4", "40-44"),
                ResponseOption("5", "45-49"),
                ResponseOption("6", "50-54"),
                ResponseOption("7", "55-59"),
                ResponseOption("8", "60-64"),
                ResponseOption("9", "65-69"),
                ResponseOption("10", "70+"),
            ],
        )
        edu_q = Question(
            qid="30",
            qnum="30",
            title="What is the highest level of education you completed?",
            options=[
                ResponseOption("1", "Some grade school"),
                ResponseOption("2", "Some high school"),
                ResponseOption("3", "Graduated high school"),
                ResponseOption("4", "Technical/Vocational"),
                ResponseOption("5", "Some college but no degree"),
                ResponseOption("6", "Associates degree"),
                ResponseOption("7", "Bachelors degree"),
                ResponseOption("8", "Graduate/Professional"),
            ],
        )
        ideology_q = Question(
            qid="31",
            qnum="31",
            title="Ideology",
            options=[
                ResponseOption("1", "Very liberal"),
                ResponseOption("2", "Somewhat liberal"),
                ResponseOption("3", "Moderate"),
                ResponseOption("4", "Somewhat conservative"),
                ResponseOption("5", "Very conservative"),
                ResponseOption("6", "Not sure"),
            ],
        )
        race_q = Question(
            qid="27",
            qnum="27",
            title="Race",
            options=[
                ResponseOption("1", "White"),
                ResponseOption("2", "Black"),
                ResponseOption("3", "Hispanic"),
                ResponseOption("4", "Asian or Pacific Islander"),
                ResponseOption("5", "Arab"),
                ResponseOption("6", "Other"),
            ],
        )

        self.assertTrue(is_age_bucket_10(age_q))

        tables = build_tables([gender_q, age_q, edu_q, ideology_q, race_q], [])

        combined = next((table for table in tables if table.header == "Combined Demographics"), None)
        self.assertIsNotNone(combined)
        self.assertIn(" Men 18-54^Q25(1) AND Q26(1-6)^NS", combined.lines)
        self.assertIn(" Women 18-59^Q25(2) AND Q26(1-7)^NS", combined.lines)
        self.assertIn(" White 18-44^RACE (1) AND Q26 (1-4)^NS", combined.lines)
        self.assertIn(" Black 18-49^RACE (2) AND Q26 (1-5)^NS", combined.lines)
        self.assertIn(" Men No degree^Q25(1) AND Q30(1-6)^NS", combined.lines)
        self.assertIn(" Men Coll grad^Q25(1) AND Q30(7-8)^NS", combined.lines)
        self.assertIn(" Women No degree^Q25(2) AND Q30(1-6)^NS", combined.lines)
        self.assertIn(" Women Coll grad^Q25(2) AND Q30(7-8)^NS", combined.lines)
        self.assertIn(" Men Liberal^Q25(1) AND Q31(1-2)^NS", combined.lines)
        self.assertIn(" Women Liberal^Q25(2) AND Q31(1-2)^NS", combined.lines)
        self.assertIn(" Men Mod/Con^Q25(1) AND Q31(3-6)^NS", combined.lines)
        self.assertIn(" Women Mod/Con^Q25(2) AND Q31(3-6)^NS", combined.lines)
        self.assertNotIn(" Men <55^Q25(1) AND Q26(1-6)^NS", combined.lines)
        self.assertNotIn(" Women <60^Q25(2) AND Q26(1-7)^NS", combined.lines)
        self.assertNotIn(" White <45^RACE (1) AND Q26 (1-4)^NS", combined.lines)
        self.assertNotIn(" Black <50^RACE (2) AND Q26 (1-5)^NS", combined.lines)
        self.assertNotIn(" Men/No degree^Q25(1) AND Q30(1-6)^NS", combined.lines)
        self.assertNotIn(" Women/Coll grad^Q25(2) AND Q30(7-8)^NS", combined.lines)
        self.assertNotIn(" Men/Liberal^Q25(1) AND Q31(1-2)^NS", combined.lines)
        self.assertNotIn(" Women/Moderate+Conservative^Q25(2) AND Q31(3-6)^NS", combined.lines)
        self.assertIn(" White Women^RACE (1) AND Q25(2)^NS", combined.lines)
        self.assertIn(" Hispanic Men^RACE (3) AND Q25(1)^NS", combined.lines)


if __name__ == "__main__":
    unittest.main()
