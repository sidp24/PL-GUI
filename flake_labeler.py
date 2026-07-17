"""One-command flake labeling workflow for the new GUI XY scans.

Walks every ``*XY_scan*.npz`` in the scan folder, shows the matching
``*_PL.png`` next to the live map, and lets you type the flake ID for each scan.

YOU decide what gets measured: drag a freehand loop around the flake on the map
and only the pixels inside your outline count. Nothing is recorded until a
region is drawn - the tool never picks the region for you. The absolute PL
ceiling is kept as a guide (the lime contour shows what sits above it, and the
verdict says what the field of view holds), and can optionally strip substrate
pixels that slipped inside your outline. The map is drawn on an absolute colour
scale because PL counts carry from run to run - the per-scan colours in the PNG
make a bare substrate scan look like it has structure.

    python flake_labeler.py             # resumes where you left off
    python flake_labeler.py --restart   # relabel everything from scratch

Outputs (both rewritten after every action, so quitting any time is safe):
    data/flake_pl_measurements.csv   one row per labeled region (audit trail)
    data/flake_pl_summary.csv        Flake id, Thickness (nm), PL, ...
    data/labeler_config.json         substrate ceiling + absolute colour limits

You label with just the group number (e.g. ``5``); the letters are assigned
automatically within each group by PL, ``a`` = dimmest = thinnest, so the IDs in
the summary always reflect the measured brightness ordering. Reruns of the same
region are detected and flagged, and re-measurements of the same member are NOT
averaged: the latest one counts, with the others kept in the log and reported as
Repeats/Spread in the summary.

Thickness values you type into the summary CSV are preserved when the file is
regenerated - they are keyed to the measurement (source scan + PL), not to the
letter, so they stay with the right flake even when new members shift the
letters around. The interactive viewer (pl_visualizer.py) is untouched and
still opens individual scans on its own.
"""
import argparse
import csv
import hashlib
import json
import re
import time
from pathlib import Path
import tkinter as tk
from tkinter import messagebox, ttk

import numpy as np
import matplotlib
matplotlib.use("TkAgg")
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure
from matplotlib.widgets import LassoSelector
from matplotlib.path import Path as MplPath
from matplotlib.patches import Polygon
import matplotlib.image as mpimg

GROUP_RE = re.compile(r"^\d+$")
SKIP = "SKIP"
LOG_FIELDS = ("scan", "flake_id", "pl_mean", "pl_median", "pl_std",
              "n_pixels", "method", "ceiling", "verdict", "time")

# Absolute PL counts. Across these scans the substrate sits at ~30 (early runs)
# or ~110 (later runs) while flakes run 300+, so one ceiling separates them in
# every scan. Adjustable in the UI and remembered in labeler_config.json.
DEFAULT_CEILING = 150.0
# A field whose 99th/1st percentile ratio is below this has no real contrast:
# it is all one thing, and which one is decided by the ceiling.
UNIFORM_CONTRAST = 3.0
# Same shape and this correlated = the same region scanned again.
RERUN_CORR = 0.90

# Flake IDs from the master sample sheet. Groups with no measurements yet keep
# these rows in the summary, so their thickness can still be filled in; once a
# group is measured, its rows are the measured members with auto letters.
DEFAULT_FLAKE_IDS = (
    "1a 1b 1c 1d 1e 2a 2b 2c 3a 3b 4a 4b 4c 5a 5b 5c 6a 6b 6c 7 "
    "8a 8b 8c 9a 9b 9c 9d 10a 10b 11a 11b 11c 12 13 14 15a 15b 16 "
    "17a 17b 18 19 20 21 22a 22b 22c 23a 23b 24 25 26a 26b 27 28a 28b "
    "29a 29b 29c 30 31a 31b 31c 31d 31e 32a 32b 33a 33b 33c 33d"
).split()
SEED_GROUPS = {}
for _fid in DEFAULT_FLAKE_IDS:
    SEED_GROUPS.setdefault(re.match(r"\d+", _fid).group(), []).append(_fid)


def member_letter(i):
    """0 -> a, 1 -> b, ... 25 -> z, 26 -> aa (bijective base 26)."""
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(97 + r) + s
    return s


def read_scan(path):
    """Return (map[Y, X], x_axis, y_axis) for a scan archive."""
    z = np.load(path)
    if all(k in z.files for k in ("PL_data", "X_plot", "Y_plot")):
        arr = np.asarray(z["PL_data"], dtype=float)
        X = np.asarray(z["X_plot"], dtype=float)
        Y = np.asarray(z["Y_plot"], dtype=float)
        x = X[0, :] if X[0, 0] != X[0, -1] else X[:, 0]
        y = Y[:, 0] if Y[0, 0] != Y[-1, 0] else Y[0, :]
        if arr.shape != (len(y), len(x)):
            arr = arr.T
        return arr, x, y
    key = next((k for k in ("PL_map", "pl_map", "map", "data", "intensity") if k in z.files),
               next((k for k in z.files if np.asarray(z[k]).ndim == 2), None))
    if key is None:
        raise ValueError("no 2D map in %s (keys: %s)" % (path, ", ".join(z.files)))
    arr = np.asarray(z[key], dtype=float)
    return arr, np.arange(arr.shape[1]), np.arange(arr.shape[0])


def classify_field(vals, ceiling):
    """What does this field of view hold? Judged on absolute PL, so the verdict
    means the same thing in every scan.

    Returns (verdict, mask_substrate, detail).
    """
    vals = vals[np.isfinite(vals)]
    if vals.size == 0:
        return "empty", True, "no finite pixels"
    p1, p99 = np.percentile(vals, [1, 99])
    above = float((vals > ceiling).mean())
    contrast = p99 / p1 if p1 > 0 else np.inf
    if above < 0.02:
        return ("substrate only", True,
                "nothing above %g counts - bare substrate, skip it" % ceiling)
    if above > 0.98:
        return ("flake only", False,
                "every pixel above %g - no substrate in view" % ceiling)
    if contrast < UNIFORM_CONTRAST:
        return ("unclear", True,
                "flat field (x%.1f range), %.0f%% above %g - check it by eye"
                % (contrast, 100 * above, ceiling))
    return ("flake + substrate", True,
            "%.0f%% of the field above %g" % (100 * above, ceiling))


def scan_groups(arrays):
    """Map scan name -> list of other scans holding the same region.

    Exact byte-identical maps are duplicate files; same-shape maps that are
    strongly correlated are the same region scanned again. Either way the second
    one carries no new information.
    """
    names = list(arrays)
    twins = {n: [] for n in names}
    digests = {n: hashlib.md5(np.ascontiguousarray(a).tobytes()).hexdigest()
               for n, a in arrays.items()}
    for i, a_name in enumerate(names):
        a = arrays[a_name]
        for b_name in names[i + 1:]:
            b = arrays[b_name]
            if a.shape != b.shape or a.size == 0:
                continue
            if digests[a_name] == digests[b_name]:
                kind, score = "duplicate", 1.0
            elif a.std() > 0 and b.std() > 0:
                corr = float(np.corrcoef(a.ravel(), b.ravel())[0, 1])
                if not np.isfinite(corr) or corr < RERUN_CORR:
                    continue
                kind, score = "rerun", corr
            else:
                continue
            twins[a_name].append((b_name, kind, score))
            twins[b_name].append((a_name, kind, score))
    return twins


class FlakeLabeler(tk.Tk):
    def __init__(self, scans, png_dir, out_dir):
        super().__init__()
        self.title("Flake PL labeler")
        self.geometry("1500x880")
        self.minsize(1150, 700)
        self.scans = scans
        self.png_dir = png_dir
        self.log_path = out_dir / "flake_pl_measurements.csv"
        self.summary_path = out_dir / "flake_pl_summary.csv"
        self.config_path = out_dir / "labeler_config.json"
        self.rows = self._load_log()
        self.index = 0
        self.data = self.x = self.y = None
        self.map_img = None
        self.colorbar = None
        self.ceiling_line = None
        self.mask_contour = None
        self.selector = None
        self.region_mask = None
        self.region_patch = None
        self.verdict = ""

        arrays = {}
        for p in scans:
            try:
                arrays[p.name] = read_scan(p)[0]
            except Exception:
                arrays[p.name] = np.zeros((1, 1))
        self.twins = scan_groups(arrays)
        self.cfg = self._load_config(arrays)

        self._build_ui()
        done = {r["scan"] for r in self.rows}
        self.index = next((i for i, s in enumerate(scans) if s.name not in done), 0)
        self.load_scan()
        if self.index:
            self.set_status("Resumed at scan %d/%d - %d already handled"
                            % (self.index + 1, len(scans), len(done)))

    # ------------------------------------------------------------- storage

    def _load_config(self, arrays):
        cfg = {"substrate_ceiling": DEFAULT_CEILING, "abs_vmin": None, "abs_vmax": None}
        if self.config_path.exists():
            try:
                cfg.update(json.loads(self.config_path.read_text()))
            except (ValueError, OSError):
                pass
        if cfg["abs_vmin"] is None or cfg["abs_vmax"] is None:
            # One colour scale for every scan, so the same PL is the same colour
            # everywhere. Pooling all scans keeps it honest as data is added.
            pool = np.concatenate([a[np.isfinite(a)].ravel() for a in arrays.values()]) \
                if arrays else np.array([0.0, 1.0])
            lo, hi = np.percentile(pool, [1, 99]) if pool.size else (0.0, 1.0)
            cfg["abs_vmin"], cfg["abs_vmax"] = float(lo), float(max(hi, lo + 1))
        self._save_config(cfg)
        return cfg

    def _save_config(self, cfg=None):
        cfg = cfg if cfg is not None else self.cfg
        try:
            self.config_path.write_text(json.dumps(cfg, indent=2))
        except OSError:
            pass

    def _load_log(self):
        if not self.log_path.exists():
            return []
        with open(self.log_path, newline="", encoding="utf-8") as fh:
            return [row for row in csv.DictReader(fh) if row.get("scan")]

    def persist(self):
        """Rewrite the log and regenerate the summary. Called after every change."""
        with open(self.log_path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=LOG_FIELDS, extrasaction="ignore")
            writer.writeheader()
            writer.writerows({k: r.get(k, "") for k in LOG_FIELDS} for r in self.rows)
        self.write_summary()

    def _compute_members(self):
        """Group measurements by flake number and letter them by PL.

        Returns {number: [member, ...]} with members sorted dimmest-first, so
        letters follow thickness (a = dimmest = thinnest). A member is one
        physical flake/region; a measurement collapses into an existing member
        (newest counts) instead of becoming a new one when it is the same scan
        re-measured whole-field (a ceiling tweak), or a twin scan of it (a
        rerun of the same region). The letter of the group's only member is
        dropped: a lone flake is just its number, as in the sample sheet.
        """
        groups = {}
        # Scan names are timestamps, so this ordering is chronological and the
        # last row processed for a member is the newest measurement of it.
        for row in sorted((r for r in self.rows if r["flake_id"] != SKIP),
                          key=lambda r: (r["scan"], r.get("time", ""))):
            m = re.match(r"\d+", row["flake_id"])
            if not m:
                continue   # unparseable legacy label; visible in the log only
            members = groups.setdefault(m.group(), [])
            target = None
            for mem in members:
                same_scan_field = (mem["row"]["scan"] == row["scan"]
                                   and mem["row"]["method"].startswith("field")
                                   and row["method"].startswith("field"))
                twin = any(t[0] == row["scan"]
                           for t in self.twins.get(mem["row"]["scan"], []))
                if same_scan_field or twin:
                    target = mem
                    break
            if target is None:
                members.append({"row": row, "repeats": [row]})
            else:
                target["repeats"].append(row)
                target["row"] = row
        for number, members in groups.items():
            members.sort(key=lambda mem: float(mem["row"]["pl_mean"]))
            for i, mem in enumerate(members):
                mem["id"] = number if len(members) == 1 else number + member_letter(i)
        return groups

    def write_summary(self):
        # Thickness is typed by hand into the summary; carry it across rewrites.
        # Measured rows are keyed by (source scan, PL) - the measurement itself -
        # because the letters move when a new member changes a group's PL
        # ordering, and the thickness must move with the flake, not the letter.
        # Seed rows have no measurement, so they are keyed by their ID.
        th_meas, th_seed = {}, {}
        if self.summary_path.exists():
            with open(self.summary_path, newline="", encoding="utf-8") as fh:
                for row in csv.DictReader(fh):
                    th = (row.get("Thickness (nm)") or "").strip()
                    if not th:
                        continue
                    if (row.get("Source scan") or "").strip():
                        th_meas[(row["Source scan"].strip(), (row.get("PL") or "").strip())] = th
                    else:
                        th_seed[(row.get("Flake id") or "").strip()] = th
        groups = self._compute_members()
        with open(self.summary_path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(["Flake id", "Thickness (nm)", "PL",
                             "Source scan", "Repeats", "Spread"])
            for number in sorted(set(SEED_GROUPS) | set(groups), key=int):
                if number not in groups:
                    for fid in SEED_GROUPS[number]:
                        writer.writerow([fid, th_seed.get(fid, ""), "", "", "", ""])
                    continue
                for mem in groups[number]:
                    pl = "%.1f" % float(mem["row"]["pl_mean"])
                    means = [float(r["pl_mean"]) for r in mem["repeats"]]
                    writer.writerow([mem["id"], th_meas.get((mem["row"]["scan"], pl), ""),
                                     pl, mem["row"]["scan"], len(mem["repeats"]),
                                     "%.1f" % (max(means) - min(means)) if len(means) > 1 else ""])

    def rows_for(self, scan_name):
        return [r for r in self.rows if r["scan"] == scan_name]

    # ------------------------------------------------------------------ UI

    def _build_ui(self):
        style = ttk.Style(self)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        style.configure("Big.TLabel", font=("Segoe UI", 13, "bold"), foreground="#243b53")
        style.configure("Mono.TLabel", font=("Consolas", 9))
        style.configure("Verdict.TLabel", font=("Segoe UI", 10, "bold"))

        top = ttk.Frame(self, padding=(8, 6))
        top.pack(fill="x")
        self.progress = ttk.Label(top, text="", font=("Segoe UI", 10, "bold"))
        self.progress.pack(side="left")
        ttk.Button(top, text="Next ▶", command=self.next_scan).pack(side="right")
        ttk.Button(top, text="Skip scan (substrate/junk)", command=self.skip_scan).pack(side="right", padx=6)
        ttk.Button(top, text="◀ Back", command=self.prev_scan).pack(side="right")
        self.absolute = tk.BooleanVar(value=True)
        ttk.Checkbutton(top, text="Absolute colour scale", variable=self.absolute,
                        command=self.rescale_colors).pack(side="right", padx=16)

        # A container holds the banner's place in the layout, so showing and
        # hiding it never reorders the panels below.
        self.twin_frame = ttk.Frame(self)
        self.twin_frame.pack(fill="x", padx=8)
        self.twin_note = tk.Label(self.twin_frame, text="", font=("Segoe UI", 9, "bold"),
                                  bg="#fff3cd", fg="#7a5c00", anchor="w", padx=8, pady=3)

        self.status = tk.StringVar(value="")
        bar = ttk.Frame(self, relief="sunken", padding=(8, 4))
        bar.pack(side="bottom", fill="x")
        ttk.Label(bar, textvariable=self.status).pack(side="left")

        body = ttk.Frame(self)
        body.pack(fill="both", expand=True, padx=8, pady=(0, 4))

        self.fig = Figure(figsize=(10.5, 6.5), dpi=100, constrained_layout=True)
        grid = self.fig.add_gridspec(1, 2, width_ratios=[1, 1.12])
        self.ax_png = self.fig.add_subplot(grid[0, 0])
        self.ax_map = self.fig.add_subplot(grid[0, 1])
        self.canvas = FigureCanvasTkAgg(self.fig, master=body)
        self.canvas.get_tk_widget().pack(side="left", fill="both", expand=True)

        side = ttk.Frame(body, padding=(8, 0, 0, 0), width=280)
        side.pack(side="right", fill="y")
        side.pack_propagate(False)

        v_box = ttk.LabelFrame(side, text="This field of view", padding=6)
        v_box.pack(fill="x")
        self.verdict_label = ttk.Label(v_box, text="", style="Verdict.TLabel")
        self.verdict_label.pack(anchor="w")
        self.verdict_detail = ttk.Label(v_box, text="", style="Mono.TLabel",
                                        justify="left", wraplength=250)
        self.verdict_detail.pack(anchor="w")

        auto_box = ttk.LabelFrame(side, text="Drawn region (draw on the map)", padding=6)
        auto_box.pack(fill="x", pady=(6, 0))
        self.auto_big = ttk.Label(auto_box, text="—", style="Big.TLabel")
        self.auto_big.pack(anchor="w")
        self.auto_detail = ttk.Label(auto_box, text="", style="Mono.TLabel", justify="left")
        self.auto_detail.pack(anchor="w")
        ttk.Button(auto_box, text="Clear region (Esc)", command=self.clear_selection).pack(fill="x", pady=(4, 0))

        thr_box = ttk.LabelFrame(side, text="Substrate ceiling (guide)", padding=6)
        thr_box.pack(fill="x", pady=(6, 0))
        self.ceiling = tk.DoubleVar(value=self.cfg["substrate_ceiling"])
        self.thr_slider = ttk.Scale(thr_box, variable=self.ceiling, from_=0, to=1,
                                    command=lambda _v: self.refresh_stats())
        self.thr_slider.pack(fill="x")
        thr_row = ttk.Frame(thr_box)
        thr_row.pack(fill="x", pady=(3, 0))
        self.thr_entry = ttk.Entry(thr_row, width=8)
        self.thr_entry.pack(side="left")
        self.thr_entry.bind("<Return>", self._thr_typed)
        ttk.Button(thr_row, text="Global", width=7, command=self.use_global_ceiling).pack(side="left", padx=4)
        ttk.Button(thr_row, text="Save as global", command=self.save_global_ceiling).pack(side="left")
        self.use_mask = tk.BooleanVar(value=False)
        ttk.Checkbutton(thr_box, text="Drop pixels at/below it from\nthe drawn region",
                        variable=self.use_mask, command=self.refresh_stats).pack(anchor="w", pady=(3, 0))
        ttk.Label(thr_box, text="Lime contour marks what is above.\nYour outline decides what counts.",
                  style="Mono.TLabel", justify="left").pack(anchor="w", pady=(3, 0))

        hot_box = ttk.LabelFrame(side, text="Outlier hotspots", padding=6)
        hot_box.pack(fill="x", pady=(6, 0))
        self.exclude_hotspots = tk.BooleanVar(value=False)
        ttk.Checkbutton(hot_box, text="Exclude hotspots (top N%)",
                        variable=self.exclude_hotspots, command=self.refresh_stats).pack(anchor="w")
        self.hotspot_pct = tk.DoubleVar(value=5.0)
        hot_row = ttk.Frame(hot_box)
        hot_row.pack(fill="x", pady=(3, 0))
        ttk.Label(hot_row, text="top").pack(side="left", padx=3)
        self.hot_slider = ttk.Scale(hot_row, variable=self.hotspot_pct, from_=0, to=20,
                                    command=lambda _v: self.refresh_stats())
        self.hot_slider.pack(side="left", fill="x", expand=True)
        self.hot_entry = ttk.Entry(hot_row, width=5)
        self.hot_entry.pack(side="left", padx=3)
        self.hot_entry.bind("<Return>", self._hot_typed)
        ttk.Label(hot_row, text="%").pack(side="left")
        ttk.Label(hot_box, text="Remove bright pixels/defects\nfrom the average.",
                  style="Mono.TLabel", justify="left").pack(anchor="w", pady=(3, 0))

        add_box = ttk.LabelFrame(side, text="Label", padding=6)
        add_box.pack(fill="x", pady=(6, 0))
        row = ttk.Frame(add_box)
        row.pack(fill="x")
        ttk.Label(row, text="Group #").pack(side="left")
        self.fid_entry = ttk.Entry(row, width=8, font=("Segoe UI", 11))
        self.fid_entry.pack(side="left", padx=6)
        ttk.Button(row, text="Add", command=self.add_flake).pack(side="left")
        ttk.Label(add_box, text="number only, e.g. 5 - letters are\nassigned by PL (a = dimmest\n= thinnest)",
                  style="Mono.TLabel", justify="left").pack(anchor="w", pady=(4, 0))

        rec_box = ttk.LabelFrame(side, text="Recorded for this scan", padding=6)
        rec_box.pack(fill="both", expand=True, pady=(6, 0))
        self.rec_list = tk.Listbox(rec_box, height=5, font=("Consolas", 9))
        self.rec_list.pack(fill="both", expand=True)
        btns = ttk.Frame(rec_box)
        btns.pack(fill="x", pady=(4, 0))
        ttk.Button(btns, text="Undo last", command=self.undo_last).pack(side="left", fill="x", expand=True)
        ttk.Button(btns, text="Clear scan", command=self.clear_scan).pack(side="left", fill="x", expand=True, padx=(4, 0))

        ttk.Label(side, style="Mono.TLabel", justify="left", text=(
            "Drag a loop around a flake,\n"
            "then Enter with a number = add\n"
            "Enter, box empty    = next scan\n"
            "  (marks it skipped if nothing\n"
            "   was recorded)\n"
            "Letters re-sort as members are\n"
            "added; re-measures not averaged,\n"
            "the newest wins.")).pack(anchor="w", pady=6)

        self.bind("<Return>", self._on_return)
        self.bind("<Escape>", lambda _e: self.clear_selection())

    # ------------------------------------------------------------ per scan

    def _clim(self):
        """Colour limits. Absolute by default: PL counts carry between runs, so
        one scale makes substrate look like substrate in every scan, while the
        per-scan limits in the PNG give a bare field the same contrast as a flake."""
        finite = self.data[np.isfinite(self.data)] if self.data is not None else np.array([])
        if self.absolute.get():
            return self.cfg["abs_vmin"], self.cfg["abs_vmax"], "absolute %g-%g counts" % (
                self.cfg["abs_vmin"], self.cfg["abs_vmax"])
        if finite.size:
            lo, hi = np.percentile(finite, [2, 98])
            return float(lo), float(hi), "this scan only - not comparable"
        return 0.0, 1.0, "empty"

    def rescale_colors(self):
        if self.map_img is None:
            return
        lo, hi, scale = self._clim()
        self.map_img.set_clim(lo, max(hi, lo + 1e-9))
        self.ax_map.set_title("%s  %s  [%s]" % (self.scans[self.index].stem,
                                                self.data.shape, scale), fontsize=8)
        self._draw_mask()   # the ceiling marker lives on the colorbar

    def load_scan(self):
        scan = self.scans[self.index]
        try:
            self.data, self.x, self.y = read_scan(scan)
        except Exception as exc:
            self.data = self.x = self.y = None
            messagebox.showerror("Could not read scan", "%s\n%s" % (scan.name, exc))
        self.region_mask = None
        self.region_patch = None   # its artist dies with ax_map.clear() below
        self.progress.config(text="Scan %d / %d - %s" % (self.index + 1, len(self.scans), scan.name))
        self._show_twin_note(scan)

        self.ax_png.clear()
        png = self.png_dir / (scan.stem + "PL.png")
        if png.exists():
            self.ax_png.imshow(mpimg.imread(str(png)))
            self.ax_png.set_title(png.name + "  (per-scan colours)", fontsize=8)
        else:
            self.ax_png.text(.5, .5, "no PL png found", ha="center", va="center")
        self.ax_png.set_axis_off()

        if self.colorbar is not None:
            self.colorbar.remove()
            self.colorbar = None
        self.mask_contour = None
        self.ceiling_line = None
        self.ax_map.clear()
        if self.data is not None:
            finite = self.data[np.isfinite(self.data)]
            lo, hi, scale = self._clim()
            self.map_img = self.ax_map.imshow(
                self.data, origin="lower", aspect="equal", cmap="coolwarm",
                extent=[self.x[0], self.x[-1], self.y[0], self.y[-1]],
                vmin=lo, vmax=max(hi, lo + 1e-9))
            self.colorbar = self.fig.colorbar(self.map_img, ax=self.ax_map,
                                              fraction=.046, pad=.04, label="PL (counts)")
            self.ax_map.set_title("%s  %s  [%s]" % (scan.stem, self.data.shape, scale), fontsize=8)
            self._make_selector()
            if finite.size:
                top = max(float(np.percentile(finite, 99.9)), float(self.ceiling.get()) * 1.5)
                self.thr_slider.configure(from_=float(min(finite.min(), 0)), to=max(top, 1))
            # A fresh scan starts from the global ceiling, so one odd scan's
            # override never silently follows you into the next one.
            self.ceiling.set(self.cfg["substrate_ceiling"])
        self.refresh_stats()
        self.refresh_recorded()
        self.fid_entry.delete(0, "end")
        self.fid_entry.focus_set()

    def _show_twin_note(self, scan):
        twins = self.twins.get(scan.name, [])
        if not twins:
            self.twin_note.pack_forget()
            return
        bits = []
        for name, kind, score in twins:
            labels = [r["flake_id"] for r in self.rows_for(name) if r["flake_id"] != SKIP]
            state = ("labeled " + ", ".join(labels)) if labels else (
                "skipped" if self.rows_for(name) else "not done yet")
            bits.append("%s of %s (%.2f) - %s"
                        % (kind, name.replace("GUI_", "").replace("_XY_scan_.npz", ""),
                           score, state))
        self.twin_note.config(text="Same region: " + " | ".join(bits) +
                              "   - no need to measure it twice")
        self.twin_note.pack(fill="x")

    def _stats(self, region=None, mask=None):
        """Stats of the pixels the user drew (a boolean map mask), with substrate
        and hotspots optionally clipped out of the drawn region."""
        if self.data is None or region is None:
            return None
        ceiling = float(self.ceiling.get())
        mask = self.use_mask.get() if mask is None else mask
        vals = self.data[region]
        method = "lasso"
        vals = vals[np.isfinite(vals)]
        if mask:
            vals = vals[vals > ceiling]
            method += "+mask"
        if self.exclude_hotspots.get() and vals.size > 0:
            pct = float(self.hotspot_pct.get())
            cutoff = np.percentile(vals, 100 - pct)
            vals = vals[vals <= cutoff]
            method += "+hotspot"
        if vals.size == 0:
            return None
        return {"pl_mean": float(vals.mean()), "pl_median": float(np.median(vals)),
                "pl_std": float(vals.std()), "n_pixels": int(vals.size),
                "method": method, "ceiling": "%.6g" % ceiling if mask else "",
                "verdict": self.verdict}

    def refresh_stats(self):
        self.thr_entry.delete(0, "end")
        self.thr_entry.insert(0, "%.6g" % self.ceiling.get())
        self.hot_entry.delete(0, "end")
        self.hot_entry.insert(0, "%.1f" % self.hotspot_pct.get())
        if self.data is None:
            return
        finite = self.data[np.isfinite(self.data)]
        verdict, _mask, detail = classify_field(finite, float(self.ceiling.get()))
        self.verdict = verdict
        colour = {"substrate only": "#b54708", "flake only": "#0b6b3a",
                  "unclear": "#8a6d00", "flake + substrate": "#243b53",
                  "empty": "#b54708"}[verdict]
        self.verdict_label.config(text=verdict.upper(), foreground=colour)
        self.verdict_detail.config(text=detail)
        stats = self._stats(self.region_mask)
        if self.region_mask is None:
            self.auto_big.config(text="—")
            self.auto_detail.config(text="drag a loop around the flake\non the map to measure it")
        elif stats is None:
            self.auto_big.config(text="—")
            self.auto_detail.config(text="nothing to measure in the region\n(all at/below the ceiling?)")
        else:
            self.auto_big.config(text="%.1f" % stats["pl_mean"])
            hotspot_note = ""
            if "hotspot" in stats["method"]:
                pct = float(self.hotspot_pct.get())
                hotspot_note = "  (excl top %.0f%%)" % pct
            self.auto_detail.config(
                text="median %.1f  std %.1f\nn=%d px  %s%s"
                     % (stats["pl_median"], stats["pl_std"], stats["n_pixels"], stats["method"], hotspot_note))
        self._draw_mask()

    def _draw_mask(self):
        for artist in ("mask_contour", "ceiling_line"):
            obj = getattr(self, artist, None)
            if obj is not None:
                try:
                    obj.remove()
                except (ValueError, AttributeError):
                    pass
                setattr(self, artist, None)
        if self.data is None:
            return
        ceiling = float(self.ceiling.get())
        # Always drawn: the contour is the guide you trace when outlining.
        if np.isfinite(self.data).any():
            mask = (self.data > ceiling).astype(float)
            if 0 < mask.sum() < mask.size:
                self.mask_contour = self.ax_map.contour(
                    self.x, self.y, mask, levels=[.5], colors="lime", linewidths=1.2)
        # Mark the cut on the colorbar, so it is obvious where it falls
        # relative to the data rather than just being a number in a box.
        if self.colorbar is not None:
            lo, hi = self.map_img.get_clim()
            if lo < ceiling < hi:
                self.ceiling_line = self.colorbar.ax.axhline(
                    ceiling, color="lime", linewidth=1.5)
        self.canvas.draw_idle()

    def _thr_typed(self, _event=None):
        try:
            self.ceiling.set(float(self.thr_entry.get()))
        except ValueError:
            self.set_status("Ceiling must be a number")
            return "break"
        self.refresh_stats()
        return "break"   # keep this Return out of the window-level add/next binding

    def _hot_typed(self, _event=None):
        try:
            self.hotspot_pct.set(float(self.hot_entry.get()))
        except ValueError:
            self.set_status("Hotspot % must be a number")
            return "break"
        self.refresh_stats()
        return "break"

    def use_global_ceiling(self):
        self.ceiling.set(self.cfg["substrate_ceiling"])
        self.refresh_stats()
        self.set_status("Back to the global ceiling %g" % self.cfg["substrate_ceiling"])

    def save_global_ceiling(self):
        self.cfg["substrate_ceiling"] = float(self.ceiling.get())
        self._save_config()
        self.set_status("Global substrate ceiling is now %g counts - used for every scan"
                        % self.cfg["substrate_ceiling"])

    def _make_selector(self):
        """Build a fresh freehand lasso selector on the (freshly cleared) map axes.

        The lasso's own line only lives while the mouse is down, so the finished
        outline is redrawn as a persistent Polygon patch in _lasso_drawn.
        """
        if self.selector is not None:
            self.selector.disconnect_events()
        # Blitting: a full redraw of this figure is ~100 ms, which makes a drag
        # crawl. The stale background it can leave behind is cleared by the
        # draw_idle() that refresh_stats() ends with.
        self.selector = LassoSelector(
            self.ax_map, self._lasso_drawn, useblit=True, button=[1],
            props=dict(color="black", linestyle="--", linewidth=1.5))

    def _lasso_drawn(self, verts):
        if self.data is None or len(verts) < 3:
            return
        XX, YY = np.meshgrid(self.x, self.y)
        inside = MplPath(verts).contains_points(np.column_stack([XX.ravel(), YY.ravel()]))
        region = inside.reshape(self.data.shape)
        if not region.any():
            self.set_status("That loop holds no pixels - draw it a little bigger")
            return
        self.region_mask = region
        self._remove_region_patch()
        self.region_patch = Polygon(verts, closed=True, fill=False,
                                    edgecolor="black", linestyle="--", linewidth=1.5)
        self.ax_map.add_patch(self.region_patch)
        self.refresh_stats()

    def _remove_region_patch(self):
        if self.region_patch is not None:
            try:
                self.region_patch.remove()
            except ValueError:
                pass   # already gone with ax.clear()
            self.region_patch = None

    def clear_selection(self):
        self.region_mask = None
        self._remove_region_patch()
        self.refresh_stats()

    # ------------------------------------------------------------- actions

    def add_flake(self):
        group = self.fid_entry.get().strip().lower()
        if not GROUP_RE.match(group):
            if re.fullmatch(r"\d+[a-z]+", group):
                self.set_status("Just the number (%s) - letters are assigned automatically "
                                "by PL, a = dimmest = thinnest" % re.match(r"\d+", group).group())
            else:
                self.set_status("Bad group %r - type the flake/group number, e.g. 5" % group)
            return
        if self.region_mask is None:
            self.set_status("Draw the region first - drag a loop around the flake on the map")
            return
        stats = self._stats(self.region_mask)
        if stats is None:
            self.set_status("Nothing to measure inside that loop - draw it again")
            return
        scan = self.scans[self.index].name
        # A new measurement supersedes a skip of the same scan.
        self.rows = [r for r in self.rows if not (r["scan"] == scan and r["flake_id"] == SKIP)]
        new_row = dict(scan=scan, flake_id=group, time=time.strftime("%Y-%m-%d %H:%M:%S"),
                       **{k: ("%.4f" % v if isinstance(v, float) else v)
                          for k, v in stats.items()})
        self.rows.append(new_row)
        self.persist()
        self.refresh_recorded()
        self.fid_entry.delete(0, "end")
        self.clear_selection()
        # Show the whole group's current lettering, with this measurement in
        # brackets, so a shift of the letters is seen the moment it happens.
        members = self._compute_members().get(group, [])
        mine = next((m for m in members if any(r is new_row for r in m["repeats"])), None)
        parts = []
        for m in members:
            txt = "%s=%.0f" % (m["id"], float(m["row"]["pl_mean"]))
            parts.append("[%s]" % txt if m is mine else txt)
        note = ""
        if mine is not None and len(mine["repeats"]) > 1:
            note = ("  (replaces an earlier measurement of this member)"
                    if mine["row"] is new_row else
                    "  (a newer scan already measured this member - that one counts)")
        self.set_status("Group %s:  %s%s" % (group, "  ".join(parts), note))

    def skip_scan(self):
        scan = self.scans[self.index].name
        had = len(self.rows_for(scan))
        self.rows = [r for r in self.rows if r["scan"] != scan]
        self.rows.append(dict.fromkeys(LOG_FIELDS, ""))
        self.rows[-1].update(scan=scan, flake_id=SKIP, method="skip", verdict=self.verdict,
                             time=time.strftime("%Y-%m-%d %H:%M:%S"))
        self.persist()
        self.set_status("Skipped %s%s" % (scan, " (discarded %d recorded rows)" % had if had else ""))
        if self.index + 1 >= len(self.scans):
            self._finish()
        else:
            self.next_scan(announce=False)

    def undo_last(self):
        scan = self.scans[self.index].name
        for i in range(len(self.rows) - 1, -1, -1):
            if self.rows[i]["scan"] == scan:
                gone = self.rows.pop(i)
                self.persist()
                self.refresh_recorded()
                self.set_status("Removed %s" % (gone["flake_id"]))
                return
        self.set_status("Nothing recorded for this scan yet")

    def clear_scan(self):
        scan = self.scans[self.index].name
        n = len(self.rows_for(scan))
        self.rows = [r for r in self.rows if r["scan"] != scan]
        self.persist()
        self.refresh_recorded()
        self.set_status("Cleared %d row(s) for %s" % (n, scan))

    def refresh_recorded(self):
        self.rec_list.delete(0, "end")
        row_member = {id(r): mem
                      for members in self._compute_members().values()
                      for mem in members for r in mem["repeats"]}
        for r in self.rows_for(self.scans[self.index].name):
            if r["flake_id"] == SKIP:
                self.rec_list.insert("end", "(scan skipped)")
                continue
            mem = row_member.get(id(r))
            fid = mem["id"] if mem else r["flake_id"]
            old = "" if mem is None or mem["row"] is r else "  superseded"
            self.rec_list.insert("end", "%-4s %9.1f  n=%-5s %s%s"
                                 % (fid, float(r["pl_mean"]),
                                    r["n_pixels"], r["method"], old))

    # ---------------------------------------------------------- navigation

    def _on_return(self, _event=None):
        if self.fid_entry.get().strip():
            self.add_flake()
        elif not self.rows_for(self.scans[self.index].name):
            self.skip_scan()   # Enter on an untouched scan = "nothing here", move on
        else:
            self.next_scan()

    def next_scan(self, announce=True):
        """Pure navigation - never marks anything, so peeking ahead is safe."""
        if self.index + 1 >= len(self.scans):
            self._finish()
            return
        self.index += 1
        self.load_scan()
        if announce:
            self.set_status("")

    def prev_scan(self):
        if self.index == 0:
            self.set_status("Already at the first scan")
            return
        self.index -= 1
        self.load_scan()

    def _finish(self):
        done = {r["scan"] for r in self.rows}
        remaining = [s.name for s in self.scans if s.name not in done]
        labeled = len({r["scan"] for r in self.rows if r["flake_id"] != SKIP})
        skipped = len({r["scan"] for r in self.rows if r["flake_id"] == SKIP})
        msg = ("Labeled %d scan(s), skipped %d.\n\nSummary: %s\nMeasurements: %s"
               % (labeled, skipped, self.summary_path, self.log_path))
        if remaining:
            msg += "\n\nStill unlabeled (use Back to reach them):\n" + "\n".join(remaining)
        messagebox.showinfo("End of scans", msg)

    def set_status(self, text):
        self.status.set(text)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--npz-dir", default="data/New/NPZs", type=Path)
    ap.add_argument("--png-dir", default="data/New/PNG", type=Path)
    ap.add_argument("--out-dir", default="data", type=Path,
                    help="where the measurement log, summary and config go")
    ap.add_argument("--restart", action="store_true",
                    help="back up the measurement log and start labeling from scratch")
    args = ap.parse_args()

    candidates = sorted(args.npz_dir.glob("*XY_scan*.npz")) or sorted(args.npz_dir.glob("*.npz"))
    # Sort chronologically by extracting timestamp from filename: GUI_YYYY-MM-DD_HH-MM-SS_...
    try:
        scans = sorted(candidates, key=lambda p: p.name[4:23])
    except (IndexError, ValueError):
        scans = candidates
    if not scans:
        raise SystemExit("No .npz scans found in %s" % args.npz_dir)
    log_path = args.out_dir / "flake_pl_measurements.csv"
    if args.restart and log_path.exists():
        backup = log_path.with_suffix(".%s.bak" % time.strftime("%Y%m%d-%H%M%S"))
        log_path.rename(backup)
        print("Previous log moved to", backup)

    FlakeLabeler(scans, args.png_dir, args.out_dir).mainloop()


if __name__ == "__main__":
    main()
