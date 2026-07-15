# PL Map Visualizer

Python 3.9 GUI for viewing and processing photoluminescence maps.

```powershell
python -m pip install -r requirements.txt
python pl_visualizer.py
```

## Flake labeling workflow

One command walks every XY scan in `data/New/NPZs`, works out what each field of
view holds, computes the flake's average PL, shows the matching `_PL.png` beside
the live map, and asks for the flake ID:

```powershell
python flake_labeler.py             # resumes where you left off
python flake_labeler.py --restart   # back up the log and start over
```

- Type just the **group number** (e.g. `5`) and press **Enter** to record the
  average; press **Enter** on an empty box to move on (an untouched scan is
  marked skipped, so bare scans cost one keystroke). **Back / Next** only
  navigate.
- Several flakes or thicknesses in one scan: drag a rectangle around each
  region, type the same group number, repeat.
- Outputs in `data/`: `flake_pl_measurements.csv` (one row per labeled region)
  and `flake_pl_summary.csv` (`Flake id, Thickness (nm), PL, Source scan,
  Repeats, Spread`). Thickness values you type into the summary survive
  regeneration. Both files are rewritten after every action, so quitting at any
  point is safe.

### Letters are assigned automatically by PL

You never type `a`/`b`/`c`. Every measurement labeled with the same number is a
member of that group, and the summary letters them dimmest-first — `5a` is the
lowest-PL (thinnest) member, `5b` the next, and so on. A group with a single
member stays a bare number (`7`), matching the sample sheet's convention. The
status bar shows the group's full lettering after every add (e.g.
`Group 5:  5a=812  [5b=1210]`), so a shift of the letters is visible the moment
it happens.

Because letters can shift when a new member changes a group's PL ordering,
thickness values in the summary are keyed to the **measurement** (source scan +
PL), not to the letter — they follow the flake, not the label.

### Substrate vs flake is decided on absolute PL

PL counts carry from run to run, so a fixed **substrate ceiling** (default 150
counts, on the sample this was built against) means the same thing in every
scan: pixels at or below it are substrate and are left out of the average. A
per-scan split like Otsu cannot do this — it has to invent a boundary even on a
field that is uniformly bare substrate, and on a scan that is mostly flake it
picks off only the brightest core.

Each scan is labeled with what it holds:

| Verdict | Meaning |
| --- | --- |
| `substrate only` | Nothing above the ceiling — bare, skip it. |
| `flake + substrate` | The normal case; substrate pixels are excluded. |
| `flake only` | Every pixel above the ceiling — no substrate in view, so the whole field is averaged. |
| `unclear` | A flat field straddling the ceiling — judge it by eye. |

The ceiling is editable per scan (a session run at a different power may need
one), and **Save as global** makes it the default for every scan. The value used
is recorded on each measurement row.

The map is drawn on one **absolute colour scale** shared by every scan, so the
same PL is the same colour throughout and a bare scan looks bare. The reference
PNG next to it is on per-scan colours, which is what makes a bare field look
like it has structure — untick *Absolute colour scale* to compare like for like.
The green line on the colorbar marks the ceiling.

### Repeats and reruns are not averaged

Rescanning adds no new information, so re-measurements of the same member
collapse and the **newest one counts**. Two measurements of a group are treated
as the same member when they are the same scan re-measured whole-field (a
ceiling tweak), or when they come from scans covering the same region —
identical files, or a rerun found by spatial correlation. Rerun scans are
flagged in a banner with whatever the twin was labeled. The superseded rows stay
in the log, and the summary reports `Source scan`, `Repeats` and `Spread` (the
max−min across repeats) so a real disagreement between scans is visible instead
of being buried in a mean. Distinct regions — separate rectangles, or different
non-twin scans — are distinct members and get their own letters.

The labeler is independent of `pl_visualizer.py`, which still opens individual
scans (including the new `GUI_*_XY_scan_.npz` format) on its own.

Data formats:

- `.npy`: a 2D NumPy array, indexed as `[Y, X]`.
- `.npz`: PL-map archives with `PL_map`, `x_grid_mcl`, and `y_grid_mcl` are supported directly. The coordinate axes are used for the plot labels and the archive's `(X, Y)` map layout is automatically converted to the GUI's `[Y, X]` layout. GUI XY scans (`PL_data` with `X_plot`/`Y_plot` meshgrids) are also read with their real stage coordinates. Other archives are searched for a 2D map array.
- `.csv`, `.tsv`, `.txt`, `.dat`: a 2D numeric matrix. A three-column table is also accepted as `X, Y, value` and is reshaped onto its unique X/Y grid.

Every control has a hover tooltip, and the **?  Help** button (or **F1**) opens the full
built-in guide to everything below.

Map tools:

- **Draw region / average**: drag a rectangle on the map for the average, standard deviation, pixel count, min/max and sum.
- **Draw point / X-Y cuts**: click the map to mark a point and plot the line cuts through it along X and Y on separate axes.

Optical overlay:

An optical image is fitted onto the map extent as soon as it is loaded, so it starts roughly aligned instead of off-screen. **Scale**, **Rotate**, **Move X/Y** and **Opacity** then adjust it, **Show** toggles it, and **Reset** returns it to the fitted position. Translation is in map-coordinate units and is measured from the map centre, so the sliders track the map's own span. Load the PL map before the optical image.

Color scale:

Pick a colormap, set the **min**/**max** limits by hand (press Enter to apply), or use **Auto 2-98%** to clip outliers and **Full range** to restore. **Log scale** switches to a logarithmic norm and falls back to linear if the map holds no positive values.

Processing (always applied to the originally loaded map, never chained):

- **BG … Subtract**: subtract a constant background.
- **Subtract min**: shift the map minimum to zero.
- **Normalize / max**: divide by the largest absolute value.
- **Reset processing**: restore the data as loaded.

Export:

- **Save figure**: the whole figure as PNG or PDF.
- **Export X/Y cuts**: writes `<name>_xcut.csv` and `<name>_ycut.csv` (`X,PL` and `Y,PL`).
- **Export map grid**: the displayed map as CSV, with the X axis as the first row and the Y axis as the first column.
