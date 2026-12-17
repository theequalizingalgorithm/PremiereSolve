import argparse
import json
from pathlib import Path
import sys

from premieresolve.detect import detect_format
from premieresolve.converters.relink import relink_missing_media
from premieresolve.converters.media_inventory import media_inventory
from premieresolve.converters.resolve_plan import plan_resolve
from premieresolve.converters.sequence_selection import select_editorial_sequence
from premieresolve.formats import ProjectFormat, UnsupportedFormatError
from premieresolve.readers.premiere import read_premiere_project
from premieresolve.readers.resolve import read_resolve_project
from premieresolve.readers.archive_inspector import inspect_project
from premieresolve.writers.fcp7 import write_fcp7_xml
from premieresolve.writers.premiere import write_premiere_project
from premieresolve.writers.resolve import write_resolve_project


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="premieresolve")
    commands = parser.add_subparsers(dest="command", required=True)
    inspect = commands.add_parser("inspect", help="Inspect a native project archive")
    inspect.add_argument("input")
    inventory = commands.add_parser(
        "media-inventory", help="List source media identities and timeline usage as JSON"
    )
    inventory.add_argument("input")
    inventory.add_argument("--output", help="Save the private inventory as JSON")
    plan = commands.add_parser("resolve-plan", help="Audit Premiere sources and timeline dependencies for Resolve")
    plan.add_argument("input")
    plan.add_argument("--output", help="Save the private conversion plan as JSON")
    sequences = commands.add_parser(
        "list-sequences", help="List editorial sequences and IDs for individual export"
    )
    sequences.add_argument("input")
    convert = commands.add_parser("convert", help="Export XML, Premiere PRPROJ or Resolve DRP/DRT")
    convert.add_argument("input")
    convert.add_argument("--to", required=True, choices=("fcp7-xml", "prproj", "drp", "drt"))
    convert.add_argument("--output")
    convert.add_argument("--allow-lossy", action="store_true")
    convert.add_argument(
        "--media-folder",
        help="Search this folder for missing media by exact filename (verify matches)",
    )
    convert.add_argument("--report", help="Write the conversion report as JSON")
    convert.add_argument("--sequence-id", help="Export one editorial sequence and dependencies")
    args = parser.parse_args(argv)

    if args.command == "inspect":
        try:
            report = inspect_project(args.input)
        except (OSError, ValueError) as exc:
            print(f"premieresolve: {exc}", file=sys.stderr)
            return 2
        print(json.dumps(report.to_dict(), indent=2))
        return 0
    if args.command in {"media-inventory", "list-sequences", "resolve-plan"}:
        try:
            project_format = detect_format(args.input)
            if args.command == "resolve-plan" and project_format is not ProjectFormat.PREMIERE:
                raise ValueError("Resolve planning requires a Premiere project")
            if project_format is ProjectFormat.PREMIERE:
                result = read_premiere_project(args.input)
            elif project_format in {ProjectFormat.RESOLVE_PROJECT, ProjectFormat.RESOLVE_TIMELINE}:
                result = read_resolve_project(args.input)
            else:
                raise UnsupportedFormatError("Media inventory is not implemented for this format")
            if args.command == "list-sequences":
                print(json.dumps({
                    "sequences": [
                        {"id": sequence.id, "name": sequence.name}
                        for sequence in result.project.sequences if sequence.is_editorial
                    ],
                    "reader_warnings": result.warnings,
                }, indent=2))
                return 0
            data = (plan_resolve(result.project).inventory() if args.command == "resolve-plan"
                    else media_inventory(result.project))
            data["reader_warnings"] = result.warnings
            text = json.dumps(data, indent=2)
            if args.output:
                with open(args.output, "x", encoding="utf-8") as stream:
                    stream.write(text + "\n")
            else:
                print(text)
        except (OSError, ValueError) as exc:
            print(f"premieresolve: {exc}", file=sys.stderr)
            return 2
        return 0
    if args.command == "convert":
        source = args.input
        try:
            project_format = detect_format(source)
            if project_format is ProjectFormat.PREMIERE:
                result = read_premiere_project(source)
            elif project_format in {
                ProjectFormat.RESOLVE_PROJECT,
                ProjectFormat.RESOLVE_TIMELINE,
            }:
                result = read_resolve_project(source)
            else:
                raise UnsupportedFormatError(
                    f"{project_format.value} to {args.to} conversion is not implemented"
                )
            project = result.project
            warnings = result.warnings
            if args.to == "prproj" and project_format not in {
                ProjectFormat.RESOLVE_PROJECT, ProjectFormat.RESOLVE_TIMELINE
            }:
                raise ValueError("PRPROJ export only accepts Resolve DRP/DRT inputs")
            if args.sequence_id:
                project = select_editorial_sequence(project, args.sequence_id)
            if args.media_folder:
                project, relink_warnings = relink_missing_media(project, args.media_folder)
                warnings += relink_warnings
            suffix = '.xml' if args.to == 'fcp7-xml' else '.' + args.to
            output = args.output or str(Path(source).with_suffix(suffix))
            if args.to in ('drp', 'drt') and Path(output).suffix.lower() != suffix:
                raise ValueError(f'Resolve output must have the {suffix} extension')
            writer = {'prproj': write_premiere_project, 'fcp7-xml': write_fcp7_xml,
                      'drp': write_resolve_project, 'drt': write_resolve_project}[args.to]
            report = writer(
                project,
                output,
                source_warnings=warnings,
                allow_lossy=args.allow_lossy,
            )
        except (OSError, ValueError) as exc:
            print(f"premieresolve: {exc}", file=sys.stderr)
            return 2
        report_json = json.dumps(report.to_dict(), indent=2)
        print(report_json)
        if args.report:
            try:
                with open(args.report, "x", encoding="utf-8") as stream:
                    stream.write(report_json + "\n")
            except OSError as exc:
                print(f"premieresolve: could not write report: {exc}", file=sys.stderr)
                return 2
        return 0 if report.succeeded else 3
    return 2
