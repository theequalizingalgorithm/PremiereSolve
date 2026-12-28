from __future__ import annotations

from datetime import datetime
import json
import math
import platform
from pathlib import Path
import queue
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, ttk
import traceback

from premieresolve import __version__
from premieresolve.backend import build_backend
from premieresolve.converters.report import SourceOmission
from premieresolve.converters.resolve_feedback import feedback_text, review_summary
from premieresolve.detect import detect_format
from premieresolve.formats import ProjectFormat
from premieresolve.model import Project

BACKGROUND = "#101219"
TEXT = "#f4f8ff"
MUTED = "#b8c2d3"
CYAN = "#94ceff"
PINK = "#ff9db9"
FONT = "Helvetica Neue" if sys.platform == "darwin" else "Segoe UI" if sys.platform == "win32" else "DejaVu Sans"
_SPECTRUM = ((67, 157, 255), (255, 85, 108), (255, 217, 72), (58, 235, 160))


def _progress_color(phase: float) -> str:
    index, blend = divmod((phase % 1) * len(_SPECTRUM), 1)
    start, end = _SPECTRUM[int(index)], _SPECTRUM[(int(index) + 1) % len(_SPECTRUM)]
    blend = (1 - math.cos(math.pi * blend)) / 2
    return "#" + bytes(round(left + (right - left) * blend) for left, right in zip(start, end)).hex()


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
        background = BACKGROUND
        if self.window.tk.call("tk", "windowingsystem") == "aqua":
            self.window.attributes("-transparent", True)
            background = "systemTransparent"
        elif sys.platform == "win32":
            self.window.attributes("-transparentcolor", background)
        self.window.configure(background=background)
        self.image = tk.PhotoImage(file=str(_resource_path("assets/premieresolve-logo.png")))
        tk.Label(self.window, image=self.image, borderwidth=0, background=background).pack()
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
        self.root.title(f"PremiereSolve {__version__}")
        self.root.geometry("920x736")
        self.root.minsize(720, 664)
        self.root.configure(background=BACKGROUND)
        self.input_path = tk.StringVar()
        self.destination = tk.StringVar()
        self.media_folder = tk.StringVar()
        self.media_roots: list[str] = []
        self.lut_overrides: dict[str, str] = {}
        self.include_inventory = tk.BooleanVar(root)
        self.auto_media = tk.BooleanVar(root)
        self.review_luts = tk.BooleanVar(root)
        self._banner_level = self._banner_target = 0.0
        self._banner_timer = None
        self.media_menu = tk.Menu(self.root, tearoff=False)
        self.status = tk.StringVar(value="Choose a project to start.")
        self.result_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self.busy = False
        self.report_text = ""
        self.export_folder: Path | None = None
        self._resize_timer = None
        self._progress_timer = None
        self._stage = 0.0
        self._fill = 0.0
        self._format = None
        self._build_layout(drop_files_type)
        self._poll_timer = None
        self.canvas.bind("<Destroy>", self._cancel_timers)

    def _cancel_timers(self, event):
        for timer in (self._poll_timer, self._progress_timer, self._resize_timer, self._banner_timer):
            if timer is not None:
                self.root.after_cancel(timer)

    def run(self) -> None:
        self.root.mainloop()

    def _build_layout(self, drop_files_type: str) -> None:
        from PIL import Image, ImageTk
        from tkinter import font
        from premieresolve.glass import GlassButton, Layout

        self.layout = Layout(920, 736)
        self.family = font.nametofont('TkDefaultFont', root=self.root).actual('family') if sys.platform == 'darwin' else FONT

        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.layout("Glass.TButton", [("Button.label", {"sticky": "nswe"})])
        style.configure("Glass.TButton", anchor="center", background=BACKGROUND,
                        foreground=TEXT, font=(self.family, -13, "bold"), padding=0, borderwidth=0)
        style.map("Glass.TButton", foreground=[("disabled", "#a2adbe")])
        style.configure("Vertical.TScrollbar", background="#51617b", troughcolor="#222936",
                        bordercolor="#222936", arrowcolor=TEXT, arrowsize=12)
        self.canvas = tk.Canvas(self.root, highlightthickness=0, background=BACKGROUND, bd=0)
        self.canvas.pack(fill="both", expand=True)
        with Image.open(_resource_path("assets/premieresolve-icon.png")) as icon:
            self._icon = ImageTk.PhotoImage(icon.resize((40, 40), Image.Resampling.LANCZOS))
            self.root.iconphoto(True, self._icon)
        self.browse_button = GlassButton(self.canvas, "Choose Project…", self._browse_input, accent=True)
        self.folder_button = GlassButton(self.canvas, "Browse…", self._browse_destination)
        self.media_button = GlassButton(self.canvas, "Add Folder…", self._browse_media)
        self.export_button = GlassButton(self.canvas, "Export Project", self._start_export,
                                         accent=True, state="disabled")
        self.tools = tk.Menu(self.root, tearoff=False, background="#162442", foreground=TEXT,
                             activebackground="#284f77", activeforeground=CYAN)
        self.tools.add_command(label="Inspect source media…", command=self._start_inventory, state="disabled")
        self.tools.add_command(label="Assign color LUTs…", command=self._start_luts, state="disabled")
        self.tools_button = GlassButton(self.canvas, "Tools  ▾", self._show_tools, state="disabled")
        style.layout("Option.TCheckbutton", [("Checkbutton.label", {"sticky": "nswe"})])
        style.configure("Option.TCheckbutton", anchor="center", foreground=TEXT, font=(self.family, -13), padding=0)
        style.map("Option.TCheckbutton", foreground=[("disabled", "#8195b2"), ("active", CYAN), ("selected", TEXT)])
        self.inventory_option = self._option("Include media list", self.include_inventory,
            "Add source paths and timeline usage to the private report.")
        self.auto_option = self._option("Use local metadata", self.auto_media,
            "Read available media metadata without changing source paths.")
        self.lut_option = self._option("Review LUTs first", self.review_luts,
            "Review or replace color lookup tables before exporting.")
        self.open_button = GlassButton(self.canvas, "Open Folder", self._open_export_folder, state="disabled")
        self.fields = []
        for value in (self.destination, self.media_folder):
            entry = tk.Entry(self.canvas, textvariable=value, font=(self.family, -14), bg="#141822",
                             fg=TEXT, disabledbackground="#141822", disabledforeground=MUTED,
                             insertbackground=CYAN, relief="flat", bd=0,
                             selectbackground="#3366aa", highlightthickness=0)
            entry.bind("<FocusIn>", self._field_focus)
            entry.bind("<FocusOut>", self._field_focus)
            self.fields.append(entry)
        self.fields[1].configure(state="readonly", readonlybackground="#141822", cursor="hand2", takefocus=True)
        self.fields[1].bind("<Button-1>", self._media_menu)
        self.fields[1].bind("<Return>", self._media_menu)
        self.results_card = tk.Frame(self.canvas, background="#222936")
        self.output = tk.Text(self.results_card, wrap="word", state="disabled", background="#222936",
                              foreground=TEXT, relief="flat", padx=8, pady=4, spacing3=4,
                              highlightthickness=0, borderwidth=0, font=(self.family, -14))
        self.output.tag_configure("heading", foreground=CYAN, font=(self.family, -15, "bold"), spacing1=6)
        self.output.tag_configure("loss", foreground=TEXT)
        self.output.tag_configure("unsupported", foreground=PINK)
        self.output.tag_configure("error", foreground=PINK, font=(self.family, -14, "bold"))
        self.output.tag_configure("muted", foreground=MUTED)
        scrollbar = ttk.Scrollbar(self.results_card, command=self.output.yview)
        scrollbar.pack(side="right", fill="y")
        self.output.pack(side="left", fill="both", expand=True)
        self.output.configure(yscrollcommand=scrollbar.set)
        if hasattr(self.canvas, "drop_target_register") and self.root.tk.call("info", "commands", "tkdnd::drop_target"):
            self.canvas.drop_target_register(drop_files_type)
            self.canvas.dnd_bind("<<Drop>>", self._on_drop)
            self.browse_button.drop_target_register(drop_files_type)
            self.browse_button.dnd_bind("<<Drop>>", self._on_drop)
        self.canvas.bind("<Configure>", self._resize)
        self.canvas.bind("<Motion>", self._hover)
        self.canvas.bind("<Leave>", lambda event: self._highlight_banner(False))
        self.browse_button.bind("<Enter>", lambda event: self._highlight_banner(not self.busy), add=True)
        self.browse_button.bind("<Leave>", lambda event: self._highlight_banner(False), add=True)
        self.canvas.bind("<ButtonRelease-1>", self._choose_from_banner)
        self.status.trace_add("write", self._update_status)
        self.root.bind("<Command-o>" if sys.platform == "darwin" else "<Control-o>",
                       lambda event: self._browse_input() if not self.busy else None)

    def _show_tools(self):
        try:
            self.tools.tk_popup(self.tools_button.winfo_rootx(), self.tools_button.winfo_rooty() + 38)
        finally:
            self.tools.grab_release()

    def _option(self, label, variable, hint):
        from premieresolve.glass import GlassCheck
        control = GlassCheck(self.canvas, label, variable)
        for event in ("<Enter>", "<FocusIn>"):
            control.bind(event, lambda event: self.canvas.itemconfigure("hint", text=hint), add=True)
        for event in ("<Leave>", "<FocusOut>"):
            control.bind(event, lambda event: self.canvas.itemconfigure("hint", text=self._option_hint), add=True)
        return control

    _option_hint = "Original media is optional. Files are never moved."

    def _inside_banner(self, event):
        left, top, right, bottom = self.layout.hero
        return not self.busy and left <= event.x <= right and top <= event.y <= bottom

    def _hover(self, event):
        inside = self._inside_banner(event)
        self.canvas.configure(cursor="hand2" if inside else "arrow")
        self._highlight_banner(inside)

    def _highlight_banner(self, active):
        self._banner_target = float(active)
        if self._banner_timer is None and self._banner_level != self._banner_target:
            self._animate_banner()

    def _animate_banner(self):
        self._banner_timer = None
        self._banner_level += (self._banner_target - self._banner_level) * .22
        if abs(self._banner_target - self._banner_level) < .01:
            self._banner_level = self._banner_target
        else:
            self._banner_timer = self.root.after(16, self._animate_banner)
        self._banner_indicator()

    def _banner_indicator(self):
        self.canvas.delete("indicator")
        level = self._banner_level
        center = self.layout.right - 40
        middle = (self.layout.hero[1] + self.layout.hero[3]) / 2
        radius = 30 + level * 3
        self.canvas.create_oval(center - radius, middle - radius, center + radius, middle + radius,
                                outline=TEXT, width=1 + level, tags="indicator")
        self.canvas.create_line(center, middle + 5 - level * 4, center, middle - 11 - level * 4,
                                arrow="last", arrowshape=(8, 9, 5), width=2, fill=TEXT, tags="indicator")
        self.canvas.create_line(center - 11, middle + 5, center - 11, middle + 11, center + 11, middle + 11,
                                center + 11, middle + 5, width=2, fill=TEXT, joinstyle="round", tags="indicator")

    def _choose_from_banner(self, event):
        if self._inside_banner(event):
            self._browse_input()

    def _field_focus(self, event):
        self._focus_line(event.widget if event.type == tk.EventType.FocusIn else None)

    def _focus_line(self, widget):
        self.canvas.delete("focus")
        if widget in self.fields:
            top = self.layout.settings + 55 + self.fields.index(widget) * 52
            self.canvas.create_line(self.layout.field + 8, top, self.layout.right - 136, top,
                                    fill=CYAN, width=2, tags="focus")

    def _resize(self, event):
        if self._resize_timer is not None:
            self.root.after_cancel(self._resize_timer)
        self._resize_timer = self.root.after(45 if hasattr(self, "_backdrop") else 0, self._redraw)

    def _text(self, left, top, text, size=14, color=TEXT, bold=False, **options):
        return self.canvas.create_text(left, top, text=text, fill=color, anchor="w",
                                       font=(self.family, -size, "bold" if bold else "normal"), **options)

    def _redraw(self):
        from PIL import ImageTk
        from premieresolve.glass import Layout, backdrop

        if self._resize_timer is not None:
            self.root.after_cancel(self._resize_timer)
        self._resize_timer = None
        layout = Layout(max(720, self.canvas.winfo_width()), max(664, self.canvas.winfo_height()))
        self.layout = layout
        image = backdrop(layout)
        self._backdrop = ImageTk.PhotoImage(image)
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, image=self._backdrop, anchor="nw")
        self.canvas.create_image(layout.margin + 18, 36, image=self._icon)
        title = self._text(layout.margin + 46, 36, "PremiereSolve", 20, bold=True)
        self._text(self.canvas.bbox(title)[2] + 10, 38, f"v{__version__}", 12, MUTED)
        edge = layout.hero[2]
        self.canvas.create_oval(edge - 254, 32, edge - 246, 40, fill="#62dba5", outline="")
        self._text(edge - 238, 36, "Local processing", 13, MUTED)
        self.tools_button.place_on(image, edge - 92, 19, 92, 34)
        self._banner()
        self.browse_button.place_on(image, layout.left, layout.hero[3] - 58, 160, 38)
        for row, (label, button) in enumerate((("Destination", self.folder_button), ("Media folders", self.media_button))):
            top = layout.settings + 20 + row * 52
            self._text(layout.left, top + (18 if not row else 9), label, 14, bold=True)
            if row:
                self._text(layout.left, top + 28, "", 12, MUTED, tags="media_hint")
                self._text_media_hint()
            self.fields[row].place(x=layout.field + 10, y=top + 5, width=layout.right - layout.field - 148, height=26)
            button.place_on(image, layout.right - 112, top, 112, 36)
        self._focus_line(self.root.focus_get())
        self._text(layout.left, layout.settings + 146, "Options", 14, bold=True)
        self.inventory_option.place_on(image, layout.field - 12, layout.settings + 129, 180, 34)
        for control, visible in ((self.auto_option, self._format is ProjectFormat.PREMIERE),
                                 (self.lut_option, self._format in (ProjectFormat.RESOLVE_PROJECT, ProjectFormat.RESOLVE_TIMELINE))):
            if visible:
                control.place_on(image, layout.field + 180, layout.settings + 129, 196, 34)
            else:
                control.place_forget()
        self._text(layout.field, layout.settings + 178, self._option_hint, 13, MUTED, tags="hint")
        self._text(layout.left, layout.report + 28, "Export Summary" if self.input_path.get() else "Supported Projects",
                   16, bold=True, tags="summary_title")
        if self.export_folder:
            self.open_button.place_on(image, layout.right - 124, layout.report + 10, 124, 34)
        else:
            self.open_button.place_forget()
        self._preview()
        if self.output.get("1.0", "end-1c"):
            self._show_output()
        self.export_button.place_on(image, edge - 180, layout.footer + 23, 180, 42)
        self._text(layout.margin, layout.footer + 44, "", 14, MUTED, width=edge - layout.margin - 212, tags="status")
        self._update_status()
        if self.busy:
            self.canvas.coords("status", layout.margin, layout.footer + 28)
            self._draw_progress()

    def _preview(self):
        from tkinter import font

        layout = self.layout
        rows = (("Premiere Pro", ".prproj   →   Resolve project, timelines and XML"),
                ("DaVinci Resolve", ".drp or .drt   →   Premiere Pro project"))
        if self.input_path.get():
            source = self.input_path.get()
            detail = font.Font(root=self.root, family=self.family, size=-14)
            while len(source) > 2 and detail.measure(source) > layout.right - layout.field:
                source = "…" + source[2:]
            output = "Choose a supported project to continue."
            if self._format is ProjectFormat.PREMIERE:
                output = "Resolve (.drp, .drt), XML and conversion report"
            elif self._format:
                output = "Premiere Pro (.prproj) and conversion report"
            rows = (("Source", source), ("Export targets", output))
        for index, (label, detail) in enumerate(rows):
            top = layout.report + 64 + index * 32
            self._text(layout.left, top, label, 14, tags="empty")
            self._text(layout.field, top, detail, 14, MUTED, tags="empty")

    def _banner(self):
        from tkinter import font

        layout = self.layout
        self.canvas.delete("banner")
        self._banner_indicator()
        path = self.input_path.get()
        label = Path(path).name if path else "Drop a project here"
        size = 24 if path else 28
        limit = (layout.right - layout.left) * .66
        face = font.Font(root=self.root, family=self.family, size=-size, weight="bold")
        if face.measure(label) > limit:
            suffix = label[-12:]
            prefix = label[:-12]
            while prefix and face.measure(prefix + "…" + suffix) > limit:
                prefix = prefix[:-1]
            label = prefix + "…" + suffix
        description = "Premiere Pro (.prproj) or DaVinci Resolve (.drp, .drt)"
        if path:
            description = "Unrecognized project format"
            if self._format:
                description = ("Premiere Pro  →  DaVinci Resolve" if self._format is ProjectFormat.PREMIERE
                               else "DaVinci Resolve  →  Premiere Pro")
        middle = (layout.hero[1] + layout.hero[3]) // 2
        self._text(layout.left, middle - 42, label, size, bold=True, tags="banner")
        self._text(layout.left, middle - 10, description, 14, CYAN if path else MUTED, tags="banner")
        self._text(layout.left + 174, layout.hero[3] - 39, "⌘O" if sys.platform == 'darwin' else "Ctrl+O",
                   13, MUTED, tags="banner")
        self.browse_button.accent = not self._format
        self.browse_button.configure(text="Change Project…" if path else "Choose Project…")

    def _update_status(self, *args):
        self.canvas.itemconfigure("status", text=self.status.get())

    def _show_output(self):
        layout = self.layout
        self.canvas.itemconfigure("empty", state="hidden")
        self.canvas.itemconfigure("summary_title", text="Export Summary")
        self.results_card.place(x=layout.left - 8, y=layout.report + 48, width=layout.right - layout.left + 16,
                                height=layout.footer - layout.report - 60)

    def _draw_progress(self):
        self.canvas.delete("progress")
        layout = self.layout
        start = layout.margin + 4
        span = layout.hero[2] - start - 260
        top = layout.footer + 59
        length = span * self._fill
        self.canvas.create_line(start, top, start + span, top, width=8, capstyle="round",
                                fill="#36425a", tags="progress")
        phase = time.monotonic() * 0.22
        segments = min(150, max(1, math.ceil(length / 3)))
        for index in range(segments):
            left = start + length * index / segments
            self.canvas.create_line(left, top, left + length / segments, top, width=6,
                                    capstyle="round", fill=_progress_color(index / segments - phase), tags="progress")
        self._text(start + span + 16, top, f"{self._fill:.0%}", 13, bold=True, tags="progress")

    def _progress(self):
        self.canvas.coords("status", self.layout.margin, self.layout.footer + (28 if self.busy else 44))
        if self.busy:
            self._fill += (self._stage - self._fill) * 0.12
            self._draw_progress()
            self._progress_timer = self.root.after(24, self._progress)
        else:
            self.canvas.delete("progress")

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
        if self.busy:
            return
        self.lut_overrides.clear()
        self.review_luts.set(False)
        self.auto_media.set(False)
        self.auto_option.place_forget()
        if self._format:
            self.include_inventory.set(False)
        self.lut_option.place_forget()
        self.tools.entryconfigure(0, state="disabled")
        self.tools.entryconfigure(1, state="disabled")
        self._format = None
        self.tools_button.configure(state="disabled")
        self.export_folder = None
        self.report_text = ""
        self.output.configure(state="normal")
        self.output.delete("1.0", "end")
        self.output.configure(state="disabled")
        self.results_card.place_forget()
        self.canvas.itemconfigure("empty", state="normal")
        self.open_button.configure(state="disabled")
        self.input_path.set(str(path))
        try:
            detected = detect_format(path)
        except (OSError, ValueError) as exc:
            self.export_button.configure(state="disabled")
            self._redraw()
            self.status.set("Couldn’t open the project. Check the file format.")
            self._write_output([("error", str(exc))])
            return
        if not self.destination.get():
            self.destination.set(str(path.parent))
        self._format = detected
        self.tools_button.configure(state="normal")
        self.tools.entryconfigure(0, state="normal")
        self.export_button.configure(state="normal")
        if detected is ProjectFormat.PREMIERE:
            self.status.set("Ready to convert to DaVinci Resolve.")
        else:
            self.tools.entryconfigure(1, state="normal")
            self.status.set("Ready to export a Premiere Pro project.")
        self._redraw()

    def _browse_destination(self) -> None:
        folder = filedialog.askdirectory(title="Choose where to create the export")
        if folder:
            self.destination.set(folder)

    def _browse_media(self) -> None:
        folder = filedialog.askdirectory(title="Choose a media or LUT folder")
        if folder and folder not in self.media_roots:
            self.media_roots.append(folder)
            self._update_media_folders()

    def _update_media_folders(self) -> None:
        count = len(self.media_roots)
        self.media_folder.set(f"{count} folders selected" if count > 1 else "".join(self.media_roots))
        self._text_media_hint()

    def _text_media_hint(self) -> None:
        self.canvas.itemconfigure("media_hint", text="Click to manage" if self.media_roots else "Optional")

    def _media_menu(self, event):
        if self.busy:
            return "break"
        menu = self.media_menu
        menu.delete(0, "end")
        menu.add_command(label="Add folder…", command=self._browse_media)
        if self.media_roots:
            menu.add_separator()
            for folder in self.media_roots:
                menu.add_command(label=f"Remove: {folder}", command=lambda path=folder: self._remove_media(path))
        try:
            menu.tk_popup(event.widget.winfo_rootx(), event.widget.winfo_rooty() + event.widget.winfo_height())
        finally:
            menu.grab_release()
        return "break"

    def _remove_media(self, folder: str) -> None:
        self.media_roots.remove(folder)
        self._update_media_folders()

    def _start_export(self, *, reviewed=False) -> None:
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
        if self.review_luts.get() and not reviewed and self._format in (
                ProjectFormat.RESOLVE_PROJECT, ProjectFormat.RESOLVE_TIMELINE):
            self._start_luts(before_export=True)
            return
        self._set_busy(True)
        self.status.set("Reading project…")
        threading.Thread(
            target=self._export_worker,
            args=(source, destination, tuple(self.media_roots), self._queue_progress, self.lut_overrides.copy(),
                  self.include_inventory.get(), self.auto_media.get()),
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

    def _start_luts(self, *, before_export=False):
        if self.busy:
            return
        self._set_busy(True)
        self.status.set("Reading active grades and locating LUTs…")
        threading.Thread(target=self._lut_worker, daemon=True, args=(
            Path(self.input_path.get()), tuple(map(Path, self.media_roots)), self.lut_overrides.copy(), before_export,
        )).start()

    def _lut_worker(self, source, folders, overrides, before_export=False):
        from premieresolve.converters.luts import grade_items, link_luts

        try:
            project, _ = _read_source_project(source)
            _, report = link_luts(project, source, folders, overrides)
            assets = {asset.id: asset.name for asset in project.assets}
            rows = [(clip.id, f"{seq.name}  V{track.index + 1}  ·  frame {round(clip.record_start.in_rate(seq.frame_rate))}"
                     f"  ·  {assets.get(clip.media_id, clip.kind.value)}  ·  {', '.join(clip.lut_names)}")
                    for seq, track, clip in grade_items(project)]
            self.result_queue.put(("luts", (rows, report, before_export)))
        except Exception as exc:
            self.result_queue.put(("error", f"Could not inspect grades: {exc}"))

    def _show_luts(self, rows, report, before_export=False):
        if not rows:
            self.status.set("No active clip grades detected.")
            if before_export:
                self._start_export(reviewed=True)
            return
        dialog = tk.Toplevel(self.root)
        dialog.title("Link LUTs · PremiereSolve")
        dialog.geometry("820x520")
        dialog.minsize(580, 360)
        dialog.configure(background=BACKGROUND)
        dialog.transient(self.root)
        dialog.grab_set()

        def finish():
            dialog.destroy()
            if before_export:
                self._start_export(reviewed=True)

        def cancel():
            dialog.destroy()
            self.status.set("Export canceled. Your LUT choices are retained for this project.")

        if before_export:
            dialog.protocol("WM_DELETE_WINDOW", cancel)
            dialog.bind("<Escape>", lambda event: cancel())
        self.status.set("LUT assignments apply to the next export.")
        style = ttk.Style(dialog)
        style.configure('Review.TNotebook', background=BACKGROUND, borderwidth=0,
                        bordercolor='#394456', lightcolor='#394456', darkcolor='#394456')
        style.configure('Review.TNotebook.Tab', background='#222936', foreground=MUTED,
                        padding=(16, 8), font=(self.family, -13, 'bold'), bordercolor='#394456',
                        lightcolor='#394456', darkcolor='#394456')
        style.map('Review.TNotebook.Tab', background=[('selected', '#2359b7')], foreground=[('selected', TEXT)],
                  padding=[('selected', (16, 8))])
        style.configure('Review.TFrame', background='#222936')
        style.configure('Review.TLabel', background='#222936', foreground=TEXT, font=(self.family, -14))
        style.configure('Review.TEntry', fieldbackground='#141822', foreground=TEXT, insertcolor=TEXT,
                        bordercolor='#47536a', lightcolor='#141822', darkcolor='#141822')
        style.configure('Review.TButton', font=(self.family, -13), padding=(10, 6), background='#374355',
                        foreground=TEXT, bordercolor='#51617b', lightcolor='#374355', darkcolor='#374355')
        style.map('Review.TButton', background=[('pressed', '#29374b'), ('active', '#475c76')])
        style.configure('Primary.Review.TButton', foreground=TEXT, background='#195dcf')
        style.map('Primary.Review.TButton', background=[('pressed', '#1246a3'), ('active', '#2069e2')])
        tabs = ttk.Notebook(dialog, style='Review.TNotebook')
        tabs.pack(fill="both", expand=True, padx=20, pady=20)
        clip_ids = {key for key, _ in rows}
        sources = [(entry["name"], f"{entry['name']}  ·  {entry['clips']} clips  ·  {entry['status']}  "
                    f"{entry['path'] or ''}") for entry in report if entry["name"] not in clip_ids]

        def page(title, items, hint):
            frame = ttk.Frame(tabs, style='Review.TFrame', padding=16)
            tabs.add(frame, text=title)
            description = ttk.Label(frame, text=hint, style='Review.TLabel', wraplength=700)
            description.pack(anchor="w", pady=(0, 16))
            frame.bind('<Configure>', lambda event: description.configure(wraplength=max(300, event.width - 40)))
            search = tk.StringVar()
            ttk.Label(frame, text="Filter by name, timeline or frame", style='Review.TLabel').pack(anchor="w")
            ttk.Entry(frame, textvariable=search, font=(self.family, -14), style='Review.TEntry').pack(
                fill="x", pady=8, ipady=4)
            buttons = ttk.Frame(frame, style='Review.TFrame')
            buttons.pack(side="bottom", fill="x", pady=(16, 0))
            listing = tk.Listbox(frame, selectmode="extended", exportselection=False, bg='#141822', fg=TEXT,
                                 font=(self.family, -14), selectbackground='#2359b7', relief='flat',
                                 highlightbackground='#47536a', highlightcolor=CYAN, highlightthickness=1)
            scroll = ttk.Scrollbar(frame, command=listing.yview)
            scroll.pack(side="right", fill="y")
            listing.configure(yscrollcommand=scroll.set)
            listing.pack(fill="both", expand=True)
            visible = []

            def refresh(*args):
                visible.clear()
                listing.delete(0, "end")
                query = search.get().casefold()
                for key, label in items:
                    if query in label.casefold():
                        visible.append(key)
                        prefix = f"[{Path(self.lut_overrides[key]).name}]  " if key in self.lut_overrides else ""
                        listing.insert("end", prefix + label)

            def assign(clear=False):
                selected = [visible[index] for index in listing.curselection()]
                if not selected:
                    return
                path = None if clear else filedialog.askopenfilename(parent=dialog, title="Choose a 3D LUT",
                                                                     filetypes=[("3D LUT", "*.cube *.CUBE")])
                if not clear and not path:
                    return
                for key in selected:
                    if clear:
                        self.lut_overrides.pop(key, None)
                    else:
                        self.lut_overrides[key] = path
                refresh()

            search.trace_add("write", refresh)
            ttk.Button(buttons, text="Choose LUT…", style='Review.TButton', command=assign).pack(side="left")
            ttk.Button(buttons, text="Clear Override", style='Review.TButton', command=lambda: assign(True)).pack(side="left", padx=8)
            ttk.Button(buttons, text="Continue Export" if before_export else "Done", style='Primary.Review.TButton',
                       command=finish).pack(side="right")
            if before_export:
                ttk.Button(buttons, text="Cancel", style='Review.TButton', command=cancel).pack(side="right", padx=8)
            refresh()

        page("Source LUTs", sources, "Choose a replacement for all uses of a LUT. Detection results are from the last scan.")
        page("Finished grades", rows, "Select one or more clips. A cube exported from Resolve replaces the input LUT; it is not stacked on top.")

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        self._fill = 0.0
        self._stage = 0.05 if busy else 0.0
        if self._poll_timer is not None:
            self.root.after_cancel(self._poll_timer)
        self._poll_timer = self.root.after(100, self._poll_results) if busy else None
        state = "disabled" if busy else "normal"
        self.export_button.configure(state="disabled" if busy or not self._format else "normal")
        self._highlight_banner(False)
        self.tools.entryconfigure(0, state="normal" if not busy and self._format else "disabled")
        self.tools.entryconfigure(1, state="normal" if not busy and self._format in (
            ProjectFormat.RESOLVE_PROJECT, ProjectFormat.RESOLVE_TIMELINE) else "disabled")
        self.tools_button.configure(state=state if self._format else 'disabled')
        for control in (self.inventory_option, self.auto_option, self.lut_option, self.browse_button, self.folder_button,
                        self.media_button, self.fields[0]):
            control.configure(state=state)
        self.fields[1].configure(state="disabled" if busy else "readonly")
        if self._progress_timer is not None:
            self.root.after_cancel(self._progress_timer)
            self._progress_timer = None
        self._progress()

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

    def _queue_progress(self, fraction: float, label: str) -> None:
        self.result_queue.put(("progress", (fraction, label)))

    def _export_worker(self, source: Path, destination: Path, media_folder: str | tuple[str, ...],
                       progress=None, lut_overrides=None, include_inventory=False, auto_media=False) -> None:
        try:
            from premieresolve.converters.relink import media_availability, reconcile_video_sizes, relink_missing_media
            from premieresolve.converters.luts import link_luts
            from premieresolve.converters.sequence_selection import select_editorial_sequence
            backend = build_backend()
            project, warnings = _read_source_project(source)
            reader_warnings = tuple(warnings)
            if include_inventory:
                from premieresolve.converters.media_inventory import media_inventory
                inventory = media_inventory(project)
                inventory['reader_warnings'] = warnings
            roots = (media_folder,) if isinstance(media_folder, str) else media_folder
            available = []
            for selected_root in roots:
                if not selected_root:
                    continue
                folder = Path(selected_root).expanduser()
                if folder.is_dir():
                    available.append(folder)
                else:
                    warnings += (f"Media folder not found: {folder}. This folder was skipped.",)
            availability = None
            if project.native_format == 'prproj' and auto_media:
                from premieresolve.converters.relink import supplement_media
                if progress:
                    progress(0.22, 'Checking local media references…')
                project, availability = supplement_media(project, source, available)
            elif project.native_format == 'prproj' and not available:
                availability = {'mode': 'project-only', 'total': len(project.assets), 'found': None, 'unavailable': []}
            elif available:
                if progress:
                    progress(0.22, "Searching media folders…")
                project, relink_warnings = relink_missing_media(project, *available)
                warnings += relink_warnings
                if project.native_format == 'prproj':
                    from premieresolve.converters.resolve_audio import recording_labels
                    project = recording_labels(project)
            if project.native_format in {"drp", "drt"}:
                if progress:
                    progress(0.30, "Checking local footage dimensions…")
                project, sizing_warnings = reconcile_video_sizes(project)
                warnings += sizing_warnings
            project, lut_report = link_luts(project, source, available, lut_overrides or {})
            if progress:
                progress(0.38, "Writing project…")
            if project.native_format in {"drp", "drt"}:
                write_premiere_project = backend.destination(project.native_format, 'prproj').write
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
                    edits = [item for item in project.sequences if item.is_editorial]
                    for index, sequence in enumerate(edits):
                        if progress:
                            progress(0.65 + 0.3 * index / len(edits), f"Writing timeline {index + 1} of {len(edits)}…")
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
            elif project.native_format == 'prproj':
                write_fcp7_xml = backend.destination(project.native_format, 'fcp7-xml').write
                folder = _unique_directory(destination / source.stem)
                folder.mkdir(parents=True)
                output = folder / f"{source.stem}.xml"
                try:
                    report = write_fcp7_xml(project, output, source_warnings=warnings, allow_lossy=True)
                    main_report = report.to_dict()
                except (OSError, ValueError) as exc:
                    main_report = {"succeeded": False, "error": str(exc)}
                timelines = []
            else:
                raise ValueError('No desktop export package registered for this source')
            summary = {
                "app_version": __version__,
                "source": str(source),
                "folder": str(folder),
                "project": main_report,
                "media_availability": availability or media_availability(project),
                "luts": lut_report,
                "timeline_markers": [
                    {"sequence": sequence.name, "frame": round(marker.time.in_rate(sequence.frame_rate)),
                     "name": marker.name, "color": marker.color, "note": marker.comment,
                     "duration_frames": round(marker.duration.in_rate(sequence.frame_rate)) if marker.duration else 0}
                    for sequence in project.sequences for marker in sequence.markers
                ],
                "timelines": timelines,
            }
            if include_inventory:
                summary['media_inventory'] = inventory
            if project.native_format == "prproj":
                summary['reader_warnings'] = reader_warnings
                summary['reader_omissions'] = [index for index, warning in enumerate(reader_warnings)
                                               if isinstance(warning, SourceOmission)]
                _export_resolve(project, folder, source.stem, summary, progress)
                feedback = folder / "PremiereSolve Feedback.txt"
                feedback.write_text(feedback_text(project, summary), encoding="utf-8")
                summary["feedback_path"] = str(feedback)
            if progress:
                progress(0.96, "Checking media and saving report…")
            report_path = _unique_file(folder / f"{source.stem}.report.json")
            report_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
            summary["report_path"] = str(report_path)
            self.result_queue.put(("export", summary))
        except (OSError, ValueError) as exc:
            self.result_queue.put(("error", _error_message("export", source, str(exc))))
        except Exception:
            self.result_queue.put(("error", _error_message("export", source, traceback.format_exc())))

    def _poll_results(self) -> None:
        self._poll_timer = None
        try:
            kind, payload = self.result_queue.get_nowait()
        except queue.Empty:
            self._poll_timer = self.root.after(100, self._poll_results)
            return
        if kind == "progress":
            self._stage, label = payload
            self.status.set(label)
            self._poll_timer = self.root.after(10, self._poll_results)
            return
        self._set_busy(False)
        self._show_result(kind, payload)

    def _show_result(self, kind: str, payload: object) -> None:
        if kind == "luts":
            self._show_luts(*payload)
            return
        if kind == "error":
            self.status.set("Export failed. See the export summary.")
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
        self._redraw()
        self.report_text = json.dumps(summary, indent=2)
        project_report = summary["project"]
        ok = project_report.get("succeeded") and all(
            entry["report"].get("succeeded") for entry in summary["timelines"]
        )
        self.status.set(("100% · Exported to " if ok else "Export finished with errors in ") + str(self.export_folder.name))
        if "resolve_archives" in summary:
            written = sum(entry["report"]["succeeded"] for entry in summary["timelines"])
            drp = "written" if summary["resolve_archives"]["drp"]["succeeded"] else "not written"
            review = review_summary(summary['resolve_archives']['drp']) or any(
                review_summary(entry['report']) for entry in summary['timelines'])
            note = 'Review required' if review else 'Feedback saved'
            self.status.set(f"100% · DRP {drp} · {written}/{len(summary['timelines'])} DRTs · {note}")
        self._write_output(_summary_lines(summary))

    def _write_output(self, lines: list[tuple[str, str]]) -> None:
        self._show_output()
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


def _export_resolve(project, folder, stem, summary, progress):
    from premieresolve.converters.resolve_plan import plan_resolve
    from premieresolve.writers.resolve import ResolveBlockers

    backend = build_backend()

    if progress:
        progress(0.55, "Checking Resolve timeline dependencies…")
    summary['recording_channels'] = [
        {'asset_id': asset.id, 'channel': index + 1, 'name': name}
        for asset in project.assets for index, name in enumerate(asset.audio_channel_names)
        if asset.recording_channel_index in (None, index)]
    try:
        plan = plan_resolve(project)
        summary["resolve_plan"] = plan.inventory()
        dependencies = {item.editorial_id: item for item in plan.timelines}
    except ValueError as exc:
        summary["resolve_plan"] = {"stage": "blocked", "error": str(exc)}

    def export(path, sequence=None):
        try:
            if summary["resolve_plan"]["stage"] == "blocked":
                raise ValueError("Resolve planning failed; see private report")
            selected = dependencies[sequence.id].select(
                project, standalone_name=path.stem if path.suffix == '.drp' else None) if sequence else project
            writer = backend.destination(project.native_format, path.suffix[1:]).write
            return writer(selected, path, allow_lossy=True, review=True,
                          timeline_id=sequence.id if sequence and path.suffix == '.drt' else None).to_dict()
        except ResolveBlockers as exc:
            return {"succeeded": False, "error": str(exc), "blockers": dict(exc.counts), "details": exc.details}
        except (ValueError, OSError) as exc:
            return {"succeeded": False, "error": str(exc)}

    archives = {"drp": export(folder / f"{stem}.drp")}
    summary["resolve_archives"] = archives
    edits = [item for item in project.sequences if item.is_editorial]
    timeline_dir = folder / "Timelines"
    timeline_dir.mkdir()
    for index, sequence in enumerate(edits, 1):
        if progress:
            progress(0.65 + 0.29 * (index - 1) / len(edits), f"Checking Resolve timeline {index} of {len(edits)}…")
        path = timeline_dir / f"{index:03} - {_safe_name(sequence.name)[:60]}.drt"
        report = export(path, sequence)
        entry = {"sequence_name": sequence.name, "sequence_id": sequence.id,
                 "timeline_number": index, "path": str(path), "report": report}
        if not archives['drp']['succeeded'] and report['succeeded']:
            entry['timeline_project'] = export(path.with_name(f'{path.stem} - Timeline Only.drp'), sequence)
        summary['timelines'].append(entry)
        if len(edits) == 1:
            archives["drt"] = report


def _summary_lines(summary: dict) -> list[tuple[str, str]]:
    """Plain-language export summary: what was written and each item to review."""
    project = summary["project"]
    lines: list[tuple[str, str]] = []
    heading = "Written" if project.get("succeeded") else "Project export failed"
    if "resolve_plan" in summary:
        heading = "XML written" if project.get("succeeded") else "XML export failed"
    lines.append(("heading", heading))
    if project.get("error"):
        lines.append(("error", project["error"]))
    lines.append(("muted", summary["folder"]))
    plan = summary.get("resolve_plan")
    if plan:
        if summary.get('reader_omissions'):
            lines.append(('error', f"Source items skipped while reading: {len(summary['reader_omissions'])}. Check the private report."))
        archives = summary.get("resolve_archives", {})
        written = any(entry["succeeded"] for entry in archives.values()) or any(
            entry["report"]["succeeded"] for entry in summary["timelines"])
        lines.append(("heading", "Resolve · verify import in Resolve" if written else "No native Resolve archives written"))
        lines.append(("muted", "Return PremiereSolve Feedback.txt · keep the full JSON private"))
        for suffix, entry in archives.items():
            if suffix == "drt":
                continue
            if entry["succeeded"]:
                lines.append(("muted", entry["output_path"]))
                for kind, heading in [('timeline', 'Media Pool · Timelines'), ('multicam', 'Media Pool · Multicams')]:
                    items = [item for item in entry.get('media_pool', []) if item['kind'] == kind]
                    if items:
                        lines.append(('heading', f'{heading} ({len(items)})'))
                        for item in items:
                            lines.append(('muted', ' › '.join([*item['bins'], item['name']])))
                if review := review_summary(entry):
                    lines.append(('unsupported', f'DRP review: {review}'))
            else:
                lines.append(("unsupported", f"{suffix.upper()}: {entry['error']}"))
        if written:
            lines.append(("unsupported", "Verify transition presets, framing, linear keys, titles, local LUT nodes, links and sound. Custom effects, proxies and mixing are not transferred."))
        if "error" in plan:
            lines.append(("unsupported", plan["error"]))
        else:
            lines.append(("muted", f"{len(plan['timeline_dependencies'])} editorial timelines · "
                          f"{len(plan['multicams'])} multicam sources · {len(plan['media'])} media sources"))
    for timeline in summary.get("timelines", []):
        report = timeline.get("report", {})
        state = "written" if report.get("succeeded") else "failed"
        detail = report.get("error") or timeline["path"]
        prefix = f"{timeline['timeline_number']:03} · " if 'timeline_number' in timeline else ''
        lines.append(("muted" if report.get("succeeded") else "unsupported",
                      f"  {prefix}{timeline['sequence_name']}: {state}  ({detail})"))
        if plan and (review := review_summary(report)):
            lines.append(('unsupported', f'  DRT review: {review}'))
        standalone = timeline.get('timeline_project')
        if standalone:
            lines.append(('muted' if standalone['succeeded'] else 'unsupported',
                          f"  {prefix}Timeline-only DRP: {standalone.get('output_path') or standalone.get('error')}"))
    media = summary.get("media_availability", {})
    if summary.get("luts"):
        lines.append(("heading", "Color · LUT assignments"))
        for entry in summary["luts"][:20]:
            lines.append(("muted" if entry["status"] == "linked" else "unsupported",
                          f"{entry['name']} · {entry['clips']} clip(s) · {entry['status']}"))
    if media.get('mode') == 'project-only':
        lines.append(('heading', f"Project-only conversion · {media['total']} media references"))
        lines.append(('muted', 'Original paths preserved. Relink in Resolve on the editing computer.'))
    elif media.get('mode') == 'auto':
        lines.append(('heading', f"Auto media · {media['found']} of {media['total']} source paths matched"))
        lines.append(('muted', 'Premiere paths preserved. Unmatched sources use project metadata.'))
        if media.get('warning'):
            lines.append(('unsupported', media['warning']))
    elif media.get("total"):
        lines.append(("heading", f"Media found on this computer: {media['found']} of {media['total']}"))
        for asset in media["unavailable"][:20]:
            usage = "Timeline" if asset["used_in_timeline"] else "Pool only"
            lines.append(("unsupported", f"{usage} · Not found: {asset['path'] or asset['name']}"))
        if len(media["unavailable"]) > 20:
            lines.append(("muted", "See the full report for the remaining unavailable files."))
    issues = project.get("issues", [])
    if not issues and not media.get("unavailable") and not plan:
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
    result = build_backend().read(detect_format(source), source)
    return result.project, result.warnings


def _resource_path(relative_path: str) -> Path:
    bundle_root = getattr(sys, "_MEIPASS", None)
    if bundle_root:
        return Path(bundle_root) / relative_path
    return Path(__file__).resolve().parents[2] / relative_path


if __name__ == "__main__":
    raise SystemExit(main())
