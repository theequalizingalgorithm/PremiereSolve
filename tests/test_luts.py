import base64
from fractions import Fraction
import gzip
from itertools import product
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from premieresolve.converters.luts import link_luts
from premieresolve.model import Clip, MediaAsset, Project, Sequence, Time, Track
from premieresolve.readers.resolve_grades import GradeReader
from premieresolve.writers.premiere import write_premiere_project


def cube(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("LUT_3D_SIZE 2\n" + "".join(
        f"{red} {green} {blue}\n" for blue, green, red in product(range(2), repeat=3)))
    return path


class LutTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / "cut.drp"
        self.library = self.root / "Library"
        self.enterContext(patch("premieresolve.converters.luts.installed_lut_folders", return_value=[self.library]))
        cuts = tuple(Clip(str(index), "camera", Time(index), Time(index + 1), Time(0), Time(1),
                          grade_version="grade", lut_names=("Show.cube",)) for index in range(2))
        self.project = Project("project", "Cut", assets=(
            MediaAsset("camera", "shot.mov", "/original/shot.mov", video_frame_rate=Fraction(24),
                       width=3840, height=2160),
        ), sequences=(Sequence("edit", "Edit", Fraction(24), 1920, 1080,
                               tracks=(Track("video", "video", 0, clips=cuts),)),))

    def test_active_version_only_and_malformed_body(self):
        item = ET.fromstring("<Clip><pLmVerTable><ListMgt__LmVersionTable><pActive>current</pActive>"
                             "<Locals/></ListMgt__LmVersionTable></pLmVerTable></Clip>")
        for identifier, name in (("old", b"Old.cube"), ("current", b"Show.cube")):
            version = ET.SubElement(item.find(".//Locals"), "ListMgt__LmVersion", DbId=identifier)
            ET.SubElement(version, "HasCorrection").text = "true"
            data = bytes.fromhex("8008a18180b00812") + bytes([len(name) + 2, 42, len(name)]) + name
            body = ET.SubElement(version, "Body")
            body.text = data.hex()
        reader = GradeReader()
        original = Clip("id", "camera", Time(0), Time(1))
        self.assertEqual(reader.read(original, item).lut_names, ("Show.cube",))
        body.text = data[:-1].hex()
        self.assertEqual(reader.read(original, item).lut_names, ())
        self.assertEqual(reader.failed, 1)

    def test_missing_ambiguous_invalid_and_manual_mapping(self):
        def lookup(overrides=None):
            linked, report = link_luts(self.project, self.source, [], overrides or {})
            return report[0]["status"], linked.sequences[0].tracks[0].clips[0].lut_paths
        self.assertEqual(lookup(), ("missing", ()))
        first = cube(self.library / "Technical" / "show.CUBE")
        self.assertEqual(lookup(), ("linked", (str(first),)))
        second = cube(self.root / "LUTs" / "Show.cube")
        self.assertEqual(lookup(), ("ambiguous", ()))
        self.assertEqual(lookup({"Show.cube": str(second)}), ("linked", (str(second),)))
        second.write_text("LUT_3D_SIZE 33\n0 0 0\n")
        self.assertEqual(lookup({"Show.cube": str(second)}), ("invalid or unreadable", ()))

    def test_finished_grade_replaces_input_per_cut_without_losing_motion(self):
        source = cube(self.root / "Show.cube")
        grade = cube(self.root / "A & B – Final.cube")
        project, _ = link_luts(self.project, self.source, [], {"1": str(grade)})
        path = self.root / "cut.prproj"
        report = write_premiere_project(project, path, allow_lossy=True)
        self.assertTrue(report.succeeded, report.issues)
        with gzip.open(path) as stream:
            root = ET.parse(stream).getroot()
        objects = {node.get("ObjectID"): node for node in root if node.get("ObjectID")}
        self.assertEqual(len(objects), len(root.findall("*[@ObjectID]")))
        items = root.findall("VideoClipTrackItem")
        self.assertEqual(len(items), 2)
        for item, expected in zip(items, (source, grade), strict=True):
            chain = objects[item.find("ClipTrackItem/ComponentOwner/Components").get("ObjectRef")]
            motion, effect = [objects[ref.get("ObjectRef")] for ref in chain.findall("ComponentChain/Components/Component")]
            self.assertEqual(motion.findtext("MatchName"), "AE.ADBE Motion")
            self.assertEqual(effect.findtext("MatchName"), "AE.ADBE Lumetri")
            params = [objects[ref.get("ObjectRef")] for ref in effect.findall("Component/Params/Param")]
            self.assertEqual(len(params), 130)
            blobs = {param.findtext("ParameterID"): base64.b64decode(param.findtext("StartKeyframeValue"))
                     for param in params if param.findtext("StartKeyframeValue")}
            self.assertEqual(blobs["4"].decode("utf-16le"), str(expected) + "\0")
            self.assertEqual(ET.fromstring(blobs["1"]).findtext(".//LUT"), f'"{expected}"')
