"""HaLow Duo receiver workbench (Tk)."""

import os
import csv
import json
import math
import numpy as np
import queue
import time
import tkinter as tk
from collections import deque
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, ttk
from serial.tools import list_ports
from station import PRESETS, VIEWS, Station, frequency

INK = "#203749"
BLUE = "#174f78"
GRID = "#d4dde1"
PAPER = "#fcfdfb"
AMBER = "#925719"
TEAL = "#167c77"
MONO = ("Consolas", 10)
LABELS = (
    "Noise history",
    "Training fields",
    "Spectrum",
    "Waterfall",
    "I/Q phase",
    "Channel survey",
    "Heltec timing",
    "Event log",
)


def stamp(t):
    return datetime.fromtimestamp(t).strftime("%H:%M:%S")


def value(x, unit=""):
    return "-" if x is None else f"{x:g}{unit}"


def age(t):
    return f"{max(0, time.time() - t):.1f} s" if t else "-"


class Workbench:
    def __init__(self, root):
        self.root = root
        root.title("HaLow Duo  |  Receiver Workbench")
        root.geometry("1160x790")
        root.minsize(850, 655)
        self.events = queue.Queue()
        self.station = None
        self.after_id = None
        self.native_rf = deque(maxlen=600)
        self.native_iq = deque(maxlen=96)
        self.native_survey = {}
        self.rf = deque(maxlen=600)
        self.local = deque(maxlen=600)
        self.spectra = deque(maxlen=96)
        self.log = deque(maxlen=1000)
        self.records = deque(maxlen=12000)
        self.survey = {}
        self.links = {"lcd": False, "node": False}
        self.role_text = {}
        self.active = 0
        self.last_seq = None
        self.message = tk.StringVar(value="Opening serial ports...")
        self.port_a = tk.StringVar(value=os.environ.get("LCD_PORT", ""))
        self.port_b = tk.StringVar(value=os.environ.get("XIAO_PORT", ""))
        self.preset = tk.StringVar(value=next(iter(PRESETS)))
        self.freq = tk.StringVar(value="915.000000")
        self.target = tk.StringVar(value="Both")
        self.source = tk.StringVar(value="Heltec")
        self.bw = tk.StringVar(value="1")
        self.sweeping = tk.BooleanVar()
        self.lcd_view = tk.StringVar(value=VIEWS[0])
        self.detail_vars = {}
        self.draw_due = True
        self.testing = False
        self.last_draw = 0
        style = ttk.Style(root)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        style.configure("Treeview", rowheight=23, font=("Segoe UI", 9))
        style.configure("Treeview.Heading", font=("Segoe UI", 9, "bold"))
        root.option_add("*tearOff", False)
        menu = tk.Menu(root)
        file = tk.Menu(menu)
        file.add_command(label="Export session CSV...", command=self.export)
        file.add_command(label="Save latest I/Q analysis...", command=self.export_iq)
        file.add_separator()
        file.add_command(label="Exit", command=self.close)
        menu.add_cascade(label="File", menu=file)
        views = tk.Menu(menu)
        for i, n in enumerate(LABELS):
            views.add_command(label=n, command=lambda idx=i: self.tabs.select(idx))
        menu.add_cascade(label="View", menu=views)
        tests = tk.Menu(menu)
        tests.add_command(
            label="Transfer a file: Heltec to XIAO...",
            command=lambda: self.test("transfer"),
        )
        tests.add_command(
            label="Transfer a file: XIAO to Heltec...",
            command=lambda: self.test("transfer", True),
        )
        tests.add_command(
            label="Measure paired round-trip latency...",
            command=lambda: self.test("latency"),
        )
        tests.add_command(
            label="Measure per-packet radio readings...",
            command=lambda: self.test("packets"),
        )
        tests.add_separator()
        tests.add_command(
            label="Save Heltec raw I/Q window...", command=lambda: self.test("raw")
        )
        tests.add_command(
            label="Save Heltec full I/Q ring...", command=lambda: self.test("fullring")
        )
        tests.add_command(
            label="Run beacon on/off capture study...", command=lambda: self.test("study")
        )
        tests.add_separator()
        tests.add_command(
            label="Cancel running test",
            command=lambda: self.station.cancel_test.set() if self.station else None,
        )
        menu.add_cascade(label="Bench tests", menu=tests)
        root.config(menu=menu)
        mast = tk.Frame(root, bg="#233e52", height=48)
        mast.pack(fill="x")
        mast.pack_propagate(False)
        tk.Label(
            mast,
            text="HaLow Duo",
            fg="white",
            bg="#233e52",
            font=("Segoe UI", 17, "bold"),
        ).pack(side="left", padx=(16, 10))
        tk.Label(
            mast,
            text="Receiver Workbench",
            fg="#cbdce6",
            bg="#233e52",
            font=("Segoe UI", 11),
        ).pack(side="left")
        self.linklabel = tk.Label(mast, fg="white", bg="#233e52", font=MONO)
        self.linklabel.pack(side="right", padx=16)
        controls = ttk.Frame(root, padding=(10, 7))
        controls.pack(fill="x")
        ports = [p.device for p in list_ports.comports()]
        for label, var in (("RLCD", self.port_a), ("XIAO", self.port_b)):
            ttk.Label(controls, text=label).pack(side="left", padx=(3, 4))
            ttk.Combobox(controls, textvariable=var, values=ports, width=7).pack(
                side="left"
            )
        ttk.Button(controls, text="Reconnect", command=self.connect).pack(
            side="left", padx=8
        )
        ttk.Separator(controls, orient="vertical").pack(side="left", fill="y", padx=8)
        ttk.Label(controls, text="LCD page").pack(side="left", padx=4)
        self.pages = ttk.Combobox(
            controls,
            textvariable=self.lcd_view,
            values=VIEWS,
            state="readonly",
            width=19,
        )
        self.pages.pack(side="left")
        self.pages.bind(
            "<<ComboboxSelected>>",
            lambda _: self.send("view", VIEWS.index(self.lcd_view.get())),
        )
        ttk.Button(controls, text="Export CSV...", command=self.export).pack(side="right")
        tuning = ttk.LabelFrame(root, text=" Receiver tuning ", padding=(8, 5, 8, 8))
        tuning.pack(fill="x", padx=10)
        ttk.Combobox(
            tuning,
            textvariable=self.target,
            values=("Both", "Heltec", "XIAO"),
            state="readonly",
            width=7,
        ).pack(side="left", padx=3)
        preset = ttk.Combobox(
            tuning,
            textvariable=self.preset,
            values=tuple(PRESETS),
            width=22,
            state="readonly",
        )
        preset.pack(side="left", padx=3)
        preset.bind("<<ComboboxSelected>>", self.choose)
        ttk.Label(tuning, text="Center").pack(side="left", padx=(12, 4))
        entry = ttk.Entry(tuning, textvariable=self.freq, width=16, font=MONO)
        entry.pack(side="left")
        entry.bind("<Return>", self.apply)
        ttk.Label(tuning, text="MHz").pack(side="left", padx=(3, 12))
        ttk.Label(tuning, text="Bandwidth").pack(side="left", padx=4)
        ttk.Combobox(
            tuning, textvariable=self.bw, values=("1", "2"), width=3, state="readonly"
        ).pack(side="left")
        ttk.Label(tuning, text="MHz").pack(side="left", padx=3)
        ttk.Button(tuning, text="Apply", command=self.apply).pack(side="left", padx=8)
        ttk.Checkbutton(
            tuning,
            text="Survey 3 centers",
            variable=self.sweeping,
            command=lambda: self.send("sweep", self.sweeping.get(), self.target.get()),
        ).pack(side="right")
        body = ttk.Panedwindow(root, orient="horizontal")
        body.pack(fill="both", expand=True, padx=10, pady=7)
        main = ttk.Frame(body)
        side = ttk.Frame(body, width=252)
        body.add(main, weight=4)
        body.add(side, weight=1)
        bar = ttk.Frame(main, padding=(3, 0, 3, 5))
        bar.pack(fill="x")
        ttk.Label(bar, text="Plot source").pack(side="left", padx=3)
        for src in ("Heltec", "XIAO"):
            ttk.Radiobutton(
                bar,
                text=src,
                variable=self.source,
                value=src,
                command=lambda: setattr(self, "draw_due", True),
            ).pack(side="left", padx=5)
        self.tabs = ttk.Notebook(main)
        self.tabs.pack(fill="both", expand=True)
        self.canvases = []
        self.tables = {}
        for i, name in enumerate(LABELS):
            pane = ttk.Frame(self.tabs)
            self.tabs.add(pane, text=name)
            if i in (5, 7):
                cols = (
                    ("Center MHz", "BW MHz", "Noise dBm", "STF/s", "Age")
                    if i == 5
                    else ("Time", "Event")
                )
                tree = ttk.Treeview(pane, columns=cols, show="headings")
                for j, c in enumerate(cols):
                    tree.heading(c, text=c)
                    tree.column(c, width=(300 if i == 7 and j == 1 else 85), anchor="w")
                tree.pack(fill="both", expand=True)
                self.tables[i] = tree
                self.canvases.append(None)
            else:
                c = tk.Canvas(
                    pane,
                    background=PAPER,
                    highlightthickness=1,
                    highlightbackground=GRID,
                )
                c.pack(fill="both", expand=True)
                c.bind("<Configure>", lambda e: setattr(self, "draw_due", True))
                self.canvases.append(c)
        self.tabs.bind(
            "<<NotebookTabChanged>>", lambda _: setattr(self, "draw_due", True)
        )
        for title, fields in [
            (
                "XIAO  /  RF readback",
                (
                    "Center",
                    "Bandwidth",
                    "Noise",
                    "STF / LTF per s",
                    "PSDU count",
                    "NB reports",
                    "Last offset",
                    "Reported power",
                    "RF sample age",
                    "I/Q capture age",
                ),
            ),
            (
                "Heltec  /  receiver and SPI",
                (
                    "Local center",
                    "Local noise",
                    "Local STF / LTF",
                    "Local PSDUs",
                    "Local RF age",
                    "Local I/Q age",
                    "Chip ID",
                    "Boot vector",
                    "Clock control",
                    "Timer rate",
                    "Poll duration",
                    "Good / failed",
                    "Local sample age",
                ),
            ),
        ]:
            frame = ttk.LabelFrame(side, text=" " + title + " ", padding=(6, 5))
            frame.pack(fill="x", padx=(6, 0), pady=(0, 7))
            for j, k in enumerate(fields):
                ttk.Label(frame, text=k).grid(row=j, column=0, sticky="w", pady=1)
                v = tk.StringVar(value="-")
                self.detail_vars[k] = v
                ttk.Label(
                    frame, textvariable=v, font=("Consolas", 9), foreground=BLUE
                ).grid(row=j, column=1, sticky="e", padx=4)
            frame.columnconfigure(1, weight=1)
        ttk.Separator(root).pack(fill="x")
        ttk.Label(root, textvariable=self.message, anchor="w", padding=(10, 5)).pack(
            fill="x"
        )
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.tabs.select(LABELS.index("Waterfall"))
        self.connect()
        self.tick()

    def send(self, cmd, *args):
        if self.station:
            self.station.commands.put((cmd, args))

    def choose(self, _=None):
        hz, b = PRESETS[self.preset.get()]
        self.freq.set(f"{hz / 1e6:.6f}")
        self.bw.set(str(b))
        self.apply()

    def apply(self, _=None):
        try:
            h = frequency(self.freq.get())
            b = int(self.bw.get())
        except ValueError as e:
            self.message.set(str(e))
            return
        self.preset.set(next((k for k, v in PRESETS.items() if v == (h, b)), "Manual"))
        self.sweeping.set(False)
        self.send("tune", h, b, self.target.get())
        self.message.set("Waiting for receiver acknowledgement...")

    def test(self, action, reverse=False):
        if self.testing or not self.station:
            self.message.set(
                "A bench test is in progress or the receivers are disconnected."
            )
            return
        source = ""
        if action == "transfer":
            source = filedialog.askopenfilename(title="File to send over Wi-Fi HaLow")
            if not source:
                return
            path = Path(source)
            dst = filedialog.asksaveasfilename(
                title="Save the received copy",
                initialfile=path.stem + "-received" + path.suffix,
            )
        else:
            dst = filedialog.asksaveasfilename(
                title="Save bench measurements",
                initialfile=f"halow-{action}.json",
                defaultextension=".json",
            )
        if not dst:
            return
        self.testing = True
        self.sweeping.set(False)
        self.station.cancel_test.clear()
        self.tabs.select(7)
        self.note(time.time(), f"Started {action} test")
        self.station.commands.put(("bench", (action, source, dst, reverse)))

    def connect(self):
        if self.station and self.station.is_alive():
            self.station.halt.set()
            self.message.set("Closing the current serial session...")
            self.root.after(150, self.connect)
            return
        if self.port_a.get().upper() == self.port_b.get().upper():
            self.message.set("Choose a distinct port for each device.")
            return
        self.events = queue.Queue()
        self.links = dict.fromkeys(self.links, False)
        self.role_text.clear()
        self.native_rf.clear()
        self.native_iq.clear()
        self.native_survey.clear()
        self.rf.clear()
        self.local.clear()
        self.spectra.clear()
        self.survey.clear()
        self.last_seq = None
        self.sweeping.set(False)
        self.station = Station(
            self.port_a.get(), self.port_b.get(), self.events, background=True
        )
        self.station.start()

    def note(self, t, s):
        self.log.append((stamp(t), s))
        self.message.set(s)

    def handle(self, e):
        typ = e["kind"]
        t = e["time"]
        if typ == "bench_done":
            self.testing = False
        elif typ == "link":
            role = e["role"]
            if self.role_text.get(role) != e["text"]:
                self.note(t, role.upper() + " - " + e["text"])
            self.role_text[role] = e["text"]
            self.links[role] = e["up"]
            if not e["up"] and role == "node":
                self.message.set("XIAO offline. Displaying last measured data.")
        elif typ == "message":
            self.note(t, e["text"])
        elif typ == "heltec_tuned":
            self.native_rf.clear()
            self.native_iq.clear()
            self.note(t, f"Heltec accepted {e['hz'] / 1e6:.6f} MHz / {e['bw']} MHz")
        elif typ == "heltec_rf":
            if self.native_rf and (e["hz"], e["bw"]) != (
                self.native_rf[-1]["hz"],
                self.native_rf[-1]["bw"],
            ):
                self.native_rf.clear()
                self.native_iq.clear()
            self.native_rf.append(e)
            self.native_survey[e["hz"], e["bw"]] = e
        elif typ == "heltec_capture":
            self.native_iq.append(e)
        elif typ == "tuned":
            self.rf.clear()
            self.spectra.clear()
            self.note(
                t, f"XIAO accepted {e['hz'] / 1e6:.6f} MHz, {e['bw']} MHz bandwidth."
            )
        elif typ == "local":
            if e["seq"] == self.last_seq:
                return
            self.last_seq = e["seq"]
            self.local.append(e)
            if e["page"] in range(len(VIEWS)):
                self.lcd_view.set(VIEWS[e["page"]])
        elif typ == "rf":
            self.rf.append(e)
            self.survey[e["hz"], e["bw"]] = e
            if e["detector_updated"]:
                self.note(
                    t,
                    f"Narrowband report at {e['hz'] / 1e6:.3f} MHz center, {e['offset']:+d} kHz, {e['power']} dBm.",
                )
        elif typ == "capture":
            self.spectra.append(e)
        self.records.append(e)
        self.draw_due = True

    def tick(self):
        while not self.events.empty():
            self.handle(self.events.get())
        if self.draw_due or time.monotonic() - self.last_draw > 1:
            self.draw_due = False
            self.last_draw = time.monotonic()
            self.redraw()
        self.after_id = self.root.after(180, self.tick)

    def details(self):
        rf = self.rf[-1] if self.rf else {}
        lo = self.local[-1] if self.local else {}
        vs = {}
        if rf:
            vs.update(
                {
                    "Center": f"{rf['hz'] / 1e6:.6f} MHz",
                    "Bandwidth": f"{rf['bw']} MHz",
                    "Noise": f"{rf['noise']} dBm",
                    "STF / LTF per s": value(rf["stf_rate"])
                    + " / "
                    + value(rf["ltf_rate"]),
                    "PSDU count": str(rf["psdu"]),
                    "NB reports": str(rf["nb_count"]),
                    "Last offset": (
                        f"{rf['offset']:+d} kHz" if rf["nb_count"] else "-"
                    ),
                    "Reported power": (f"{rf['power']} dBm" if rf["nb_count"] else "-"),
                    "RF sample age": age(rf["time"]),
                }
            )
        if self.spectra:
            vs["I/Q capture age"] = age(self.spectra[-1]["time"])
        if self.native_rf:
            n = self.native_rf[-1]
            vs.update(
                {
                    "Local center": f"{n['hz'] / 1e6:.6f} MHz",
                    "Local noise": f"{n['noise']} dBm",
                    "Local STF / LTF": value(n["stf_rate"])
                    + " / "
                    + value(n["ltf_rate"]),
                    "Local PSDUs": str(n["psdu"]),
                    "Local RF age": age(n["time"]),
                }
            )
        if self.native_iq:
            n = self.native_iq[-1]
            vs["Local I/Q age"] = age(n["time"] - n.get("capture_age_ms", 0) / 1000)
        if lo:
            vs.update(
                {
                    "Chip ID": lo["chip"].upper(),
                    "Boot vector": lo["boot"].upper(),
                    "Clock control": lo["clock"].upper(),
                    "Timer rate": f"{lo['khz']} kHz",
                    "Poll duration": f"{lo['us'] / 1000:.2f} ms",
                    "Good / failed": f"{lo['ok']} / {lo['bad']}",
                    "Local sample age": age(lo["time"]),
                }
            )
        for k, v in self.detail_vars.items():
            v.set(vs.get(k, "-"))
        self.linklabel.config(
            text="    ".join(
                r.upper() + " " + ("ONLINE" if s else "OFFLINE")
                for r, s in self.links.items()
            )
        )

    def redraw(self):
        self.details()
        i = self.tabs.index("current")
        if i in self.tables:
            tree = self.tables[i]
            tree.delete(*tree.get_children())
            rows = (
                [
                    (
                        f"{r['hz'] / 1e6:.6f}",
                        r["bw"],
                        r["noise"],
                        value(r["stf_rate"]),
                        age(r["time"]),
                    )
                    for _, r in sorted(
                        (
                            self.native_survey
                            if self.source.get() == "Heltec"
                            else self.survey
                        ).items()
                    )
                ]
                if i == 5
                else list(reversed(self.log))[:100]
            )
            for row in rows:
                tree.insert("", "end", values=row)
            return
        c = self.canvases[i]
        c.delete("all")
        w = c.winfo_width()
        h = c.winfo_height()
        if w < 90 or h < 100:
            return
        title = (
            "Receiver noise",
            "Preamble detections",
            "Baseband power spectrum",
            "Capture waterfall",
            "Complex sample plane",
            "",
            "Heltec SPI poll duration",
        )[i]
        sub = (
            "XIAO  /  upper-PHY noise estimate",
            "XIAO  /  short and long training fields per second",
            "XIAO  /  relative to capture peak",
            "XIAO  /  one row per changed I/Q capture",
            "XIAO  /  signed complex samples at 32 positions",
            "",
            "HT-HC01P  /  nine CRC-checked SPI reads per poll",
        )[i]
        c.create_text(
            19, 24, text=title, anchor="w", fill=INK, font=("Segoe UI", 17, "bold")
        )
        sub = sub.replace("XIAO", self.source.get()).replace("CRC-checked SPI", "SPI")
        c.create_text(
            20, 52, text=sub, anchor="w", fill="#516574", font=("Segoe UI", 9)
        )
        iq = self.native_iq if self.source.get() == "Heltec" else self.spectra
        rf = self.native_rf if self.source.get() == "Heltec" else self.rf
        data = self.local if i == 6 else iq if i in (2, 3, 4) else rf
        if not data:
            c.create_text(
                w / 2,
                h / 2,
                text="Awaiting a changed, stable I/Q capture"
                if i in (2, 3, 4)
                else "Waiting for measured samples",
                fill=BLUE,
                font=("Segoe UI", 12),
            )
            return
        x0, x1, y0, y1 = 62, w - 26, 85, h - 56
        if i == 4:
            side = min(x1 - x0, y1 - y0)
            cx = (x0 + x1) / 2
            cy = (y0 + y1) / 2
            half = side / 2
            c.create_rectangle(cx - half, cy - half, cx + half, cy + half, outline=GRID)
            c.create_line(cx - half, cy, cx + half, cy, fill=GRID)
            c.create_line(cx, cy - half, cx, cy + half, fill=GRID)
            xy = data[-1]["xy"]
            for a, b in zip(xy[::2], xy[1::2]):
                xx = cx + (a / 127.5 - 1) * half
                yy = cy - (b / 127.5 - 1) * half
                c.create_oval(xx - 2, yy - 2, xx + 2, yy + 2, fill=TEAL, outline="")
            c.create_text(
                cx,
                cy + half + 17,
                text=f"I  /  +/-{data[-1]['scale']} sample counts",
                fill=INK,
            )
            c.create_text(cx - half - 12, cy, text="Q", fill=INK)
            return
        if i == 3:
            frames = list(reversed(list(data)[-48:]))
            width, height = int(x1 - x0), int(y1 - y0)
            indexes = np.arange(width)
            pixels = np.full((height, width, 3), 246, dtype=np.uint8)
            stops = [0, 9, 18, 27, 36]
            colors = np.array(
                [
                    [8, 31, 54],
                    [21, 76, 113],
                    [35, 137, 155],
                    [209, 187, 106],
                    [255, 247, 210],
                ]
            )
            palette = np.stack(
                [np.interp(np.arange(37), stops, colors[:, k]) for k in range(3)],
                axis=1,
            )
            bands_by_row = [np.asarray(f.get("fine_bins", f["bins"])) for f in frames]
            bright, dark = np.percentile(np.concatenate(bands_by_row), [4, 96]).astype(
                int
            )
            dark = max(10, dark)
            bright = min(bright, dark - 10)
            visible_slots = max(12, len(frames))
            for row, bands in enumerate(bands_by_row):
                db = bands[indexes * len(bands) // width]
                levels = np.clip((dark - db) * 36 // (dark - bright), 0, 36)
                pixels[
                    row * height // visible_slots : (row + 1) * height // visible_slots
                ] = palette[levels]
            data_ppm = f"P6\n{width} {height}\n255\n".encode() + pixels.tobytes()
            self.water_image = tk.PhotoImage(data=data_ppm, format="PPM")
            c.create_image(x0, y0, anchor="nw", image=self.water_image)
            c.create_text(8, y0 + 7, anchor="w", text="Newest", fill=INK)
            self.freq_axis(c, data[-1], x0, x1, y1)
            c.create_text(
                x0,
                y0 - 12,
                anchor="w",
                text=f"{len(frames)} captures    Navy  {-dark} dB      Cream  {-bright} dB",
                fill=INK,
            )
            return
        vals = list(data)[-100:]
        if i == 2:
            bands = vals[-1].get("fine_bins", vals[-1]["bins"])
            lines = [([-min(36, x) for x in bands], BLUE, "dB to peak")]
            low, high = -36, 0
        elif i == 6:
            lines = [
                ([r["us"] / 1000 if r["live"] else None for r in vals], BLUE, "ms")
            ]
            low, high = (
                0,
                max(
                    1,
                    math.ceil(
                        max((v for v in lines[0][0] if v is not None), default=1)
                    ),
                ),
            )
        elif i == 1:
            lines = [
                ([r["stf_rate"] for r in vals], BLUE, "STF/s"),
                ([r["ltf_rate"] for r in vals], AMBER, "LTF/s"),
            ]
            low, high = (
                0,
                max(
                    1,
                    math.ceil(
                        max(
                            (v for a, _, _ in lines for v in a if v is not None),
                            default=1,
                        )
                    ),
                ),
            )
        else:
            lines = [([r["noise"] for r in vals], TEAL, "dBm")]
            low = 5 * math.floor((min(lines[0][0]) - 2) / 5)
            high = 5 * math.ceil((max(lines[0][0]) + 2) / 5)
        for j in range(5):
            y = y0 + (y1 - y0) * j / 4
            c.create_line(x0, y, x1, y, fill=GRID)
            c.create_text(
                x0 - 8,
                y,
                text=f"{high - (high - low) * j / 4:g}",
                anchor="e",
                font=("Consolas", 9),
                fill=INK,
            )
        for n, (arr, col, unit) in enumerate(lines):
            c.create_text(
                x0 + n * 85,
                y0 - 12,
                text=unit,
                anchor="w",
                fill=col,
                font=("Consolas", 9, "bold"),
            )
            prev = None
            for j, v in enumerate(arr):
                if v is None:
                    prev = None
                    continue
                x = (
                    x0 + j * (x1 - x0) / max(1, len(arr) - 1)
                    if i == 2
                    else x0
                    + (vals[j]["time"] - vals[0]["time"])
                    * (x1 - x0)
                    / max(1, vals[-1]["time"] - vals[0]["time"])
                )
                y = y1 - (v - low) * (y1 - y0) / (high - low)
                if prev and (i == 2 or vals[j]["time"] - vals[j - 1]["time"] < 4):
                    c.create_line(*prev, x, y, fill=col, width=2)
                c.create_rectangle(x - 1, y - 1, x + 1, y + 1, fill=col, outline="")
                prev = (x, y)
        if i == 2:
            self.freq_axis(c, vals[-1], x0, x1, y1)
        else:
            for x, r, anchor in ((x0, vals[0], "w"), (x1, vals[-1], "e")):
                c.create_text(
                    x,
                    y1 + 18,
                    text=stamp(r["time"]),
                    anchor=anchor,
                    font=MONO,
                    fill=INK,
                )

    def freq_axis(self, c, r, x0, x1, y):
        if (
            self.source.get() == "Heltec"
            and len(r.get("fine_bins", [])) == 128
            and r.get("bw") in (1, 2)
        ):
            step_khz = r["bw"] * 1000 / 128
            for k, anchor in ((-64, "w"), (0, "center"), (63, "e")):
                c.create_text(
                    x0 + (x1 - x0) * (k + 64) / 127,
                    y + 19,
                    text=f"{k * step_khz:+.1f} kHz",
                    anchor=anchor,
                    font=("Consolas", 9),
                    fill=INK,
                )
            return
        for x, m, a in ((x0, -0.5, "w"), ((x0 + x1) / 2, 0, "center"), (x1, 0.5, "e")):
            c.create_text(
                x,
                y + 19,
                text=(
                    f"{m:+g} cycles/sample"
                    if self.source.get() == "Heltec"
                    else f"{r['hz'] / 1e6 + m * r['bw']:.3f} MHz"
                ),
                anchor=a,
                font=("Consolas", 9),
                fill=INK,
            )

    def export(self):
        if not self.records:
            self.message.set("No samples to export yet.")
            return
        dest = filedialog.asksaveasfilename(
            defaultextension=".csv", initialfile="halow-session.csv"
        )
        if dest:
            rows = [
                {k: v for k, v in r.items() if k not in ("xy", "bins", "fine_bins")}
                for r in self.records
            ]
            with open(dest, "w", newline="", encoding="utf-8") as f:
                wr = csv.DictWriter(
                    f, fieldnames=sorted(set().union(*(r.keys() for r in rows)))
                )
                wr.writeheader()
                wr.writerows(rows)
            self.message.set(f"Exported {len(rows)} records.")

    def export_iq(self):
        iq = self.native_iq if self.source.get() == "Heltec" else self.spectra
        if not iq:
            self.message.set("No changed I/Q capture yet.")
            return
        dest = filedialog.asksaveasfilename(
            defaultextension=".json", initialfile="halow-iq-analysis.json"
        )
        if dest:
            Path(dest).write_text(json.dumps(iq[-1], indent=2))
            self.message.set("Saved capture analysis.")

    def close(self):
        if self.station:
            self.station.halt.set()
        self.root.destroy()


if __name__ == "__main__":
    window = tk.Tk()
    Workbench(window)
    window.mainloop()
