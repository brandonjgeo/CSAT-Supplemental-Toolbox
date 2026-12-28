# CSAT Supplemental Decision-Support Toolbox

An ArcGIS Pro Python toolbox (`.pyt`) that lets O&M and navigation staff work with the GeoTIFF outputs of the USACE **Corps Shoaling Analysis Tool (CSAT)** without writing code. It adds three point-and-click tools for questions that CSAT's standard products don't answer directly:

1. **What does the channel look like now?** Grid a brand-new `.xyz` survey onto the CSAT reach grid.
2. **What will it look like on a given date?** Project bathymetry forward to a "what-if" dredge or decision date using CSAT shoaling rates.
3. **How much material is in this box?** Compute required and overdepth dredge volumes inside any polygons you draw (sub-reaches, berths, hotspots, contract boxes) and save a CSV summary.

The toolbox is **read-only toward CSAT**. It only reads CSAT GeoTIFFs and never modifies CSAT NetCDF (`.nc`) files or configuration tables. Everything it writes is a new raster or CSV at a path you choose.

> This is an independent companion to CSAT. It is not developed, distributed, or endorsed by ERDC or USACE.

---

## Contents

- [Background: what CSAT is](#background-what-csat-is)
- [Where this toolbox fits](#where-this-toolbox-fits)
- [Requirements](#requirements)
- [Installation](#installation)
- [The tools](#the-tools)
  - [Tool 1: Update Current Surface from New .XYZ Survey](#tool-1-update-current-surface-from-new-xyz-survey-optional)
  - [Tool 2: Project Future Bathymetry](#tool-2-project-future-bathymetry-what-if-dredge-date)
  - [Tool 3: Custom Polygon Volume & Decision Summary](#tool-3-custom-polygon-volume--decision-summary)
- [Typical workflow](#typical-workflow)
- [Conventions and assumptions](#conventions-and-assumptions)
- [Built-in safeguards](#built-in-safeguards)
- [Troubleshooting](#troubleshooting)
- [Customizing defaults](#customizing-defaults)
- [Limitations](#limitations)
- [Repository contents](#repository-contents)
- [References](#references)
- [License](#license)

---

## Background: what CSAT is

The **Corps Shoaling Analysis Tool (CSAT)** is a suite of Python routines developed by the U.S. Army Engineer Research and Development Center (ERDC) Coastal and Hydraulics Laboratory (CHL), through the Coastal Inlets Research Program (CIRP), for evaluating shoaling rates in USACE-maintained navigation channels. Locally, its outputs show historical shoaling trends and shoaling hotspots. At the enterprise level, its forecasts support O&M planning over a 5-year horizon.

According to the **CSAT User Guide (ERDC/CHL SR-25-1, April 2025)**, CSAT:

- takes hydrographic surveys from **eHydro** and channel boundaries from the **National Channel Framework (NCF)** (Section 5.1);
- resamples each survey's TIN onto a regular **10 ft × 10 ft grid** using ArcGIS Pro TIN tools, with the maximum triangle edge length set from an NCF parameter, and appends the grid to a **NetCDF** file per reach (Section 5.2.1);
- clips the bathymetry to the NCF polygons, so channel side slopes outside the channel toe are not included (Section 5.2.2);
- identifies after-dredge surveys, pairs surveys that don't span a dredging event, and computes a **representative shoaling rate for every grid cell** by simple, weighted, endpoint, or spatially filtered averaging (Sections 5.4–5.7). Rates are automatically bounded to between **−15 and +30 ft/yr** (Section 5.7.5);
- forward-fills gaps in the last survey with the most recent earlier measurement (Section 5.8.1), then forecasts each cell with **Equation 18** (Section 5.8.2):

  ```
  z(t_final + Δt) = min[ z(t_final) + R̄ · Δt · (0.27 ft/cy), 0 ]
  ```

  where CSAT's internal rate R̄ is in cubic yards per year per 10 ft cell and 0.27 ft/cy converts it to feet of elevation change;
- writes tables of shoaling rates, survey-to-survey volume changes, and forecast dredging volumes, including volumes above the authorized depth (`VA_p0`) and above authorized depth plus overdepth (for example `VA_p2` for 2 ft) (Section 4);
- optionally writes two folders of GeoTIFFs per run, which is what this toolbox reads (Sections 4.9 and 4.10):
  - `…/output/<District>/<YYYYMMDD>__to__<YYYYMMDD>/Last Surveys/<Reach>.tif`: the forward-filled last survey for each reach.
  - `…/output/<District>/<YYYYMMDD>__to__<YYYYMMDD>/Shoaling Rates/<Reach>.tif`: the representative shoaling rate for each reach, already converted to **feet per year**.

These GeoTIFFs are only produced when `RASTER=1` in CSAT's `Run_CSAT.bat`.

## Where this toolbox fits

CSAT answers "how fast is each reach shoaling, and how much will we need to dredge at each depth over the next few years?" for the reaches it is set up for. This toolbox starts from CSAT's GeoTIFF outputs and adds three things that come up in day-to-day O&M decisions:

| Need | CSAT alone | With this toolbox |
|---|---|---|
| Use a survey that came in after the last CSAT run | Re-run CSAT once the survey is in eHydro and the NetCDF inputs | **Tool 1** grids the new `.xyz` file onto the same CSAT grid right away |
| Forecast to a specific contract date | Forecast volume tables at fixed time steps | **Tool 2** projects to any number of days or any calendar date |
| Volumes for an area that isn't a CSAT reach | Reach-level tables | **Tool 3** summarizes any polygons you supply |

```
            CSAT (ERDC)                          This toolbox (ArcGIS Pro)
 eHydro surveys + NCF reaches
              │
              ▼
   NetCDF survey files ──► CSAT run ──► Last Surveys\<Reach>.tif ─────┐
                                    └─► Shoaling Rates\<Reach>.tif ──┐ │
                                                                     │ │
   New .xyz survey (not yet in CSAT) ──► Tool 1 ──► current surface ─┼─┤
                                                                     ▼ ▼
                                                     Tool 2: projected bathymetry
                                                                     │
                                         your polygons ──────────────┤
                                                                     ▼
                                              Tool 3: volumes + CSV summary
```

The toolbox was written against **CSAT v2.6.4** outputs. ERDC's CSAT page lists newer 2.7.x releases, which have not been tested with this toolbox.

---

## Requirements

| Item | Needed for |
|---|---|
| **ArcGIS Pro 3.x** (the toolbox imports `arcpy` and `arcpy.sa`) | All tools |
| **Spatial Analyst** extension | Tools 1, 2 and 3 |
| **3D Analyst** extension | Tool 1 (TIN creation and TIN to raster) |
| CSAT GeoTIFF outputs for your reach: `Last Surveys\<Reach>.tif` and `Shoaling Rates\<Reach>.tif` | Tools 1–3 |
| A polygon feature class or shapefile | Tool 3 |

No extra Python packages are needed beyond what ships with ArcGIS Pro (`arcpy`, plus `numpy` for one fallback statistic). Each tool checks for the extensions it needs when it runs and stops with a message pointing to **Project > Licensing** if one isn't available.

## Installation

1. Download or clone this repository, or copy `CSAT_DecisionSupport_Toolbox.pyt` to a folder you can reach from ArcGIS Pro.
2. Open your project in **ArcGIS Pro**.
3. In the **Catalog** pane, right-click **Toolboxes**, choose **Add Toolbox**, and pick `CSAT_DecisionSupport_Toolbox.pyt`.
4. Expand the toolbox. You should see three tools:
   - **1 - Update Current Surface from New .XYZ Survey (Optional)**
   - **2 - Project Future Bathymetry (What-If Dredge Date)**
   - **3 - Custom Polygon Volume & Decision Summary**
5. Hover over the **(i)** icon next to any parameter to read what it means and what value to use.

When the toolbox loads, it writes or refreshes a `.pyt.xml` help file for each tool next to the `.pyt`. Those files hold the **(i)** text, so keep the toolbox in a folder you can write to.

If you replace the `.pyt` with a newer copy, right-click it in the Catalog pane and choose **Refresh** so ArcGIS Pro picks up the change.

---

## The tools

All three tools run in the foreground and write progress, warnings, and results to the geoprocessing **Messages** pane.

### Tool 1: Update Current Surface from New .XYZ Survey (Optional)

Turns one or more raw `.xyz` survey files that aren't in CSAT yet into a GeoTIFF that lines up cell for cell with the CSAT grid for that reach.

**What it does**

1. Reads the coordinate system, cell size and cell alignment from a CSAT reference raster you pick.
2. Loads the `.xyz` points in that coordinate system. Several files are merged into one surface.
3. Checks that the survey falls inside the reference raster. If it doesn't, it warns you and lists the other `.tif` files in the same folder that do overlap the survey.
4. Builds a TIN, removes triangles longer than the maximum edge length you set, and converts the TIN to a raster snapped to the CSAT grid (linear interpolation), similar to how CSAT grids eHydro surveys.
5. Converts positive depths to CSAT's negative elevations when needed.
6. Optionally fills cells that the new survey didn't cover with values from the CSAT Last Survey raster.

**Parameters**

| Parameter | Default | Notes |
|---|---|---|
| Input New .XYZ Survey File(s) | — | One or more `.xyz`, `.txt` or `.csv` files of X Y Z values (space, tab or comma delimited). Multiple files from one survey event are combined. |
| CSAT Reference Raster | — | Any CSAT `.tif` for the same reach (`Last Surveys` or `Shoaling Rates`). Sets projection, cell size and snapping. |
| Input .XYZ Z-Value Convention | Auto-detect | **Auto-detect** flips the sign if the gridded surface's mean Z is positive. You can force **Positive Depths** or **Negative Elevations**. |
| TIN Max Triangle Edge Length (ft) | 250 | About 200–300 ft for singlebeam cross-section surveys (100–200 ft line spacing), 20–50 ft for dense multibeam, or 0 to skip trimming. |
| Fill Unsurveyed Gaps Using CSAT Last Survey Raster? | Off | Turn on if the new survey only covers part of the reach. |
| CSAT Last Survey Raster | — | Required only when gap filling is on. |
| Output CSAT-Aligned Current Surface | — | A `.tif` path or a raster in a file geodatabase. |

**Output:** a float raster of bed elevation in feet (negative down) on the CSAT grid. Use it as the starting surface in Tool 2, or in Tool 3 for volumes under current conditions.

### Tool 2: Project Future Bathymetry (What-If Dredge Date)

Projects a bathymetry surface forward in time with the same form as CSAT's Equation 18. Because CSAT's `Shoaling Rates` GeoTIFFs are already in ft/yr, no cubic-yard conversion is needed:

```
Projected_Z = min( Current_Z + Rate_ft_per_yr × (Days / 365), 0 )
```

Positive rates mean shoaling (the bed rises) and negative rates mean scour. The `min(…, 0)` keeps the projected bed from rising above 0 ft.

**Parameters**

| Parameter | Default | Notes |
|---|---|---|
| Current Bathymetry Raster | — | CSAT `Last Surveys\<Reach>.tif` or a Tool 1 output. If its mean is positive, it is treated as depths and flipped to negative elevations, with a warning. |
| CSAT Shoaling Rate Raster | — | CSAT `Shoaling Rates\<Reach>.tif`, in ft/yr. |
| Specify Forecast Horizon By | Number of Days | Or **Calendar Dates**, which computes the days between the two dates below. |
| Days to Project Forward | 180 | Used in "Number of Days" mode. Must be positive. |
| Current Survey Date / Target Decision or Dredge Date | — | Used in "Calendar Dates" mode. The target must be after the survey date. |
| Cap Extreme Pixel Shoaling Rates at 10.0 ft/yr | On | Limits any cell's rate to 10 ft/yr so single spikes don't create unrealistic mounds. This is stricter than CSAT's documented +30 ft/yr bound; see [Limitations](#limitations). |
| Allow Negative Shoaling (Scour) Pixels | On | Turn off for a conservative projection in which scouring cells stay flat instead of deepening. |
| Output Projected Bathymetry Raster | — | A `.tif` path or a raster in a file geodatabase. |

**Output:** a projected bed-elevation raster (ft, negative down) on the grid of the current surface. Use it in Tool 3.

### Tool 3: Custom Polygon Volume & Decision Summary

Computes dredge volumes and summary statistics inside each polygon you supply, prints a table to the Messages pane, and saves a CSV you can open in Excel. The required and overdepth volumes are the polygon-level equivalent of CSAT's `VA_p0` and `VA_p2`-style columns.

**How volumes are computed**

For each cell inside a polygon:

- **Required volume** adds up `(Z − RequiredElev)` wherever the bed is shallower than the required elevation.
- **Total volume with overdepth** does the same against `RequiredElev − Overdepth`.
- Each sum is multiplied by the cell area and divided by 27 to give cubic yards.
- **Shoaled area** is the number of cells shallower than the required elevation times the cell area.

**Parameters**

| Parameter | Default | Notes |
|---|---|---|
| Input Bathymetry Raster | — | Tool 2 output, Tool 1 output, or CSAT `Last Surveys\<Reach>.tif`. |
| Custom Polygons / Sub-Reaches / Dredge Boxes | — | Polygon feature class or shapefile. Polygons in another coordinate system are projected on the fly. |
| Polygon Name / ID Field | — | A field that identifies each polygon. Polygons that share a value are summarized together. |
| Required / Authorized Maintain Depth (ft) | -37.0 | Enter `37` or `-37`. It is always treated as a negative elevation. |
| Paid Overdepth / Advance Maintenance Allowance (ft) | 2.0 | Must be 0 or more. With -37 and 2, the overdepth plane is -39 ft. |
| CSAT Shoaling Rate Raster (Optional) | — | Adds mean and maximum rate per polygon. If left blank, the tool looks for a raster with the same file name in a sibling `Shoaling Rates` folder. |
| Output Decision Summary Table (.csv) | — | If the path points inside a `.gdb`, the CSV is written to the folder that holds the `.gdb`. |

**CSV columns**

| Column | Meaning |
|---|---|
| `Polygon` | Value of the ID field |
| `Req_Elev_ft`, `OD_Elev_ft` | Required and overdepth cut elevations used (ft, negative) |
| `Req_Vol_CY` | Volume above the required elevation (cubic yards) |
| `Total_OD_Vol_CY` | Volume above the overdepth elevation (cubic yards) |
| `Shoaled_Area_sqft` | Area shallower than the required elevation |
| `Total_Area_sqft` | Area of valid raster cells inside the polygon |
| `Min_Elev_ft` | Deepest elevation in the polygon |
| `Mean_Elev_ft` | Mean elevation |
| `Shallowest_Elev_ft` | Shallowest (highest) elevation |
| `Mean_Rate_ftPerYr`, `Max_Rate_ftPerYr` | Shoaling rate statistics, or `N/A` if no rate raster was used |

---

## Typical workflow

**Example:** a contract is planned about six months out, and a new singlebeam survey of reach 2 came in after the last CSAT run.

1. **Tool 1.** Input the new survey file (for example `SF_28_SBC_20260912_AD_R3D_R3E.xyz`), pick `Last Surveys\SF_28_SBC_2.tif` as the reference raster, keep the 250 ft edge length, and turn on gap filling with the same Last Survey raster. Output: `Current_Bathy_20260912.tif`.
2. **Tool 2.** Use `Current_Bathy_20260912.tif` as the current surface and `Shoaling Rates\SF_28_SBC_2.tif` as the rate raster. Choose **Calendar Dates**, enter the survey date and the planned dredge start, and keep the rate cap on. Output: `Projected_Bathy.tif`.
3. **Tool 3.** Use `Projected_Bathy.tif` with your contract-box polygons, required depth `-37`, overdepth `2`, and the reach's shoaling-rate raster. Output: `Decision_Summary.csv`.

If you don't have a new survey, skip Tool 1 and start Tool 2 from CSAT's `Last Surveys\<Reach>.tif`. For volumes under current conditions, run Tool 3 directly on the Last Survey raster or the Tool 1 output.

---

## Conventions and assumptions

- **Units:** feet for elevations and depths, ft/yr for shoaling rates, square feet for areas, cubic yards for volumes. The toolbox doesn't convert units, so every input must already be in feet.
- **Vertical sign:** CSAT's GeoTIFFs store the channel bottom as negative elevations (for example -37.0 ft). Tool 1 can flip positive depths, and Tools 2 and 3 flip a surface whose mean is positive.
- **Vertical datum:** the toolbox doesn't change datums. Results are in whatever datum the CSAT rasters and surveys use (typically MLLW for coastal channels). Make sure a new `.xyz` file uses the same datum as the CSAT rasters.
- **NoData:** values at or below -9000 or at or above 9000 (CSAT-style ±9999 placeholders) are treated as NoData.
- **Grid:** Tool 1 snaps to the CSAT reference raster. Tools 2 and 3 use the cell size and alignment of their input bathymetry raster.
- **Folder layout:** the automatic pairing in Tool 3 expects CSAT's output layout, with `Last Surveys` and `Shoaling Rates` folders side by side and matching file names, for example `…\Last Surveys\SF_28_SBC_2.tif` and `…\Shoaling Rates\SF_28_SBC_2.tif`.

## Built-in safeguards

These behaviors were added to avoid common ArcGIS Pro errors:

- **File geodatabase or folder outputs (avoids `ERROR 010240`).** If ArcGIS Pro suggests an output inside a `.gdb`, any `.tif` extension is removed so the raster saves cleanly, and a standalone `.tif` copy is also written to the folder that holds the `.gdb`. Outputs to a plain folder always get a `.tif` extension.
- **TIN edge length recovery (avoids `ERROR 001100`).** If the max edge length is too short for the survey's line spacing and the raster comes out empty, Tool 1 warns you and rebuilds the TIN without edge trimming.
- **Raster statistics.** Statistics are calculated before reading elevation ranges, with a NumPy fallback if that fails.
- **Reach mismatch checks.** Tool 1 warns when the survey doesn't overlap the reference raster and lists the `.tif` files that do. Tool 3 checks overlap before computing statistics (avoids `ERROR 010568`). If the polygons don't overlap the chosen raster, it searches the same folder and the sibling `Last Surveys` folder, switches to the first raster that overlaps (and to the matching shoaling-rate raster), and reports what it did. If nothing overlaps, it stops and prints the extents of both datasets.
- **Rate raster picked as bathymetry.** If Tool 3's bathymetry input is a file in a `Shoaling Rates` folder, the tool uses the matching `Last Surveys` raster as bathymetry and the rate raster for the rate columns.
- **Coordinate systems.** Tool 3 projects polygons in memory to match the raster before computing statistics.

## Troubleshooting

- **The tool still behaves like an older version.** Right-click `CSAT_DecisionSupport_Toolbox.pyt` in the Catalog pane and choose **Refresh**.
- **The output raster is locked or won't save.** It is probably shown in an open map. Remove that layer from the Contents pane, or change the output name (for example add `_v2`).
- **"3D Analyst / Spatial Analyst license is required."** Turn on the extension under **Project > Licensing**, or ask your license administrator.
- **Tool 1 says the survey doesn't overlap the reference raster.** Pick the reach `.tif` that the warning lists, and check that the `.xyz` file uses the same horizontal coordinate system as the CSAT rasters.
- **Tool 3 volumes are all 0.** Check the required depth, and make sure the bathymetry is in feet with negative elevations.
- **There are no `Last Surveys` or `Shoaling Rates` folders in the CSAT output.** Set `RASTER=1` in `Run_CSAT.bat` and re-run CSAT (User Guide Section 4.9).

## Customizing defaults

All three tools live in `CSAT_DecisionSupport_Toolbox.pyt`. Defaults are set in each tool class's `getParameterInfo()` method:

| Tool | Class | Defaults you might change |
|---|---|---|
| 1 | `IngestNewXYZSurvey` | `max_edge` = 250.0 ft |
| 2 | `ProjectCSATBathymetry` | `days` = 180, `cap_rate` = on (the 10.0 ft/yr value itself is in `execute()`), `allow_scour` = on |
| 3 | `CustomVolumeAndSummary` | `req_depth` = -37.0 ft, `overdepth` = 2.0 ft |

After editing, refresh the toolbox in ArcGIS Pro.

---

## Limitations

- **Not a replacement for CSAT.** Tool 2 applies CSAT's shoaling rates to a single surface. It doesn't recompute rates, identify after-dredge surveys, or reproduce CSAT's forecast volume tables. Use CSAT's own products for official forecasts.
- **Rates come from history.** Like CSAT, projections assume each cell keeps shoaling at its average historical rate. The User Guide notes that this linear forecast doesn't capture seasonal swings and that forecasts at 6-month intervals can be poor in strongly seasonal channels, where annual forecasts are more reliable (Section 5.8.2). Storms, floods, and changes in dredging or channel geometry aren't accounted for.
- **The 10 ft/yr cap is the toolbox's own choice.** The parameter's help text says it matches CSAT v2.6.4, but the User Guide documents hard-coded bounds of +30 ft/yr and −15 ft/yr (Section 5.7.5) and no 10 ft/yr cap. Turn the option off if you want rates exactly as CSAT published them.
- **Help-text section reference.** The Tool 1 help cites "CSAT User Guide Section 5.3" for the edge length. In the User Guide, TIN gridding and its edge-length limit are in Section 5.2.1, and Section 5.3 covers interpolation errors. The guide doesn't give a 250 ft value; that default is this toolbox's suggestion for singlebeam surveys.
- **NCF clipping.** CSAT clips its rasters to NCF channel polygons. A new survey gridded by Tool 1 is not clipped, and side slopes outside the channel toe have no CSAT rate unless you fill gaps.
- **Sign detection uses the mean.** A surface whose mean is above 0 is treated as depths, so a surface that is legitimately above 0 on average would be flipped by mistake.
- **Overlap checks use bounding boxes.** Rectangular extents are compared, not actual footprints, and Tool 3's automatic switching picks the first overlapping raster it finds.
- **Same coordinate system expected for `.xyz` files.** Tool 1 reads survey coordinates in the reference raster's coordinate system and does not reproject them.
- **Days are converted with 365-day years** (`Days / 365`).
- **Tested with CSAT v2.6.4 outputs only.**

## Repository contents

| File | What it is |
|---|---|
| `CSAT_DecisionSupport_Toolbox.pyt` | The Python toolbox with all three tools |
| `CSAT_DecisionSupport_Toolbox.<Tool>.pyt.xml` | Tool help (the **(i)** text). Regenerated automatically when the toolbox loads. |
| `CSAT_DecisionSupport_Toolbox.pyt.xml` | Toolbox-level metadata written by ArcGIS Pro |
| `CSAT_DecisionSupport_Toolbox_Fork.*.pyt.xml` | Help files left over from an earlier copy of the toolbox named `CSAT_DecisionSupport_Toolbox_Fork`. Not used by the current `.pyt`. |
| `LICENSE` | MIT License |

---

## References

- Bain, R., M. Hartman, A. D. Godfrey, C. Sylvester, and K. Smith. 2025. *Corps Shoaling Analysis Tool (CSAT) User Guide.* ERDC/CHL SR-25-1. Vicksburg, MS: U.S. Army Engineer Research and Development Center. <https://dx.doi.org/10.21079/11681/49716>
- Dunkin, L. M., L. A. Coe, and J. J. Ratcliff. 2018. *Corps Shoaling Analysis Tool: Predicting Channel Shoaling.* ERDC/CHL TR-18-16. Vicksburg, MS: U.S. Army Engineer Research and Development Center. <https://apps.dtic.mil/sti/pdfs/AD1081215.pdf>
- Bain, R. L., K. A. McPherran, M. A. Hartman, A. D. Godfrey, and K. N. Mitchell. 2024. "Improving the Accuracy of Navigation Channel Maintenance Forecasts Using Dredge Location Data." *Proceedings of the Western Dredging Association Dredging Summit & Expo '24*, Tampa, FL. <https://cirp.usace.army.mil/products/files/CSAT/BainEtAl_WEDA_conference_paper_2024.pdf>
- CIRP, CSAT product page (downloads, district input files, contacts): <https://cirp.usace.army.mil/products/csat.php>
- CIRPwiki, Corps Shoaling Analysis Tool (CSAT): <https://cirpwiki.info/wiki/CSAT>

For questions about CSAT itself, contact the CSAT team listed on the CIRP product page.

## License

Released under the [MIT License](LICENSE). Copyright (c) 2026 Brandon George.
