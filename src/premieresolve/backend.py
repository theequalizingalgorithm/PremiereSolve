"""Explicit native reader and destination capabilities shared by desktop and CLI."""
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from premieresolve.converters.report import ConversionReport
from premieresolve.formats import ProjectFormat, UnsupportedFormatError
from premieresolve.model import Project


class ReadResult(Protocol):
    @property
    def project(self) -> Project: ...

    @property
    def warnings(self) -> tuple[str, ...]: ...


@dataclass(frozen=True)
class Destination:
    suffix: str
    write: Callable[..., ConversionReport]
    sources: frozenset[str]


@dataclass(frozen=True)
class ConversionBackend:
    readers: Mapping[str, Callable[[str | Path], ReadResult]]
    destinations: Mapping[str, Destination]

    def read(self, source_format: str, path: str | Path) -> ReadResult:
        reader = self.readers.get(source_format)
        if reader is None:
            raise UnsupportedFormatError(f'No reader registered for {source_format}')
        result = reader(path)
        if result.project.native_format != source_format:
            raise UnsupportedFormatError('Reader returned an unexpected native format')
        return result

    def destination(self, source_format: str | None, target: str) -> Destination:
        adapter = self.destinations.get(target)
        if adapter is None or source_format not in adapter.sources:
            raise UnsupportedFormatError(f'{source_format} to {target} conversion is not implemented')
        return adapter


def build_backend() -> ConversionBackend:
    from premieresolve.readers.premiere import read_premiere_project
    from premieresolve.readers.resolve import read_resolve_project
    from premieresolve.writers.fcp7 import write_fcp7_xml
    from premieresolve.writers.premiere import write_premiere_project
    from premieresolve.writers.resolve import write_resolve_project

    premiere = frozenset({ProjectFormat.PREMIERE})
    resolve = frozenset({ProjectFormat.RESOLVE_PROJECT, ProjectFormat.RESOLVE_TIMELINE})
    return ConversionBackend(
        readers={ProjectFormat.PREMIERE: read_premiere_project,
                 ProjectFormat.RESOLVE_PROJECT: read_resolve_project,
                 ProjectFormat.RESOLVE_TIMELINE: read_resolve_project},
        destinations={
            'fcp7-xml': Destination('.xml', write_fcp7_xml, premiere | resolve),
            'prproj': Destination('.prproj', write_premiere_project, resolve),
            'drp': Destination('.drp', write_resolve_project, premiere),
            'drt': Destination('.drt', write_resolve_project, premiere),
        },
    )
