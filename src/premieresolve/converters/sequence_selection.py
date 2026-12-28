from dataclasses import replace

from premieresolve.model import Project


def select_editorial_sequence(project: Project, sequence_id: str) -> Project:
    """Keep one editorial sequence and its referenced nested/multicam sequences."""
    sequences = {sequence.id: sequence for sequence in project.sequences}
    selected = sequences.get(sequence_id)
    if selected is None or not selected.is_editorial:
        raise ValueError(f"No editorial sequence with ID {sequence_id!r}")
    multicams = {source.id: source for source in project.multicam_sources}
    required: set[str] = set()
    needed_multicams: set[str] = set()
    pending = [sequence_id]
    while pending:
        current = pending.pop()
        if current in required:
            continue
        sequence = sequences.get(current)
        if sequence is None:
            raise ValueError(f"Missing nested sequence {current!r}")
        required.add(current)
        pending.extend(sequence.nested_sequence_ids)
        for track in sequence.tracks:
            for clip in track.clips:
                if clip.nested_sequence_id:
                    pending.append(clip.nested_sequence_id)
                if clip.multicam_source_id:
                    source = multicams.get(clip.multicam_source_id)
                    if source is None:
                        raise ValueError(f"Missing multicam source {clip.multicam_source_id!r}")
                    needed_multicams.add(source.id)
                    if source.sequence_id:
                        pending.append(source.sequence_id)
    retained = {clip.id for identity in required for track in sequences[identity].tracks for clip in track.clips}
    return replace(
        project,
        sync_groups=tuple(group for group in project.sync_groups if not retained.isdisjoint(group.member_ids)),
        sequences=tuple(s for s in project.sequences if s.id in required),
        multicam_sources=tuple(m for m in project.multicam_sources if m.id in needed_multicams),
        bins=tuple(
            replace(b, sequence_ids=tuple(s for s in b.sequence_ids if s in required))
            for b in project.bins
        ),
    )
