"""Recognize the application version that wrote a source, and the writer profile to use.

A writer profile is the set of object versions and structure that one validated Premiere
build accepts. Examples define scenarios, not one standard, so each profile records the
examples it was validated against.
"""

from __future__ import annotations

from dataclasses import dataclass
import re

from premieresolve.model import SourceVersion

_RESOLVE_HEADER = re.compile(rb'DbAppVer="([^"]+)"\s+DbPrjVer="([^"]+)"')


def read_resolve_version(project_xml: bytes | None) -> SourceVersion | None:
    """Read the version comment Resolve writes at the top of project.xml."""
    if not project_xml:
        return None
    match = _RESOLVE_HEADER.search(project_xml[:512])
    if match is None:
        return None
    return SourceVersion(
        application="DaVinci Resolve",
        version=match.group(1).decode("ascii", "replace"),
        project_version=match.group(2).decode("ascii", "replace"),
    )


def premiere_fingerprint(class_versions: dict[str, str]) -> SourceVersion:
    """Describe a Premiere project by the class versions it uses."""
    return SourceVersion(
        application="Premiere Pro",
        fingerprint=tuple(sorted(class_versions.items())),
    )


@dataclass(frozen=True, slots=True)
class WriterProfile:
    name: str
    validated_by: tuple[str, ...]
    class_versions: tuple[tuple[str, str], ...]
    # Premiere major versions whose files this profile matches (from native examples).
    premiere_versions: tuple[str, ...] = ()


# Premiere Pro 26 is the product target (docs/PRODUCT_CONTRACT). The native 2026 file writes
# VideoStream 22; the V8 and V7 files that opened in Premiere write 23. Profiles are kept
# separate so the writer can match the target version.
PREMIERE_PROFILES = (
    WriterProfile(
        name="premiere-class-23",
        validated_by=("GEORGE_V8_FULL.prproj", "EVAN_V7_FULL.prproj"),
        class_versions=(("VideoStream", "23"),),
    ),
    WriterProfile(
        name="premiere-class-22",
        validated_by=("MTG_V8_CS_0830.prproj (native Premiere 2026 reference)",),
        class_versions=(("VideoStream", "22"),),
        premiere_versions=("26",),
    ),
)

DEFAULT_PREMIERE_TARGET = "26"
# The profile used when no profile matches the target: the one whose examples opened in Premiere.
VALIDATED_FALLBACK_PROFILE = PREMIERE_PROFILES[0]


def select_writer_profile(target: str = DEFAULT_PREMIERE_TARGET) -> tuple[WriterProfile, bool]:
    """Return the writer profile for a Premiere target, and whether it matches exactly."""
    for profile in PREMIERE_PROFILES:
        if target in profile.premiere_versions:
            return profile, True
    return VALIDATED_FALLBACK_PROFILE, False


def profile_for_source(source: SourceVersion | None) -> WriterProfile | None:
    """Return the profile whose class versions match a Premiere source, if one is known."""
    if source is None or source.application != "Premiere Pro":
        return None
    observed = dict(source.fingerprint)
    for profile in PREMIERE_PROFILES:
        if all(observed.get(name) == version for name, version in profile.class_versions):
            return profile
    return None
