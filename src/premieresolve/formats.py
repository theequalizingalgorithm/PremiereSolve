from enum import StrEnum


class ProjectFormat(StrEnum):
    PREMIERE = "prproj"
    RESOLVE_PROJECT = "drp"
    RESOLVE_TIMELINE = "drt"


class UnsupportedFormatError(ValueError):
    """Raised when a file's contents do not match a supported project format."""
