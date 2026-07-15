"""Interactive photoluminescence map viewer.

Python 3.9+, Tkinter, NumPy, Matplotlib and Pillow.
"""
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import numpy as np
import matplotlib
matplotlib.use("TkAgg")
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure
from matplotlib.widgets import RectangleSelector
from matplotlib.transforms import Affine2D
from matplotlib.colors import LogNorm, Normalize

try:
    from PIL import Image
except ImportError:
    Image = None

COLORMAPS = ("inferno", "viridis", "magma", "plasma", "cividis", "turbo", "jet", "gray")

TIPS = {
    "load_data": "Open a PL map (.npz / .npy / .csv / .tsv / .txt / .dat).\nEverything else works on the loaded map.",
    "load_optical": "Open a photo of the sample (PNG/JPG/TIF/BMP) and fit it\nover the map. Load the PL map first.",
    "clear_overlay": "Remove the optical image from the map.",
    "help": "Open the full guide to every control (F1).",
    "roi": "Drag a rectangle on the map to measure it:\nmean, std dev, pixel count, min/max and sum.",
    "point": "Click the map to snap to the nearest pixel and plot the\nline cuts through it along X and Y.",
    "cmap": "Colour ramp used to draw the map. Display only -\nit never changes the data.",
    "vmin": "Lowest value mapped to the bottom of the colour ramp.\nType a number and press Enter.",
    "vmax": "Highest value mapped to the top of the colour ramp.\nType a number and press Enter.",
    "auto": "Clip the colour limits to the 2nd/98th percentile, so a few\noutlier pixels stop washing out the rest of the map.",
    "full": "Reset the colour limits to the true min/max of the map.",
    "log": "Logarithmic colour ramp, for maps spanning decades.\nNon-positive values are ignored.",
    "bg": "Constant background to subtract from the map.",
    "subtract": "Subtract the BG value from the map as loaded.",
    "sub_min": "Shift the map so its minimum becomes zero.",
    "norm": "Divide the map by its largest absolute value (range 0..1).",
    "reset_proc": "Restore the data exactly as loaded, undoing any processing.",
    "scale": "Grow/shrink the optical image about its centre.\n1 = the fitted size.",
    "angle": "Rotate the optical image about its centre, in degrees.",
    "dx": "Shift the optical image along X, in map units,\nmeasured from the map centre (0 = centred).",
    "dy": "Shift the optical image along Y, in map units,\nmeasured from the map centre (0 = centred).",
    "opacity": "Optical image transparency.\n0 = invisible, 1 = fully hides the map underneath.",
    "show": "Show/hide the optical image without unloading it.",
    "reset_overlay": "Return the optical image to its fitted position\n(scale 1, no rotation, centred).",
    "save_fig": "Save the whole figure (map + both cuts) as PNG or PDF.",
    "export_cuts": "Save the current X and Y line cuts as two CSV files.",
    "export_map": "Save the displayed map as CSV: first row = X axis,\nfirst column = Y axis.",
}

HELP_TEXT = """\
PL MAP VISUALIZER

Loads a 2-D photoluminescence map, draws it as a colour map, and lets you measure
regions, take line cuts through any point, and align an optical image on top of it.


DATA FORMATS
  .npz    PL-map archive holding PL_map plus x_grid_mcl / y_grid_mcl. The archive
          stores the map as [X, Y]; it is transposed to [Y, X] and the two axes
          give the real stage coordinates used on the plots. GUI XY scans holding
          PL_data plus X_plot / Y_plot meshgrids are read the same way.
  .npy    A plain 2-D array, indexed [Y, X]. Axes become pixel indices 0..N.
  .csv    A 2-D numeric matrix, or a 3-column X,Y,value table which is reshaped
  .tsv    onto its own unique X/Y grid. (.txt and .dat are read the same way.)

  Load PL data ........ open a map; this is the starting point for everything.
  Load optical image .. open a photo and fit it over the map.
  Clear overlay ....... drop the optical image.


MAP TOOLS
  Draw region / average
      Drag a rectangle on the map. Every map pixel whose centre falls inside is
      averaged, and you get mean, standard deviation, pixel count, min/max and
      sum. The rectangle stays put and its handles can be dragged to adjust it;
      the numbers update each time you finish a drag.

  Draw point / X-Y cuts
      Click anywhere on the map. The click snaps to the nearest pixel and is
      marked with a cyan +. The lower-left panel shows the X cut (the map row at
      that Y) and the lower-right shows the Y cut (the map column at that X).
      The dashed line in each cut marks the point you clicked.


COLOR SCALE   (display only - this never changes the underlying data)
  Colormap ...... the colour ramp. inferno/viridis/magma/plasma/cividis are
                  perceptually uniform; gray suits publication figures; jet is
                  there only because some groups still expect it.
  min / max ..... the values pinned to the bottom/top of the ramp. Type a number
                  and press Enter.
  Auto 2-98% .... clip to the 2nd/98th percentile. A few hot pixels otherwise
                  compress the whole map into the bottom of the ramp; this is the
                  quickest way to make real structure visible.
  Full range .... put the limits back to the true min/max.
  Log scale ..... logarithmic ramp for maps spanning decades. Non-positive values
                  are ignored, and it reverts to linear if none are positive.


PROCESSING   (always applied to the map AS LOADED, so operations never stack)
  BG + Subtract ..... subtract a constant you type - e.g. a dark-count level.
  Subtract min ...... shift the minimum to zero.
  Normalize / max ... divide by the largest absolute value, giving a 0..1 map that
                      can be compared between scans taken at different powers.
  Reset processing .. restore the data exactly as loaded.

  Because every operation starts from the loaded map, "Subtract min" then
  "Normalize" gives a normalized map, not a normalized-and-then-shifted one. The
  colour limits are re-fitted to the new range after each operation.


OPTICAL OVERLAY
  When loaded, the image is fitted onto the map: centred on the map, its width
  matched to the map width, aspect ratio preserved. So it starts roughly aligned
  instead of somewhere off-screen. From there:

  Scale ....... grow/shrink about the image centre (1 = the fitted size).
  Rotate ...... degrees about the image centre.
  Move X/Y .... shift in MAP UNITS, measured from the map centre (0 = centred).
                The sliders span the map's own width/height.
  Opacity ..... 0 = invisible, 1 = fully hides the map underneath. Around 0.5 is
                usually best for lining features up.
  Show ........ toggle the image without unloading it - handy for A/B checking an
                alignment.
  Reset ....... back to the fitted position.

  The map's axes are pinned, so no amount of rotating or moving can push the map
  off-screen. Tip: set Opacity near 0.5, line up one obvious feature with Move,
  then fix the orientation with Rotate and the size with Scale.


EXPORT
  Save figure ....... the whole figure (map + both cuts) as PNG or PDF.
  Export X/Y cuts ... writes <name>_xcut.csv (columns X,PL) and <name>_ycut.csv
                      (columns Y,PL) for the point currently selected.
  Export map grid ... the displayed map as CSV, with the X axis as the first row
                      and the Y axis as the first column. The last region you
                      measured is recorded in the header comment.

  Exports always contain the PROCESSED data currently on screen, not the raw file.
"""


class Tooltip:
    """Hover help. Plain Tkinter, so it costs no extra dependency."""

    def __init__(self, widget, text, delay=500):
        self.widget, self.text, self.delay = widget, text, delay
        self.tip = None
        self.after_id = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _schedule(self, _event=None):
        self._cancel()
        self.after_id = self.widget.after(self.delay, self._show)

    def _cancel(self):
        if self.after_id is not None:
            self.widget.after_cancel(self.after_id)
            self.after_id = None

    def _show(self):
        if self.tip is not None or not self.widget.winfo_viewable():
            return
        x = self.widget.winfo_rootx() + 18
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 5
        self.tip = tk.Toplevel(self.widget)
        self.tip.wm_overrideredirect(True)
        self.tip.wm_geometry("+%d+%d" % (x, y))
        tk.Label(self.tip, text=self.text, justify="left", background="#ffffe1",
                 foreground="#1a1a1a", relief="solid", borderwidth=1,
                 font=("Segoe UI", 8)).pack(ipadx=5, ipady=3)

    def _hide(self, _event=None):
        self._cancel()
        if self.tip is not None:
            self.tip.destroy()
            self.tip = None


class PLViewer(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("PL Map Visualizer")
        self.geometry("1280x920")
        self.minsize(950, 650)
        self.raw = None           # map exactly as loaded
        self.data = None          # working map, after any processing
        self.x = self.y = None
        self.optical = None
        self.data_name = ""
        self.overlay_artist = None
        self.selector = None
        self.point_cid = None
        self.colorbar = None
        self.map_img = None
        self.point_marker = None
        self.last_point = None    # (ix, iy) of the last selected point
        self.last_region = None   # one-line summary of the last region, for export headers
        self._xlim = self._ylim = None
        self._log_warned = False
        self.help_win = None
        self._build_ui()
        self.bind("<F1>", lambda _e: self.show_help())

    # ------------------------------------------------------------------ UI

    def _build_ui(self):
        style = ttk.Style(self)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        style.configure("TLabelframe.Label", font=("Segoe UI", 9, "bold"), foreground="#243b53")
        style.configure("Hint.TLabel", font=("Segoe UI", 8), foreground="#5c6b7a")
        style.configure("Status.TLabel", font=("Segoe UI", 9), foreground="#243b53")

        bar = ttk.Frame(self, padding=(8, 6))
        bar.pack(fill="x")
        for text, cmd, key in (("Load PL data", self.load_data, "load_data"),
                               ("Load optical image", self.load_optical, "load_optical"),
                               ("Clear overlay", self.clear_overlay, "clear_overlay")):
            btn = ttk.Button(bar, text=text, command=cmd)
            btn.pack(side="left", padx=(0, 6))
            Tooltip(btn, TIPS[key])
        help_btn = ttk.Button(bar, text="?  Help", width=8, command=self.show_help)
        help_btn.pack(side="right")
        Tooltip(help_btn, TIPS["help"])
        ttk.Label(bar, text="Hover any control for a description", style="Hint.TLabel").pack(side="right", padx=10)

        overlay = ttk.LabelFrame(self, text="Optical overlay", padding=(8, 5))
        overlay.pack(fill="x", padx=8, pady=(0, 4))
        self.scale = tk.DoubleVar(value=1.0)
        self.angle = tk.DoubleVar(value=0.0)
        self.dx = tk.DoubleVar(value=0.0)
        self.dy = tk.DoubleVar(value=0.0)
        self.opacity = tk.DoubleVar(value=0.5)
        self.sliders = {}
        # Two rows of three label/slider/entry groups keeps the sliders wide enough to use.
        for key, label, var, lo, hi, row, col in (("scale", "Scale", self.scale, .05, 10, 0, 0),
                                                  ("angle", "Rotate", self.angle, -180, 180, 0, 3),
                                                  ("opacity", "Opacity", self.opacity, 0, 1, 0, 6),
                                                  ("dx", "Move X", self.dx, -100, 100, 1, 0),
                                                  ("dy", "Move Y", self.dy, -100, 100, 1, 3)):
            ttk.Label(overlay, text=label).grid(row=row, column=col, sticky="e", padx=(6, 4), pady=3)
            slider = ttk.Scale(overlay, variable=var, from_=lo, to=hi,
                               command=lambda _v: self.refresh_overlay())
            slider.grid(row=row, column=col + 1, sticky="ew", pady=3)
            self.sliders[key] = slider
            entry = ttk.Entry(overlay, textvariable=var, width=6)
            entry.grid(row=row, column=col + 2, sticky="w", padx=(5, 12), pady=3)
            entry.bind("<Return>", lambda _e: self.refresh_overlay())
            Tooltip(slider, TIPS[key])
            Tooltip(entry, TIPS[key])
        for col in (1, 4, 7):
            overlay.columnconfigure(col, weight=1)
        buttons = ttk.Frame(overlay)
        buttons.grid(row=1, column=6, columnspan=3, sticky="w", padx=(6, 0))
        self.show_overlay = tk.BooleanVar(value=True)
        show = ttk.Checkbutton(buttons, text="Show", variable=self.show_overlay,
                               command=self.refresh_overlay)
        show.pack(side="left")
        Tooltip(show, TIPS["show"])
        reset = ttk.Button(buttons, text="Reset", width=8, command=self.reset_overlay)
        reset.pack(side="left", padx=8)
        Tooltip(reset, TIPS["reset_overlay"])

        self.status = tk.StringVar(value="Load a 2D map to begin  -  click 'Load PL data', or press F1 for help")
        status_bar = ttk.Frame(self, relief="sunken", padding=(8, 4))
        status_bar.pack(side="bottom", fill="x")
        ttk.Label(status_bar, textvariable=self.status, style="Status.TLabel").pack(side="left")

        body = ttk.PanedWindow(self, orient="horizontal")
        body.pack(fill="both", expand=True, padx=8, pady=(4, 6))

        # The side panel scrolls: on a short window the lower sections would
        # otherwise run off the bottom and become unreachable.
        side_wrap = ttk.Frame(body)
        body.add(side_wrap, weight=0)
        side_canvas = tk.Canvas(side_wrap, borderwidth=0, highlightthickness=0, width=232)
        side_scroll = ttk.Scrollbar(side_wrap, orient="vertical", command=side_canvas.yview)
        side_canvas.configure(yscrollcommand=side_scroll.set)
        side_scroll.pack(side="right", fill="y")
        side_canvas.pack(side="left", fill="both", expand=True)
        side = ttk.Frame(side_canvas, padding=(0, 0, 8, 0))
        side_canvas.create_window((0, 0), window=side, anchor="nw")
        side.bind("<Configure>",
                  lambda _e: side_canvas.configure(scrollregion=side_canvas.bbox("all")))

        def _wheel(event):
            side_canvas.yview_scroll(int(-event.delta / 120), "units")

        # Bind only while the pointer is over the panel, so the wheel still
        # belongs to the plots everywhere else.
        side_canvas.bind("<Enter>", lambda _e: side_canvas.bind_all("<MouseWheel>", _wheel))
        side_canvas.bind("<Leave>", lambda _e: side_canvas.unbind_all("<MouseWheel>"))

        plots = ttk.Frame(body)
        body.add(plots, weight=1)

        tools = ttk.LabelFrame(side, text="1 - Map tools", padding=5)
        tools.pack(fill="x")
        self.mode = tk.StringVar(value="")
        roi_btn = ttk.Radiobutton(tools, text="Draw region / average", variable=self.mode,
                                  value="roi", command=self.enable_roi)
        roi_btn.pack(anchor="w")
        Tooltip(roi_btn, TIPS["roi"])
        point_btn = ttk.Radiobutton(tools, text="Draw point / X-Y cuts", variable=self.mode,
                                    value="point", command=self.enable_point)
        point_btn.pack(anchor="w")
        Tooltip(point_btn, TIPS["point"])

        # The result belongs with the tools that produce it, and this keeps the
        # readout on screen instead of at the far end of the panel.
        results = ttk.LabelFrame(side, text="Result", padding=5)
        results.pack(fill="x", pady=(6, 0))
        self.result = tk.StringVar(value="No measurement yet.\nPick a map tool above.")
        ttk.Label(results, textvariable=self.result, justify="left", wraplength=185,
                  font=("Consolas", 9)).pack(anchor="nw")

        colors = ttk.LabelFrame(side, text="2 - Color scale", padding=5)
        colors.pack(fill="x", pady=(6, 0))
        self.cmap = tk.StringVar(value="inferno")
        combo = ttk.Combobox(colors, textvariable=self.cmap, values=list(COLORMAPS),
                             state="readonly", width=12)
        combo.pack(fill="x")
        combo.bind("<<ComboboxSelected>>", lambda _e: self.update_map_display())
        Tooltip(combo, TIPS["cmap"])
        limits = ttk.Frame(colors)
        limits.pack(fill="x", pady=4)
        self.vmin = tk.StringVar()
        self.vmax = tk.StringVar()
        ttk.Label(limits, text="min").pack(side="left")
        min_entry = ttk.Entry(limits, textvariable=self.vmin, width=7)
        min_entry.pack(side="left", padx=(3, 6))
        Tooltip(min_entry, TIPS["vmin"])
        ttk.Label(limits, text="max").pack(side="left")
        max_entry = ttk.Entry(limits, textvariable=self.vmax, width=7)
        max_entry.pack(side="left", padx=3)
        Tooltip(max_entry, TIPS["vmax"])
        for entry in (min_entry, max_entry):
            entry.bind("<Return>", lambda _e: self.update_map_display())
        limit_btns = ttk.Frame(colors)
        limit_btns.pack(fill="x")
        auto = ttk.Button(limit_btns, text="Auto 2-98%", command=self.auto_contrast)
        auto.pack(side="left", fill="x", expand=True)
        Tooltip(auto, TIPS["auto"])
        full = ttk.Button(limit_btns, text="Full range", command=self.full_range)
        full.pack(side="left", fill="x", expand=True, padx=(4, 0))
        Tooltip(full, TIPS["full"])
        self.logscale = tk.BooleanVar(value=False)
        log = ttk.Checkbutton(colors, text="Log scale", variable=self.logscale,
                              command=self.update_map_display)
        log.pack(anchor="w", pady=(3, 0))
        Tooltip(log, TIPS["log"])

        proc = ttk.LabelFrame(side, text="3 - Processing", padding=5)
        proc.pack(fill="x", pady=(6, 0))
        bg_row = ttk.Frame(proc)
        bg_row.pack(fill="x")
        self.bg_value = tk.StringVar(value="0")
        ttk.Label(bg_row, text="BG").pack(side="left")
        bg_entry = ttk.Entry(bg_row, textvariable=self.bg_value, width=8)
        bg_entry.pack(side="left", padx=3)
        Tooltip(bg_entry, TIPS["bg"])
        sub = ttk.Button(bg_row, text="Subtract", command=self.subtract_value)
        sub.pack(side="left")
        Tooltip(sub, TIPS["subtract"])
        for text, cmd, key in (("Subtract min", self.subtract_min, "sub_min"),
                               ("Normalize / max", self.normalize_max, "norm"),
                               ("Reset processing", self.reset_processing, "reset_proc")):
            btn = ttk.Button(proc, text=text, command=cmd)
            btn.pack(fill="x", pady=(3, 0))
            Tooltip(btn, TIPS[key])

        export = ttk.LabelFrame(side, text="4 - Export", padding=5)
        export.pack(fill="x", pady=(6, 0))
        for text, cmd, key in (("Save figure", self.save_figure, "save_fig"),
                               ("Export X/Y cuts", self.export_cuts, "export_cuts"),
                               ("Export map grid", self.export_map, "export_map")):
            btn = ttk.Button(export, text=text, command=cmd)
            btn.pack(fill="x", pady=(0, 3))
            Tooltip(btn, TIPS[key])

        # constrained_layout keeps the labels and colorbar from colliding as the
        # window is resized; fixed margins clipped them on a small window.
        self.fig = Figure(figsize=(9, 7), dpi=100, constrained_layout=True)
        # The map spans the full top row; the two cuts sit side by side underneath.
        grid = self.fig.add_gridspec(2, 2, height_ratios=[1.35, 1])
        self.ax_map = self.fig.add_subplot(grid[0, :])
        self.ax_x = self.fig.add_subplot(grid[1, 0])
        self.ax_y = self.fig.add_subplot(grid[1, 1])
        self.canvas = FigureCanvasTkAgg(self.fig, master=plots)
        self.canvas.get_tk_widget().pack(fill="both", expand=True)

    def show_help(self):
        if self.help_win is not None and self.help_win.winfo_exists():
            self.help_win.lift()
            return
        self.help_win = tk.Toplevel(self)
        self.help_win.title("PL Map Visualizer - guide")
        frame = ttk.Frame(self.help_win, padding=8)
        frame.pack(fill="both", expand=True)
        # Sized in characters, not pixels: the guide is column-aligned, and this
        # keeps it readable whatever the display scaling does to the font.
        text = tk.Text(frame, wrap="none", width=88, height=34, font=("Consolas", 9),
                       background="#fbfbfd", foreground="#1a1a1a", relief="flat", padx=10, pady=8)
        vscroll = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
        hscroll = ttk.Scrollbar(frame, orient="horizontal", command=text.xview)
        text.configure(yscrollcommand=vscroll.set, xscrollcommand=hscroll.set)
        text.grid(row=0, column=0, sticky="nsew")
        vscroll.grid(row=0, column=1, sticky="ns")
        hscroll.grid(row=1, column=0, sticky="ew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        text.insert("1.0", HELP_TEXT)
        text.tag_configure("head", font=("Consolas", 10, "bold"), foreground="#243b53")
        for line_no, line in enumerate(HELP_TEXT.splitlines(), start=1):
            if line and not line.startswith(" ") and line.strip():
                text.tag_add("head", "%d.0" % line_no, "%d.end" % line_no)
        text.config(state="disabled")
        ttk.Button(self.help_win, text="Close", command=self.help_win.destroy).pack(pady=(0, 8))

    @staticmethod
    def _dval(var, default=0.0):
        """Read a Tk numeric variable, tolerating half-typed entry text."""
        try:
            return float(var.get())
        except (tk.TclError, ValueError):
            return default

    # ---------------------------------------------------------------- data

    def load_data(self):
        path = filedialog.askopenfilename(filetypes=[("Data", "*.npy *.npz *.csv *.txt *.dat *.tsv"), ("All files", "*.*")])
        if not path:
            return
        try:
            self.raw, self.x, self.y = self.read_data(path)
        except Exception as exc:
            messagebox.showerror("Could not read data", str(exc))
            return
        self.data = self.raw.copy()
        self.data_name = Path(path).stem
        self.last_point = None
        self.last_region = None
        self.result.set("")
        self._log_warned = False
        self._autoscale_vars()
        self._configure_move_sliders()
        self.draw_map()
        self.status.set("Loaded " + Path(path).name)

    @staticmethod
    def read_data(path):
        suffix = Path(path).suffix.lower()
        if suffix == ".npy":
            arr = np.load(path)
        elif suffix == ".npz":
            z = np.load(path)
            # New-GUI XY scans store the map already as [Y, X] with meshgrid axes.
            if all(key in z.files for key in ("PL_data", "X_plot", "Y_plot")):
                arr = np.asarray(z["PL_data"], dtype=float)
                xm = np.asarray(z["X_plot"], dtype=float)
                ym = np.asarray(z["Y_plot"], dtype=float)
                x_axis = xm[0, :] if xm[0, 0] != xm[0, -1] else xm[:, 0]
                y_axis = ym[:, 0] if ym[0, 0] != ym[-1, 0] else ym[0, :]
                if arr.shape != (len(y_axis), len(x_axis)):
                    arr = arr.T
                return arr, x_axis, y_axis
            # These PL-map archives contain coordinate axes plus the map.
            # Prefer the named map and preserve its physical coordinates.
            map_keys = ("PL_map", "pl_map", "map", "data", "intensity")
            map_key = next((key for key in map_keys if key in z.files), None)
            if map_key is None:
                candidates = [key for key in z.files if np.asarray(z[key]).ndim == 2]
                if not candidates:
                    raise ValueError("NPZ archive contains no 2D map array. Keys: " + ", ".join(z.files))
                map_key = candidates[0]
            arr = np.asarray(z[map_key], dtype=float)
            x_key = next((key for key in ("x_grid_mcl", "x_grid", "x", "X") if key in z.files), None)
            y_key = next((key for key in ("y_grid_mcl", "y_grid", "y", "Y") if key in z.files), None)
            if x_key and y_key:
                x_axis, y_axis = np.asarray(z[x_key], dtype=float).ravel(), np.asarray(z[y_key], dtype=float).ravel()
                if arr.shape == (len(x_axis), len(y_axis)):
                    arr = arr.T
                elif arr.shape != (len(y_axis), len(x_axis)):
                    raise ValueError("Map shape %s does not match X/Y axes (%d, %d)." % (arr.shape, len(x_axis), len(y_axis)))
                return arr, x_axis, y_axis
        else:
            arr = np.loadtxt(path, delimiter="\t" if suffix == ".tsv" else "," if suffix == ".csv" else None)
        arr = np.asarray(arr, dtype=float)
        if arr.ndim == 2 and arr.shape[1] == 3 and arr.shape[0] > 3:
            xs, ys = np.unique(arr[:, 0]), np.unique(arr[:, 1])
            out = np.full((len(ys), len(xs)), np.nan)
            for xx, yy, vv in arr:
                out[np.argmin(abs(ys - yy)), np.argmin(abs(xs - xx))] = vv
            return out, xs, ys
        if arr.ndim != 2:
            raise ValueError("Data must be a 2D array or a 3-column x,y,value table.")
        return arr, np.arange(arr.shape[1]), np.arange(arr.shape[0])

    # --------------------------------------------------------- color scale

    def _autoscale_vars(self, lo_pct=None, hi_pct=None):
        if self.data is None:
            return
        finite = self.data[np.isfinite(self.data)]
        if finite.size == 0:
            self.vmin.set("0")
            self.vmax.set("1")
            return
        if lo_pct is None:
            lo, hi = float(finite.min()), float(finite.max())
        else:
            lo, hi = (float(v) for v in np.percentile(finite, [lo_pct, hi_pct]))
        self.vmin.set("%.6g" % lo)
        self.vmax.set("%.6g" % hi)

    def _current_norm(self):
        lo, hi = self._dval(self.vmin, 0.0), self._dval(self.vmax, 1.0)
        if hi <= lo:
            hi = lo + 1e-12
        if not self.logscale.get():
            return Normalize(vmin=lo, vmax=hi)
        positive = self.data[np.isfinite(self.data) & (self.data > 0)] if self.data is not None else np.array([])
        if positive.size == 0:
            if not self._log_warned:
                messagebox.showwarning("Log scale", "Map has no positive values; keeping a linear scale.")
                self._log_warned = True
            self.logscale.set(False)
            return Normalize(vmin=lo, vmax=hi)
        floor = float(positive.min())
        lo = lo if lo > 0 else floor
        if hi <= lo:
            hi = lo * 10
        return LogNorm(vmin=lo, vmax=hi)

    def update_map_display(self):
        if self.map_img is None or self.data is None:
            return
        self.map_img.set_cmap(self.cmap.get())
        self.map_img.set_norm(self._current_norm())
        if self.colorbar is not None:
            self.colorbar.update_normal(self.map_img)
        self.canvas.draw_idle()

    def auto_contrast(self):
        self._autoscale_vars(2, 98)
        self.update_map_display()

    def full_range(self):
        self._autoscale_vars()
        self.update_map_display()

    # ---------------------------------------------------------- map & cuts

    def draw_map(self):
        if self.data is None:
            return
        if self.colorbar is not None:
            self.colorbar.remove()
            self.colorbar = None
        # Clearing the axes drops every artist, including the overlay and marker.
        self.ax_map.clear()
        self.ax_x.clear()
        self.ax_y.clear()
        self.overlay_artist = None
        self.point_marker = None
        extent = [self.x[0], self.x[-1], self.y[0], self.y[-1]]
        self.map_img = self.ax_map.imshow(self.data, origin="lower", aspect="auto", extent=extent,
                                          cmap=self.cmap.get(), norm=self._current_norm())
        self.ax_map.set_title("PL map"); self.ax_map.set_xlabel("X"); self.ax_map.set_ylabel("Y")
        self.colorbar = self.fig.colorbar(self.map_img, ax=self.ax_map, fraction=.046, pad=.04, label="PL")
        self._xlim, self._ylim = self.ax_map.get_xlim(), self.ax_map.get_ylim()
        self.ax_x.set_title("X cut (select a point)"); self.ax_x.set_xlabel("X"); self.ax_x.set_ylabel("PL")
        self.ax_y.set_title("Y cut (select a point)"); self.ax_y.set_xlabel("Y"); self.ax_y.set_ylabel("PL")
        for ax in (self.ax_x, self.ax_y):
            ax.grid(True, alpha=.3)
        if self.mode.get() == "roi":
            self.enable_roi()
        self.refresh_overlay()
        self.canvas.draw_idle()

    def enable_roi(self):
        self.mode.set("roi")
        self._disconnect_point()
        if self.data is None:
            return
        if self.selector is not None:
            self.selector.set_active(False)
        self.selector = RectangleSelector(self.ax_map, self.roi_selected, useblit=True,
                                          button=[1], interactive=True)
        self.status.set("Drag a rectangle on the PL map")

    def roi_selected(self, e1, e2):
        if e1.xdata is None or e2.xdata is None or self.data is None:
            return
        xa, xb = sorted((e1.xdata, e2.xdata))
        ya, yb = sorted((e1.ydata, e2.ydata))
        ix = np.where((self.x >= xa) & (self.x <= xb))[0]
        iy = np.where((self.y >= ya) & (self.y <= yb))[0]
        if not len(ix) or not len(iy):
            self.result.set("Region covers no map pixels.\nDraw a larger rectangle.")
            return
        vals = self.data[np.ix_(iy, ix)]
        count = int(np.isfinite(vals).sum())
        if count == 0:
            self.result.set("Region has no finite values.")
            return
        mean, std = float(np.nanmean(vals)), float(np.nanstd(vals))
        lo, hi, total = float(np.nanmin(vals)), float(np.nanmax(vals)), float(np.nansum(vals))
        self.last_region = ("X %.6g..%.6g, Y %.6g..%.6g, n=%d, mean=%.6g, std=%.6g, min=%.6g, max=%.6g"
                            % (xa, xb, ya, yb, count, mean, std, lo, hi))
        self.result.set("Region average: %.6g\nStd dev: %.6g\nPixels: %d\nMin / max: %.6g / %.6g\nSum: %.6g"
                        % (mean, std, count, lo, hi, total))
        self.status.set("Region measured")

    def enable_point(self):
        self.mode.set("point")
        if self.data is None:
            return
        if self.selector is not None:
            self.selector.set_active(False)
        if self.point_cid is None:
            self.point_cid = self.canvas.mpl_connect("button_press_event", self.point_selected)
        self.status.set("Click a point on the PL map")

    def _disconnect_point(self):
        if self.point_cid is not None:
            self.canvas.mpl_disconnect(self.point_cid)
            self.point_cid = None

    def point_selected(self, event):
        if event.inaxes is not self.ax_map or event.xdata is None or self.data is None:
            return
        ix = int(np.argmin(abs(self.x - event.xdata)))
        iy = int(np.argmin(abs(self.y - event.ydata)))
        self.last_point = (ix, iy)
        self.ax_x.clear()
        self.ax_y.clear()
        self.ax_x.plot(self.x, self.data[iy, :], color="tab:blue")
        self.ax_x.axvline(self.x[ix], ls="--", color="0.5")
        self.ax_y.plot(self.y, self.data[:, ix], color="tab:green")
        self.ax_y.axvline(self.y[iy], ls="--", color="0.5")
        self.ax_x.set_title("X cut at Y=%.4g" % self.y[iy]); self.ax_x.set_xlabel("X"); self.ax_x.set_ylabel("PL")
        self.ax_y.set_title("Y cut at X=%.4g" % self.x[ix]); self.ax_y.set_xlabel("Y"); self.ax_y.set_ylabel("PL")
        for ax in (self.ax_x, self.ax_y):
            ax.grid(True, alpha=.3)
        if self.point_marker is not None:
            self.point_marker.remove()
        self.point_marker = self.ax_map.plot(self.x[ix], self.y[iy], "+", color="cyan",
                                             ms=12, mew=2, zorder=5)[0]
        self.result.set("Point: X=%.6g, Y=%.6g\nPL: %.6g" % (self.x[ix], self.y[iy], self.data[iy, ix]))
        self.status.set("Line cuts updated")
        self.canvas.draw_idle()

    # ------------------------------------------------------------ overlay

    def load_optical(self):
        if Image is None:
            messagebox.showerror("Missing Pillow", "Install Pillow to load optical images.")
            return
        if self.data is None:
            messagebox.showinfo("Load data first",
                                "Load a PL map first so the optical image can be fitted to it.")
            return
        path = filedialog.askopenfilename(filetypes=[("Images", "*.png *.jpg *.jpeg *.tif *.tiff *.bmp"), ("All files", "*.*")])
        if not path:
            return
        self.optical = np.asarray(Image.open(path).convert("RGBA"))
        self.reset_overlay()
        self.status.set("Optical image fitted to the map - use Scale / Rotate / Move to align")

    def _configure_move_sliders(self):
        """Translation is in map units, so the sliders track the map's own span."""
        if self.x is None:
            return
        map_w = abs(float(self.x[-1] - self.x[0])) or 1.0
        map_h = abs(float(self.y[-1] - self.y[0])) or 1.0
        self.sliders["dx"].configure(from_=-map_w, to=map_w)
        self.sliders["dy"].configure(from_=-map_h, to=map_h)

    def refresh_overlay(self):
        if self.overlay_artist is not None:
            self.overlay_artist.remove()
            self.overlay_artist = None
        if self.optical is None or self.data is None or not self.show_overlay.get():
            self.canvas.draw_idle()
            return
        h, w = self.optical.shape[:2]
        cx = (float(self.x[0]) + float(self.x[-1])) / 2.0
        cy = (float(self.y[0]) + float(self.y[-1])) / 2.0
        map_w = abs(float(self.x[-1] - self.x[0])) or 1.0
        # Pixels -> map units. One uniform factor keeps the image's aspect ratio, and at
        # scale=1 / offset=0 the image lands exactly on top of the map.
        fit = map_w / float(w)
        transform = (Affine2D()
                     .scale(fit)
                     .scale(self._dval(self.scale, 1.0))
                     .rotate_deg(self._dval(self.angle))
                     .translate(cx + self._dval(self.dx), cy + self._dval(self.dy))
                     + self.ax_map.transData)
        self.overlay_artist = self.ax_map.imshow(self.optical, origin="upper",
                                                 extent=(-w / 2., w / 2., -h / 2., h / 2.),
                                                 alpha=self._dval(self.opacity, .5),
                                                 transform=transform, zorder=3)
        # A rotated or moved overlay must never rescale the map.
        if self._xlim is not None:
            self.ax_map.set_xlim(self._xlim)
            self.ax_map.set_ylim(self._ylim)
        self.canvas.draw_idle()

    def clear_overlay(self):
        self.optical = None
        if self.overlay_artist is not None:
            self.overlay_artist.remove()
            self.overlay_artist = None
        self.canvas.draw_idle()

    def reset_overlay(self):
        for var, val in ((self.scale, 1.), (self.angle, 0.), (self.dx, 0.), (self.dy, 0.), (self.opacity, .5)):
            var.set(val)
        self.show_overlay.set(True)
        self.refresh_overlay()

    # --------------------------------------------------------- processing

    def _apply(self, func, label):
        if self.raw is None:
            messagebox.showinfo("No data", "Load a PL map first.")
            return
        try:
            self.data = func(self.raw.astype(float))
        except Exception as exc:
            messagebox.showerror("Processing failed", str(exc))
            return
        self._autoscale_vars()
        self.draw_map()
        self.status.set(label)

    def subtract_value(self):
        try:
            bg = float(self.bg_value.get())
        except ValueError:
            messagebox.showerror("Invalid value", "Background must be a number.")
            return
        self._apply(lambda a: a - bg, "Subtracted background %g" % bg)

    def subtract_min(self):
        self._apply(lambda a: a - np.nanmin(a), "Subtracted map minimum")

    def normalize_max(self):
        def normalize(a):
            peak = np.nanmax(np.abs(a))
            if not np.isfinite(peak) or peak == 0:
                raise ValueError("Map maximum is zero or not finite; cannot normalize.")
            return a / peak
        self._apply(normalize, "Normalized to max")

    def reset_processing(self):
        self._apply(lambda a: a.copy(), "Processing reset")

    # ------------------------------------------------------------- export

    def save_figure(self):
        path = filedialog.asksaveasfilename(defaultextension=".png", filetypes=[("PNG", "*.png"), ("PDF", "*.pdf")])
        if path:
            self.fig.savefig(path, dpi=200)
            self.status.set("Figure saved")

    def export_cuts(self):
        if self.last_point is None:
            messagebox.showinfo("No cuts", "Select a point first with 'Draw point / X-Y cuts'.")
            return
        path = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV", "*.csv")],
                                            initialfile=(self.data_name or "map") + "_cuts.csv")
        if not path:
            return
        ix, iy = self.last_point
        base = Path(path)
        x_path = base.with_name(base.stem + "_xcut.csv")
        y_path = base.with_name(base.stem + "_ycut.csv")
        np.savetxt(x_path, np.column_stack([self.x, self.data[iy, :]]), delimiter=",",
                   header="X cut at Y=%.6g\nX,PL" % self.y[iy], comments="# ")
        np.savetxt(y_path, np.column_stack([self.y, self.data[:, ix]]), delimiter=",",
                   header="Y cut at X=%.6g\nY,PL" % self.x[ix], comments="# ")
        self.status.set("Cuts exported")
        messagebox.showinfo("Exported", "Wrote:\n%s\n%s" % (x_path.name, y_path.name))

    def export_map(self):
        if self.data is None:
            messagebox.showinfo("No data", "Load a PL map first.")
            return
        path = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV", "*.csv")],
                                            initialfile=(self.data_name or "map") + "_map.csv")
        if not path:
            return
        grid = np.full((len(self.y) + 1, len(self.x) + 1), np.nan)
        grid[0, 1:] = self.x
        grid[1:, 0] = self.y
        grid[1:, 1:] = self.data
        header = "PL map grid; first row = X axis, first column = Y axis"
        if self.last_region:
            header += "\nlast region: " + self.last_region
        np.savetxt(path, grid, delimiter=",", header=header, comments="# ")
        self.status.set("Map exported")


if __name__ == "__main__":
    PLViewer().mainloop()
