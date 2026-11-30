import sys
import unittest
from pathlib import Path


THIS_DIR = Path(__file__).resolve().parent
if str(THIS_DIR) not in sys.path:
    sys.path.insert(0, str(THIS_DIR))

import oe_record_coder_core as core  # noqa: E402
import oe_record_coder_gui as gui  # noqa: E402


class NextPendingTests(unittest.TestCase):
    """Save Assignment moves to the next Pending record."""

    @staticmethod
    def rows(*specs):
        from types import SimpleNamespace

        # (id, coded, flagged)
        return [SimpleNamespace(id=i, override_active=coded, flagged=flagged) for i, coded, flagged in specs]

    def test_the_next_pending_record_below_then_wraps_to_the_top(self) -> None:
        order = [1, 2, 3, 4, 5]
        after = self.rows((1, False, False), (2, True, False), (3, True, False), (4, True, True), (5, False, False))
        self.assertEqual(gui.next_pending_id(order, after, 3), 5)  # 4 is flagged, not pending
        after = self.rows((1, False, False), (2, True, False), (3, True, False), (4, True, False), (5, True, False))
        self.assertEqual(gui.next_pending_id(order, after, 3), 1)  # none below: the first above

    def test_with_the_pending_filter_the_saved_record_drops_out_of_the_list(self) -> None:
        order = [10, 11, 12]  # the Pending list before saving 11
        after = self.rows((10, False, False), (12, False, False))
        self.assertEqual(gui.next_pending_id(order, after, 11), 12)

    def test_nothing_pending_stays_put(self) -> None:
        self.assertIsNone(gui.next_pending_id([1, 2], self.rows((1, True, False), (2, True, False)), 1))
        self.assertIsNone(gui.next_pending_id([1], self.rows((1, False, False)), 1))  # only the saved one


class OutputFolderTests(unittest.TestCase):
    def test_the_coded_csv_defaults_to_the_oes_folder_not_beside_the_data(self) -> None:
        from types import SimpleNamespace
        from unittest import mock

        oes = Path("C:/Job/Data/Partial/OEs")
        app = gui.RecordCoderApp.__new__(gui.RecordCoderApp)
        app.session = SimpleNamespace(path=oes / "NPA3889.oe_session.sqlite")
        app.context = SimpleNamespace(work_dir=oes)
        app.export_var = SimpleNamespace(value="", set=lambda v: setattr(app.export_var, "value", v))
        with mock.patch.dict("os.environ", {"SURVEY_PLATFORM_TEST_RUN": ""}):
            app._set_default_export(Path("C:/Job/Data/NPA3889.csv"))
            self.assertEqual(Path(app.export_var.value), oes / "NPA3889.OE-coded.csv")
            self.assertEqual(app._oe_folder(), oes)  # the WinCross table, audit and codebook too


class ImportCodesTests(unittest.TestCase):
    """Import Codes takes either kind of code file and sends it to the right import."""

    def _app(self):
        from types import SimpleNamespace
        from unittest import mock

        app = gui.RecordCoderApp.__new__(gui.RecordCoderApp)
        app.codelist_var = SimpleNamespace(value="", get=lambda: app.codelist_var.value,
                                           set=lambda v: setattr(app.codelist_var, "value", v))
        app.data_var = SimpleNamespace(get=lambda: "")
        app.context = SimpleNamespace(work_dir=None)
        app.load_codelist = mock.Mock()
        app.import_wincross_codebook = mock.Mock()
        return app, mock

    def test_a_working_code_list_loads_for_every_question(self) -> None:
        app, mock = self._app()
        with mock.patch.object(gui.filedialog, "askopenfilename", return_value="C:/Job/NPA3889 Working Codelist.xlsx"):
            app.import_codes()
        self.assertEqual(app.codelist_var.get(), "C:/Job/NPA3889 Working Codelist.xlsx")
        app.load_codelist.assert_called_once_with()
        app.import_wincross_codebook.assert_not_called()

    def test_a_wincross_codebook_goes_to_the_codebook_question(self) -> None:
        app, mock = self._app()
        with mock.patch.object(gui.filedialog, "askopenfilename", return_value="C:/Job/NPA3880 Q6 codes.TXT"):
            app.import_codes()
        app.import_wincross_codebook.assert_called_once_with(Path("C:/Job/NPA3880 Q6 codes.TXT"))
        app.load_codelist.assert_not_called()
        self.assertEqual(app.codelist_var.get(), "")  # the code list field keeps the working code list

    def test_cancelling_the_dialog_imports_nothing(self) -> None:
        app, mock = self._app()
        with mock.patch.object(gui.filedialog, "askopenfilename", return_value=""):
            app.import_codes()
        app.load_codelist.assert_not_called()
        app.import_wincross_codebook.assert_not_called()


class RecordCoderGuiHelpersTests(unittest.TestCase):
    def test_launch_context_accepts_survey_launcher_arguments(self) -> None:
        context = gui.parse_launch_context(
            [
                "--survey-id",
                "NPA9999",
                "--project-root",
                r"C:\Projects\NPA9999",
                "--work-dir",
                r"C:\Projects\NPA9999\Data\Partial\Open Ends",
                "--source-root",
                r"C:\Projects\NPA9999\Data",
            ]
        )

        self.assertEqual(context.survey_id, "NPA9999")
        self.assertEqual(context.project_root, Path(r"C:\Projects\NPA9999").resolve())
        self.assertEqual(
            gui.default_session_path(context),
            Path(r"C:\Projects\NPA9999\Data\Partial\Open Ends\NPA9999.oe_session.sqlite").resolve(),
        )

    def test_open_end_outputs_go_to_the_oes_folder(self) -> None:
        here = Path(__file__).resolve().parent
        oes = Path("C:/Job/Data/Partial/OEs")
        self.assertEqual(gui.oe_output_folder(oes / "NPA1.oe_session.sqlite", None), oes)
        test_oes = Path("C:/Job/PlatformTest/Data/Partial/OEs")
        self.assertEqual(gui.oe_output_folder(test_oes / "NPA1.oe_session.sqlite", here), test_oes)
        elsewhere = Path("C:/Users/x/AppData/Local/OpenEndCoder")
        self.assertEqual(gui.oe_output_folder(elsewhere / "a.oe_session.sqlite", here), here)
        self.assertEqual(gui.oe_output_folder(elsewhere / "a.oe_session.sqlite", None), elsewhere)

    def test_code_choice_round_trip(self) -> None:
        item = core.CodeInfo(
            question_id=1,
            code="500",
            label="Health care costs",
            supercategory="Health Care",
            direction="-",
            source="user",
            active=True,
        )

        shown = gui.format_code_choice(item)

        self.assertEqual(shown, "500 | Health care costs")
        self.assertEqual(gui.parse_code_choice(shown), "500")

    def test_code_review_also_line_shows_each_other_codes_label(self) -> None:
        labels = {"3": "Cost of living, rent", "7": "Schools", "96": ""}
        self.assertEqual(gui.also_text(["3", "7"], labels), "   also 3 - Cost of living, rent; 7 - Schools")
        self.assertEqual(gui.also_text(["96", "12"], labels), "   also 96; 12")  # no label known: code alone
        self.assertEqual(gui.also_text([], labels), "")

    def test_import_scope_labels_map_to_core_values(self) -> None:
        self.assertEqual(gui.import_scope_key("New or changed"), "new_or_changed")
        self.assertEqual(gui.import_scope_key("New only"), "new")
        self.assertEqual(gui.import_scope_key("Source changed"), "changed")
        self.assertEqual(gui.import_scope_key("All active"), "all")
        self.assertEqual(gui.import_scope_key("unexpected"), "new_or_changed")


if __name__ == "__main__":
    unittest.main()
