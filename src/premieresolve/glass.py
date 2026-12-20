"""Glass surfaces and interactive controls for the desktop window."""

from __future__ import annotations

from math import pi, sin
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageDraw, ImageFilter, ImageTk


def _tint(start, end, amount):
    return tuple(round(left + (right - left) * amount) for left, right in zip(start, end))


def _surface(image, box, radius, top, bottom, edge):
    left, upper, right, lower = box
    width, height = right - left, lower - upper
    mask = Image.new("L", (width * 2, height * 2))
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, width * 2 - 1, height * 2 - 1), radius * 2, 255)
    mask = mask.resize((width, height), Image.Resampling.LANCZOS)
    coating = Image.new("RGBA", (1, 2))
    coating.putdata([top, bottom])
    pane = image.crop(box).convert("RGBA")
    pane.alpha_composite(coating.resize(pane.size, Image.Resampling.BILINEAR))
    rim = Image.new("RGBA", pane.size)
    pen = ImageDraw.Draw(rim)
    pen.rounded_rectangle((0, 0, width - 1, height - 1), radius, outline=edge)
    pen.line((radius, 0, width - radius, 0), fill=(245, 250, 255, min(edge[3] + 42, 255)))
    pane.alpha_composite(rim)
    image.paste(pane, (left, upper), mask)


def _waves(width, height):
    art = Image.new("RGB", (width * 2, height * 2), "#121c44")
    pen = ImageDraw.Draw(art, "RGBA")
    for column in range(art.width):
        phase = column / art.width
        hue = _tint((55, 46, 143), (8, 170, 221), phase)
        pen.line((column, 0, column, art.height), (*hue, int(135 * phase)))
    for offset, slope, hue, crest in (
        (0.48, 0.0, (57, 68, 198), (182, 158, 255)),
        (0.61, 0.14, (75, 47, 180), (195, 126, 255)),
        (0.72, 0.29, (16, 85, 208), (121, 195, 255)),
        (0.88, 0.41, (8, 54, 133), (88, 246, 255)),
    ):
        points = []
        for column in range(0, art.width + 2, 2):
            phase = column / art.width
            level = offset + 0.29 * sin((phase * 2.55 + slope) * pi) - 0.42 * phase
            points.append((column, round(level * art.height)))
        pen.polygon(points + [(art.width, art.height), (0, art.height)], (*hue, 158))
        for depth in range(0, 100, 2):
            line = [(column, row + round(depth * (1.1 + 0.85 * sin(column / art.width * 7))))
                    for column, row in points]
            pen.line(line, (*crest, int(120 * (1 - depth / 100) ** 3)), width=4)
        pen.line(points, (*crest, 225), width=3)
    fade = Image.new("L", (128, 1))
    fade.putdata([round(255 * min(1, max(0, (value - 28) / 63)) ** 1.6) for value in range(128)])
    art = Image.composite(art, Image.new("RGB", art.size, "#172342"), fade.resize(art.size))
    return art.filter(ImageFilter.GaussianBlur(1.6)).resize((width, height), Image.Resampling.LANCZOS)


def backdrop(width, height):
    haze = Image.new("RGB", (180, 140), "#080f21")
    pen = ImageDraw.Draw(haze)
    pen.ellipse((-50, -44, 65, 55), "#313266")
    pen.ellipse((116, 4, 214, 95), "#084f68")
    pen.ellipse((10, 90, 100, 176), "#24214a")
    image = haze.filter(ImageFilter.GaussianBlur(21)).resize((width, height))
    hero = (32, 84, width - 32, 282)
    art = _waves(width - 64, 198)
    mask = Image.new("L", art.size)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, art.width - 1, art.height - 1), 24, 255)
    image.paste(art, hero[:2], mask)
    _surface(image, hero, 24, (149, 190, 255, 27), (16, 22, 55, 62), (211, 230, 255, 78))
    for box in ((32, 298, width - 32, 508), (32, 524, width - 32, height - 26)):
        _surface(image, box, 22, (83, 112, 160, 55), (18, 27, 51, 161), (208, 230, 255, 40))
    for upper in (320, 374):
        _surface(image, (198, upper, width - 172, upper + 40), 12,
                 (17, 28, 53, 255), (17, 28, 53, 255), (186, 219, 255, 31))
    ImageDraw.Draw(image, "RGBA").line((56, 434, width - 56, 434), (190, 225, 255, 38))
    return image


class GlassCheck(ttk.Checkbutton):
    """Keyboard-operable checkbox with a glass rim and animated selection."""

    def __init__(self, parent, label, variable):
        super().__init__(parent, text="      " + label, variable=variable, style="Option.TCheckbutton",
                         compound="center", takefocus=True, cursor="hand2")
        self.variable = variable
        self.base = None
        self.timer = None
        self.level = float(variable.get())
        self.trace = variable.trace_add("write", self._animate)
        for event in ("<Enter>", "<Leave>", "<FocusIn>", "<FocusOut>"):
            self.bind(event, self._animate, add=True)

    def destroy(self):
        self.variable.trace_remove("write", self.trace)
        if self.timer is not None:
            self.after_cancel(self.timer)
        super().destroy()

    def place_on(self, image, left, top, width, height):
        self.base = image.crop((left, top, left + width, top + height))
        self.place(x=left, y=top, width=width, height=height)
        self._animate()

    def _animate(self, *args):
        if self.timer is None and self.base is not None:
            self.timer = self.after_idle(self._paint)

    def _paint(self):
        self.timer = None
        target = float(self.variable.get())
        self.level += (target - self.level) * .32
        if abs(target - self.level) > .015:
            self.timer = self.after(16, self._paint)
        else:
            self.level = target
        face = self.base.copy()
        lit = self.instate(['active']) or self.instate(['focus'])
        _surface(face, (0, 0, face.width, face.height), 12,
                 (122, 205, 255, 55 if lit else 20), (82, 170, 255, 12),
                 (140, 230, 255, 176 if lit else round(40 + 65 * self.level)))
        pen = ImageDraw.Draw(face)
        pen.rounded_rectangle((12, 9, 28, 25), 5, fill=_tint((17, 32, 60), (125, 235, 255), self.level),
                              outline='#8eeaff' if lit or self.level else '#90a9c7')
        if self.level:
            pen.line((16, 17, 19, 20, 19 + round(6 * self.level), 20 - round(7 * self.level)),
                     fill='#092441', width=2)
        self.photo = ImageTk.PhotoImage(face, master=self)
        self.configure(image=self.photo)


class GlassButton(ttk.Button):
    """A native keyboard-operable button with an animated glass face."""

    def __init__(self, parent, text, command, *, accent=False, state="normal"):
        super().__init__(parent, text=text, command=command, compound="center", state=state,
                         style="Glass.TButton", takefocus=True)
        self.accent = accent
        self.base = None
        self.level = self.target = 0.0
        self.timer = None
        self.hover = False
        self.pressed = False
        for event in ("<Enter>", "<Leave>", "<ButtonPress-1>", "<ButtonRelease-1>",
                      "<FocusIn>", "<FocusOut>", "<KeyPress-space>", "<KeyRelease-space>"):
            self.bind(event, self._interact, add=True)
        self.bind("<Return>", lambda event: self.invoke())

    def destroy(self):
        if self.timer is not None:
            self.after_cancel(self.timer)
        super().destroy()

    def place_on(self, image, left, top, width, height):
        self.base = image.crop((left, top, left + width, top + height))
        self.place(x=left, y=top, width=width, height=height)
        self._paint()

    def _interact(self, event):
        if self.instate(["disabled"]):
            return
        if event.type == tk.EventType.Enter:
            self.hover = True
        elif event.type == tk.EventType.Leave:
            self.hover = False
        elif event.type in (tk.EventType.ButtonPress, tk.EventType.KeyPress):
            self.pressed = True
        elif event.type in (tk.EventType.ButtonRelease, tk.EventType.KeyRelease, tk.EventType.FocusOut):
            if self.pressed and event.type != tk.EventType.FocusOut:
                self.level = 2
                self._paint()
            self.pressed = False
        self.target = 2 if self.pressed else float(self.hover)
        if self.timer is None:
            self._step()

    def _step(self):
        self.timer = None
        self.level += (self.target - self.level) * 0.38
        if abs(self.target - self.level) < 0.025:
            self.level = self.target
        else:
            self.timer = self.after(16, self._step)
        self._paint()

    def configure(self, cnf=None, **options):
        result = super().configure(cnf, **options)
        if "state" in options:
            self.pressed = self.hover = False
            self.level = self.target = 0
            self._paint()
        return result

    def _paint(self):
        if self.base is None:
            return
        face = self.base.copy()
        active = not self.instate(["disabled"])
        shine = min(self.level, 1) if active else 0
        inset = round(max(0, self.level - 1) * 3) if active else 0
        if self.accent:
            top = (87, 172, 255, 250 if active else 96)
            bottom = (54, 91, 241, 250 if active else 88)
        else:
            top, bottom = (197, 222, 255, 40), (154, 200, 255, 17)
        edge = (194, 230, 255, 225 if self.instate(["focus"]) else round(78 + 120 * shine))
        _surface(face, (inset, inset, face.width - inset, face.height - inset), face.height // 2,
                 _tint(top, (167, 237, 255, 220), shine * 0.36), bottom, edge)
        if 0 < self.level < 1 and active:
            glow = Image.new("RGBA", face.size)
            pen = ImageDraw.Draw(glow)
            center = round((face.width + 48) * shine - 24)
            for offset in range(-18, 19):
                alpha = round(45 * (1 - abs(offset) / 18) * sin(pi * shine))
                pen.line((center + offset + 8, 2, center + offset - 8, face.height - 3),
                         fill=(218, 251, 255, alpha))
            face.paste(glow, mask=glow)
        self.photo = ImageTk.PhotoImage(face, master=self)
        super().configure(image=(self.photo, "disabled", self.photo), cursor="hand2" if active else "arrow")
