# PL Map Visualizer

Python 3.9 GUI for viewing and processing photoluminescence maps.

```powershell
python -m pip install -r requirements.txt
python pl_visualizer.py
```

Data formats:

- `.npy`: a 2D NumPy array, indexed as `[Y, X]`.
- `.npz`: PL-map archives with `PL_map`, `x_grid_mcl`, and `y_grid_mcl` are supported directly. The coordinate axes are used for the plot labels and the archive's `(X, Y)` map layout is automatically converted to the GUI's `[Y, X]` layout. Other archives are searched for a 2D map array.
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
