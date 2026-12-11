from collections import Counter
from dataclasses import asdict, dataclass, field
import gzip
import io
from pathlib import Path
from pathlib import PurePosixPath, PureWindowsPath
import re
import zipfile
import xml.etree.ElementTree as ET

from premieresolve.detect import detect_format
from premieresolve.formats import ProjectFormat

_MAX_ARCHIVE_MEMBERS = 100_000
_MAX_UNCOMPRESSED_BYTES = 2 * 1024 * 1024 * 1024
_MAX_XML_MEMBER_BYTES = 128 * 1024 * 1024
_MAX_PREMIERE_XML_BYTES = 2 * 1024 * 1024 * 1024
_PREMIERE_NAMESPACE = re.compile(rb"(<\/?[\w.-]+)::")


@dataclass(slots=True)
class ArchiveReport:
    path: str
    format: str
    archive_members: int = 0
    xml_members: int = 0
    xml_elements: int = 0
    object_ids: int = 0
    object_references: int = 0
    media_paths: int = 0
    sequence_names: list[str] = field(default_factory=list)
    tag_counts: dict[str, int] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def inspect_project(path: str | Path) -> ArchiveReport:
    source = Path(path)
    project_format = detect_format(source)
    report = ArchiveReport(
        path=str(source),
        format=project_format.value,
    )
    if project_format is ProjectFormat.PREMIERE:
        _inspect_premiere(source, report)
    else:
        _inspect_resolve(source, report)
    return report


def _inspect_premiere(source: Path, report: ArchiveReport) -> None:
    tags: Counter[str] = Counter()
    ids: set[str] = set()
    refs: set[str] = set()
    total = 0
    try:
        with gzip.open(source, "rb") as stream:
            bounded = _BoundedReader(stream, _MAX_PREMIERE_XML_BYTES)
            stack: list[ET.Element] = []
            for event, element in ET.iterparse(bounded, events=("start", "end")):
                if event == "start":
                    stack.append(element)
                    total += 1
                    if total > 20_000_000:
                        raise ValueError("Premiere XML exceeds the element safety limit")
                    tags[element.tag] += 1
                    object_id = element.get("ObjectID") or element.get("ObjectUID")
                    if object_id:
                        ids.add(object_id)
                    reference = element.get("ObjectRef") or element.get("ObjectURef")
                    if reference:
                        refs.add(reference)
                else:
                    if element.tag == "Name" and len(stack) > 1 and stack[-2].tag == "Sequence":
                        if element.text:
                            report.sequence_names.append(element.text)
                    if element.tag in {"FilePath", "ActualMediaFilePath"} and (element.text or "").strip():
                        report.media_paths += 1
                    element.clear()
                    stack.pop()
    except (OSError, EOFError, ET.ParseError) as exc:
        raise ValueError(f"Could not parse Premiere project XML: {exc}") from exc

    report.xml_members = 1
    report.xml_elements = total
    report.object_ids = len(ids)
    report.object_references = len(refs)
    report.tag_counts = dict(tags.most_common())
    report.warnings.extend(_reference_warnings(ids, refs))


def _inspect_resolve(source: Path, report: ArchiveReport) -> None:
    tags: Counter[str] = Counter()
    ids: set[str] = set()
    refs: set[str] = set()
    try:
        with zipfile.ZipFile(source) as archive:
            members = archive.infolist()
            report.archive_members = len(members)
            _validate_members(members)
            bad_member = archive.testzip()
            if bad_member is not None:
                raise ValueError(f"Archive CRC check failed for {bad_member}")
            for member in members:
                if not member.filename.lower().endswith(".xml"):
                    continue
                if member.file_size > _MAX_XML_MEMBER_BYTES:
                    report.warnings.append(
                        f"Skipped oversized XML member: {member.filename} ({member.file_size} bytes)"
                    )
                    continue
                with archive.open(member) as stream:
                    payload = stream.read(_MAX_XML_MEMBER_BYTES + 1)
                if len(payload) > _MAX_XML_MEMBER_BYTES:
                    report.warnings.append(f"Skipped oversized XML member: {member.filename}")
                    continue
                payload = _PREMIERE_NAMESPACE.sub(rb"\1__", payload)
                try:
                    root = ET.fromstring(payload)
                except ET.ParseError as exc:
                    report.warnings.append(f"Invalid XML member {member.filename}: {exc}")
                    continue
                report.xml_members += 1
                for element in root.iter():
                    report.xml_elements += 1
                    tags[element.tag] += 1
                    identifier = element.get("DbId")
                    if identifier:
                        ids.add(identifier)
                    reference = element.findtext("MediaRef") or element.findtext("Sequence")
                    if reference:
                        refs.add(reference)
                    if element.tag in {"Sm2MpTimelineClip", "Sm2MpMulticamClip", "Sm2MpCompoundClip"}:
                        name = element.findtext("Name")
                        if name:
                            report.sequence_names.append(name)
    except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
        raise ValueError(f"Could not inspect Resolve archive: {exc}") from exc

    report.object_ids = len(ids)
    report.object_references = len(refs)
    report.tag_counts = dict(tags.most_common())
    if report.xml_members == 0:
        report.warnings.append("No readable XML members found; native timeline semantics are unknown")
    report.warnings.extend(_reference_warnings(ids, refs))


def _validate_members(members: list[zipfile.ZipInfo]) -> None:
    if len(members) > _MAX_ARCHIVE_MEMBERS:
        raise ValueError("Archive exceeds the member-count safety limit")
    total_size = 0
    for member in members:
        normalized = member.filename.replace("\\", "/")
        path = PurePosixPath(normalized)
        if path.is_absolute() or PureWindowsPath(member.filename).drive or ".." in path.parts:
            raise ValueError(f"Archive contains an unsafe member path: {member.filename}")
        total_size += member.file_size
        if total_size > _MAX_UNCOMPRESSED_BYTES:
            raise ValueError("Archive exceeds the uncompressed-size safety limit")


def _reference_warnings(ids: set[str], refs: set[str]) -> list[str]:
    dangling = sorted(refs - ids)
    if not dangling:
        return []
    preview = ", ".join(dangling[:10])
    suffix = " ..." if len(dangling) > 10 else ""
    return [f"{len(dangling)} unresolved object references observed: {preview}{suffix}"]


class _BoundedReader(io.RawIOBase):
    def __init__(self, source: io.BufferedIOBase, limit: int):
        self._source = source
        self._limit = limit
        self._bytes_read = 0

    def readable(self) -> bool:
        return True

    def read(self, size: int = -1) -> bytes:
        if size < 0:
            size = 64 * 1024
        remaining = self._limit - self._bytes_read
        data = self._source.read(min(size, remaining + 1))
        self._bytes_read += len(data)
        if self._bytes_read > self._limit:
            raise ValueError("Premiere XML exceeds the decompressed-size safety limit")
        return data

    def readinto(self, buffer: bytearray) -> int:
        data = self.read(len(buffer))
        buffer[: len(data)] = data
        return len(data)
