from collections.abc import Iterable
from dataclasses import dataclass

from premieresolve.model import (
    AudioBus,
    AudioRouting,
    Clip,
    MediaAsset,
    MulticamSource,
    Project,
)


@dataclass(frozen=True, slots=True)
class ValidationIssue:
    code: str
    path: str
    message: str


@dataclass(frozen=True, slots=True)
class ProjectValidation:
    errors: tuple[ValidationIssue, ...] = ()
    warnings: tuple[ValidationIssue, ...] = ()

    @property
    def is_valid(self) -> bool:
        return not self.errors


def validate_project(project: Project) -> ProjectValidation:
    """Check shared-model references before a native writer consumes a project."""
    errors: list[ValidationIssue] = []
    warnings: list[ValidationIssue] = []
    asset_ids = _unique_ids((asset.id for asset in project.assets), "asset", errors)
    sequence_ids = _unique_ids(
        (sequence.id for sequence in project.sequences), "sequence", errors
    )
    bin_ids = _unique_ids((project_bin.id for project_bin in project.bins), "bin", errors)
    multicam_ids = _unique_ids(
        (source.id for source in project.multicam_sources), "multicam", errors
    )
    audio_bus_ids = _unique_ids(
        (bus.id for bus in project.audio_buses), "audio-bus", errors
    )
    sync_group_ids = _unique_ids(
        (group.id for group in project.sync_groups), "sync-group", errors
    )
    assets = {asset.id: asset for asset in project.assets}
    multicams: dict[str, MulticamSource] = {
        source.id: source for source in project.multicam_sources
    }
    audio_buses = {bus.id: bus for bus in project.audio_buses}
    known_bin_ids = set(bin_ids)

    for asset_index, asset in enumerate(project.assets):
        for reference in asset.audio_source_references:
            if reference.media_id is not None and reference.media_id not in asset_ids:
                errors.append(
                    ValidationIssue(
                        "missing-associated-audio",
                        f"assets[{asset_index}].audio_source_references",
                        f"Unknown associated audio asset {reference.media_id!r}",
                    )
                )

    for source_index, source in enumerate(project.multicam_sources):
        if source.sequence_id is not None and source.sequence_id not in sequence_ids:
            errors.append(
                ValidationIssue(
                    "missing-multicam-sequence",
                    f"multicam_sources[{source_index}]",
                    f"Unknown multicam source sequence {source.sequence_id!r}",
                )
            )
        for angle_index, angle in enumerate(source.angles):
            path = f"multicam_sources[{source_index}].angles[{angle_index}]"
            for asset_id in (angle.video_asset_id, angle.audio_asset_id):
                if asset_id is not None and asset_id not in asset_ids:
                    errors.append(
                        ValidationIssue(
                            "missing-multicam-asset",
                            path,
                            f"Unknown multicam angle asset {asset_id!r}",
                        )
                    )
            if (
                angle.sync_group_id is not None
                and angle.sync_group_id not in sync_group_ids
            ):
                errors.append(
                    ValidationIssue(
                        "missing-sync-group",
                        path,
                        f"Unknown sync group {angle.sync_group_id!r}",
                    )
                )
            if angle.audio_routing is not None:
                _validate_audio_routing(
                    angle.audio_routing,
                    assets.get(angle.audio_asset_id or ""),
                    audio_buses.get(angle.audio_routing.bus_id or ""),
                    path,
                    errors,
                    warnings,
                )

    for bin_index, project_bin in enumerate(project.bins):
        path = f"bins[{bin_index}]"
        if (
            project_bin.parent_id is not None
            and project_bin.parent_id not in known_bin_ids
        ):
            errors.append(
                ValidationIssue(
                    "missing-bin-parent",
                    path,
                    f"Unknown parent bin {project_bin.parent_id!r}",
                )
            )
        _check_references(project_bin.asset_ids, asset_ids, "missing-bin-asset", path, errors)
        _check_references(
            project_bin.sequence_ids, sequence_ids, "missing-bin-sequence", path, errors
        )
        _check_references(project_bin.bin_ids, known_bin_ids, "missing-child-bin", path, errors)

    for sequence_index, sequence in enumerate(project.sequences):
        sequence_path = f"sequences[{sequence_index}]"
        _check_references(
            sequence.nested_sequence_ids,
            sequence_ids,
            "missing-nested-sequence",
            sequence_path,
            errors,
        )
        for track_index, track in enumerate(sequence.tracks):
            track_path = f"{sequence_path}.tracks[{track_index}]"
            if (
                track.output_bus_id is not None
                and track.output_bus_id not in audio_bus_ids
            ):
                errors.append(
                    ValidationIssue(
                        "missing-audio-bus",
                        track_path,
                        f"Unknown output audio bus {track.output_bus_id!r}",
                    )
                )
            for clip_index, clip in enumerate(track.clips):
                clip_path = f"{track_path}.clips[{clip_index}]"
                _validate_clip(
                    clip,
                    clip_path,
                    asset_ids,
                    sequence_ids,
                    multicam_ids,
                    multicams,
                    assets,
                    audio_buses,
                    errors,
                    warnings,
                )

    return ProjectValidation(tuple(errors), tuple(warnings))


def _validate_clip(
    clip: Clip,
    path: str,
    asset_ids: set[str],
    sequence_ids: set[str],
    multicam_ids: set[str],
    multicams: dict[str, MulticamSource],
    assets: dict[str, MediaAsset],
    audio_buses: dict[str, AudioBus],
    errors: list[ValidationIssue],
    warnings: list[ValidationIssue],
) -> None:
    if clip.media_id is not None and clip.media_id not in asset_ids:
        errors.append(
            ValidationIssue("missing-media", path, f"Unknown media asset {clip.media_id!r}")
        )
    if (
        clip.nested_sequence_id is not None
        and clip.nested_sequence_id not in sequence_ids
    ):
        errors.append(
            ValidationIssue(
                "missing-nested-sequence",
                path,
                f"Unknown nested sequence {clip.nested_sequence_id!r}",
            )
        )
    if clip.multicam_source_id is not None:
        if clip.multicam_source_id not in multicam_ids:
            errors.append(
                ValidationIssue(
                    "missing-multicam",
                    path,
                    f"Unknown multicam source {clip.multicam_source_id!r}",
                )
            )
        elif clip.selected_video_angle is not None:
            source = multicams[clip.multicam_source_id]
            angle_ids = {angle.id for angle in source.angles}
            if clip.selected_video_angle not in angle_ids:
                errors.append(
                    ValidationIssue(
                        "missing-multicam-angle",
                        path,
                        f"Unknown multicam angle {clip.selected_video_angle!r}",
                    )
                )
    asset = assets.get(clip.media_id or "")
    if clip.media_id is not None and asset is not None:
        available_channels = {channel.index for channel in asset.audio_channels}
        if available_channels:
            missing = sorted(set(clip.selected_audio_channels) - available_channels)
            if missing:
                errors.append(
                    ValidationIssue(
                        "missing-audio-channel",
                        path,
                        f"Selected audio channel indexes are absent from media: {missing}",
                    )
                )
        elif clip.selected_audio_channels:
            warnings.append(
                ValidationIssue(
                    "unknown-audio-layout",
                    path,
                    "Audio channels are selected but the source channel layout is unknown",
                )
            )
    if clip.audio_routing is not None:
        _validate_audio_routing(
            clip.audio_routing,
            asset,
            audio_buses.get(clip.audio_routing.bus_id or ""),
            path,
            errors,
            warnings,
        )
    if clip.source_in is not None and clip.source_out is not None:
        if clip.source_out.seconds <= clip.source_in.seconds and not clip.time_map:
            errors.append(
                ValidationIssue(
                    "invalid-source-range",
                    path,
                    "Source out must be after source in",
                )
            )


def _validate_audio_routing(
    routing: AudioRouting,
    asset: MediaAsset | None,
    bus: AudioBus | None,
    path: str,
    errors: list[ValidationIssue],
    warnings: list[ValidationIssue],
) -> None:
    if routing.bus_id is not None and bus is None:
        errors.append(
            ValidationIssue(
                "missing-audio-bus",
                path,
                f"Unknown audio routing bus {routing.bus_id!r}",
            )
        )
    if asset is None:
        warnings.append(
            ValidationIssue(
                "unknown-audio-source",
                path,
                "Audio routing is present but its source asset is unknown",
            )
        )
    else:
        available_source_channels = {channel.index for channel in asset.audio_channels}
        if available_source_channels:
            missing = sorted(set(routing.source_channels) - available_source_channels)
            if missing:
                errors.append(
                    ValidationIssue(
                        "missing-audio-channel",
                        path,
                        f"Routed source channel indexes are absent from media: {missing}",
                    )
                )
        else:
            warnings.append(
                ValidationIssue(
                    "unknown-audio-layout",
                    path,
                    "Audio routing is present but the source channel layout is unknown",
                )
            )
    if bus is not None and bus.channel_layout:
        missing_outputs = sorted(
            index for index in routing.output_channels if index >= len(bus.channel_layout)
        )
        if missing_outputs:
            errors.append(
                ValidationIssue(
                    "missing-audio-output-channel",
                    path,
                    f"Routed output channel indexes exceed bus layout: {missing_outputs}",
                )
            )


def _unique_ids(
    values: Iterable[str],
    entity: str,
    errors: list[ValidationIssue],
) -> set[str]:
    identifiers = list(values)
    unique = set(identifiers)
    if len(identifiers) != len(unique):
        errors.append(
            ValidationIssue(
                f"duplicate-{entity}-id",
                entity,
                f"{entity.title()} IDs must be unique",
            )
        )
    return unique


def _check_references(
    references: tuple[str, ...],
    known_ids: set[str],
    code: str,
    path: str,
    errors: list[ValidationIssue],
) -> None:
    for reference in references:
        if reference not in known_ids:
            errors.append(ValidationIssue(code, path, f"Unknown reference {reference!r}"))
