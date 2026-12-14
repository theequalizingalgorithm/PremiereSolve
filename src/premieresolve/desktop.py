from __future__ import annotations

from datetime import datetime
import json
import platform
from pathlib import Path
import queue
import sys
import threading
import tkinter as tk
from tkinter import filedialog, ttk
import traceback

from premieresolve import __version__
from premieresolve.detect import detect_format
from premieresolve.formats import ProjectFormat, UnsupportedFormatError
from premieresolve.model import Project


def main() -> int:
    try:
        from tkinterdnd2 import DND_FILES, TkinterDnD
    except ImportError:
        print(
            "PremiereSolve Desktop requires the optional 'desktop' dependencies. "
            "Install with: pip install 'premieresolve[desktop]'",
            file=sys.stderr,
        )
        return 2

    try:
        root = TkinterDnD.Tk()
        root.withdraw()
        splash = _StartupSplash(root)
        try:
            app = PremiereSolveWindow(root, DND_FILES)
        finally:
            splash.close()
        root.deiconify()
        app.run()
    except tk.TclError as exc:
        print(f"PremiereSolve Desktop could not start: {exc}", file=sys.stderr)
        return 2
    return 0


class _StartupSplash:
    def __init__(self, root: tk.Tk):
        self.window = tk.Toplevel(root)
        self.window.overrideredirect(True)
        self.window.configure(background="#050811")
        self.image = tk.PhotoImage(file=str(_resource_path("assets/premieresolve-logo.png")))
        scale = max(1, (self.image.width() + 759) // 760, (self.image.height() + 319) // 320)
        self.image = self.image.subsample(scale, scale)
        tk.Label(self.window, image=self.image, borderwidth=0, background="#050811").pack()
        tk.Label(
            self.window,
            text="Starting PremiereSolve...",
            foreground="#ffffff",
            background="#050811",
            font=("TkDefaultFont", 11),
            pady=12,
        ).pack()
        self.window.update_idletasks()
        width, height = self.window.winfo_reqwidth(), self.window.winfo_reqheight()
        x = max(0, (self.window.winfo_screenwidth() - width) // 2)
        y = max(0, (self.window.winfo_screenheight() - height) // 2)
        self.window.geometry(f"+{x}+{y}")
        self.window.update()

    def close(self) -> None:
        self.window.destroy()


class PremiereSolveWindow:
    def __init__(self, root: tk.Tk, drop_files_type: str):
        self.root = root
        self.root.title("PremiereSolve")
        self.root.geometry("760x620")
        self.root.minsize(680, 520)
        self.input_path = tk.StringVar()
        self.output_path = tk.StringVar()
        self.media_folder = tk.StringVar()
        self.output_format = tk.StringVar(value="FCP7 XML")
        self.allow_lossy = tk.BooleanVar(value=False)
        self.individual_timelines = tk.BooleanVar(value=False)
        self.status = tk.StringVar(value="Drop a project file here or choose one below.")
        self.result_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self.busy = False
        self.report_text = ""
        self._logo: tk.PhotoImage | None = None
        self._icon: tk.PhotoImage | None = None

        self._load_branding()
        self._build_layout(drop_files_type)
        self.root.after(100, self._poll_results)

    def run(self) -> None:
        self.root.mainloop()

    def _load_branding(self) -> None:
        logo_path = _resource_path("assets/premieresolve-logo.png")
        icon_path = _resource_path("assets/premieresolve-icon.png")
        if logo_path.is_file():
            try:
                self._logo = tk.PhotoImage(file=str(logo_path))
                factor = max(1, (self._logo.width() + 219) // 220)
                self._logo = self._logo.subsample(factor, factor)
            except tk.TclError:
                self._logo = None
        if icon_path.is_file():
            try:
                self._icon = tk.PhotoImage(file=str(icon_path))
                factor = max(1, (self._icon.width() + 127) // 128)
                self._icon = self._icon.subsample(factor, factor)
                self.root.iconphoto(True, self._icon)
            except tk.TclError:
                self._icon = None

    def _build_layout(self, drop_files_type: str) -> None:
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(4, weight=1)

        header = ttk.Frame(self.root, padding=(22, 18, 22, 8))
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(1, weight=1)
        if self._logo is not None:
            ttk.Label(header, image=self._logo).grid(
                row=0, column=0, rowspan=2, padx=(0, 14), sticky="w"
            )
        ttk.Label(header, text="PremiereSolve", font=("TkDefaultFont", 20, "bold")).grid(
            row=0, column=1, sticky="w"
        )
        ttk.Label(
            header,
            text="Experimental PRPROJ may not open in Premiere and can omit edits, audio and effects.",
            wraplength=560,
        ).grid(row=1, column=1, sticky="w", pady=(4, 0))

        drop = ttk.Label(
            self.root,
            text="Drop a .prproj, .drp, or .drt file here",
            anchor="center",
            relief="groove",
            padding=26,
        )
        drop.grid(row=1, column=0, sticky="ew", padx=22, pady=(8, 12))
        drop.drop_target_register(drop_files_type)
        drop.dnd_bind("<<Drop>>", self._on_drop)

        fields = ttk.Frame(self.root, padding=(22, 0, 22, 8))
        fields.grid(row=2, column=0, sticky="ew")
        fields.columnconfigure(1, weight=1)
        ttk.Label(fields, text="Input").grid(row=0, column=0, sticky="w", padx=(0, 8))
        ttk.Entry(fields, textvariable=self.input_path).grid(row=0, column=1, sticky="ew")
        ttk.Button(fields, text="Browse...", command=self._browse_input).grid(
            row=0, column=2, padx=(8, 0)
        )
        ttk.Label(fields, text="Output").grid(
            row=1, column=0, sticky="w", padx=(0, 8), pady=(8, 0)
        )
        ttk.Entry(fields, textvariable=self.output_path).grid(
            row=1, column=1, sticky="ew", pady=(8, 0)
        )
        ttk.Button(fields, text="Choose...", command=self._browse_output).grid(
            row=1, column=2, padx=(8, 0), pady=(8, 0)
        )
        ttk.Label(fields, text="Media folder").grid(
            row=2, column=0, sticky="w", padx=(0, 8), pady=(8, 0)
        )
        ttk.Entry(fields, textvariable=self.media_folder).grid(
            row=2, column=1, sticky="ew", pady=(8, 0)
        )
        ttk.Button(fields, text="Choose...", command=self._browse_media).grid(
            row=2, column=2, padx=(8, 0), pady=(8, 0)
        )
        self.inventory_button = ttk.Button(
            fields, text="Media inventory...", command=self._start_inventory
        )
        self.inventory_button.grid(row=3, column=1, sticky="w", pady=(8, 0))
        ttk.Label(fields, text="Format").grid(row=4, column=0, sticky="w", pady=(8, 0))
        format_choice = ttk.Combobox(
            fields, textvariable=self.output_format, state="readonly",
            values=("Experimental PRPROJ", "FCP7 XML"),
        )
        format_choice.grid(row=4, column=1, sticky="w", pady=(8, 0))
        format_choice.bind("<<ComboboxSelected>>", self._change_format)
        self.individual_button = ttk.Checkbutton(
            fields,
            text="Also export each editorial timeline as a separate PRPROJ",
            variable=self.individual_timelines,
            state="disabled",
        )
        self.individual_button.grid(row=5, column=1, sticky="w", pady=(8, 0))

        controls = ttk.Frame(self.root, padding=(22, 2, 22, 8))
        controls.grid(row=3, column=0, sticky="ew")
        ttk.Checkbutton(
            controls,
            text="Allow explicitly reported lossy/unsupported mappings",
            variable=self.allow_lossy,
        ).pack(side="left")
        self.convert_button = ttk.Button(
            controls, text="Export", command=self._start_conversion
        )
        self.convert_button.pack(side="right")
        self.inspect_button = ttk.Button(
            controls, text="Inspect", command=self._start_inspection
        )
        self.inspect_button.pack(side="right", padx=(0, 8))
        self.save_report_button = ttk.Button(
            controls, text="Save report...", command=self._save_report, state="disabled"
        )
        self.save_report_button.pack(side="right", padx=(0, 8))

        results = ttk.Frame(self.root, padding=(22, 0, 22, 10))
        results.grid(row=4, column=0, sticky="nsew")
        results.rowconfigure(1, weight=1)
        results.columnconfigure(0, weight=1)
        ttk.Label(results, textvariable=self.status).grid(row=0, column=0, sticky="w")
        self.output = tk.Text(results, wrap="word", height=12, state="disabled")
        self.output.grid(row=1, column=0, sticky="nsew", pady=(6, 0))
        scrollbar = ttk.Scrollbar(results, command=self.output.yview)
        scrollbar.grid(row=1, column=1, sticky="ns", pady=(6, 0))
        self.output.configure(yscrollcommand=scrollbar.set)
        ttk.Label(
            self.root,
            text="Experimental output is not validated. Preserve the source and review the report.",
            padding=(22, 0, 22, 14),
        ).grid(row=5, column=0, sticky="w")

    def _on_drop(self, event: object) -> None:
        paths = self.root.tk.splitlist(getattr(event, "data", ""))
        if paths:
            self._set_input(Path(paths[0]))

    def _browse_input(self) -> None:
        filename = filedialog.askopenfilename(
            title="Choose a Premiere or Resolve project",
            filetypes=[
                ("Supported project files", "*.prproj *.drp *.drt"),
                ("All files", "*"),
            ],
        )
        if filename:
            self._set_input(Path(filename))

    def _set_input(self, path: Path) -> None:
        self.input_path.set(str(path))
        try:
            detected = detect_format(path)
            if detected is ProjectFormat.PREMIERE:
                self.output_format.set("FCP7 XML")
                self.output_path.set(str(path.with_suffix(".xml")))
                self._change_format()
                if not self.busy:
                    self.convert_button.configure(state="normal")
                self.status.set("Detected PRPROJ. FCP7 XML interchange export is available.")
            else:
                self.output_format.set("Experimental PRPROJ")
                self.output_path.set(str(path.with_suffix(".prproj")))
                self._change_format()
                if not self.busy:
                    self.convert_button.configure(state="normal")
                self.status.set(
                    f"Detected {detected.value.upper()}. Experimental PRPROJ export is unverified."
                )
        except (OSError, ValueError) as exc:
            self.convert_button.configure(state="disabled")
            self.status.set(f"Could not identify input: {exc}")

    def _change_format(self, _event: object = None) -> None:
        native = self.output_format.get() == "Experimental PRPROJ"
        self.individual_button.configure(state="normal" if native else "disabled")
        if not native:
            self.individual_timelines.set(False)
        suffix = ".prproj" if native else ".xml"
        if self.output_path.get():
            self.output_path.set(str(Path(self.output_path.get()).with_suffix(suffix)))

    def _browse_output(self) -> None:
        native = self.output_format.get() == "Experimental PRPROJ"
        filename = filedialog.asksaveasfilename(
            title="Save experimental PRPROJ" if native else "Save FCP7 XML interchange",
            defaultextension=".prproj" if native else ".xml",
            filetypes=[("Premiere project", "*.prproj")] if native else [("FCP7 XML", "*.xml")],
            initialfile=Path(self.output_path.get() or ("project.prproj" if native else "project.xml")).name,
        )
        if filename:
            self.output_path.set(filename)

    def _browse_media(self) -> None:
        folder = filedialog.askdirectory(title="Choose folder containing missing media")
        if folder:
            self.media_folder.set(folder)

    def _start_conversion(self) -> None:
        if self.busy:
            return
        source = Path(self.input_path.get()).expanduser()
        destination = Path(self.output_path.get()).expanduser()
        if not source.is_file():
            self._show_result("error", "Choose an existing project file.")
            return
        if not destination.name:
            self._show_result("error", "Choose an output path.")
            return
        self.busy = True
        self.convert_button.configure(state="disabled")
        self.inspect_button.configure(state="disabled")
        self.inventory_button.configure(state="disabled")
        self.status.set("Reading project and preparing conversion report...")
        threading.Thread(
            target=self._convert_worker,
            args=(source, destination, self.allow_lossy.get(), self.media_folder.get(),
                  self.output_format.get(), self.individual_timelines.get()),
            daemon=True,
        ).start()

    def _start_inspection(self) -> None:
        if self.busy:
            return
        source = Path(self.input_path.get()).expanduser()
        if not source.is_file():
            self._show_result("error", "Choose an existing project file.")
            return
        self.busy = True
        self.convert_button.configure(state="disabled")
        self.inspect_button.configure(state="disabled")
        self.inventory_button.configure(state="disabled")
        self.status.set("Inspecting project structure...")
        threading.Thread(target=self._inspect_worker, args=(source,), daemon=True).start()

    def _start_inventory(self) -> None:
        if self.busy:
            return
        source = Path(self.input_path.get()).expanduser()
        if not source.is_file():
            self._show_result("error", "Choose an existing project file.")
            return
        self.busy = True
        self.convert_button.configure(state="disabled")
        self.inspect_button.configure(state="disabled")
        self.inventory_button.configure(state="disabled")
        self.status.set("Reading media identities and timeline usage...")
        threading.Thread(target=self._inventory_worker, args=(source,), daemon=True).start()

    def _inspect_worker(self, source: Path) -> None:
        try:
            from premieresolve.readers.archive_inspector import inspect_project

            self.result_queue.put(("inspection", inspect_project(source).to_dict()))
        except (OSError, ValueError) as exc:
            self.result_queue.put(("error", _error_message("inspect", source, str(exc))))
        except Exception:
            self.result_queue.put(("error", _error_message("inspect", source, traceback.format_exc())))

    def _inventory_worker(self, source: Path) -> None:
        try:
            from premieresolve.converters.media_inventory import media_inventory

            project, warnings = _read_source_project(source)
            inventory = media_inventory(project)
            inventory["reader_warnings"] = warnings
            self.result_queue.put(("inventory", inventory))
        except (OSError, ValueError) as exc:
            self.result_queue.put(("error", _error_message("media inventory", source, str(exc))))
        except Exception:
            self.result_queue.put(("error", _error_message("media inventory", source, traceback.format_exc())))

    def _convert_worker(
        self, source: Path, destination: Path, allow_lossy: bool, media_folder: str,
        output_format: str = "FCP7 XML", individual_timelines: bool = False,
    ) -> None:
        try:
            from premieresolve.converters.relink import relink_missing_media
            from premieresolve.converters.sequence_selection import select_editorial_sequence
            from premieresolve.writers.fcp7 import write_fcp7_xml
            from premieresolve.writers.premiere import write_premiere_project

            project, warnings = _read_source_project(source)
            if output_format == "Experimental PRPROJ" and project.native_format not in {"drp", "drt"}:
                raise ValueError("Experimental PRPROJ export only accepts Resolve DRP/DRT inputs")
            if individual_timelines and output_format != "Experimental PRPROJ":
                raise ValueError("Individual timeline projects require Experimental PRPROJ output")
            if media_folder.strip():
                project, relink_warnings = relink_missing_media(project, media_folder)
                warnings += relink_warnings
            writer = write_premiere_project if output_format == "Experimental PRPROJ" else write_fcp7_xml
            report = writer(
                project,
                destination,
                source_warnings=warnings,
                allow_lossy=allow_lossy,
            )
            if individual_timelines and report.succeeded:
                results = []
                for index, sequence in enumerate(
                    (item for item in project.sequences if not item.is_multicam), start=1
                ):
                    path = destination.with_name(
                        f"{destination.stem}-timeline-{index:03d}.prproj"
                    )
                    result = {"sequence_id": sequence.id, "sequence_name": sequence.name,
                              "requested_path": str(path)}
                    try:
                        selected = select_editorial_sequence(project, sequence.id)
                        individual_report = writer(
                            selected, path, source_warnings=warnings, allow_lossy=allow_lossy
                        )
                        result["report"] = individual_report.to_dict()
                    except (OSError, ValueError) as exc:
                        result["report"] = {"succeeded": False, "error": str(exc)}
                    results.append(result)
                self.result_queue.put(("batch-report", {
                    "succeeded": bool(results) and all(
                        item["report"]["succeeded"] for item in results
                    ),
                    "project": report.to_dict(),
                    "individual_timelines": results,
                }))
                return
            self.result_queue.put(("report", report.to_dict()))
        except (OSError, ValueError) as exc:
            self.result_queue.put(("error", _error_message(f"export to {output_format}", source, str(exc))))
        except Exception:
            self.result_queue.put(("error", _error_message(f"export to {output_format}", source, traceback.format_exc())))

    def _poll_results(self) -> None:
        try:
            kind, payload = self.result_queue.get_nowait()
        except queue.Empty:
            self.root.after(100, self._poll_results)
            return
        self.busy = False
        self.convert_button.configure(state="normal")
        self.inspect_button.configure(state="normal")
        self.inventory_button.configure(state="normal")
        self._show_result(kind, payload)
        self.root.after(100, self._poll_results)

    def _show_result(self, kind: str, payload: object) -> None:
        if kind == "error":
            self.status.set("Operation could not run.")
            text = str(payload)
        elif kind == "inspection":
            self.status.set("Inspection complete; counts do not guarantee conversion fidelity.")
            text = json.dumps(payload, indent=2)
        elif kind == "inventory":
            self.status.set("Media inventory complete; the report contains private paths.")
            text = json.dumps(payload, indent=2)
        elif kind == "batch-report":
            assert isinstance(payload, dict)
            self.status.set(
                "Project and timeline outputs created; Premiere compatibility is not verified."
                if payload.get("succeeded")
                else "Project created, but some timeline outputs failed; review report."
            )
            text = json.dumps(payload, indent=2)
        else:
            report = payload
            assert isinstance(report, dict)
            self.status.set(
                "Output created; review report. Premiere compatibility is not verified."
                if report.get("succeeded") and report.get("target_format") == "prproj"
                else "Output created." if report.get("succeeded") else self._no_output_message(report)
            )
            text = json.dumps(report, indent=2)
        self.report_text = text
        self.save_report_button.configure(state="normal")
        self.output.configure(state="normal")
        self.output.delete("1.0", "end")
        self.output.insert("1.0", text)
        self.output.configure(state="disabled")

    def _no_output_message(self, report: dict) -> str:
        """Explain why an export produced nothing, so the user knows what to change."""
        gated = any(
            issue.get("severity") in {"loss", "unsupported"} for issue in report.get("issues", [])
        )
        if gated and not self.allow_lossy.get():
            return (
                "No output was created: the report lists unsupported or lossy mappings. "
                "Tick 'Allow explicitly reported lossy/unsupported mappings' and export again."
            )
        return "No output was created; see the report for the reason."

    def _save_report(self) -> None:
        filename = filedialog.asksaveasfilename(
            title="Save conversion report",
            defaultextension=".txt",
            filetypes=[("Text file", "*.txt"), ("All files", "*")],
        )
        if not filename:
            return
        try:
            with open(filename, "x", encoding="utf-8") as stream:
                stream.write(self.report_text + "\n")
        except OSError as exc:
            self.status.set(f"Could not save report: {exc}")
        else:
            self.status.set(f"Report saved to {filename}")


def diagnostics_directory() -> Path:
    """Folder for error diagnostics that survive a crash or a closed window."""
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Logs" / "PremiereSolve"
    return Path.home() / ".premieresolve" / "logs"


def write_diagnostics(operation: str, source: Path | None, details: str) -> Path | None:
    """Write a plain-text error report and return its path, or None if it cannot be saved.

    The file names the input file only, not its folder, so it can be shared without
    exposing the full path of the project.
    """
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    lines = [
        "PremiereSolve error report",
        f"Created: {datetime.now().isoformat(timespec='seconds')}",
        f"App version: {__version__}",
        f"Operation: {operation}",
        f"Input file: {source.name if source else '(none)'}",
        f"Platform: {platform.platform()}",
        f"Python: {platform.python_version()}",
        "",
        details.rstrip(),
        "",
    ]
    try:
        folder = diagnostics_directory()
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"premieresolve-error-{stamp}.txt"
        with open(path, "x", encoding="utf-8") as stream:
            stream.write("\n".join(lines))
    except OSError:
        return None
    return path


def _error_message(operation: str, source: Path | None, details: str) -> str:
    path = write_diagnostics(operation, source, details)
    location = f"\n\nDiagnostics saved to:\n{path}" if path else "\n\nDiagnostics could not be saved."
    return details.rstrip() + location


def _read_source_project(source: Path) -> tuple[Project, tuple[str, ...]]:
    from premieresolve.readers.premiere import read_premiere_project
    from premieresolve.readers.resolve import read_resolve_project

    detected = detect_format(source)
    if detected is ProjectFormat.PREMIERE:
        result = read_premiere_project(source)
    elif detected in {ProjectFormat.RESOLVE_PROJECT, ProjectFormat.RESOLVE_TIMELINE}:
        result = read_resolve_project(source)
    else:
        raise UnsupportedFormatError(
            f"Reading {detected.value.upper()} projects is not implemented"
        )
    return result.project, result.warnings


def _resource_path(relative_path: str) -> Path:
    bundle_root = getattr(sys, "_MEIPASS", None)
    if bundle_root:
        return Path(bundle_root) / relative_path
    return Path(__file__).resolve().parents[2] / relative_path


if __name__ == "__main__":
    raise SystemExit(main())
