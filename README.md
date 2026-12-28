# CSAT Supplemental Decision-Support Toolbox (ArcGIS Pro `.pyt`)

## Purpose
This toolbox provides a strict **one-way**, read-only graphical interface in **ArcGIS Pro 3.x** for consuming standard **Corps Shoaling Analysis Tool (CSAT v2.6.4)** GeoTIFF outputs (`Last Surveys` and `Shoaling Rates`). It never modifies CSAT `.nc` files or configuration tables.

Both toolbox files in this folder contain the exact same updated code:
- `CSAT_DecisionSupport_Toolbox_Fork.pyt` (Forked copy)
- `CSAT_DecisionSupport_Toolbox.pyt` (Primary copy)

---

## How to Open and Run in ArcGIS Pro (First Action)
1. Open your project in **ArcGIS Pro**.
2. In the **Catalog** pane, expand **Toolboxes** (or **Folders** -> `C:\Users\l3et9bjg\Downloads\ShoalingAnalysis_v3`).
3. If the toolbox is already added to your project, **right-click `CSAT_DecisionSupport_Toolbox_Fork.pyt` (or `CSAT_DecisionSupport_Toolbox.pyt`) and click `Refresh`** so ArcGIS Pro reloads the updated script.
4. Expand the toolbox to run any of the three tools:
   - **1 - Update Current Surface from New .XYZ Survey (Optional)**
   - **2 - Project Future Bathymetry (What-If Dredge Date)**
   - **3 - Custom Polygon Volume & Decision Summary**
5. Hover over any **`(i)`** icon next to a parameter in ArcGIS Pro to view detailed explanations and recommended defaults.

---

## Key Fixes Included in This Version
1. **File Geodatabase (`.gdb`) & Folder (`.tif`) Output Support (`ERROR 010240` Fix):**
   - When ArcGIS Pro auto-fills an output path inside a File Geodatabase (for example, `...\ShoalingAnalysis.gdb\SF_28_SBC_2026_IngestNewXYZS`), the tool automatically strips any `.tif` suffix so Esri's File Geodatabase raster driver (`FGDBR`) saves cleanly without `ERROR 010240`.
   - Whenever an output is saved into a `.gdb`, the tool **also** exports a standalone `.tif` GeoTIFF copy into the parent folder alongside the `.gdb`.
2. **Singlebeam Cross-Section TIN Edge Length & Auto-Recovery (`ERROR 001100` Fix):**
   - USACE singlebeam cross-section surveys (such as `SF_28_SBC_20260912_AD_R3D_R3E.xyz`) have 100-ft spacing between transects. The default **TIN Max Triangle Edge Length** is now `250.0 ft` (per CSAT User Guide Section 5.3) so triangles bridging adjacent transects are preserved.
   - If a small edge length (such as `20 ft`) is entered that would erase all triangles, the tool automatically recovers and rebuilds the TIN without crashing.
   - Raster statistics (`CalculateStatistics` + NumPy fallback) are computed automatically before reading elevation ranges.
3. **Tool 3 Custom Polygon Volume & Extent Alignment (`ERROR 010568` Fix):**
   - **Root Cause:** ArcGIS Pro throws `ERROR 010568 (Invalid extent. Please check for zero length or width, or failure to project extent...)` when `ZonalStatisticsAsTable` is called on polygons that do not spatially overlap the selected bathymetry raster (for example, evaluating polygon `Reach_Test` located in Reach 2 while pointing to `SF_28_SBC_1.tif`), or when coordinate systems fail to reproject on the fly.
   - **Smart Shoaling Rate Auto-Pairing:** If a raster from the `Shoaling Rates` directory is inadvertently passed as the bathymetry surface (Parameter 0), the tool automatically detects this, auto-pairs the corresponding bathymetry raster from `Last Surveys`, and assigns the rate raster to Parameter 5 so rates are included in the summary without unit corruption.
   - **Automatic Reach Matching:** Tool 3 verifies spatial overlap prior to running statistics. If the polygons and selected raster do not overlap, it scans sibling `.tif` reach rasters, reports the discrepancy, and automatically switches to the matching reach raster (e.g. `SF_28_SBC_2.tif`), or provides actionable error guidance with coordinates.
   - **Polygon Coordinate Alignment:** Polygons in a differing coordinate system are automatically projected into memory to match the raster's native coordinate system before running zonal statistics.
4. **Automatic Reach Overlap Check in Tool 1:**
   - If the input `.XYZ` survey does not overlap the selected `CSAT Reference Raster` (for example, selecting `SF_30_SBC_1.tif` for a survey located in `SF_28_SBC_2.tif`), Tool 1 warns you and lists the exact matching `.tif` reach file(s) found in that folder.

---

## What to Edit (If Needed)
- All three tools live in `CSAT_DecisionSupport_Toolbox_Fork.pyt` (and `CSAT_DecisionSupport_Toolbox.pyt`).
- Default parameter values (such as default `max_edge = 250.0` ft in Tool 1, default `180` days and `10.0 ft/yr` rate cap in Tool 2, or default `-37.0 ft` required depth and `2.0 ft` overdepth in Tool 3) can be adjusted inside each tool class's `getParameterInfo()` method.

---

## Recovery Step (If ArcGIS Pro Shows Old Behavior or Locks a File)
- Right-click `CSAT_DecisionSupport_Toolbox_Fork.pyt` in the ArcGIS Pro **Catalog** pane and click **Refresh**.
- If ArcGIS Pro locks an existing output raster that is currently displayed in an open Map view, either remove that layer from the **Contents** pane or change the last character of the **Output Raster** name (e.g., append `_v2`).
