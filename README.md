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

Use “Draw region / average” and drag on the map for statistics. Use “Draw point / X-Y cuts” and click for the two line cuts. Optical images can be overlaid and adjusted with scale, rotation, and X/Y translation controls. The overlay coordinate system is centered on the map; translation values are in map-coordinate units.
