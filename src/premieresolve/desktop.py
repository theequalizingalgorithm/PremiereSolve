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
# gradients, and the pink accent. Tk cannot draw true translucency, so the "glass" look is
# built from layered gradients, light edges and rounded panels in these colors.
BACKGROUND = "#05080f"
BACKGROUND_TOP = "#0a2a57"
GLASS = "#13213a"
GLASS_DEEP = "#0b1526"
GLASS_EDGE = "#2c4f7c"
FIELD = "#0e1a2e"
TEXT = "#eef2f7"
MUTED = "#8fa0bb"
BLUE = "#0078d8"
BLUE_DEEP = "#0048c0"
CYAN = "#00c0f0"
PINK = "#f03078"


def _blend(top: str, bottom: str, amount: float) -> str:
    a = [int(top[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(bottom[i:i + 2], 16) for i in (1, 3, 5)]
    mixed = [round(x + (y - x) * amount) for x, y in zip(a, b)]
    return "#%02x%02x%02x" % tuple(mixed)


def _rounded_card(canvas: tk.Canvas, x1: float, y1: float, x2: float, y2: float, radius: float) -> None:
    """Draw a rounded glass panel with a light top edge."""
    points = [
        x1 + radius, y1, x2 - radius, y1, x2, y1, x2, y1 + radius,
        x2, y2 - radius, x2, y2, x2 - radius, y2, x1 + radius, y2,
        x1, y2, x1, y2 - radius, x1, y1 + radius, x1, y1,
    ]
    canvas.create_polygon(points, smooth=True, fill=GLASS, outline=GLASS_EDGE, width=1, tags="glass")
    canvas.create_line(x1 + radius, y1 + 1, x2 - radius, y1 + 1, fill="#3d6aa3", tags="glass")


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
        self.root.title(f"PremiereSolve {__version__} — Alpha")
        self.root.geometry("860x760")
        self.root.minsize(760, 660)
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
        style.configure(".", background=GLASS, foreground=TEXT, font=("TkDefaultFont", 11))
        style.configure("Glass.TFrame", background=GLASS)
        style.configure("Title.TLabel", background=GLASS, foreground=TEXT,
                        font=("TkDefaultFont", 22, "bold"))
        style.configure("Glass.TLabel", background=GLASS, foreground=TEXT)
        style.configure("Muted.TLabel", background=GLASS, foreground=MUTED)
        style.configure("Status.TLabel", background=GLASS, foreground=CYAN)
        style.configure("Drop.TLabel", background=GLASS_DEEP, foreground=MUTED,
                        font=("TkDefaultFont", 13), padding=18)
        style.configure("TEntry", fieldbackground=FIELD, foreground=TEXT, bordercolor=GLASS_EDGE,
                        lightcolor=GLASS_EDGE, darkcolor=GLASS_EDGE, insertcolor=TEXT, padding=8)
        style.configure("TButton", background=FIELD, foreground=TEXT, bordercolor=GLASS_EDGE,
                        lightcolor=GLASS_EDGE, darkcolor=GLASS_EDGE, padding=(14, 8), relief="flat")
        style.map("TButton", background=[("active", GLASS_EDGE), ("disabled", GLASS)],
                  foreground=[("disabled", MUTED)])
        style.configure("Accent.TButton", background=BLUE, foreground="#ffffff",
                        bordercolor=CYAN, lightcolor=CYAN, darkcolor=BLUE_DEEP, padding=(24, 10))
        style.map("Accent.TButton", background=[("active", CYAN), ("disabled", FIELD)],
                  foreground=[("disabled", MUTED)])
        style.configure("Link.TButton", background=GLASS, foreground=CYAN, bordercolor=GLASS,
                        lightcolor=GLASS, darkcolor=GLASS, padding=(6, 6))
        style.map("Link.TButton", foreground=[("active", TEXT)], background=[("active", GLASS)])
        style.configure("Vertical.TScrollbar", background=GLASS_EDGE, troughcolor=GLASS_DEEP,
                        bordercolor=GLASS_DEEP, arrowcolor=TEXT)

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
        self.canvas = tk.Canvas(self.root, highlightthickness=0, background=BACKGROUND, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", self._redraw)

        self.header = ttk.Frame(self.canvas, style="Glass.TFrame", padding=(26, 18))
        self.header.columnconfigure(1, weight=1)
        if self._logo is not None:
            tk.Label(self.header, image=self._logo, background=GLASS, borderwidth=0).grid(
                row=0, column=0, rowspan=2, sticky="w", padx=(0, 18)
            )
        ttk.Label(self.header, text="PremiereSolve", style="Title.TLabel").grid(row=0, column=1, sticky="sw")
        ttk.Label(self.header, text="Resolve and Premiere project translation", style="Muted.TLabel").grid(
            row=1, column=1, sticky="nw", pady=(2, 0)
        )

        self.drop_card = ttk.Frame(self.canvas, style="Glass.TFrame", padding=0)
        self.drop_label = ttk.Label(
            self.drop_card,
            text="Drop a .drp, .drt or .prproj here, or click to choose one",
            style="Drop.TLabel", anchor="center", cursor="hand2",
        )
        self.drop_label.pack(fill="both", expand=True, padx=2, pady=2)
        self.drop_label.bind("<Button-1>", lambda _event: self._browse_input())
        self.drop_label.drop_target_register(drop_files_type)
        self.drop_label.dnd_bind("<<Drop>>", self._on_drop)

        self.settings_card = ttk.Frame(self.canvas, style="Glass.TFrame", padding=(22, 18))
        self.settings_card.columnconfigure(1, weight=1)
        ttk.Label(self.settings_card, text="Project", style="Muted.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Entry(self.settings_card, textvariable=self.input_path, state="readonly").grid(
            row=0, column=1, sticky="ew", padx=12
        )
        ttk.Label(self.settings_card, text="Destination", style="Muted.TLabel").grid(
            row=1, column=0, sticky="w", pady=(12, 0)
        )
        ttk.Entry(self.settings_card, textvariable=self.destination).grid(
            row=1, column=1, sticky="ew", padx=12, pady=(12, 0)
        )
        ttk.Button(self.settings_card, text="Choose folder", command=self._browse_destination).grid(
            row=1, column=2, pady=(12, 0)
        )
        ttk.Label(self.settings_card, text="Media folder", style="Muted.TLabel").grid(
            row=2, column=0, sticky="w", pady=(12, 0)
        )
        ttk.Entry(self.settings_card, textvariable=self.media_folder).grid(
            row=2, column=1, sticky="ew", padx=12, pady=(12, 0)
        )
        ttk.Button(self.settings_card, text="Choose folder", command=self._browse_media).grid(
            row=2, column=2, pady=(12, 0)
        )

        self.actions_card = ttk.Frame(self.canvas, style="Glass.TFrame", padding=(22, 12))
        self.actions_card.columnconfigure(1, weight=1)
        self.export_button = ttk.Button(
            self.actions_card, text="Export", style="Accent.TButton",
            command=self._start_export, state="disabled",
        )
        self.export_button.grid(row=0, column=0, sticky="w")
        ttk.Label(self.actions_card, textvariable=self.status, style="Status.TLabel").grid(
            row=0, column=1, sticky="w", padx=16
        )
        self.inventory_button = ttk.Button(
            self.actions_card, text="Media inventory", style="Link.TButton", command=self._start_inventory
        )
        self.inventory_button.grid(row=0, column=2, sticky="e")
        self.open_button = ttk.Button(
            self.actions_card, text="Open folder", style="Link.TButton",
            command=self._open_export_folder, state="disabled",
        )
        self.open_button.grid(row=0, column=3, sticky="e", padx=(8, 0))

        self.results_card = ttk.Frame(self.canvas, style="Glass.TFrame", padding=(16, 14))
        self.results_card.rowconfigure(0, weight=1)
        self.results_card.columnconfigure(0, weight=1)
        self.output = tk.Text(
            self.results_card, wrap="word", height=12, state="disabled", background=GLASS_DEEP,
            foreground=TEXT, insertbackground=TEXT, relief="flat", padx=16, pady=14,
            highlightthickness=0, borderwidth=0, font=("TkDefaultFont", 11),
        )
        self.output.grid(row=0, column=0, sticky="nsew")
        self.output.tag_configure("heading", foreground=CYAN, font=("TkDefaultFont", 12, "bold"))
        self.output.tag_configure("loss", foreground=TEXT)
        self.output.tag_configure("unsupported", foreground=PINK)
        self.output.tag_configure("error", foreground=PINK, font=("TkDefaultFont", 11, "bold"))
        self.output.tag_configure("muted", foreground=MUTED)
        scrollbar = ttk.Scrollbar(self.results_card, command=self.output.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.output.configure(yscrollcommand=scrollbar.set)

        self._cards = {
            "header": self.canvas.create_window(0, 0, window=self.header, anchor="nw"),
            "drop": self.canvas.create_window(0, 0, window=self.drop_card, anchor="nw"),
            "settings": self.canvas.create_window(0, 0, window=self.settings_card, anchor="nw"),
            "actions": self.canvas.create_window(0, 0, window=self.actions_card, anchor="nw"),
            "results": self.canvas.create_window(0, 0, window=self.results_card, anchor="nw"),
        }
        self._redraw()

    def _redraw(self, _event: object = None) -> None:
        """Paint the gradient backdrop and the rounded glass cards, then place the controls."""
        canvas = self.canvas
        width, height = max(canvas.winfo_width(), 200), max(canvas.winfo_height(), 200)
        canvas.delete("glass")
        bands = 48
        for index in range(bands):
            color = _blend(BACKGROUND_TOP, BACKGROUND, index / (bands - 1))
            top = height * index // bands
            bottom = height * (index + 1) // bands + 1
            canvas.create_rectangle(0, top, width, bottom, fill=color, outline=color, tags="glass")
        margin, gap, radius = 24, 14, 22
        y = margin
        header_h = 116
        drop_h = 104
        settings_h = 150
        actions_h = 66
        frames = [("header", header_h), ("drop", drop_h), ("settings", settings_h), ("actions", actions_h)]
        for name, card_h in frames:
            _rounded_card(canvas, margin, y, width - margin, y + card_h, radius)
            canvas.coords(self._cards[name], margin + 1, y + 1)
            canvas.itemconfigure(self._cards[name], width=width - 2 * margin - 2, height=card_h - 2)
            y += card_h + gap
        results_h = max(120, height - y - margin)
        _rounded_card(canvas, margin, y, width - margin, y + results_h, radius)
        canvas.coords(self._cards["results"], margin + 1, y + 1)
        canvas.itemconfigure(self._cards["results"], width=width - 2 * margin - 2, height=results_h - 2)
        for name in self._cards:
            canvas.tag_raise(self._cards[name])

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
                folder = Path(media_folder).expanduser()
                if folder.is_dir():
                    project, relink_warnings = relink_missing_media(project, folder)
                    warnings += relink_warnings
                else:
                    warnings += (
                        f"Media folder not found: {folder}. No media was searched; choose an "
                        "existing folder or relink in Premiere.",
                    )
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
                    for sequence in (item for item in project.sequences if item.is_editorial):
                        path = _unique_file(timeline_dir / f"{_safe_name(sequence.name)}.prproj")
                        entry = {"sequence_name": sequence.name, "path": str(path)}
                        try:
                            selected = select_editorial_sequence(project, sequence.id)
                            entry["report"] = write_premiere_project(
                                selected, path, source_warnings=warnings,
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
                "app_version": __version__,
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
        ok = project_report.get("succeeded") and all(
            entry["report"].get("succeeded") for entry in summary["timelines"]
        )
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
    lines.append(("heading", "Written" if project.get("succeeded") else "Project export failed"))
    lines.append(("muted", summary["folder"]))
    for timeline in summary.get("timelines", []):
        report = timeline.get("report", {})
        state = "written" if report.get("succeeded") else "failed"
        lines.append(("muted", f"  {timeline['sequence_name']}: {state}  ({timeline['path']})"))
    issues = project.get("issues", [])
    if not issues:
        lines.append(("muted", "No discrepancies were reported."))
    details = {"omitted-clip-detail", "time-quantized", "sequence-marker-color-not-mapped",
               "sequence-marker-custom-data-not-mapped"}
    for heading, levels in (("Errors", ("error",)), ("Missing or changed", ("loss", "unsupported")),
                            ("Review", ("warning",))):
        messages = [issue["message"] for issue in issues
                    if issue.get("severity") in levels and issue.get("code") not in details]
        if messages:
            lines.append(("heading", heading))
            tag = "muted" if levels == ("warning",) else levels[0]
            lines.extend((tag, message) for message in messages)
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
