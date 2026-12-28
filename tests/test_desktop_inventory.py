import json
import gzip
from fractions import Fraction
from pathlib import Path
import queue
import tempfile
import time
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from premieresolve import __version__
from premieresolve.desktop import PremiereSolveWindow, _progress_color, _safe_name, _summary_lines
from premieresolve.formats import ProjectFormat
from premieresolve.model import (
    Clip, ClipKind, MediaAsset, MulticamSource, Project, Sequence, Time, Track,
)


def _window_without_display() -> PremiereSolveWindow:
    window = PremiereSolveWindow.__new__(PremiereSolveWindow)
    window.result_queue = queue.Queue()
    return window


def _batch_project() -> Project:
    rate = Fraction(24)
    cut = Clip(
        "cut", None, Time.at_rate(0, rate), Time.at_rate(24, rate),
        kind=ClipKind.MULTICAM, multicam_source_id="mc",
    )
    return Project(
        "p", "project", native_format="drp",
        sequences=(
            Sequence("a", "Edit", rate, 1920, 1080, tracks=(
                Track("v", "video", 0, clips=(cut,)),
            )),
            Sequence("b", "Edit", rate, 1920, 1080),
            Sequence("source", "Angles", rate, 1920, 1080, is_multicam=True),
        ),
        multicam_sources=(MulticamSource("mc", "Cameras", (), sequence_id="source"),),
    )


class DesktopExportTests(unittest.TestCase):
    def test_resolve_export_writes_a_package_with_each_timeline_and_a_report(self) -> None:
        window = _window_without_display()
        with tempfile.TemporaryDirectory() as directory, \
                patch("premieresolve.desktop._read_source_project", return_value=(_batch_project(), ())):
            destination = Path(directory)
            stages = []
            window._export_worker(Path("/shared/source.drp"), destination, "",
                                  lambda fraction, label: stages.append((fraction, label)))
            self.assertEqual(stages, sorted(stages))
            self.assertEqual(len(stages), 5)
            self.assertEqual(stages[0], (0.30, "Checking local footage dimensions…"))
            kind, summary = window.result_queue.get_nowait()
            package = destination / "source"
            self.assertEqual(kind, "export")
            self.assertEqual(Path(summary["folder"]), package)
            self.assertTrue((package / "source.prproj").is_file())
            timelines = sorted(path.name for path in (package / "Timelines").iterdir())
            self.assertEqual(timelines, ["Edit (2).prproj", "Edit.prproj"])
            self.assertTrue(Path(summary["report_path"]).is_file())
            written = json.loads(Path(summary["report_path"]).read_text(encoding="utf-8"))
            self.assertEqual(written["app_version"], __version__)
            self.assertNotIn("media_inventory", written)
            self.assertEqual(len(written["timelines"]), 2)
            with gzip.open(package / "source.prproj", "rb") as stream:
                root = ET.parse(stream).getroot()
            self.assertEqual({item.findtext("Name") for item in root.findall("Sequence")},
                             {"Edit", "Angles"})

    def test_existing_package_is_never_replaced(self) -> None:
        window = _window_without_display()
        with tempfile.TemporaryDirectory() as directory, \
                patch("premieresolve.desktop._read_source_project", return_value=(_batch_project(), ())):
            destination = Path(directory)
            existing = destination / "source"
            existing.mkdir()
            (existing / "keep.txt").write_text("keep", encoding="utf-8")
            window._export_worker(Path("/shared/source.drp"), destination, "")
            kind, summary = window.result_queue.get_nowait()
            self.assertEqual(Path(summary["folder"]), destination / "source (2)")
            self.assertEqual((existing / "keep.txt").read_text(encoding="utf-8"), "keep")

    def test_missing_media_folder_is_a_warning_not_a_failed_export(self) -> None:
        window = _window_without_display()
        with tempfile.TemporaryDirectory() as directory, \
                patch("premieresolve.desktop._read_source_project", return_value=(_batch_project(), ())):
            window._export_worker(Path("/shared/source.drp"), Path(directory), "/Volumes/Missing/Assets")
            kind, summary = window.result_queue.get_nowait()
            report = json.loads(Path(summary["report_path"]).read_text(encoding="utf-8"))
        self.assertEqual(kind, "export")
        self.assertTrue(any("Media folder not found" in issue["message"]
                            for issue in report["project"]["issues"]))
        self.assertTrue(report["project"]["succeeded"])

    def test_premiere_project_exports_fcp7_xml_and_report(self) -> None:
        window = _window_without_display()
        rate = Fraction(24)
        project = Project("p", "project", native_format="prproj", sequences=(
            Sequence("s", "Edit", rate, 1920, 1080, tracks=(Track("v", "video", 0, clips=(
                Clip("c", "m", Time.at_rate(0, rate), Time.at_rate(24, rate),
                     source_in=Time.at_rate(0, rate), source_out=Time.at_rate(24, rate)),
            )),)),
        ), assets=(MediaAsset("m", "clip.mov", "/shared/clip.mov", video_frame_rate=rate),))
        with tempfile.TemporaryDirectory() as directory, \
                patch("premieresolve.desktop._read_source_project", return_value=(project, ())):
            destination = Path(directory)
            window._export_worker(Path("/shared/cut.prproj"), destination, "")
            kind, summary = window.result_queue.get_nowait()
            self.assertEqual(kind, "export")
            self.assertTrue((destination / "cut" / "cut.xml").is_file())
            self.assertTrue(Path(summary["report_path"]).is_file())
            plan = json.loads(Path(summary["report_path"]).read_text())["resolve_plan"]
            self.assertEqual(plan["stage"], "planning-only")
            self.assertEqual(plan["timeline_dependencies"][0]["media_ids"], ["m"])
            self.assertIn(("heading", "No native Resolve archives written"), _summary_lines(summary))
            feedback = Path(summary["feedback_path"]).read_text()
            self.assertIn("DRP: blocked: missing source dimensions or duration", feedback)
            self.assertNotIn("clip.mov", feedback)
            self.assertNotIn("/shared", feedback)

    def test_export_errors_are_reported_with_a_message(self) -> None:
        window = _window_without_display()
        with tempfile.TemporaryDirectory() as directory, \
                patch("premieresolve.desktop._read_source_project", side_effect=ValueError("bad file")), \
                patch("premieresolve.desktop.write_diagnostics", return_value=None):
            window._export_worker(Path("/shared/cut.drp"), Path(directory), "")
        kind, message = window.result_queue.get_nowait()
        self.assertEqual(kind, "error")
        self.assertIn("bad file", message)

    def test_safe_name_removes_path_separators(self) -> None:
        self.assertEqual(_safe_name("001-001.WAV"), "001-001.WAV")
        self.assertEqual(_safe_name("A/B:C"), "A_B_C")
        self.assertEqual(_safe_name("..."), "Timeline")


class DesktopSummaryTests(unittest.TestCase):
    def test_missing_files_are_distinguished_from_unused_pool_assets(self):
        summary = {"folder": "/out", "project": {"succeeded": True}, "media_availability": {
            "total": 3, "found": 1, "unavailable": [
                {"name": "Camera", "path": "/old/shot.mov", "used_in_timeline": True},
                {"name": "spare.wav", "path": None, "used_in_timeline": False},
            ],
        }}
        text = "\n".join(line for _, line in _summary_lines(summary))
        self.assertIn("1 of 3", text)
        self.assertIn("Timeline · Not found: /old/shot.mov", text)
        self.assertIn("Pool only · Not found: spare.wav", text)
        self.assertNotIn("No discrepancies", text)

    def test_summary_lists_written_files_and_each_item_to_review(self) -> None:
        summary = {
            "folder": "/out/source",
            "report_path": "/out/source/source.report.json",
            "project": {"succeeded": True, "issues": [
                {"severity": "unsupported", "code": "source-data-not-decoded", "message": "titles"},
                {"severity": "loss", "code": "media-path-not-located", "message": "relink"},
                {"severity": "unsupported", "code": "omitted-clip-detail", "message": "clip UUID"},
            ]},
            "timelines": [{"sequence_name": "Edit", "path": "/out/source/Timelines/Edit.prproj",
                           "report": {"succeeded": True}}],
        }
        text = "\n".join(line for _, line in _summary_lines(summary))
        self.assertIn("/out/source/Timelines/Edit.prproj", text)
        self.assertIn("Missing or changed\ntitles\nrelink", text)
        self.assertNotIn("clip UUID", text)
        self.assertIn("source.report.json", text)


class DesktopWindowTests(unittest.TestCase):
    def test_adaptive_layout_and_option_help_after_export(self):
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(root.destroy)
        window = self._window(root)
        root.update()
        self.assertTrue(window.browse_button.accent)
        self.assertFalse(window.open_button.winfo_ismapped())
        with patch('premieresolve.desktop.detect_format', return_value=ProjectFormat.PREMIERE):
            window._set_input(Path('/shared') / ('Long project ' * 12 + '.prproj'))
        self.assertFalse(window.browse_button.accent)
        window._write_output([('heading', 'Results')])
        for size in ('720x664', '920x736', '1240x784'):
            with self.subTest(size=size):
                root.geometry(size)
                root.update()
                window._redraw()
                root.update()
                layout = window.layout
                self.assertLessEqual(layout.hero[2] - layout.margin, 1024)
                self.assertLess(window.canvas.bbox('banner')[2], window.canvas.bbox('indicator')[0])
                self.assertLess(window.canvas.bbox('hint')[2], layout.right)
                self.assertGreater(window.results_card.winfo_height(), 60)
                self.assertLess(window.results_card.winfo_y() + window.results_card.winfo_height(),
                                window.export_button.winfo_y())
                window.auto_option.event_generate('<Enter>')
                self.assertIn('metadata', window.canvas.itemcget('hint', 'text'))
                self.assertEqual(window.output.get('1.0', 'end-1c').strip(), 'Results')
                window.auto_option.event_generate('<Leave>')
                self.assertEqual(window.canvas.itemcget('hint', 'text'), window._option_hint)

    def test_progress_gradient_cycles_smoothly(self):
        self.assertEqual([_progress_color(step / 4) for step in range(5)],
                         ["#439dff", "#ff556c", "#ffd948", "#3aeba0", "#439dff"])
        self.assertEqual(_progress_color(-0.125), _progress_color(0.875))

    def test_lut_window_assignments_and_project_reset(self):
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"No graphical display: {exc}")
        self.addCleanup(root.destroy)
        window = self._window(root)
        with patch("premieresolve.desktop.detect_format", return_value=ProjectFormat.RESOLVE_PROJECT):
            window._set_input(Path("first.drp"))
            window._show_luts([("clip", "frame 20")], [
                {"name": "show.cube", "clips": 1, "status": "missing", "path": None},
            ])
            dialog = next(child for child in root.winfo_children() if isinstance(child, tk.Toplevel))
            tabs = dialog.winfo_children()[0]
            for index, key in enumerate(("show.cube", "clip")):
                tabs.select(index)
                frame = tabs.winfo_children()[index]
                listing = next(child for child in frame.winfo_children() if isinstance(child, tk.Listbox))
                buttons = next(child for child in frame.winfo_children() if isinstance(child, ttk.Frame))
                listing.selection_set(0)
                with patch("premieresolve.desktop.filedialog.askopenfilename", return_value="/new.cube"):
                    buttons.winfo_children()[0].invoke()
                self.assertEqual(window.lut_overrides[key], "/new.cube")
            dialog.destroy()
            window._set_input(Path("second.drp"))
            self.assertFalse(window.lut_overrides)

    def test_click_animation_and_busy_controls(self) -> None:
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"No graphical display: {exc}")
        self.addCleanup(root.destroy)
        window = self._window(root)
        root.geometry("760x704")
        root.update()
        with patch("premieresolve.desktop.filedialog.askdirectory", side_effect=["/Shoot ", "/Audio", "/Audio"]):
            for _ in range(3):
                window.media_button.invoke()
        self.assertEqual(window.media_roots, ["/Shoot ", "/Audio"])
        window._remove_media("/Audio")
        self.assertEqual(window.media_folder.get(), "/Shoot ")
        button = window.browse_button
        with patch("premieresolve.desktop.filedialog.askopenfilename", return_value="") as choose:
            button.event_generate("<Enter>", x=20, y=20)
            button.event_generate("<ButtonPress-1>", x=20, y=20)
            button.event_generate("<ButtonRelease-1>", x=20, y=20)
            choose.assert_called_once()
            self.assertGreater(button.level, 1)
            window._set_busy(True)
            button.invoke()
            choose.assert_called_once()
        window._set_input(Path("ignored.drp"))
        self.assertFalse(window.input_path.get())
        self.assertTrue(window.canvas.find_withtag("progress"))
        self.assertTrue(any(window.canvas.itemcget(item, "text").endswith("%")
                            for item in window.canvas.find_withtag("progress") if window.canvas.type(item) == "text"))
        window._set_busy(False)
        self.assertFalse(window.canvas.find_withtag("progress"))
        self.assertTrue(window.export_button.instate(["disabled"]))
        window._write_output([("heading", "Previous project")])
        root.update()
        self.assertGreater(window.results_card.winfo_height(), 60)
        with patch("premieresolve.desktop.detect_format", return_value=ProjectFormat.RESOLVE_PROJECT):
            window._set_input(Path("next.drp"))
        self.assertFalse(window.output.get("1.0", "end-1c"))

    def _window(self, root: tk.Tk) -> PremiereSolveWindow:
        with patch.object(tk.Label, "drop_target_register", create=True), \
                patch.object(tk.Label, "dnd_bind", create=True):
            return PremiereSolveWindow(root, "files")

    def test_one_export_flow_replaces_the_separate_report_button(self) -> None:
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"No graphical display: {exc}")
        try:
            window = self._window(root)
            self.assertFalse(hasattr(window, "save_report_button"))
            self.assertEqual(str(window.export_button["state"]), "disabled")
            with patch("premieresolve.desktop.detect_format", return_value=ProjectFormat.RESOLVE_TIMELINE):
                window._set_input(Path("/shared/cut.drt"))
            self.assertEqual(window.destination.get(), "/shared")
            self.assertEqual(str(window.export_button["state"]), "normal")
        finally:
            root.destroy()

    def test_media_list_is_opt_in_and_saved_in_private_report(self):
        window = _window_without_display()
        with tempfile.TemporaryDirectory() as directory, \
                patch("premieresolve.desktop._read_source_project", return_value=(_batch_project(), ("scan",))):
            window._export_worker(Path("source.drp"), Path(directory), "", include_inventory=True)
            kind, summary = window.result_queue.get_nowait()
            self.assertEqual(kind, "export", summary)
            written = json.loads(Path(summary["report_path"]).read_text())
            self.assertEqual(written["media_inventory"]["reader_warnings"], ["scan"])

    def test_review_options_and_banner_motion(self):
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(root.destroy)
        window = self._window(root)
        root.update()
        window._highlight_banner(True)
        self.assertGreater(window._banner_level, 0)
        self.assertFalse(window.lut_option.winfo_ismapped())
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'review.drp'
            source.touch()
            with patch('premieresolve.desktop.detect_format', return_value=ProjectFormat.RESOLVE_PROJECT):
                window._set_input(source)
            root.update()
            self.assertTrue(window.lut_option.winfo_ismapped())
            window.lut_option.invoke()
            with patch.object(window, '_start_luts') as scan:
                window._start_export()
                scan.assert_called_once_with(before_export=True)
            with patch.object(window, '_start_export') as export:
                window._show_luts([('clip', 'shot')], [], True)
                dialog = next(child for child in root.winfo_children() if isinstance(child, tk.Toplevel))
                dialog.tk.call(dialog.protocol('WM_DELETE_WINDOW'))
                export.assert_not_called()
                window._show_luts([], [], True)
                export.assert_called_once_with(reviewed=True)
            with patch('premieresolve.desktop.detect_format', return_value=ProjectFormat.PREMIERE):
                window._set_input(Path('next.prproj'))
            self.assertFalse(window.review_luts.get())
            self.assertFalse(window.lut_option.winfo_ismapped())
            root.update()
            self.assertTrue(window.auto_option.winfo_ismapped())
            self.assertFalse(window.auto_media.get())
            window.auto_option.invoke()
            self.assertTrue(window.auto_media.get())
            with patch('premieresolve.desktop.detect_format', return_value=ProjectFormat.RESOLVE_PROJECT):
                window._set_input(source)
            root.update()
            self.assertFalse(window.auto_option.winfo_ismapped())
            self.assertFalse(window.auto_media.get())

    def test_inventory_menu_shows_private_source_paths(self) -> None:
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"No graphical display: {exc}")
        project = Project("p", "project", native_format="drp", assets=(
            MediaAsset("a", "Camera A", "/shared/camera.mov"),
        ))
        try:
            with tempfile.TemporaryDirectory() as directory, \
                    patch("premieresolve.desktop._read_source_project", return_value=(project, ("warning",))):
                source = Path(directory) / "project.drp"
                source.touch()
                window = self._window(root)
                with patch('premieresolve.desktop.detect_format', return_value=ProjectFormat.RESOLVE_PROJECT):
                    window._set_input(source)
                window.tools.invoke(0)
                deadline = time.monotonic() + 5
                while window.busy and time.monotonic() < deadline:
                    root.update()
                    time.sleep(0.01)
                self.assertFalse(window.busy)
                data = json.loads(window.report_text)
                self.assertEqual(data["media"][0]["source_name"], "Camera A")
                self.assertEqual(data["media"][0]["original_path"], "/shared/camera.mov")
                self.assertIn("private paths", window.status.get())
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
