from __future__ import annotations

from datetime import datetime
import json
import platform
from pathlib import Path
import queue
import re
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, ttk
import traceback

from premieresolve import __version__
from premieresolve.detect import detect_format
from premieresolve.formats import ProjectFormat, UnsupportedFormatError
from premieresolve.model import Project

# Palette taken from the PremiereSolve logo: black field, off-white type, blue and cyan
# gradients, and the pink accent.
BACKGROUND = "#0a0e16"
PANEL = "#121a27"
FIELD = "#1a2435"
TEXT = "#eef2f7"
MUTED = "#8b96ab"
BLUE = "#0078d8"
BLUE_DEEP = "#0048c0"
CYAN = "#00c0f0"
PINK = "#f03078"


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
        self.window.configure(background=BACKGROUND)
        self.image = tk.PhotoImage(file=str(_resource_path("assets/premieresolve-logo.png")))
        scale = max(1, (self.image.width() + 759) // 760, (self.image.height() + 319) // 320)
        self.image = self.image.subsample(scale, scale)
        tk.Label(self.window, image=self.image, borderwidth=0, background=BACKGROUND).pack()
        tk.Label(
            self.window,
            text="Starting PremiereSolve...",
            foreground=TEXT,
            background=BACKGROUND,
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
        self.root.geometry("820x680")
        self.root.minsize(720, 600)
        self.root.configure(background=BACKGROUND)
        self.input_path = tk.StringVar()
        self.destination = tk.StringVar()
        self.media_folder = tk.StringVar()
        self.status = tk.StringVar(value="Drop a project here, choose a destination, then export.")
        self.result_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self.busy = False
        self.report_text = ""
        self.export_folder: Path | None = None
        self._logo: tk.PhotoImage | None = None
        self._icon: tk.PhotoImage | None = None

        self._configure_style()
        self._load_branding()
        self._build_layout(drop_files_type)
        self.root.after(100, self._poll_results)

    def run(self) -> None:
        self.root.mainloop()

    def _configure_style(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(".", background=BACKGROUND, foreground=TEXT, font=("TkDefaultFont", 11))
        style.configure("Panel.TFrame", background=PANEL)
        style.configure("Title.TLabel", background=BACKGROUND, foreground=TEXT,
                        font=("TkDefaultFont", 22, "bold"))
        style.configure("Muted.TLabel", background=BACKGROUND, foreground=MUTED)
        style.configure("Panel.TLabel", background=PANEL, foreground=TEXT)
        style.configure("PanelMuted.TLabel", background=PANEL, foreground=MUTED)
        style.configure("Status.TLabel", background=PANEL, foreground=CYAN)
        style.configure("TEntry", fieldbackground=FIELD, foreground=TEXT, bordercolor=FIELD,
                        lightcolor=FIELD, darkcolor=FIELD, insertcolor=TEXT, padding=6)
        style.configure("TButton", background=FIELD, foreground=TEXT, bordercolor=FIELD,
                        lightcolor=FIELD, darkcolor=FIELD, padding=(14, 8), relief="flat")
        style.map("TButton", background=[("active", PANEL), ("disabled", PANEL)],
                  foreground=[("disabled", MUTED)])
        style.configure("Accent.TButton", background=BLUE, foreground="#ffffff",
                        bordercolor=BLUE, lightcolor=BLUE, darkcolor=BLUE, padding=(22, 10))
        style.map("Accent.TButton", background=[("active", BLUE_DEEP), ("disabled", FIELD)],
                  foreground=[("disabled", MUTED)])
        style.configure("Link.TButton", background=BACKGROUND, foreground=CYAN,
                        bordercolor=BACKGROUND, lightcolor=BACKGROUND, darkcolor=BACKGROUND,
                        padding=(4, 4))
        style.map("Link.TButton", foreground=[("active", TEXT)], background=[("active", BACKGROUND)])

    def _load_branding(self) -> None:
        logo_path = _resource_path("assets/premieresolve-logo.png")
        icon_path = _resource_path("assets/premieresolve-icon.png")
        if logo_path.is_file():
            try:
                self._logo = tk.PhotoImage(file=str(logo_path))
                factor = max(1, (self._logo.width() + 139) // 140)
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

        header = ttk.Frame(self.root, padding=(28, 24, 28, 8), style="TFrame")
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(1, weight=1)
        if self._logo is not None:
            tk.Label(header, image=self._logo, background=BACKGROUND, borderwidth=0).grid(
                row=0, column=0, sticky="w", padx=(0, 16)
            )
        ttk.Label(header, text="PremiereSolve", style="Title.TLabel").grid(row=0, column=1, sticky="w")
        ttk.Label(header, text="Resolve and Premiere project translation", style="Muted.TLabel").grid(
            row=1, column=1, sticky="w", pady=(2, 0)
        )

        drop = tk.Label(
            self.root,
            text="Drop a .drp, .drt or .prproj here\nor click to choose one",
            background=PANEL,
            foreground=MUTED,
            font=("TkDefaultFont", 13),
            highlightthickness=2,
            highlightbackground=BLUE,
            highlightcolor=CYAN,
            padx=20,
            pady=26,
            cursor="hand2",
        )
        drop.grid(row=1, column=0, sticky="ew", padx=28, pady=(8, 16))
        drop.bind("<Button-1>", lambda _event: self._browse_input())
        drop.drop_target_register(drop_files_type)
        drop.dnd_bind("<<Drop>>", self._on_drop)
        self.drop_label = drop

        panel = ttk.Frame(self.root, padding=(22, 18, 22, 18), style="Panel.TFrame")
        panel.grid(row=2, column=0, sticky="ew", padx=28)
        panel.columnconfigure(1, weight=1)
        ttk.Label(panel, text="Project", style="PanelMuted.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Entry(panel, textvariable=self.input_path, state="readonly").grid(
            row=0, column=1, sticky="ew", padx=12
        )
        ttk.Label(panel, text="Destination", style="PanelMuted.TLabel").grid(
            row=1, column=0, sticky="w", pady=(12, 0)
        )
        ttk.Entry(panel, textvariable=self.destination).grid(
            row=1, column=1, sticky="ew", padx=12, pady=(12, 0)
        )
        ttk.Button(panel, text="Choose folder", command=self._browse_destination).grid(
            row=1, column=2, pady=(12, 0)
        )
        ttk.Label(panel, text="Media folder", style="PanelMuted.TLabel").grid(
            row=2, column=0, sticky="w", pady=(12, 0)
        )
        ttk.Entry(panel, textvariable=self.media_folder).grid(
            row=2, column=1, sticky="ew", padx=12, pady=(12, 0)
        )
        ttk.Button(panel, text="Choose folder", command=self._browse_media).grid(
            row=2, column=2, pady=(12, 0)
        )

        actions = ttk.Frame(self.root, padding=(28, 16, 28, 8))
        actions.grid(row=3, column=0, sticky="ew")
        actions.columnconfigure(1, weight=1)
        self.export_button = ttk.Button(
            actions, text="Export", style="Accent.TButton", command=self._start_export, state="disabled"
        )
        self.export_button.grid(row=0, column=0, sticky="w")
        ttk.Label(actions, textvariable=self.status, style="Status.TLabel").grid(
            row=0, column=1, sticky="w", padx=16
        )
        self.inventory_button = ttk.Button(
            actions, text="Media inventory", style="Link.TButton", command=self._start_inventory
        )
        self.inventory_button.grid(row=0, column=2, sticky="e")
        self.open_button = ttk.Button(
            actions, text="Open folder", style="Link.TButton", command=self._open_export_folder,
            state="disabled",
        )
        self.open_button.grid(row=0, column=3, sticky="e", padx=(8, 0))

        results = ttk.Frame(self.root, padding=(28, 0, 28, 20), style="TFrame")
        results.grid(row=4, column=0, sticky="nsew")
        results.rowconfigure(0, weight=1)
        results.columnconfigure(0, weight=1)
        self.output = tk.Text(
            results, wrap="word", height=12, state="disabled", background=PANEL,
            foreground=TEXT, insertbackground=TEXT, relief="flat", padx=16, pady=14,
            highlightthickness=0, font=("TkDefaultFont", 11),
        )
        self.output.grid(row=0, column=0, sticky="nsew")
        self.output.tag_configure("heading", foreground=CYAN, font=("TkDefaultFont", 12, "bold"))
        self.output.tag_configure("loss", foreground=TEXT)
        self.output.tag_configure("unsupported", foreground=PINK)
        self.output.tag_configure("error", foreground=PINK, font=("TkDefaultFont", 11, "bold"))
        self.output.tag_configure("muted", foreground=MUTED)
        scrollbar = ttk.Scrollbar(results, command=self.output.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.output.configure(yscrollcommand=scrollbar.set)

    def _on_drop(self, event: object) -> None:
        paths = self.root.tk.splitlist(getattr(event, "data", ""))
        if paths:
            self._set_input(Path(paths[0]))

    def _browse_input(self) -> None:
        filename = filedialog.askopenfilename(
            title="Choose a Premiere or Resolve project",
            filetypes=[("Supported project files", "*.prproj *.drp *.drt"), ("All files", "*")],
        )
        if filename:
            self._set_input(Path(filename))

    def _set_input(self, path: Path) -> None:
        self.input_path.set(str(path))
        try:
            detected = detect_format(path)
        except (OSError, ValueError) as exc:
            self.export_button.configure(state="disabled")
            self.status.set(f"Could not identify input: {exc}")
            return
        if not self.destination.get():
            self.destination.set(str(path.parent))
        if self.busy:
            return
        self.export_button.configure(state="normal")
        if detected is ProjectFormat.PREMIERE:
            self.status.set("Premiere project detected. Export creates an FCP7 XML interchange file.")
        else:
            self.status.set("Resolve project detected. Export creates a Premiere project package.")

    def _browse_destination(self) -> None:
        folder = filedialog.askdirectory(title="Choose where to create the export")
        if folder:
            self.destination.set(folder)

    def _browse_media(self) -> None:
        folder = filedialog.askdirectory(title="Choose folder containing missing media")
        if folder:
            self.media_folder.set(folder)

    def _start_export(self) -> None:
        if self.busy:
            return
        source = Path(self.input_path.get()).expanduser()
        destination = Path(self.destination.get()).expanduser()
        if not source.is_file():
            self._show_result("error", "Choose an existing project file.")
            return
        if not destination.is_dir():
            self._show_result("error", "Choose an existing destination folder.")
            return
        self._set_busy(True)
        self.status.set("Exporting...")
        threading.Thread(
            target=self._export_worker,
            args=(source, destination, self.media_folder.get().strip()),
            daemon=True,
        ).start()

    def _start_inventory(self) -> None:
        if self.busy:
            return
        source = Path(self.input_path.get()).expanduser()
        if not source.is_file():
            self._show_result("error", "Choose an existing project file.")
            return
        self._set_busy(True)
        self.status.set("Reading media identities and timeline usage...")
        threading.Thread(target=self._inventory_worker, args=(source,), daemon=True).start()

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        state = "disabled" if busy else "normal"
        self.export_button.configure(state=state)
        self.inventory_button.configure(state=state)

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

    def _export_worker(self, source: Path, destination: Path, media_folder: str) -> None:
        try:
            from premieresolve.converters.relink import relink_missing_media
            from premieresolve.converters.sequence_selection import select_editorial_sequence
            from premieresolve.writers.fcp7 import write_fcp7_xml
            from premieresolve.writers.premiere import write_premiere_project

            project, warnings = _read_source_project(source)
            if media_folder:
                project, relink_warnings = relink_missing_media(project, media_folder)
                warnings += relink_warnings
            if project.native_format in {"drp", "drt"}:
                package = _unique_directory(destination / source.stem)
                package.mkdir(parents=True)
                report = write_premiere_project(
                    project, package / f"{source.stem}.prproj",
                    source_warnings=warnings, allow_lossy=True,
                )
                timelines = []
                if project.native_format == "drp":
                    timeline_dir = package / "Timelines"
                    timeline_dir.mkdir()
                    for sequence in (item for item in project.sequences if not item.is_multicam):
                        path = timeline_dir / f"{_safe_name(sequence.name)}.prproj"
                        entry = {"sequence_name": sequence.name, "path": str(path)}
                        try:
                            selected = select_editorial_sequence(project, sequence.id)
                            entry["report"] = write_premiere_project(
                                selected, _unique_file(path), source_warnings=warnings,
                                allow_lossy=True,
                            ).to_dict()
                        except (OSError, ValueError) as exc:
                            entry["report"] = {"succeeded": False, "error": str(exc)}
                        timelines.append(entry)
                folder = package
                main_report = report.to_dict()
            else:
                folder = destination
                output = _unique_file(destination / f"{source.stem}.xml")
                report = write_fcp7_xml(project, output, source_warnings=warnings, allow_lossy=True)
                main_report = report.to_dict()
                timelines = []
            summary = {
                "source": str(source),
                "folder": str(folder),
                "project": main_report,
                "timelines": timelines,
            }
            report_path = _unique_file(folder / f"{source.stem}.report.json")
            report_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
            summary["report_path"] = str(report_path)
            self.result_queue.put(("export", summary))
        except (OSError, ValueError) as exc:
            self.result_queue.put(("error", _error_message("export", source, str(exc))))
        except Exception:
            self.result_queue.put(("error", _error_message("export", source, traceback.format_exc())))

    def _poll_results(self) -> None:
        try:
            kind, payload = self.result_queue.get_nowait()
        except queue.Empty:
            self.root.after(100, self._poll_results)
            return
        self._set_busy(False)
        self._show_result(kind, payload)
        self.root.after(100, self._poll_results)

    def _show_result(self, kind: str, payload: object) -> None:
        if kind == "error":
            self.status.set("Export failed. See the message below.")
            self._write_output([("error", str(payload))])
            return
        if kind == "inventory":
            self.status.set("Media inventory complete; it contains private paths.")
            self.report_text = json.dumps(payload, indent=2)
            self._write_output([("muted", self.report_text)])
            return
        summary = payload
        assert isinstance(summary, dict)
        self.export_folder = Path(str(summary["folder"]))
        self.open_button.configure(state="normal")
        self.report_text = json.dumps(summary, indent=2)
        project_report = summary["project"]
        ok = bool(project_report.get("succeeded"))
        self.status.set(("Exported to " if ok else "Export finished with errors in ") + str(self.export_folder.name))
        self._write_output(_summary_lines(summary))

    def _write_output(self, lines: list[tuple[str, str]]) -> None:
        self.output.configure(state="normal")
        self.output.delete("1.0", "end")
        for tag, text in lines:
            self.output.insert("end", text + "\n", tag)
        self.output.configure(state="disabled")

    def _open_export_folder(self) -> None:
        if self.export_folder is None or not self.export_folder.is_dir():
            return
        if sys.platform == "darwin":
            subprocess.run(["open", str(self.export_folder)], check=False)
        elif sys.platform == "win32":
            subprocess.run(["explorer", str(self.export_folder)], check=False)
        else:
            subprocess.run(["xdg-open", str(self.export_folder)], check=False)


def _summary_lines(summary: dict) -> list[tuple[str, str]]:
    """Plain-language export summary: what was written and each item to review."""
    project = summary["project"]
    lines: list[tuple[str, str]] = []
    lines.append(("heading", "Written"))
    lines.append(("muted", summary["folder"]))
    for timeline in summary.get("timelines", []):
        report = timeline.get("report", {})
        state = "ok" if report.get("succeeded") else "failed"
        lines.append(("muted", f"  {timeline['sequence_name']}: {state}  ({timeline['path']})"))
    lines.append(("heading", "Items to review"))
    issues = project.get("issues", [])
    if not issues:
        lines.append(("muted", "No discrepancies were reported."))
    for issue in issues:
        severity = issue.get("severity", "")
        tag = "error" if severity == "error" else "unsupported" if severity == "unsupported" else "loss"
        lines.append((tag, f"{severity.upper():<11} {issue.get('code', '')}: {issue.get('message', '')}"))
    lines.append(("muted", f"Full report: {summary.get('report_path', '')}"))
    return lines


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


def _safe_name(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|]+', "_", name).strip().strip(".")
    return cleaned or "Timeline"


def _unique_file(path: Path) -> Path:
    """Return path, or the first free 'name (n).ext' beside it; existing files are never replaced."""
    candidate = path
    counter = 2
    while candidate.exists():
        candidate = path.with_name(f"{path.stem} ({counter}){path.suffix}")
        counter += 1
    return candidate


def _unique_directory(path: Path) -> Path:
    candidate = path
    counter = 2
    while candidate.exists():
        candidate = path.with_name(f"{path.name} ({counter})")
        counter += 1
    return candidate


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
