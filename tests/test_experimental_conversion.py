from contextlib import redirect_stdout, redirect_stderr
from fractions import Fraction
import io
import types
import unittest
from unittest.mock import patch

from premieresolve.backend import ConversionBackend, Destination, build_backend
from premieresolve.cli import main
from premieresolve.converters.report import ConversionReport
from premieresolve.converters.sequence_selection import select_editorial_sequence
from premieresolve.formats import ProjectFormat
from premieresolve.model import Clip, ClipKind, MulticamSource, Project, ProjectBin, Sequence, Time, Track


def _project() -> Project:
    rate = Fraction(24)
    clip = Clip(
        "c", None, Time.at_rate(0, rate), Time.at_rate(24, rate),
        multicam_source_id="mc", kind=ClipKind.MULTICAM,
    )
    return Project(
        "p", "project", native_format="drp",
        sequences=(
            Sequence("a", "Edit A", rate, 1920, 1080, tracks=(
                Track("v", "video", 0, clips=(clip,)),
            )),
            Sequence("b", "Edit B", rate, 1920, 1080),
            Sequence("angles", "Angles", rate, 1920, 1080, is_multicam=True),
        ),
        multicam_sources=(MulticamSource("mc", "Cameras", (), sequence_id="angles"),),
        bins=(ProjectBin("bin", "bin", sequence_ids=("a", "b", "angles")),),
    )


class ExperimentalConversionTests(unittest.TestCase):
    def test_additional_adapter_does_not_inherit_existing_routes(self):
        original = build_backend()
        result = types.SimpleNamespace(project=Project('third', 'Edit', native_format='third'), warnings=())
        writer = unittest.mock.Mock(return_value=ConversionReport('third', 'sample'))
        backend = ConversionBackend({**original.readers, 'third': lambda path: result},
                                    {**original.destinations, 'sample': Destination('.sample', writer, frozenset({'third'}))})
        project = backend.read('third', 'source.third').project
        backend.destination(project.native_format, 'sample').write(project, 'edit.sample')
        writer.assert_called_once_with(project, 'edit.sample')
        for target in original.destinations:
            with self.assertRaises(ValueError):
                backend.destination('third', target)
        with self.assertRaises(ValueError):
            original.read('third', 'source.third')
        with self.assertRaises(ValueError):
            backend.destination('prproj', 'sample')

    def test_selects_one_editorial_sequence_and_multicam_dependencies(self) -> None:
        selected = select_editorial_sequence(_project(), "a")
        self.assertEqual([s.id for s in selected.sequences], ["a", "angles"])
        self.assertEqual(selected.bins[0].sequence_ids, ("a", "angles"))
        self.assertEqual(selected.multicam_sources[0].id, "mc")
        with self.assertRaises(ValueError):
            select_editorial_sequence(_project(), "angles")

    def test_cli_routes_resolve_project_and_selected_sequence_to_native_writer(self) -> None:
        result = types.SimpleNamespace(project=_project(), warnings=("unverified",))
        report = ConversionReport("drp", "prproj", output_path="output.prproj")
        with patch("premieresolve.cli.detect_format", return_value=ProjectFormat.RESOLVE_PROJECT), \
             patch("premieresolve.readers.resolve.read_resolve_project", return_value=result), \
             patch("premieresolve.writers.premiere.write_premiere_project", return_value=report) as writer, \
             redirect_stdout(io.StringIO()):
            status = main(["convert", "source.drp", "--to", "prproj", "--allow-lossy",
                           "--sequence-id", "a", "--output", "output.prproj"])
        self.assertEqual(status, 0)
        project = writer.call_args.args[0]
        self.assertEqual([s.id for s in project.sequences], ["a", "angles"])
        self.assertEqual(writer.call_args.kwargs["source_warnings"], ("unverified",))
        self.assertTrue(writer.call_args.kwargs["allow_lossy"])

    def test_cli_rejects_premiere_as_native_input(self) -> None:
        result = types.SimpleNamespace(project=_project(), warnings=())
        with patch("premieresolve.cli.detect_format", return_value=ProjectFormat.PREMIERE), \
             patch("premieresolve.readers.premiere.read_premiere_project", return_value=result), \
             patch("premieresolve.writers.premiere.write_premiere_project") as writer, \
             redirect_stderr(io.StringIO()):
            status = main(["convert", "source.prproj", "--to", "prproj"])
        self.assertEqual(status, 2)
        writer.assert_not_called()

    def test_sequence_list_excludes_multicam_sources(self) -> None:
        result = types.SimpleNamespace(project=_project(), warnings=())
        output = io.StringIO()
        with patch("premieresolve.cli.detect_format", return_value=ProjectFormat.RESOLVE_PROJECT), \
             patch("premieresolve.readers.resolve.read_resolve_project", return_value=result), \
             redirect_stdout(output):
            self.assertEqual(main(["list-sequences", "source.drp"]), 0)
        self.assertIn('"Edit A"', output.getvalue())
        self.assertNotIn('"Angles"', output.getvalue())


if __name__ == "__main__":
    unittest.main()
