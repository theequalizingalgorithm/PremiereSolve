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

from premieresolve.converters.report import ConversionReport
from premieresolve.desktop import PremiereSolveWindow
from premieresolve.formats import ProjectFormat
from premieresolve.model import (
    Clip, ClipKind, MediaAsset, MulticamSource, Project, Sequence, Time, Track,
)


class DesktopInventoryTests(unittest.TestCase):
    def test_resolve_file_defaults_to_experimental_premiere_output(self) -> None:
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"No graphical display: {exc}")
        try:
            with patch.object(ttk.Label, "drop_target_register", create=True), \
                    patch.object(ttk.Label, "dnd_bind", create=True), \
                    patch("premieresolve.desktop.detect_format", return_value=ProjectFormat.RESOLVE_TIMELINE):
                window = PremiereSolveWindow(root, "files")
                window._set_input(Path("/shared/cut.drt"))
                self.assertEqual(window.output_path.get(), "/shared/cut.prproj")
                self.assertEqual(window.output_format.get(), "Experimental PRPROJ")
                self.assertIn("unverified", window.status.get())
                self.assertEqual(str(window.individual_button["state"]), "normal")
                window.individual_timelines.set(True)
                window.output_format.set("FCP7 XML")
                window._change_format()
                self.assertEqual(str(window.individual_button["state"]), "disabled")
                self.assertFalse(window.individual_timelines.get())
        finally:
            root.destroy()

    def test_inventory_button_shows_private_source_paths(self) -> None:
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"No graphical display: {exc}")
        project = Project("p", "project", native_format="drp", assets=(
            MediaAsset("a", "Camera A", "/shared/camera.mov"),
        ))
        try:
            with tempfile.TemporaryDirectory() as directory, \
                    patch.object(ttk.Label, "drop_target_register", create=True), \
                    patch.object(ttk.Label, "dnd_bind", create=True), \
                    patch("premieresolve.desktop._read_source_project", return_value=(project, ("warning",))):
                source = Path(directory) / "project.drp"
                source.touch()
                window = PremiereSolveWindow(root, "files")
                window.input_path.set(str(source))
                window.inventory_button.invoke()
                deadline = time.monotonic() + 5
                while window.busy and time.monotonic() < deadline:
                    root.update()
                    time.sleep(0.01)
                self.assertFalse(window.busy)
                data = json.loads(window.report_text)
                self.assertEqual(data["media"][0]["source_name"], "Camera A")
                self.assertEqual(data["media"][0]["original_path"], "/shared/camera.mov")
                self.assertEqual(data["reader_warnings"], ["warning"])
                self.assertIn("private paths", window.status.get())
                self.assertEqual(str(window.save_report_button["state"]), "normal")
        finally:
            root.destroy()

    def test_xml_conversion_keeps_reader_warnings(self) -> None:
        window = PremiereSolveWindow.__new__(PremiereSolveWindow)
        window.result_queue = queue.Queue()
        project = Project("p", "project")
        report = ConversionReport("drp", "fcp7-xml", output_path="output.xml")
        with patch("premieresolve.desktop._read_source_project", return_value=(project, ("warning",))), \
                patch("premieresolve.writers.fcp7.write_fcp7_xml", return_value=report) as writer:
            window._convert_worker(Path("source.drp"), Path("output.xml"), True, "")
        self.assertEqual(writer.call_args.kwargs["source_warnings"], ("warning",))
        kind, payload = window.result_queue.get_nowait()
        self.assertEqual(kind, "report")
        self.assertTrue(payload["succeeded"])

    def test_native_conversion_routes_to_draft_and_keeps_warnings(self) -> None:
        window = PremiereSolveWindow.__new__(PremiereSolveWindow)
        window.result_queue = queue.Queue()
        project = Project("p", "project", native_format="drt")
        report = ConversionReport("drt", "prproj", output_path="output.prproj")
        with patch("premieresolve.desktop._read_source_project", return_value=(project, ("warning",))), \
                patch("premieresolve.writers.premiere.write_premiere_project", return_value=report) as writer:
            window._convert_worker(Path("source.drt"), Path("output.prproj"), True, "",
                                   "Experimental PRPROJ")
        self.assertEqual(writer.call_args.kwargs["source_warnings"], ("warning",))
        self.assertTrue(writer.call_args.kwargs["allow_lossy"])
        kind, payload = window.result_queue.get_nowait()
        self.assertEqual(kind, "report")
        self.assertTrue(payload["succeeded"])

    def test_native_conversion_rejects_premiere_input(self) -> None:
        window = PremiereSolveWindow.__new__(PremiereSolveWindow)
        window.result_queue = queue.Queue()
        project = Project("p", "project", native_format="prproj")
        with patch("premieresolve.desktop._read_source_project", return_value=(project, ())), \
                patch("premieresolve.writers.premiere.write_premiere_project") as writer:
            window._convert_worker(Path("source.prproj"), Path("output.prproj"), True, "",
                                   "Experimental PRPROJ")
        writer.assert_not_called()
        kind, error = window.result_queue.get_nowait()
        self.assertEqual(kind, "error")
        self.assertIn("only accepts Resolve", error)

    def test_batch_exports_each_timeline_and_reports_existing_file(self) -> None:
        rate = Fraction(24)
        cut = Clip(
            "cut", None, Time.at_rate(0, rate), Time.at_rate(24, rate),
            kind=ClipKind.MULTICAM, multicam_source_id="mc",
        )
        project = Project(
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
        window = PremiereSolveWindow.__new__(PremiereSolveWindow)
        window.result_queue = queue.Queue()
        with tempfile.TemporaryDirectory() as directory:
            dest = Path(directory) / "project.prproj"
            existing = Path(directory) / "project-timeline-002.prproj"
            existing.write_bytes(b"existing project")
            with patch("premieresolve.desktop._read_source_project", return_value=(project, ())):
                window._convert_worker(Path("source.drp"), dest, True, "",
                                       "Experimental PRPROJ", True)
            kind, payload = window.result_queue.get_nowait()
            self.assertEqual(kind, "batch-report")
            self.assertFalse(payload["succeeded"])
            self.assertTrue(payload["project"]["succeeded"])
            first, second = payload["individual_timelines"]
            self.assertEqual((first["sequence_id"], second["sequence_id"]), ("a", "b"))
            self.assertTrue(first["report"]["succeeded"])
            self.assertFalse(second["report"]["succeeded"])
            self.assertEqual(existing.read_bytes(), b"existing project")
            with gzip.open(first["requested_path"], "rb") as stream:
                root = ET.parse(stream).getroot()
            self.assertEqual(
                {item.findtext("Name") for item in root.findall("Sequence")},
                {"Edit", "Angles"},
            )

    def test_individual_projects_require_native_output(self) -> None:
        window = PremiereSolveWindow.__new__(PremiereSolveWindow)
        window.result_queue = queue.Queue()
        with patch("premieresolve.desktop._read_source_project",
                   return_value=(Project("p", "project", native_format="drp"), ())):
            window._convert_worker(Path("source.drp"), Path("output.xml"), True, "",
                                   "FCP7 XML", True)
        kind, message = window.result_queue.get_nowait()
        self.assertEqual(kind, "error")
        self.assertIn("require Experimental PRPROJ", message)


if __name__ == "__main__":
    unittest.main()
