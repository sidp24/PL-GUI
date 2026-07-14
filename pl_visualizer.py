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

try:
    from PIL import Image
except ImportError:
    Image = None


class PLViewer(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("PL Map Visualizer")
        self.geometry("1250x850")
        self.minsize(950, 650)
        self.data = None
        self.x = self.y = None
        self.optical = None
        self.data_name = ""
        self.overlay_artist = None
        self.selector = None
        self.point_cid = None
        self.colorbar = None
        self._build_ui()

    def _build_ui(self):
        bar = ttk.Frame(self, padding=6)
        bar.pack(fill="x")
        ttk.Button(bar, text="Load PL data", command=self.load_data).pack(side="left")
        ttk.Button(bar, text="Load optical image", command=self.load_optical).pack(side="left", padx=5)
        ttk.Button(bar, text="Clear overlay", command=self.clear_overlay).pack(side="left")
        ttk.Button(bar, text="Save figure", command=self.save_figure).pack(side="left", padx=5)
        self.status = tk.StringVar(value="Load a 2D map to begin")
        ttk.Label(bar, textvariable=self.status).pack(side="right", padx=8)

        controls = ttk.LabelFrame(self, text="Optical overlay", padding=5)
        controls.pack(fill="x", padx=6, pady=(0, 5))
        self.scale = tk.DoubleVar(value=1.0)
        self.angle = tk.DoubleVar(value=0.0)
        self.dx = tk.DoubleVar(value=0.0)
        self.dy = tk.DoubleVar(value=0.0)
        for label, var, lo, hi, step in (("Scale", self.scale, .05, 10, .05),
                                          ("Rotate (deg)", self.angle, -180, 180, 1),
                                          ("Move X", self.dx, -1000, 1000, 1),
                                          ("Move Y", self.dy, -1000, 1000, 1)):
            ttk.Label(controls, text=label).pack(side="left", padx=(5, 2))
            ttk.Scale(controls, variable=var, from_=lo, to=hi,
                      command=lambda _v: self.refresh_overlay()).pack(side="left", fill="x", expand=True, padx=(0, 8))
            ttk.Entry(controls, textvariable=var, width=7).pack(side="left", padx=(0, 8))
        ttk.Button(controls, text="Reset", command=self.reset_overlay).pack(side="left")

        body = ttk.PanedWindow(self, orient="horizontal")
        body.pack(fill="both", expand=True, padx=6, pady=6)
        side = ttk.Frame(body, padding=5)
        body.add(side, weight=0)
        plots = ttk.Frame(body)
        body.add(plots, weight=1)
        ttk.Label(side, text="Map tools", font=("TkDefaultFont", 10, "bold")).pack(anchor="w")
        ttk.Button(side, text="Draw region / average", command=self.enable_roi).pack(fill="x", pady=3)
        ttk.Button(side, text="Draw point / X-Y cuts", command=self.enable_point).pack(fill="x", pady=3)
        self.result = tk.StringVar(value="")
        ttk.Label(side, textvariable=self.result, wraplength=190, justify="left").pack(anchor="w", pady=12)
        ttk.Label(side, text="Accepted data:\n• .npy / .npz 2D array\n• CSV/TSV/text 2D matrix\n• 3 columns: x, y, value", justify="left").pack(anchor="w", pady=10)

        self.fig = Figure(figsize=(9, 7), dpi=100)
        self.ax_map = self.fig.add_subplot(221)
        self.ax_x = self.fig.add_subplot(223)
        self.ax_y = self.fig.add_subplot(224)
        self.fig.subplots_adjust(left=.07, right=.95, bottom=.08, top=.93, hspace=.38, wspace=.28)
        self.canvas = FigureCanvasTkAgg(self.fig, master=plots)
        self.canvas.get_tk_widget().pack(fill="both", expand=True)

    def load_data(self):
        path = filedialog.askopenfilename(filetypes=[("Data", "*.npy *.npz *.csv *.txt *.dat *.tsv"), ("All files", "*.*")])
        if not path:
            return
        try:
            self.data, self.x, self.y = self.read_data(path)
            self.data_name = Path(path).stem
            self.status.set("Loaded " + Path(path).name)
            self.draw_map()
        except Exception as exc:
            messagebox.showerror("Could not read data", str(exc))

    @staticmethod
    def read_data(path):
        suffix = Path(path).suffix.lower()
        if suffix == ".npy":
            arr = np.load(path)
        elif suffix == ".npz":
            z = np.load(path)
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

    def draw_map(self):
        if self.colorbar is not None:
            self.colorbar.remove()
            self.colorbar = None
        self.ax_map.clear(); self.ax_x.clear(); self.ax_y.clear()
        extent = [self.x[0], self.x[-1], self.y[0], self.y[-1]]
        self.ax_map.imshow(self.data, origin="lower", aspect="auto", extent=extent, cmap="inferno")
        self.ax_map.set_title("PL map"); self.ax_map.set_xlabel("X"); self.ax_map.set_ylabel("Y")
        self.colorbar = self.ax_map.figure.colorbar(self.ax_map.images[0], ax=self.ax_map, fraction=.046, pad=.04, label="PL")
        self.ax_x.set_title("X cut (select a point)"); self.ax_x.set_xlabel("X"); self.ax_x.set_ylabel("PL")
        self.ax_y.set_title("Y cut (select a point)"); self.ax_y.set_xlabel("Y"); self.ax_y.set_ylabel("PL")
        self.refresh_overlay(); self.canvas.draw_idle()

    def enable_roi(self):
        if self.data is None: return
        if self.selector: self.selector.set_active(False)
        self.selector = RectangleSelector(self.ax_map, self.roi_selected, useblit=True, button=[1], interactive=True)
        self.status.set("Drag a rectangle on the PL map")

    def roi_selected(self, e1, e2):
        xa, xb = sorted((e1.xdata, e2.xdata)); ya, yb = sorted((e1.ydata, e2.ydata))
        ix = np.where((self.x >= xa) & (self.x <= xb))[0]; iy = np.where((self.y >= ya) & (self.y <= yb))[0]
        if len(ix) and len(iy):
            vals = self.data[np.ix_(iy, ix)]
            self.result.set("Region average: %.6g\nPixels: %d\nMin / max: %.6g / %.6g" % (np.nanmean(vals), np.isfinite(vals).sum(), np.nanmin(vals), np.nanmax(vals)))
            self.status.set("Region measured")

    def enable_point(self):
        if self.data is None: return
        if self.selector: self.selector.set_active(False)
        self.status.set("Click a point on the PL map")
        if self.point_cid is None:
            self.point_cid = self.canvas.mpl_connect("button_press_event", self.point_selected)

    def point_selected(self, event):
        if event.inaxes != self.ax_map or event.xdata is None: return
        ix = int(np.argmin(abs(self.x - event.xdata))); iy = int(np.argmin(abs(self.y - event.ydata)))
        self.ax_x.clear(); self.ax_y.clear()
        self.ax_x.plot(self.x, self.data[iy, :], color="tab:blue"); self.ax_x.axvline(self.x[ix], ls="--", color="0.5")
        self.ax_y.plot(self.y, self.data[:, ix], color="tab:green"); self.ax_y.axvline(self.y[iy], ls="--", color="0.5")
        self.ax_x.set_title("X cut at Y=%.4g" % self.y[iy]); self.ax_x.set_xlabel("X"); self.ax_x.set_ylabel("PL")
        self.ax_y.set_title("Y cut at X=%.4g" % self.x[ix]); self.ax_y.set_xlabel("Y"); self.ax_y.set_ylabel("PL")
        self.result.set("Point: X=%.6g, Y=%.6g\nPL: %.6g" % (self.x[ix], self.y[iy], self.data[iy, ix]))
        self.status.set("Line cuts updated"); self.canvas.draw_idle()

    def load_optical(self):
        if Image is None:
            messagebox.showerror("Missing Pillow", "Install Pillow to load optical images."); return
        path = filedialog.askopenfilename(filetypes=[("Images", "*.png *.jpg *.jpeg *.tif *.tiff *.bmp"), ("All files", "*.*")])
        if path:
            self.optical = np.asarray(Image.open(path).convert("RGBA")); self.reset_overlay(); self.status.set("Optical overlay loaded")

    def refresh_overlay(self):
        if self.optical is None: return
        if self.overlay_artist is not None: self.overlay_artist.remove()
        h, w = self.optical.shape[:2]
        t = Affine2D().scale(self.scale.get(), self.scale.get()).rotate_deg(self.angle.get()).translate(self.dx.get(), self.dy.get()) + self.ax_map.transData
        self.overlay_artist = self.ax_map.imshow(self.optical, origin="lower", extent=(-w/2, w/2, -h/2, h/2), alpha=.45, transform=t, zorder=3)
        self.canvas.draw_idle()

    def clear_overlay(self):
        self.optical = None
        if self.overlay_artist: self.overlay_artist.remove(); self.overlay_artist = None
        self.canvas.draw_idle()

    def reset_overlay(self):
        for var, val in ((self.scale, 1.), (self.angle, 0.), (self.dx, 0.), (self.dy, 0.)): var.set(val)
        self.refresh_overlay()

    def save_figure(self):
        path = filedialog.asksaveasfilename(defaultextension=".png", filetypes=[("PNG", "*.png"), ("PDF", "*.pdf")])
        if path: self.fig.savefig(path, dpi=200); self.status.set("Figure saved")


if __name__ == "__main__":
    PLViewer().mainloop()
