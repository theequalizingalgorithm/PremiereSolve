from dataclasses import asdict, dataclass, field
from enum import StrEnum


class SourceOmission(str):
    """A reader diagnostic for content omitted before serialization."""


class IssueSeverity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    LOSS = "loss"
    UNSUPPORTED = "unsupported"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class ConversionIssue:
    severity: IssueSeverity
    code: str
    message: str
    location: str | None = None


@dataclass(slots=True)
class ConversionReport:
    source_format: str
    target_format: str
    output_path: str | None = None
    issues: list[ConversionIssue] = field(default_factory=list)
    # The writer profile that produced the output (see premieresolve.versions).
    writer_profile: str | None = None
    media_pool: list[dict[str, object]] = field(default_factory=list)

    @property
    def succeeded(self) -> bool:
        return self.output_path is not None

    @property
    def has_losses(self) -> bool:
        return any(
            issue.severity in {IssueSeverity.LOSS, IssueSeverity.UNSUPPORTED}
            for issue in self.issues
        )

    def blocked(self, allow_lossy: bool) -> bool:
        return any(
            issue.severity is IssueSeverity.ERROR
            or (
                not allow_lossy
                and issue.severity in {IssueSeverity.LOSS, IssueSeverity.UNSUPPORTED}
            )
            for issue in self.issues
        )

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        if not self.media_pool:
            data.pop('media_pool')
        data["issues"] = [
            {
                **asdict(issue),
                "severity": issue.severity.value,
            }
            for issue in self.issues
        ]
        data["succeeded"] = self.succeeded
        data["has_losses"] = self.has_losses
        return data
