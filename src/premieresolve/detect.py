import gzip
import zipfile
from pathlib import Path, PurePosixPath, PureWindowsPath

from premieresolve.formats import ProjectFormat, UnsupportedFormatError

_PREMIERE_MAGIC = b"\x1f\x8b"
_PREMIERE_ROOT = b"<PremiereData"
_RESOLVE_PROJECT_MEMBERS = {"project.xml"}
_RESOLVE_TIMELINE_PREFIXES = ("SeqContainer/", "Timeline/")
_MAX_ARCHIVE_MEMBERS = 100_000
_MAX_UNCOMPRESSED_BYTES = 2 * 1024 * 1024 * 1024


def detect_format(path: str | Path) -> ProjectFormat:
    """Identify native containers; use the extension when Resolve ZIP types overlap."""
    source = Path(path)
    if not source.is_file():
        raise FileNotFoundError(source)

    with source.open("rb") as stream:
        magic = stream.read(2)

    if magic == _PREMIERE_MAGIC:
        try:
            with gzip.open(source, "rb") as stream:
                prefix = stream.read(4096).lstrip()
        except (OSError, EOFError) as exc:
            raise UnsupportedFormatError("Invalid gzip project archive") from exc
        if prefix.startswith(_PREMIERE_ROOT) or prefix.startswith(b"<?xml") and _PREMIERE_ROOT in prefix:
            return ProjectFormat.PREMIERE
        raise UnsupportedFormatError("Gzip file does not contain a recognized Premiere project")

    if zipfile.is_zipfile(source):
        try:
            with zipfile.ZipFile(source) as archive:
                members = archive.infolist()
                if len(members) > _MAX_ARCHIVE_MEMBERS:
                    raise UnsupportedFormatError("Archive exceeds the member-count safety limit")
                total_size = 0
                names: set[str] = set()
                for member in members:
                    normalized = member.filename.replace("\\", "/")
                    member_path = PurePosixPath(normalized)
                    if (
                        member_path.is_absolute()
                        or PureWindowsPath(member.filename).drive
                        or ".." in member_path.parts
                    ):
                        raise UnsupportedFormatError(
                            f"Archive contains an unsafe member path: {member.filename}"
                        )
                    total_size += member.file_size
                    if total_size > _MAX_UNCOMPRESSED_BYTES:
                        raise UnsupportedFormatError("Archive exceeds the uncompressed-size safety limit")
                    names.add(member.filename)
        except (OSError, zipfile.BadZipFile) as exc:
            raise UnsupportedFormatError("Invalid ZIP project archive") from exc

        has_timeline = any(name.startswith(_RESOLVE_TIMELINE_PREFIXES) for name in names)
        if names & _RESOLVE_PROJECT_MEMBERS and has_timeline and source.suffix.lower() == ".drt":
            return ProjectFormat.RESOLVE_TIMELINE
        if names & _RESOLVE_PROJECT_MEMBERS:
            return ProjectFormat.RESOLVE_PROJECT
        if has_timeline:
            return ProjectFormat.RESOLVE_TIMELINE
        raise UnsupportedFormatError("ZIP file does not contain a recognized Resolve project or timeline")

    raise UnsupportedFormatError(f"Unrecognized project format: {source.name}")
